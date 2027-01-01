"""Is a shell command, bound for a host that must not change, only a read?

`bash_guard.py` asks before anything else runs there. This module answers from
the text alone and fails closed: what it cannot read in full is not a read. It
has its own reader for that reason. The guard's shared parser looks for known
bad commands and may skip what it does not follow; here a skipped part would
be a command nobody saw.

A command is a read when every simple command in it is one, those in a loop, a
subshell or a substitution included, and it writes no file but /dev/null. A
command that can also write is a read only in the forms its rule below names.

Not followed, so never a read: a here-document, a function, `case`, backquotes,
`$'..'`, a command named by a variable, `xargs`, an interpreter.
Not seen: an option held in a variable (`cat $x` with x=-n is the same text as
with a file name), and what a service does on a GET.
"""

import os
import re

EXP = "\x01"  # stands for the `$` of an expansion, so a literal `$` in a pattern is told apart


class Unclear(Exception):
    """The reader met something it does not follow."""


class Command:
    def __init__(self):
        self.argv, self.writes, self.reads = [], [], []


class _Reader:
    def __init__(self, text):
        self.text, self.at, self.out = text, 0, []

    def peek(self, n=1):
        return self.text[self.at:self.at + n]

    def until(self, stop):
        end = self.text.find(stop, self.at)
        if end < 0:
            raise Unclear("no closing " + stop)
        part, self.at = self.text[self.at:end], end + len(stop)
        return part

    def expansion(self):
        """Just past a `$`: what the word keeps of it. A substitution's commands join the list."""
        if self.peek(2) == "((":
            self.at += 2
            inner = self.until("))")
            if "$(" in inner or "`" in inner:
                raise Unclear("a command inside arithmetic")
            return EXP
        if self.peek() == "(":
            self.at += 1
            self.commands(")")
            return EXP
        if self.peek() == "{":
            self.at += 1
            inner = self.until("}")
            if re.search(r"[$`'\"\\]", inner):
                raise Unclear("a nested expansion")
            return EXP
        if re.match(r"[A-Za-z0-9_@*#?$!-]", self.peek() or " "):
            return EXP
        return "$"

    def quoted(self):
        """Just past a `"`."""
        out = []
        while True:
            c = self.peek()
            self.at += 1
            if not c or c == "`":
                raise Unclear("quotes")
            if c == '"':
                return "".join(out)
            if c == "\\":
                n = self.peek()
                self.at += 1
                out.append("" if n == "\n" else n if n in '$`"\\' else "\\" + n)
            elif c == "$":
                out.append(self.expansion())
            else:
                out.append(c)

    def commands(self, close=""):
        """Read up to `close`, adding each simple command to self.out."""
        cmd, word, bare, pending = Command(), None, True, None

        def end_word():
            nonlocal word, bare, pending
            if word is not None:
                if pending is None:
                    cmd.argv.append(word)
                elif not (pending == ">&" and re.fullmatch(r"\d+|-", word)) and pending != "<<<":
                    (cmd.writes if ">" in pending else cmd.reads).append(word)
                pending = None
            word, bare = None, True

        def end_command():
            nonlocal cmd
            end_word()
            if pending is not None:
                raise Unclear("a redirect to nothing")
            if cmd.argv or cmd.writes or cmd.reads:
                self.out.append(cmd)
            cmd = Command()

        while True:
            c = self.peek()
            self.at += 1
            if not c:
                if close:
                    raise Unclear("no closing " + close)
                return end_command()
            if c == close:
                return end_command()
            if c in " \t\r":
                end_word()
            elif c == "#" and word is None:
                end = self.text.find("\n", self.at)
                self.at = len(self.text) if end < 0 else end
            elif c in "\n;|&":
                if c == "&" and self.peek() == ">":
                    end_word()
                    continue  # `&>file`: the `>` is read next
                if c == ";" and self.peek() in (";", "&"):
                    raise Unclear("case")
                end_command()
                if c in "|&" and self.peek() in ("|", "&"):
                    self.at += 1
            elif c in "<>":
                if word is not None and bare and word.isdigit():
                    word = None  # the descriptor of `2>`
                end_word()
                if pending is not None:
                    raise Unclear("a redirect to nothing")
                if self.peek() == "(":
                    self.at += 1
                    self.commands(")")
                    word, bare = EXP, False
                    continue
                pending = re.compile(r"<<<|<<|<>|<&|>>|>&|>\||[<>]").match(self.text, self.at - 1).group()
                self.at += len(pending) - 1
                if pending == "<<":
                    raise Unclear("a here-document")
            elif c == "(":
                if word is not None or cmd.argv or pending is not None:
                    raise Unclear("a function or an array")
                self.commands(")")
            elif c == ")" or c == "`":
                raise Unclear(c)
            elif c == "\\":
                n = self.peek()
                self.at += 1
                if n != "\n":
                    word, bare = (word or "") + n, False
            elif c == "'":
                word, bare = (word or "") + self.until("'"), False
            elif c == '"':
                word, bare = (word or "") + self.quoted(), False
            elif c == "$":
                if self.peek() in ("'", '"'):
                    raise Unclear("$-quotes")
                word, bare = (word or "") + self.expansion(), False
            else:
                word = (word or "") + c


