#!/usr/bin/env python3
"""Run one command on a deployment host by this machine's route to it, ssh or AWS SSM.

    remote.py --list
    remote.py HOST 'COMMAND'
    remote.py --write HOST 'COMMAND'     anything that is not a plain read
    remote.py --root HOST 'COMMAND'      SSM only: as root instead of ubuntu

The route is machine-local, one host per line in ~/.claude/local/remote-hosts:

    live-box  ssh  live-box  ip=10.0.0.5
    live-box  ssm  i-0123456789abcdef0  region=ap-east-1 profile=admin ip=10.0.0.5

Without --write only a read goes out: `hooks/remote_read.py` judges the command as it
stands here, after any shell, script or program that built it, and the rest is refused
with exit 3. `hooks/bash_guard.py` (check `remote`) asks the user wherever it sees
--write or --root. The machine's dev hosts take anything. The command is one argument:
standard input is never sent, and a host not in the file is refused.
"""

import base64
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile

HOSTS = os.environ.get("CLAUDE_REMOTE_HOSTS") or os.path.expanduser("~/.claude/local/remote-hosts")
DEV_HOSTS = os.path.expanduser("~/.claude/local/ssh-dev-hosts")
LIMIT_SECS = 120


def load_hosts(path):
    """name -> (route, target, options) from the machine's host file."""
    hosts = {}
    with open(path, encoding="utf-8") as fh:
        for number, line in enumerate(fh, start=1):
            words = line.split("#", 1)[0].split()
            if not words:
                continue
            if len(words) < 3 or words[1] not in ("ssh", "ssm") or not all("=" in w for w in words[3:]):
                raise ValueError("%s:%d: expected `name ssh|ssm target [key=value ...]`" % (path, number))
            if words[0].startswith("-") or words[2].startswith("-"):
                raise ValueError("%s:%d: a name or target starts with `-`" % (path, number))
            if words[1] == "ssm" and not re.fullmatch(r"i-[0-9a-f]+", words[2]):
                raise ValueError("%s:%d: an ssm target is an instance id" % (path, number))
            hosts[words[0]] = (words[1], words[2], dict(w.split("=", 1) for w in words[3:]))
    return hosts


def dev_hosts():
    """The hosts where anything goes: the machine's file alone, since a script that calls this can set a variable."""
    try:
        with open(DEV_HOSTS, encoding="utf-8") as fh:
            return {line.split("#", 1)[0].strip() for line in fh} - {""}
    except OSError:
        return set()


def is_read(command):
    """The guard's own reader, from the hooks beside this script; without it nothing is known to be a read."""
    path = os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, "hooks", "remote_read.py")
    try:
        spec = importlib.util.spec_from_file_location("remote_read", path)
        reader = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(reader)
        return reader.is_read(command) is True
    except Exception as err:  # noqa: BLE001 - whatever is wrong, nothing is sent
        print("remote.py: cannot judge the command: %s" % err, file=sys.stderr)
        return False


def ssh_argv(target, command):
    return ["ssh", "-n", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ForwardAgent=no",
            "-o", "ClearAllForwardings=yes", target, command]


def ssm_command(command, user):
    """The remote command line: base64 carries the text past SSM's own quoting."""
    text = base64.b64encode(command.encode()).decode()
    return 'timeout %d bash -c "echo %s | base64 -d | sudo -n -u %s bash -l 2>&1"' % (LIMIT_SECS, text, user)


def ssm_argv(target, options, parameters):
    argv = ["aws", "ssm", "start-session", "--target", target, "--document-name", "AWS-StartNonInteractiveCommand",
            "--parameters", "file://" + parameters]
    for key in ("region", "profile"):
        if key in options:
            argv += ["--" + key, options[key]]
    return argv


def run_ssm(target, options, command, user):
    scratch = os.path.expanduser("~/.cache/claude-scratch")
    os.makedirs(scratch, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".json", dir=scratch) as fh:
        json.dump({"command": [ssm_command(command, user)]}, fh)
        fh.flush()
        # The session plugin wants a terminal; util-linux `script` lends it one.
        line = shlex.join(ssm_argv(target, options, fh.name))
        done = subprocess.run(["script", "-qfec", line, "/dev/null"], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, timeout=LIMIT_SECS + 30)
    sys.stdout.write(done.stdout.decode(errors="replace").replace("\r", ""))
    return done.returncode


def main(argv):
    try:
        hosts = load_hosts(HOSTS)
    except (OSError, ValueError) as err:
        print("remote.py: %s" % err, file=sys.stderr)
        return 2
    if argv == ["--list"]:
        for name, (route, target, options) in hosts.items():
            print(name, route, target, *("%s=%s" % kv for kv in options.items()))
        return 0
    user, write = "ubuntu", False
    while argv[:1] in (["--root"], ["--write"]):
        user, write, argv = "root" if argv[0] == "--root" else user, write or argv[0] == "--write", argv[1:]
    if len(argv) != 2 or argv[0].startswith("-") or not argv[1].strip():
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    if argv[0] not in hosts:
        print("remote.py: %s is not in %s" % (argv[0], HOSTS), file=sys.stderr)
        return 2
    route, target, options = hosts[argv[0]]
    if not write and argv[0] not in dev_hosts() and not is_read(argv[1]):
        print("remote.py: not sent to %s: this is not a plain read. Send a simpler read, or, with the user's permission for"
              " this one action, `remote.py --write %s '...'`." % (argv[0], argv[0]), file=sys.stderr)
        return 3
    if route == "ssm":
        return run_ssm(target, options, argv[1], user)
    if user == "root":
        print("remote.py: --root is for an ssm route", file=sys.stderr)
        return 2
    return subprocess.run(ssh_argv(target, argv[1])).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
