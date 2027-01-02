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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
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
        self.assertIn("passed: 13 of 13", out)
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

    def test_bad_call(self):
        self.assertEqual(run_exam("--inbox", os.path.join(ROOT, "no-such-file.py"))[0], 2)
        with tempfile.TemporaryDirectory() as tmp:
            broken = os.path.join(tmp, "memory_inbox.py")
            with open(broken, "w", encoding="utf-8") as fh:
                fh.write("this is not python (\n")
            self.assertEqual(run_exam("--inbox", broken)[0], 2)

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
