"""Shared pieces of the tests: an invented project folder with a session log. No real data."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def human(text, **extra):
    """A record of a message typed by a person."""
    return dict({"type": "user", "origin": {"kind": "human"}, "message": {"content": text}}, **extra)


def agent(text):
    """A record of an agent reply."""
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


def tool(text):
    """A record of a tool result, stored with type user in real logs."""
    return {"type": "user", "message": {"content": [{"type": "tool_result", "content": text}]}}


class Project(unittest.TestCase):
    """Gives every test its own <root>/bakery/ with memory/ and s1.jsonl."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.mem = os.path.join(self.tmp, "projects", "bakery", "memory")
        self.log = os.path.join(self.tmp, "projects", "bakery", "s1.jsonl")
        os.makedirs(self.mem)
        env = {"MEMORY_PROJECTS_ROOT": os.path.join(self.tmp, "projects"),
               "MEMORY_INBOX_HOME": os.path.join(self.tmp, "inbox"),
               "MEMORY_REFLECT_STATE": os.path.join(self.tmp, "state"),
               "MEMORY_OWNER_NAMES": "", "MEMORY_ROBOT_PATTERN": "", "MEMORY_REFLECT_ASK": ""}
        saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in saved.items()])

    def write_log(self, *records):
        """Replace the session log."""
        with open(self.log, "w", encoding="utf-8") as fh:
            fh.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in records)

    def note(self, name, text):
        """Create a file in the memory folder."""
        path = os.path.join(self.mem, name)
        with open(path, "wb") as fh:
            fh.write(text.encode("utf-8"))
        return path

    def read(self, name):
        """Bytes of a memory file."""
        with open(os.path.join(self.mem, name), "rb") as fh:
            return fh.read()

    def proposal(self, **kw):
        """A correct proposal for the sentence FRIDAY."""
        return dict({"op": "create", "memory_dir": self.mem, "about": "owner", "source_kind": "owner_said",
                     "slug": "report-day", "body": "Sales report goes out on Fridays.", "description": "Report on Fridays",
                     "claim": "report on Fridays", "quote": FRIDAY, "transcript": self.log}, **kw)


FRIDAY = "Send me the sales report on Fridays."
