#!/usr/bin/env python3
"""Coverage gates for the PdfCore harness (fleet quality standard, section 2).

  floors   <cobertura.xml> <coverage/floors.json> [--base-ref REF]
      Fails when line, branch or method coverage is under its recorded floor, or (with --base-ref)
      when a floor in floors.json is lower than the one recorded at REF (floors only rise).
      Prints a note when the measured value beats floor + 2, so the record can be ratcheted.

  changed  <cobertura.xml> <base-sha> [--head HEAD] [--line-min 85] [--branch-min 80] [--allow FILE] [--harness CSPROJ]
      Coverage is measured only for the files the tests/PdfCore harness compiles in. Those need 85% line and 80%
      branch coverage on the lines added or changed between base-sha and head.
      Every other app .cs file (the WPF windows at the root, Controls/, some of Services/ and so on) has NO
      coverage figure here. The run always prints how many code lines are on each side. For the unmeasured ones:
        - more than 40 added or changed code lines in one file FAILS (blank lines, comment-only lines and
          brace-only lines do not count), unless coverage/unmeasured-allow.txt gives that file a budget it
          stays within: `path max=120  # reason`;
        - a NEW Services/Diagnostics/Models file FAILS whatever its size unless it is listed there;
        - an entry without max= excuses a file only while it is new;
        - an entry with max= for a file this push does not change is noted, so that it gets removed.

  --self-test
      Proves each gate goes red (a gate that cannot fail is not a gate).

Standard library only. Exit 0 = pass, 1 = gate failed, 2 = usage or input error.
"""
import fnmatch
import json
import re
import os
import subprocess
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I leaves the script's folder off the path
import cs_lex  # noqa: E402

METRICS = ("line", "branch", "method")
BUDGET = 40  # added or changed code lines an unmeasured file may take in one push without an entry
HARNESS = "tests/PdfCore/PdfCore.Tests.csproj"
NEEDS_ENTRY_WHEN_NEW = ("Services/", "Diagnostics/", "Models/")


def parse_cobertura(path):
    """Return (totals, files) where files maps path -> {line: (hits, covered_branches, valid_branches)}."""
    root = ET.parse(path).getroot()
    lines_valid = int(root.get("lines-valid", 0))
    lines_cov = int(root.get("lines-covered", 0))
    br_valid = int(root.get("branches-valid", 0))
    br_cov = int(root.get("branches-covered", 0))
    files = {}
    methods = methods_hit = 0
    for cls in root.iter("class"):
        fn = cls.get("filename", "").replace("\\", "/")
        per = files.setdefault(fn, {})
        for m in cls.iter("method"):
            methods += 1
            if any(int(x.get("hits", 0)) > 0 for x in m.iter("line")):
                methods_hit += 1
        for ln in cls.iter("line"):
            n = int(ln.get("number"))
            hits = int(ln.get("hits", 0))
            cov = valid = 0
            if ln.get("branch") == "True":
                m = re.search(r"\((\d+)/(\d+)\)", ln.get("condition-coverage", ""))
                if m:
                    cov, valid = int(m.group(1)), int(m.group(2))
            old = per.get(n, (0, 0, 0))
            # A line can appear under several classes (lambdas, generics): keep the best hit and branch result.
            per[n] = (max(old[0], hits), max(old[1], cov), max(old[2], valid))
    pct = lambda a, b: 100.0 * a / b if b else 100.0
    totals = {"line": pct(lines_cov, lines_valid), "branch": pct(br_cov, br_valid), "method": pct(methods_hit, methods)}
    return totals, files


def check_floors(totals, floors, base_floors=None):
    """Return (errors, notes)."""
    errors, notes = [], []
    rec = floors.get("floors", {})
    for k in METRICS:
        if k not in rec:
            errors.append(f"floors.json has no '{k}' floor")
            continue
        if totals[k] < rec[k]:
            errors.append(f"{k} coverage {totals[k]:.2f}% is under its floor {rec[k]}%")
        elif totals[k] - 2 >= rec[k] + 1:
            notes.append(f"{k} coverage {totals[k]:.2f}% beats its floor {rec[k]}%; the record can rise to {int(totals[k]) - 2}")
    if base_floors is not None:
        for k, v in base_floors.get("floors", {}).items():
            if rec.get(k, 0) < v:
                errors.append(f"floor '{k}' was lowered from {v} to {rec.get(k)}; floors only rise (needs Derek's explicit yes)")
    return errors, notes


