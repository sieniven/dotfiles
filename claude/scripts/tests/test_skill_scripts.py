"""Tests for the scripts bundled with the debugging skills.

Run: python3 -m unittest discover -s claude/scripts/tests
"""
import contextlib
import glob
import importlib.util
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SKILLS = os.path.join(ROOT, "skills")
FIXTURES = os.path.join(SKILLS, "skill-comply", "fixtures", "engine-middleware-debugger")


def load(skill, name):
    path = os.path.join(SKILLS, skill, "scripts", name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(module, argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = module.main(argv)
    return code, out.getvalue()


class SignatureTables(unittest.TestCase):
    def setUp(self):
        self.triage = load("engine-middleware-debugging", "node_triage")
        self.rows, self.stamps = self.triage.load_signatures()

    def test_rows_load_from_every_area(self):
        prefixes = {r["id"].split("-")[0] for r in self.rows}
        self.assertTrue({"eng", "node", "cs", "apex", "dbn", "mock"} <= prefixes, prefixes)
        self.assertGreater(len(self.rows), 100)

    def test_ids_are_unique(self):
        ids = [r["id"] for r in self.rows]
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_row_is_complete(self):
        for row in self.rows:
            for key in ("level", "target", "match", "class", "means", "usual cause", "next check", "at"):
                self.assertTrue(row.get(key), "%s lacks %s" % (row["id"], key))
            self.assertIn(row["class"], ("fault", "degraded", "benign", "edge"), row["id"])
            self.assertIn(row["level"], ("info", "warn", "error"), row["id"])
            self.assertTrue(row["target"].startswith("pgd::"), row["id"])
            self.assertRegex(row["at"], r"^crates/[\w/.-]+\.rs:\d+$", row["id"])

    def test_no_table_row_was_dropped_by_a_stray_pipe(self):
        for path in glob.glob(os.path.join(SKILLS, "engine-middleware-debugging", "references", "signatures-*.md")):
            with open(path, encoding="utf-8") as fh:
                written = sum(1 for line in fh if self.triage.ROW_ID.match(line.strip("| \n").split("|")[0].strip()) and line.startswith("|"))
            loaded = sum(1 for r in self.rows if r["file"] == os.path.basename(path))
            self.assertEqual(written, loaded, path)

    def test_one_stamp_across_the_tables(self):
        self.assertEqual(len(self.stamps), 1, self.stamps)


class Triage(unittest.TestCase):
    def setUp(self):
        self.triage = load("engine-middleware-debugging", "node_triage")

    def out(self, case, *extra):
        code, text = run(self.triage, ["triage", os.path.join(FIXTURES, case, "node.log")] + list(extra))
        self.assertEqual(code, 0)
        return text

    def test_outage_past_the_dwell(self):
        text = self.out("outage-dwell-stop")
        self.assertIn("[fault] eng-conn-down-page", text)
        self.assertIn("stopped: cause=connectivity_down source=Mock resumes=false", text)
        self.assertIn("[fault] rests-with-open-orders", text)
        self.assertIn("mock-venue", text)
        self.assertNotIn("VERSION:", text)

    def test_killed_run_has_no_exit_sequence_and_tool_run_is_not_a_crash(self):
        text = self.out("killed-no-exit")
        self.assertIn("[fault] no-exit-sequence", text)
        self.assertIn("tool-run", text)
        self.assertNotIn("died-silently", text)

    def test_drain_timeout_behind_a_clean_exit(self):
        text = self.out("drain-timeout")
        self.assertIn("[fault] eng-drain-timeout", text)
        self.assertIn("clean-exit-after-drain-timeout", text)

    def test_boot_refusal(self):
        text = self.out("missing-store")
        self.assertIn("[fault] node-launch-failed", text)
        self.assertIn("mock-venue", text)
        self.assertIn("exit 1: launch failed", text)

    def test_benign_runs_raise_no_fault(self):
        for case in ("clean-run", "blip-benign", "rejects-silent"):
            text = self.out(case)
            self.assertNotIn("[fault]", text, case)
            self.assertIn("info-only", text, case)

    def test_signatures_lookup(self):
        code, text = run(self.triage, ["signatures", "--id", "eng-drain-timeout"])
        self.assertEqual(code, 0)
        self.assertIn("drain timed out with orders still open", text)


class Digest(unittest.TestCase):
    def setUp(self):
        self.digest = load("log-analysis", "logdigest")
        self.log = os.path.join(FIXTURES, "outage-dwell-stop", "node.log")

    def test_summary(self):
        code, text = run(self.digest, ["summary", self.log])
        self.assertEqual(code, 0)
        self.assertIn("27 records", text)
        self.assertIn("first error:", text)
        self.assertIn("pgd::alert::alerts", text)

    def test_window_by_line_and_follow(self):
        code, text = run(self.digest, ["window", self.log, "--line", "17", "--before", "1s", "--after", "1s"])
        self.assertEqual(code, 0)
        self.assertIn("Running -> Stopping", text)
        self.assertNotIn("starting engine", text)
        code, text = run(self.digest, ["follow", self.log, "--id", "Mock"])
        self.assertIn("connectivity source moved", text)

    def test_baseline_shows_only_what_is_new(self):
        good = os.path.join(FIXTURES, "blip-benign", "node.log")
        code, text = run(self.digest, ["templates", self.log, "--baseline", good, "--min-level", "warn"])
        self.assertEqual(code, 0)
        self.assertIn("book gapped", text)
        self.assertNotIn("did not resolve", text)

    def test_other_formats(self):
        parse = self.digest.parse_line
        self.assertEqual(parse("2026-11-25 12:57:34,706 - mm.quoter - WARNING - stale book")[2:4], (3, "mm.quoter"))
        self.assertEqual(parse('{"timestamp":"2026-11-25T12:57:34Z","level":"error","target":"x::y","fields":{"message":"boom"}}')[2:], (4, "x::y", "boom"))
        self.assertEqual(parse("mm-1  | 2026-11-25T12:57:34.1Z  INFO a::b: hello k=1")[3:], ("a::b", "hello k=1"))
        self.assertIsNone(parse("   at frame 3"))


class Catalogue(unittest.TestCase):
    def test_call_sites_are_parsed(self):
        catalog = load("engine-middleware-debugging", "log_catalog")
        src = 'tracing::warn!(\n    target: crate::trace::OMS,\n    cid = rec.cid().get(),\n    waited_ms = x,\n    "a request has waited on the venue past the bound",\n);'
        args = catalog.call_args(src, src.index("(") + 1)
        self.assertEqual(args[0], "target: crate::trace::OMS")
        self.assertEqual(catalog.literal(args[-1]), "a request has waited on the venue past the bound")
        self.assertEqual(catalog.strip_comments("a // b\nc")[:2], "a ")


if __name__ == "__main__":
    unittest.main()
