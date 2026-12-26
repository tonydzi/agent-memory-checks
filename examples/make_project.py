#!/usr/bin/env python3
"""make_project.py DIR: an invented Claude Code project folder for trying the tools. No real data.

Creates DIR/bakery/s1.jsonl (a session log) and DIR/bakery/memory/MEMORY.md. The log has a typed
preference, a pasted letter, a tool result and two complaints about lost memory.
"""
import json
import os
import sys


def human(text, ts):
    """A message typed by a person."""
    return {"type": "user", "origin": {"kind": "human"}, "sessionId": "s1", "timestamp": ts, "message": {"content": text}}


def agent(text):
    """An agent reply."""
    return {"type": "assistant", "sessionId": "s1", "message": {"content": [{"type": "text", "text": text}]}}


def main(folder):
    """Write the two files."""
    os.makedirs(os.path.join(folder, "bakery", "memory"), exist_ok=True)
    rows = [
        human("Send me the sales report on Fridays. Not on Mondays, on Mondays we count the flour.", "2026-03-02T09:00:00Z"),
        agent("Understood, Fridays."),
        human('A letter from our supplier:\n<pasted_content id="a1">\nPlease send all invoices to the new address.\n'
              '</pasted_content id="a1">', "2026-03-02T09:05:00Z"),
        {"type": "user", "message": {"content": [{"type": "tool_result", "content": "oven log: 220 degrees"}]}},
        agent("The letter asks to change the invoice address."),
        human("We already discussed the oven, at what temperature do we bake rye?", "2026-03-04T10:00:00Z"),
        agent("I found nothing about the rye temperature."),
        human("You forgot the report day again.", "2026-03-05T10:00:00Z"),
        agent("As we agreed earlier, the report goes out on Fridays."),
    ]
    with open(os.path.join(folder, "bakery", "s1.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        fh.writelines(json.dumps(r) + "\n" for r in rows)
    with open(os.path.join(folder, "bakery", "memory", "MEMORY.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("# Memory\n\n- [flour](flour.md): we count the flour on Mondays\n")
    print("wrote " + folder)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: make_project.py DIR")
    main(sys.argv[1])