def added_lines(diff_text):
    """Parse `git diff -U0` output into {path: set(line numbers added or changed)}."""
    out, cur = {}, None
    for row in diff_text.splitlines():
        if row.startswith("+++ "):
            p = row[4:].strip()
            cur = p[2:] if p.startswith("b/") else None
            if cur is not None:
                out.setdefault(cur, set())
        elif row.startswith("@@") and cur is not None:
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", row)
            if m:
                start, count = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
                out[cur].update(range(start, start + count))
    return out


def is_app(path):
    parts = path.split("/")
    return path.endswith(".cs") and parts[0] not in ("tests", "third_party", "build") and not {"obj", "bin"} & set(parts[:-1])


def code_lines(text):
    """Line numbers that hold code: not blank, not only a comment, not only braces."""
    try:
        masked = cs_lex.mask(text)
    except ValueError:
        masked = text  # cannot tell comments apart, so count them: the gate errs towards red
    out = set()
    for n, line in enumerate(masked.split("\n"), 1):
        line = line.strip()
        if line and not re.fullmatch(r"[{}][{}();,\s]*", line):
            out.add(n)
    return out


def compiled_by(csproj_text, app_paths, csproj_path=HARNESS):
    """The app files the harness project compiles in. A file of declarations only is compiled but has no
    sequence points, so the coverage report alone would call it unmeasured."""
    out = set()
    for el in ET.fromstring(csproj_text).iter("Compile"):
        inc = el.get("Include", "").replace("\\", "/")
        if inc:
            pat = os.path.normpath(os.path.join(os.path.dirname(csproj_path), inc)).replace(os.sep, "/")
            out.update(p for p in app_paths if fnmatch.fnmatchcase(p, pat))
    return out


def scope(tree, measured):
    """tree maps every app .cs path to its code line numbers."""
    m = [p for p in tree if p in measured]
    u = [p for p in tree if p not in measured]
    ml, ul = sum(len(tree[p]) for p in m), sum(len(tree[p]) for p in u)
    pct = 100.0 * ul / (ml + ul) if ml + ul else 0.0
    return (f"coverage scope: {ml} app code lines in {len(m)} files are measured by the harness; "
            f"{ul} lines in {len(u)} files ({pct:.0f}%) are NOT measured")


def check_unmeasured(added, tree, measured, new_files=frozenset(), allow=None):
    """The rules for app files that have no coverage figure. Returns (errors, notes)."""
    allow = allow or {}
    errors, notes, listed = [], [], []
    for path, nums in sorted(added.items()):
        if not is_app(path) or path in measured:
            continue
        count = len(nums & tree.get(path, set()))
        listed.append(f"{path} ({count})")
        budget, _ = allow.get(path, (None, ""))
        if path in new_files and path not in allow and path.startswith(NEEDS_ENTRY_WHEN_NEW):
            errors.append(f"new file {path} is not compiled into the PdfCore harness, so its lines have no coverage; add it to tests/PdfCore/PdfCore.Tests.csproj with tests, or list it in coverage/unmeasured-allow.txt with a reason")
        elif budget is not None:
            if count > max(budget, BUDGET):
                errors.append(f"{path}: {count} added or changed code lines with no coverage, over its budget max={budget}; move logic into the harness with tests, or raise the budget with a reason in a reviewed change")
        elif count > BUDGET and not (path in new_files and path in allow):
            errors.append(f"{path}: {count} added or changed code lines with no coverage (limit {BUDGET}); move logic into the harness with tests, or add `{path} max={count}  # reason` to coverage/unmeasured-allow.txt")
    if listed:
        notes.append(f"{len(listed)} changed file(s) have no coverage figure (added or changed code lines): " + ", ".join(listed))
    for path, (budget, _) in sorted(allow.items()):
        if budget is not None and path not in added:
            notes.append(f"stale budget: {path} max={budget} is in coverage/unmeasured-allow.txt but this push does not change the file; remove it")
    return errors, notes


