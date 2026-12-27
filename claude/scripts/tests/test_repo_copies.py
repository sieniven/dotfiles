"""Tests for repo_copies.py: drift between the harness and repositories' copies.

Run: python3 -m unittest discover -s claude/scripts/tests
"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = importlib.util.spec_from_file_location("repo_copies", os.path.join(os.path.dirname(HERE), "repo_copies.py"))
rc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rc)

SKILL = ".claude/skills/x/SKILL.md"
AGENT = ".claude/agents/a.md"
BRANCH = "trunk"


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = {
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "HOME": self.tmp,
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
        }
        patcher = unittest.mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CLAUDE_REPO_COPIES", None)
        self.root = os.path.join(self.tmp, "dev", "dotfiles")
        os.makedirs(os.path.join(self.root, "claude"))
        self.repo = os.path.join(self.tmp, "dev", "engine", "engine-middleware")
        self.lock = os.path.join(self.root, "claude", "repo-copies.lock.json")

    def git(self, *args):
        subprocess.run(["git", "-C", self.repo] + list(args), check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def write(self, base, rel, text):
        path = os.path.join(base, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)

    def harness(self, rel, text):
        self.write(os.path.join(self.root, "claude"), rel.replace(".claude/", "", 1), text)

    def commit(self, files):
        if not os.path.isdir(os.path.join(self.repo, ".git")):
            os.makedirs(self.repo)
            self.git("init", "-q")
            self.git("checkout", "-q", "-b", BRANCH)
        for rel, text in files.items():
            self.write(self.repo, rel, text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "c")

    def run_main(self, *extra, **kw):
        argv = ["--root", self.root, "--ref", kw.get("ref", BRANCH)] + list(extra)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = rc.main(argv)
        return code, out.getvalue()

    def empty_lock(self):
        self.write(self.root, "claude/repo-copies.lock.json", "{}\n")

    def accept_all(self):
        self.assertEqual(self.run_main("--accept")[0], 0)

    def lock_data(self):
        with open(self.lock) as fh:
            return json.load(fh)


class RepoCopies(Fixture):
    def test_identical_pair_passes_with_default_discovery(self):
        self.commit({SKILL: "same\n"})
        self.harness(SKILL, "same\n")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertIn("1 pairs, 1 identical", out)

    def test_accepted_difference_passes(self):
        self.commit({SKILL: "repo\n"})
        self.harness(SKILL, "harness\n")
        self.accept_all()
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertIn("1 accepted", out)

    def test_repo_side_drift(self):
        self.commit({SKILL: "repo\n"})
        self.harness(SKILL, "harness\n")
        self.accept_all()
        self.commit({SKILL: "repo2\n"})
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("changed since accepted: repo side", out)
        self.assertIn("show %s:%s | diff -" % (BRANCH, SKILL), out)

    def test_harness_side_drift(self):
        self.commit({SKILL: "repo\n"})
        self.harness(SKILL, "harness\n")
        self.accept_all()
        self.harness(SKILL, "harness2\n")
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("changed since accepted: harness side", out)

    def test_both_sides_drift(self):
        self.commit({SKILL: "repo\n"})
        self.harness(SKILL, "harness\n")
        self.accept_all()
        self.commit({SKILL: "repo2\n"})
        self.harness(SKILL, "harness2\n")
        self.assertIn("repo and harness side", self.run_main()[1])

    def test_never_accepted_difference(self):
        self.commit({AGENT: "repo\n"})
        self.harness(AGENT, "harness\n")
        self.empty_lock()
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("never accepted", out)
        self.assertIn(AGENT, out)

    def test_without_a_lock_differences_are_counted_not_failed(self):
        self.commit({SKILL: "repo\n", AGENT: "same\n"})
        self.harness(SKILL, "harness\n")
        self.harness(AGENT, "same\n")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertIn("nothing accepted yet: 1 of 2 pairs differ", out)
        self.assertIn("--accept", out)
        self.assertNotIn("DRIFT", out)
        self.assertNotIn(SKILL, out)
        self.assertFalse(os.path.exists(self.lock))

    def test_list_shows_each_difference_with_its_diff_command(self):
        self.commit({SKILL: "repo\n"})
        self.harness(SKILL, "harness\n")
        code, out = self.run_main("--list")
        self.assertEqual(code, 0, out)
        self.assertIn("DIFFERS engine-middleware %s" % SKILL, out)
        self.assertIn("show %s:%s | diff -" % (BRANCH, SKILL), out)

    def test_stale_lock_entry(self):
        self.commit({SKILL: "repo\n"})
        self.harness(SKILL, "harness\n")
        self.accept_all()
        os.remove(os.path.join(self.root, "claude", "skills", "x", "SKILL.md"))
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("STALE engine-middleware %s" % SKILL, out)

    def test_missing_repository_is_skipped(self):
        code, out = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("not found", out)
        self.assertIn("nothing checked", out)

    def test_missing_ref_is_skipped(self):
        self.commit({SKILL: "same\n"})
        code, out = self.run_main(ref="nope")
        self.assertEqual(code, 0)
        self.assertIn("no ref nope", out)

    def test_partial_run_checks_found_and_skips_missing(self):
        self.commit({SKILL: "repo\n"})
        self.harness(SKILL, "harness\n")
        self.empty_lock()
        code, out = self.run_main("--repo", self.repo, "--repo", os.path.join(self.tmp, "absent"))
        self.assertEqual(code, 1)
        self.assertIn("skipped", out)
        self.assertIn("1 repositories skipped", out)

    def test_accept_writes_lock_and_keeps_unchecked_repositories(self):
        self.commit({SKILL: "repo\n", AGENT: "same\n"})
        self.harness(SKILL, "harness\n")
        self.harness(AGENT, "same\n")
        self.write(self.root, "claude/repo-copies.lock.json", json.dumps({"other": {"p": {"repo": "1", "harness": "2"}}}))
        self.accept_all()
        data = self.lock_data()
        self.assertEqual(set(data), {"other", "engine-middleware"})
        self.assertEqual(set(data["engine-middleware"]), {SKILL})
        self.assertEqual(set(data["engine-middleware"][SKILL]), {"repo", "harness"})
        with open(self.lock) as fh:
            self.assertTrue(fh.read().endswith("}\n"))
        self.assertEqual(self.run_main()[0], 0)

    def test_working_tree_changes_are_ignored(self):
        self.commit({SKILL: "same\n"})
        self.harness(SKILL, "same\n")
        self.write(self.repo, SKILL, "edited, uncommitted\n")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertIn("1 identical", out)

    def test_file_held_by_one_side_is_not_compared(self):
        self.commit({SKILL: "repo\n", ".claude/rules/only-repo.md": "r\n"})
        self.harness(".claude/agents/only-harness.md", "h\n")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertIn("0 pairs", out)

    def test_env_variable_and_flag_precedence(self):
        self.commit({SKILL: "same\n"})
        self.harness(SKILL, "same\n")
        os.environ["CLAUDE_REPO_COPIES"] = os.pathsep.join([self.repo, os.path.join(self.tmp, "absent")])
        self.assertIn("1 pairs", self.run_main()[1])
        code, out = self.run_main("--repo", os.path.join(self.tmp, "absent"))
        self.assertIn("nothing checked", out)

    def test_skip_reason(self):
        code, out = self.run_main("--skip-reason")
        self.assertEqual(code, 0)
        self.assertIn("no repository to check", out)
        self.commit({SKILL: "repo\n"})
        self.harness(SKILL, "harness\n")
        code, out = self.run_main("--skip-reason")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("nothing accepted yet: 1 of 1 pairs differ"), out)
        self.empty_lock()
        code, out = self.run_main("--skip-reason")
        self.assertEqual((code, out), (0, ""))

    def test_skip_reason_from_the_command_line(self):
        env = dict(os.environ, CLAUDE_REPO_COPIES=os.path.join(self.tmp, "absent"))
        proc = subprocess.run([os.sys.executable, rc.__file__, "--root", self.root, "--skip-reason"],
                              stdout=subprocess.PIPE, universal_newlines=True, env=env)
        self.assertEqual(proc.returncode, 0)
        self.assertTrue(proc.stdout.startswith("no repository to check"))


if __name__ == "__main__":
    unittest.main()
