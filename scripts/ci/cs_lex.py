#!/usr/bin/env python3
"""A small C# lexer for the CI scripts: it tells code apart from comments and string contents.

mask(text) returns text of the same length with the same line breaks, where comment characters are spaces and
the contents of string and char literals are 'x' (spaces stay). Braces left in the result are real braces.
It raises ValueError when a block comment or a multi-line string never closes, so a caller can fail safe.

  --self-test    Standard library only.
"""
import sys


def mask(text):
    out = list(text)
    n = len(text)

    def blank(a, b, fill):
        for k in range(a, b):
            if not text[k].isspace():
                out[k] = fill

    def string(i, verbatim, holes):
        """i is just past the opening quote; returns the index past the closing one."""
        while i < n:
            c = text[i]
            if c == '"':
                if verbatim and text[i + 1:i + 2] == '"':
                    blank(i, i + 2, "x")
                    i += 2
                    continue
                return i + 1
            if c == "\\" and not verbatim:
                blank(i, min(i + 2, n), "x")
                i += 2
                continue
            if holes and c in "{}" and text[i + 1:i + 2] == c:
                blank(i, i + 2, "x")
                i += 2
                continue
            if holes and c == "{":
                i = code(i + 1, True)
                continue
            if c == "\n" and not verbatim:
                return i  # not closed on its line: give up on this literal only
            blank(i, i + 1, "x")
            i += 1
        if verbatim:
            raise ValueError("unterminated verbatim string")
        return n

    def code(i, in_hole):
        depth = 0
        while i < n:
            c = text[i]
            two = text[i:i + 2]
            if two == "//":
                end = text.find("\n", i)
                end = n if end < 0 else end
                blank(i, end, " ")
                i = end
            elif two == "/*":
                end = text.find("*/", i + 2)
                if end < 0:
                    raise ValueError("unterminated block comment")
                blank(i, end + 2, " ")
                i = end + 2
            elif c == "#" and not text[text.rfind("\n", 0, i) + 1:i].strip():
                end = text.find("\n", i)  # a preprocessor line: #region Don't
                i = n if end < 0 else end
            elif c == '"':
                q = 1
                while text[i + q:i + q + 1] == '"':
                    q += 1
                if q >= 3:  # raw string
                    end = text.find('"' * q, i + q)
                    if end < 0:
                        raise ValueError("unterminated raw string")
                    blank(i + q, end, "x")
                    i = end + q
                else:
                    before = text[max(0, i - 2):i]
                    verbatim = before.endswith("@") or before == "@$"
                    holes = before.endswith("$") or before == "$@"
                    i = string(i + 1, verbatim, holes)
            elif c == "'":
                j = i + 1
                while j < n and text[j] not in "'\n":
                    j += 2 if text[j] == "\\" else 1
                blank(i + 1, min(j, n), "x")
                i = j + 1
            elif in_hole and c == "}" and depth == 0:
                return i + 1
            else:
                depth += (c == "{") - (c == "}")
                i += 1
        return n

    code(0, False)
    return "".join(out)


def self_test():
    fails = 0

    def expect(name, cond):
        nonlocal fails
        print(("  ok    " if cond else "  FAIL  ") + name)
        fails += 0 if cond else 1

    def m(s):
        out = mask(s)
        assert len(out) == len(s) and out.count("\n") == s.count("\n")
        return out

    expect("a line comment is blanked", m("a; // {\nb;") == "a;     \nb;")
    expect("a block comment is blanked across lines", m("a /* {\n } */ b") == "a     \n      b")
    expect("comment marks inside a string are not comments", m('x = "/*";\ny();') == 'x = "xx";\ny();')
    expect("a brace inside a char literal is not a brace", "{" not in m("c == '{'"))
    expect("a doubled quote stays inside a verbatim string", m('@"a""//{" ; z') == '@"xxxxxx" ; z')
    expect("a quote inside an interpolation hole does not end the string", m('$"{d["/*"]}" + q') == '$"{d["xx"]}" + q')
    expect("a raw string holds quotes and braces", "{" not in m('var s = """\n  {"a": "//"}\n  """;'))
    expect("an apostrophe on a #region line is harmless", m("#region Don't\n{").endswith("{"))
    for bad in ("/* open", '@"open', '"""open'):
        try:
            mask(bad)
            expect(f"{bad!r} is refused", False)
        except ValueError:
            expect(f"{bad!r} is refused", True)
    print("self-test:", "FAILED" if fails else "ok")
    return 1 if fails else 0


if __name__ == "__main__":
    if sys.argv[1:] != ["--self-test"]:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(self_test())
