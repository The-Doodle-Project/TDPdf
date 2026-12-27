#!/usr/bin/env python3
"""Every workflow test of who started a run must be the one agreed list.

Each file in GUARDS must hold exactly that many of them, so a guard cannot be lost either.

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
# The jobs on our Windows machine, and the one that writes to storage and the Store.
GUARDS = {".forgejo/workflows/esign-smoke.yml": 1, ".forgejo/workflows/screenshots.yml": 3, ".forgejo/workflows/store.yml": 1}
# Expressions ignore case, and github['actor'] is the same as github.actor.
ACTOR = re.compile(
    r"(?<![a-z])actor(?:_id)?\b|\bsender\b|\buser\b\W{1,4}login\b|"
    + "|".join(re.escape(a) for a in ACCOUNTS), re.I)


def check(root, guards):
    """Returns (problems, number of agreed tests found)."""
    problems, found, count = [], 0, {}
    files = [p for d in FOLDERS for p in sorted((root / d).rglob("*"))
             if p.suffix in (".yml", ".yaml")]
    for path in files:
        for number, line in enumerate(path.read_text("utf-8").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            found += line.count(CLAUSE)
            name = path.relative_to(root).as_posix()
            count[name] = count.get(name, 0) + line.count(CLAUSE)
            if ACTOR.search(line.replace(CLAUSE, "")):
                problems.append(f"{path.relative_to(root)}:{number}: {line.strip()}")
    for name in sorted({n for n in count if count[n]} | set(guards)):
        if count.get(name, 0) != guards.get(name, 0):
            problems.append(f"{name}: {count.get(name, 0)} owner-only tests, GUARDS says {guards.get(name, 0)}")
    return problems, found


def self_test():
    old = CLAUSE.replace(" || github.actor == 'tdp-agents'", "")
    cases = [
        ("the agreed list", f"if: {CLAUSE} && inputs.x", 0, 1),
        ("a list without the new account", f"if: {old}", 1, 0),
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
