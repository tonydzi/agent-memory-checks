#!/usr/bin/env python3
"""memory_gap_scan.py: find the moments when you told the agent "we already discussed this".

What it does: reads Claude Code transcripts, finds your own messages that complain about lost
memory, and checks whether the agent's reply denied knowing ("I found nothing about that").
Those pairs are the real failures of your memory setup, with a session id and a time.
Why: "is the memory good?" is hard to judge by eye. This gives a list of concrete cases to fix.
What it does not do: no model call, so it matches phrases, not meaning. Read the candidates.

  python3 memory_gap_scan.py [--root DIR] [--only-denials] [--out FILE] [--phrases FILE]

--phrases is a JSON file {"reproach": [...], "denial": [...], "recalled": [...]} of regular
expressions that are ADDED to the built-in English and Russian ones.
Exit 0 = scanned, 1 = some transcripts could not be read, 2 = bad call.
"""
import argparse
import glob
import json
import os
import re
import sys

BUILT_IN = {
    # What a person writes when the agent forgot.
    "reproach": [
        r"\bwe (?:have )?(?:already )?(?:discussed|talked about|agreed|decided)\b",
        r"\byou (?:already )?forgot\b", r"\b(?:don't|do not|can't) you remember\b",
        r"\bi(?:'ve| have)? (?:already )?told you\b", r"\bremember,? (?:we|i)\b",
        r"\bмы (?:с тобой )?(?:это |об этом )?(?:уже |недавно |вчера )?(?:обсуждали|говорили|договорились|делали)\b",
        r"\bты (?:же )?забыл", r"\bты не помнишь\b", r"\bпомнишь\b",
        r"\bя (?:же |уже )?тебе (?:уже )?(?:это )?(?:говорил|писал|рассказывал)"],
    # What the agent answers when it finds nothing.
    "denial": [
        r"\b(?:could not|couldn't|cannot|can't|did not|didn't) find\b", r"\bfound nothing\b",
        r"\bno (?:record|mention|trace|memory)\b", r"\bdon't (?:have|see) (?:any )?(?:record|memory|mention)",
        r"\bне наш[её]л", r"\bничего не наш", r"\bне обсуждали\b", r"\bне помню\b", r"\bнет (?:записи|упоминан)"],
    # The agent did remember: not a failure, even if a denial phrase is nearby.
    "recalled": [
        r"\byes, we (?:did|discussed|talked|agreed)\b", r"\bfound (?:it|the (?:note|record|decision))\b",
        r"\byou're right, (?:we|you)\b", r"\bas we (?:agreed|discussed|decided)\b", r"\bда, (?:мы )?обсуждали\b", r"\bда, помню\b", r"\bвот что наш"],
}
# Messages that carry the "user" role but were produced by the program.
NOISE = ("<system-reminder", "<local-command", "<command-", "<task-notification", "Caveat: The messages below",
         "This session is being continued", "<user-prompt-submit-hook", "[Request interrupted")


TAGGED = re.compile(r"<([A-Za-z]\w*?(?:[-_]\w+)+)\b[^>]*>.*?(?:</\1\b[^>]*>|\Z)", re.S)


def text_of(content):
    """Readable text of message.content, which is a string or a list of blocks."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(b["text"] for b in content if isinstance(b, dict) and b.get("type") == "text"
                     and isinstance(b.get("text"), str))


def is_human(rec):
    """Did a person send this record? Tool results, subagents and program messages did not."""
    if rec.get("type") != "user" or rec.get("isSidechain") or rec.get("isMeta") or rec.get("isCompactSummary"):
        return False
    origin = rec.get("origin")
    if isinstance(origin, dict) and origin.get("kind") not in (None, "human"):
        return False
    if not origin and rec.get("promptSource") in ("sdk", "system"):     # sent by a program
        return False
    content = (rec.get("message") or {}).get("content")
    if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
        return False
    text = text_of(content).strip()
    return bool(text) and not text.startswith(NOISE)


def compile_phrases(extra=None):
    """Built-in phrases plus the user's, compiled. A bad expression raises re.error."""
    extra = extra or {}
    return {k: [re.compile(p, re.I) for p in v + list(extra.get(k, []))] for k, v in BUILT_IN.items()}


