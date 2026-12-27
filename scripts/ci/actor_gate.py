#!/usr/bin/env python3
"""Every workflow test of who started a run must be the one agreed list.

Each job in GUARDS must hold exactly that many of them, so a guard cannot be lost or move to another job. Every job
that may run on a machine of ours that is not a Linux one (any runs-on that is not in LINUX) must also have the list in
its own `if:`, as a condition that nothing can bypass (joined with && only).

A job whose `if:` names an account that no longer starts runs is skipped, and a
skipped job still looks green. So the list lives here, workflows repeat it word
for word, and any other test of the actor fails the build.

Usage: actor_gate.py [repo root]    or    actor_gate.py --self-test
"""
import pathlib
import re
import sys
import tempfile

ACCOUNTS = ("tdpdf-release-dispatch-bot", "akadmin", "tdp-agents")
CLAUSE = "(" + " || ".join(
    ["github.actor == github.repository_owner"]
    + [f"github.actor == '{a}'" for a in ACCOUNTS]) + ")"
FOLDERS = (".forgejo", ".github")
# The jobs on our Windows machine (and the one that feeds them), and the one that writes to storage and the Store.
GUARDS = {".forgejo/workflows/esign-smoke.yml": {"smoke": 1},
          ".forgejo/workflows/screenshots.yml": {"fetch": 1, "capture": 1, "install-clean": 1},
          ".forgejo/workflows/store.yml": {"store": 1}}
# Runners that need no guard. Anything else, an expression too, counts as a Windows runner.
LINUX = re.compile(r"tdp-linux(?:-batch)?|ubuntu-[\w.]+")
# Expressions ignore case, and github['actor'] is the same as github.actor.
ACTOR = re.compile(
    r"(?<![a-z])actor(?:_id)?\b|\bsender\b|\buser\b\W{1,4}login\b|"
    + "|".join(re.escape(a) for a in ACCOUNTS), re.I)


def jobs_of(lines):
    """{job: its lines} from a workflow's lines without comments and blanks; None when a line belongs to no job."""
    jobs, key, inside = {}, None, False
    for line in lines:
        if not line.startswith(" "):
            inside, key = line.rstrip() == "jobs:", None
        elif inside:
            found = re.fullmatch(r"  ([\w-]+):\s*", line)
            if found:
                key = found[1]
                jobs[key] = []
            elif key and line.startswith("    "):
                jobs[key].append(line)
            else:
                return None
    return jobs


def guarded(lines):
    """Is the list a condition of the job that nothing gets around?"""
    values = [ln[len("    if:"):].strip() for ln in lines if ln.startswith("    if:")]
    if len(values) != 1:
        return False
    text = values[0]
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2]
    parts, depth, last = [], 0, 0
    for i, c in enumerate(text):
        depth += (c == "(") - (c == ")")
        if depth == 0 and text[i:i + 2] in ("&&", "||"):
            if text[i:i + 2] == "||":
                return False
            parts.append(text[last:i])
            last = i + 2
    parts.append(text[last:])
    return CLAUSE in [p.strip() for p in parts]


