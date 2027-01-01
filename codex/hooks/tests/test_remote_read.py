"""Tests for remote_read.py: what counts as a read on a host that must not change."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import remote_read  # noqa: E402

READS = [
    "tail -n 100 /var/log/app.log | grep -i error", "date -u; systemctl show app -p ActiveState,MainPID --no-pager; ls -la ~/x",
    "systemctl list-units --type=service --state=running --no-pager | grep -iE 'a|b'", "systemctl is-active app",
    "curl -s -m 5 http://127.0.0.1:9464/metrics | grep -v \"^#\" | head", "curl -fsS 'localhost:80/api/x?from=1&to=2'",
    "curl -s \"http://10.0.0.5:9090/api/v1/query\" --data-urlencode \"query=$q\"", "curl -s http://10.0.0.5:9464/metrics",
    "sudo -n journalctl -u x --since '2026-01-01 00:00' --no-pager 2>&1 | wc -l",
    "for d in 1 2; do echo \"$d\"; journalctl -u x --since \"2026-01-$d\" | tail -n 2; done", "if [ -f x ]; then cat x; fi",
    "sed -n 1,40p f", "sed -E 's/[0-9]+/N/g; s/^x +//' f | sort | uniq -c | sort -rn", "sed -n '/a b/,$p' f", "sort -t, -k2,2nr f",
    "awk \"NR%60==1\" f", "awk '{print $1, $NF}' f", "gzip -c f | base64 -w0; echo", "sha256sum f | cut -c1-12", "ls # note\ncat x",
    "cat <(zcat a) 2>/dev/null", "cat x &>/dev/null", "echo \"$(date -u)\" $((1+2))", "git -C ~/r log --oneline -3; git status -sb",
    "nice -n 19 ionice -c3 timeout 90 tail -c 300 f", "ps -eo pid,args", "echo \"12-\\$d\"",
]
NOT_READS = {
    "a write": ["cat x > y", "cat x >> y", "cat x >| y", "cat x &> y", "cat x >&y", "cat x <>y", "cat x 2>y", "cat x | tee y", "ls |& tee y"],
    "another command": ["rm x", "ls; reboot", "ls\nrm x", "ls & rm x", "ls || rm x", "xargs rm", "python3 -c 'x'", "systemctl restart x",
                        "systemctl --no-pager stop x", "systemctl -p X restart x", "just term x", "kill 1", "coproc rm x", "command rm x"],
    "hidden": ["ls # note\nrm x", "echo \"$(rm x)\"", "echo \"`rm x`\"", "echo \"\\$(rm x)\"", "cat $(rm x)", "cat <(rm x)", "echo $((1+$(rm x)))",
               "echo ${x:-$(rm y)}", "(rm x)", "{ rm x; }", "if rm x; then ls; fi", "! rm x", "for x in $(rm y); do ls; done", "'rm' x", "\\rm x",
               "r\"m\" x", "x(){ rm y; }; x", "$x y", "case x in x) rm y;; esac", "cat <<E\nx\nE"],
    "a wrapper": ["sudo -n rm cat", "sudo -u root rm x", "env -u cat rm x", "timeout 5 rm x", "nice rm x", "time rm x", "ls; sudo"],
    "not the command it looks like": ["./cat x", "/tmp/cat x", "PATH=/tmp:$PATH; cat x", "LD_PRELOAD=x cat y"],
    "sed": ["sed -i s/a/b/ f", "sed --in-place s/a/b/ f", "sed -ni p f", "sed -n 's/a/b/w x' f", "sed 's/a/b/e' f", "sed 'w x' f", "sed '1e rm x' f",
            "sed -e p -e 'w f' x", "sed -n \"$x\" f", "sed -f p f"],
    "awk": ["awk 'BEGIN{system(\"rm x\")}'", "awk '{print > \"f\"}' f", "awk '{print | \"sh\"}' f", "awk '{\"rm\" | getline}' f", "awk -f p f", "awk -i inplace 1 f"],
    "an output option": ["sort -o f f", "sort -uo f f", "sort --out=f f", "sort --compress-program=rm x", "uniq a b", "git diff --output=f", "gzip f", "curl -o f 127.0.0.1/"],
    "a clock": ["date -s x", "date 01010000"],
    "git": ["git checkout .", "git stash", "git -c core.pager=x log", "git fetch", "git branch x", "git remote add a b"],
    "curl": ["curl -X POST 127.0.0.1:9009/rpc", "curl -d x 127.0.0.1:9009", "curl --data-urlencode a=b 127.0.0.1:9009/rpc", "curl http://example.com/",
             "curl http://127.0.0.1@example.com/", "curl http://169.254.169.254/latest/", "curl http://10.0.0.5/api/v1/admin/tsdb/delete_series",
             "curl http://10.0.0.5/restart", "curl http://$h/metrics"],
    "without end": ["tail -f x", "tail -5f x", "tail -F x", "tail --follow x", "journalctl -fu x"],
    "the journal": ["journalctl --vacuum-time=1d", "journalctl --rotate", "journalctl --cursor-file=x"],
    "an environment": ["systemctl show x", "systemctl show x -p Environment", "ps auxe"],
}


class RemoteReadTest(unittest.TestCase):
    def test_reads(self):
        for cmd in READS:
            self.assertTrue(remote_read.is_read(cmd), cmd)

    def test_not_reads(self):
        for why, cmds in NOT_READS.items():
            for cmd in cmds:
                self.assertFalse(remote_read.is_read(cmd), "%s: %s" % (why, cmd))

    def test_paths_see_a_file_wherever_it_is_named(self):
        for cmd in ["cat app/.env", "git show HEAD:.env", "tail < .env", "echo \"$(cat .env)\"", "ls # x\ncat .env"]:
            self.assertTrue(any(os.path.basename(p) == ".env" for p in remote_read.paths(cmd)), cmd)

    def test_python_that_cannot_leave_the_machine(self):
        for code in ["import re, json\nprint('prod')", "from pathlib import Path; Path('a').write_text('prod')", "print(1)"]:
            self.assertTrue(remote_read.python_stays_here(code), code)
        for code in ["import subprocess", "import os; os.system('x')", "import json, socket", "from helper import go", "import os as o; o.popen('x')",
                     "__import__('subprocess')", "exec(open('x').read())", "import polars\nimport boto3", "import os; os.execvp('a', b)"]:
            self.assertFalse(remote_read.python_stays_here(code), code)


if __name__ == "__main__":
    unittest.main()