def scan_file(path, phrases, chars=700):
    """Candidates of one transcript. Unreadable lines are skipped: a live session ends mid-line."""
    records = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict) and rec.get("type") in ("user", "assistant") and isinstance(rec.get("message"), dict):
                records.append(rec)
    out = []
    for i, rec in enumerate(records):
        if not is_human(rec):
            continue
        # Pasted blocks and program tags inside the message are not the person's own words.
        said = TAGGED.sub(" ", text_of(rec["message"].get("content")))
        hits = [rx.pattern for rx in phrases["reproach"] if rx.search(said)]
        if not hits:
            continue
        reply = ""
        for nxt in records[i + 1:]:
            if is_human(nxt) or len(reply) >= chars:    # the next question is another topic
                break
            if nxt.get("type") == "assistant" and not nxt.get("isSidechain"):
                reply += text_of(nxt["message"].get("content")) + "\n"
        reply = reply.strip()[:chars]
        denied = any(rx.search(reply) for rx in phrases["denial"])
        recalled = any(rx.search(reply) for rx in phrases["recalled"])
        out.append({"file": path, "session": rec.get("sessionId"), "ts": rec.get("timestamp"),
                    "you": said[:1200], "agent": reply, "matched": hits,
                    "denied": denied and not recalled, "recalled": recalled})
    return out


def main(argv=None):
    """Command line entry point."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):          # Windows consoles are not UTF-8
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=os.path.join(os.path.expanduser("~"), ".claude", "projects"))
    ap.add_argument("--only-denials", action="store_true", help="only cases where the agent denied knowing")
    ap.add_argument("--out", help="write the candidates as JSON lines (contains your private text)")
    ap.add_argument("--phrases", help="JSON file with extra regular expressions")
    ap.add_argument("--show", type=int, default=10, help="how many of the latest cases to print")
    args = ap.parse_args(argv)
    if not os.path.isdir(args.root):
        print("no such folder: %s" % args.root, file=sys.stderr)
        return 2
    root = os.path.normcase(os.path.realpath(args.root))
    if args.out and os.path.normcase(os.path.realpath(args.out)).startswith(os.path.join(root, "")):
        print("--out is inside --root: it could overwrite a session log", file=sys.stderr)
        return 2
    try:
        extra = {}
        if args.phrases:
            with open(args.phrases, encoding="utf-8") as fh:
                extra = json.load(fh)
        phrases = compile_phrases(extra)
    except (OSError, ValueError, AttributeError, TypeError, re.error) as exc:
        print("cannot use --phrases: %s" % exc, file=sys.stderr)
        return 2
    files = sorted(glob.glob(os.path.join(glob.escape(args.root), "*", "*.jsonl")))
    if args.out and os.path.exists(args.out) and any(os.path.samefile(args.out, f) for f in files if os.path.exists(f)):
        print("--out is a link to a session log", file=sys.stderr)
        return 2
    cases, bad = [], 0
    for path in files:
        try:
            cases += scan_file(path, phrases)
        except OSError:
            bad += 1
    cases.sort(key=lambda c: c["ts"] or "")
    denied = [c for c in cases if c["denied"]]
    picked = denied if args.only_denials else cases
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
            fh.writelines(json.dumps(c, ensure_ascii=False) + "\n" for c in picked)
    print("transcripts: %d  unreadable: %d  reminders: %d  agent denied knowing: %d"
          % (len(files), bad, len(cases), len(denied)))
    for c in picked[-args.show:] if args.show > 0 else []:
        print("%s  %s  %s" % (c["ts"], "DENIED  " if c["denied"] else "recalled" if c["recalled"] else "unclear ",
                              " ".join(c["you"].split())[:100]))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
