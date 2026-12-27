#!/usr/bin/env python3
"""Refuse a mutation shard that proved nothing, and print its score.

  mutation_report.py <mutation-report.json> <mutate list> <run log directory> <break>
      <mutate list> is the shard's comma-separated files, as in mutation.yml (`**/Services/X.cs,...`).
      Fails when no mutant was killed, or when any named file had no mutant tested (a wrong path, an empty
      part, or a span that selected nothing). A shard whose break is still 0 cannot pass empty.
      A mutant whose test process ran out of memory or died (tests/PdfCoreStryker/RunLog.cs) is NOT a kill: it
      counts as tested and not killed. A crash with no mutant to blame, no run logs at all, more than a quarter
      timeouts, or a score under <break> fails the shard.
  mutation_report.py --self-test

Standard library only.
"""
import json
import os
import re
import sys

TESTED = ("Killed", "Timeout", "Survived", "NoCoverage")


def read_runs(directory):
    """Return (number of runs, {mutant id: how it ended} for the runs that crashed)."""
    names, crashed = [n for n in os.listdir(directory) if n.endswith(".run")], {}
    for n in names:
        with open(os.path.join(directory, n), encoding="ascii") as f:
            end = f.read().strip()
        if end != "done":
            crashed[n[1:].split("_")[0]] = end or "died"
    return len(names), crashed


def check(report, mutate, runs=1, crashed=None, minimum=0):
    """Return (errors, counts, score or None)."""
    counts, tested_in, crashed = {}, {}, dict(crashed or {})
    for path, body in report["files"].items():
        for m in body["mutants"]:
            status = m["status"]
            end = crashed.pop(str(m.get("id")), None) if status in TESTED else None
            # An endless loop is stopped by Stryker's time limit, so its log is empty too: that one stays a timeout.
            if end == "oom" or (end == "died" and status != "Timeout"):
                status = "Crashed"
            counts[status] = counts.get(status, 0) + 1
            if m["status"] in TESTED:
                key = path.replace("\\", "/")
                tested_in[key] = tested_in.get(key, 0) + 1
    killed = counts.get("Killed", 0) + counts.get("Timeout", 0)
    valid = sum(counts.get(s, 0) for s in TESTED + ("Crashed",))
    errors = []
    if runs == 0:
        errors.append("no test process left a run log, so a crash would have counted as a kill")
    if crashed:
        errors.append("a test process ran out of memory or died with no tested mutant to blame: " + ", ".join(f"{k} ({v})" for k, v in sorted(crashed.items())))
    # Timeouts count as kills, so a time limit that is too short scores 100 (run 132: 90 of 91). Real endless loops
    # were at most 9 percent in the runs before it.
    if counts.get("Timeout", 0) > 0.25 * valid:
        errors.append(f"{counts['Timeout']} of {valid} mutants timed out; the time limit is too short (additional-timeout in stryker-config.json), this is not a score")
    if killed == 0:
        errors.append(f"no mutant was tested or killed (killed+timeout={killed}, tested={valid}); the run proves nothing")
    if valid and 100.0 * killed / valid < minimum:
        errors.append(f"the score {100.0 * killed / valid:.2f} is under the shard's break {minimum}")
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
    e, _, s = check(rep(A=["Killed", "Killed", "Survived"], B=["Timeout"]), both)
    expect("a shard that tested both files passes", not e and s == 75.0)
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
    one = {"files": {"/w/Services/A.cs": {"mutants": [{"id": str(i), "status": "Killed"} for i in range(8)]}}}
    _, c, s = check(one, "Services/A.cs", 9, {"3": "oom", "4": "died"})
    expect("a mutant that crashed its process is not a kill", c == {"Killed": 6, "Crashed": 2} and s == 75.0)
    e, _, _ = check(one, "Services/A.cs", 9, {"3": "oom", "4": "died"}, 80)
    expect("goes red under the shard's break", len(e) == 1 and "break" in e[0])
    e, _, _ = check(one, "Services/A.cs", 9, {"-1": "oom"})
    expect("goes red when the unmutated run ran out of memory", len(e) == 1 and "-1" in e[0])
    e, _, _ = check(one, "Services/A.cs", 0)
    expect("goes red when no process left a log", len(e) == 1)
    slow = {"files": {"/w/Services/A.cs": {"mutants": [{"id": "1", "status": "Timeout"}] + [{"id": "2", "status": "Killed"}] * 4}}}
    e, c, _ = check(slow, "Services/A.cs", 5, {"1": "died"})
    expect("an endless loop stopped by the time limit stays a timeout", not e and c["Timeout"] == 1)
    e, _, _ = check(rep(A=["Timeout"] * 90 + ["Killed"]), "Services/A.cs")
    expect("goes red when most mutants timed out", len(e) == 1 and "too short" in e[0])
    print("self-test:", "FAILED" if fails else "ok")
    return 1 if fails else 0


def main(argv):
    if argv[1:] == ["--self-test"]:
        return self_test()
    if len(argv) != 5:
        print(__doc__)
        return 2
    with open(argv[1], encoding="utf-8-sig") as f:
        report = json.load(f)
    runs, crashed = read_runs(argv[3])
    if crashed:
        print("runs that ended in a crash (mutant: how):", crashed)
    errors, counts, score = check(report, argv[2], runs, crashed, float(argv[4]))
    print("harness runs logged:", runs)
    print("mutants:", counts)
    if score is not None:
        print("mutation score: %.2f%%" % score)
    for e in errors:
        print("::error::" + e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
