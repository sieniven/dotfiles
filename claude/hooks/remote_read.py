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
`$'..'`, a word that is a brace list, a command named by a variable, `xargs`, an interpreter.
Not seen: what a local variable or substitution puts into the text, an option
held in a variable (`cat $x` with x=-n reads as with a file name), and what a
service does on a GET.
"""

import ast
import os
import re

EXP = "\x01"  # stands for the `$` of an expansion, so a literal `$` in a pattern is told apart


class Unclear(Exception):
    """The reader met something it does not follow."""


class Word(str):
    """A word of a command; `wide` when a glob or a brace in it may make several words of it."""
    wide = False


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
            # bash runs `$((a; b) | (c))` as commands: only plain arithmetic is taken for arithmetic.
            if not re.fullmatch(r"[\w \t$+*/%?:,()-]*", inner) or "$(" in inner or inner.count("(") != inner.count(")"):
                raise Unclear("arithmetic")
            return EXP
        if self.peek() == "(":
            self.at += 1
            self.commands(")")
            return EXP
        if self.peek() == "{":
            self.at += 1
            inner = self.until("}")
            if re.search(r"[$`'\"\\<>()]|@[A-Za-z]", inner):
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
        cmd, word, bare, wide, pending = Command(), None, True, False, None

        def end_word():
            nonlocal word, bare, wide, pending
            if word is not None:
                word = Word(word)
                word.wide = wide
                if pending is None:
                    cmd.argv.append(word)
                elif not (pending == ">&" and re.fullmatch(r"\d+|-", word)) and pending != "<<<":
                    (cmd.writes if ">" in pending else cmd.reads).append(word)
                pending = None
            word, bare, wide = None, True, False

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
                if c == "{" and word is None and not re.match(r"[\s}]", self.peek() or " "):
                    raise Unclear("a word that is a list")  # `{-o,f}`: an option out of nowhere
                word, wide = (word or "") + c, wide or c in "*?[{"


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


class Options:
    def __init__(self):
        self.operands, self.flags, self.values = [], [], []

    def given(self, *names):
        """Every value these options were given, in order."""
        return [v for o, v in self.values if o in names]


def options(args, flags, valued="(?!)"):
    """The arguments sorted out, when every option matches `flags`, or `valued` with the next word as its
    value; None when one does not, or when a variable stands where an option could."""
    got, i = Options(), 0
    while i < len(args):
        a = args[i]
        if a == "--":
            got.operands += args[i + 1:]
            break
        if a.startswith(EXP):
            return None
        if not a.startswith("-") or a == "-":
            got.operands.append(a)
        elif re.fullmatch(valued, a):
            i += 1
            if i == len(args):
                return None
            got.values.append((a, args[i]))
        elif re.fullmatch(flags, a):
            got.flags.append(a)
        else:
            return None
        i += 1
    return got


def _tail(args):
    args = ["file" if a.startswith(EXP) else a for a in args]  # no option of tail writes
    return options(args, r"-[qvz]*[cn][+-]?\d+\w?|-[qvz]+|-\d+|--(lines|bytes)=[+-]?\w+|--quiet|--silent|--verbose",
                   r"-[qvz]*[cn]|--lines|--bytes") is not None


_JOURNAL_VALUED = "since|until|unit|user-unit|output|lines|grep|priority|identifier|boot|cursor|after-cursor|field|output-fields|facility|directory|file"


def _journalctl(args):
    return options(
        args, r"-[aeklmqrx]+|-[aeklmqrx]*[bcDFgnoptuSU].*|--(%s)=.*|--(no-pager|list-boots|disk-usage|reverse|utc|all|full|no-full|quiet"
        r"|dmesg|no-tail|no-hostname|show-cursor|header|fields|merge|catalog|system|user|boot|lines|case-sensitive(=\w+)?)" % _JOURNAL_VALUED,
        r"-[aeklmqrx]*[cDFgoptuSU]|--(%s)" % _JOURNAL_VALUED.replace("|lines", "").replace("|boot", "")) is not None


def _date(args):
    got = options(args, r"-u|--utc|-R|-I\w*|-d.+|--iso-8601(=\w+)?|--date=.*|--rfc-3339=\w+", "-d|--date|-r")
    return got is not None and all(o.startswith("+") and not o.wide for o in got.operands)  # a bare operand sets the clock


def _sort(args):
    return options(args, r"-[bdfgiMhnRrVsuz]+|-[bdfgiMhnRrVsuz]*(k[\d.,bdfgiMhnRrV]+|t.)", r"-[bdfgiMhnRrVsuz]*[ktS]") is not None


def _uniq(args):
    got = options(args, r"-[cdDiuz]+|-[fsw]\d+", "-[fsw]")
    # The second operand is the output, and a glob may be two.
    return got is not None and len(got.operands) <= 1 and not any(o.wide for o in got.operands)


def _gzip(args):
    got = options(args, r"-[cdklt1-9]+")
    return got is not None and (not got.operands or any(re.search("[clt]", f) for f in got.flags))


def _find(args):
    return not any(re.match(r"-(exec|ok|delete|fprint|fls|files0)", a) for a in args) and not any(a.startswith(EXP) for a in args[1:])


def _ss(args):
    return options(args, r"-[tuxlnpaoemis46HO]+") is not None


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
    scripts = scripts or operands[:1]
    return bool(scripts) and all(_sed_script(x) and not x.wide for x in scripts)


def _awk(args):
    got = options(args, r"-F.+", "-[Fv]")
    if got is None or not got.operands or got.operands[0].wide:
        return False
    program = re.sub(EXP + r"(?=\d|N[FR]\b)", "$", got.operands[0])
    if re.search(r"system|getline|@|" + EXP, program) or re.search(r"(?<!\|)\|(?!\|)", program):
        return False
    if "print" not in program or ">" not in program:
        return True
    # A `>` beside a print is a comparison only where no quote or pattern can hide the end of the statement.
    return not re.search(r"[\"/]|print[^;}]*>", program)


_LOOPBACK = r"(?:https?://)?(?:127\.0\.0\.1|localhost)(?::\d+)?(?:/.*)?"
_PRIVATE = r"(?:https?://)?(?:127\.0\.0\.1|localhost|10(?:\.\d+){3}|192\.168(?:\.\d+){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d+){2})(?::\d+)?"
# Prometheus takes its queries by GET and by POST.
_PROMETHEUS = _PRIVATE + r"/api/v1/(?:query|query_range|series|labels|label/[\w.]+/values|targets|rules|alerts|metadata)(?:\?.*)?"


def _curl(args):
    got = options(args, r"-[sSfgG]+|--silent|--show-error|--fail|--get|--compressed|--globoff",
                  r"-[sSfgG]*[mow]|--max-time|--connect-timeout|--data-urlencode|--output|--write-out")
    if got is None or not got.operands:
        return False
    for option, value in got.values:
        if (option == "--output" or re.fullmatch("-[a-zA-Z]*o", option)) and value != "/dev/null":
            return False
        if (option == "--write-out" or re.fullmatch("-[a-zA-Z]*w", option)) and not re.fullmatch(r"(%\{\w+\}|[\w\s:.,=\\-])*", value):
            return False  # `%output{file}` writes one
    if all(re.fullmatch(_PROMETHEUS, u) for u in got.operands):
        return True
    by_get = not got.given("--data-urlencode") or any(f == "--get" or re.fullmatch("-[a-zA-Z]*G[a-zA-Z]*", f)
                                                     for f in got.flags + [o for o, _ in got.values])
    return by_get and all(re.fullmatch(_LOOPBACK, u) or re.fullmatch(_PRIVATE + "/metrics", u) for u in got.operands)


def _systemctl(args):
    got = options(args, r"--no-pager|--no-legend|--plain|--full|--all|--failed|--value|--user|-[la]+|-n\d+|--(type|state|property|lines)=.+|-p.+",
                  "-p|-n|-t|-o|--property|--lines|--type|--state|--output")
    if got is None or not got.operands:
        return not args
    verb = got.operands[0]
    if verb == "show":  # without a property it prints the unit's environment
        named = got.given("-p", "--property") + [re.sub("^(-p|--property=)", "", f) for f in got.flags if re.match("-p|--property=", f)]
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
    "find": _find, "ss": _ss,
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
    if name in ("test", "[", "[[", "printf", "read") and any("$(" in a or "`" in a for a in args):
        return False  # a subscript in one of these is evaluated: `test -v 'a[$(x)]'`
    if name == "for":
        return len(args) >= 1 and re.fullmatch(r"\w+", args[0]) is not None and args[1:2] in ([], ["in"]) \
            and not LOADED.fullmatch(args[0])
    if name == "read":
        return not any(LOADED.fullmatch(a) for a in args)
    if name == "printf" and args[:1] == ["-v"]:
        return False  # sets a variable, PATH too
    if name in RULES and any(a.startswith("-") and a.wide for a in args):
        return False  # `-{delete,print}`
    return name in PLAIN or name in RULES and bool(RULES[name](args))


def _versions(text):
    """A command inside local double quotes keeps the backslash of `\\$` in the text a hook sees, and
    loses it on the way to the host: read it both ways."""
    bare = text.replace("\\$", "$").replace("\\`", "`")
    return [text] if bare == text else [text, bare]


def is_read(text):
    """True when `text`, run by a shell on another host, only reads there."""
    if any(c not in " \t\n" and (c.isspace() or not c.isprintable()) for c in text):
        return False  # a carriage return is a letter to a shell and a space to Python: the two part words differently
    try:
        return all(command_is_read(c.argv) and all(w == "/dev/null" for w in c.writes) for v in _versions(text) for c in parse(v))
    except Exception:  # noqa: BLE001 - whatever went wrong, it was not read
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
    "__future__ argparse base64 bisect collections contextlib csv dataclasses datetime decimal difflib functools glob gzip"
    " hashlib html io itertools json math numpy operator os pandas pathlib polars pyarrow random re shlex shutil statistics"
    " string struct sys tempfile textwrap time typing zlib zoneinfo".split())
_RUNS = re.compile(
    r"run|system|popen|exec\w*|spawn\w*|posix_spawn\w*|fork\w*|eval|compile|getattr|globals|locals|vars|modules|breakpoint|attrgetter|methodcaller"
    r"|(read|to)_sql\w*|(read|write)_database\w*|__(?!future__|name__|file__|doc__|main__|init__|len__|iter__|next__|enter__|exit__)\w+")


def python_stays_here(code):
    """True when inline Python has no way to reach a host its text names: it imports nothing but modules
    that handle text, files and numbers, and starts no program. An edit of a note about a host is this."""
    try:
        for node in ast.walk(ast.parse(code)):
            names = []
            if isinstance(node, ast.Import):
                if any(a.name.split(".")[0] not in _TEXT_MODULES for a in node.names):
                    return False
            elif isinstance(node, ast.ImportFrom):
                if node.level or node.module.split(".")[0] not in _TEXT_MODULES:
                    return False
                names = [a.name for a in node.names] if node.module != "re" else []
                if "*" in names:
                    return False
            elif isinstance(node, ast.Name):
                names = [node.id]
            elif isinstance(node, ast.Attribute):
                # re.compile is a pattern; any other compile makes code.
                names = [] if node.attr == "compile" and isinstance(node.value, ast.Name) and node.value.id == "re" else [node.attr]
            if any(_RUNS.fullmatch(n) for n in names):
                return False
        return True
    except Exception:  # noqa: BLE001 - what does not parse is not known to stay
        return False


def python_code(argv):
    """What `python3 -c CODE` or `python3 -` runs, as ("-c", CODE) or ("-", ""); None for a script or a module, whose
    own arguments and standard input are not code."""
    i = 1
    while i < len(argv) and re.fullmatch("-[BEIsSu]+", argv[i]):
        i += 1
    rest = argv[i:]
    if rest[:1] == ["-c"] and len(rest) > 1 and "$(" not in rest[1] and "`" not in rest[1]:
        return "-c", rest[1]  # a `$(` here is the shell's: it runs before Python does
    return ("-", "") if rest[:1] in ([], ["-"]) else None


def heredocs_stay_here(command):
    """python_stays_here for the body of every here-document in `command`, one that only `cat` copies too:
    a later command may run the file."""
    lines, bodies, i = command.split("\n"), [], 0
    while i < len(lines):
        opened = re.findall(r"(?<!<)<<(-?)[ \t]*(['\"]?)(\w+)\2", lines[i])
        i += 1
        for dash, quote, word in opened:
            body = []
            while i < len(lines) and (lines[i].strip() if dash else lines[i]) != word:
                body.append(lines[i])
                i += 1
            i += 1
            text = "\n".join(body)
            if not quote and ("$(" in text or "`" in text):
                return False  # the shell runs these before Python sees them
            bodies.append(text)
    return bool(bodies) and all(map(python_stays_here, bodies))


def has_dollar_quotes(text):
    """True when `text` has `$'..'` or `$\"..\"` outside quotes: the shell decodes it, the guard's parser does not."""
    i, quote, start = 0, "", True
    while i < len(text):
        c = text[i]
        if c == "\\" and quote != "'":
            i += 1
        elif quote:
            quote = "" if c == quote else quote
        elif c == "$" and text[i + 1:i + 2] in ("'", '"'):
            return True
        elif c in "'\"":
            quote = c
        elif c == "#" and start:
            i = text.find("\n", i)
            if i < 0:
                return False
        start = not quote and i < len(text) and text[i] in " \t\n;|&("
        i += 1
    return False