def check_changed(files, added, line_min=85.0, branch_min=80.0):
    """Coverage of the added lines in measured files. Returns (errors, summary)."""
    errors = []
    lc = lv = bc = bv = 0
    for path, nums in sorted(added.items()):
        per = files.get(path)
        if not is_app(path) or per is None:
            continue
        for n in nums:
            if n in per:
                hits, c, v = per[n]
                lv += 1
                lc += 1 if hits > 0 else 0
                bc += c
                bv += v
    lp = 100.0 * lc / lv if lv else 100.0
    bp = 100.0 * bc / bv if bv else 100.0
    if lp < line_min:
        errors.append(f"changed-line coverage {lp:.1f}% ({lc}/{lv}) is under {line_min}%")
    if bp < branch_min:
        errors.append(f"changed-branch coverage {bp:.1f}% ({bc}/{bv}) is under {branch_min}%")
    return errors, f"changed lines in measured files: {lc}/{lv} covered ({lp:.1f}%), branches {bc}/{bv} ({bp:.1f}%)"


def read_allow(lines):
    """`path [max=N]  # reason` -> {path: (N or None, reason)}."""
    out = {}
    for row in lines:
        entry, _, reason = row.partition("#")
        words = entry.split()
        if not words:
            continue
        budget = None
        if len(words) == 2 and re.fullmatch(r"max=\d+", words[1]):
            budget = int(words[1][4:])
        elif len(words) != 1:
            raise ValueError(f"unmeasured-allow: cannot read '{row.strip()}' (want: path [max=N]  # reason)")
        if budget is not None and not reason.strip():
            raise ValueError(f"unmeasured-allow: '{words[0]} max={budget}' has no reason")
        out[words[0]] = (budget, reason.strip())
    return out


def live_budgets(allow, rows, touched):
    """A max= budget is for one push: it counts only while the push adds or changes its line. Returns (allow, notes)."""
    live = {p for n, row in enumerate(rows, 1) if n in touched for p in read_allow([row])}
    out, notes = {}, []
    for path, (budget, reason) in allow.items():
        if budget is not None and path not in live:
            notes.append(f"spent budget: {path} max={budget} is from an earlier push and no longer counts; remove it")
            continue
        out[path] = (budget, reason)
    return out, notes


def git(*args):
    return subprocess.run(["git", "-c", "core.quotepath=off", *args], check=True, capture_output=True,
                          encoding="utf-8", errors="replace").stdout


