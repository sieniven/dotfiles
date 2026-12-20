"""Modes, the decision log, the tests check and scripts/gate_log.py.

Run: python3 -m unittest discover -s codex/hooks/tests -v
"""

import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(os.path.dirname(HOOKS), "scripts", "gate_log.py")
sys.path.insert(0, HOOKS)
import activity  # noqa: E402
from _common import CHECKS, OBSERVE_BY_DEFAULT  # noqa: E402

SWITCHES = ("CODEX_HOOKS", "CODEX_HOOKS_DISABLE", "CODEX_HOOKS_OBSERVE", "CODEX_HOOKS_ENFORCE", "CODEX_GATE_LOG")


class Base(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp()
        self.home = tempfile.mkdtemp()
        self.dir = tempfile.mkdtemp()
        self.env = {k: v for k, v in os.environ.items() if k not in SWITCHES}
        self.env.update(CODEX_HOOK_STATE_DIR=self.state, HOME=self.home, CODEX_GUARD_DIRECT_TESTS="0")

    def hook(self, script, payload, **env):
        r = subprocess.run([sys.executable, os.path.join(HOOKS, script)], input=json.dumps(payload),
                           capture_output=True, text=True, env=dict(self.env, **env), timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("internal error", r.stderr, r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else {}

    def decision(self, out):
        h = out.get("hookSpecificOutput") or {}
        return h.get("permissionDecision"), h.get("permissionDecisionReason", "")

    def log(self):
        path = os.path.join(self.state, "gate.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as fh:
            return [(e["check"], e["outcome"]) for e in map(json.loads, fh)]

    def touch(self, rel, text):
        path = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)
        return path


class ModeAndLogTest(Base):
    def bash(self, command, **env):
        payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": self.dir, "session_id": "s-1", "turn_id": "t-1"}
        return self.decision(self.hook("bash_guard.py", payload, **env))

    def test_mode_resolution(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import _common as c; "
                "print(c.mode('bash-guard:merge'), c.mode('edit-guard:tests'))")

        def modes(**env):
            return subprocess.run([sys.executable, "-c", code, HOOKS], capture_output=True, text=True,
                                  env=dict(self.env, **env), check=True).stdout.split()

        self.assertEqual(modes(), ["enforce", "observe"])
        self.assertEqual(modes(CODEX_HOOKS_ENFORCE="edit-guard:tests"), ["enforce", "enforce"])
        self.assertEqual(modes(CODEX_HOOKS_OBSERVE="bash-guard"), ["observe", "observe"])
        self.assertEqual(modes(CODEX_HOOKS_OBSERVE="edit-guard:tests", CODEX_HOOKS_ENFORCE="edit-guard:tests")[1], "observe")
        self.assertEqual(modes(CODEX_HOOKS_OBSERVE="bash-guard:merge", CODEX_HOOKS_DISABLE="bash-guard:merge")[0], "off")
        self.assertEqual(modes(CODEX_HOOKS="off"), ["off", "off"])

    def test_an_acting_check_logs_and_an_observed_one_lets_the_call_through(self):
        self.assertEqual(self.bash("gh pr merge 5")[0], "deny")
        self.assertIsNone(self.bash("gh pr merge 5", CODEX_HOOKS_OBSERVE="bash-guard:merge")[0])
        self.assertIsNone(self.bash("gh pr merge 5", CODEX_HOOKS_DISABLE="bash-guard:merge")[0])
        self.assertIsNone(self.bash("ls -la")[0])
        self.assertEqual(self.log(), [("bash-guard:merge", "deny"), ("bash-guard:merge", "would-deny")])

    def test_the_log_can_be_switched_off(self):
        self.assertEqual(self.bash("gh pr merge 5", CODEX_GATE_LOG="off")[0], "deny")
        self.assertEqual(self.log(), [])


class TestsCheckTest(Base):
    TEST = "def test_fill():\n    book = Book()\n    assert book.fill(1) == 1\n    assert book.open == 0\n"

    def edit(self, tool, tool_input, **env):
        payload = {"tool_name": tool, "tool_input": tool_input, "cwd": self.dir, "session_id": "s-1", "turn_id": "t-1"}
        return self.decision(self.hook("edit_guard.py", payload, **env))

    def test_starts_in_observe_mode(self):
        p = self.touch("tests/test_book.py", self.TEST)
        self.assertIsNone(self.edit("Edit", {"file_path": p, "old_string": "    assert book.open == 0\n", "new_string": ""})[0])
        self.assertEqual(self.log(), [("edit-guard:tests", "would-ask")])

    def test_enforced_it_asks_for_the_exact_operation(self):
        p = self.touch("tests/test_book.py", self.TEST)
        decision, reason = self.edit("Edit", {"file_path": p, "old_string": "assert book.fill(1) == 1", "new_string": "assert True"},
                                     CODEX_HOOKS_ENFORCE="edit-guard:tests")
        self.assertEqual(decision, "deny")  # Codex cannot prompt: an ask is a deny with a one-use approval
        self.assertIn("removes or rewrites an assertion", reason)
        self.assertIn("authorize.py", reason)
        self.assertEqual(self.log(), [("edit-guard:tests", "ask")])

    def test_a_patch_that_weakens_a_test_is_seen(self):
        self.touch("tests/test_book.py", self.TEST)
        patch = ("*** Begin Patch\n*** Update File: tests/test_book.py\n@@\n     book = Book()\n"
                 "-    assert book.fill(1) == 1\n     assert book.open == 0\n*** End Patch")
        payload = {"tool_name": "apply_patch", "tool_input": {"command": patch}, "cwd": self.dir, "session_id": "s-1", "turn_id": "t-1"}
        self.assertEqual(self.decision(self.hook("edit_guard.py", payload))[0], None)
        self.assertEqual(self.log(), [("edit-guard:tests", "would-ask")])

    def test_adding_lines_new_files_and_plain_code_are_left_alone(self):
        p = self.touch("tests/test_book.py", self.TEST)
        grown = "    assert book.open == 0\n    assert book.filled == 1\n"
        env = {"CODEX_HOOKS_ENFORCE": "edit-guard:tests"}
        self.assertIsNone(self.edit("Edit", {"file_path": p, "old_string": "    assert book.open == 0\n", "new_string": grown}, **env)[0])
        self.assertIsNone(self.edit("Write", {"file_path": os.path.join(self.dir, "tests", "test_new.py"), "content": "def test_x():\n    assert True\n"}, **env)[0])
        src = self.touch("src/book.py", "def fill(n):\n    assert n > 0\n    return n\n")
        self.assertIsNone(self.edit("Edit", {"file_path": src, "old_string": "    assert n > 0\n", "new_string": ""}, **env)[0])
        self.assertEqual(self.log(), [])

    def test_skip_markers_and_expected_output_count(self):
        env = {"CODEX_HOOKS_ENFORCE": "edit-guard:tests"}
        rs = self.touch("tests/fill.rs", "#[test]\nfn fill() {\n    assert_eq!(fill(1), 1);\n}\n")
        self.assertIn("skip or ignore", self.edit("Edit", {"file_path": rs, "old_string": "#[test]\n", "new_string": "#[test]\n#[ignore]\n"}, **env)[1])
        y = self.touch("skills/skill-comply/fixtures/reviewer/case/expected.yaml", "verdict: FAIL\n")
        self.assertIn("fixture or expected output", self.edit("Edit", {"file_path": y, "old_string": "verdict: FAIL", "new_string": "verdict: PASS"}, **env)[1])


class StopGateTest(Base):
    def setUp(self):
        super().setUp()
        self.payload = {"session_id": "thread-one", "turn_id": "turn-one", "cwd": self.dir}
        patcher = mock.patch.dict(os.environ, {"CODEX_HOOK_STATE_DIR": self.state})  # activity.record runs in-process
        patcher.start()
        self.addCleanup(patcher.stop)

    def record(self, **event):
        activity.record(dict(self.payload, **event))

    def edited(self):
        self.record(hook_event_name="UserPromptSubmit", prompt="fix code")
        self.record(hook_event_name="PostToolUse", tool_name="apply_patch",
                    tool_input={"command": "*** Begin Patch\n*** Add File: logic.py\n+x=1\n*** End Patch"}, tool_response={"success": True})

    def check(self, exit_code):
        self.record(hook_event_name="PostToolUse", tool_name="Bash", tool_input={"command": "python3 -m unittest"}, tool_response={"exit_code": exit_code})

    def stop(self, reply="Done.", env=None, **kw):
        return self.hook("stop_gate.py", dict(self.payload, hook_event_name="Stop", last_assistant_message=reply, **kw), **(env or {}))

    def test_a_failed_check_is_named_and_saying_it_fails_is_accepted(self):
        self.edited()
        self.check(1)
        out = self.stop()
        self.assertEqual(out.get("decision"), "block")
        self.assertIn("failed (`python3 -m unittest`)", out["reason"])
        self.assertEqual(self.stop("test_fill still fails; not fixed here."), {})
        self.assertEqual(self.log(), [("stop-gate:verify", "block")])

    def test_no_check_at_all_is_not_excused_by_the_word_failing(self):
        self.edited()
        self.assertEqual(self.stop("The old test was failing; fixed.").get("decision"), "block")

    def test_observe_mode_logs_and_does_not_block(self):
        self.edited()
        self.assertEqual(self.stop(env={"CODEX_HOOKS_OBSERVE": "stop-gate:verify"}), {})
        self.assertEqual(self.log(), [("stop-gate:verify", "would-block")])

    def test_a_second_miss_is_a_let_through_and_a_fixed_one_is_not(self):
        self.edited()
        self.assertEqual(self.stop(stop_hook_active=True), {})
        self.assertEqual(self.log(), [("stop-gate:verify", "let-through")])
        self.check(0)
        self.assertEqual(self.stop(stop_hook_active=True), {})
        self.assertEqual(self.log(), [("stop-gate:verify", "let-through")])


def stamp(days_ago):
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


class GateLogScriptTest(Base):
    def test_counts_by_check_names_the_quiet_ones_and_lists_one(self):
        entries = [("bash-guard:merge", "deny", 0), ("bash-guard:merge", "deny", 30), ("edit-guard:tests", "would-ask", 1),
                   ("stop-gate:verify", "let-through", 2)]
        with open(os.path.join(self.state, "gate.jsonl"), "w") as fh:
            for check, outcome, days in entries:
                fh.write(json.dumps({"ts": stamp(days), "check": check, "outcome": outcome, "session": "s", "cwd": "/w/engine", "detail": "d"}) + "\n")
            fh.write("not json\n")
        run = lambda *args: subprocess.run([sys.executable, SCRIPT] + list(args), capture_output=True, text=True, env=self.env, check=True).stdout
        checks = json.loads(run("--json"))["checks"]
        self.assertEqual((checks["bash-guard:merge"]["acted"], checks["edit-guard:tests"]["would"], checks["edit-guard:tests"]["mode"]), (1, 1, "observe"))
        self.assertEqual(checks["stop-gate:verify"]["let-through"], 1)
        text = run()
        self.assertRegex(text, r"bash-guard:merge\s+enforce\s+1\s+0\s+0")
        self.assertIn("bash-guard:nohup", [l for l in text.splitlines() if l.startswith("quiet: ")][0])
        self.assertEqual(len(run("--check", "bash-guard", "--days", "60").splitlines()), 2)


class RegistryTest(unittest.TestCase):
    """CHECKS is what gate_log.py calls quiet; keep it equal to the ids the hooks use."""

    def test_registry_matches_the_hooks(self):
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
        self.assertEqual(set(CHECKS), ids)
        self.assertEqual(len(CHECKS), len(set(CHECKS)))
        self.assertTrue(OBSERVE_BY_DEFAULT <= set(CHECKS))


if __name__ == "__main__":
    unittest.main()
