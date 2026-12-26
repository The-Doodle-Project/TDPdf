#!/usr/bin/env python3
"""Refuse a mutation shard that proved nothing, and print its score.

  mutation_report.py <mutation-report.json> <mutate list>
      <mutate list> is the shard's comma-separated files, as in mutation.yml (`**/Services/X.cs,...`).
      Fails when no mutant was killed, or when any named file had no mutant tested (a wrong path, an empty
      part, or a span that selected nothing). A shard whose break is still 0 cannot pass empty.
  mutation_report.py --self-test

Standard library only.
"""
import json
import re
import sys

TESTED = ("Killed", "Timeout", "Survived", "NoCoverage")


def check(report, mutate):
    """Return (errors, counts, score or None)."""
    counts, tested_in = {}, {}
    for path, body in report["files"].items():
        for m in body["mutants"]:
            counts[m["status"]] = counts.get(m["status"], 0) + 1
            if m["status"] in TESTED:
                key = path.replace("\\", "/")
                tested_in[key] = tested_in.get(key, 0) + 1
    killed = counts.get("Killed", 0) + counts.get("Timeout", 0)
    valid = sum(counts.get(s, 0) for s in TESTED)
    errors = []
    if killed == 0:
        errors.append(f"no mutant was tested or killed (killed+timeout={killed}, tested={valid}); the run proves nothing")
    names = [re.sub(r"\{.*\}$", "", n.strip()).removeprefix("**/") for n in mutate.split(",") if n.strip()]
    if not names:
        errors.append("the shard names no file")
    for name in names:
        if not any(k == name or k.endswith("/" + name) for k in tested_in):
            errors.append(f"nothing was mutated in {name}; the shard proves nothing about it")
    return errors, counts, 100.0 * killed / valid if valid else None


def self_test():
    fails = 0

    def expect(name, cond):
        nonlocal fails
        print(("  ok    " if cond else "  FAIL  ") + name)
        fails += 0 if cond else 1

    def rep(**files):
        return {"files": {f"/w/Services/{k}.cs": {"mutants": [{"status": s} for s in v]} for k, v in files.items()}}

    both = "**/Services/A.cs,**/Services/B.cs"
    e, _, s = check(rep(A=["Killed", "Survived"], B=["Timeout"]), both)
    expect("a shard that tested both files passes", not e and round(s, 1) == 66.7)
    e, _, _ = check(rep(A=["Killed"], B=["Ignored", "CompileError"]), both)
    expect("goes red when one named file had nothing tested", len(e) == 1 and "B.cs" in e[0])
    e, _, _ = check(rep(A=["Killed"]), both)
    expect("goes red when one named file is missing from the report", len(e) == 1)
    e, _, _ = check(rep(A=["Survived"]), "Services/A.cs")
    expect("goes red when nothing was killed", len(e) == 1)
    e, _, _ = check(rep(A=["Ignored"]), "Services/A.cs{0..0}")
    expect("goes red on an empty part", len(e) == 2)
    e, _, _ = check(rep(XA=["Killed"]), "**/Services/A.cs")
    expect("a file with a longer name is not the named file", len(e) == 1)
    e, _, _ = check(rep(A=["Killed"]), "")
    expect("goes red when the shard names no file", len(e) == 1)
    print("self-test:", "FAILED" if fails else "ok")
    return 1 if fails else 0


def main(argv):
    if argv[1:] == ["--self-test"]:
        return self_test()
    if len(argv) != 3:
        print(__doc__)
        return 2
    with open(argv[1], encoding="utf-8-sig") as f:
        errors, counts, score = check(json.load(f), argv[2])
    print("mutants:", counts)
    if score is not None:
        print("mutation score: %.2f%%" % score)
    for e in errors:
        print("::error::" + e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
