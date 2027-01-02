"""Tests of session_census.py on invented transcripts. Every class, every border, every 'no data' path."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import session_census as sc  # noqa: E402

NOW = 1_800_000_000.0
DAY = 86400


def run(args):
    """(exit code, stdout, stderr) of main() without leaving the process."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = sc.main(args)
        except SystemExit as exc:
            rc = exc.code
    return rc, out.getvalue(), err.getvalue()


class Census(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.sessions = os.path.join(self.root, "sessions", "proj")
        self.summaries = os.path.join(self.root, "summaries")
        os.makedirs(self.sessions)
        os.makedirs(self.summaries)

    def transcript(self, sid, age_s, size=30000, folder=None):
        path = os.path.join(folder or self.sessions, sid + ".jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(b"x" * size)
        os.utime(path, (NOW - age_s, NOW - age_s))
        return path

    def summary(self, name, text=""):
        with open(os.path.join(self.summaries, name), "w", encoding="utf-8") as fh:
            fh.write(text)

    def args(self, *extra):
        return ["--sessions", os.path.dirname(self.sessions), "--summaries", self.summaries, "--now", str(NOW)] + list(extra)

    def report(self, *extra):
        rc, out, err = run(self.args(*extra))
        return rc, json.loads(out), err

    def test_each_session_gets_exactly_one_class_in_order(self):
        self.transcript("tiny", 7200, size=100)             # small wins even with a summary
        self.summary("note-tiny.md")
        self.transcript("by-name", 7200)
        self.summary("2030-01-01-by-name.md")
        self.transcript("by-head", 7200)
        self.summary("other.md", "---\nsession_id: by-head\n---\n")
        self.transcript("fresh", 10)
        self.transcript("gone", 7200)
        rc, rep, err = self.report()
        self.assertEqual(rc, 0, err)
        self.assertEqual(rep["windows"]["1"], {"total": 5, "small": 1, "summarized": 2, "live": 1, "lost": 1})
        self.assertEqual([r["id"] for r in rep["lost_top"]], ["gone"])
        self.assertEqual(rep["blind"], [])
        self.assertIn("total=5 lost=1 blind=0", err)

    def test_the_id_is_found_only_in_the_first_bytes_of_a_summary(self):
        self.transcript("deep", 7200)
        self.summary("long.md", "x" * sc.HEAD_BYTES + "deep")
        self.assertEqual(self.report()[1]["windows"]["all"]["lost"], 1)

    def test_borders_of_live_and_of_a_window(self):
        self.transcript("almost", 3599)
        self.transcript("exactly", 3600)                    # exactly the limit is no longer live
        self.transcript("edge-in", DAY)                     # exactly one day is inside the window
        self.transcript("edge-out", DAY + 1)
        rep = self.report()[1]
        self.assertEqual((rep["windows"]["1"]["live"], rep["windows"]["1"]["lost"]), (1, 2))
        self.assertEqual((rep["windows"]["1"]["total"], rep["windows"]["7"]["total"], rep["windows"]["all"]["total"]), (3, 4, 4))

    def test_subagent_files_and_other_files_are_not_sessions(self):
        self.transcript("parent", 7200)
        self.transcript("child", 7200, folder=os.path.join(self.sessions, "parent", "subagents"))
        with open(os.path.join(self.sessions, "notes.txt"), "w") as fh:
            fh.write("x" * 30000)
        self.assertEqual(self.report()[1]["windows"]["all"]["total"], 1)

    def test_a_time_in_the_future_is_blind_not_live(self):
        self.transcript("ahead", -sc.FUTURE_S - 1)
        self.transcript("slightly", -sc.FUTURE_S)           # a small clock skew still counts
        rc, rep, _ = self.report()
        self.assertEqual((rep["windows"]["all"]["total"], rep["windows"]["all"]["live"]), (1, 1))
        self.assertEqual(rep["blind"], ["sessions: 1 with a time in the future, not counted"])
        self.assertEqual(rep["windows"]["1"]["live"], 1)     # a clock 5 minutes fast is "changed now", in every window
        self.assertEqual(rc, 1)

    def test_exactly_min_bytes_is_not_small(self):
        self.transcript("border", 7200, size=20000)
        self.transcript("under", 7200, size=19999)
        rep = self.report()[1]
        self.assertEqual((rep["windows"]["all"]["small"], rep["windows"]["all"]["lost"]), (1, 1))

    def test_two_folders_add_up_and_the_same_file_counts_once(self):
        other = os.path.join(self.root, "more", "proj")
        self.transcript("one", 7200)
        self.transcript("two", 7200, folder=other)
        top = os.path.dirname(self.sessions)
        rc, rep, _ = self.report("--sessions", os.path.dirname(other), "--sessions", top, "--sessions", self.sessions)
        self.assertEqual((rc, rep["windows"]["all"]["lost"]), (0, 2))

    def test_a_file_without_an_id_and_a_capital_subagents_folder_are_skipped(self):
        self.transcript("", 7200)
        self.transcript("child", 7200, folder=os.path.join(self.sessions, "p", "Subagents"))
        self.summary("unrelated.md", "hello")
        rc, rep, _ = self.report()
        self.assertEqual((rc, rep["windows"]["all"]["total"]), (0, 0))

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs a folder that can be closed")
    def test_a_closed_folder_is_not_measured_never_zero(self):
        self.transcript("gone", 7200)
        self.summary("note.md", "gone")
        for closed, expect in ((self.sessions, "total"), (self.summaries, "lost"), (os.path.join(self.summaries, "note.md"), "blind")):
            with self.subTest(closed):
                os.chmod(closed, 0)
                try:
                    rc, out, _ = run(["--sessions", self.sessions, "--summaries", self.summaries, "--now", str(NOW)])
                finally:
                    os.chmod(closed, 0o700)
                rep = json.loads(out)
                self.assertEqual(rc, 1)
                self.assertTrue(any("cannot" in b for b in rep["blind"]), rep["blind"])
                if expect == "total":
                    self.assertIsNone(rep["windows"])
                elif expect == "lost":
                    self.assertIsNone(rep["windows"]["all"]["lost"])

    def test_a_broken_link_is_named_and_makes_the_count_partial(self):
        if not hasattr(os, "symlink"):
            self.skipTest("no links here")
        try:
            os.symlink(os.path.join(self.root, "nothing"), os.path.join(self.sessions, "dangling.jsonl"))
        except OSError:
            self.skipTest("links are not allowed here")
        rc, rep, _ = self.report()
        self.assertEqual(rc, 1)
        self.assertIn("cannot stat", rep["blind"][0])

    def test_no_sessions_folder_is_null_never_zero(self):
        rc, out, err = run(["--sessions", os.path.join(self.root, "nowhere"), "--summaries", self.summaries, "--now", str(NOW)])
        rep = json.loads(out)
        self.assertEqual((rc, rep["windows"], rep["lost_top"]), (1, None, None))
        self.assertIn("total=null lost=null", err)

    def test_one_missing_folder_of_two_is_counted_in_part_and_says_so(self):
        self.transcript("gone", 7200)
        rc, rep, _ = self.report("--sessions", os.path.join(self.root, "nowhere"))
        self.assertEqual((rc, rep["windows"]["all"]["lost"]), (1, 1))
        self.assertTrue(rep["blind"][0].startswith("sessions: no folder "))

    def test_without_summaries_lost_is_unknown(self):
        self.transcript("tiny", 7200, size=100)
        self.transcript("gone", 7200)
        rc, out, err = run(["--sessions", self.sessions, "--summaries", os.path.join(self.root, "nowhere"), "--now", str(NOW)])
        rep = json.loads(out)
        self.assertEqual(rc, 1)
        self.assertEqual(rep["windows"]["all"], {"total": 2, "small": 1, "summarized": None, "live": 0, "lost": None, "unknown": 1})
        self.assertIsNone(rep["lost_top"])
        self.assertIn("lost=null", err)

    def test_lost_top_is_biggest_first_and_cut(self):
        for sid, size in (("a", 40000), ("b", 90000), ("c", 90000), ("d", 50000)):
            self.transcript(sid, 7200, size=size)
        rep = self.report("--top", "3")[1]
        self.assertEqual([(r["id"], r["bytes"], r["age_h"]) for r in rep["lost_top"]],
                         [("b", 90000, 2.0), ("c", 90000, 2.0), ("d", 50000, 2.0)])

    def test_thresholds_come_from_the_call(self):
        self.transcript("s", 100, size=500)
        rep = self.report("--min-bytes", "400", "--stale-after", "50", "--windows", "2")[1]
        self.assertEqual(rep["windows"]["2"]["lost"], 1)
        self.assertEqual(sorted(rep["windows"]), ["2", "all"])

    def test_out_file_is_written_whole_and_reported(self):
        self.transcript("gone", 7200)
        target = os.path.join(self.root, "census.json")
        rc, out, _ = run(self.args("--out", target))
        self.assertEqual(rc, 0)
        self.assertIn("-> " + target, out)
        with open(target, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["windows"]["all"]["lost"], 1)
        self.assertFalse([n for n in os.listdir(self.root) if ".tmp-" in n])

    def test_a_report_that_cannot_be_written_is_exit_one(self):
        rc, _, err = run(self.args("--out", os.path.join(self.root, "nowhere", "x.json")))
        self.assertEqual(rc, 1)
        self.assertIn("cannot write", err)
        folder = os.path.join(self.root, "a-folder")
        os.mkdir(folder)
        self.assertEqual(run(self.args("--out", folder))[0], 1)
        self.assertFalse([n for n in os.listdir(self.root) if ".tmp-" in n])

    def test_bad_calls(self):
        for extra in (["--windows", "0"], ["--windows", "7,7"], ["--windows", "x"], ["--min-bytes", "-1"], ["--now", "-1"],
                      ["--stale-after", "-1"], ["--top", "-1"]):
            with self.subTest(extra):
                self.assertEqual(run(self.args(*extra))[0], 2)
        self.assertEqual(run(["--summaries", self.summaries])[0], 2)

    def test_the_transcripts_are_never_opened(self):
        path = self.transcript("gone", 7200)
        real = open

        def guarded(file, *a, **k):
            if str(file).endswith(".jsonl"):
                raise AssertionError("the census opened a transcript: %s" % file)
            return real(file, *a, **k)

        sc.open = guarded
        try:
            self.assertEqual(sc.census([self.sessions], self.summaries, NOW)["windows"]["all"]["lost"], 1)
        finally:
            del sc.open
        self.assertTrue(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()
