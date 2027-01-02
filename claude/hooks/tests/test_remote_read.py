"""Tests for remote_read.py: what counts as a read on a host that must not change."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import remote_read  # noqa: E402

READS = [
    "d=$(date +%F); tail -n 5 log.$d", "for f in $(ls /srv); do cat $f; done",
    "tail -n 100 /var/log/app.log | grep -i error", "date -u; systemctl show app -p ActiveState,MainPID --no-pager; ls -la ~/x",
    "systemctl list-units --type=service --state=running --no-pager | grep -iE 'a|b'", "systemctl is-active app",
    "curl -s -m 5 http://127.0.0.1:9464/metrics | grep -v \"^#\" | head", "curl -fsS 'localhost:80/api/nodes/mandate/long?from=1&to=2'",
    "curl -s \"http://10.0.0.5:9090/api/v1/query\" --data-urlencode \"query=$q\"", "curl -s http://10.0.0.5:9464/metrics",
    "sudo -n journalctl -u x --since '2026-01-01 00:00' --no-pager 2>&1 | wc -l",
    "for d in 1 2; do echo \"$d\"; journalctl -u x --since \"2026-01-$d\" | tail -n 2; done", "if [ -f x ]; then cat x; fi",
    "sed -n 1,40p f", "sed -E 's/[0-9]+/N/g; s/^x +//' f | sort | uniq -c | sort -rn", "sed -n '/a b/,$p' f", "sort -t, -k2,2nr f",
    "awk \"NR%60==1\" f", "awk '{print $1, $NF}' f", "gzip -c f | base64 -w0; echo", "sha256sum f | cut -c1-12", "ls # note\ncat x",
    "cat <(zcat a) 2>/dev/null", "cat x &>/dev/null", "echo \"$(date -u)\" $((1+2))", "git -C ~/r log --oneline -3; git status -sb",
    "nice -n 19 ionice -c3 timeout 90 tail -c 300 f", "ps -eo pid,args", "echo \"12-\\$d\"",
    "curl -s -o /dev/null -w '%{http_code}' http://localhost:9464/metrics", "awk '$3>5 {print $1}' f", "find /var/log -name '*.log' -mtime -1",
    "ss -tlnp", "date -d@1700000000", "journalctl -u x --since -12h -n 20", "journalctl -n100 -u x",
    "sort *.log | uniq -c", "cat a.{1,2}", "tail -n +5 x", "tail -5 x", "tail -n 5 $f", "systemctl status 'app*'",
]
NOT_READS = {
    "a look with an option that writes or changes": [
        "zstdcat -o f x.zst", "zstdcat --output-dir-flat=d x.zst", "docker restart x", "docker exec x ls", "docker -H h ps", "docker inspect x", "ip link set x down", "ip a add 1/2 dev x", "ip -b f",
        "ip addr flush x", "dmesg -C", "dmesg -c", "dmesg -n 1", "crontab -r", "crontab f", "crontab", "tmux kill-server", "tmux ls \\; kill-server", "top", "python3 x", "python3 -m json.tool a b", "ldd ./x",
        "curl 127.0.0.1:9009/api/nodes/x/stop", "curl '127.0.0.1:9009/status?cmd=stop'", "set -- a", "PS4='$(rm x)'; set -x; ls", "x='a[$(rm x)]'; echo $((x))", "GREP=rm zgrep x f", "for PS4 in a; do ls; done", "netstat -c"],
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
    "without end": ["tail -f x", "tail -5f x", "tail -F x", "tail --follow x", "journalctl -fu x", "journalctl -fn100 -u x", "journalctl -u x -f"],
    "the journal": ["journalctl --vacuum-time=1d", "journalctl --rotate", "journalctl --cursor-file=x"],
    "a second file or option from a glob or a brace": ["uniq -c /var/log/a/*.log", "uniq a{1,2}.log", "sort {-o,f} g", "sed {-i,p} f", "find /x -{delete,print}"],
    "the first of two outputs": ["curl -s -o /tmp/a -o /dev/null http://localhost:9464/metrics"],
    "an output in a format": ["curl -w '%output{f}' 127.0.0.1/", "curl -w @f 127.0.0.1/"],
    "commands taken for arithmetic": ["n=$((systemctl stop x; ls) | (wc -l)); echo $n", "echo $((a[$(rm x)]))", "echo $((systemctl stop x)\n(ls))"],
    "an evaluated subscript": ["test -v 'a[$(rm x)]'", "printf -v 'a[$(rm x)]' y", "printf -v PATH /tmp/x; ls"],
    "a default that runs": ["echo ${x:-<(rm y)}"],
    "an operand that looks like an option": ["gzip -- -c"],
    "an abbreviated option": ["journalctl --up", "journalctl --se", "journalctl --sm", "journalctl --vac=1d", "systemctl --ho=h status"],
    "find": ["find . -delete", "find . -exec rm {} ;", "find . -fprint f", "find . -execdir rm {} +"],
    "ss": ["ss -K dst 1.2.3.4", "ss -D f"],
    "a print into a file": ["awk '$3>5 {print > \"f\"}' x", "awk '{print \"a;b\" > \"f\"}' x", "awk '/\"/ {print > \"f\"}' x", "awk '{f=1; print $1 > f}' x"],
    "a character bash and Python part words at differently": ["echo x\r# ; rm y", "ls \x0b# ; rm y", "echo x\u00a0# ; rm y", "ls\x00"],
    "a word that grows an option": ["sort \"\"{-o,f} g", "find /x \"\"{-delete,-print}", "find /x {,}-delete", "printf -vPATH /x; ls"],
    "a command inside `${ }`": ["echo ${ rm x; }", "echo ${|rm x; }"],
    "a script that ends where it does not seem to": ["sed 's/[/]/g;/we/p' f", "awk '{print $1, # a;\n $2 > $3}' f"],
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

    def test_quoted_operators(self):
        for text in ["ssh h ls \\; rm x", "ssh h ls '&&' rm x", "ssh h a \\|\\| b", "ssh h a \\> f", 'ssh h a ";" b']:
            self.assertGreater(remote_read.last_quoted_operator(text), 0, text)
        for text in ["ssh h 'ls; x'", "ssh h \"grep 'a\\|b' f\"", "ssh h 'a && b' && c", "ssh h ls # it's \\;", "ssh h grep 'a;b' f"]:
            self.assertEqual(remote_read.last_quoted_operator(text), -1, text)

    def test_dollar_quotes(self):
        for text in ["ls $'a\\nb'", "ls 'x'$'\\n'", "# it's\nls $'a'"]:
            self.assertTrue(remote_read.has_dollar_quotes(text), text)
        for text in ["sed 's/x$'", "grep 'a$' f", "echo \"$x\" '$'", "echo \\$'a'", "# a $'b'"]:
            self.assertFalse(remote_read.has_dollar_quotes(text), text)


if __name__ == "__main__":
    unittest.main()
