"""Tests for scripts/gate_log.py and the check registry it reads.

Run: python3 -m unittest discover -s claude/hooks/tests -v
"""

import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(os.path.dirname(HOOKS), "scripts", "gate_log.py")
sys.path.insert(0, HOOKS)
from _common import CHECKS, OBSERVE_BY_DEFAULT  # noqa: E402


def stamp(days_ago):
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


class GateLogTest(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_HOOKS")}
        self.env["CLAUDE_HOOK_STATE_DIR"] = self.state

    def log(self, lines, name="gate.jsonl"):
        with open(os.path.join(self.state, name), "a") as fh:
            for line in lines:
                fh.write((line if isinstance(line, str) else json.dumps(line)) + "\n")

    def run_script(self, *args):
        r = subprocess.run([sys.executable, SCRIPT] + list(args), capture_output=True, text=True, env=self.env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def entry(self, check, outcome, days_ago=0, **kw):
        return dict({"ts": stamp(days_ago), "check": check, "outcome": outcome, "session": "s", "cwd": "/w/engine", "detail": "d"}, **kw)

    def test_counts_by_check_and_names_the_quiet_ones(self):
        self.log([
            self.entry("bash-guard:merge", "deny"), self.entry("bash-guard:merge", "deny", 2),
            self.entry("bash-guard:remote", "ask"),
            self.entry("edit-guard:tests", "would-ask"),
            self.entry("stop-gate:verify", "block"), self.entry("stop-gate:verify", "let-through"),
            self.entry("bash-guard:merge", "deny", 30),  # outside the window
            "not json", json.dumps(["no", "check"]),
        ])
        data = json.loads(self.run_script("--json"))
        self.assertEqual(data["lines"], 6)
        checks = data["checks"]
        self.assertEqual((checks["bash-guard:merge"]["acted"], checks["bash-guard:remote"]["acted"]), (2, 1))
        self.assertEqual((checks["edit-guard:tests"]["would"], checks["edit-guard:tests"]["mode"]), (1, "observe"))
        self.assertEqual((checks["stop-gate:verify"]["acted"], checks["stop-gate:verify"]["let-through"]), (1, 1))
        self.assertEqual(checks["bash-guard:nohup"], {"acted": 0, "would": 0, "let-through": 0, "last": "", "mode": "enforce"})
        self.assertEqual(json.loads(self.run_script("--json", "--days", "60"))["checks"]["bash-guard:merge"]["acted"], 3)

        text = self.run_script()
        self.assertRegex(text, r"bash-guard:merge\s+enforce\s+2\s+0\s+0")
        self.assertRegex(text, r"edit-guard:tests\s+observe\s+0\s+1\s+0")
        quiet = [l for l in text.splitlines() if l.startswith("quiet: ")][0]
        self.assertIn("bash-guard:nohup", quiet)
        self.assertNotIn("bash-guard:merge", quiet)

    def test_lists_one_check_or_one_hook_and_reads_the_rotated_file(self):
        self.log([self.entry("bash-guard:merge", "deny", 1, detail="older, rotated")], "gate.jsonl.1")
        self.log([self.entry("bash-guard:merge", "deny", detail="newer"), self.entry("stop-gate:verify", "block")])
        lines = self.run_script("--check", "bash-guard:merge").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("older, rotated", lines[0])
        self.assertIn("engine", lines[1])
        self.assertEqual(len(self.run_script("--check", "stop-gate").splitlines()), 1)

    def test_no_log_yet_is_not_an_error(self):
        text = self.run_script()
        self.assertIn("0 line(s)", text)
        self.assertIn("quiet: ", text)

    def test_a_mode_switch_shows_in_the_summary(self):
        self.env["CLAUDE_HOOKS_OBSERVE"] = "bash-guard:nohup"
        self.assertEqual(json.loads(self.run_script("--json"))["checks"]["bash-guard:nohup"]["mode"], "observe")


class RegistryTest(unittest.TestCase):
    """CHECKS is what gate_log.py calls quiet; keep it equal to the ids the hooks use."""

    def used(self):
        ids = set()
        for name, pattern in (("bash_guard.py", r'findings\.add\(\w+, "([a-z-]+)"'), ("edit_guard.py", r'flag\("([a-z-]+)"')):
            with open(os.path.join(HOOKS, name)) as fh:
                text = fh.read()
            hook = re.search(r'^HOOK = "([a-z-]+)"', text, re.M).group(1)
            ids |= {"%s:%s" % (hook, m) for m in re.findall(pattern, text)}
        with open(os.path.join(HOOKS, "stop_gate.py")) as fh:
            ids |= {"stop-gate:%s" % m for m in re.findall(r'problems\.append\(\(HOOK \+ ":([a-z-]+)"', fh.read())}
        with open(os.path.join(HOOKS, "agent_policy.py")) as fh:
            ids |= {"bash-guard:%s" % m for m in re.findall(r'"(agent-[a-z]+)"', fh.read())}
        with open(os.path.join(HOOKS, "workflow_guard.py")) as fh:
            ids |= {"workflow-guard:%s" % m for m in re.findall(r'HOOK \+ ":([a-z-]+)"', fh.read())}
        return ids

    def test_registry_matches_the_hooks(self):
        self.assertEqual(set(CHECKS), self.used())
        self.assertEqual(len(CHECKS), len(set(CHECKS)))
        self.assertTrue(OBSERVE_BY_DEFAULT <= set(CHECKS))

    def test_readme_names_every_check(self):
        with open(os.path.join(HOOKS, "README.md")) as fh:
            readme = fh.read()
        groups = {}
        for hook, body in re.findall(r"`([a-z-]+):\{([a-z,-]+)\}`", readme):
            groups.setdefault(hook, set()).update(body.split(","))
        for check in CHECKS:
            hook, name = check.split(":")
            self.assertIn(name, groups.get(hook, set()), "%s is missing from the README's check ids" % check)


if __name__ == "__main__":
    unittest.main()
