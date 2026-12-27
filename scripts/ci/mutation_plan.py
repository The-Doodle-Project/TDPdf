#!/usr/bin/env python3
"""Which mutation shards run tonight, and has each one had a good result lately?

  mutation_plan.py plan          prints the shards for this run (ONLY=names, "none" or empty = tonight's)
  mutation_plan.py fresh         red when a shard has no green run on main for MAX_AGE days
  mutation_plan.py --self-test

`fresh` needs GITHUB_SERVER_URL, GITHUB_REPOSITORY and TOKEN (read is enough).
Both are red when mutation.yml does not hold exactly the shards of NIGHTS, in that order and each waiting for the
one before it: so none is forgotten, none starts beside another, and a night's shards run back to back.
A job is a shard only when its key is a shard of NIGHTS in lower case; any other job must be listed in NOT_SHARDS.
Each shard job must be written exactly as expected: its runner, container limit, time cap and the shared steps.
"""
import datetime as dt
import json
import os
import pathlib
import re
import sys
import urllib.request

WORKFLOW = ".forgejo/workflows/mutation.yml"
# Three or four shards a night, Monday first, so that 26 fit in a week. The measured ones and the unmeasured ones are
# mixed, and the parts of one file are on different nights.
NIGHTS = (
    ("probe", "MenuLayouts", "PdfRedaction-1", "PdfRedactionResidue-1"),
    ("MergePlan", "WindowPlacementMath", "PdfRedaction-2", "PdfRedactionResidue-2"),
    ("SpreadRows", "ZoomAnchorMath", "PdfRedaction-3", "PdfRedactionResidue-3"),
    ("MarkArrange", "PageRangeSpec", "PdfRedaction-4", "ProtectedSave-UpdateCheck"),
    ("ContextMenuModel-1", "FilePathPolicy", "PdfRedaction-5", "OutputGuard-UnappliedMarks"),
    ("ContextMenuModel-2", "FlattenResolution", "PdfRedactionHidden-1"),
    ("ContextMenuModel-3", "PdfRedactionHidden-2", "EncryptionScan-RedactionPictures"),
)
MAX_AGE = dt.timedelta(days=8)
# The nightly schedule starts here: until START + MAX_AGE a shard that has not had its turn yet is not late.
START = dt.datetime(2026, 12, 27, tzinfo=dt.timezone.utc)
JOB = "Stryker.NET, "
NOT_SHARDS = ("plan", "fresh")
RUNNER = "tdp-linux-batch"
LIMIT = "--memory=10g --memory-swap=10g"
CAP_MINUTES = 300
# The shared steps, written in the first shard's job, must hold these.
STEPS_MUST = ("bash scripts/ci/memory-limit.sh", "scripts/ci/mutation_report.py \"$f\"")


def shards():
    return [s for night in NIGHTS for s in night]


def jobs_of(workflow):
    """([(key, lines of the job without comments and blanks)], lines that belong to no job)."""
    jobs, stray = [], []
    parts = re.split(r"^jobs:[ \t]*$", workflow, maxsplit=1, flags=re.M)
    for line in (parts[1] if len(parts) == 2 else "").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key = re.fullmatch(r"  ([\w-]+):\s*", line)
        if key:
            jobs.append((key[1], []))
        elif jobs and line.startswith("    "):
            jobs[-1][1].append(line.rstrip())
        else:
            stray.append(line)
    return jobs, stray


