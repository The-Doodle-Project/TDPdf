#!/usr/bin/env python3
"""Every workflow test of who started a run must be the one agreed list.

Each job in GUARDS (the list) and STORE_GUARDS (the shorter Store list) must hold exactly that many of them, so a
guard cannot be lost or move to another job. Every job that may run on a machine of ours that is not a Linux one (any
runs-on that is not in LINUX) must also have the list in its own `if:`, as a condition that nothing can bypass
(joined with && only).

A job whose `if:` names an account that no longer starts runs is skipped, and a
skipped job still looks green. So the list lives here, workflows repeat it word
for word, and any other test of the actor fails the build.

A Store submission has a shorter list: the owner, the administrator account and
the release program, not the shared agents account. Every step that submits must
carry that list itself, and-ed with "first run only": Forgejo keeps the first
starter's name on a re-run. The tag-push hand-over, which runs on as the release
program, must ask for the Store only on the same two conditions.

This reads the files as text. It catches the plausible slips, not someone who
sets out to get round it.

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
STORE_CLAUSE = "(" + " || ".join(
    ["github.actor == github.repository_owner"]
    + [f"github.actor == '{a}'" for a in ACCOUNTS if a != "tdp-agents"]) + ")"
# What submits to the Store, and what starts a release run under the release program's name.
SUBMITS = "publish-store.py"
HANDS_OVER = "release.yml/dispatches"
NEVER_CALLED = "store.yml/dispatches"
# == 1 and not <= 1: an empty value would pass <=.
FIRST_RUN = "github.run_attempt == 1"
HAND_OVER_LINES = ("MAY_STORE: ${{ " + STORE_CLAUSE + " && " + FIRST_RUN + " }}", "SKIP_STORE=true",
                   '[ "$MAY_STORE" = true ] && SKIP_STORE=false')
HAND_OVER_INPUT = '\\"skip_store\\":\\"$SKIP_STORE\\"'
FOLDERS = (".forgejo", ".github")
# The jobs on our Windows machine (and the one that feeds them), and the one that writes to storage and the Store.
GUARDS = {".forgejo/workflows/esign-smoke.yml": {"smoke": 1},
          ".forgejo/workflows/screenshots.yml": {"fetch": 1, "capture": 1, "install-clean": 1},
          ".forgejo/workflows/store.yml": {"store": 1}}
STORE_GUARDS = {".forgejo/workflows/release.yml": {"dispatch": 1, "release": 1},
                ".forgejo/workflows/store.yml": {"store": 1}}
# Runners that need no guard. Anything else, an expression too, counts as a Windows runner.
LINUX = re.compile(r"tdp-linux(?:-batch)?|ubuntu-[\w.]+")
# Expressions ignore case, and github['actor'] is the same as github.actor.
ACTOR = re.compile(
    r"(?<![a-z])actor(?:_id)?\b|\bsender\b|\buser\b\W{1,4}login\b|"
    + "|".join(re.escape(a) for a in ACCOUNTS), re.I)


def blocks(lines):
    """Yields (job header, step text) for each step of each job; comments are already gone."""
    header, step, in_steps = [], [], False
    for line in lines + ["  end:"]:
        indent = len(line) - len(line.lstrip(" "))
        new_job = indent == 2 and line.rstrip().endswith(":")
        if in_steps and (new_job or line.startswith("      - ")):
            yield "\n".join(header), "\n".join(step)
            step = []
        if new_job:
            header, step, in_steps = [], [], False
        elif line.strip() == "steps:":
            in_steps = True
        elif in_steps:
            step.append(line)
        else:
            header.append(line)


def store_routes(name, lines):
    """Problems with the ways this file can reach the Store."""
    problems = []
    if any(NEVER_CALLED in line for line in lines):
        problems.append(f"{name}: starts the Store workflow itself")
    for header, step in blocks(lines):
        if SUBMITS in step:
            condition = [l for l in step.splitlines() if l.strip().startswith(("if:", "- if:"))]
            needed = STORE_CLAUSE + " && " + FIRST_RUN
            if not any(needed in l and "||" not in l.replace(STORE_CLAUSE, "") for l in condition):
                problems.append(f"{name}: a step submits to the Store without '{needed}' and-ed into its own if:")
        if HANDS_OVER in step:
            text = header + "\n" + step
            if (HAND_OVER_INPUT not in step or not all(x in text for x in HAND_OVER_LINES)
                    or text.count("MAY_STORE:") != 1 or text.count("SKIP_STORE=") != 2):
                problems.append(f"{name}: starts a release run without limiting the Store as agreed")
    return problems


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


def check(root, guards, store_guards=None):
    """Returns (problems, number of agreed tests found)."""
    problems, found, store_guards = [], 0, store_guards or {}
    counts = ((CLAUSE, {}), (STORE_CLAUSE, {}))
    files = [p for d in FOLDERS for p in sorted((root / d).rglob("*"))
             if p.suffix in (".yml", ".yaml")]
    for path in files:
        name, live = path.relative_to(root).as_posix(), []
        lines = path.read_text("utf-8").splitlines()
        problems += store_routes(name, [ln for ln in lines if not ln.lstrip().startswith("#")])
        for number, line in enumerate(lines, 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            live.append(line)
            found += line.count(CLAUSE) + line.count(STORE_CLAUSE)
            if ACTOR.search(line.replace(CLAUSE, "").replace(STORE_CLAUSE, "")):
                problems.append(f"{name}:{number}: {line.strip()}")
        jobs = {}
        if path.parent.name == "workflows":
            jobs = jobs_of(live)
            if not jobs:
                problems.append(f"{name}: the jobs cannot be told apart, so no guard can be checked")
                jobs = {}
            for job, body in jobs.items():
                runner = [ln.split(":", 1)[1].split(" #")[0].strip() for ln in body if ln.startswith("    runs-on:")]
                if not (len(runner) == 1 and LINUX.fullmatch(runner[0])) and not guarded(body):
                    problems.append(f"{name}, job {job}: may run on a Windows runner and has no owner-only `if:`")
        for clause, count in counts:
            outside = sum(ln.count(clause) for ln in live)
            for job, body in jobs.items():
                n = sum(ln.count(clause) for ln in body)
                outside -= n
                if n:
                    count[name, job] = n
            if outside:
                count[name, "(no job)"] = outside
    for (clause, count), table, what, label in zip(
            counts, (guards, store_guards), ("owner-only tests", "Store account tests"), ("GUARDS", "STORE_GUARDS")):
        want = {(f, job): n for f, jobs in table.items() for job, n in jobs.items()}
        for name, job in sorted(set(count) | set(want)):
            if count.get((name, job), 0) != want.get((name, job), 0):
                problems.append(f"{name}, job {job}: {count.get((name, job), 0)} {what}, "
                                f"{label} says {want.get((name, job), 0)}")
    return problems, found


def store_self_test():
    good = f"{STORE_CLAUSE} && {FIRST_RUN}"

    def step(condition, job=""):
        cond = f"        if: {condition}\n" if condition else ""
        head = f"    if: {job}\n" if job else ""
        return f"jobs:\n  a:\n{head}    runs-on: x\n    steps:\n      - name: s\n{cond}        run: python3 publish-store.py\n"

    def hand(env=HAND_OVER_LINES[0], body=HAND_OVER_INPUT, extra=""):
        return ("jobs:\n  d:\n    env:\n      " + env + "\n    steps:\n      - name: s\n" + extra + "        run: |\n"
                "          SKIP_STORE=true\n          [ \"$MAY_STORE\" = true ] && SKIP_STORE=false\n"
                "          curl -d \"{" + body + "}\" $API/release.yml/dispatches\n")

    cases = [
        ("the step limits the submission", step(f"x && {good}"), True),
        ("only the job limits it", step("", job=good), False),
        ("the shared account may submit", step(f"{CLAUSE} && {FIRST_RUN}"), False),
        ("a re-run may submit", step(STORE_CLAUSE), False),
        ("first runs compared with <=", step(f"{STORE_CLAUSE} && github.run_attempt <= 1"), False),
        ("an or around the list", step(f"{good} || inputs.force == 'true'"), False),
        ("nobody is asked", step(""), False),
        ("a hand-over that limits the Store", hand(), True),
        ("a hand-over that says nothing", hand(body="x"), False),
        ("a hand-over that lets the shared account", hand(env=f"MAY_STORE: ${{{{ {CLAUSE} }}}}"), False),
        ("a step that overrides the answer", hand(extra="        env:\n          MAY_STORE: true\n"), False),
        ("a third say on skipping", hand(extra="        x: SKIP_STORE=false\n"), False),
        ("starting the Store workflow", "run: curl $API/actions/workflows/store.yml/dispatches", False),
    ]
    bad = 0
    for name, text, clean in cases:
        ok = (not store_routes("a.yml", text.splitlines())) == clean
        bad += not ok
        print(("ok   " if ok else "FAIL ") + name)
    return bad


def self_test():
    old = CLAUSE.replace(" || github.actor == 'akadmin'", "")
    def job(name, *lines, runner="tdp-linux"):
        return f"  {name}:\n    runs-on: {runner}\n" + "".join(f"    {ln}\n" for ln in lines)
    def flow(*jobs):
        return "on: x\njobs:\n" + "".join(jobs)
    one = {"a": 1}
    windows = "tdp-windows-capture"
    cases = [  # name, workflow, GUARDS of the file, problems, agreed tests
        ("the agreed list", flow(job("a", f"if: {CLAUSE} && inputs.x")), one, 0, 1),
        ("a list with an account missing", flow(job("a", f"if: {old}")), {}, 1, 0),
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
        ("the Store list where none is agreed", flow(job("a", f"if: {STORE_CLAUSE}")), {}, 1, 1),
        ("the agreed Store list", flow(job("a", f"if: {STORE_CLAUSE}")), {}, 0, 1, {"a": 1}),
        ("a lost Store guard", flow(job("a")), {}, 1, 0, {"a": 1}),
        ("a Store guard that moved to another job",
         flow(job("a"), job("b", f"if: {STORE_CLAUSE}")), {}, 2, 1, {"a": 1}),
        ("a Store list outside every job", f"env:\n  x: {STORE_CLAUSE}\n" + flow(job("a")), {}, 1, 1),
        ("a Windows job with only the Store list",
         flow(job("a", f"if: {STORE_CLAUSE}", runner=windows)), {}, 1, 1, {"a": 1}),
        ("the whole check looks for Store routes",
         flow(job("a", "steps:", "  - run: python3 publish-store.py")), {}, 1, 0),
    ]
    bad = 0
    for name, text, guards, problems, found, *store in cases:
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp, ".forgejo", "workflows")
            folder.mkdir(parents=True)
            (folder / "a.yml").write_text(text, "utf-8")
            tables = [{".forgejo/workflows/a.yml": t} if t else {} for t in (guards, *(store or [{}]))]
            got = check(pathlib.Path(tmp), *tables)
        ok = (len(got[0]), got[1]) == (problems, found)
        bad += not ok
        print(("ok   " if ok else "FAIL ") + name + ("" if ok else f" {got}"))
    bad += store_self_test()
    return 1 if bad else 0


def main():
    if sys.argv[1:] == ["--self-test"]:
        return self_test()
    root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    problems, found = check(root, GUARDS, STORE_GUARDS)
    for problem in problems:
        print(f"::error::{problem}")
    if problems:
        print(f"Use exactly this for an actor test, or change the list in scripts/ci/actor_gate.py: {CLAUSE}")
        print(f"For anything that can submit to the Store: {STORE_CLAUSE}")
        return 1
    print(f"{found} actor tests, all with the agreed accounts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
