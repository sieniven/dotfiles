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

    def call(self, *argv, text="a ssh a-alias ip=10.0.0.1  # live\nb ssm i-0abc region=r profile=p\n"):
        with mock.patch.object(remote, "HOSTS", self.hosts(text)), mock.patch.object(remote.subprocess, "run") as run, \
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

    def test_bad_host_file_is_refused(self):
        for text in ["a ftp x\n", "a ssm mybox\n", "a ssh\n", "a ssh -oProxyCommand=x\n", "a ssh x y\n"]:
            code, run = self.call("a", "ls", text=text)
            self.assertEqual(code, 2, text)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
