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
ROUTE_TEXT = re.compile(r"(?:^|[;&|(\n`{]|\b(?:sudo|exec|do|then|else|if|while|until|time|watch|python[\d.]*(?:\s+-\w+)*|uv\s+run|timeout\s+\S+))\s*(?:!\s*)?(?:\w+=\S*\s+)*(?:[\w./~$-]*/)?(?:ssh|scp|sftp|rsync|mosh|remote\.py|aws)\s")
RUNNERS = {"run", "Popen", "call", "check_call", "check_output", "system", "popen", "getoutput", "getstatusoutput",
           "create_subprocess_exec", "create_subprocess_shell", "spawn", "execv", "execvp", "execve", "execl", "execlp", "spawnv", "spawnvp", "spawnl", "spawnlp"}
STARTS_PROGRAMS = re.compile(r"\b(subprocess|system|popen|exec[lv]\w*|spawn\w*|pexpect|child_process|Net::SSH)\b|`")
SAYS = {"print", "log", "debug", "info", "warning", "error", "critical", "exception", "write", "add_argument", "ArgumentParser", "compile", "startswith",
        "endswith", "count", "replace", "search", "match", "fullmatch", "findall", "sub", "index", "find", "assertEqual", "assertIn", "exit"}
SHELLS = {"bash", "sh", "zsh"}
NAMES_ROUTE = re.compile(r"\b(ssh|scp|sftp|rsync|mosh)\b|start-session|send-command")
# A file whose name says that it is a program.
# Any word for a way to a host, where a command cannot be seen.
NAMES_HOST_COMMAND = re.compile(r"(?i)(?<!\.)\b(ssh|scp|sftp|rsync|mosh|ssm)\b|remote\.py|start-session|send-command")
SCRIPT = re.compile(r"[\w.-]+\.(?:sh|bash|zsh|py|pl|rb|js|mjs|exp)$")
RUNS_SCRIPT = re.compile(r"(?:(?:bash|sh|zsh|python[\d.]*|uv run)\s+)?[\w./~$-]+\.(?:sh|bash|py)(?:\s|$)")
LIBRARIES = {"paramiko", "asyncssh", "fabric", "pexpect", "sshtunnel", "netmiko", "pssh"}


def _word(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "$X" for v in node.values)
    return None