def parse(text):
    """Every simple command of `text`, those inside substitutions too. Raises Unclear."""
    reader = _Reader(text)
    reader.commands()
    return reader.out


# --------------------------------------------------------------------------
# Which commands are reads

# No form of these writes a file or changes the host.
PLAIN = {
    "cat", "head", "grep", "egrep", "fgrep", "zgrep", "zcat", "ls", "stat", "wc", "cd", "true", "false", ":", "echo", "printf",
    "cut", "uname", "tr", "cmp", "paste", "test", "[", "[[", "read", "sha256sum", "md5sum", "base64", "df", "du", "free",
    "uptime", "id", "whoami", "nproc", "readlink", "realpath", "basename", "dirname", "pgrep", "seq", "jq",
}
OPENERS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "time"}
CLOSERS = {"done", "fi", "}", "break", "continue"}
BIN_DIRS = {"", "/bin", "/usr/bin", "/sbin", "/usr/sbin"}
ASSIGN = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=")
# A variable that changes what a later command runs or loads.
LOADED = re.compile(r"PATH|IFS|ENV|LD_.*|GIT_.*|BASH.*|SYSTEMD_.*|.*PAGER|.*OPEN|.*EDITOR|.*_OPTIONS")


def options(args, flags, valued="(?!)"):
    """(operands, {option: value}) when every option matches `flags`, or `valued` with the next
    word as its value; None when one does not. An operand that may expand to an option is one too many."""
    operands, values, i = [], {}, 0
    while i < len(args):
        a = args[i]
        if a == "--":
            return operands + args[i + 1:], values
        if a.startswith(EXP):
            return None
        if not a.startswith("-") or a == "-":
            operands.append(a)
        elif re.fullmatch(valued, a):
            i += 1
            if i == len(args):
                return None
            values[a] = args[i]
        elif not re.fullmatch(flags, a):
            return None
        i += 1
    return operands, values


def _tail(args):
    return not any(re.match(r"-[A-Za-z0-9]*[fF]|--f", a) for a in args)


def _journalctl(args):
    return not any(re.match(r"-[A-Za-z]*f[A-Za-z]*$|--(fo|fl|rot|syn|rel|smart|set|upd|vac|cursor-f)", a) for a in args)


def _date(args):
    got = options(args, r"-u|--utc|-R|-I\w*|--iso-8601(=\w+)?|--date=.*|--rfc-3339=\w+", "-d|--date|-r")
    return got is not None and all(o.startswith("+") for o in got[0])  # a bare operand sets the clock


def _sort(args):
    return options(args, r"-[bdfgiMhnRrVsuz]+|-[bdfgiMhnRrVsuz]*(k[\d.,bdfgiMhnRrV]+|t.)", r"-[bdfgiMhnRrVsuz]*[ktS]") is not None


def _uniq(args):
    got = options(args, r"-[cdDiuz]+|-[fsw]\d+", "-[fsw]")
    return got is not None and len(got[0]) <= 1  # the second operand is the output


def _gzip(args):
    got = options(args, r"-[cdklt1-9]+")
    return got is not None and (not got[0] or any(re.match(r"-\w*[clt]", a) for a in args))


_PART = r"(?:\\.|(?!(?P=%s))[^\\\n])*"
_ADDRESS = r"(?:\d+(?:~\d+)?|\$|/(?:\\.|[^/\\\n])*/I?)"
_SED_COMMAND = r"(?:%s(?:,\+?%s)?\s*!?\s*)?(?:[pdqQ=]|s(?P<d>[/|#,:@!])%s(?P=d)%s(?P=d)[gpIi\d]*)?" % (
    _ADDRESS, _ADDRESS, _PART % "d", _PART % "d")


