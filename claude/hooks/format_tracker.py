#!/usr/bin/env python3
"""PreToolUse(Edit|Write|MultiEdit): remember whether a file was formatted
before Claude first touched it this session.

stop_gate.py formats edited files once at Stop instead of after every edit,
and only files that were already formatted (or new), so it never turns a
small edit into a whole-file formatting diff in a repo that isn't
rustfmt/ruff/gofmt-clean. Rust uses `rustfmt --check`; Python uses
`ruff format --check` only when the project configures ruff; Go uses
`gofmt -l`, which lists an unformatted file instead of failing.
"""

import os
import sys

# A hook loads its sibling modules by file, and takes its own directory off the
# import path: nothing dropped beside the hooks, or put earlier on the path,
# stands in for a module one of them imports.
# Resolved on both sides: ~/.claude/hooks is a link, and Python puts the real directory on the path.
_HERE = os.path.dirname(os.path.realpath(__file__))
if __name__ == "__main__":
    sys.path[:] = [p for p in sys.path if os.path.realpath(p or os.curdir) != _HERE]
import importlib.util  # noqa: E402

for _name in ("_common",):
    if _name not in sys.modules:
        _spec = importlib.util.spec_from_file_location(_name, os.path.join(_HERE, _name + ".py"))
        sys.modules[_name] = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(sys.modules[_name])

import json  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
from _common import enabled, run, state_dir  # noqa: E402

HOOK = "stop-gate"


def state_path(session_id):
    sid = re.sub(r"[^A-Za-z0-9_-]", "", session_id or "nosession")[:64]
    return os.path.join(state_dir("format"), sid + ".json")


def load(session_id):
    try:
        with open(state_path(session_id)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save(session_id, data):
    tmp = state_path(session_id) + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh)
    os.replace(tmp, state_path(session_id))


def find_up(start, names):
    d = os.path.dirname(start)
    while True:
        for n in names:
            p = os.path.join(d, n)
            if os.path.exists(p):
                return p
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def cargo_keys(path: str) -> dict:
    """A Cargo.toml's one-line `key = value` entries as {"table.key": raw value},
    plus every table name. Enough TOML for the edition: tomllib needs 3.11 and
    the hooks run under macOS's 3.9."""
    keys, table = {}, ""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return keys
    for line in lines:
        head = re.match(r"\s*(\[\[?)\s*([^\]]+?)\s*\]", line)
        if head:
            table = None if head.group(1) == "[[" else re.sub(r'[\s"]', "", head.group(2))
            parts = (table or "").split(".")
            for i in range(len(parts) if table else 0):
                keys.setdefault(".".join(parts[: i + 1]), "")
            continue
        kv = re.match(r'\s*([\w.\-" ]+?)\s*=\s*(.*?)\s*(#[^"]*)?$', line)
        if kv and table is not None:
            key = re.sub(r'[\s"]', "", kv.group(1))
            keys[table + "." + key if table else key] = kv.group(2)
    return keys


def rust_edition(path: str) -> str:
    """The edition `cargo fmt` passes for this file's crate: its own, or under
    `edition.workspace = true` the workspace root's `[workspace.package]` one."""
    cargo = find_up(path, ["Cargo.toml"])
    keys = cargo_keys(cargo) if cargo else {}
    edition = keys.get("package.edition", "")
    if keys.get("package.edition.workspace") == "true" or re.match(r"\{\s*workspace\s*=\s*true\s*\}$", edition):
        while cargo and "workspace" not in keys:
            cargo = find_up(os.path.dirname(cargo), ["Cargo.toml"])
            keys = cargo_keys(cargo) if cargo else {}
        edition = ""
    m = re.match(r"""["'](\d{4})["']$""", edition or keys.get("workspace.package.edition", ""))
    return m.group(1) if m else "2021"


def ruff_configured(path):
    cfg = find_up(path, ["ruff.toml", ".ruff.toml", "pyproject.toml"])
    if not cfg:
        return False
    if not cfg.endswith("pyproject.toml"):
        return True
    try:
        with open(cfg, encoding="utf-8", errors="replace") as fh:
            return "[tool.ruff" in fh.read()
    except OSError:
        return False


def formatter(path):
    """Return (check_argv, format_argv) for this file, or None."""
    if path.endswith(".rs") and shutil.which("rustfmt"):
        ed = rust_edition(path)
        return (["rustfmt", "--check", "--edition", ed, path], ["rustfmt", "--edition", ed, path])
    if path.endswith(".py") and shutil.which("ruff") and ruff_configured(path):
        return (["ruff", "format", "--check", "--quiet", path], ["ruff", "format", "--quiet", path])
    if path.endswith(".go") and shutil.which("gofmt"):
        return (["gofmt", "-l", path], ["gofmt", "-w", path])
    return None


def is_clean(check_argv, cwd):
    try:
        r = subprocess.run(check_argv, cwd=cwd, capture_output=True, timeout=20)
        return r.returncode == 0 and not r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return False


def main(payload):
    if not enabled(HOOK + ":format"):
        return
    path = (payload.get("tool_input") or {}).get("file_path")
    if not path:
        return
    cwd = payload.get("cwd") or os.getcwd()
    full = os.path.realpath(os.path.join(cwd, os.path.expanduser(path)))
    fmt = formatter(full)
    if fmt is None:
        return
    sid = payload.get("session_id")
    data = load(sid)
    if full in data:
        return
    data[full] = "new" if not os.path.exists(full) else ("clean" if is_clean(fmt[0], os.path.dirname(full)) else "dirty")
    save(sid, data)


if __name__ == "__main__":
    sys.exit(run(HOOK, main))
