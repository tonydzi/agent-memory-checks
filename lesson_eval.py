#!/usr/bin/env python3
"""lesson_eval.py: turn a past mistake into a check that is run again, and compare with a baseline.

Why: an agent's mistake is usually written down as a "lesson" note and never looked at again.
Nothing tells you when the fix silently disappears. Here every lesson gets one small check,
and every run says what changed since the saved baseline. No model, no network.

  python3 lesson_eval.py add --id ID --lesson TEXT --check JSON [--allow-failing]
  python3 lesson_eval.py run [--save-baseline] [--force-baseline] [--strict] [--report FILE]
  both take --cases lesson_cases.jsonl and run takes --baseline lesson_baseline.json

A check is one of:
  {"type": "file_regex", "path": "notes/a.md", "pattern": "Fridays", "expect": "match"}   or "no_match"
  {"type": "cmd", "argv": ["{py}", "tests/t.py"], "expect_rc": 0, "stdout_regex": "OK"}   regex optional
In argv "{py}" is this Python and "~" is the home folder. No shell is used. Relative paths are
relative to the folder you run from.

add runs the check once. A failing check is not stored (the lesson is not protected by anything
yet), unless --allow-failing: then it is stored as a known hole with status "open".

Verdicts of run: SAME, NEW, IMPROVED (was failing, passes), REGRESSION (was passing or was added
as passing, fails now; or a passing case disappeared), MISSING (a known hole disappeared).
Exit 0 = no regression, 1 = REGRESSION or MISSING, 2 = bad call, broken cases file or baseline.

What it does not do: it does not invent checks and does not fix anything. A check proves only
what it looks at: a pattern in a file says the words are there, not that they are obeyed.
It runs the commands written in the cases file, so treat that file like code.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

TIMEOUT_S = 60


def load_cases(path):
    """Cases from a JSON-lines file, [] when there is no file.

    A broken line raises ValueError with its number. Skipping it quietly would make a lesson
    disappear from the run, which is the very failure this tool exists to catch.
    """
    cases = []
    if not os.path.exists(path):
        return cases
    with open(path, encoding="utf-8-sig") as fh:
        for n, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                c = json.loads(line)
            except ValueError as exc:
                raise ValueError("%s:%d: not JSON (%s)" % (path, n, exc))
            if not isinstance(c, dict) or not isinstance(c.get("id"), str) or not c["id"] or not isinstance(c.get("check"), dict):
                raise ValueError("%s:%d: a case needs a text id and a check object" % (path, n))
            if any(x["id"] == c["id"] for x in cases):
                raise ValueError("%s:%d: id %s is used twice" % (path, n, c["id"]))
            cases.append(c)
    return cases


def run_check(check):
    """(passed, short reason) for one check. Never raises: a run must reach its end and show every hole."""
    if not isinstance(check, dict):
        return False, "the check is not an object"
    kind = check.get("type")
    if kind == "file_regex":
        path, pattern, expect = check.get("path"), check.get("pattern"), check.get("expect", "match")
        if not isinstance(path, str) or not isinstance(pattern, str) or not pattern:
            return False, "path and a non-empty pattern are needed"     # an empty pattern matches any file
        if expect not in ("match", "no_match"):                         # a typo must not flip the check
            return False, "unknown expect %r" % (expect,)
        path = os.path.expanduser(path)
        if not os.path.isfile(path):
            return False, "no file %s" % path
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                found = re.search(pattern, fh.read(), re.M) is not None
        except (OSError, re.error) as exc:
            return False, "%s: %s" % (type(exc).__name__, exc)
        return found == (expect == "match"), "pattern found" if found else "pattern not found"
    if kind == "cmd":
        argv, rx, want = check.get("argv"), check.get("stdout_regex"), check.get("expect_rc", 0)
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
            return False, "argv must be a non-empty list of strings"    # a string would be cut into letters
        if isinstance(want, bool) or not isinstance(want, int) or rx is not None and not isinstance(rx, str):
            return False, "expect_rc is a number and stdout_regex is text"
        argv = [os.path.expanduser(a.replace("{py}", sys.executable)) for a in argv]
        try:
            p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=TIMEOUT_S,
                               env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, "did not run: %s" % type(exc).__name__
        if p.returncode != want:
            return False, "exit code %d, expected %d" % (p.returncode, want)
        try:
            if rx and not re.search(rx, p.stdout.decode("utf-8", "replace"), re.S):
                return False, "the output lacks the expected text"
        except re.error as exc:
            return False, "bad stdout_regex: %s" % exc
        return True, "exit code %d" % p.returncode
    return False, "unknown check type %r" % (kind,)


def compare(current, baseline, enforced=()):
    """{id: verdict}. current and baseline are {id: passed}; enforced = ids that passed when added.

    Only a move from passing to failing is a REGRESSION. Failing before and failing now is SAME:
    a known hole, not a new break. A case that left the file is never silent.
    """
    verdict = {}
    for cid, was_ok in baseline.items():
        if cid not in current:
            verdict[cid] = "REGRESSION" if was_ok else "MISSING"
    for cid, ok in current.items():
        if cid not in baseline:
            # A fresh lesson is not in the baseline yet. If it passed when added and fails now,
            # that is a break too, otherwise new lessons are unguarded until somebody saves a baseline.
            verdict[cid] = "REGRESSION" if cid in enforced and not ok else "NEW"
        elif baseline[cid] and not ok:
            verdict[cid] = "REGRESSION"
        else:
            verdict[cid] = "IMPROVED" if ok and not baseline[cid] else "SAME"
    return verdict


def _write(path, text):
    """Atomic text write, so a killed run cannot leave half a baseline."""
    tmp = "%s.tmp-%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, path)


def cmd_run(a):
    """Run every case, print one line per case, optionally save the baseline and a report."""
    if a.strict:        # for a scheduled run: a lost file must not look like "0 cases, all fine"
        gone = [p for p in (a.cases, a.baseline) if not os.path.isfile(p)]
        if gone:
            print("not found: %s" % ", ".join(gone), file=sys.stderr)
            return 2
    try:
        cases = load_cases(a.cases)
        baseline = {}
        if os.path.exists(a.baseline):
            with open(a.baseline, encoding="utf-8") as fh:
                baseline = json.load(fh)["results"]
            if not isinstance(baseline, dict) or not all(isinstance(v, bool) for v in baseline.values()):
                raise ValueError("results must map ids to true or false")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("cannot read: %s" % exc, file=sys.stderr)
        return 2
    current, why = {}, {}
    for c in cases:
        current[c["id"]], why[c["id"]] = run_check(c["check"])
    verdict = compare(current, baseline, {c["id"] for c in cases if c.get("status") == "enforced"})
    lines = ["%s  %s  [%s]  %s" % ("PASS" if current[c["id"]] else "FAIL", c["id"], verdict[c["id"]], why[c["id"]])
             for c in cases]
    lines += ["GONE  %s  [%s]  the case left the file" % (cid, verdict[cid]) for cid in baseline if cid not in current]
    bad = sorted(k for k, v in verdict.items() if v in ("REGRESSION", "MISSING"))
    total = "cases: %d  pass: %d  fail: %d  regressions: %d  baseline: %s" % (
        len(cases), sum(current.values()), len(cases) - sum(current.values()), len(bad), "yes" if baseline else "no")
    print("\n".join(lines + [total]))
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if a.save_baseline and bad and not a.force_baseline:
        # A baseline saved over a regression would hide it: the next run would call it SAME.
        print("baseline NOT saved: fix the regressions or add --force-baseline")
    elif a.save_baseline:
        _write(a.baseline, json.dumps({"saved": now, "results": current}, indent=1, sort_keys=True) + "\n")
        print("baseline saved: %s" % a.baseline)
    if a.report:
        _write(a.report, "# lesson_eval report\n\nupdated: %s\n\n%s\n\n%s\n" % (now, total, "\n".join("- " + x for x in lines)))
    return 1 if bad else 0


def cmd_add(a):
    """Store one lesson with its check, after running the check once."""
    try:
        check = json.loads(a.check)
        cases = load_cases(a.cases)
    except ValueError as exc:
        print("bad input: %s" % exc, file=sys.stderr)
        return 2
    if not isinstance(check, dict) or not a.id.strip() or not a.lesson.strip():
        print("bad input: --check is a JSON object, --id and --lesson are not empty", file=sys.stderr)
        return 2
    if any(c["id"] == a.id for c in cases):
        print("bad input: id %s already exists" % a.id, file=sys.stderr)
        return 2
    ok, why = run_check(check)
    if not ok and not a.allow_failing:
        print("not stored: the check fails now (%s). Fix the tool first, or add --allow-failing" % why)
        return 1
    case = {"id": a.id, "lesson": a.lesson, "check": check, "status": "enforced" if ok else "open",
            "added": datetime.date.today().isoformat()}
    with open(a.cases, "a+b") as fh:            # a last line without its end must not be glued to ours
        fh.seek(0, os.SEEK_END)
        if fh.tell():
            fh.seek(-1, os.SEEK_END)
            fh.write(b"" if fh.read(1) == b"\n" else b"\n")
        fh.write((json.dumps(case, ensure_ascii=False) + "\n").encode("utf-8"))
    print("stored %s as %s (%s)" % (a.id, case["status"], why))
    return 0


def main(argv=None):
    """Command line entry point."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):          # Windows consoles are not UTF-8
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r, d = sub.add_parser("run"), sub.add_parser("add")
    for c in (r, d):
        c.add_argument("--cases", default="lesson_cases.jsonl")
    r.add_argument("--baseline", default="lesson_baseline.json")
    r.add_argument("--save-baseline", action="store_true")
    r.add_argument("--force-baseline", action="store_true", help="save even with regressions: a deliberate new standard")
    r.add_argument("--strict", action="store_true", help="a missing cases file or baseline is an error")
    r.add_argument("--report", help="write a Markdown report with a time stamp")
    d.add_argument("--id", required=True)
    d.add_argument("--lesson", required=True, help="what went wrong, in one sentence")
    d.add_argument("--check", required=True, help="JSON object, see the top of this file")
    d.add_argument("--allow-failing", action="store_true", help="store a failing check as a known hole")
    a = ap.parse_args(argv)
    return cmd_run(a) if a.cmd == "run" else cmd_add(a)


if __name__ == "__main__":
    sys.exit(main())
