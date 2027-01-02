"""What a shell would run in the text of a command, for bash_guard.py.

`scan` takes out what is never run (comments, here-document bodies), joins
continued lines, and hands over on their own the commands that stand where a
word splitter sees only text: a substitution inside double quotes or in a
here-document, and what a here-document or here-string feeds to a shell.
"""

import collections
import functools
import re

# text: the command without comments and here-document bodies, lines joined.
# inner: the text of every substitution inside double quotes or a here-document.
# stdin: here-document bodies and here-strings, as the command they feed receives them.
Scan = collections.namedtuple("Scan", "text inner stdin")

MAX_DEPTH = 40
_PLAIN = re.compile(r"[^\\'\"$`#<()}\n]+")
_ARITHMETIC = re.compile(r"\$?\(\((?:[^()'\"`$]|\$(?!\()|\((?:[^()'\"`$]|\$(?!\())*\))*\)\)")
_HEREDOC = re.compile(r"<<(-?)[ \t]*((?:[^\s;|&<>()'\"\\]|\\.|'[^'\n]*'|\"[^\"\n]*\")+)")
_HERESTRING = re.compile(r"<<<[ \t]*((?:[^\s;|&<>()'\"\\]|\\.|'[^']*'|\"(?:[^\"\\]|\\.)*\")+)", re.S)


def _word(text, depth):
    """`text` so that a word splitter keeps it whole inside double quotes. Each level doubles the backslashes, and the
    commands in it are handed over on their own: further in, nothing of it is kept."""
    return text.replace("\\", "\\\\").replace('"', '\\"') if depth < 6 else ""


