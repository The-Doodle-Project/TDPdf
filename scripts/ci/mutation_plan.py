#!/usr/bin/env python3
"""Which mutation shards run tonight, and has each one had a good result lately?

  mutation_plan.py plan          prints the shards for this run (ONLY=names, "none" or empty = tonight's)
  mutation_plan.py fresh         red when a shard has no green run on main for MAX_AGE days
  mutation_plan.py --self-test

`fresh` needs GITHUB_SERVER_URL, GITHUB_REPOSITORY and TOKEN (read is enough).
Both are red when mutation.yml does not hold exactly the shards of NIGHTS, in that order and each waiting for the
one before it: so none is forgotten, none starts beside another, and a night's two run back to back.
"""
import datetime as dt
import json
import os
import pathlib
import re
import sys
import urllib.request

WORKFLOW = ".forgejo/workflows/mutation.yml"
# Two shards a night, Monday first; a long one goes with a short one. One night has a free place.
NIGHTS = (
    ("probe", "MenuLayouts"),
    ("MergePlan", "WindowPlacementMath"),
    ("SpreadRows", "ZoomAnchorMath"),
    ("MarkArrange", "PageRangeSpec"),
    ("ContextMenuModel-1", "FilePathPolicy"),
    ("ContextMenuModel-2", "FlattenResolution"),
    ("ContextMenuModel-3",),
)
MAX_AGE = dt.timedelta(days=8)
# The nightly schedule starts here: until START + MAX_AGE a shard that has not had its turn yet is not late.
START = dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc)
JOB = "Stryker.NET, "


def shards():
    return [s for night in NIGHTS for s in night]


def mismatch(workflow):
    """Problems when the workflow's shard jobs are not the chain that NIGHTS describes."""
    jobs = re.findall(r"^  ([\w-]+):\n((?:(?:    .*)?\n)+)", workflow.split("\njobs:\n", 1)[-1] + "\n", re.M)
    names, problems, before = [], [], None
    for key, body in jobs:
        env = re.search(r"\bSHARD: ([\w-]+)", body)
        if not env:
            continue
        shard = env[1]
        names.append(shard)
        lines = [ln.strip() for ln in body.splitlines() if re.match(r"    \S", ln)]
        for want in (f"name: {JOB}{shard}",
                     f"needs: [plan, {before}]" if before else "needs: plan",
                     f"if: ${{{{ always() && contains(format(' {{0}} ', needs.plan.outputs.shards), ' {shard} ') }}}}"):
            if want not in lines:
                problems.append(f"{WORKFLOW}, job {key}: expected `{want}`")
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
    def job(shard, before):
        needs = f"[plan, {before.lower()}]" if before else "plan"
        return (f"  {shard.lower()}:\n    name: {JOB}{shard}\n    needs: {needs}\n    if: ${{{{ always() && "
                f"contains(format(' {{0}} ', needs.plan.outputs.shards), ' {shard} ') }}}}\n"
                f"    env: {{ SHARD: {shard}, X: '' }}\n    steps: *s\n\n")
    names = shards()
    jobs = [job(s, b) for s, b in zip(names, [None] + names)]
    flow = "on: x\n\njobs:\n  plan:\n    name: Choose\n\n" + "".join(jobs)
    last = names[-1]
    def refuses(text):
        try:
            pick(text, now)
        except SystemExit:
            return True
        return False
    checks = {
        "13 shards, at most 2 a night, 7 nights":
            len(shards()) == len(set(shards())) == 13 and len(NIGHTS) == 7 and max(map(len, NIGHTS)) == 2,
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
        "after 8 days with no run everything is late": len(stale([], START + dt.timedelta(days=9))) == 13,
        "the workflow and the plan agree": mismatch(flow) == [],
        "a shard missing from the plan is red": len(mismatch(flow + job("New", last))) == 1,
        "a shard missing from the workflow is red": len(mismatch(flow.replace(jobs[-1], ""))) == 1,
        "a shard that waits for nobody is red":
            len(mismatch(flow.replace(jobs[-1], jobs[-1].replace(f", {names[-2].lower()}", "")))) == 1,
        "a shard whose condition names another is red":
            len(mismatch(flow.replace(f"' {last} '", f"' {last}x '"))) == 1,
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