def check(root, guards):
    """Returns (problems, number of agreed tests found)."""
    problems, found, count = [], 0, {}
    files = [p for d in FOLDERS for p in sorted((root / d).rglob("*"))
             if p.suffix in (".yml", ".yaml")]
    for path in files:
        name, live = path.relative_to(root).as_posix(), []
        for number, line in enumerate(path.read_text("utf-8").splitlines(), 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            live.append(line)
            found += line.count(CLAUSE)
            if ACTOR.search(line.replace(CLAUSE, "")):
                problems.append(f"{name}:{number}: {line.strip()}")
        outside = sum(ln.count(CLAUSE) for ln in live)
        if path.parent.name == "workflows":
            jobs = jobs_of(live)
            if not jobs:
                problems.append(f"{name}: the jobs cannot be told apart, so no guard can be checked")
                jobs = {}
            for job, lines in jobs.items():
                n = sum(ln.count(CLAUSE) for ln in lines)
                outside -= n
                if n:
                    count[name, job] = n
                runner = [ln.split(":", 1)[1].split(" #")[0].strip() for ln in lines if ln.startswith("    runs-on:")]
                if not (len(runner) == 1 and LINUX.fullmatch(runner[0])) and not guarded(lines):
                    problems.append(f"{name}, job {job}: may run on a Windows runner and has no owner-only `if:`")
        if outside:
            count[name, "(no job)"] = outside
    want = {(f, job): n for f, jobs in guards.items() for job, n in jobs.items()}
    for name, job in sorted(set(count) | set(want)):
        if count.get((name, job), 0) != want.get((name, job), 0):
            problems.append(f"{name}, job {job}: {count.get((name, job), 0)} owner-only tests, "
                            f"GUARDS says {want.get((name, job), 0)}")
    return problems, found


def self_test():
    old = CLAUSE.replace(" || github.actor == 'tdp-agents'", "")
    def job(name, *lines, runner="tdp-linux"):
        return f"  {name}:\n    runs-on: {runner}\n" + "".join(f"    {ln}\n" for ln in lines)
    def flow(*jobs):
        return "on: x\njobs:\n" + "".join(jobs)
    one = {"a": 1}
    windows = "tdp-windows-capture"
    cases = [  # name, workflow, GUARDS of the file, problems, agreed tests
        ("the agreed list", flow(job("a", f"if: {CLAUSE} && inputs.x")), one, 0, 1),
        ("a list without the new account", flow(job("a", f"if: {old}")), {}, 1, 0),
        ("the owner alone", flow(job("a", "if: github.actor == github.repository_owner")), {}, 1, 0),
        ("one more test beside the list", flow(job("a", f"if: {CLAUSE} && github.actor != 'x'")), one, 1, 1),
        ("the other spellings", flow(job("a", "if: github['Actor'] == 'x'")), {}, 1, 0),
        ("triggering_actor", flow(job("a", "if: github.triggering_actor == 'x'")), {}, 1, 0),
        ("the shell variable", flow(job("a", 'run: test "$GITHUB_ACTOR" = x')), {}, 1, 0),
        ("the event's sender", flow(job("a", "if: github.event.sender.login == 'x'")), {}, 1, 0),
        ("a pull request's author", flow(job("a", "if: github.event.pull_request.user.login != 'x'")), {}, 1, 0),
        ("a folded condition", flow(job("a", "if: >", "  github.actor == 'x'")), {}, 1, 0),
        ("a comment", flow(job("a", "# only github.actor may start this")), {}, 0, 0),
        ("an unrelated word", flow(job("a", "run: echo refactor factor")), {}, 0, 0),
        ("a lost guard", flow(job("a")), one, 1, 0),
        ("a guard that moved to another job", flow(job("a"), job("b", f"if: {CLAUSE}")), one, 2, 1),
        ("two guards in one job, none in the other",
         flow(job("a", f"if: {CLAUSE}", f"x: {CLAUSE}"), job("b")), {"a": 1, "b": 1}, 2, 2),
        ("a Windows job with the list", flow(job("a", f"if: always() && {CLAUSE}", runner=windows)), one, 0, 1),
        ("a new Windows job with no guard", flow(job("a", runner=windows)), {}, 1, 0),
        ("a runner from a variable, no guard", flow(job("a", runner="${{ vars.R || 'tdp-linux' }}")), {}, 1, 0),
        ("a Windows job guarded only in a step",
         flow(job("a", "steps:", f"  - if: {CLAUSE}", runner=windows)), one, 1, 1),
        ("a guard that || gets around", flow(job("a", f"if: {CLAUSE} || always()", runner=windows)), one, 1, 1),
        ("a job written another way", "jobs:\n  a: { runs-on: tdp-windows-capture }\n", {}, 1, 0),
    ]
    bad = 0
    for name, text, guards, problems, found in cases:
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp, ".forgejo", "workflows")
            folder.mkdir(parents=True)
            (folder / "a.yml").write_text(text, "utf-8")
            got = check(pathlib.Path(tmp), {".forgejo/workflows/a.yml": guards} if guards else {})
        ok = (len(got[0]), got[1]) == (problems, found)
        bad += not ok
        print(("ok   " if ok else "FAIL ") + name + ("" if ok else f" {got}"))
    return 1 if bad else 0


def main():
    if sys.argv[1:] == ["--self-test"]:
        return self_test()
    root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    problems, found = check(root, GUARDS)
    for problem in problems:
        print(f"::error::{problem}")
    if problems:
        print(f"Use exactly this for an actor test, or change the list in scripts/ci/actor_gate.py: {CLAUSE}")
        return 1
    print(f"{found} actor tests, all with the agreed accounts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