class _Scanner:
    def __init__(self, text):
        self.text, self.at, self.inner, self.stdin, self.pending = text, 0, [], [], []

    def code(self, close="", depth=0):
        """Shell text up to an unquoted `close`, which is taken but not returned."""
        if depth > MAX_DEPTH:
            raise RecursionError
        text, out, parens = self.text, [], 0
        while self.at < len(text):
            m = _PLAIN.match(text, self.at)
            if m:
                out.append(m.group())
                self.at = m.end()
                continue
            c, start = text[self.at], self.at
            if c == close and not parens:
                self.at += 1
                return "".join(out)
            if c == "\\":
                self.at += 2
                if text[start + 1:start + 2] != "\n":
                    out.append(text[start:self.at])
            elif c == "'":
                end = text.find("'", start + 1)
                self.at = len(text) if end < 0 else end + 1
                out.append(text[start:self.at])
            elif c == '"':
                self.at += 1
                out.append('"' + self.quoted(depth + 1) + '"')
            elif c == "\n":
                self.at += 1
                out.append(c)
                self.bodies(depth)
            elif c == "#" and close != "}" and (start == 0 or text[start - 1] in " \t\n;|&()"):
                end = text.find("\n", start)
                self.at = len(text) if end < 0 else end
            elif text.startswith("$'", start):
                m = re.compile(r"\$'((?:[^'\\]|\\.)*)'", re.S).match(text, start)
                self.at = m.end() if m else len(text)
                out.append("$'" + m.group(1).replace("\\'", "") + "'" if m else text[start:])
            elif text.startswith(("$((", "(("), start) and _ARITHMETIC.match(text, start):
                self.at = _ARITHMETIC.match(text, start).end()
                out.append(text[start:self.at])
            elif text.startswith(("$(", "${"), start):
                self.at += 2
                end = ")" if text[start + 1] == "(" else "}"
                out.append(text[start:start + 2] + self.code(end, depth + 1) + end)
            elif text.startswith("<<<", start):
                m = _HERESTRING.match(text, start)
                if m:
                    word = m.group(1)
                    self.stdin.append(re.sub(r"\\(.)", r"\1", word[1:-1] if word[:1] == '"' else word).strip("'"))
                self.at += 3
                out.append("<<<")
            elif text.startswith("<<", start) and _HEREDOC.match(text, start):
                m = _HEREDOC.match(text, start)
                self.at = m.end()
                out.append(m.group())
                word = m.group(2)
                self.pending.append((re.sub(r"\\(.)", r"\1", word).replace("'", "").replace('"', ""), m.group(1) == "-",
                                     not re.search(r"['\"\\]", word)))
            else:
                if close == ")" and c in "()":
                    parens += 1 if c == "(" else -1
                self.at += 1
                out.append(c)
        return "".join(out)

    def quoted(self, depth, body=False):
        """Text inside double quotes, or a here-document's: only substitutions run in it."""
        text, out = self.text, []
        while self.at < len(text):
            m = re.compile(r"[^\\\"$`]+").match(text, self.at)
            if m:
                out.append(m.group())
                self.at = m.end()
                continue
            c, start = text[self.at], self.at
            if c == '"' and not body:
                self.at += 1
                break
            if c == "\\":
                self.at += 2
                if text[start + 1:start + 2] != "\n":
                    out.append(text[start:self.at])
                continue
            if c == "`":
                m = re.compile(r"`((?:[^`\\]|\\.)*)`", re.S).match(text, start)
                self.at = m.end() if m else len(text)
                self.nested(re.sub(r"\\([\\`$\"])", r"\1", m.group(1) if m else text[start + 1:]), depth)
                out.append(_word(text[start:self.at], depth))
            elif text.startswith("$((", start) and _ARITHMETIC.match(text, start):
                self.at = _ARITHMETIC.match(text, start).end()
                out.append(text[start:self.at])
            elif text.startswith("$(", start):
                self.at += 2
                out.append(_word("$(" + self.code(")", depth + 1) + ")", depth))
                # Its own text goes over as written: whoever reads it scans it again.
                self.inner.append(text[start + 2:self.at - 1 if text[self.at - 1] == ")" else self.at])
            elif text.startswith("${", start):
                self.at += 2
                out.append(_word("${" + self.quoted_expansion(depth + 1) + "}", depth))
            else:
                self.at += 1
                out.append(c)
        return "".join(out)

    def quoted_expansion(self, depth):
        """`${x:-...}` inside double quotes, up to its brace."""
        if depth > MAX_DEPTH:
            raise RecursionError
        start = self.at
        while self.at < len(self.text) and self.text[self.at] != "}":
            at = self.at
            if self.text[at] == "\\":
                self.at += 2
            elif self.text.startswith("$(", at):
                self.at += 2
                self.code(")", depth + 1)
                self.inner.append(self.text[at + 2:self.at - 1])
            elif self.text.startswith("${", at):
                self.at += 2
                self.quoted_expansion(depth + 1)
            elif self.text[at] == "`":
                end = self.text.find("`", at + 1)
                self.at = len(self.text) if end < 0 else end + 1
                self.nested(self.text[at + 1:self.at - 1], depth)
            else:
                self.at += 1
        self.at += 1
        return self.text[start:self.at - 1]

    def nested(self, command, depth):
        """A command out of backquotes, and what stands inside double quotes in it."""
        part = _Scanner(command)
        part.code("", depth + 1)
        self.inner += [command] + part.inner

    def bodies(self, depth):
        """Past the here-documents whose operators stood on the line that just ended."""
        pending, self.pending = self.pending, []
        for word, dash, expands in pending:
            lines = []
            while self.at < len(self.text):
                end = self.text.find("\n", self.at)
                line = self.text[self.at:len(self.text) if end < 0 else end]
                self.at = len(self.text) if end < 0 else end + 1
                if (line.lstrip("\t") if dash else line) == word:
                    break
                lines.append(line)
            body = "\n".join(lines)
            self.stdin.append(re.sub(r"\\([\\`$])", r"\1", body) if expands else body)
            if expands and ("$(" in body or "`" in body):
                part = _Scanner(body)
                part.quoted(depth + 1, body=True)
                self.inner += part.inner


@functools.lru_cache(maxsize=128)
def scan(text):
    """The Scan of `text`. What nests too deep to follow is handed over cut at every quote and parenthesis."""
    scanner = _Scanner(text)
    try:
        out = scanner.code()
    except RecursionError:
        return Scan(text, (re.sub(r"[\"'`()#]", " ; ", text),), ())
    return Scan(out, tuple(scanner.inner), tuple(scanner.stdin))
