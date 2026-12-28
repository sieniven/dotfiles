"""Tests for the checks that enforce hard rules: the global gaps (plain push
to a protected branch, amend, secret reads, the dev-box API, chain
broadcasts), the per-agent rules in agent_policy.py, and workflow_guard.py.

Run: python3 -m unittest discover -s claude/hooks/tests -v
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_guards import HOOKS, GitRepo, run_hook  # noqa: E402

sys.path.insert(0, HOOKS)
import agent_policy  # noqa: E402
from _common import OBSERVE_BY_DEFAULT  # noqa: E402

ENFORCE = {"CLAUDE_HOOKS_ENFORCE": "bash-guard,edit-guard,workflow-guard"}


class Base(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.dir = tempfile.mkdtemp()

    def bash(self, command, agent=None, env=None, cwd=None, enforce=True):
        e = {"HOME": self.home, "CLAUDE_GUARD_DIRECT_TESTS": "0", "CLAUDE_SSH_DEV_HOSTS": "devbox"}
        e.update(ENFORCE if enforce else {})
        e.update(env or {})
        payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd or self.dir}
        if agent:
            payload.update({"agent_type": agent, "agent_id": "a1"})
        return run_hook("bash_guard.py", payload, e)[0]

    def file(self, tool, path, agent=None, env=None, enforce=True, **tool_input):
        # The test's own directories sit under the system temp dir, so the scratch rule gets a stand-in
        # that cannot hold them: on macOS that dir resolves under /private/var/folders/.
        e = {"HOME": self.home, "CLAUDE_AGENT_TMP_DIRS": "/tmp/banned/,/private/tmp/banned/"}
        e.update(ENFORCE if enforce else {})
        e.update(env or {})
        tool_input["file_path"] = path
        payload = {"tool_name": tool, "tool_input": tool_input, "cwd": self.dir}
        if agent:
            payload.update({"agent_type": agent, "agent_id": "a1"})
        return run_hook("edit_guard.py", payload, e)[0]

    def touch(self, rel, text="x\n"):
        path = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)
        return path


class GlobalGapsTest(Base):
    def test_new_checks_only_observe_until_enforced(self):
        for cmd in ["git push origin main", "git commit --amend -m x", "cat .env", "cast send 0xabc 'f()'",
                    "python3 -c 'open(\"https://x/api/workstations/1\")'"]:
            self.assertIsNone(self.bash(cmd, enforce=False), cmd)
        self.assertIsNone(self.file("Read", self.touch(".env"), enforce=False))

    def test_a_secrets_file_is_read_until_the_check_is_named(self):
        # Reading a `.env` or a key file is logged, never stopped, unless CLAUDE_HOOKS_ENFORCE names the check.
        self.assertTrue({"bash-guard:secret-read", "edit-guard:secret-read"} <= OBSERVE_BY_DEFAULT)
        for cmd in ["cat .env", "grep KEY deploy/.env.prod", "head -3 ~/.ssh/id_ed25519", "cat < .env"]:
            self.assertIsNone(self.bash(cmd, enforce=False), cmd)
        for name in (".env", ".env.test", "server.key"):
            self.assertIsNone(self.file("Read", self.touch(name), enforce=False), name)

    def test_a_pattern_or_a_script_is_not_a_file(self):
        # With the check switched on. The first is the one line it has logged: the pattern ends in `.key`.
        for cmd in ["grep 'ALERTS\\|alert.key' crates/monitor/src/lib.rs", "grep -rn id_rsa docs/", "grep -e id_ed25519 -r .",
                    "rg '\\.env' README.md", "sed -n '/\\.env/p' docs/setup.md", "awk '/id_rsa/' notes.txt",
                    "rg -g '*.rs' -g '!*.key' secret", "grep -rn foo --include='*.json' .",
                    # A glob that takes everything in asks for no secrets file: eight such greps ran in one session.
                    "grep -rn dry_run strategy --include='*'", "grep -rn x --include=* .", "rg -g '.*' x"]:
            self.assertIsNone(self.bash(cmd), cmd)
        for cmd in ["sed -n '1,5p' .env", "awk -F= '/KEY/{print $2}' config/.env.local", "grep -F token wallet-keypair.json",
                    "grep -e KEY -e TOKEN .env", "grep -rneKEY .env", "grep -r KEY . --include=.env",
                    "grep -rn SECRET --include '.env*' .", "rg -g '*.key' BEGIN", "rg -g '**/.env*' KEY"]:
            self.assertEqual(self.bash(cmd), "deny", cmd)

    def test_secret_reads_a_second_reader_found(self):
        # A glob that names a secrets file, a file an option reads, words after `--`, a file on standard input.
        for cmd in ["rg -g '.env.production' KEY", "rg -g 'server.key' BEGIN", "grep -rn x --include '*keypair*.json' .",
                    "rg --iglob '.ENV' KEY", "grep -e x -- -f .env", "awk -f .env /dev/null", "cat < .env",
                    "rg --type-add 'k:*.key' -tk BEGIN", "rg --type-add 'e:.env' -te KEY", "rg --glob-case-insensitive -g '.ENV' KEY",
                    "grep KEY < deploy/.env.prod", "zgrep KEY .env", "gawk '{print}' .env", "gawk -i .env 1 /dev/null",
                    # A reader named with a secrets file is denied whatever it would print, as before.
                    "grep -q KEY .env", "grep -e -q -e '' .env", "sed -i 's/^PORT=.*/PORT=8080/' .env"]:
            self.assertEqual(self.bash(cmd), "deny", cmd)
        # The value of an option is not a file, and a program that is no reader may take a file on standard input.
        for cmd in ["rg -d 2 .env src", "grep --group-separator xx .env src", "grep -A 3 .env README.md",
                    "cat .env.example < /dev/null", "some-tool < .env", "timeout 5 grep -rn x src > out.txt",
                    "rg --type-add 'web:*.html,*.css' -tweb x"]:
            self.assertIsNone(self.bash(cmd), cmd)

    def test_the_parser_keeps_a_word_that_is_no_descriptor(self):
        # `5 >` is a word and a redirect, `2>` a descriptor: only the first belongs to the command.
        for cmd in ["timeout 5 > out.txt gh pr merge 1", "gh pr merge 5 > out.txt", "gh pr merge 1 2>&1", "echo ok;gh pr merge 1"]:
            self.assertEqual(self.bash(cmd, enforce=False), "deny", cmd)

    def test_the_devnet_agent_reads_its_env(self):
        self.assertIsNone(self.bash("cat .env", agent="xlayer-devnet"))
        self.assertIsNone(self.file("Read", self.touch(".env"), agent="xlayer-devnet"))

    def test_devbox_api_only_through_the_script(self):
        for cmd in ["python3 -c 'urlopen(\"https://l/api/workstations/7/start\")'", "http POST https://l/api/workstations/7/stop",
                    "curl -X POST https://l/api/workstations/7/start"]:
            self.assertEqual(self.bash(cmd), "deny", cmd)
        for cmd in ["~/.claude/scripts/devbox.py start", "grep -n api/workstations claude/scripts/devbox.py",
                    "git commit -m 'guard api/workstations'"]:
            self.assertIsNone(self.bash(cmd), cmd)

    def test_broadcasts_ask_unless_the_rpc_is_local(self):
        for cmd in ["cast send 0xabc 'f()' --rpc-url https://eth.example", "cast send 0xabc 'f()'",
                    "forge script script/Deploy.s.sol --broadcast --rpc-url $SEPOLIA", "forge create src/A.sol:A --broadcast",
                    "solana program deploy target/deploy/p.so", "anchor deploy --provider.cluster devnet"]:
            self.assertEqual(self.bash(cmd), "ask", cmd)
        for cmd in ["cast send 0xabc 'f()' --rpc-url http://localhost:8545", "cast call 0xabc 'f()'", "forge script script/Deploy.s.sol",
                    "forge test", "ETH_RPC_URL=http://127.0.0.1:8545 cast send 0xabc 'f()'", "solana program deploy -u localhost p.so",
                    "anchor deploy --provider.cluster localnet", "anchor build"]:
            self.assertIsNone(self.bash(cmd), cmd)

    def test_the_auditor_never_broadcasts(self):
        self.assertEqual(self.bash("cast send 0xabc 'f()' --rpc-url https://eth.example", agent="sc-auditor"), "deny")
        self.assertIsNone(self.bash("cast send 0xabc 'f()' --rpc-url http://localhost:8545", agent="sc-auditor"))


class AgentRulesTest(Base):
    def test_subagents_told_not_to_push_cannot(self):
        for cmd in ["git push -u origin feat/x", "cd wt && git push", "gh pr create --title t --body b"]:
            self.assertEqual(self.bash(cmd, agent="implementer"), "deny", cmd)
            self.assertIsNone(self.bash(cmd), cmd)
            self.assertIsNone(self.bash(cmd, agent="xlayer-devnet"), cmd)
        self.assertIsNone(self.bash("git commit -m x", agent="implementer"))

    def test_agents_told_not_to_commit_cannot(self):
        for agent in ("sc-auditor", "verifier", "trading-system-debugger", "engine-middleware-debugger"):
            self.assertEqual(self.bash("git commit -m x", agent=agent), "deny", agent)
        self.assertIsNone(self.bash("git log --oneline -5", agent="verifier"))

    def test_readers_and_debuggers_may_pull_from_a_host(self):
        for agent in ("logs-reader", "trading-system-debugger", "engine-middleware-debugger"):
            self.assertIsNone(self.bash("ssh prod-1 'tail -n 500 /var/log/node.log'", agent=agent), agent)
            self.assertIsNone(self.bash("scp prod-1:/var/log/node.log ./node.log", agent=agent), agent)

    def test_host_changes_ask_from_day_one(self):
        self.assertFalse({"bash-guard:agent-host"} & OBSERVE_BY_DEFAULT)
        for agent in ("host-isolation-implementer", "low-latency-runtime-developer"):
            for cmd in ["sudo reboot", "sysctl -w kernel.timer_migration=0", "sudo sysctl vm.stat_interval=120",
                        "grubby --update-kernel=ALL --args='isolcpus=2-5'", "ssh devbox 'sudo reboot'",
                        "systemctl reboot", "ssh prod-1 'cat /proc/cmdline; sudo grubby --update-kernel=ALL --args=nohz_full=2'"]:
                self.assertEqual(self.bash(cmd, agent=agent, enforce=False), "ask", cmd)
            for cmd in ["sysctl -a", "sysctl kernel.timer_migration", "grubby --info=ALL", "cat /proc/cmdline", "ssh devbox 'sysctl -a'"]:
                self.assertIsNone(self.bash(cmd, agent=agent, enforce=False), cmd)
        self.assertIsNone(self.bash("sysctl -w kernel.timer_migration=0"))
        self.assertIsNone(self.bash("sudo reboot", agent="implementer"))

    def test_an_ask_in_a_subagent_can_be_made_a_deny(self):
        env = {"CLAUDE_SUBAGENT_ASK": "deny"}
        self.assertEqual(self.bash("sudo reboot", agent="host-isolation-implementer", env=env), "deny")
        self.assertEqual(self.bash("git push origin main", env=env), "ask")

    def test_infrastructure_applies_ask(self):
        a = "infrastructure-implementer"
        for cmd in ["aws cloudformation execute-change-set --change-set-name c --stack-name s", "aws --region eu-west-1 cloudformation delete-stack --stack-name s",
                    "aws cloudformation deploy --template-file t.yaml --stack-name s", "terraform apply -auto-approve",
                    "terraform -chdir=env apply", "pulumi up", "cdk deploy Stack"]:
            self.assertEqual(self.bash(cmd, agent=a), "ask", cmd)
            self.assertIsNone(self.bash(cmd), cmd)
        for cmd in ["aws cloudformation deploy --no-execute-changeset --template-file t.yaml --stack-name s", "terraform plan",
                    "aws cloudformation describe-stacks", "aws cloudformation create-change-set --stack-name s --change-set-name c"]:
            self.assertIsNone(self.bash(cmd, agent=a), cmd)

    def test_strategy_deployment_rules(self):
        a = "strategy-deployment-implementer"
        self.assertEqual(self.bash("just control mm watch", agent=a), "deny")
        for cmd in ["just start mm", "just run mm --start", "just control mm trip", "sudo systemctl stop node@mm", "just isolate", "kill -TERM 123"]:
            self.assertEqual(self.bash(cmd, agent=a), "ask", cmd)
        for cmd in ["just logs mm", "timeout 20 just logs mm", "just host-status", "just run-dry mm", "just control mm health", "just cores mm"]:
            self.assertIsNone(self.bash(cmd, agent=a), cmd)

    def test_devnet_goes_through_the_makefile(self):
        a = "xlayer-devnet"
        for cmd in ["polycli loadtest --rpc-url http://localhost:8123", "docker rm -f op-geth", "docker stop op-node", "docker volume rm data"]:
            self.assertEqual(self.bash(cmd, agent=a), "deny", cmd)
        for cmd in ["make stop", "docker ps", "docker logs op-geth --tail 50"]:
            self.assertIsNone(self.bash(cmd, agent=a), cmd)
        self.assertIsNone(self.bash("docker stop op-node"))

    def test_scratch_stays_out_of_tmp(self):
        for path in ("/tmp/banned/probe.rs", "/private/tmp/banned/x.py"):
            self.assertEqual(self.file("Write", path, agent="implementer", content="x"), "ask", path)
            self.assertIsNone(self.file("Write", path, content="x"), path)
            self.assertIsNone(self.file("Write", path, agent="logs-reader", content="x"), path)
        self.assertIsNone(self.file("Write", os.path.join(self.home, ".cache/claude-scratch/p.rs"), agent="implementer", content="x"))

    def test_the_researcher_edits_code(self):
        path = self.touch("strategy/src/signal.py")
        self.assertIsNone(self.file("Edit", path, agent="quant-trading-researcher", old_string="x", new_string="y"))

    def test_the_auditor_only_creates_files(self):
        existing = self.touch("src/Vault.sol")
        self.assertEqual(self.file("Write", existing, agent="sc-auditor", content="x"), "deny")
        self.assertIsNone(self.file("Write", os.path.join(self.dir, "test/AuditVault.t.sol"), agent="sc-auditor", content="x"))
        self.assertIsNone(self.file("Write", existing, content="x"))

    def test_every_named_agent_exists(self):
        agents = os.path.join(os.path.dirname(HOOKS), "agents")
        for name in sorted(agent_policy.AGENTS):
            self.assertTrue(os.path.exists(os.path.join(agents, name + ".md")), name)


class WorkflowGuardTest(Base):
    GOOD = "export const meta = {name: 'x'}\nconst r = await agent(`find ${a}`, {label: 'f', model: 'sonnet'})\nreturn r\n"
    BAD = "export const meta = {name: 'x'}\nawait agent('find (all) of them', {label: 'f'})\nawait agent(p, {model: 'opus'})\n"

    def run_guard(self, tool_input, enforce=True):
        e = {"HOME": self.home}
        e.update(ENFORCE if enforce else {})
        return run_hook("workflow_guard.py", {"tool_name": "Workflow", "tool_input": tool_input, "cwd": self.dir}, e)

    def test_a_call_without_a_model_is_denied_once_enforced(self):
        decision, reason = self.run_guard({"script": self.BAD})
        self.assertEqual(decision, "deny")
        self.assertIn("line 2", reason)
        self.assertIsNone(self.run_guard({"script": self.BAD}, enforce=False)[0])

    def test_scripts_that_name_models_pass(self):
        self.assertIsNone(self.run_guard({"script": self.GOOD})[0])
        self.assertIsNone(self.run_guard({"name": "saved-workflow"})[0])
        self.assertIsNone(self.run_guard({"script": "const agent = makeAgent()\nfunction agent(x) {}\nmyagent('x')\n"})[0])

    def test_a_script_on_disk_is_read(self):
        path = self.touch("wf.js", self.BAD)
        self.assertEqual(self.run_guard({"scriptPath": path})[0], "deny")


if __name__ == "__main__":
    unittest.main()
