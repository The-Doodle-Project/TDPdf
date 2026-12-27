#!/usr/bin/env python3
"""Every workflow test of who started a run must be the one agreed list.

Each file in GUARDS must hold exactly that many of them, so a guard cannot be lost either.

A job whose `if:` names an account that no longer starts runs is skipped, and a
skipped job still looks green. So the list lives here, workflows repeat it word
for word, and any other test of the actor fails the build.

A Store submission has a shorter list: the owner, the administrator account and
the release program, not the shared agents account. Every step that submits must
carry that list, and the tag-push hand-over, which runs on as the release program,
must ask for the Store only if the person who pushed is on it.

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
HAND_OVER_LINES = ("MAY_STORE: ${{ " + STORE_CLAUSE + " }}", "SKIP_STORE=true",
                   '[ "$MAY_STORE" = true ] && SKIP_STORE=false')
HAND_OVER_INPUT = '\\"skip_store\\":\\"$SKIP_STORE\\"'
FOLDERS = (".forgejo", ".github")
# The jobs on our Windows machine, and the one that writes to storage and the Store.
GUARDS = {".forgejo/workflows/esign-smoke.yml": 1, ".forgejo/workflows/screenshots.yml": 3}
STORE_GUARDS = {".forgejo/workflows/release.yml": 2, ".forgejo/workflows/store.yml": 1}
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
    for header, step in blocks(lines):
        condition = [l for l in header.splitlines() + step.splitlines() if l.strip().startswith("if:")]
        if SUBMITS in step and not any(STORE_CLAUSE in l for l in condition):
            problems.append(f"{name}: a step submits to the Store without the Store account list in its if:")
        if HANDS_OVER in step:
            text = header + "\n" + step
            if HAND_OVER_INPUT not in step or not all(x in text for x in HAND_OVER_LINES):
                problems.append(f"{name}: starts a release run without limiting the Store to the Store accounts")
    return problems


def check(root, guards, store_guards=None):
    """Returns (problems, number of agreed tests found)."""
    problems, found, count, store_count = [], 0, {}, {}
    store_guards = store_guards or {}
    files = [p for d in FOLDERS for p in sorted((root / d).rglob("*"))
             if p.suffix in (".yml", ".yaml")]
    for path in files:
        lines = path.read_text("utf-8").splitlines()
        name = path.relative_to(root).as_posix()
        problems += store_routes(name, [l for l in lines if not l.lstrip().startswith("#")])
        for number, line in enumerate(lines, 1):
            if line.lstrip().startswith("#"):
                continue
            found += line.count(CLAUSE) + line.count(STORE_CLAUSE)
            count[name] = count.get(name, 0) + line.count(CLAUSE)
            store_count[name] = store_count.get(name, 0) + line.count(STORE_CLAUSE)
            if ACTOR.search(line.replace(CLAUSE, "").replace(STORE_CLAUSE, "")):
                problems.append(f"{path.relative_to(root)}:{number}: {line.strip()}")
    for name in sorted({n for n in count if count[n]} | set(guards)):
        if count.get(name, 0) != guards.get(name, 0):
            problems.append(f"{name}: {count.get(name, 0)} owner-only tests, GUARDS says {guards.get(name, 0)}")
    for name in sorted({n for n in store_count if store_count[n]} | set(store_guards)):
        if store_count.get(name, 0) != store_guards.get(name, 0):
            problems.append(f"{name}: {store_count.get(name, 0)} Store account tests, STORE_GUARDS says {store_guards.get(name, 0)}")
    return problems, found


def store_self_test():
    step = "jobs:\n  a:\n{job}    runs-on: x\n    steps:\n      - name: s\n{cond}        run: python3 publish-store.py\n"
    hand = ("jobs:\n  d:\n    env:\n      {env}\n    steps:\n      - name: s\n        run: |\n"
            "          SKIP_STORE=true\n          [ \"$MAY_STORE\" = true ] && SKIP_STORE=false\n"
            "          curl -d \"{{{body}}}\" $API/release.yml/dispatches\n")
    cases = [
        ("the job limits the submission", step.format(job=f"    if: {STORE_CLAUSE}\n", cond=""), True),
        ("the step limits the submission", step.format(job="", cond=f"        if: {STORE_CLAUSE} && x\n"), True),
        ("the shared account may submit", step.format(job=f"    if: {CLAUSE}\n", cond=""), False),
        ("nobody is asked", step.format(job="", cond=""), False),
        ("a hand-over that limits the Store", hand.format(env=HAND_OVER_LINES[0], body=HAND_OVER_INPUT), True),
        ("a hand-over that says nothing", hand.format(env=HAND_OVER_LINES[0], body="x"), False),
        ("a hand-over that lets the shared account", hand.format(env=f"MAY_STORE: ${{{{ {CLAUSE} }}}}", body=HAND_OVER_INPUT), False),
    ]
    bad = 0
    for name, text, clean in cases:
        ok = (not store_routes("a.yml", text.splitlines())) == clean
        bad += not ok
        print(("ok   " if ok else "FAIL ") + name)
    return bad


def self_test():
    old = CLAUSE.replace(" || github.actor == 'akadmin'", "")
    cases = [
        ("the agreed list", f"if: {CLAUSE} && inputs.x", 0, 1),
        ("a list with an account missing", f"if: {old}", 1, 0),
        ("the owner alone", "if: github.actor == github.repository_owner", 1, 0),
        ("one more test beside the list", f"if: {CLAUSE} && github.actor != 'x'", 1, 1),
        ("the other spellings", "if: github['Actor'] == 'x'", 1, 0),
        ("triggering_actor", "if: github.triggering_actor == 'x'", 1, 0),
        ("the shell variable", 'run: test "$GITHUB_ACTOR" = x', 1, 0),
        ("the event's sender", "if: github.event.sender.login == 'x'", 1, 0),
        ("a pull request's author", "if: github.event.pull_request.user.login != 'x'", 1, 0),
        ("a folded condition", "      github.actor == 'x'", 1, 0),
        ("a comment", "# only github.actor may start this", 0, 0),
        ("a lost guard", "runs-on: x", 1, 0),
        ("an unrelated word", "run: echo refactor factor", 0, 0),
    ]
    bad = 0
    for name, text, problems, found in cases:
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp, ".forgejo", "workflows")
            folder.mkdir(parents=True)
            (folder / "a.yml").write_text(text + "\n", "utf-8")
            got = check(pathlib.Path(tmp), {".forgejo/workflows/a.yml": 1} if CLAUSE in text or name == "a lost guard" else {})
        ok = (len(got[0]), got[1]) == (problems, found)
        bad += not ok
        print(("ok   " if ok else "FAIL ") + name)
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