def _sed_script(script):
    """True for addresses with p, d, q, = and plain substitutions: no `w`, `r`, `e`, label or block."""
    at, one = 0, re.compile(r"[\s;]*" + _SED_COMMAND + r"\s*(?:;|\n|$)")
    while at < len(script):
        m = one.match(script, at)
        if not m or m.end() == at:
            return False
        at = m.end()
    return EXP not in script


def _sed(args):
    scripts, operands, i = [], [], 0
    while i < len(args):
        if re.fullmatch(r"-[nErsuz]*e|--expression", args[i]) and i + 1 < len(args):
            scripts.append(args[i + 1])
            i += 1
        elif args[i].startswith(("-", EXP)):
            if not re.fullmatch(r"-[nErsuz]+|--quiet|--silent|--regexp-extended", args[i]):
                return False
        else:
            operands.append(args[i])
        i += 1
    return all(map(_sed_script, scripts or operands[:1])) and bool(scripts or operands)


def _awk(args):
    got = options(args, r"-F.+", "-[Fv]")
    if got is None or not got[0]:
        return False
    program = re.sub(EXP + r"(?=\d|N[FR]\b)", "$", got[0][0])
    writes = re.search(r"system|getline|@|" + EXP, program) or re.search(r"(?<!\|)\|(?!\|)", program)
    return not writes and not ("print" in program and ">" in program)


_LOOPBACK = r"(?:https?://)?(?:127\.0\.0\.1|localhost)(?::\d+)?(?:/.*)?"
_PRIVATE = r"(?:https?://)?(?:127\.0\.0\.1|localhost|10(?:\.\d+){3}|192\.168(?:\.\d+){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d+){2})(?::\d+)?"
# Prometheus takes its queries by GET and by POST.
_PROMETHEUS = _PRIVATE + r"/api/v1/(?:query|query_range|series|labels|label/[\w.]+/values|targets|rules|alerts|metadata)(?:\?.*)?"


def _curl(args):
    got = options(args, r"-[sSfgG]+|--silent|--show-error|--fail|--get|--compressed|--globoff",
                  r"-[sSfgG]*m|--max-time|--connect-timeout|--data-urlencode|-o|--output")
    if got is None or not got[0]:
        return False
    urls, values = got
    if any(values.get(o, "/dev/null") != "/dev/null" for o in ("-o", "--output")):
        return False
    if all(re.fullmatch(_PROMETHEUS, u) for u in urls):
        return True
    by_get = "--data-urlencode" not in args or any(re.fullmatch(r"-[sSfg]*G[sSfg]*|--get", a) for a in args)
    return by_get and all(re.fullmatch(_LOOPBACK, u) or re.fullmatch(_PRIVATE + "/metrics", u) for u in urls)