def self_test():
    fails = 0

    def expect(name, cond):
        nonlocal fails
        print(("  ok    " if cond else "  FAIL  ") + name)
        fails += 0 if cond else 1

    floors = {"floors": {"line": 86, "branch": 73, "method": 90}}
    e, _ = check_floors({"line": 88.3, "branch": 75.7, "method": 92.7}, floors)
    expect("floors pass at the measured values", not e)
    e, _ = check_floors({"line": 85.9, "branch": 75.7, "method": 92.7}, floors)
    expect("floors go red when line coverage drops under the floor", len(e) == 1)
    e, _ = check_floors({"line": 99, "branch": 99, "method": 99}, {"floors": {"line": 86}})
    expect("floors go red when a metric has no recorded floor", len(e) == 2)
    e, _ = check_floors({"line": 88.3, "branch": 75.7, "method": 92.7}, {"floors": {"line": 80, "branch": 73, "method": 90}}, floors)
    expect("floors go red when a recorded floor was lowered", len(e) == 1)
    _, n = check_floors({"line": 95, "branch": 75.7, "method": 92.7}, floors)
    expect("ratchet note appears when the measured value beats the floor", len(n) == 1)

    diff = "+++ b/Services/A.cs\n@@ -1,0 +10,3 @@\n+x\n+y\n+z\n+++ b/Services/B.cs\n@@ -5 +7 @@\n+q\n+++ /dev/null\n"
    a = added_lines(diff)
    expect("diff parser reads ranges and single lines", a == {"Services/A.cs": {10, 11, 12}, "Services/B.cs": {7}})
    files = {"Services/A.cs": {10: (1, 0, 0), 11: (0, 0, 0), 12: (0, 0, 0)}}
    e, _ = check_changed(files, {"Services/A.cs": {10, 11, 12}})
    expect("changed-line gate goes red at 33% line coverage", len(e) == 1)
    e, _ = check_changed(files, {"Services/A.cs": {10}})
    expect("changed-line gate passes at 100%", not e)
    e, _ = check_changed({"Services/A.cs": {10: (1, 1, 4)}}, {"Services/A.cs": {10}})
    expect("changed-branch gate goes red at 25% branch coverage", len(e) == 1)
    e, s = check_changed(files, {"README.md": {1}})
    expect("a change with no measurable lines passes", not e and "0/0" in s)

    code = "".join(f"var a{i} = {i};\n" for i in range(100))
    comments = "".join(f"// line {i}\n" for i in range(50)) + "/*\n" + "text\n" * 48 + "*/\n"
    braces = "{\n}\n});\n\n" * 25
    every = set(range(1, 101))

    def run(path, text, new=False, allow=(), measured=frozenset()):
        return check_unmeasured({path: every}, {path: code_lines(text)}, measured,
                                {path} if new else set(), read_allow(allow))

    e, _ = run("MainWindow.Search.cs", code)
    expect("a modified root-level file with 100 changed code lines goes red", len(e) == 1)
    e, _ = run("Controls/SafeCanvas.cs", code)
    expect("a Controls/ file counts too", len(e) == 1)
    e, _ = run("MainWindow.Search.cs", comments)
    expect("100 changed comment lines pass", not e)
    e, _ = run("MainWindow.Search.cs", braces)
    expect("100 changed brace and blank lines pass", not e)
    e, _ = run("MainWindow.Search.cs", 'var s = "/*";\n' + code)
    expect("a comment mark inside a string hides nothing", len(e) == 1)
    e, _ = run("MainWindow.Search.cs", "/* never closed\n" + code)
    expect("a file the lexer cannot read is counted, not passed", len(e) == 1)
    e, _ = check_unmeasured({"App.xaml.cs": set(range(1, 41))}, {"App.xaml.cs": every}, set())
    expect("40 changed code lines pass", not e)
    e, _ = check_unmeasured({"App.xaml.cs": set(range(1, 42))}, {"App.xaml.cs": every}, set())
    expect("41 changed code lines go red", len(e) == 1)
    e, _ = run("MainWindow.Search.cs", code, allow=["MainWindow.Search.cs max=120  # search rewrite"])
    expect("within budget passes", not e)
    e, _ = run("MainWindow.Search.cs", code, allow=["MainWindow.Search.cs max=99  # search rewrite"])
    expect("over budget goes red", len(e) == 1)
    e, _ = run("MainWindow.Search.cs", code, allow=["MainWindow.Search.cs  # UI only"])
    expect("an entry without max= gives a modified file no budget", len(e) == 1)
    e, _ = run("MainWindow.New.cs", code, new=True, allow=["MainWindow.New.cs  # UI only"])
    expect("an entry without max= still excuses a new file", not e)
    e, _ = run("Services/New.cs", "x();\n", new=True)
    expect("a NEW unmeasured Services file goes red", len(e) == 1)
    e, _ = run("Services/New.cs", "x();\n", new=True, allow=["Services/New.cs  # WPF window"])
    expect("a NEW unmeasured file passes when allowlisted", not e)
    e, _ = run("Services/New.cs", code, new=True, allow=["Services/New.cs max=50  # WPF window"])
    expect("a new file over its own budget goes red", len(e) == 1)
    e, n = run("Services/Old.cs", "x();\n")
    expect("a small change to an unmeasured file stays a note", not e and len(n) == 1)
    e, n = run("Services/A.cs", code, measured={"Services/A.cs"})
    expect("a measured file is left to the coverage gate", not e and not n)
    e, n = check_unmeasured({}, {}, set(), allow=read_allow(["MainWindow.Search.cs max=120  # why", "Services/B.cs  # why"]))
    expect("a max= entry for an unchanged file is noted as stale", not e and len(n) == 1 and "stale" in n[0])
    e, _ = run("tests/PdfCore/T.cs", code)
    expect("tests are not app code", not e)

    rows = ["# c", "MainWindow.Search.cs max=120  # search rewrite", "Services/B.cs  # why"]
    a, n = live_budgets(read_allow(rows), rows, {2})
    expect("a budget counts in the push that writes it", a == read_allow(rows) and not n)
    a, n = live_budgets(read_allow(rows), rows, set())
    e, _ = check_unmeasured({"MainWindow.Search.cs": every}, {"MainWindow.Search.cs": every}, set(), allow=a)
    expect("a budget from an earlier push goes red again", len(e) == 1 and len(n) == 1 and "Services/B.cs" in a)

    a = read_allow(["# c", "", "Services/A.cs  # why", "  Services/B.cs", "C.cs max=5 # r"])
    expect("allowlist parser reads entries, budgets and comments",
           a == {"Services/A.cs": (None, "why"), "Services/B.cs": (None, ""), "C.cs": (5, "r")})
    for bad in ("C.cs max=5", "C.cs max=lots  # r", "C.cs 5  # r"):
        try:
            read_allow([bad])
            expect(f"allowlist parser refuses '{bad}'", False)
        except ValueError:
            expect(f"allowlist parser refuses '{bad}'", True)
    proj = '<Project><ItemGroup><Compile Include="..\\..\\Services\\A.cs" /></ItemGroup></Project>'
    expect("the harness project names what is compiled in", compiled_by(proj, ["Services/A.cs", "Services/B.cs"]) == {"Services/A.cs"})
    expect("scope counts both sides", "3 app code lines in 1 files" in scope({"A.cs": {1, 2, 3}, "B.cs": {1}}, {"A.cs"})
           and "1 lines in 1 files (25%) are NOT measured" in scope({"A.cs": {1, 2, 3}, "B.cs": {1}}, {"A.cs"}))
    print("self-test:", "FAILED" if fails else "ok")
    return 1 if fails else 0


