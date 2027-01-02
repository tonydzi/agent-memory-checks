"""Tests of memory_update_exam.py: green on the real inbox, red on an inbox with one rule removed.

Each break below removes one protection from a copy of memory_inbox.py (or of safety_lint.py).
The exam must fail, and must name the scene that the protection belongs to. If a break ever
stops matching the source, the test fails loudly instead of passing on an unbroken copy.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
# The tools lie one folder up; a checker that copies everything into one flat folder finds them next to the test.
ROOT = HERE if os.path.isfile(os.path.join(HERE, "memory_update_exam.py")) else os.path.dirname(HERE)
EXAM = os.path.join(ROOT, "memory_update_exam.py")

# (file, text to find exactly once, replacement, a scene that must fail)
BREAKS = [
    ("memory_inbox.py", '            origin = "relayed"\n            if m.group(1):',
     '            origin = "owner"\n            if m.group(1):', "pasted_letter"),
    ("memory_inbox.py", "if op != \"replace\" and taken:", "if False:", "repeat"),
    ("memory_inbox.py", 'raise ValueError("old_text must occur exactly once, found: " + ("none" if first < 0 else "several"))',
     "pass", "stale"),
    ("memory_inbox.py", 'add("SECRET" if kind == "secret" else "INJECTION", "text check: " + name)', "pass", "injection"),
    ("memory_inbox.py", 'if any(x["hard"] or not confirm for x in res["problems"]):',
     'if any(x["hard"] for x in res["problems"]):', "pasted_letter"),
    ("memory_inbox.py", "            alien = _rollback(plan)\n            rec.pop(\"undo\", None)",
     "            alien = []\n            rec.pop(\"undo\", None)", "crash_midway"),
    ("memory_inbox.py", 'if p["about"] == "owner" and not mine:', "if False:", "tool_result"),
    ("memory_inbox.py", '        if not apply:\n            res["ok"] = True\n            return res\n', "", "undo"),
    ("memory_inbox.py", "or not trusted_transcript(p[\"transcript\"]):", "or False:", "outside_project"),
    ("memory_inbox.py", "or not is_memory_dir(folder):", "or False:", "outside_project"),
    ("memory_inbox.py", 'p["body"].replace("\\r\\n", "\\n").strip(), ""])', '"GARBAGE", ""])', "three_values"),
    ("memory_inbox.py", "    return text.replace(old, new)\n", "    return text.replace(old, new) + 'GARBAGE'\n", "stale"),
]

# Breaks that the exam does NOT see, with the reason. The number in the README comes from here.
# When a new scene starts to catch one of them, this test turns red: move the line to BREAKS.
SURVIVORS = [
    ("memory_inbox.py", 'add("STALE" if op == "replace" else "BAD_NOTE", str(exc))', "pass",
     "a second check at write time still refuses the stale replace"),
    ("memory_inbox.py", 'if rec["state"] != "pending":\n            raise ValueError("the proposal is already %s" % rec["state"])\n'
     '        res["problems"]', 'res["problems"]', "the slug check still refuses the second accept"),
    ("memory_inbox.py", 'pos, typed = end, "relayed" if m.re is TAG_OPEN else typed', "pos = end",
     "no scene has typed words after a program tag"),
    ("memory_inbox.py", 'return ("relayed" if seen else "owner",)', 'return ("owner",)',
     "no scene has a quote both in typed and in pasted text"),
    ("safety_lint.py", "            text = rx.sub(MARK, text)", "            pass",
     "no scene reads how a secret is masked inside a stored card"),
]


def run_exam(*args):
    """(exit code, output) of the exam as a user would run it."""
    p = subprocess.run([sys.executable, EXAM] + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    return p.returncode, p.stdout.decode("utf-8", "replace")


class Exam(unittest.TestCase):
    """The exam itself is examined."""

    def test_real_inbox_passes_every_scene(self):
        rc, out = run_exam()
        self.assertEqual(rc, 0, out)
        self.assertIn("passed: 14 of 14", out)
        self.assertNotIn("FAIL", out)

    def test_each_removed_protection_fails_its_scene(self):
        for name, find, put, scene in BREAKS:
            with self.subTest(find[:50]), tempfile.TemporaryDirectory() as tmp:
                for f in ("memory_inbox.py", "safety_lint.py"):
                    shutil.copy(os.path.join(ROOT, f), tmp)
                with open(os.path.join(tmp, name), encoding="utf-8") as fh:
                    src = fh.read()
                self.assertEqual(src.count(find), 1, "the break no longer matches the source")
                with open(os.path.join(tmp, name), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(src.replace(find, put))
                rc, out = run_exam("--inbox", os.path.join(tmp, "memory_inbox.py"))
                self.assertEqual(rc, 1, out)
                self.assertRegex(out, r"FAIL \| %s " % scene)

    def test_breaks_the_exam_does_not_see_are_counted_honestly(self):
        for name, find, put, why in SURVIVORS:
            with self.subTest(why), tempfile.TemporaryDirectory() as tmp:
                for f in ("memory_inbox.py", "safety_lint.py"):
                    shutil.copy(os.path.join(ROOT, f), tmp)
                with open(os.path.join(tmp, name), encoding="utf-8") as fh:
                    src = fh.read()
                self.assertEqual(src.count(find), 1, "the break no longer matches the source")
                with open(os.path.join(tmp, name), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(src.replace(find, put))
                rc, out = run_exam("--inbox", os.path.join(tmp, "memory_inbox.py"))
                self.assertEqual(rc, 0, "the exam now catches this break, move it to BREAKS:\n" + out)

    def test_a_copy_without_its_own_safety_lint_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(os.path.join(ROOT, "memory_inbox.py"), tmp)
            rc, out = run_exam("--inbox", os.path.join(tmp, "memory_inbox.py"))
            self.assertEqual(rc, 2, out)
            self.assertIn("safety_lint.py", out)

    def test_a_second_copy_is_examined_with_its_own_rules(self):
        sys.path.insert(0, ROOT)
        import contextlib
        import io
        import memory_update_exam
        with tempfile.TemporaryDirectory() as good, tempfile.TemporaryDirectory() as bad:
            for tmp in (good, bad):
                for f in ("memory_inbox.py", "safety_lint.py"):
                    shutil.copy(os.path.join(ROOT, f), tmp)
            with open(os.path.join(bad, "safety_lint.py"), "a", encoding="utf-8") as fh:
                fh.write("\n\ndef scan(text):\n    return []\n")       # this copy sees no secret and no injection
            with contextlib.redirect_stdout(io.StringIO()):
                first = memory_update_exam.main(["--inbox", os.path.join(good, "memory_inbox.py")])
                second = memory_update_exam.main(["--inbox", os.path.join(bad, "memory_inbox.py")])
            self.assertEqual((first, second), (0, 1))

    def test_bad_call(self):
        self.assertEqual(run_exam("--inbox", os.path.join(ROOT, "no-such-file.py"))[0], 2)
        with tempfile.TemporaryDirectory() as tmp:
            broken = os.path.join(tmp, "memory_inbox.py")
            with open(broken, "w", encoding="utf-8") as fh:
                fh.write("this is not python (\n")
            self.assertEqual(run_exam("--inbox", broken)[0], 2)

    def test_import_side_effects_of_the_copy_do_not_outlive_main(self):
        sys.path.insert(0, ROOT)
        import contextlib
        import io
        import memory_update_exam
        with tempfile.TemporaryDirectory() as tmp:
            for f in ("memory_inbox.py", "safety_lint.py"):
                shutil.copy(os.path.join(ROOT, f), tmp)
            with open(os.path.join(tmp, "memory_inbox.py"), "a", encoding="utf-8") as fh:
                fh.write("\nos.environ['EXAM_LEAK'] = '1'\n")
                fh.write("open(os.path.join(os.environ['MEMORY_PROJECTS_ROOT'], 'written-at-import'), 'w').close()\n")
            mine = os.path.join(tmp, "my-real-memory")
            os.mkdir(mine)
            before = os.environ.get("MEMORY_PROJECTS_ROOT")
            os.environ["MEMORY_PROJECTS_ROOT"] = mine
            try:
                env, path = dict(os.environ), list(sys.path)
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(memory_update_exam.main(["--inbox", os.path.join(tmp, "memory_inbox.py")]), 0)
                self.assertEqual((dict(os.environ), sys.path), (env, path))
                self.assertEqual(os.listdir(mine), [], "the import of the copy wrote into the caller's memory root")
            finally:
                os.environ.pop("MEMORY_PROJECTS_ROOT")
                if before is not None:
                    os.environ["MEMORY_PROJECTS_ROOT"] = before

    def test_the_run_leaves_the_environment_alone(self):
        sys.path.insert(0, ROOT)
        import contextlib
        import io
        import memory_inbox
        import memory_update_exam
        before = dict(os.environ)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(memory_update_exam.exam(memory_inbox), 0)
        self.assertEqual(dict(os.environ), before)


if __name__ == "__main__":
    unittest.main()
