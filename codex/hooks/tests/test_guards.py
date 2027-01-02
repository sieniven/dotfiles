"""Tests for bash_guard.py and edit_guard.py.

Run: python3 -m unittest discover -s codex/hooks/tests -v
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Every hook run here logs its decisions to this directory, never to the real
# gate log under ~/.local/state.
STATE = tempfile.mkdtemp()


def run_hook(script, payload, env=None):
    e = dict(os.environ)
    for var in ("CODEX_HOOKS_DISABLE", "CODEX_HOOKS", "CODEX_HOOKS_OBSERVE", "CODEX_HOOKS_ENFORCE", "CODEX_GATE_LOG"):
        e.pop(var, None)
    e["CODEX_HOOK_STATE_DIR"] = STATE
    e.update(env or {})
    r = subprocess.run(
        [sys.executable, os.path.join(HOOKS, script)],
        input=json.dumps(payload), capture_output=True, text=True, env=e, timeout=30,
    )
    assert r.returncode == 0, r.stderr
    assert "internal error" not in r.stderr, r.stderr
    if not r.stdout.strip():
        return None, ""
    out = json.loads(r.stdout)["hookSpecificOutput"]
    return out["permissionDecision"], out["permissionDecisionReason"]


class GitRepo:
    def __init__(self, branch="main", root=None):
        self.dir = tempfile.mkdtemp(dir=root)
        self.git("init", "-q", "-b", branch)
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.write("README.md", "hi\n")
        self.git("add", "README.md")
        self.git("commit", "-qm", "init")

    def git(self, *args):
        subprocess.run(["git", "-C", self.dir] + list(args), check=True, capture_output=True)

    def write(self, rel, text):
        path = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def worktree(self, name):
        """A linked worktree where Codex puts them: <repo>/.codex/worktrees/<name>."""
        path = os.path.join(self.dir, ".codex", "worktrees", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.git("worktree", "add", "-q", "-b", name, path)
        return path


class BashGuardTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.env = {"HOME": self.home, "CODEX_GUARD_DIRECT_TESTS": "1"}

    def decide(self, command, cwd=None, env=None):
        e = dict(self.env)
        e.update(env or {})
        return run_hook("bash_guard.py", {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd or self.home}, e)[0]

    def test_plain_commands_pass(self):
        for cmd in ["ls -la", "git status", "cargo build --release",
                    "cargo nextest run -p foo", "just lint", "rm -rf target", "gh pr create --title t --body b"]:
            self.assertIsNone(self.decide(cmd), cmd)

    def test_git_push_requires_exact_approval(self):
        self.assertEqual(self.decide("git push origin main"), "deny")

    def test_gh_pr_merge_denied_everywhere(self):
        for cmd in ["gh pr merge 12 --squash", "cd x && gh pr merge --auto", "bash -c 'gh pr merge 3'",
                    "gh api -X PUT repos/o/r/pulls/7/merge", "timeout 30 gh pr merge 1"]:
            self.assertEqual(self.decide(cmd), "deny", cmd)

    def test_every_route_to_a_merge_is_denied(self):
        for cmd in ["gh -R o/r pr merge 5", "gh --repo o/r pr merge 5", "gh api repos/o/r/merges -f base=main -f head=x", "curl -X PUT https://api.github.com/repos/o/r/pulls/5/merge",
                    "gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=a", "gh api -X PUT repos/o/r/contents/a.md -f branch=main -f content=x"]:
            self.assertEqual(self.decide(cmd), "deny", cmd)
        for cmd in ["gh api repos/o/r/pulls/5", "gh api -X PATCH repos/o/r/pulls/5 -F body=@f", "gh api repos/o/r/git/refs/heads/main", "gh pr view 5 --json mergeable",
                    "gh api -X POST repos/o/r/git/refs -f ref=refs/heads/feat -f sha=a", "gh -R o/r pr create --title t --body b", "gh api repos/o/r/contents/a.md?ref=main"]:
            self.assertIsNone(self.decide(cmd), cmd)

    def test_nohup_denied(self):
        self.assertEqual(self.decide("nohup ./run.sh > out.log 2>&1 &"), "deny")
        self.assertEqual(self.decide("FOO=1 nohup python3 x.py"), "deny")

    def test_pkill_f_denied(self):
        for cmd in ["pkill -f 'e2e-node|mock-venue'", "pkill -lf mock-venue", "sleep 1; pkill -f rustc"]:
            self.assertEqual(self.decide(cmd), "deny", cmd)
        self.assertIsNone(self.decide("pkill -x 'e2e-node|mock-venue'"))
        self.assertIsNone(self.decide("pgrep -lf mock-venue"))

    def test_no_verify_denied(self):
        for cmd in ["git commit --no-verify -m x", "git commit -nm x", "git push --no-verify",
                    "git -c core.hooksPath=/dev/null commit -m x"]:
            self.assertEqual(self.decide(cmd), "deny", cmd)
        self.assertIsNone(self.decide("git commit -m 'mention --no-verify in text'"))

    def test_heredoc_body_is_not_parsed(self):
        cmd = "git commit -F - <<'EOF'\nfix: avoid gh pr merge and nohup in docs\nEOF"
        self.assertIsNone(self.decide(cmd))

    def test_direct_tests(self):
        for cmd in ["cargo test -p foo", "cargo +nightly test", "just test", "timeout 600 just check",
                    "cd crates/x && cargo bench"]:
            self.assertEqual(self.decide(cmd), "deny", cmd)
        self.assertIsNone(self.decide("cargo test", env={"CODEX_GUARD_DIRECT_TESTS": "0"}))

    def test_direct_tests_follow_local_rules_file(self):
        env = {"CODEX_GUARD_DIRECT_TESTS": ""}
        e = dict(self.env)
        e.pop("CODEX_GUARD_DIRECT_TESTS")
        base = run_hook("bash_guard.py", {"tool_name": "Bash", "tool_input": {"command": "cargo test"}, "cwd": self.home}, e)[0]
        self.assertIsNone(base)
        os.makedirs(os.path.join(self.home, ".codex"))
        os.makedirs(os.path.join(self.home, ".codex", "local"))
        with open(os.path.join(self.home, ".codex", "local", "AGENTS.local.md"), "w") as fh:
            fh.write("Never run `cargo test` directly.\n")
        after = run_hook("bash_guard.py", {"tool_name": "Bash", "tool_input": {"command": "cargo test"}, "cwd": self.home}, e)[0]
        self.assertEqual(after, "deny")
        del env

    def test_direct_tests_skip_linked_worktree(self):
        repo = GitRepo("main")
        wt = repo.worktree("feat-x")
        self.assertEqual(self.decide("cargo test -p foo", cwd=repo.dir), "deny")
        for cmd in ["cargo test -p foo", "cargo bench", "just test", "timeout 600 just check"]:
            self.assertIsNone(self.decide(cmd, cwd=wt), cmd)
        self.assertIsNone(self.decide("cd .codex/worktrees/feat-x && cargo test", cwd=repo.dir))
        self.assertEqual(self.decide("cd ../../.. && cargo test", cwd=wt), "deny")

    def test_direct_tests_allow_redirected_target_dir(self):
        repo = GitRepo("main", root=self.home)
        for cmd in ["CARGO_TARGET_DIR=$HOME/scratch/target cargo test", "CARGO_TARGET_DIR=~/scratch/target cargo test -p foo",
                    "env CARGO_TARGET_DIR=~/scratch/target cargo test", "cargo test --target-dir ~/scratch/target",
                    "CARGO_TARGET_DIR=~/scratch/target just test"]:
            self.assertIsNone(self.decide(cmd, cwd=repo.dir), cmd)
        for cmd in ["cargo test", "CARGO_TARGET_DIR=target cargo test", "CARGO_TARGET_DIR=./target cargo test",
                    "CARGO_TARGET_DIR=/tmp/t cargo test", "RUST_LOG=debug cargo test"]:
            self.assertEqual(self.decide(cmd, cwd=repo.dir), "deny", cmd)

    def test_force_push(self):
        repo = GitRepo("main")
        self.assertEqual(self.decide("git push --force origin main", cwd=repo.dir), "deny")
        self.assertEqual(self.decide("git push -f", cwd=repo.dir), "deny")
        self.assertEqual(self.decide("git push origin +HEAD", cwd=repo.dir), "deny")
        self.assertEqual(self.decide("git push origin :main", cwd=repo.dir), "deny")
        self.assertEqual(self.decide("git push --force-with-lease origin feat/x", cwd=repo.dir), "deny")

    def test_destructive(self):
        self.assertEqual(self.decide("rm -rf ~"), "deny")
        self.assertEqual(self.decide("rm -rf /"), "deny")
        self.assertEqual(self.decide("rm -fr $HOME/"), "deny")
        self.assertEqual(self.decide("rm -r .."), "deny")
        self.assertEqual(self.decide("docker system prune -a"), "deny")
        self.assertIsNone(self.decide("rm -f notes.txt"))

    def test_rm_of_the_working_directory_by_its_full_path_passes_in_scratch(self):
        scratch = os.path.join(self.home, ".cache", "claude-scratch")
        work = os.path.join(scratch, "probe", "tree")
        other = os.path.join(self.home, "src", "x")
        os.makedirs(work)
        os.makedirs(other)
        for cmd in ["rm -rf %s" % work, "rm -rf ~/.cache/claude-scratch/probe"]:
            self.assertIsNone(self.decide(cmd, cwd=work), cmd)
        # A relative path hangs on a directory the guard may have lost track of: `(cd scratch/x); rm -rf *`.
        for cmd in ["rm -rf ../tree", "rm -rf *", "rm -rf .", "rm -rf ../..", "rm -rf %s" % scratch]:
            self.assertEqual(self.decide(cmd, cwd=work), "deny", cmd)
        self.assertEqual(self.decide("(cd %s && make); rm -rf *" % work, cwd=other), "deny")
        self.assertEqual(self.decide("rm -rf ~/src/x", cwd=other), "deny")

    def test_git_commands_that_discard_work_never_ask(self):
        repo = GitRepo("feat")
        repo.write("README.md", "changed\n")
        for cmd in ["git reset --hard HEAD~1", "git clean -fdx", "git checkout .", "git checkout -q -- .", "git restore .",
                    "git checkout -- README.md", "git restore README.md"]:
            self.assertIsNone(self.decide(cmd, cwd=repo.dir), cmd)
            self.assertEqual(self.decide(cmd, cwd=repo.dir, env={"CODEX_HOOKS_ENFORCE": "bash-guard:git-discard"}), "deny", cmd)

    def test_overwrite_of_unstaged_changes_is_seen(self):
        on = {"CODEX_HOOKS_ENFORCE": "bash-guard:git-discard"}
        repo = GitRepo("feat")
        repo.write("a.rs", "one\n")
        repo.git("add", "a.rs")
        repo.git("commit", "-qm", "a")
        for cmd in ["git checkout -- a.rs", "git restore a.rs", "git checkout main -- a.rs"]:
            self.assertIsNone(self.decide(cmd, cwd=repo.dir, env=on), "clean: " + cmd)
        repo.write("a.rs", "two\n")
        for cmd in ["git checkout -- a.rs", "git restore a.rs", "git checkout feat -- a.rs",
                    "git restore --worktree --staged a.rs"]:
            self.assertEqual(self.decide(cmd, cwd=repo.dir, env=on), "deny", cmd)
        for cmd in ["git restore --staged a.rs", "git checkout -- README.md", "git checkout feat"]:
            self.assertIsNone(self.decide(cmd, cwd=repo.dir, env=on), cmd)

    def test_secret_scan_on_commit(self):
        repo = GitRepo("feat")
        repo.write("key.txt", "token = 'x'\n-----BEGIN OPENSSH PRIVATE KEY-----\n")
        self.assertEqual(self.decide("git add key.txt && git commit -m add", cwd=repo.dir), "deny")
        self.assertEqual(self.decide("git add -A && git commit -m add", cwd=repo.dir), "deny")
        repo.write(".env", "A=1\n")
        repo.git("add", ".env")
        self.assertEqual(self.decide("git commit -m env", cwd=repo.dir), "deny")
        repo.git("reset", "-q")

    def test_secret_generic_assignment_asks(self):
        repo = GitRepo("feat")
        repo.write("cfg.py", 'api_key = "Zq8rT2mN4vB7xK1pL9sD"\n')
        repo.git("add", "cfg.py")
        self.assertEqual(self.decide("git commit -m cfg", cwd=repo.dir), "deny")
        repo2 = GitRepo("feat")
        repo2.write("cfg.py", 'api_key = "your-api-key-goes-here-123"\n')
        repo2.git("add", "cfg.py")
        self.assertIsNone(self.decide("git commit -m cfg", cwd=repo2.dir))

    def test_disable_switches(self):
        self.assertIsNone(self.decide("nohup x", env={"CODEX_HOOKS_DISABLE": "bash-guard:nohup"}))
        self.assertIsNone(self.decide("gh pr merge 1", env={"CODEX_HOOKS_DISABLE": "bash-guard"}))
        self.assertIsNone(self.decide("gh pr merge 1", env={"CODEX_HOOKS": "off"}))

    def test_unbalanced_quotes_fail_safe(self):
        self.assertEqual(self.decide("gh pr merge 1 'oops"), "deny")


class RemoteGuardTest(unittest.TestCase):
    """Every host but the dev hosts is read-only: anything else needs an exact-operation
    approval, which Codex surfaces as a deny naming authorize.py."""

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.env = {"HOME": self.home, "CODEX_GUARD_DIRECT_TESTS": "0", "CODEX_SSH_DEV_HOSTS": "devbox"}

    def decide(self, command, env=None):
        e = dict(self.env)
        e.update(env or {})
        return run_hook("bash_guard.py", {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": self.home}, e)[0]

    def test_reads_of_configs_and_logs_pass(self):
        for cmd in ["ssh prod 'tail -n 100 /var/log/app.log | grep -i error'",
                    "ssh -o BatchMode=yes -o ConnectTimeout=10 ubuntu@10.0.0.5 cat /etc/app/config.yaml",
                    "ssh prod 'journalctl -n 200 -u app --no-pager 2>/dev/null'",
                    "ssh prod 'ls -la ~/code && head -50 ~/code/node.yaml 2>&1'",
                    "ssh -G prod", "ssh -T git@github.com",
                    "scp prod:/etc/app.yaml ~/.cache/claude-scratch/",
                    "rsync -az prod:/var/log/app/ ./logs/"]:
            self.assertIsNone(self.decide(cmd), cmd)

    def test_anything_else_on_a_non_dev_host_asks(self):
        for cmd in ["ssh prod 'sudo systemctl restart app'", "ssh prod 'cat /etc/x > /tmp/y'",
                    "ssh prod 'tail -f /var/log/x'", "ssh prod 'journalctl --vacuum-time=1d'",
                    "ssh prod 'ls; reboot'", "ssh prod 'cat $(rm -f x)'", "ssh prod tmux attach -t live",
                    "ssh prod", "ssh -N -L 9009:127.0.0.1:9009 ubuntu@10.0.0.5", "ssh -A prod ls",
                    "ssh -o ForwardAgent=yes prod ls", "ssh prod 'sort -o /etc/x /etc/x'",
                    "scp ./node.yaml prod:~/", "rsync -az ./ prod:/srv/", "rsync -az --remove-source-files prod:/x ./",
                    "sftp prod", "aws ssm send-command --instance-ids i-1 --document-name AWS-RunShellScript",
                    "aws ssm start-session --target i-1", "bash -c \"ssh prod 'kill 1'\"",
                    "ssh devbox 'ssh prod rm -rf /data'"]:
            self.assertEqual(self.decide(cmd), "deny", cmd)

    def test_dev_hosts_run_anything(self):
        for cmd in ["ssh devbox 'cd ~/src/x && cargo test && sudo reboot'", "ssh -A devbox 'cargo fetch'",
                    "rsync -az --delete -e 'ssh -i k' ./ devbox:src/x/", "scp ./a ubuntu@devbox:~/", "ssh devbox"]:
            self.assertIsNone(self.decide(cmd), cmd)

    def test_loops_and_remote_secrets_ask(self):
        for cmd in ["for h in prod uat; do ssh $h 'touch x'; done", "if true; then ssh prod 'rm x'; fi",
                    "ssh prod 'cat ~/app/.env'", "ssh prod 'tail -n 5 < .env'", "ssh prod 'cat ~/.ssh/config'",
                    "scp prod:app/.env .", "rsync --rsync-path='touch x; rsync' prod:/x .",
                    "ssh prod 'journalctl -n 5 --cursor-file=/tmp/c'"]:
            self.assertEqual(self.decide(cmd), "deny", cmd)
        self.assertIsNone(self.decide("for h in prod uat; do ssh $h 'cat /etc/hostname'; done"))
        self.assertIsNone(self.decide("ssh prod 'cat ~/app/.env.example'"))

    def test_read_only_hosts_ask_when_named_indirectly(self):
        hosts = os.path.join(self.home, "remote-hosts")
        with open(hosts, "w") as fh:
            fh.write("# hosts\nprod ssm i-0abc region=x ip=10.0.0.5  # live\n")
        e = {"CLAUDE_REMOTE_HOSTS": hosts}
        for cmd in ["xargs -I{} ssh prod 'rm {}' < l", "bash x.sh prod", "./deploy.sh ubuntu@10.0.0.5",
                    "python3 -c \"import subprocess; subprocess.run(['ssh', 'prod', 'touch x'])\"",
                    "python3 - <<'E'\nrun(['ssh', 'prod', 'touch x'])\nE", "bash -c 'xargs ssh prod rm < l'",
                    "find . -exec scp {} prod:/srv ;", "ssm_read.sh i-0abc root < x.sh",
                    "~/.claude/scripts/remote.py prod 'touch x'", "python3 ~/.claude/scripts/remote.py prod 'ls; reboot'",
                    "remote.py --root prod 'cat /var/log/x'", "remote.py prod 'cat app/.env'"]:
            self.assertEqual(self.decide(cmd, env=e), "deny", cmd)
        for cmd in ["ssh prod 'cat /etc/hostname'", "~/.claude/scripts/remote.py prod 'tail -n 50 app.log'", "remote.py --list",
                    "remote.py devbox 'touch x'", "grep prod ~/.ssh/config", "git commit -m 'fix prod'", "bash x.sh prod-old",
                    "bash x.sh 10.0.0.50", "bash -c \"ssh prod 'ls'\"", "cat > notes.md <<'E'\nprod is live\nE"]:
            self.assertIsNone(self.decide(cmd, env=e), cmd)

    def test_commands_a_word_splitter_takes_for_text(self):
        bad = "gh pr merge 5"
        for cmd in ['echo "$(%s)"', 'x="`%s`"', 'echo "a $(echo "b $(%s)")"', 'echo "${x:-$(%s)}"', 'echo "$(( $(%s) ))"', "cat > f <<E\n$(%s)\nE",
                    "# note\n%s", "# it's\n%s", "ls # note\n%s", "echo a#b; %s", "echo ${#x}; %s", "echo $#; %s", 'bash -c "# n\n%s"',
                    'bash <<< "%s"', "bash <<E\n%s\nE", "bash -s <<'E'\n%s\nE", "bash <<'E'\nx=\"$(%s)\"\nE", "bash <<E\nx=\\$(%s)\nE", "echo 'a << b'\n%s", "echo $((1<<n))\n%s", "((x=1<<n))\n%s",
                    "cat <<EOF-X\nx\nEOF-X\n%s", "x=$(# it's\n%s)", 'x="$(bash <<E\n%s\nE\n)"']:
            self.assertEqual(self.decide(cmd % bad), "deny", cmd)
        for cmd in ["gh \\\n pr merge 5", "gh pr \\\n  merge 5", "git push \\\n --force origin main"]:
            self.assertEqual(self.decide(cmd), "deny", cmd)
        for cmd in ['out="$(ssh prod \'sudo systemctl restart x\')"', "ls # note\nssh prod 'rm x'"]:
            self.assertEqual(self.decide(cmd), "deny", cmd)

    def test_text_that_is_never_run_passes(self):
        bad = "gh pr merge 5"
        for cmd in ['echo "\\$(%s)"', "echo '$(%s)'", "# %s", "ls # %s\nls", "cat > f <<'E'\n$(%s)\nE", "cat > f <<'E'\n%s\nE", "git commit -m 'never %s'",
                    "cat > f <<'E'\n# it's\n%s\nE\nls", "cat > x.sh <<'E'\n%s\nE\nbash y.sh",
                    "gh pr create --body \"$(cat <<'E'\nit's \" quoted\n%s\n$(%s)\nE\n)\"" % ("%s", bad)]:
            self.assertIsNone(self.decide(cmd % bad), cmd)
        self.assertIsNone(self.decide('out="$(ssh prod \'cat x\')"'))

    def test_many_hidden_commands_do_not_stall_the_guard(self):
        for cmd in ["bash <<E\nls %d\nE\n", '"`"`%d', 'echo "$(ls %d)"\n', "# %d\nls\n"]:
            started = time.time()
            self.assertEqual(self.decide("".join(cmd % i for i in range(3000)) + "\ngh pr merge 5"), "deny", cmd)
            self.assertLess(time.time() - started, 8, cmd)

    def test_a_script_is_judged_in_the_log_only(self):
        path = os.path.join(self.home, "x.sh")
        with open(path, "w") as fh:
            fh.write("#!/bin/bash\n# it's a note\npkill -f app\n")
        os.chmod(path, 0o755)
        for cmd in ["bash " + path, path]:
            self.assertIsNone(self.decide(cmd), cmd)
            self.assertEqual(self.decide(cmd, env={"CODEX_HOOKS_ENFORCE": "bash-guard:script"}), "deny", cmd)
        self.assertIsNone(self.decide("cat " + path, env={"CODEX_HOOKS_ENFORCE": "bash-guard:script"}))

    def test_a_write_on_a_host_is_seen_however_it_is_started(self):
        hosts = os.path.join(self.home, "remote-hosts")
        with open(hosts, "w") as fh:
            fh.write("prod ssm i-0abc region=x ip=10.0.0.5\n")
        d = os.path.join(self.home, "w")
        os.makedirs(d)
        files = {
            "w.sh": "#!/bin/bash\nssh prod 'rm x'\n", "r.sh": "#!/bin/bash\nssh prod 'tail -n 5 app.log'\n", "ssm": "#!/usr/bin/env bash\naws ssm start-session --target $1\n",
            "outer.sh": "./w.sh\n", "loop.sh": "./loop.sh\n", "local.sh": "ls; grep ssh README.md; echo 'ssh prod rm x'\n", 
            "write.sh": "~/.claude/scripts/remote.py --write prod 'rm x'\n", "w.py": "import subprocess\nsubprocess.run(['ssh', 'prod', 'rm x'])\n",
            "lib.py": "import paramiko\n", "ok.py": "import subprocess\nsubprocess.run(['git', 'status'])\nprint('ssh prod rm x')\n", "w.rb": "system('ssh prod rm x')\n",
            "justfile": "default:\n  ls\npush host: build\n  ssh {{host}} 'rm x'\nbuild:\n  just build\n", "Makefile": "all:\n\tls\ndeploy:\n\tscp a prod:/srv\n",
        }
        for name, text in files.items():
            with open(os.path.join(d, name), "w") as fh:
                fh.write(text)
            os.chmod(os.path.join(d, name), 0o755)
        e, run = {"CLAUDE_REMOTE_HOSTS": hosts}, "cd %s && " % d
        stopped = ["bash w.sh", "./w.sh", "source w.sh", ". ./w.sh", "timeout 5 ./w.sh", "./outer.sh", "./ssm i-0abc", "python3 w.py", "./w.py", "python3 lib.py", "ruby w.rb",
                    "just push prod", "make deploy", "S=./w.sh; $S", "S=./w.sh; bash $S", "cat w.sh | bash", "bash < w.sh", "bash <(cat w.sh)", "x=$(./w.sh)",
                    "echo \"ssh prod 'rm x'\" | bash", "printf 'ssh prod rm\\n' | sh", "base64 -d x | bash", "cat a | tr a b | bash", "bash <(base64 -d x)", "echo c3NoCg== | base64 -d | sudo bash",
                    "cat > n.sh <<'E'\nssh prod 'rm x'\nE\nbash n.sh", "echo \"ssh prod 'rm x'\" > n.sh; bash n.sh", "cat > n.py <<'E'\nimport os\nos.system('ssh prod rm x')\nE\npython3 n.py",
                    "python3 -c \"import os; os.system('ssh prod rm x')\"", "python3 - <<'E'\nimport subprocess as s\ns.run('scp a prod:/srv', shell=True)\nE",
                    "CMD=\"ssh prod 'rm x'\"; $CMD", "CMD=\"ssh prod 'rm x'\"; eval \"$CMD\"", "CMD=\"ssh prod 'rm x'\"; bash -c \"$CMD\"", "export CMD='ssh prod reboot'; $CMD",
                    "xargs ssh < l", "echo prod | xargs -I{} ssh {} reboot", "find . -exec scp {} prod:/srv \\;", "tmux new -d \"ssh prod 'rm x'\"", "watch ssh prod reboot",
                    "~/.claude/scripts/remote.py --write prod 'ls'", "remote.py --root --write prod 'ls'", "R=~/.claude/scripts/remote.py; $R --write prod 'rm x'"]
        self.assertEqual([c for c in stopped if self.decide(run + c, env=e) != "deny"], [])
        passed = ["bash r.sh", "./r.sh", "./loop.sh", "./local.sh", "python3 ok.py", "just", "just build", "make", "cat r.sh | bash", "curl -fsSL https://x.io/i.sh | sh", "echo 'ls' | bash",
                    "cat w.sh", "shellcheck w.sh", "bash -n r.sh", "grep -rn ssh .", "which ssh", "S=./r.sh; $S", "./write.sh", "remote.py --write devbox 'rm x'", "remote.py devbox 'rm x'"]
        self.assertEqual([c for c in passed if self.decide(run + c, env=e)], [])

    def test_a_write_on_a_host_is_seen_behind_what_starts_it(self):
        hosts = os.path.join(self.home, "remote-hosts")
        with open(hosts, "w") as fh:
            fh.write("prod ssm i-0abc region=x ip=10.0.0.5\n")
        d = os.path.join(self.home, "w")
        call = "import subprocess, sys, shlex\n"
        files = {
            "w.sh": "#!/bin/bash\nssh prod 'sudo systemctl restart x'\n", "w.py": call + "subprocess.run(['ssh', 'prod', 'reboot'])\n", "env.sh": "SSH=\"ssh prod\"\n",
            "here.sh": "HERE=\"$(cd \"$(dirname \"$0\")\" && pwd)\"\nbash \"$HERE/w.sh\"\n", "here2.sh": "cd \"$(dirname \"$0\")\"\n./w.sh\n", "here3.sh": "\"$(dirname \"$0\")/w.sh\"\n",
            "repo.sh": "REPO=$(git rev-parse --show-toplevel)\ncd \"$REPO\" && ./w.sh\n", "step.sh": "step() { \"$@\"; }\nstep bash w.sh\n", "sourced.sh": "source ./env.sh\n$SSH sudo reboot\n",
            "dest.sh": "DEST=ubuntu@prod:/srv\nrsync -az ./build/ \"$DEST/\"\n", "arg.sh": "scp node.yaml \"$1\"\n", "curl.sh": "curl -X POST http://10.0.0.5:9009/rpc -d stop\n",
            "ec2.sh": "aws ec2 reboot-instances --instance-ids $ID\n", "ssm.sh": "aws --profile p --region r ssm send-command --instance-ids i-9\n", "printf.sh": "script -qec \"$(printf 'aws ssm start-session --target %s' $1)\"\n",
            "docker.sh": "export DOCKER_HOST=ssh://ubuntu@prod\ndocker compose up -d\n", "ans.sh": "ansible prod -m shell -a reboot\n", "perl.sh": "perl -e 'system(\"ssh prod reboot\")'\n",
            "deep.sh": "bash -c \"bash -c \\\"bash -c 'bash -c \\\\\\\"ssh prod reboot\\\\\\\"'\\\"\"\n", "long.sh": "# pad\n" * 50000 + "ssh prod reboot\n",
            "str.py": call + "cmd = \"ssh prod 'reboot'\"\nsubprocess.run(cmd, shell=True)\n", "fstr.py": call + "h = 'prod'\ncmd = f\"ssh {h} reboot\"\nsubprocess.run(cmd, shell=True)\n",
            "split.py": call + "subprocess.run(shlex.split('ssh prod reboot'))\n", "fmt.py": "import os\nos.system('ssh %s reboot' % 'prod')\n", "helper.py": call + "def sh(c): subprocess.run(c, shell=True)\nsh('ssh prod reboot')\n",
            "late.py": call + "subprocess.run(['timeout', '30', 'ssh', 'prod', 'reboot'])\n", "nest.py": call + "subprocess.run([sys.executable, 'w.py'])\n", "nest2.py": call + "subprocess.run(['./w.sh'])\n",
            "aws.py": call + "subprocess.run(['aws', '--profile', 'p', 'ssm', 'send-command', '--instance-ids', 'i-9'])\n", "boto.py": "import boto3\nboto3.client('ec2').reboot_instances(InstanceIds=['i-9'])\n",
            "many.py": call + "".join("subprocess.run(['bash', '-c', 'echo %d'])\n" % i for i in range(60)) + "subprocess.run(['ssh', 'prod', 'reboot'])\n", "req.py": "import requests\nrequests.post('http://10.0.0.5:9009/rpc')\n",
            "justfile": "ssh := \"ssh prod\"\ndefault:\n  ls\npush host='prod':\n  ssh {{host}} reboot\nvar:\n  {{ssh}} reboot\n", "sub/x": "",
            "m/Makefile": "SSH = ssh prod\nDEST := prod:/srv\nall:\n\tls\nvar:\n\t$(SSH) reboot\ncopy:\n\trsync -az build/ $(DEST)\na b:\n\tssh prod reboot\n",
        }
        for name, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
            with open(os.path.join(d, name), "w") as fh:
                fh.write(text)
        e, run = {"CLAUDE_REMOTE_HOSTS": hosts}, "cd %s && " % d
        R = "~/.claude/scripts/remote.py"
        stopped = ["bash " + n for n in files if n.endswith(".sh") and n != "env.sh"] + ["python3 " + n for n in files if n.endswith(".py")] + [
            "bash -o pipefail w.sh", "bash -euo pipefail w.sh", "python3 -X dev w.py", "env -u X bash w.sh", "stdbuf -o L bash w.sh", "sudo --user u bash w.sh", "$SHELL w.sh",
            "tmux new -d -s r ./w.sh", "tmux new -d -s r 'bash w.sh 2>&1 | tee ~/r.log'", "screen -dmS x bash w.sh", "ls | xargs bash w.sh", "find . -exec ./w.sh {} \\;", "watch ./w.sh", "flock l ./w.sh",
            "systemd-run --user ./w.sh", "script -qec ./w.sh /dev/null", "at -f w.sh now", "bash \"$PWD/w.sh\"", "D=%s; cd $D && bash w.sh" % d, "cd -P %s && bash w.sh" % d,
            "cp w.sh /tmp/qq.sh && bash /tmp/qq.sh", "sed 's/HOST/prod/' w.sh > /tmp/qq.sh && bash /tmp/qq.sh", "cat > go <<'E'\n#!/bin/bash\nssh prod reboot\nE\n./go", "cat > n/Makefile <<'E'\nd:\n\tssh prod reboot\nE\nmake -C n d",
            "uv run w.py", "uv run python w.py", "poetry run python w.py", "python3 -m w", "python3 < w.py", "cat w.py | python3", "echo \"import os; os.system('ssh prod reboot')\" | python3",
            "uv run python3 - <<'E'\nimport subprocess\nsubprocess.run(['ssh', 'h9', 'reboot'])\nE", "uv run - <<'E'\nimport subprocess\nsubprocess.run('ssh h9 reboot', shell=True)\nE",
            "just push", "just var", "cd sub && just push", "just --justfile=justfile push", "make -C m var", "make --directory=m copy", "make -Cm b",
            "bash -c \"$(cat w.sh)\"", "eval \"$(cat w.sh)\"", "bash <<< \"$(cat w.sh)\"", "(echo 'ssh prod reboot') | bash", "echo 'ssh prod reboot' | at now", "(crontab -l; echo '0 3 * * * ssh prod reboot') | crontab -",
            "DEST=ubuntu@prod:/srv; rsync -az ./build/ $DEST", "rsync -az ./build/ prod:/srv/ --timeout 30", "rsync -az ./build/ prod:/srv/ --bwlimit 5000", "awk '{system(\"ssh prod rm \" $1)}' l", "git push ssh://u@prod/srv/a.git feature",
            "aws --profile p --region r ssm send-command --targets Key=a", "aws ec2 stop-instances --instance-ids i-9", "aws ssm create-association --name x", "aws ec2 describe-instances | xargs aws ec2 stop-instances --instance-ids",
            "H=10.0.0.5; curl -X POST http://$H:9009/rpc -d x", "for h in 10.0.0.5; do curl -X POST http://$h:9009/x; done", "H=prod; ansible $H -m shell -a reboot",
            "H=prod; python3 -u %s --write $H 'rm x'" % R, "H=prod; uv run %s --write $H 'rm x'" % R, "H=prod; tmux new -d \"python3 %s --write $H 'rm x'\"" % R, "H=prod; rp() { %s \"$@\"; }; rp --write $H 'rm x'" % R,
            "python3 - <<'E'\nimport subprocess, os\nR = os.path.expanduser('%s')\nsubprocess.run([R, '--write', 'prod', 'reboot'])\nE" % R]
        self.assertEqual([c for c in stopped if self.decide(run + c, env=e) != "deny"], [])
        passed = ["python3 -m json.tool x.json", "jq . x | bash -n", "for f in *.sh; do bash -n $f; done", "source <(kubectl completion bash)", "cp w.sh /tmp/q.sh", "chmod +x w.sh", "shellcheck w.sh", "git add w.sh", "vim w.sh", "ruff check w.py",
                  "just", "make -C m", "aws --profile p ec2 describe-instances", "rsync -az prod:/var/log/ ./logs/ --timeout 30", "scp prod:/srv/a .", "tmux new -d 'cargo build 2>&1 | tee l'", "cargo run -- --config examples/prod/node.yaml",
                  "just validate examples/prod/node.yaml", "git commit -m 'remote.py takes --write'", "grep -rn 'remote.py --write' .", "ssh prod 'docker ps'", "echo '{}' | python3 -c 'import json'", "cat a.json | python3 x.py"]
        self.assertEqual([c for c in passed if self.decide(run + c, env=e)], [])

    def test_a_write_on_a_host_is_seen_behind_variables_and_functions(self):
        hosts = os.path.join(self.home, "remote-hosts")
        with open(hosts, "w") as fh:
            fh.write("prod ssm i-0abc region=x ip=10.0.0.5\n")
        d = os.path.join(self.home, "w")
        files = {
            "send.sh": "~/.claude/scripts/remote.py --write prod 'rm x'\n", "w": "ssh prod reboot\n", "arr.sh": "SSH=(ssh -o BatchMode=yes)\n\"${SSH[@]}\" prod 'sudo reboot'\n", "default.sh": "${SSH:-ssh} prod reboot\n",
            "fn.sh": "a() { aws --profile p \"$@\"; }\na ec2 stop-instances --instance-ids $ID\n", "loop.sh": "tmux new -d \"while ! ssh prod 'sudo reboot'; do sleep 5; done\"\n", "sync.sh": "rsync -az ./build/ \"$1\"\n",
            "justfile": "import 'dep.just'\ndefault:\n  ls\n", "dep.just": "push:\n  ssh prod reboot\n", "jobs.cron": "0 3 * * * ssh prod reboot\n", "pkg/__main__.py": "import os\nos.system('ssh prod reboot')\n",
        }
        for name, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
            with open(os.path.join(d, name), "w") as fh:
                fh.write(text)
        e, run, R = {"CLAUDE_REMOTE_HOSTS": hosts}, "cd %s && " % d, "~/.claude/scripts/remote.py"
        stopped = ["bash " + n for n in files if n.endswith(".sh") and n != "send.sh"] + [
            R + " --write devbox 'mkdir x' && bash send.sh", "grep -n 'remote.py --write' send.sh; echo \"$(bash send.sh)\"", "out=\"$(bash send.sh)\"; echo \"$out\" | grep -v 'remote.py --write'",
            "cargo run --bin x -- remote.py --write prod ls", "P='--profile p --region r'; aws $P ec2 reboot-instances --instance-ids $ID", "aws $OPTS ssm send-command --instance-ids $ID",
            "aws \"${A[@]}\" ec2 stop-instances --instance-ids i-9", "aws --cli-binary-format raw-in-base64-out ssm send-command --targets a", "A=(aws --profile p); \"${A[@]}\" ssm send-command --targets a",
            "S=(ssh -T); \"${S[@]}\" u@10.9.9.9 reboot", "a() { aws --profile p \"$@\"; }; a ec2 stop-instances --instance-ids $ID", "tmux new -d -s x \"AWS_PROFILE=p aws ssm send-command --instance-ids $ID\"",
            "just push", "rsync -az ./build/ $DEST", "crontab - <<'E'\n0 3 * * * ssh prod reboot\nE", "crontab jobs.cron", "at now + 1 minute <<'E'\nssh prod reboot\nE", "at now <<< 'ssh prod reboot'",
            "python3 -m pkg", "bash -o pipefail w", "sshfs u@10.9.9.9:/srv m"]
        self.assertEqual([c for c in stopped if self.decide(run + c, env=e) != "deny"], [])
        passed = [R + " --write devbox 'mkdir x'", R + " --write devbox 'mkdir x' && ls", "C='df -h /'; %s prod \"$C\"" % R, "h() { %s \"$1\" 'cat x'; }; h prod" % R, "aws --profile p ec2 describe-instances", "aws ec2 wait instance-running",
                  "aws ssm get-command-invocation --command-id x", "aws ec2 help", "D=$(mktemp -d); rsync -a ./a/ \"$D/\"", "rsync -a prod:/var/log/ \"$OUT\"", "rsync -a ./a/ \"$HOME/b/\"", "A=(-az --delete); rsync \"${A[@]}\" ./a/ ./b/", "git commit -m 'ask about ec2 stop-instances'", "A=(1 2); echo \"${A[@]}\"", "crontab -l",
                  "ssh prod 'which node; set -o pipefail; cat x | python3 -m json.tool'"]
        self.assertEqual([c for c in passed if self.decide(run + c, env=e)], [])

    def test_what_cannot_be_seen_asks(self):
        """A variable, a list or a name the guard cannot resolve is a question where a host may be behind it."""
        hosts = os.path.join(self.home, "remote-hosts")
        with open(hosts, "w") as fh:
            fh.write("prod ssm i-0abc region=x ip=10.0.0.5\n")
        d, call = os.path.join(self.home, "w"), "import subprocess\n"
        files = {
            "w1.sh": "ssh u@10.9.9.9 reboot\n", "w2.sh": "rsync -az ./b/ u@10.9.9.9:/srv/\n", "lines.sh": "SSH=(\n  ssh -T  # quiet\n  u@10.9.9.9\n)\n\"${SSH[@]}\" 'sudo reboot'\n",
            "either.sh": "if [ \"$1\" = a ]; then SSH='ssh u@10.9.9.9'; else SSH='ssh u@10.9.9.8'; fi\n$SSH 'sudo reboot'\n", "grow.sh": "SSH='ssh -T'; SSH=\"$SSH -i k\"\n$SSH u@10.9.9.9 reboot\n",
            "own.sh": "SSH=\"${SSH:-ssh -o BatchMode=yes}\"\n$SSH u@10.9.9.9 reboot\n", "opts.sh": "dest=''\ncase $1 in --dest) dest=\"$2\";; esac\nrsync -az ./b/ \"$dest\"\n",
            "more.sh": "args=(-az)\nargs+=(./b/ u@10.9.9.9:/srv/)\nrsync \"${args[@]}\"\n", "env.sh": "export REMOTE_PATH=\"u@${BOX}:/srv\"\n", "src.sh": "source ./env.sh\nrsync -az ./b/ \"$REMOTE_PATH\"\n",
            "pick.sh": "if [ $E = a ]; then S=w1.sh; else S=ok.sh; fi\nbash $S\n", "ok.sh": "ls\n", "x/w3.sh": "ssh u@10.9.9.9 reboot\n", "retry.sh": "shift; \"$@\"\n", "show.sh": "python3 \"./$1\"\n", "ok.py": "print(1)\n",
            "run.env": "RUN=\"ssh -i $KEY u@10.9.9.9\"\n", "res.py": "import boto3\nboto3.resource('ec2').Instance('i-9').reboot()\n", "r/Makefile": "deploy:\n\t$(MAKE) -C sub push\n", "r/sub/Makefile": "push:\n\tssh prod reboot\n",
            "gates.sh": "for g in \"$@\"; do just $g; done\n",
            "plus.py": call + "subprocess.run(['ssh'] + OPTS + [host, 'reboot'])\n", "name.py": call + "SSH = ['ssh', '-T']\nsubprocess.run(SSH + [host, 'reboot'])\n", "star.py": call + "SSH = ['ssh', '-T']\nsubprocess.run([*SSH, host, 'reboot'])\n",
            "run.py": call + "def run(*a): subprocess.run(a)\nrun('ssh', 'u@10.9.9.9', 'reboot')\n", "sh.py": call + "def sh(*a): subprocess.run(a)\nsh('ssh', 'u@10.9.9.9', 'reboot')\n",
            "aws.py": call + "def aws(*a): subprocess.run(['aws', *a])\naws('ec2', 'stop-instances')\n", "dest.py": call + "subprocess.run(['rsync', '-az', './b/', dest])\n",
            "justfile": "alias d := push\nmod ops\ntest:\n  ls\nlint:\n  ls\npush:\n  ssh prod reboot\n", "ops.just": "ship:\n  ssh prod reboot\n", "m/Makefile": "all:\n\tls\ndeploy-%:\n\tssh $* reboot\n",
        }
        for name, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
            with open(os.path.join(d, name), "w") as fh:
                fh.write(text)
        e, run = {"CLAUDE_REMOTE_HOSTS": hosts}, "cd %s && " % d
        stopped = ["bash " + n for n in files if n.endswith(".sh") and n not in ("env.sh", "gates.sh", "ok.sh", "retry.sh", "show.sh")] + ["python3 " + n for n in files if n.endswith(".py") and n != "ok.py"] + [
            "rs() { rsync -az \"$@\"; }; rs ./b/ prod:/srv/", "cp2() { scp \"$@\"; }; cp2 x prod:/srv/", "a() { ansible \"$1\" -m shell -a reboot; }; a prod", "c() { curl -X POST \"http://$1:9009/rpc\"; }; c 10.0.0.5",
            "rsync -a ./a/ \"$DEST_DIR/\"", "ARGS=(-az ./b/ prod:/srv/); rsync \"${ARGS[@]}\"", "ARGS='-az ./b/ prod:/srv/'; rsync $ARGS", "T='a u@10.9.9.9:/srv/'; scp $T", "rsync ./b/ prod:/srv/ -avze 'ssh -i k'",
            "for s in w1.sh w2.sh; do bash \"$s\"; done", "for s in ./w*.sh; do bash $s; done", "bash ./w1*.sh", "ls w*.sh | xargs -n1 bash", "C=\"ssh u@10.9.9.9 'sudo reboot'\"; tmux new -d -s x \"$C\"", "S=$(cat <<'E'\nssh prod reboot\nE\n)\neval \"$S\"",
            "c='ssh prod uptime'; eval \"$c\"; c='ssh prod reboot'; eval \"$c\"", "SSH=$(which ssh); $SSH u@10.9.9.9 reboot", "$(which ssh) u@10.9.9.9 reboot", "alias r='ssh u@10.9.9.9 reboot'", "pssh -H u@10.9.9.9 reboot", "out=\"$($SSH u@10.9.9.9 reboot)\"",
            "just d", "just ops ship", "just ops::ship", "for r in test push; do just $r; done", "make -C m deploy-10.9.9.9", "bash gates.sh test push",
            "D=$(mktemp -d); [ -n \"$X\" ] && D=prod:/srv; scp a \"$D\"", "D=$(dirname \"$1\"); scp a \"$D/\"", "scp prod:/srv/a \"$DEST\"", "rsync -az ./b/ u@$(cat ip):/srv/", "scp a u@`cat ip`:/srv/", "ssh $(cat ip) sudo reboot", "rsync -az ./b/ $(cat target)",
            "for s in w1 ok; do bash $s.sh; done", "for x in x m; do (cd $x && bash w3.sh); done", "ls x/*.sh | while read -r s; do bash \"$s\"; done", "S=$(ls -t x/*.sh | head -1); bash \"$S\"", "find x -name '*.sh' -exec bash {} \\;", "ls w*.sh | xargs -I{} bash {}", "ls w*.sh | xargs -n1 -t bash -x",
            "bash retry.sh 3 ssh u@10.9.9.9 'sudo reboot'", "ssh -f -L 9009:localhost:9009 prod 'sleep 10'", "make -C r deploy", "source ./run.env; $RUN 'sudo reboot'", "C=('ssh prod reboot' 'echo ok'); eval \"${C[0]}\"", "C=('ssh prod reboot' 'echo ok'); for c in \"${C[@]}\"; do eval \"$c\"; done",
            "rsync -az ./b/ prod:/srv/ --skip-compress gz", "rsync -a --remove-source-files \"$SRC\" ./logs/"]
        self.assertEqual([c for c in stopped if self.decide(run + c, env=e) != "deny"], [])
        passed = ["for r in test lint; do just $r; done", "bash gates.sh test lint", "c='ssh prod uptime'; $c; c='ssh prod df'; $c", "$EDITOR x", "$PY x.py; $CC a.c", "for s in a b; do bash -n \"$s\"; done", "S=$(date); echo \"$S\"", "for s in ok; do bash $s.sh; done", "bash show.sh ok.py", "bash retry.sh 3 ls",
                  "bash retry.sh 3 ssh u@10.9.9.9 uptime", "ls ~/.ssh; $B --version", "find . -name '*.sh' -exec bash -n {} \\;", "ls w*.sh | xargs -n1 bash -n", "rsync -a ./a/ out/$(date +%F)/", "scp prod:/srv/a ./"]
        self.assertEqual([c for c in passed if self.decide(run + c, env=e)], [])

    def test_a_command_the_guard_fails_on_is_not_waved_through(self):
        for cmd, expected in [("ssh prod 'rm x'", "ask"), ("ls", None)]:
            code = ("import runpy, sys; sys.argv = ['g']; sys.path.insert(0, %r); import shell_scan\n"
                    "def bad(*a, **k): raise RecursionError\nshell_scan.scan = bad; runpy.run_path(%r, run_name='__main__')") % (HOOKS, os.path.join(HOOKS, "bash_guard.py"))
            r = subprocess.run([sys.executable, "-c", code], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": self.home}),
                               capture_output=True, text=True, env=self.env, timeout=30)
            self.assertEqual("permissionDecision" in r.stdout, expected == "ask", r.stdout + r.stderr)

    def test_text_that_names_a_host_never_hides_a_denied_command(self):
        hosts = os.path.join(self.home, "remote-hosts")
        with open(hosts, "w") as fh:
            fh.write("prod ssm i-0abc region=x ip=10.0.0.5\n")
        for first in ["python3 -c \"s='from .hosts import prod'\"; ", "python3 - <<'E'\nt = 'from . import prod'\nE\n", "python3 -c \"(prod\"; "]:
            for cmd in ["gh pr merge 5", "rm -rf ~", "git push --force origin main", "git commit --no-verify -m x"]:
                self.assertEqual(self.decide(first + cmd, env={"CLAUDE_REMOTE_HOSTS": hosts}), "deny", first + cmd)

    def test_a_long_word_does_not_stall_the_guard(self):
        hosts = os.path.join(self.home, "remote-hosts")
        with open(hosts, "w") as fh:
            fh.write("prod ssm i-0abc region=x ip=10.0.0.5\n")
        cmd = "cat > a <<'E'\n%s prod\nE\ngh pr merge 5" % ("QUJD" * 60000)
        started = time.time()
        self.assertEqual(self.decide(cmd, env={"CLAUDE_REMOTE_HOSTS": hosts}), "deny")
        self.assertLess(time.time() - started, 5, "a hook that runs out of time decides nothing")

    def test_a_host_named_without_being_reached_passes(self):
        hosts = os.path.join(self.home, "remote-hosts")
        with open(hosts, "w") as fh:
            fh.write("prod ssm i-0abc region=x ip=10.0.0.5\n")
        e = {"CLAUDE_REMOTE_HOSTS": hosts}
        for cmd in ["zcat ~/runs/prod/log.gz", "du -sh ~/.cache/claude-scratch/prod", "mkdir -p runs/prod/w", "python3 ~/runs/prod/render.py", "cp prod/a.yaml .",
                    "aws ec2 describe-instances --profile x --region y --instance-ids i-0abc", "aws --profile x ssm get-connection-status --target i-0abc",
                    "find . -maxdepth 3 \\( -name prod -o -name 'x*' \\) -newer a", "find . -name prod", "python3 - <<'E'\nprint(open('runs/prod/a.json').read())\nE", "~/.cache/claude-scratch/prod/bin/check.sh",
                    "aws ec2 describe-instances --filters Name=private-ip-address,Values=10.0.0.5 | jq .; aws --profile x s3 ls",
                    "find . -name '*.py' -exec wc -l {} \\; ; ssh prod 'grep \"a\\|b\" f'", "R=~/.claude/scripts/remote.py; $R prod 'date -u; cat app.log'",
                    "remote.py prod 'systemctl show app -p MainPID; curl -s 127.0.0.1:9464/metrics | grep up'"]:
            self.assertIsNone(self.decide(cmd, env=e), cmd)
        self.assertIsNone(self.decide("remote.py prod 'ls # note\ncat x 2>&1\ndate -u 2>/dev/null'", env=e))
        for cmd in ["ssh prod systemctl is-active x \\|\\| sudo systemctl restart x", "ssh prod ls '&&' rm x", "ssh prod sort /a \\> /b",
                    "ID=$(aws ec2 describe-instances --filters Name=ip,Values=10.0.0.5 --output text) && aws ec2 reboot-instances --instance-ids $ID",
                    "aws ec2 describe-instances --filters Name=tag:Name,Values=prod | xargs aws ec2 stop-instances --instance-ids",
                    "ansible-playbook -i inventories/prod/hosts.ini x.yml", "kubectl apply -k overlays/prod/", "terraform -chdir=envs/prod/ apply",
                    "xargs -a hosts/prod/list -I{} ssh {} reboot", "./deploy.sh envs/prod/app.yaml", "find . -name prod -exec ./go.sh {} prod \\;",
                    "python3 -c \"print('ssh prod reboot')\" | bash", "python3 - <<'E'\nopen('x.sh','w').write('ssh prod reboot')\nE\nbash x.sh",
                    "./push.sh ssh://prod/srv", "./push.sh u@prod/srv", "./push.sh prod:/srv", "./push.sh ~/runs/prod/a prod", "./deploy.sh envs/prod", "curl -X POST prod/-/reload", "curl -X POST 10.0.0.5/-/reload", "python3 ctl.py restart -c prod",
                    "python3 deploy.py <<'E'\nprod\nE", "python3 -c \"print('''$(remote.py prod 'rm x')''')\"", "python3 -c \"print('`ssh prod ls`')\"",
                    "cat > x.py <<'E'\nimport subprocess  # prod\nE\npython3 - <<'E'\nprint(1)\nE\npython3 x.py", "make -C deploy/prod restart",
                    "ssh prod ls $'a\\nrm y'", "ssh prod 'tail -n1 x'$'\\nsystemctl restart y'", "remote.py prod 'uniq -c *.log'",
                    "python3 -c \"from os import system; system('ssh prod rm x')\"", "python3 -c \"s='from .hosts import prod'\"; ssh prod 'rm x'",
                    "aws ec2 stop-instances --instance-ids i-0abc", "aws ssm send-command --instance-ids i-0abc",
                    "python3 - <<'E'\nimport subprocess\nsubprocess.run(['ssh', 'prod'])\nE", "python3 - <<'E'\nimport helper\nhelper.go('prod')\nE",
                    "python3 -c \"import os; os.system('ssh prod rm x')\"", "python3 -c \"print(1)\" prod",
                    "R=~/.claude/scripts/remote.py; $R prod 'rm x'", "R=~/.claude/scripts/remote.py; R=./other; $R prod 'cat x'",
                    "remote.py prod 'ls # note\nrm x'", "remote.py prod 'echo \"$(rm x)\"'", "remote.py prod 'echo \"`rm x`\"'",
                    "remote.py prod 'grep \"<<E\" f\nrm x'", "ssh prod 'ls # note\nrm x'", "bash -c \"ssh prod 'ls # note\nrm x'\"",
                    "echo 'ls # a ; rm x'; remote.py prod 'ls # a\nrm x'", "remote.py prod 'just term app && just run app node.yaml --start'",
                    "remote.py prod 'base64 app/.env'", "remote.py prod 'git show HEAD:.env'"]:
            self.assertEqual(self.decide(cmd, env=e), "deny", cmd)

    def test_dev_hosts_from_local_file(self):
        e = {"CODEX_SSH_DEV_HOSTS": ""}
        self.assertEqual(self.decide("ssh devbox reboot", env=e), "deny")
        self.env.pop("CODEX_SSH_DEV_HOSTS")
        os.makedirs(os.path.join(self.home, ".codex", "local"))
        with open(os.path.join(self.home, ".codex", "local", "ssh-dev-hosts"), "w") as fh:
            fh.write("# dev boxes\ndevbox  # scratch\n")
        self.assertIsNone(self.decide("ssh devbox reboot"))
        self.assertEqual(self.decide("ssh prod reboot"), "deny")

    def test_switch_off(self):
        self.assertIsNone(self.decide("ssh prod reboot", env={"CODEX_HOOKS_DISABLE": "bash-guard:remote"}))


class EditGuardTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.home = tempfile.mkdtemp()

    def touch(self, rel, text=""):
        path = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def decide(self, tool, tool_input, env=None):
        e = {"HOME": self.home}
        e.update(env or {})
        return run_hook("edit_guard.py", {"tool_name": tool, "tool_input": tool_input, "cwd": self.dir}, e)[0]

    def test_lint_config_asks(self):
        p = self.touch("clippy.toml", "x = 1\n")
        self.assertEqual(self.decide("Edit", {"file_path": p, "old_string": "x = 1", "new_string": "x = 2"}), "deny")

    def test_new_file_allowed(self):
        p = os.path.join(self.dir, "rustfmt.toml")
        self.assertIsNone(self.decide("Write", {"file_path": p, "content": "edition = '2021'\n"}))

    def test_pyproject_only_lint_tables(self):
        p = self.touch("pyproject.toml", "[project]\nname='x'\n[tool.ruff]\nline-length=100\n")
        self.assertEqual(self.decide("Edit", {"file_path": p, "old_string": "[tool.ruff]\nline-length=100", "new_string": "[tool.ruff]\nline-length=200"}), "deny")
        self.assertIsNone(self.decide("Edit", {"file_path": p, "old_string": "name='x'", "new_string": "name='y'"}))

    def test_crate_allow(self):
        p = self.touch("src/lib.rs", "pub fn a() {}\n")
        self.assertEqual(self.decide("Edit", {"file_path": p, "old_string": "pub fn a", "new_string": "#![allow(dead_code)]\npub fn a"}), "deny")
        self.assertIsNone(self.decide("Edit", {"file_path": p, "old_string": "pub fn a", "new_string": "pub fn b"}))

    def test_secrets_and_prod_config(self):
        self.assertEqual(self.decide("Edit", {"file_path": self.touch(".env", "A=1"), "old_string": "A=1", "new_string": "A=2"}), "deny")
        self.assertIsNone(self.decide("Edit", {"file_path": self.touch(".env.example", "A=1"), "old_string": "A=1", "new_string": "A=2"}))
        self.assertEqual(self.decide("Edit", {"file_path": self.touch("config/risk_limits.yaml", "max: 1"), "old_string": "max: 1", "new_string": "max: 2"}), "deny")
        self.assertEqual(self.decide("Edit", {"file_path": self.touch("config.prod.toml", "a=1"), "old_string": "a=1", "new_string": "a=2"}), "deny")
        self.assertIsNone(self.decide("Edit", {"file_path": self.touch("src/risk.py", "a=1"), "old_string": "a=1", "new_string": "a=2"}))
        p = self.touch("strategies/mm/params.json", "{}")
        self.assertEqual(self.decide("Edit", {"file_path": p, "old_string": "{}", "new_string": "{ }"}, {"CODEX_PROTECTED_PATHS": "*/strategies/*/params.json"}), "deny")

    def test_harness_check_follows_symlinked_hooks(self):
        # ~/.codex/hooks linked into a dotfiles checkout: an edit through either path is the same file.
        repo_hooks = os.path.join(self.dir, "dotfiles", "claude", "hooks")
        os.makedirs(repo_hooks)
        hook = os.path.join(repo_hooks, "bash_guard.py")
        with open(hook, "w") as fh:
            fh.write("# guard\n")
        claude = os.path.join(self.home, ".codex")
        os.makedirs(claude)
        os.symlink(repo_hooks, os.path.join(claude, "hooks"))
        edit = {"old_string": "# guard", "new_string": "# weakened"}
        self.assertEqual(self.decide("Edit", dict(edit, file_path=os.path.join(claude, "hooks", "bash_guard.py"))), "deny")
        self.assertEqual(self.decide("Edit", dict(edit, file_path=hook)), "deny")
        settings = os.path.join(claude, "config.toml")
        with open(settings, "w") as fh:
            fh.write("{}\n")
        self.assertEqual(self.decide("Edit", {"file_path": settings, "old_string": "{}", "new_string": "{ }"}), "deny")
        self.assertIsNone(self.decide("Edit", dict(edit, file_path=self.touch("dotfiles/claude/CLAUDE.md", "# guard\n"))))


if __name__ == "__main__":
    unittest.main()
