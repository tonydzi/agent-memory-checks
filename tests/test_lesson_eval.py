"""Tests of lesson_eval.py: checks, verdicts against a baseline, and what is never silent."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import lesson_eval as le  # noqa: E402


def quiet(argv):
    """Run main, return (exit code, printed text with stderr)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            rc = le.main(argv)
        except SystemExit as exc:
            rc = exc.code
    return rc, out.getvalue()


class Base(unittest.TestCase):
    """A temporary folder with a note, a cases file and a baseline path."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.note, self.cases, self.base = (os.path.join(d.name, n) for n in ("note.md", "cases.jsonl", "base.json"))
        self.write(self.note, "The report goes out on Fridays.\n")
        self.files = ["--cases", self.cases]

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def check(self, **kw):
        """A check that the note still names Fridays."""
        return dict({"type": "file_regex", "path": self.note, "pattern": "Fridays"}, **kw)

    def add(self, cid="report-day", *extra, **kw):
        return quiet(["add", "--id", cid, "--lesson", "the agent moved the report day"] + self.files
                     + ["--check", json.dumps(self.check(**kw))] + list(extra))

    def run_(self, *extra):
        return quiet(["run", "--baseline", self.base] + self.files + list(extra))


class Checks(Base):
    """One check at a time."""

    def test_file_regex(self):
        self.assertTrue(le.run_check(self.check())[0])
        self.assertFalse(le.run_check(self.check(pattern="Mondays"))[0])
        self.assertTrue(le.run_check(self.check(pattern="Mondays", expect="no_match"))[0])

    def test_a_typo_or_an_empty_pattern_never_passes(self):
        for bad in (self.check(expect="nomatch", pattern="Mondays"), self.check(pattern=""), self.check(pattern="("),
                    self.check(path=self.note + ".gone"), self.check(path=7), {"type": "magic"}, None, [],
                    {"type": "cmd", "argv": "python"}, {"type": "cmd", "argv": []},
                    {"type": "cmd", "argv": [sys.executable, "-c", "pass"], "expect_rc": "0"},
                    {"type": "cmd", "argv": [sys.executable, "-c", "raise SystemExit(1)"], "expect_rc": True},
                    {"type": "cmd", "argv": [sys.executable, "-c", "pass"], "stdout_regex": "("},
                    {"type": "cmd", "argv": ["no-such-program-7f3a"]}):
            with self.subTest(bad):
                self.assertFalse(le.run_check(bad)[0])

    def test_one_odd_check_never_ends_the_run(self):
        for odd in (self.check(pattern="a{4294967296}"), {"type": "cmd", "argv": ["\0"]},
                    {"type": "cmd", "argv": ["{py}", ""]}, {"type": "cmd", "argv": ["{py}"], "stdout_regex": 5}):
            with self.subTest(odd):
                self.assertFalse(le.run_check(odd)[0])
                self.assertTrue(le.shape_error(odd))
        self.assertIn("bad pattern", le.run_check(self.check(pattern="a{4294967296}"))[1])
        real = le._run
        le._run = lambda check: 1 / 0
        try:
            self.assertIn("ZeroDivisionError", le.run_check(self.check())[1])
        finally:
            le._run = real

    def test_a_command_that_hangs_is_stopped(self):
        real, le.TIMEOUT_S = le.TIMEOUT_S, 1
        try:
            ok, why = le.run_check({"type": "cmd", "argv": ["{py}", "-c", "import time; time.sleep(30)"]})
        finally:
            le.TIMEOUT_S = real
        self.assertEqual((ok, why), (False, "did not run: TimeoutExpired"))

    def test_cmd(self):
        ok = {"type": "cmd", "argv": ["{py}", "-c", "print('all OK')"], "stdout_regex": "OK"}
        self.assertTrue(le.run_check(ok)[0])
        self.assertFalse(le.run_check(dict(ok, stdout_regex="FAILED"))[0])
        self.assertFalse(le.run_check(dict(ok, expect_rc=3))[0])
        self.assertTrue(le.run_check({"type": "cmd", "argv": ["{py}", "-c", "raise SystemExit(3)"], "expect_rc": 3})[0])


class Verdicts(Base):
    """What a run says against the baseline."""

    def test_compare(self):
        got = le.compare({"a": True, "b": False, "c": True, "d": False, "n": True, "e": False},
                         {"a": True, "b": True, "c": False, "d": False, "gone-ok": True, "gone-hole": False}, {"e"})
        self.assertEqual(got, {"a": "SAME", "b": "REGRESSION", "c": "IMPROVED", "d": "SAME", "n": "NEW",
                               "e": "REGRESSION", "gone-ok": "REGRESSION", "gone-hole": "MISSING"})

    def test_a_lost_fix_is_a_regression(self):
        self.assertEqual(self.add()[0], 0)
        rc, out = self.run_("--save-baseline")
        self.assertEqual(rc, 0)
        self.assertIn("[NEW]", out)
        self.assertIn("[SAME]", self.run_()[1])
        self.write(self.note, "The report goes out on Mondays.\n")
        rc, out = self.run_()
        self.assertEqual(rc, 1)
        self.assertIn("FAIL  report-day  [REGRESSION]", out)

    def test_baseline_is_not_saved_over_a_regression(self):
        self.add()
        self.run_("--save-baseline")
        self.write(self.note, "Mondays.\n")
        self.assertIn("NOT saved", self.run_("--save-baseline")[1])
        self.assertEqual(self.run_()[0], 1)                     # still a regression, not hidden
        self.run_("--save-baseline", "--force-baseline")
        rc, out = self.run_()
        self.assertEqual((rc, "[SAME]" in out), (0, True))      # a known hole now

    def test_a_fresh_lesson_is_guarded_before_any_baseline(self):
        self.add()
        self.write(self.note, "Mondays.\n")
        self.assertEqual(self.run_()[0], 1)

    def test_a_case_that_left_the_file_is_loud(self):
        self.add()
        self.add("holiday", "--allow-failing", pattern="holiday")
        self.run_("--save-baseline", "--force-baseline")
        self.write(self.cases, "")
        rc, out = self.run_()
        self.assertEqual(rc, 1)
        self.assertIn("GONE  report-day  [REGRESSION]", out)
        self.assertIn("GONE  holiday  [MISSING]", out)

    def test_a_known_hole_that_left_the_file_is_loud_too(self):
        self.add("holiday", "--allow-failing", pattern="holiday")
        self.run_("--save-baseline")
        self.write(self.cases, "")
        self.assertEqual(self.run_()[0], 1)

    def test_strict_and_broken_files(self):
        self.assertEqual(self.run_("--strict")[0], 2)
        self.assertEqual(self.run_()[0], 0)                     # no cases yet is fine without --strict
        for text in ("{broken\n", "null\n", '{"id": "a"}\n', '{"id": "a", "check": {}}\n{"id": "a", "check": {}}\n'):
            with self.subTest(text):
                self.write(self.cases, text)
                self.assertEqual(self.run_()[0], 2)
        self.write(self.cases, "")
        for text in ("[]", '{"results": {"a": "yes"}}', "{broken"):
            with self.subTest(text):
                self.write(self.base, text)
                self.assertEqual(self.run_()[0], 2)

    def test_a_check_that_can_never_run_is_broken_input(self):
        for check in ({"type": "magic"}, {"type": []}, {"type": {}, "path": "x"}, self.check(expect="nomatch"), self.check(pattern="("), self.check(path=""),
                      dict(self.check(), expected="no_match"), {"type": "cmd", "argv": ["x"], "cwd": "."},
                      {"type": "cmd", "argv": "python"}, {"type": "cmd", "argv": ["x"], "expect_rc": "0"}):
            with self.subTest(check):
                self.write(self.cases, json.dumps({"id": "a", "check": check}) + "\n")
                rc, out = self.run_()
                self.assertEqual(rc, 2, out)
                self.assertNotIn("Traceback", out)
                self.assertEqual(quiet(["add", "--id", "b", "--lesson", "y", "--allow-failing", "--check",
                                        json.dumps(check)] + self.files)[0], 2)

    def test_report_never_overwrites_the_baseline_or_the_cases(self):
        self.add()
        self.run_("--save-baseline")
        self.write(self.note, "Mondays.\n")
        for target in (self.base, self.cases):
            with self.subTest(target), open(target, "rb") as fh:
                before = fh.read()
                self.assertEqual(self.run_("--report", target)[0], 2)
                fh.seek(0)
                self.assertEqual(fh.read(), before)
        self.assertEqual(quiet(["run", "--baseline", self.cases] + self.files)[0], 2)

    def test_a_file_that_cannot_be_written_is_a_bad_call_not_a_regression(self):
        self.add()
        nowhere = os.path.join(os.path.dirname(self.note), "no-such-folder", "x")
        for extra in (("--report", nowhere), ("--save-baseline", "--baseline", nowhere)):
            with self.subTest(extra):
                rc, out = quiet(["run", "--baseline", self.base] + self.files + list(extra))
                self.assertEqual(rc, 2, out)
                self.assertNotIn("Traceback", out)
        rc, out = quiet(["add", "--id", "x", "--lesson", "y", "--cases", nowhere, "--check", json.dumps(self.check())])
        self.assertEqual(rc, 2, out)
        folder = os.path.join(os.path.dirname(self.note), "a-folder")       # the temp file opens, the swap fails
        os.mkdir(folder)
        self.assertEqual(quiet(["run", "--baseline", self.base, "--report", folder] + self.files)[0], 2)
        self.assertFalse([n for n in os.listdir(os.path.dirname(self.note)) if ".tmp-" in n])

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs a folder that can be closed")
    def test_a_cases_file_in_a_closed_folder_is_an_error_not_an_empty_list(self):
        self.add()
        folder = os.path.dirname(self.cases)
        os.chmod(folder, 0)
        try:
            rc, out = self.run_()
            rc_add = quiet(["add", "--id", "z", "--lesson", "y", "--check", json.dumps({"type": "cmd", "argv": ["{py}", "-c", "pass"]})] + self.files)[0]
        finally:
            os.chmod(folder, 0o700)
        self.assertEqual((rc, rc_add), (2, 2), out)
        self.assertNotIn("cases: 0", out)

    def test_text_that_is_not_utf8_never_reaches_the_file(self):
        rc, out = quiet(["add", "--id", "a\udcff", "--lesson", "y", "--check", json.dumps(self.check())] + self.files)
        self.assertEqual((rc, os.path.exists(self.cases)), (2, False), out)
        self.write(self.cases, '{"id": "s\\ud800", "check": %s}\n' % json.dumps(self.check()))
        self.assertEqual(self.run_()[0], 2)
        self.write(self.cases, "[" * 200000 + "\n")
        rc, out = self.run_()
        self.assertEqual(rc, 2, out[-300:])
        self.assertNotIn("Traceback", out)
        os.remove(self.cases)
        rc, out = quiet(["add", "--id", "deep", "--lesson", "y", "--check", "[" * 200000] + self.files)
        self.assertEqual((rc, os.path.exists(self.cases)), (2, False), out[-300:])
        self.add()
        self.write(self.base, "[" * 200000)
        self.assertEqual(self.run_()[0], 2)

    def test_report(self):
        self.add()
        report = self.base + ".md"
        self.run_("--report", report)
        with open(report, encoding="utf-8") as fh:
            self.assertIn("- PASS  report-day  [NEW]", fh.read())


class Add(Base):
    """What add stores and refuses."""

    def test_failing_check_is_not_stored(self):
        rc, out = self.add(pattern="Mondays")
        self.assertEqual((rc, os.path.exists(self.cases)), (1, False))
        self.assertEqual(self.add("report-day", "--allow-failing", pattern="Mondays")[0], 0)
        self.assertEqual(le.load_cases(self.cases)[0]["status"], "open")
        self.assertEqual(self.run_()[0], 0)                     # an open hole does not fail the run

    def test_duplicate_and_bad_input(self):
        self.assertEqual(self.add()[0], 0)
        self.assertEqual(self.add()[0], 2)
        self.assertEqual(quiet(["add", "--id", "x", "--lesson", "y", "--check", "[1]"] + self.files)[0], 2)
        self.assertEqual(quiet(["add", "--id", "x", "--lesson", "y", "--check", "{"] + self.files)[0], 2)
        self.assertEqual(len(le.load_cases(self.cases)), 1)

    def test_file_without_a_last_line_end(self):
        self.add()
        with open(self.cases, "rb") as fh:
            data = fh.read()
        with open(self.cases, "wb") as fh:
            fh.write(data.rstrip(b"\n"))
        self.add("second")
        self.assertEqual([c["id"] for c in le.load_cases(self.cases)], ["report-day", "second"])


if __name__ == "__main__":
    unittest.main()
