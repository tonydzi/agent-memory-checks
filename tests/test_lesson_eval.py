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