def mismatch(workflow):
    """Problems when the workflow's shard jobs are not the chain that NIGHTS describes."""
    known = {s.lower(): s for s in shards()}
    jobs, stray = jobs_of(workflow)
    problems = [f"{WORKFLOW}: cannot tell which job this belongs to: {line.strip()}" for line in stray]
    names, before = [], None
    for key, lines in jobs:
        if key in NOT_SHARDS:
            continue
        if key not in known:
            problems.append(f"{WORKFLOW}, job {key}: neither a shard of NIGHTS nor listed in NOT_SHARDS")
            continue
        shard, first = known[key], key == shards()[0].lower()
        names.append(shard)
        cut = next((i for i, ln in enumerate(lines) if ln.startswith("    steps:")), len(lines))
        head, steps = lines[:cut], lines[cut:]
        want = [f"    name: {JOB}{shard}",
                f"    needs: [plan, {before}]" if before else "    needs: plan",
                f"    if: ${{{{ always() && contains(format(' {{0}} ', needs.plan.outputs.shards), ' {shard} ') }}}}",
                f"    runs-on: {RUNNER}",
                "    container:",
                f"      options: {LIMIT}",
                f"    timeout-minutes: {CAP_MINUTES}"]
        env = [ln for ln in head if ln.startswith(f"    env: {{ SHARD: {shard}, ")]
        for line in want:
            if head.count(line) != 1:
                problems.append(f"{WORKFLOW}, job {key}: expected `{line.strip()}`")
        for line in head:
            if line not in want and line not in env:
                problems.append(f"{WORKFLOW}, job {key}: unexpected `{line.strip()}`")
        if len(env) != 1:
            problems.append(f"{WORKFLOW}, job {key}: expected one `env: {{ SHARD: {shard}, ...`")
        options = f"      options: {LIMIT}"
        if "    container:" in head and options in head and head.index(options) != head.index("    container:") + 1:
            problems.append(f"{WORKFLOW}, job {key}: the limit must stand under `container:`")
        if first:
            body = "\n".join(steps[1:])
            if (steps[:1] != ["    steps: &shard_steps"] or any(not ln.startswith("      ") for ln in steps[1:])
                    or any(must not in body for must in STEPS_MUST)):
                problems.append(f"{WORKFLOW}, job {key}: expected `steps: &shard_steps` with the memory check and the report check")
        elif steps != ["    steps: *shard_steps"]:
            problems.append(f"{WORKFLOW}, job {key}: expected `steps: *shard_steps` and nothing after it")
        before = key
    if names != shards():
        problems.append(f"{WORKFLOW} holds the shards {names}, NIGHTS says {shards()}")
    return problems


def pick(only, now):
    words = only.split()
    if not words:
        return list(NIGHTS[now.weekday()])
    if words == ["none"]:
        return []
    unknown = [w for w in words if w not in shards()]
    if unknown:
        raise SystemExit(f"::error::no such shard: {' '.join(unknown)}")
    return words


def when(text):
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def stale(tasks, now):
    """{shard: last green start on main, or None} for every shard that is too old."""
    last = {}
    for t in tasks:
        name = t["name"].removeprefix(JOB)
        if t["name"].startswith(JOB) and t["status"] == "success" and t["head_branch"] == "main":
            last[name] = max(last.get(name, when(t["created_at"])), when(t["created_at"]))
    return {s: last.get(s) for s in shards() if now - max(last.get(s, START), START) > MAX_AGE}


def fetch(now):
    base = f"{os.environ['GITHUB_SERVER_URL']}/api/v1/repos/{os.environ['GITHUB_REPOSITORY']}/actions/tasks"
    out = []
    for page in range(1, 101):
        req = urllib.request.Request(f"{base}?limit=50&page={page}",
                                     headers={"Authorization": f"token {os.environ['TOKEN']}"})
        with urllib.request.urlopen(req, timeout=60) as r:
            rows = json.load(r)["workflow_runs"]
        out += rows
        # Newest first. A page wholly older than the limit ends it.
        if not rows or all(now - when(t["created_at"]) > MAX_AGE for t in rows):
            break
    if not out:
        raise SystemExit("::error::Forgejo returned no runs at all, so nothing was checked")
    return out