def _systemctl(args):
    got = options(args, r"--no-pager|--no-legend|--plain|--full|--all|--failed|--value|--user|-[la]+|-n\d+|--(type|state|property|lines)=.+|-p.+",
                  "-p|-n|-t|-o|--property|--lines|--type|--state|--output")
    if got is None or not got[0]:
        return not args
    verb = got[0][0]
    if verb == "show":  # without a property it prints the unit's environment
        named = [args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-p", "--property")]
        named += [re.sub(r"^(-p|--property=)", "", a) for a in args if re.match(r"-p.|--property=", a)]
        return bool(named) and all(re.fullmatch(r"[A-Za-z,]+", n) and "environment" not in n.lower() for n in named)
    return verb in ("status", "cat", "list-units", "list-timers", "list-unit-files", "is-active", "is-enabled", "is-failed")


def _git(args):
    args = list(args)
    while args[:1] in (["-C"], ["--no-pager"]):
        del args[:2 if args[0] == "-C" else 1]
    if not args or any(re.match(r"--ou|--ext|--textc|-O|" + EXP, a) for a in args):
        return False
    return args[0] in ("log", "status", "diff", "show", "rev-parse", "describe", "ls-files") or args in (
        ["remote", "-v"], ["stash", "list"], ["branch", "--show-current"])


def _ps(args):
    return not (args and re.match(r"[A-Za-z]*[eE]", args[0]))  # `ps auxe` prints environments


RULES = {
    "tail": _tail, "journalctl": _journalctl, "date": _date, "sort": _sort, "uniq": _uniq, "gzip": _gzip, "sed": _sed,
    "awk": _awk, "gawk": _awk, "mawk": _awk, "curl": _curl, "systemctl": _systemctl, "git": _git, "ps": _ps,
    "hostname": lambda a: not a,
    "sleep": lambda a: len(a) == 1 and a[0].isdigit(),
    "exit": lambda a: len(a) <= 1,
    "command": lambda a: a[:1] == ["-v"],
    "chronyc": lambda a: a in (["tracking"], ["sources"], ["sourcestats"]),
    "timedatectl": lambda a: a[:1] in ([], ["status"], ["show"]),
}
# Wrapper -> (its flags, its options with a value, how many operands come before the command).
WRAPPERS = {
    "sudo": (r"-[nH]+", "-u", 0),
    "timeout": (r"--foreground|-k\S+|-s\S+", "-k|-s", 1),
    "nice": (r"-n?-?\d+", "-n", 0),
    "ionice": (r"-[cn]\d|-t", "-c|-n", 0),
}


def command_is_read(argv):
    argv, assigned = list(argv), False
    while argv:
        if argv[0] in OPENERS:
            argv.pop(0)
            continue
        m = ASSIGN.match(argv[0])
        if m:
            if LOADED.fullmatch(m.group(1)):
                return False
            argv.pop(0)
            assigned = True
            continue
        folder, name = os.path.split(argv[0])
        if folder not in BIN_DIRS:
            return False
        if name not in WRAPPERS:
            break
        flags, valued, skip = WRAPPERS[name]
        argv.pop(0)
        while argv and argv[0].startswith("-"):
            opt = argv.pop(0)
            if re.fullmatch(valued, opt) and argv:
                argv.pop(0)
            elif not re.fullmatch(flags, opt):
                return False
        if len(argv) <= skip:
            return False
        del argv[:skip]
    if not argv:
        return True  # an assignment or a keyword alone
    name, args = os.path.basename(argv[0]), argv[1:]
    if name in CLOSERS:
        return not args
    if name == "for":
        return len(args) >= 1 and re.fullmatch(r"\w+", args[0]) is not None and args[1:2] in ([], ["in"]) \
            and not LOADED.fullmatch(args[0])
    if name == "read":
        return not any(LOADED.fullmatch(a) for a in args)
    return name in PLAIN or name in RULES and bool(RULES[name](args))


def _versions(text):
    """A command inside local double quotes keeps the backslash of `\\$` in the text a hook sees, and
    loses it on the way to the host: read it both ways."""
    bare = text.replace("\\$", "$").replace("\\`", "`")
    return [text] if bare == text else [text, bare]


def is_read(text):
    """True when `text`, run by a shell on another host, only reads there."""
    try:
        return all(command_is_read(c.argv) and all(w == "/dev/null" for w in c.writes) for v in _versions(text) for c in parse(v))
    except Unclear:
        return False


def paths(text):
    """Every word that may name a file, with the part behind a `:` or `=` as well."""
    out = []
    try:
        for version in _versions(text):
            for c in parse(version):
                for w in c.argv + c.reads:
                    out += [w] + re.split(r"[:=]", w)[1:]
    except Unclear:
        pass
    return out


# --------------------------------------------------------------------------
# Inline Python that names such a host in its text

_TEXT_MODULES = set(
    "__future__ argparse ast base64 bisect collections contextlib csv dataclasses datetime decimal difflib functools glob gzip"
    " hashlib html io itertools json math numpy operator os pandas pathlib polars pyarrow random re shlex shutil statistics"
    " string struct sys tempfile textwrap time typing yaml zlib zoneinfo".split())
_RUNS = re.compile(r"(?i)\b(run|exec|eval|compile|__import__|popen|getattr|read_sql\w*)\s*\(|\.(system|popen|exec\w*|spawn\w*|posix_spawn\w*|fork\w*)\b")


def python_stays_here(code):
    """True when inline Python has no way to reach a host its text names: it imports nothing but modules
    that handle text, files and numbers, and starts no program. An edit of a note about a host is this."""
    names = [n for group in re.findall(r"\bimport[ \t]+([\w., \t]+)", re.sub(r"\bfrom[ \t]+([\w.]+)[ \t]+import\b.*", "", code))
             for n in group.split(",")]
    names += re.findall(r"\bfrom[ \t]+([\w.]+)[ \t]+import\b", code)
    return not _RUNS.search(code) and all(n.split(".")[0].split()[0] in _TEXT_MODULES for n in map(str.strip, names) if n)
