#!/usr/bin/env python3
"""Forgejo copies every job out of a workflow on its own, so a YAML alias (`*name`) whose anchor stands in another job
is unknown there and the whole file is refused: no run at all, only an error 500 on a manual start and silence on a
schedule. An alias for a job's whole `steps:` is the one that works (seen with runner v12.13.3, Forgejo 15.0.14).

An alias can be written in too many ways to find them all (a quoted key, a tag, `? *name`), but it needs an anchor. So
any anchor that is not on a job's `steps:` is refused.

Usage: workflow_aliases.py [repo root]    or    workflow_aliases.py --self-test
"""
import pathlib
import re
import sys

ALIAS = re.compile(r"^\s*(?:-\s+)?(?:[\w-]+:\s+)?\*[\w-]+\s*(?:#.*)?$|<<:|[\[{,]\s*(?:[\w-]+:\s+)?\*[A-Za-z][\w-]*\s*[,\]}]")
STEPS = re.compile(r"^    steps: \*[\w-]+$")
ANCHOR = re.compile(r"(?:^|[\s\[{,:])&(?![&\s])")
STEPS_ANCHOR = re.compile(r"^    steps: &[\w-]+\s*(?:#.*)?$")
QUOTED = re.compile(r"""(^|[\s\[{,:])("(?:\\.|[^"\\])*"|'(?:''|[^'])*')""")
# A `|` or `>` that opens a block of text, as the last thing on its line.
BLOCK = re.compile(r"(?::|^\s*-|^\s*\?)(?:\s+[!&]\S*)*\s+[|>][0-9+-]*\s*$")


def anchors(text):
    """Lines with an anchor anywhere but on a job's `steps:`. Text blocks, strings and comments do not count."""
    found, block = [], None
    for n, line in enumerate(text.splitlines(), 1):
        indent = len(line) - len(line.lstrip(" "))
        if block is not None:
            if not line.strip() or indent > block:
                continue
            block = None
        code = re.sub(r"(^|\s)#.*$", "", QUOTED.sub(r"\1_", line))
        if ANCHOR.search(code) and not STEPS_ANCHOR.match(line):
            found.append((n, line.strip()))
        if BLOCK.search(code):
            block = len(line) - len(line.lstrip(" -"))  # the column of the key, not of the list dash
    return found


def bad(text):
    return [(n, ln.strip()) for n, ln in enumerate(text.splitlines(), 1)
            if not ln.lstrip().startswith("#") and ALIAS.search(ln) and not STEPS.match(ln)]


def self_test():
    cases = {"    container: *limited": 1, "    steps: *shard_steps": 0, "    <<: *base": 1, "      - *step": 1,
             "    env: { A: *x }": 1, "    needs: [plan, *y]": 1, "    # container: *limited": 0,
             "    - cron: '0 5 * * *'": 0, "    env: { MUTATE: '**/Services/A.cs', B: '' }": 0,
             "    container: &limited": 0, "        run: ls *.cs": 0}
    ok = True
    for line, want in cases.items():
        good = len(bad(line)) == want
        ok &= good
        print(("ok   " if good else "FAIL ") + line.strip())
    anchored = {
        "    steps: &shard_steps": 0, "    steps: &s # shared": 0, "    container: &limited": 1,
        '    "container": &c': 1, "    container: !!map &c": 1, "    ? &k container": 1, "      - &step": 1,
        "    env: { A: &x 1 }": 1, "    needs: [plan, &y z]": 1, '    "steps": &s': 1, "  steps: &s": 1,
        "        run: a && b & c 2>&1": 0, "    if: ${{ a && b }}": 0, "    name: 'R &D'": 0, "    # x: &y": 0,
        "        run: |\n          echo x: &y": 0, "      - run: |\n          : &y\n        env: &e": 1,
    }
    for text, want in anchored.items():
        good = len(anchors(text)) == want
        ok &= good
        print(("ok   " if good else "FAIL ") + "anchor: " + text.strip().replace("\n", " / "))
    return 0 if ok else 1


def main():
    if sys.argv[1:] == ["--self-test"]:
        return self_test()
    root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    files = sorted((root / ".forgejo" / "workflows").glob("*.y*ml"))
    found = [(f.name, n, ln) for f in files for n, ln in bad(f.read_text("utf-8"))]
    for name, n, ln in found:
        print(f"::error::{name}:{n}: Forgejo refuses a file with this alias, write it out: {ln}")
    extra = [(f.name, n, ln) for f in files for n, ln in anchors(f.read_text("utf-8"))]
    for name, n, ln in extra:
        print(f"::error::{name}:{n}: an anchor is allowed only on a job's `steps:`: {ln}")
    found += extra
    if not files:
        print("::error::no workflow files found")
    if files and not found:
        print(f"{len(files)} workflow files, no alias that Forgejo refuses and no anchor but on steps")
    return 1 if found or not files else 0


if __name__ == "__main__":
    sys.exit(main())
