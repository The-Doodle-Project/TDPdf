#!/usr/bin/env python3
"""Cut a C# file into parts for a sharded mutation run, as the character spans Stryker.NET's mutate filter takes.

  stryker_span.py Services/X.cs 2/3   ->   **/Services/X.cs{12345..23456}
  stryker_span.py --self-test

The parts are computed from the file as it is now, so together they always cover all of it, however it grows.
`{a..b}` counts characters (CRLF is two, a byte order mark none), not bytes or lines. Stryker keeps a mutant only
when one span CONTAINS it, so a cut through a method would drop the mutants that cross it (the whole-block ones
in particular). Cuts are therefore made between members, at the boundary nearest to an even split of the code (comments do not count). A file with
fewer members than parts gives an empty part, which mutation_report.py fails.

Standard library only.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I leaves the script's folder off the path
import cs_lex  # noqa: E402


def boundaries(text):
    """Offsets of the line starts that lie between two members (or two types)."""
    lines = cs_lex.mask(text).split("\n")
    depth = offset = 0
    member_depth = None
    declared = False
    last = ""
    out = []
    for line, raw in zip(lines, text.split("\n")):
        if member_depth is not None and depth <= member_depth and last.endswith(("}", ";")):
            out.append(offset)
        for token in re.findall(r"\b(?:class|struct|record|interface|enum)\b|[{};]", line):
            if token == "{":
                depth += 1
                if declared and member_depth is None:
                    member_depth = depth
            elif token == "}":
                depth -= 1
            elif token != ";":
                declared = True
        last = line.strip() or last
        offset += len(raw) + 1
    return out


def parts(text, count):
    """`count` spans (start, end) that follow one another from 0 to len(text)."""
    marks = [0, *boundaries(text), len(text)]
    # Even in CODE, not in characters: mutants follow the code, and comments are a third of some files.
    weight = [0]
    for c in cs_lex.mask(text):
        weight.append(weight[-1] + (not c.isspace()))
    cuts = [0]
    for k in range(1, count):
        ideal = weight[-1] * k / count
        cuts.append(min((m for m in marks if m >= cuts[-1]), key=lambda m: (abs(weight[m] - ideal), m)))
    cuts.append(len(text))
    return list(zip(cuts, cuts[1:]))


def read(path):
    # utf-8-sig: Stryker's text has no byte order mark. newline="": keep the line endings it counts.
    with open(path, encoding="utf-8-sig", newline="") as f:
        text = f.read()
    if any(ord(c) > 0xFFFF for c in text):
        raise SystemExit("stryker_span: characters outside the BMP count twice in .NET; not supported")
    return text


def self_test():
    import tempfile

    fails = 0

    def expect(name, cond):
        nonlocal fails
        print(("  ok    " if cond else "  FAIL  ") + name)
        fails += 0 if cond else 1

    def whole(text, count):
        p = parts(text, count)
        return (len(p) == count and p[0][0] == 0 and p[-1][1] == len(text) and all(a <= b for a, b in p)
                and all(x[1] == y[0] for x, y in zip(p, p[1:])))

    method = "    void M{0}()\n    {{\n        var a = 1;\n\n        var s = \"}}{{\";  // }}\n    }}\n\n"
    lf = "namespace N\n{\nclass C\n{\n" + "".join(method.format(i) for i in range(9)) + "}\n}\n"
    scoped = "namespace N;\n\nclass C\n{\n" + "".join(method.format(i) for i in range(9)) + "}\n"
    cases = {"LF": lf, "CRLF": lf.replace("\n", "\r\n"), "non-ASCII": lf.replace("var a", "var ñ€é"),
             "file-scoped namespace": scoped, "one line": "class C { }", "empty": "",
             "no final newline": lf.rstrip("\n"), "shorter than the parts": "a\nb"}
    for name, text in cases.items():
        expect(f"{name}: the parts cover the whole file without gap or overlap", all(whole(text, k) for k in (1, 2, 3, 4, 7)))
    for name in ("LF", "CRLF", "non-ASCII", "file-scoped namespace"):
        text = cases[name]
        cuts = [a for a, _ in parts(text, 3)][1:]
        expect(f"{name}: every cut falls between two methods",
               len(set(cuts)) == 2 and all(text[c:].lstrip().startswith("void M") and text[:c].rstrip().endswith("}") for c in cuts))
        sizes = [b - a for a, b in parts(text, 3)]
        expect(f"{name}: the parts are about even", max(sizes) - min(sizes) <= len(text) // 8)
    one = "class C\n{\n    void M()\n    {\n" + "        x();\n" * 40 + "    }\n}\n"
    first, last = one.index("    void M"), one.rindex("    }\n")
    expect("one long method is never cut in two", not any(first < a <= last for a, _ in parts(one, 4)) and whole(one, 4))
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "a.cs")
        with open(path, "wb") as f:
            f.write("\ufeffé\r\nb".encode("utf-8"))
        expect("characters are counted: no byte order mark, CRLF is two, é is one", parts(read(path), 1) == [(0, 4)])
    print("self-test:", "FAILED" if fails else "ok")
    return 1 if fails else 0


def main(argv):
    if argv[1:] == ["--self-test"]:
        return self_test()
    m = re.fullmatch(r"(\d+)/(\d+)", argv[2]) if len(argv) == 3 else None
    if not m or not 1 <= int(m.group(1)) <= int(m.group(2)):
        print(__doc__)
        return 2
    start, end = parts(read(argv[1]), int(m.group(2)))[int(m.group(1)) - 1]
    print("**/%s{%d..%d}" % (argv[1], start, end))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
