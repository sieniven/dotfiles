"""Tests for format_tracker.py and stop_gate.py.

Run: python3 -m unittest discover -s claude/hooks/tests -v
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOOKS)
from format_tracker import rust_edition  # noqa: E402

# rustfmt-clean under edition 2024 only: 2021 sorts the `use` list
# `{hash_map::Entry, BTreeMap, HashMap}` and cannot parse a let chain.
USES_2024 = (
    "use std::collections::{BTreeMap, HashMap, hash_map::Entry};\n\n"
    "pub type T<'a> = (BTreeMap<u8, u8>, HashMap<u8, u8>, Entry<'a, u8, u8>);\n"
)
LET_CHAIN = (
    "pub fn f(a: Option<u8>) -> bool {\n    if let Some(x) = a\n        && x > 1\n    {\n"
    "        return true;\n    }\n    false\n}\n"
)


def user(text):
    return {"type": "user", "message": {"role": "user", "content": text}}


def tool(name, inp, tid="x"):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}}


def result(tid, text="", error=False):
    """The tool_result Claude Code records for a call: is_error is True for a failed one."""
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tid, "content": text, "is_error": error}]}}


def say(text):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


class StopGateTest(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp()
        self.state = tempfile.mkdtemp()
        self.env = dict(os.environ, CLAUDE_HOOK_STATE_DIR=self.state)
        for var in ("CLAUDE_HOOKS_DISABLE", "CLAUDE_HOOKS", "CLAUDE_HOOKS_OBSERVE", "CLAUDE_HOOKS_ENFORCE",
                    "CLAUDE_GATE_LOG", "CLAUDE_VERIFY_PATTERNS"):
            self.env.pop(var, None)
        self.transcript = os.path.join(tempfile.mkdtemp(), "t.jsonl")

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def read(self, path):
        with open(path) as fh:
            return fh.read()

    def hook(self, script, payload):
        r = subprocess.run([sys.executable, os.path.join(HOOKS, script)], input=json.dumps(payload),
                           capture_output=True, text=True, env=self.env, timeout=60)
        self.assertNotIn("internal error", r.stderr, r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else {}

    def stop(self, entries, **kw):
        with open(self.transcript, "w") as fh:
            for e in entries:
                fh.write(json.dumps(e) + "\n")
        p = {"session_id": "s1", "cwd": self.repo, "transcript_path": self.transcript, "stop_hook_active": False}
        p.update(kw)
        return self.hook("stop_gate.py", p)

    def test_unverified_code_edit_blocks(self):
        p = self.write("src/lib.rs", "pub fn a() {}\n")
        out = self.stop([user("change a"), tool("Edit", {"file_path": p, "old_string": "a", "new_string": "b"}), say("Done.")])
        self.assertEqual(out.get("decision"), "block")
        self.assertIn("lib.rs", out["reason"])

    def test_verified_after_last_edit_passes(self):
        p = self.write("src/lib.rs", "pub fn a() {}\n")
        for cmd in ["cargo check -p x", "cd crates && ./scripts/run-tests.sh core", "python3 -m pytest -q",
                    "python3 -W error::ResourceWarning -m unittest discover -s t"]:
            out = self.stop([user("change a"), tool("Edit", {"file_path": p, "new_string": "b"}), tool("Bash", {"command": cmd}), say("Done.")])
            self.assertNotIn("decision", out, cmd)

    def test_running_a_repos_pre_commit_check_verifies(self):
        p = self.write("src/lib.rs", "pub fn a() {}\n")
        for cmd in ["git hook run pre-commit", "git -C repo hook run pre-commit", ".git/hooks/pre-commit",
                    "bash .githooks/pre-commit", "pre-commit run --all-files", "just pre-commit", "make pre-commit",
                    "npm run pre-commit", "pnpm pre-commit"]:
            out = self.stop([user("x"), tool("Edit", {"file_path": p, "new_string": "b"}), tool("Bash", {"command": cmd}), say("Done.")])
            self.assertNotIn("decision", out, cmd)
        for cmd in ["cat .git/hooks/pre-commit", "pre-commit install", "ls .git/hooks", "git commit -m x"]:
            out = self.stop([user("x"), tool("Edit", {"file_path": p, "new_string": "b"}), tool("Bash", {"command": cmd}), say("Done.")])
            self.assertEqual(out.get("decision"), "block", cmd)

    def test_check_before_edit_does_not_count(self):
        p = self.write("src/lib.rs", "pub fn a() {}\n")
        out = self.stop([user("x"), tool("Bash", {"command": "cargo check"}), tool("Edit", {"file_path": p, "new_string": "b"}), say("Done.")])
        self.assertEqual(out.get("decision"), "block")

    def test_custom_runner_pattern_and_agents(self):
        p = self.write("src/lib.rs", "pub fn a() {}\n")
        self.env["CLAUDE_VERIFY_PATTERNS"] = r"\bntr\b"
        out = self.stop([user("x"), tool("Edit", {"file_path": p, "new_string": "b"}), tool("Bash", {"command": "ntr -p x"}), say("ok")])
        self.assertNotIn("decision", out)
        out = self.stop([user("x"), tool("Edit", {"file_path": p, "new_string": "b"}), tool("Agent", {"subagent_type": "verifier"}), say("ok")])
        self.assertNotIn("decision", out)

    def test_acknowledged_unverified_passes(self):
        p = self.write("src/lib.rs", "pub fn a() {}\n")
        out = self.stop([user("x"), tool("Edit", {"file_path": p, "new_string": "b"}), say("Changed it; this is unverified because the runner is down.")])
        self.assertNotIn("decision", out)

    def test_docs_only_and_previous_turn_pass(self):
        md = self.write("README.md", "x")
        self.assertNotIn("decision", self.stop([user("x"), tool("Edit", {"file_path": md, "new_string": "y"}), say("Done.")]))
        rs = self.write("src/lib.rs", "pub fn a() {}\n")
        out = self.stop([user("x"), tool("Edit", {"file_path": rs, "new_string": "y"}), say("unverified"), user("thanks"), say("np")])
        self.assertNotIn("decision", out)

    def test_stop_hook_active_never_blocks(self):
        p = self.write("src/lib.rs", "pub fn a() {}\n")
        out = self.stop([user("x"), tool("Edit", {"file_path": p, "new_string": "b"}), say("Done.")], stop_hook_active=True)
        self.assertNotIn("decision", out)

    def gate_log(self):
        path = os.path.join(self.state, "gate.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as fh:
            return [(e["check"], e["outcome"]) for e in map(json.loads, fh)]

    def edited(self):
        p = self.write("src/lib.rs", "pub fn a() {}\n")
        return [user("change a"), tool("Edit", {"file_path": p, "new_string": "b"})]

    def test_a_failed_check_does_not_verify(self):
        run = [tool("Bash", {"command": "cargo test -p x"}, "t1"), result("t1", "test result: FAILED. 1 failed", error=True)]
        out = self.stop(self.edited() + run + [say("Done.")])
        self.assertEqual(out.get("decision"), "block")
        self.assertIn("failed", out["reason"])
        self.assertIn("cargo test -p x", out["reason"])
        self.assertEqual(self.gate_log(), [("stop-gate:verify", "block")])

    def test_a_later_passing_check_verifies(self):
        run = [tool("Bash", {"command": "cargo test"}, "t1"), result("t1", "FAILED", error=True),
               tool("Bash", {"command": "cargo test"}, "t2"), result("t2", "ok. 3 passed")]
        self.assertNotIn("decision", self.stop(self.edited() + run + [say("Done.")]))
        # One green check after the last edit is enough, even if another one failed after it.
        mixed = [tool("Bash", {"command": "cargo check"}, "t1"), result("t1", "Finished"),
                 tool("Bash", {"command": "cargo test"}, "t2"), result("t2", "FAILED", error=True)]
        self.assertNotIn("decision", self.stop(self.edited() + mixed + [say("Done.")]))
        self.assertEqual(self.gate_log(), [])

    def test_a_failed_check_that_is_not_a_verify_command_changes_nothing(self):
        run = [tool("Bash", {"command": "cargo check"}, "t1"), result("t1", "Finished"),
               tool("Bash", {"command": "ls nope"}, "t2"), result("t2", "No such file", error=True)]
        self.assertNotIn("decision", self.stop(self.edited() + run + [say("Done.")]))

    def test_saying_the_check_is_failing_passes(self):
        run = [tool("Bash", {"command": "pytest -q"}, "t1"), result("t1", "1 failed", error=True)]
        for reply in ["test_fill still fails: the venue double returns no ack.", "The build is broken on the feature branch; not fixed here.",
                      "It does not pass yet.", "Left unverified: the runner refused the target."]:
            self.assertNotIn("decision", self.stop(self.edited() + run + [say(reply)]), reply)
        # "failing" excuses a check that failed, never one that was not run.
        self.assertEqual(self.stop(self.edited() + [say("The old test was failing; fixed.")]).get("decision"), "block")

    def test_an_unseen_outcome_counts_as_run(self):
        # A background command's result arrives later: the transcript holds no failure to act on.
        run = [tool("Bash", {"command": "cargo test", "run_in_background": True}, "t1")]
        self.assertNotIn("decision", self.stop(self.edited() + run + [say("Done.")]))

    def test_a_failed_verifying_agent_does_not_verify(self):
        run = [tool("Agent", {"subagent_type": "implementer"}, "a1"), result("a1", "agent could not start", error=True)]
        self.assertEqual(self.stop(self.edited() + run + [say("Done.")]).get("decision"), "block")
        ok = [tool("Agent", {"subagent_type": "quant-trading-backtest-reviewer"}, "a1"), result("a1", "UPHELD")]
        self.assertNotIn("decision", self.stop(self.edited() + ok + [say("Done.")]))

    def test_observe_mode_logs_and_does_not_block(self):
        self.env["CLAUDE_HOOKS_OBSERVE"] = "stop-gate:verify"
        self.assertNotIn("decision", self.stop(self.edited() + [say("Done.")]))
        self.assertEqual(self.gate_log(), [("stop-gate:verify", "would-block")])

    def test_a_second_miss_is_logged_as_a_let_through(self):
        turn = self.edited() + [say("Done."), {"type": "user", "isMeta": True, "message": {"role": "user", "content": "Stop hook feedback:\n[stop-gate] You changed code"}}]
        self.assertNotIn("decision", self.stop(turn + [say("All good.")], stop_hook_active=True))
        self.assertEqual(self.gate_log(), [("stop-gate:verify", "let-through")])
        # Feedback recorded without the meta flag still belongs to the same turn.
        turn[-1].pop("isMeta")
        self.stop(turn + [say("All good.")], stop_hook_active=True)
        self.assertEqual(self.gate_log(), [("stop-gate:verify", "let-through")] * 2)

    def test_doing_what_the_gate_asked_is_not_a_let_through(self):
        ran = [tool("Bash", {"command": "cargo check"}, "t1"), result("t1", "Finished")]
        self.assertNotIn("decision", self.stop(self.edited() + [say("Done.")] + ran + [say("Checked.")], stop_hook_active=True))
        self.assertNotIn("decision", self.stop(self.edited() + [say("Done."), say("This is unverified: no runner.")], stop_hook_active=True))
        self.assertEqual(self.gate_log(), [])

    def test_odd_transcript_lines_never_switch_the_gate_off(self):
        # The hook fails open, so a line it cannot read must be skipped, not thrown on:
        # an exception here would end the turn unchecked.
        odd = [
            "a bare string", 7, None, [],
            {"type": "assistant"}, {"type": "assistant", "message": None},
            {"type": "assistant", "message": {"content": "a plain string reply"}},
            {"type": "assistant", "message": {"content": [None, "s", {"type": "text"}, {"type": "tool_use", "name": "Agent", "input": None}]}},
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "id": "b0", "input": {"command": None}}]}},
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Edit", "id": "e0", "input": {"file_path": None, "edits": [None, {"new_string": None}]}}]}},
            {"type": "user", "isMeta": True, "message": {"content": None}},
            {"type": "user", "isMeta": True, "message": {"content": ["just a string", 5, None, {"type": "text"}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "b0", "content": 42, "is_error": "yes"}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "e0", "content": [{"type": "image"}, "s", None]}]}},
        ]
        for extra in odd:
            for active in (False, True):
                out = self.stop([user("change a"), extra] + self.edited()[1:] + [extra, say("Done.")], stop_hook_active=active)
                self.assertEqual(out.get("decision"), None if active else "block", extra)
        self.assertEqual(self.gate_log().count(("stop-gate:verify", "let-through")), len(odd))

    # -- stop-gate:needs ---------------------------------------------------

    REPORT = "READY-FOR-PAPER (rung 3)\nNEEDS: quant-trading-code-reviewer \u2014 src/quote.rs, src/risk.rs\n\n**What changed** ..."

    def needs(self, entries, reply="Done.", enforce=True, **kw):
        os.makedirs(os.path.join(self.repo, ".claude", "agents"), exist_ok=True)
        for name in ("quant-trading-code-reviewer", "quant-trading-developer"):
            with open(os.path.join(self.repo, ".claude", "agents", name + ".md"), "w") as fh:
                fh.write("---\nname: %s\n---\n" % name)
        self.env.pop("CLAUDE_HOOKS_ENFORCE", None)
        if enforce:
            self.env["CLAUDE_HOOKS_ENFORCE"] = "stop-gate:needs"
        return self.stop([user("build the quoter")] + entries + [say(reply)], **kw)

    def developer(self, report=None, tid="d1"):
        return [tool("Agent", {"subagent_type": "quant-trading-developer", "prompt": "build it"}, tid), result(tid, report or self.REPORT)]

    def test_an_owed_review_starts_in_observe_mode(self):
        self.assertNotIn("decision", self.needs(self.developer(), enforce=False))
        self.assertEqual(self.gate_log(), [("stop-gate:needs", "would-block")])

    def test_an_owed_review_blocks_once_enforced(self):
        out = self.needs(self.developer())
        self.assertEqual(out.get("decision"), "block")
        self.assertIn("NEEDS: quant-trading-code-reviewer \u2014 src/quote.rs, src/risk.rs", out["reason"])
        self.assertEqual(self.gate_log(), [("stop-gate:needs", "block")])

    def test_running_the_named_agent_afterwards_settles_it(self):
        review = [tool("Agent", {"subagent_type": "quant-trading-code-reviewer"}, "r1"), result("r1", "PASS")]
        self.assertNotIn("decision", self.needs(self.developer() + review))
        # A review that ran before the report does not answer it.
        self.assertEqual(self.needs(review + self.developer()).get("decision"), "block")

    def test_naming_the_owed_agent_in_the_reply_settles_it(self):
        reply = "Built; the quant-trading-code-reviewer review of src/quote.rs is still owed."
        self.assertNotIn("decision", self.needs(self.developer(), reply=reply))

    def test_report_shapes(self):
        blocks = [{"type": "text", "text": "**Verdict**: NEEDS-WORK\n- **NEEDS:** `quant-trading-code-reviewer` - src/a.rs"}]
        self.assertEqual(self.needs(self.developer(blocks)).get("decision"), "block")
        for quiet in [
            "ROOT CAUSE FOUND\nNEEDS-EVIDENCE: journalctl -u node --since today",  # a debugger's evidence request
            "Put `NEEDS: quant-trading-code-reviewer \u2014 <files>` on the line after the Verdict.",  # prose about the format
            "NEEDS: no-such-agent \u2014 anything",  # names nothing installed
            "NEEDS: <agent> \u2014 <scope>",
        ]:
            self.assertNotIn("decision", self.needs(self.developer(quiet)), quiet)

    def test_only_subagent_reports_are_read(self):
        read = [tool("Read", {"file_path": "notes.md"}, "f1"), result("f1", self.REPORT)]
        self.assertNotIn("decision", self.needs(read))

    def test_a_background_agents_notification_is_read(self):
        note = {"type": "user", "isMeta": True, "message": {"role": "user", "content": [
            {"type": "text", "text": "<task-notification>\n<result>\n" + self.REPORT + "\n</result>\n</task-notification>"}]}}
        started = [tool("Agent", {"subagent_type": "quant-trading-developer", "run_in_background": True}, "d1"), result("d1", "started")]
        self.assertEqual(self.needs(started + [note]).get("decision"), "block")
        review = [tool("Agent", {"subagent_type": "quant-trading-code-reviewer"}, "r1"), result("r1", "PASS")]
        self.assertNotIn("decision", self.needs(started + [note] + review))

    def test_background_agents_are_collected(self):
        started = [user("x"), tool("Agent", {"subagent_type": "explorer", "run_in_background": True}, "b1"),
                   result("b1", "Async agent launched.\nagentId: a385e0d89979f62a6 (use SendMessage)")]
        done = {"type": "user", "isMeta": True, "message": {"role": "user", "content": [
            {"type": "text", "text": "<task-notification>\n<task-id>a385e0d89979f62a6</task-id>\n<result>found</result>\n</task-notification>"}]}}
        self.env.pop("CLAUDE_HOOKS_ENFORCE", None)
        self.assertNotIn("decision", self.stop(started + [say("Kicked it off, done.")]))
        self.env["CLAUDE_HOOKS_ENFORCE"] = "stop-gate:background"
        out = self.stop(started + [say("Kicked it off, done.")])
        self.assertEqual(out.get("decision"), "block")
        self.assertIn("explorer", out["reason"])
        self.assertNotIn("decision", self.stop(started + [say("The explorer is still running; I will report when it is back.")]))
        self.assertNotIn("decision", self.stop(started + [done, say("It found the file.")]))

    def test_an_owed_review_from_an_earlier_turn_is_out_of_scope(self):
        self.assertNotIn("decision", self.needs(self.developer() + [say("built"), user("thanks")]))

    def test_debug_leftovers(self):
        p = self.write("src/lib.rs", "pub fn a() {\n    dbg!(1);\n}\n")
        out = self.stop([user("x"), tool("Edit", {"file_path": p, "new_string": "    dbg!(1);"}), tool("Bash", {"command": "cargo check"}), say("Done.")])
        self.assertEqual(out.get("decision"), "block")
        self.assertIn("src/lib.rs:2", out["reason"])
        doc = self.write("src/gate.py", '"""Flags breakpoint() and dbg!( leftovers."""\nx = 1\n')
        out = self.stop([user("x"), tool("Write", {"file_path": doc, "content": self.read(doc)}), tool("Bash", {"command": "ruff check"}), say("Done.")])
        self.assertNotIn("decision", out)
        py = self.write("src/app.py", "def f():\n    breakpoint()\n")
        out = self.stop([user("x"), tool("Edit", {"file_path": py, "new_string": "    breakpoint()"}), tool("Bash", {"command": "ruff check"}), say("Done.")])
        self.assertEqual(out.get("decision"), "block")
        t = self.write("tests/it.rs", "fn t() { dbg!(1); }\n")
        out = self.stop([user("x"), tool("Edit", {"file_path": t, "new_string": "dbg!(1);"}), tool("Bash", {"command": "cargo check"}), say("Done.")])
        self.assertNotIn("decision", out)

    @unittest.skipUnless(shutil.which("rustfmt"), "rustfmt not installed")
    def test_formats_only_previously_clean_files(self):
        clean = self.write("src/clean.rs", "pub fn a() {}\n")
        dirty = self.write("src/dirty.rs", "pub fn   a( ) {}\n")
        for p in (clean, dirty):
            self.hook("format_tracker.py", {"session_id": "s1", "cwd": self.repo, "tool_name": "Edit", "tool_input": {"file_path": p}})
        with open(clean, "w") as fh:
            fh.write("pub fn a( ) {}\n")
        out = self.stop([user("x"), tool("Edit", {"file_path": clean, "new_string": "a( )"}), tool("Bash", {"command": "cargo check"}), say("Done.")])
        self.assertEqual(self.read(clean), "pub fn a() {}\n")
        self.assertEqual(self.read(dirty), "pub fn   a( ) {}\n")
        self.assertIn("formatted 1", out.get("systemMessage", ""))

    def workspace_member(self, rel, text):
        """`text` at `rel` in a crate that takes its edition (2024) from the workspace."""
        self.write("Cargo.toml", '[workspace]\nmembers = ["crates/x"]\n\n[workspace.package]\nedition = "2024"\n')
        self.write("crates/x/Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\nedition.workspace = true\n')
        return self.write(os.path.join("crates/x", rel), text)

    @unittest.skipUnless(shutil.which("rustfmt"), "rustfmt not installed")
    def test_new_file_formats_under_workspace_edition(self):
        p = os.path.join(self.repo, "crates/x/src/new.rs")
        self.hook("format_tracker.py", {"session_id": "s1", "cwd": self.repo, "tool_name": "Write", "tool_input": {"file_path": p}})
        self.workspace_member("src/new.rs", USES_2024 + "\npub fn   a( ) {}\n")
        self.stop([user("x"), tool("Write", {"file_path": p, "content": ""}), tool("Bash", {"command": "cargo check"}), say("Done.")])
        self.assertEqual(self.read(p), USES_2024 + "\npub fn a() {}\n")

    @unittest.skipUnless(shutil.which("rustfmt"), "rustfmt not installed")
    def test_let_chain_file_is_tracked_clean_and_formatted(self):
        p = self.workspace_member("src/lib.rs", LET_CHAIN)
        self.hook("format_tracker.py", {"session_id": "s1", "cwd": self.repo, "tool_name": "Edit", "tool_input": {"file_path": p}})
        with open(p, "w") as fh:
            fh.write(LET_CHAIN.replace("return true;", "return   true;"))
        self.stop([user("x"), tool("Edit", {"file_path": p, "new_string": "return   true;"}), tool("Bash", {"command": "cargo check"}), say("Done.")])
        self.assertEqual(self.read(p), LET_CHAIN)

    @unittest.skipUnless(shutil.which("gofmt"), "gofmt not installed")
    def test_gofmt_formats_only_previously_clean_files(self):
        clean = self.write("pkg/clean.go", "package pkg\n\nfunc A() {}\n")
        dirty = self.write("pkg/dirty.go", "package pkg\nfunc   A( ) {}\n")
        for p in (clean, dirty):
            self.hook("format_tracker.py", {"session_id": "s1", "cwd": self.repo, "tool_name": "Edit", "tool_input": {"file_path": p}})
        with open(clean, "w") as fh:
            fh.write("package pkg\n\nfunc   A( ) {}\n")
        out = self.stop([user("x"), tool("Edit", {"file_path": clean, "new_string": "A( )"}), tool("Bash", {"command": "go vet ./..."}), say("Done.")])
        self.assertEqual(self.read(clean), "package pkg\n\nfunc A() {}\n")
        self.assertEqual(self.read(dirty), "package pkg\nfunc   A( ) {}\n")
        self.assertIn("formatted 1", out.get("systemMessage", ""))


class RustEditionTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()

    def manifest(self, rel, text):
        os.makedirs(os.path.join(self.root, rel), exist_ok=True)
        with open(os.path.join(self.root, rel, "Cargo.toml"), "w") as fh:
            fh.write(text)

    def edition(self, rel="crates/x"):
        return rust_edition(os.path.join(self.root, rel, "src", "lib.rs"))

    def test_own_edition(self):
        self.manifest("crates/x", '[package]\nname = "x"\n# edition = "2015"\nedition = "2018"  # pinned\n')
        self.assertEqual(self.edition(), "2018")

    def test_inherited_edition_comes_from_the_workspace_root(self):
        self.manifest("", '[workspace]\nmembers = ["crates/x"]\n\n[workspace.package]\nedition = "2024"\n')
        for form in ("edition.workspace = true", "edition = { workspace = true }"):
            self.manifest("crates/x", '[package]\nname = "x"\n%s\n\n[[bin]]\nname = "x"\n' % form)
            self.assertEqual(self.edition(), "2024", form)
        self.assertEqual(self.edition(""), "2024")

    def test_root_package_is_its_own_workspace(self):
        self.manifest("", '[package]\nname = "r"\nedition.workspace = true\n\n[workspace.package]\nedition = "2024"\n')
        self.assertEqual(self.edition(""), "2024")

    def test_unresolved_edition_falls_back_to_2021(self):
        self.assertEqual(self.edition(), "2021")
        self.manifest("crates/x", '[package]\nname = "x"\nedition.workspace = true\n')
        self.assertEqual(self.edition(), "2021")


if __name__ == "__main__":
    unittest.main()
