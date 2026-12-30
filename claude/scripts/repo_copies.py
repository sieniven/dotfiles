#!/usr/bin/env python3
"""Detect drift between this harness and the copies repositories commit.

Three trading repositories vendor skills, agents and rules under `.claude/`.
A personal skill shadows a repository's skill of the same name, so a stale
harness copy silently states stale facts. This compares, byte for byte:

    <repo>/.claude/skills/<name>/**   with   claude/skills/<name>/**
    <repo>/.claude/agents/<name>.md   with   claude/agents/<name>.md
    <repo>/.claude/rules/<name>.md    with   claude/rules/<name>.md

A file only one side holds is not compared. The repository side is read from a
git ref (default origin/main), never the working tree; the harness side is the
working tree as it stands.

    repo_copies.py                     check the default repositories
    repo_copies.py --ref main          read another ref
    repo_copies.py --repo PATH ...     check these repositories instead
    repo_copies.py --list              also list every pair that differs
    repo_copies.py --accept            record every current difference
    repo_copies.py --skip-reason       print why a check would be skipped

Repositories, by default beside the harness checkout (the parent of `claude/`):
../engine/engine-middleware, ../strategy/strategy-market-maker,
../strategy/strategy-deployment. `CLAUDE_REPO_COPIES` (paths joined with the
OS path separator) replaces them; `--repo` (repeatable) replaces both. A
repository is named by its directory, and that name is the lock key.

A reviewed, accepted difference lives in `claude/repo-copies.lock.json`:
{"<repo>": {"<.claude/...path>": {"repo": "<sha256>", "harness": "<sha256>"}}}.
While that file does not exist, nothing has been accepted: the pairs that
differ are counted, the way to accept them is named (read them with `--list`,
then `--accept`), and the exit is 0; `--skip-reason` says the same, so
`scripts/check` shows the step as SKIP. Once the lock exists, a pair with
different bytes passes only while both hashes still match; the report says
which side changed since. A lock entry whose files no longer both exist is
stale. `--accept` rewrites the entries of the repositories it checked
(identical pairs need none) and keeps those of repositories it could not.
A repository that is missing, or lacks the ref, is skipped with a line.
Exit 1 on drift or a stale entry; otherwise 0.
"""

