"""The commands inside a program, for bash_guard.py: what Python code starts, what a just or make recipe
runs, and which words of a command line stand in one pipeline.

This reads text. A program that builds a command out of pieces is not followed: a word it cannot see is handed
over as `$X`, and scripts/remote.py refuses a write for itself whatever calls it.
"""

import ast
import os
import re
import shlex
import warnings

OPERATOR = re.compile(r"\|\||&&|;;|\|&|&>>|&>|>>|>\||>&|<<<|<<-|<<|<&|<>|>|<|[;&|()]")
ROUTES = {"ssh", "scp", "sftp", "rsync", "mosh", "remote.py"}
# A route to another host where a shell would look for a command.
ROUTE_TEXT = re.compile(r"(?:^|[;&|(\n`{]|\b(?:sudo|exec|do|then|else|timeout\s+\S+))\s*(?:[\w./~$-]*/)?(?:ssh|scp|sftp|rsync|mosh|remote\.py|aws)\s")
RUNNERS = {"run", "Popen", "call", "check_call", "check_output", "system", "popen", "getoutput", "getstatusoutput",
           "create_subprocess_exec", "create_subprocess_shell", "spawn", "execv", "execvp", "execve", "execl", "execlp", "spawnv", "spawnvp", "spawnl", "spawnlp"}
STARTS_PROGRAMS = re.compile(r"\b(subprocess|system|popen|exec[lv]\w*|spawn\w*|pexpect|child_process|Net::SSH)\b|`")
LIBRARIES = {"paramiko", "asyncssh", "fabric", "pexpect", "sshtunnel", "netmiko", "pssh"}


def _word(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "$X" for v in node.values)
    return None


def python_commands(code):
    """Shell text for each command the code may start that could reach a host, or a shell, or a script."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(code)
    except Exception:  # noqa: BLE001 - not Python, or a newer one than this
        return ["ssh $X"] if STARTS_PROGRAMS.search(code) and re.search(r"\b(ssh|scp|rsync)\b|start-session|send-command", code) else []
    out, starts = [], False
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            if any(n.split(".")[0] in LIBRARIES for n in names):
                out.append("ssh $X")
        elif isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name in ("send_command", "start_session") and any(k.arg in ("InstanceIds", "Target") for k in node.keywords):
                out.append("aws ssm send-command $X")
            if name in RUNNERS:
                starts = True
                if node.args and isinstance(node.args[0], (ast.Constant, ast.JoinedStr)):
                    words = [_word(a) for a in node.args]
                    spread = name.startswith(("exec", "spawn", "create_subprocess_exec")) and len(words) > 1
                    if words[0]:
                        out.append(" ".join(shlex.quote(w) if w else '"$X"' for w in words) if spread else words[0])
    if starts:
        for node in ast.walk(tree):
            if isinstance(node, (ast.List, ast.Tuple)) and len(node.elts) > 1:
                words = [_word(e) for e in node.elts]
                head = os.path.basename(words[0] or "")
                reaches = head in ROUTES and os.path.basename(words[1] or "") not in ROUTES or head in ("bash", "sh", "zsh") \
                    or "ssm" in words and ("start-session" in words or "send-command" in words) \
                    or any(w and os.path.basename(w) == "remote.py" for w in words)
                if reaches:
                    out.append(" ".join(shlex.quote(w) if w and w != "$X" else '"$X"' for w in words))
    return list(dict.fromkeys(out))[:50]


def recipe(text, names):
    """The lines a justfile or a Makefile runs for `names`, and for the recipes those depend on."""
    bodies, current = {}, None
    for line in text.split("\n"):
        m = re.match(r"@?([A-Za-z_][\w.-]*)([^:=]*):(?!=)\s*([^=]*)$", line)
        if m:
            current = m.group(1)
            bodies[current] = (re.findall(r"[A-Za-z_][\w.-]*", m.group(3)), [])
        elif current and (line[:1] in (" ", "\t") or not line.strip()):
            bodies[current][1].append(re.sub(r"\{\{.*?\}\}|\$\([\w.@<^*-]+\)", "$X", line.strip().lstrip("@-")).replace("$$", "$"))
        elif line.strip() and not line.startswith("#"):
            current = None
    queue, out = [n for n in names if n in bodies] or list(bodies)[:1], []
    for name in queue:
        out += bodies[name][1]
        queue += [n for n in bodies[name][0] if n in bodies and n not in queue]
    return "\n".join(out)


def pipelines(tokens):
    """[(words, the operators in front of them)] for the simple commands of a tokenized line, redirections dropped."""
    out, cur, before, skip = [], [], "", False
    for tok in tokens:
        if tok and all(c in ";&|()<>" for c in tok):
            ops = OPERATOR.findall(tok)
            if ops and all(("<" in o or ">" in o) for o in ops):
                skip = True
                continue
            if cur:
                out.append((cur, before))
                cur, before = [], ""
            before += tok
            skip = False
        elif skip:
            skip = False
        elif tok != "$":
            cur.append(tok)
    return out + ([(cur, before)] if cur else [])


def inputs(tokens):
    """The files behind a plain `<`."""
    return [word for tok, word in zip(tokens, tokens[1:]) if tok == "<"]