def python_commands(code, strings=True):
    """Shell text for each command the code may start that could reach a host, or a shell, or a script. Without `strings`,
    a whole command in one string counts only where it is run: a test file holds many that are data."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(code)
    except Exception:  # noqa: BLE001 - not Python, or a newer one than this
        return ["ssh $X"] if STARTS_PROGRAMS.search(code.replace("`", "")) and NAMES_ROUTE.search(code) else []
    out, starts, said, handed, grown, joined = [], False, set(), [], set(), set()
    for node in ast.walk(tree):
        # `["ssh", "-T"] + [host, command]`, `SSH + [...]`, `[*SSH, ...]`: the rest of the words stand elsewhere.
        parts = [node.left, node.right] if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add) else \
            [node.target, node.value] if isinstance(node, ast.AugAssign) else [node.value] if isinstance(node, ast.Starred) else []
        joined.update(p for p in parts if isinstance(p, (ast.List, ast.Tuple)))
        grown.update(p.id for p in parts if isinstance(p, ast.Name))
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            if any(n.split(".")[0] in LIBRARIES for n in names):
                out.append("ssh $X")
            starts = starts or any(n.split(".")[0] in ("subprocess", "pty", "sh", "plumbum", "invoke") for n in names)
        elif isinstance(node, ast.Expr):
            said.add(node.value)  # a docstring
        elif isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if re.fullmatch(r"send_command|start_session|(reboot|stop|start|terminate)_instances", name) \
                    and any(k.arg in ("InstanceIds", "Target", "Targets") for k in node.keywords):
                out.append("aws ssm send-command $X")
            if name in ("reboot", "stop", "start", "terminate") and re.search(r"\bboto3\b", code) and re.search(r"\.(Instance|instances)\b", code):
                out.append("aws ec2 %s-instances $X" % name)
            if name in RUNNERS:
                starts = True
                words = [_word(a) for a in node.args]
                if len(words) > 1 and words[0] and (name.startswith(("exec", "spawn", "create_subprocess_exec")) or os.path.basename(words[0]) in ROUTES):
                    out.append(_shell(words))
                elif words[:1] and words[0]:
                    out.append(words[0])
            words = [_word(a) for a in node.args]
            if name not in SAYS and name not in RUNNERS and len(words) > 1 and words[0]:
                if os.path.basename(words[0]) in ROUTES:
                    handed.append(_shell(words))  # `run("ssh", host, "reboot")`
                elif words[0] in ("ssm", "ec2") and words[1]:
                    handed.append("aws " + _shell(words))
            if name in ("extend", "append", "insert") and isinstance(node.func, ast.Attribute):
                grown.add(getattr(node.func.value, "id", ""))
            if name in SAYS:
                said.update(n for a in node.args + [k.value for k in node.keywords] for n in ast.walk(a))
            said.update(k.value for k in node.keywords if k.arg in ("help", "description", "epilog", "usage", "prog"))
    if starts:
        out += handed
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in grown for t in node.targets):
                joined.add(node.value)
            if node in joined and isinstance(node, (ast.List, ast.Tuple)) and node.elts and os.path.basename(_word(node.elts[0]) or "") in ROUTES:
                out.append(_shell([_word(e) for e in node.elts] + [None, None]))
                continue
            if node in joined and isinstance(node, (ast.List, ast.Tuple)) and node.elts and _word(node.elts[0]) in ("ssm", "ec2"):
                out.append("aws " + _shell([_word(e) for e in node.elts]))
            if node in said:
                continue
            if isinstance(node, (ast.List, ast.Tuple)) and len(node.elts) > 1:
                words = [_word(e) for e in node.elts]
                names = [os.path.basename(w or "") for w in words]
                at = next((i for i, n in enumerate(names[:-1]) if n in ROUTES | {"aws"} | SHELLS), None)
                if at is not None and names[at + 1] not in ROUTES and not (names[at] == "aws" and "ssm" not in names and "ec2" not in names):
                    out.append(_shell(words[at:]))
                elif any(SCRIPT.search(n) for n in names):
                    out.append(_shell(words))
            elif isinstance(node, (ast.List, ast.Tuple)) and len(node.elts) == 1 and SCRIPT.search(_word(node.elts[0]) or ""):
                out.append(_shell([_word(node.elts[0])]))
            else:
                text = _word(node)
                if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
                    text = re.sub(r"%[-\w.]*[a-z]", "$X", _word(node.left) or "")
                if strings and text and re.search(r"\s", text) and (ROUTE_TEXT.search(text) or RUNS_SCRIPT.match(text)):
                    out.append(text)
    return list(dict.fromkeys(out))[:200]


def _shell(words):
    return " ".join(shlex.quote(w) if w and w != "$X" else '"$X"' for w in words)


def recipe(text, names):
    """The lines a justfile or a Makefile runs for `names`, and for the recipes those depend on."""
    bodies, current, values = {}, None, {"MAKE": "make"}
    for line in text.split("\n"):
        var = re.match(r"(?:export\s+)?([A-Za-z_]\w*)\s*[:?]?=\s*(.*)", line)
        m = None if var else re.match(r"@?([A-Za-z_%][\w.%-]*)((?:\s+[^:\s]+|\s*=\s*(?:\"[^\"]*\"|'[^']*'))*)\s*::?(?!=)(.*)$", line)
        if var:
            values[var.group(1)] = var.group(2).strip().strip("\"'")
            current = None
        elif m:
            current = (re.findall(r"[A-Za-z_][\w.-]*", m.group(3).split("#")[0]), [])
            for name, default in re.findall(r"[$*+]*(\w+)\s*=\s*(\"[^\"]*\"|'[^']*'|\w+)", m.group(2)):
                values.setdefault(name, default.strip("\"'"))
            for name in [m.group(1)] + ([] if "=" in m.group(2) else re.findall(r"[A-Za-z_][\w.-]*", m.group(2))):
                bodies.setdefault(name, current)
        elif current and (line[:1] in (" ", "\t") or not line.strip()):
            current[1].append(line.strip().lstrip("@-"))
        elif line.strip() and not line.startswith("#"):
            current = None
    for alias, name in re.findall(r"^alias\s+([\w-]+)\s*:=\s*([\w-]+)", text, re.M):
        bodies.setdefault(alias, ([name], []))
    first = next(iter(bodies), None)
    # A name that is not seen, `just $r`, `make deploy-x` with a `deploy-%` rule: any of them may be meant.
    unseen = any("$" in n for n in names) or names and (any("%" in n for n in bodies) or re.search(r"^mod\b", text, re.M))
    queue, out = [n for n in names if n in bodies] or (list(bodies) if unseen else [first] if first else []), []
    for name in queue:
        out += bodies[name][1]
        queue += [n for n in bodies[name][0] if n in bodies and n not in queue]

    def value(m):
        return values.get(next((g for g in m.groups() if g), ""), "$X")
    body = "\n".join(out)
    for _ in range(3):
        body = re.sub(r"\{\{\s*(\w+)\s*\}\}|\$\((\w+)\)|\$\{(\w+)\}", value, body)
    return re.sub(r"\{\{.*?\}\}", "$X", re.sub(r"\{\{\s*just_executable\(\)\s*\}\}", "just", body)).replace("$$", "$")


# `ssm send-command`, `ec2 stop-instances`: a verb of these two that is no lookup, whatever stands for `aws`.
CHANGES_INSTANCE = re.compile(r"(?<![\w.-])(?:ssm|ec2)\s+(?!(?:describe|get|list|search|wait)-)[a-z]+(?:-[a-z0-9]+)+(?![\w./-])")
IMPORTS = re.compile(r"^(?:import\??|-?include|mod\s+\w+)\s+['\"]?([^\s'\"]+)", re.M)


def arrays(text):
    """(NAME, its words) for each `NAME=(...)` in shell text, with what `NAME+=(...)` adds."""
    out = []
    for name, more, words in re.findall(r"(?:^|[\s;])(\w+)(\+?)=\(([^()`]*)\)", text):
        words = " ".join(re.sub(r"(?m)(^|\s)#.*$", "", words).split())
        before = next((i for i in range(len(out) - 1, -1, -1) if out[i][0] == name), None) if more else None
        if before is None:
            out.append((name, words))
        else:
            out[before] = (name, out[before][1] + " " + words)
    return out


def schedule(text):
    """The commands of a crontab, without their times."""
    return re.sub(r"^[ \t]*(?:@\w+|(?:[\w*/,-]+[ \t]+){5})[ \t]*", "", text, flags=re.M)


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