def self_test():
    now = START + dt.timedelta(days=30)
    def task(shard, days, status="success", branch="main"):
        return {"name": JOB + shard, "status": status, "head_branch": branch,
                "created_at": (now - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    good = [task(s, 7) for s in shards()]
    rest = good[1:]
    first = shards()[0]
    names = shards()
    def job(shard, before):
        needs = f"[plan, {before.lower()}]" if before else "plan"
        steps = ("*shard_steps" if before else
                 "&shard_steps\n      - run: bash scripts/ci/memory-limit.sh\n"
                 '      - run: python3 -I scripts/ci/mutation_report.py "$f"')
        return (f"  {shard.lower()}:\n    name: {JOB}{shard}\n    needs: {needs}\n    if: ${{{{ always() && "
                f"contains(format(' {{0}} ', needs.plan.outputs.shards), ' {shard} ') }}}}\n"
                f"    runs-on: {RUNNER}\n    # a comment\n    container:\n      options: {LIMIT}\n"
                f"    timeout-minutes: {CAP_MINUTES}\n    env: {{ SHARD: {shard}, X: '' }}\n    steps: {steps}\n\n")
    jobs = [job(s, b) for s, b in zip(names, [None] + names)]
    flow = "on: x\n\njobs:\n  plan:\n    name: Choose\n\n  fresh:\n    name: Fresh\n\n" + "".join(jobs)
    last = names[-1]
    def red(old, new, index=-1):
        """Is the workflow refused when this one shard job is changed?"""
        assert old in jobs[index], old
        return bool(mismatch(flow.replace(jobs[index], jobs[index].replace(old, new))))
    def refuses(text):
        try:
            pick(text, now)
        except SystemExit:
            return True
        return False
    checks = {
        "26 shards, 3 or 4 a night, 7 nights":
            len(shards()) == len(set(shards())) == 26 and len(NIGHTS) == 7 and {len(n) for n in NIGHTS} == {3, 4},
        "a week's cycle is shorter than the age limit": dt.timedelta(days=len(NIGHTS)) < MAX_AGE,
        "seven nights cover every shard":
            sorted(s for d in range(7) for s in pick("", now + dt.timedelta(days=d))) == sorted(shards()),
        "names are taken as given": pick("MergePlan probe", now) == ["MergePlan", "probe"],
        "none starts nothing": pick("none", now) == [],
        "all is refused: the host is shared": refuses("all"),
        "an unknown name is refused": refuses("MergePlam"),
        "all green within a week": stale(good, now) == {},
        "9 days old is late": list(stale(rest + [task(first, 9)], now)) == [first],
        "never run is late": stale(rest, now) == {first: None},
        "a skipped, failed or cancelled run does not count":
            list(stale(rest + [task(first, 1, s) for s in ("skipped", "failure", "cancelled")], now)) == [first],
        "a run on another branch does not count":
            list(stale(rest + [task(first, 1, branch="x")], now)) == [first],
        "the newest run counts, in any order": stale(rest + [task(first, 1), task(first, 20)], now) == {},
        "nothing is late in the first 8 days": stale([], START + dt.timedelta(days=7)) == {},
        "after 8 days with no run everything is late": len(stale([], START + dt.timedelta(days=9))) == 26,
        "the workflow and the plan agree": mismatch(flow) == [],
        "a shard missing from the plan is red": bool(mismatch(flow + job("New", last))),
        "a job that is neither a shard nor listed is red":
            len(mismatch(flow + "  report:\n    name: Report\n    env: { SHARD: probe, X: '' }\n")) == 1,
        "a job written another way is red": bool(mismatch(flow + '  "x": { runs-on: y }\n')),
        "a shard missing from the workflow is red": len(mismatch(flow.replace(jobs[-1], ""))) == 1,
        "a shard that waits for nobody is red": red(f", {names[-2].lower()}", ""),
        "a shard whose condition names another is red": red(f"' {last} '", f"' {last}x '"),
        "a shard on another runner is red": red(f"runs-on: {RUNNER}", "runs-on: tdp-linux"),
        "a shard with no container limit is red": red(f"    container:\n      options: {LIMIT}\n", ""),
        "a shard with a larger limit is red": red("--memory=10g ", "--memory=20g "),
        "a limit that is not the container's is red": red("    container:\n", "    services:\n"),
        "a limit above its container line is red":
            red(f"    container:\n      options: {LIMIT}\n", f"      options: {LIMIT}\n    container:\n"),
        "a shard with another time cap is red": red(f"timeout-minutes: {CAP_MINUTES}", "timeout-minutes: 360"),
        "a shard with its own steps is red": red("steps: *shard_steps", "steps:\n      - run: true"),
        "a shard with an extra line is red": red("    env:", "    continue-on-error: true\n    env:"),
        "shared steps without the memory check are red": red("bash scripts/ci/memory-limit.sh", "true", 0),
    }
    for name, ok in checks.items():
        print(("ok   " if ok else "FAIL ") + name)
    return 0 if all(checks.values()) else 1


def main():
    mode = sys.argv[1] if len(sys.argv) == 2 else ""
    if mode == "--self-test":
        return self_test()
    if mode not in ("plan", "fresh"):
        print(__doc__)
        return 2
    problems = mismatch(pathlib.Path(WORKFLOW).read_text("utf-8"))
    for p in problems:
        print(f"::error::{p}", file=sys.stderr)
    if problems:
        return 1
    now = dt.datetime.now(dt.timezone.utc)
    if mode == "plan":
        print(" ".join(pick(os.environ.get("ONLY", ""), now)))
        return 0
    late = stale(fetch(now), now)
    for shard, last in late.items():
        print(f"::error::{shard}: no green run on main for {MAX_AGE.days} days (last: {last or 'never'}). "
              f"Start it by name: mutation.yml, only={shard}")
    if not late:
        print(f"all {len(shards())} shards had a green run on main in the last {MAX_AGE.days} days, or are not due yet")
    return 1 if late else 0


if __name__ == "__main__":
    sys.exit(main())
