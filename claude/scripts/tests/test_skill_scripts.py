"""Tests for the scripts bundled with the skills.

Run: python3 -m unittest discover -s claude/scripts/tests
"""
import base64
import contextlib
import glob
import gzip
import importlib.util
import io
import json
import os
import shutil
import tempfile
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
        self.rows, self.unparsed = self.triage.load_signatures()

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
            self.assertIn(row["level"], ("debug", "info", "warn", "error"), row["id"])
            self.assertTrue(row["target"].startswith("pgd::"), row["id"])
            self.assertRegex(row["at"], r"^crates/[\w/.-]+\.rs:\d+$", row["id"])

    def test_no_table_row_was_dropped_by_a_stray_pipe(self):
        for path in glob.glob(os.path.join(SKILLS, "engine-middleware-debugging", "references", "signatures-*.md")):
            with open(path, encoding="utf-8") as fh:
                written = sum(1 for line in fh if self.triage.ROW_ID.match(line.strip("| \n").split("|")[0].strip()) and line.startswith("|"))
            loaded = sum(1 for r in self.rows if r["file"] == os.path.basename(path))
            self.assertEqual(written, loaded, path)

    def test_every_table_row_parses(self):
        self.assertEqual(self.unparsed, [])

    def test_one_version_stamp_in_skill_md(self):
        stamp, line = self.triage.load_stamp()
        self.assertRegex(stamp or "", r"^\d+\.\d+\.\d+")
        with open(self.triage.SKILL, encoding="utf-8") as fh:
            self.assertEqual(len(self.triage.STAMP.findall(fh.read())), 1)