def main(argv):
    if len(argv) >= 2 and argv[1] == "--self-test":
        return self_test()
    if len(argv) < 4 or argv[1] not in ("floors", "changed"):
        print(__doc__)
        return 2
    totals, files = parse_cobertura(argv[2])
    if not files or not any(files.values()):
        print("::error::The coverage report measured no files; a run that measured nothing proves nothing.")
        return 1
    opts = argv[4:]
    if argv[1] == "floors":
        with open(argv[3], encoding="utf-8") as f:
            floors = json.load(f)
        base = None
        if "--base-ref" in opts:
            ref = opts[opts.index("--base-ref") + 1]
            try:
                base = json.loads(git("show", f"{ref}:{argv[3]}"))
            except (subprocess.CalledProcessError, json.JSONDecodeError):
                print(f"(no floors record at {ref}; skipping the only-rises check)")
        print("measured: " + ", ".join(f"{k} {totals[k]:.2f}%" for k in METRICS))
        errors, notes = check_floors(totals, floors, base)
    else:
        head = opts[opts.index("--head") + 1] if "--head" in opts else "HEAD"
        lmin = float(opts[opts.index("--line-min") + 1]) if "--line-min" in opts else 85.0
        bmin = float(opts[opts.index("--branch-min") + 1]) if "--branch-min" in opts else 80.0
        base = argv[3]
        allow_path = opts[opts.index("--allow") + 1] if "--allow" in opts else "coverage/unmeasured-allow.txt"
        harness = opts[opts.index("--harness") + 1] if "--harness" in opts else HARNESS
        try:
            app = [p for p in git("ls-tree", "-r", "--name-only", head).splitlines() if is_app(p)]
            tree = {p: code_lines(git("show", f"{head}:{p}").lstrip("\ufeff")) for p in app}
            compiled = compiled_by(git("show", f"{head}:{harness}").lstrip("\ufeff"), app, harness)
        except (subprocess.CalledProcessError, ET.ParseError) as e:
            print(f"::error::cannot read the tree at {head}: {getattr(e, 'stderr', '') or e}")
            return 2
        reported = set(files) & set(app)
        if not reported:
            print("::error::No file in the coverage report matches a file in the tree; its paths are not what this gate expects.")
            return 1
        measured = reported | compiled
        print(scope(tree, measured))
        if re.fullmatch(r"0+", base):
            print("New branch or forced push: no base to diff against, changed-line gate skipped.")
            return 0
        try:
            diff = git("diff", "-U0", "--no-color", "--diff-filter=AMR", base, head, "--", "*.cs")
            status = git("diff", "--name-status", "--diff-filter=AMR", base, head, "--", "*.cs")
        except subprocess.CalledProcessError as e:
            print(f"::error::cannot diff {base}..{head}: {e.stderr.strip()}")
            return 2
        new_files = {ln.split("\t", 1)[1] for ln in status.splitlines() if ln.startswith("A\t")}
        try:
            with open(allow_path, encoding="utf-8") as f:
                rows = f.read().splitlines()
            touched = added_lines(git("diff", "-U0", "--no-color", base, head, "--", allow_path)).get(allow_path, set())
            allow, spent = live_budgets(read_allow(rows), rows, touched)
        except FileNotFoundError:
            allow, spent = {}, []
        except ValueError as e:
            print(f"::error::{e}")
            return 2
        added = added_lines(diff)
        errors, summary = check_changed(files, added, lmin, bmin)
        print(summary)
        more, notes = check_unmeasured(added, tree, measured, new_files, allow)
        errors += more
        notes += spent
    for n in notes:
        print("note: " + n)
    for e in errors:
        print("::error::" + e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