import argparse
import hashlib
import json
import os
import shlex
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
DEFAULT_REPOS = ("engine/engine-middleware", "strategy/strategy-market-maker", "strategy/strategy-deployment")
DIRS = (".claude/skills", ".claude/agents", ".claude/rules")
LOCK = os.path.join("claude", "repo-copies.lock.json")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(repo, *args):
    return subprocess.run(["git", "-C", repo] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def repo_dirs(root, repos, env):
    if repos:
        return list(repos)
    if env.get("CLAUDE_REPO_COPIES"):
        return [p for p in env["CLAUDE_REPO_COPIES"].split(os.pathsep) if p]
    return [os.path.join(root, "..", p) for p in DEFAULT_REPOS]


def inspect(path, ref):
    """Return (state, repo_path): state is 'ok', 'missing' or 'no-ref'."""
    path = os.path.abspath(path)
    if not os.path.isdir(path) or git(path, "rev-parse", "--git-dir").returncode != 0:
        return "missing", path
    if git(path, "rev-parse", "--verify", "-q", ref + "^{commit}").returncode != 0:
        return "no-ref", path
    return "ok", path


def wanted(rel):
    parts = rel.split("/")
    if len(parts) < 3 or parts[0] != ".claude":
        return False
    if parts[1] == "skills":
        return len(parts) >= 4
    return parts[1] in ("agents", "rules") and len(parts) == 3 and parts[2].endswith(".md")


def pairs(repo, ref, root):
    """Yield (rel, repo_bytes, harness_path, harness_bytes) for files both sides hold."""
    out = git(repo, "ls-tree", "-r", "-z", "--name-only", ref, "--", *DIRS).stdout
    for rel in sorted(out.decode("utf-8", "replace").split("\0")):
        if not rel or not wanted(rel):
            continue
        hpath = os.path.join(root, "claude", *rel.split("/")[1:])
        if not os.path.isfile(hpath):
            continue
        shown = git(repo, "show", "%s:%s" % (ref, rel))
        if shown.returncode != 0:
            continue
        with open(hpath, "rb") as fh:
            yield rel, shown.stdout, hpath, fh.read()


def load_lock(path):
    """The lock as a dict, or None while no lock file exists."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return None
    return data if isinstance(data, dict) else {}


def save_lock(path, lock):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(lock, fh, indent=2, sort_keys=True)
        fh.write("\n")


def verdict(entry, rh, hh):
    """Return None when the lock covers this pair, else why it drifted."""
    if isinstance(entry, dict) and entry.get("repo") == rh and entry.get("harness") == hh:
        return None
    if not isinstance(entry, dict):
        return "never accepted"
    changed = []
    if entry.get("repo") != rh:
        changed.append("repo")
    if entry.get("harness") != hh:
        changed.append("harness")
    return "changed since accepted: " + " and ".join(changed) + " side"


def discover(root, repos, ref):
    """Split the candidate repositories into those holding the ref and skip lines."""
    found, skipped = [], []
    for cand in repo_dirs(root, repos, os.environ):
        state, path = inspect(cand, ref)
        if state == "ok":
            found.append(path)
        else:
            skipped.append("%s: %s" % (path, "not found" if state == "missing" else "no ref " + ref))
    return found, skipped


def diff_command(repo, ref, rel, hpath):
    return "      git -C %s show %s:%s | diff - %s" % (
        shlex.quote(repo), shlex.quote(ref), shlex.quote(rel), shlex.quote(hpath))


def compare(found, ref, root, lock, listing):
    """Judge every pair. Returns (lines, counts, fresh entries per repository)."""
    n = {"pairs": 0, "identical": 0, "differ": 0, "accepted": 0, "drift": 0, "stale": 0}
    lines, fresh = [], {}
    for repo in found:
        name = os.path.basename(repo)
        entries = (lock or {}).get(name)
        entries = entries if isinstance(entries, dict) else {}
        fresh[name], seen = {}, set()
        for rel, rbytes, hpath, hbytes in pairs(repo, ref, root):
            seen.add(rel)
            n["pairs"] += 1
            if rbytes == hbytes:
                n["identical"] += 1
                continue
            n["differ"] += 1
            rh, hh = sha(rbytes), sha(hbytes)
            fresh[name][rel] = {"repo": rh, "harness": hh}
            why = verdict(entries.get(rel), rh, hh) if lock is not None else None
            if why is None:
                n["accepted"] += lock is not None
                if listing:
                    lines += ["DIFFERS %s %s" % (name, rel), diff_command(repo, ref, rel, hpath)]
                continue
            n["drift"] += 1
            lines += ["DRIFT %s %s: %s" % (name, rel, why), diff_command(repo, ref, rel, hpath)]
        for rel in sorted(entries):
            if rel not in seen:
                n["stale"] += 1
                lines.append("STALE %s %s: a file is gone from one side; run --accept or remove the entry" % (name, rel))
    return lines, n, fresh


def unaccepted(n):
    return ("nothing accepted yet: %d of %d pairs differ; read them with `repo_copies.py --list`, "
            "then record them with `repo_copies.py --accept`" % (n["differ"], n["pairs"]))


def accept(lock_path, lock, fresh):
    new_lock = dict(lock or {})
    for name, entries in fresh.items():
        if entries:
            new_lock[name] = entries
        else:
            new_lock.pop(name, None)
    save_lock(lock_path, new_lock)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Detect drift between the harness and repository copies.")
    ap.add_argument("--repo", action="append", help="repository to check (repeatable; replaces the defaults)")
    ap.add_argument("--ref", default="origin/main", help="git ref to read in each repository (default origin/main)")
    ap.add_argument("--root", default=ROOT, help="dotfiles root (default: this checkout)")
    ap.add_argument("--list", action="store_true", help="also list every pair that differs, with its diff command")
    ap.add_argument("--accept", action="store_true", help="record the current differences in the lock file")
    ap.add_argument("--skip-reason", action="store_true", help="print why the check would be skipped, if it would")
    args = ap.parse_args(argv)

    root = os.path.abspath(args.root)
    found, skipped = discover(root, args.repo, args.ref)
    lock_path = os.path.join(root, LOCK)
    lock = load_lock(lock_path)
    if args.skip_reason:
        if not found:
            print("no repository to check (%s)" % "; ".join(skipped))
        elif lock is None:
            print(unaccepted(compare(found, args.ref, root, None, False)[1]))
        return 0

    lines = ["skipped " + s for s in skipped]
    if not found:
        lines.append("nothing checked: no repository found with ref %s" % args.ref)
        print("\n".join(lines))
        return 0

    found_lines, n, fresh = compare(found, args.ref, root, None if args.accept else lock, args.list)
    lines += found_lines
    if args.accept:
        accept(lock_path, lock, fresh)
        lines.append("wrote %s" % LOCK)
    elif lock is None:
        lines.append(unaccepted(n))
    print("\n".join(lines))
    print("repo copies: %d pairs, %d identical, %d differ, %d accepted, %d drift, %d stale; %d repositories skipped" % (
        n["pairs"], n["identical"], n["differ"], n["accepted"], n["drift"], n["stale"], len(skipped)))
    return 1 if n["drift"] + n["stale"] else 0


if __name__ == "__main__":
    sys.exit(main())