class Check(unittest.TestCase):
    """`check` against a stand-in checkout: no call sites, so every row drifts too."""

    def setUp(self):
        self.triage = load("engine-middleware-debugging", "node_triage")
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(os.path.join(self.tmp, "crates"))
        self.stamp, _ = self.triage.load_stamp()

    def checkout(self, version):
        with open(os.path.join(self.tmp, "Cargo.toml"), "w") as fh:
            fh.write('[workspace.package]\nversion = "%s"\n' % version)

    def test_version_mismatch_fails(self):
        self.checkout("0.0.1")
        code, text = run(self.triage, ["check", "--repo", self.tmp])
        self.assertEqual(code, 1)
        self.assertIn("VERSION: SKILL.md:", text)
        self.assertIn("is 0.0.1", text)

    def test_unparseable_row_fails(self):
        self.checkout(self.stamp)
        refs = os.path.join(self.tmp, "references")
        shutil.copytree(self.triage.REFS, refs)
        with open(os.path.join(refs, "signatures-engine.md"), "a", encoding="utf-8") as fh:
            fh.write("\n| id | level | match |\n| --- | --- | --- |\n| eng-broken | warn | a | stray |\n")
        self.triage.REFS = refs
        code, text = run(self.triage, ["check", "--repo", self.tmp])
        self.assertEqual(code, 1)
        self.assertIn("UNPARSED signatures-engine.md:", text)
        self.assertNotIn("VERSION:", text)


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
        self.assertIn("VERSION: the signature tables are true of engine-middleware", text)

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

    def test_engine_failed_is_an_exit_line(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        log = os.path.join(tmp, "node.log")
        with open(log, "w") as fh:
            fh.write('2026-12-07T00:09:36.409496Z  INFO pgd::node::boot: starting engine binary="pgd-node" version="4.0.0" middleware="4.0.0-0123456789ab"\n')
            fh.write("2026-12-07T00:09:37.000000Z ERROR pgd::node::boot: engine failed error=boom\n")
        code, text = run(self.triage, ["triage", log])
        self.assertEqual(code, 0)
        self.assertIn("exit 1: engine failed", text)
        self.assertNotIn("no-exit-sequence", text)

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


@unittest.skipUnless(importlib.util.find_spec("yaml"), "PyYAML is not installed")
class LiveDiff(unittest.TestCase):
    DOCUMENT = """
strategy:
  symbols:
    - name: aaa
      active_at_boot: false
      account: !env ACCOUNT
      pricing: {bps: 1.50, since: 16:00}
      ladder:
        - {size: 1}
        - {size: 2}
    - name: bbb
      pricing: {bps: 2}
"""

    def setUp(self):
        self.diff = load("strategy-deployment", "live_diff")
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.config = [
            {"symbol": "aaa", "tuned": [], "config": {
                "name": "aaa", "active_at_boot": False, "account": "!env ACCOUNT",
                "pricing": {"bps": "1.5", "since": "16:00"}, "ladder": [{"size": "1"}, {"size": "2.0"}]}},
            {"symbol": "bbb", "tuned": [], "config": {"name": "bbb", "pricing": {"bps": "2", "cap": None}}},
        ]
        self.status = [{"symbol": "aaa", "active": False}, {"symbol": "bbb", "active": True}]
        self.windows = [
            {"symbol": "aaa", "quote_wide_utc": {"mon": ["01:00-02:00"]}, "persisted": True},
            {"symbol": "bbb", "quote_wide_utc": {}, "persisted": True},
        ]
        self.kill = 'pgd_risk_kill_switch{exchange="x",symbol="A-1"} 0\npgd_risk_kill_switch{exchange="y",symbol="A-2"} 0\n'

    def write(self, name, text):
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def capture(self, **replaced):
        """As a session returns it: a banner, and base64 wrapped at the terminal's width."""
        text = "Starting session with SessionId: x\n"
        for name, rows in (("config", self.config), ("status", self.status), ("quote_wide", self.windows), ("kill", None)):
            reply = self.kill if name == "kill" else json.dumps({"result": {"reply": {name: rows}}})
            packed = base64.b64encode(gzip.compress(replaced.get(name, reply).encode())).decode()
            text += "@@%s\n%s\n" % (name, "\n".join(packed[i:i + 60] for i in range(0, len(packed), 60)))
        return self.write("capture", text + "@@end\n\nExiting session with sessionId: x.\n")

    def compare(self, *more):
        return run(self.diff, [self.capture(), self.write("node.yaml", self.DOCUMENT), *more])

    def test_equal_values_written_differently_are_the_document(self):
        self.assertEqual(self.compare(), (0, "aaa: as the document\nbbb: as the document\n"))

    def test_a_changed_value_and_a_list_of_another_length_differ(self):
        self.config[0]["config"]["pricing"]["bps"] = "3"
        self.config[0]["config"]["ladder"].pop()
        code, out = self.compare()
        self.assertEqual(code, 1)
        self.assertIn('differs   pricing.bps: live "3", document "1.50"', out)
        self.assertIn("differs   ladder: ", out)

    def test_a_key_on_one_side_alone_is_never_a_match(self):
        del self.config[0]["config"]["pricing"]["since"]
        self.config[1]["config"]["pricing"]["follow"] = False
        code, out = self.compare()
        self.assertEqual(code, 1)
        self.assertIn('differs   pricing.since: live (no key), document "16:00"', out)
        self.assertIn("unstated  pricing.follow: live false", out)
        self.config[0]["config"]["pricing"]["since"] = "16:00"
        self.assertEqual(self.compare()[0], 1, "unstated alone needs reading")

    def test_a_value_set_live_that_the_document_has_no_key_for_differs(self):
        guards = {"drawdown": {"limit": "5"}, "jump": {"enabled": False}}
        self.config[1]["config"]["maker"] = {"rwa": {"guards": guards}}
        self.config[1].update(tuned=["guards"], document={"guards": {"drawdown": None, "jump": {"enabled": True}}})
        code, out = self.compare()
        self.assertEqual(code, 1)
        self.assertIn("differs   maker: ", out)
        self.assertNotIn("unstated", out)

    def test_every_spelling_of_a_yaml_boolean_is_the_switch(self):
        self.status[0]["active"] = True
        for spelling in ("false", "False", "FALSE"):
            document = self.write("node.yaml", self.DOCUMENT.replace("active_at_boot: false", "active_at_boot: " + spelling))
            code, out = run(self.diff, [self.capture(), document])
            self.assertEqual(code, 1, spelling)
            self.assertIn("switch    on now, off after a restart", out)

    def test_a_symbol_switched_on_by_hand_goes_off(self):
        self.status[0]["active"] = True
        code, out = self.compare()
        self.assertEqual(code, 1)
        self.assertIn("switch    on now, off after a restart", out)

    def test_a_symbol_whose_document_leaves_the_switch_out_starts_on(self):
        self.status[1]["active"] = False
        self.assertIn("switch    off now, on after a restart", self.compare()[1])

    def test_a_raise_and_a_tuned_section_are_notes_and_the_override_is_not(self):
        self.status[1].update(day_allowance="25", drawdown_limit="75")
        self.config[1].update(tuned=["pricing"], document={"pricing": {"bps": "9"}})
        code, out = self.compare()
        self.assertEqual(code, 0, out)
        self.assertIn("kept      day_allowance 25, drawdown_limit 75", out)
        self.assertIn("tuned     pricing", out)
        self.status[1]["guards"] = [{"guard": "wide_override", "on": True}]
        code, out = self.compare()
        self.assertEqual(code, 1)
        self.assertIn("override  on now", out)

    def test_windows_are_compared_only_with_the_file_named(self):
        filed = self.write("quote-wide.json", json.dumps({"aaa": {"quote_wide_utc": {"mon": [], "fri": ["03:00-04:00"]}}}))
        self.assertEqual(self.compare()[0], 0)
        code, out = self.compare("--quote-wide", filed)
        self.assertEqual(code, 1)
        self.assertIn('windows   mon: only live ["01:00-02:00"], only in the file []', out)
        self.assertIn('windows   fri: only live [], only in the file ["03:00-04:00"]', out)

    def test_windows_in_no_state_file_are_dropped_even_where_the_file_has_them(self):
        self.windows[0]["persisted"] = False
        filed = self.write("quote-wide.json", json.dumps({"aaa": {"quote_wide_utc": {"mon": ["01:00-02:00"]}}}))
        code, out = self.compare("--quote-wide", filed)
        self.assertEqual(code, 1)
        self.assertIn("windows   the live ones are in no state file", out)

    def test_a_tripped_kill_switch_needs_reading_and_no_series_is_an_error(self):
        self.kill = self.kill.replace('"A-2"} 0', '"A-2"} 1')
        code, out = self.compare()
        self.assertEqual(code, 1)
        self.assertIn('tripped: exchange="y",symbol="A-2"', out)
        self.assertNotIn("A-1", out)
        self.kill = ""
        self.assertEqual(self.compare()[0], 2)

    def test_a_symbol_with_no_status_is_an_error_not_a_match(self):
        self.status.pop()
        self.assertEqual(self.compare()[0], 2)
        self.status.append({"symbol": "bbb"})
        self.assertEqual(self.compare()[0], 2)

    def test_a_symbol_on_one_side_alone_differs(self):
        self.config.pop()
        code, out = self.compare()
        self.assertEqual(code, 1)
        self.assertIn("bbb:\n    differs   only in the document", out)

    def test_an_unreadable_input_is_an_error_not_a_match(self):
        document = self.write("node.yaml", self.DOCUMENT)
        self.assertEqual(run(self.diff, [self.write("empty", "refused\n"), document])[0], 2)
        self.assertEqual(run(self.diff, [self.capture(status='{"error": {"code": 1}}'), document])[0], 2)
        cut = self.capture()
        with open(cut, encoding="utf-8") as fh:
            text = fh.read()
        self.assertEqual(run(self.diff, [self.write("cut", text[:text.index("@@quote_wide") + 30]), document])[0], 2)
        self.assertEqual(run(self.diff, [self.capture(), self.write("other.yaml", "engine: {}\n")])[0], 2)


if __name__ == "__main__":
    unittest.main()
