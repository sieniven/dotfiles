"""scripts/remote.py: the host file, the refusals, and what each route is handed."""

import base64
import importlib.util
import os
import re
import tempfile
import unittest
from unittest import mock

PATH = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts", "remote.py")
spec = importlib.util.spec_from_file_location("remote", PATH)
remote = importlib.util.module_from_spec(spec)
spec.loader.exec_module(remote)


class RemoteTest(unittest.TestCase):
    def hosts(self, text):
        with tempfile.NamedTemporaryFile("w", delete=False) as fh:
            fh.write(text)
        self.addCleanup(os.unlink, fh.name)
        return fh.name

    def call(self, *argv, asked=True, text="a ssh a-alias ip=10.0.0.1  # live\nb ssm i-0abc region=r profile=p\n", dev=""):
        with mock.patch.object(remote, "HOSTS", self.hosts(text)), mock.patch.object(remote, "DEV_HOSTS", self.hosts(dev)), mock.patch.object(remote.subprocess, "run") as run, \
                mock.patch.object(remote, "ancestors", return_value=[]), mock.patch.object(remote, "was_asked", return_value=asked), \
                mock.patch("sys.stderr"), mock.patch("sys.stdout"):
            run.return_value = mock.Mock(returncode=0, stdout=b"x\r\n")
            return remote.main(list(argv)), run

    def test_ssh_route_sends_one_command_and_no_input(self):
        code, run = self.call("a", "tail -n 5 x")
        argv = run.call_args[0][0]
        self.assertEqual((code, argv[0], argv[-2:]), (0, "ssh", ["a-alias", "tail -n 5 x"]))
        self.assertIn("-n", argv)

    def test_ssm_route_carries_the_command_whole(self):
        code, run = self.call("b", "grep 'a b' \"$HOME/x\"")
        self.assertEqual(code, 0)
        line = run.call_args[0][0][2]
        self.assertIn("--target i-0abc", line)
        self.assertIn("--region r --profile p", line)
        text = remote.ssm_command("grep 'a b' \"$HOME/x\"", "ubuntu")
        self.assertEqual(base64.b64decode(re.search(r"echo (\S+)", text).group(1)).decode(), "grep 'a b' \"$HOME/x\"")

    def test_refusals_run_nothing(self):
        for argv in [(), ("a",), ("c", "ls"), ("a", "ls", "-l"), ("a", " "), ("--root", "a", "ls"), ("-x", "ls")]:
            code, run = self.call(*argv)
            self.assertEqual(code, 2, argv)
            run.assert_not_called()

    def test_a_write_goes_out_only_when_asked_for(self):
        writes = ["rm x", "touch x", "systemctl restart app", "cat x > y", "ls; reboot", "cat x\nrm x", "$(rm x)", "sudo tee x", "curl -X POST 127.0.0.1:9000/stop",
                  "curl 127.0.0.1:9000/control/stop", "just term app", "python3 -c 'x'", "bash x.sh", "cat \"$F\" | sh"]
        for command in writes:
            for host in ("a", "b"):
                code, run = self.call(host, command)
                self.assertEqual(code, 3, command)
                run.assert_not_called()
                for flags in [["--write"]] + ([["--root", "--write"]] if host == "b" else []):
                    code, run = self.call(*flags, host, command)
                    self.assertEqual(code, 0, command)
                    run.assert_called_once()
        self.assertEqual(self.call("--root", "b", "rm x")[0], 3, "root is not a word for a write")
        self.assertEqual(self.call("a", "rm x", dev="a  # mine\n")[0], 0)
        with mock.patch.dict(os.environ, {"CLAUDE_SSH_DEV_HOSTS": "a"}):
            self.assertEqual(self.call("a", "rm x")[0], 3)
        for command in ["tail -n 5 x", "journalctl -u app --no-pager | grep -c x", "curl -s 127.0.0.1:9464/metrics"]:
            self.assertEqual(self.call("a", command)[0], 0, command)

    def test_a_flag_nobody_was_asked_about_is_refused(self):
        for flags in (["--write"], ["--root"], ["--root", "--write"]):
            code, run = self.call(*flags, "b", "ls", asked=False)
            self.assertEqual(code, 3)
            run.assert_not_called()
        self.assertEqual(self.call("--write", "a", "rm x", asked=False, dev="a\n")[0], 0)
        shell = "/bin/bash -c source /h/.claude/shell-snapshots/snapshot-bash-x.sh && eval '%s'"
        asked = lambda lines, env=(), flags=("--write",): remote.was_asked(flags, lines, dict(env), lambda: False)
        self.assertTrue(asked([shell % "remote.py --write a x", "claude"]))
        self.assertTrue(asked(["bash -c f", shell % "f() { remote.py \"$@\"; }; f --write a x", "claude"]))
        self.assertFalse(asked(["bash w.sh --write remote.py", shell % "bash w.sh", "claude"]), "a script holds it")
        self.assertFalse(asked([shell % "remote.py --write a x", "claude"], flags=("--write", "--root")))
        self.assertFalse(asked(["python3 w.py", "tmux new -d remote.py --write", "systemd"], {"CLAUDECODE": "1"}))
        self.assertFalse(asked(["sh -c remote.py --write a x", "tmux", "systemd"]), "no agent, and nobody at a terminal")
        self.assertTrue(asked(["bash -lc remote.py --write a x", "/usr/bin/codex exec"]))
        self.assertFalse(asked(["bash w.sh", "bash -lc ./w.sh", "/usr/bin/codex exec"]))
        self.assertFalse(asked([shell % "pytest --rootdir=. test_remote.py; bash w.sh", "claude"], flags=("--root",)))
        self.assertFalse(remote.was_asked(["--write"], ["bash w.sh", "tmux new-session -t x"], {}, lambda: True), "an agent can type there")
        self.assertTrue(remote.was_asked(["--write"], ["-bash", "sshd"], {}, lambda: True), "a person answers at the terminal")

    def test_without_the_reader_nothing_is_a_read(self):
        with mock.patch.object(remote.importlib.util, "spec_from_file_location", side_effect=OSError("gone")):
            code, run = self.call("a", "ls")
        self.assertEqual(code, 3)
        run.assert_not_called()

    def test_bad_host_file_is_refused(self):
        for text in ["a ftp x\n", "a ssm mybox\n", "a ssh\n", "a ssh -oProxyCommand=x\n", "a ssh x y\n"]:
            code, run = self.call("a", "ls", text=text)
            self.assertEqual(code, 2, text)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
