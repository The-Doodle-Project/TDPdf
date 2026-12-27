#!/usr/bin/env python3
"""The verdict of a release run, channel by channel (release.yml).

The Store step is continue-on-error, so that a Store that refuses cannot stop Intune, the public release or the
screenshots. That leaves the release job green. This reads the job's outputs afterwards, prints the stage table
to the LOG (Forgejo drops the job summary), and fails when a channel that was meant to run failed.

  check      print the table (and append it to GITHUB_STEP_SUMMARY); exit 1 on a failed channel
  message    print `title=` and `message=` lines for the ntfy alert (append them to GITHUB_OUTPUT)
  --self-test

Input, all from env: TAG, RELEASE_RESULT (needs.release.result), and the step outcomes SIGNED ('true' or empty),
FORGEJO, AZURE, FLEET, STORE, DRY_RUN. A channel that was skipped (skip_store, dry run, MSSTORE_ENABLED not true,
unsigned, and for the Store an account that may not submit or a re-run) is not a failure, and is shown as skipped. Standard library only.
"""
import os
import sys

OUTCOMES = ("success", "failure", "cancelled", "skipped")
CHANNELS = (("Forgejo release", "FORGEJO"), ("Storage (public files)", "AZURE"), ("Intune", "FLEET"), ("Store", "STORE"))


def failed_channels(env):
    """Return the list of problems; empty means the run may be green."""
    problems = [f"{name} failed" for name, key in CHANNELS if env.get(key) in ("failure", "cancelled")]
    released = env.get("RELEASE_RESULT") == "success"
    if not released:
        problems.append(f"the release job ended '{env.get('RELEASE_RESULT') or 'unknown'}'")
    else:
        # A green job reports an outcome for every step. A missing one means the outputs are not wired.
        problems += [f"the {name} outcome did not arrive" for name, key in CHANNELS if env.get(key) not in OUTCOMES]
    return problems


def table(env):
    words = {"success": "done", "failure": "FAILED", "cancelled": "CANCELLED", "skipped": "skipped"}
    rows = [("Signed", "yes" if env.get("SIGNED") == "true" else "NO")]
    rows += [(name, words.get(env.get(key), "unknown")) for name, key in CHANNELS]
    head = f"TDPdf {env.get('TAG') or 'unknown'}" + (" (dry run)" if env.get("DRY_RUN") == "true" else "")
    return "\n".join([f"### {head}", "", "| Stage | Result |", "|---|---|"] + [f"| {a} | {b} |" for a, b in rows])


def only_store_failed(env):
    return env.get("RELEASE_RESULT") == "success" and failed_channels(env) == ["Store failed"]


def message(env):
    """(title, message); both empty leaves the notify action's own text."""
    if not only_store_failed(env):
        return "TDPdf release FAILED", ""
    tag = env.get("TAG") or "the tag"
    intune = "Intune was told to deploy" if env.get("FLEET") == "success" else "Intune was not part of this run"
    return (f"TDPdf {tag}: Store NOT updated",
            f"{tag} is released and {intune}; only the Microsoft Store was not updated. "
            f"Once the Store is free (no submission in progress), run store.yml with tag={tag}.")


def self_test():
    fails = 0

    def expect(name, cond):
        nonlocal fails
        print(("  ok    " if cond else "  FAIL  ") + name)
        fails += 0 if cond else 1

    ok = {"TAG": "v1.2.3.4", "RELEASE_RESULT": "success", "SIGNED": "true", "FORGEJO": "success",
          "AZURE": "success", "FLEET": "success", "STORE": "success"}
    expect("a complete release passes", not failed_channels(ok))
    bad = dict(ok, STORE="failure")
    expect("a failed Store update goes red", failed_channels(bad) == ["Store failed"])
    expect("the table shows it", "| Store | FAILED |" in table(bad) and "| Intune | done |" in table(bad))
    title, text = message(bad)
    expect("the alert says the Store only, and what to run",
           "Store NOT updated" in title and "store.yml with tag=v1.2.3.4" in text and "only the Microsoft Store" in text)
    expect("a skipped Store stays green", not failed_channels(dict(ok, STORE="skipped")))
    expect("a skipped Store is not shown as done", "| Store | skipped |" in table(dict(ok, STORE="skipped")))
    dry = dict(ok, DRY_RUN="true", FORGEJO="skipped", AZURE="skipped", FLEET="skipped", STORE="skipped")
    expect("a dry run stays green", not failed_channels(dry))
    expect("a failed storage copy goes red", failed_channels(dict(ok, AZURE="failure", STORE="skipped")) == ["Storage (public files) failed"])
    expect("a missing Store outcome goes red", len(failed_channels(dict(ok, STORE=""))) == 1)
    both = dict(bad, RELEASE_RESULT="failure")
    expect("a failed release job does not claim that the release is fine", message(both) == ("TDPdf release FAILED", ""))
    expect("a failed release job goes red", bool(failed_channels(dict(ok, RELEASE_RESULT="failure"))))
    expect("an Intune skip is not called a deploy", "not part of this run" in message(dict(bad, FLEET="skipped"))[1])
    print("self-test:", "FAILED" if fails else "ok")
    return 1 if fails else 0


def main(argv):
    if argv[1:] == ["--self-test"]:
        return self_test()
    env = os.environ
    if argv[1:] == ["message"]:
        title, text = message(env)
        print(f"title={title}\nmessage={text}")
        return 0
    if argv[1:] != ["check"]:
        print(__doc__)
        return 2
    print(table(env))
    if env.get("GITHUB_STEP_SUMMARY"):
        with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(table(env) + "\n")
    problems = failed_channels(env)
    for p in problems:
        print("::error::" + p)
    if only_store_failed(env):
        print("::error::" + message(env)[1])
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
