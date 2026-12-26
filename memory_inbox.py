#!/usr/bin/env python3
"""memory_inbox.py: a proposal inbox for agent memory with a "who really said it" check.

Why: an agent easily writes "the user prefers X" when X came from a pasted email, from a tool
result, or from the agent itself. The note is then loaded into every later session as a fact.
Here every change is a proposal first, and the author of the quote is decided by code from the
session transcript, not by what the proposal claims.

Flow: propose (check, store a card) -> list / show -> accept (check again, write the note and its
line in MEMORY.md) or reject. undo puts the previous bytes back.

Trust rule: only a whole sentence typed by the person passes without questions. A paste, a tool
result, the agent's own words or a sentence fragment need --confirm. A fact about the owner needs
words from the owner's message: typed, or pasted by the owner and then confirmed. Words of the
agent, of a tool or of a program are refused for it even with --confirm.

Safety: accept and undo only show the plan until you add --apply. The previous bytes of every
file are stored in the card BEFORE the first write, so a killed process is repaired by the next
call. A proposal with a hard refusal is not stored at all, because it may contain a secret.

What it does not do: no model call, no network. It does not judge whether the claim follows from
the quote: you do, when you accept. Text dictated or copied by hand without any mark looks typed.

  propose --file FILE|-     list     show ID     reject ID --by NAME --reason TEXT
  accept ID --by NAME [--confirm] [--apply]      undo ID --by NAME [--apply]      demo

Environment: MEMORY_PROJECTS_ROOT (~/.claude/projects), MEMORY_INBOX_HOME (~/.claude/memory-inbox),
MEMORY_OWNER_NAMES ("Alex, Alex Doe": names that mean you), MEMORY_ROBOT_PATTERN (a regular
expression for text that your own scripts type into the chat window).
Exit 0 = done, 1 = refused or failed, 2 = bad call.
"""
import argparse
import base64
import contextlib
import datetime
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unicodedata
import uuid

import safety_lint

OPS = {"create": ("body", "description"), "replace": ("old_text", "new_text"),
       "supersede": ("body", "description", "supersedes")}
ABOUT = {"owner": "user", "project": "project", "person": "reference", "world": "reference"}
# Which real origins are enough for the declared source_kind.
ALLOWED_ORIGIN = {
    "owner_said": ("owner",),
    "owner_relayed": ("owner", "relayed"),
    "measured": ("tool",),
    "external": ("owner", "relayed", "tool", "external"),
    "inferred": ("owner", "relayed", "assistant", "tool", "external"),
}
FIELDS = ("op", "memory_dir", "about", "source_kind", "slug", "body", "old_text", "new_text", "supersedes",
          "description", "claim", "quote", "transcript", "background")
# Names that the system uses or that agents read as instructions. Disks may ignore letter case.
RESERVED = {"memory", "claude", "agents", "gemini", "skill", "user", "soul", "con", "nul", "prn", "aux"} | {
    x + str(i) for x in ("com", "lpt") for i in range(10)}
SLUG_RX = re.compile(r"[a-z0-9][a-z0-9-]{0,79}")
ID_RX = re.compile(r"\d{8}-\d{6}-[0-9a-f]{8}")
MIN_QUOTE, LINE_MAX = 12, 150


# ------------------------------------------------------------ who said it

# Observed in Claude Code transcripts in December 2026: a message sent by a person carries
# origin.kind == "human". Prompts sent by other programs, schedules and notifications do not.
# The mark is necessary but not enough: one human message can contain pasted and injected parts.
PASTE_OPEN = re.compile(r'<pasted_content(?:\s+id="([^"]*)")?[^>]*>')
TAG_NAME = r"[A-Za-z]\w*?(?:[-_][A-Za-z0-9]+)+"            # system-reminder, ide_selection, ...
TAG_ATTRS = r"(?:\s(?:\"[^\"]*\"|[^<>\"])*)?"
TAG_OPEN = re.compile(r"<(%s)%s>" % (TAG_NAME, TAG_ATTRS))
TAG_BROKEN = re.compile(r"^[ \t]*<%s\b" % TAG_NAME, re.M)   # never closed: foreign up to the end
COMMENT_RX = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
NOTICE_RX = re.compile(r"\[SYSTEM NOTIFICATION")
# The first line that looks like a forwarded letter or chat export. Everything below is relayed.
LETTER_RX = re.compile(
    r"^[ \t]*(?:[*_]{0,2}(?:From|Sent|Subject|Date|To|Cc|От кого|От|Тема|Дата|Кому)[*_]{0,2}\s*:[*_]{0,2}\s*\S"
    r"|[^\n]{1,60}, \[\d{1,2}[./]\d{1,2}[./]\d{2,4}"          # Telegram export
    r"|\[[\d.:/, ]{8,}\]\s*[^:\n]{1,60}:"                     # WhatsApp export
    r"|-{2,}\s*(?:Original|Forwarded)"
    r"|(?:On\b|\d).{5,120}(?:wrote|написал\w*|пишет)\s*:\s*$)", re.I | re.M)
# A quote lasts up to an empty line: Markdown lets its next lines go without ">".
QUOTED_RX = re.compile(r"^[ \t]*>[^\n]*(?:\n[^\n]*\S[^\n]*)*|(```|~~~).*?(?:\1|\Z)", re.S | re.M)


def normalize(text):
    """NFC and single spaces: the only freedom allowed when a quote is compared."""
    return " ".join(unicodedata.normalize("NFC", text).split())


def _split(segments, rx, origin):
    """Cut owner segments by a pattern: the matched part gets origin, the rest stays owner."""
    out = []
    for kind, text in segments:
        pos = 0
        for m in rx.finditer(text) if kind == "owner" else ():
            out += [("owner", text[pos:m.start()]), (origin, m.group(0))]
            pos = m.end()
        out.append((kind, text[pos:]))
    return out


def _cut_tail(segments, rx, origin):
    """From the first match to the end of the message everything typed gets origin."""
    out, cut = [], False
    for kind, text in segments:
        m = None if cut or kind != "owner" else rx.search(text)
        if m:
            out.append(("owner", text[:m.start()]))
            text, cut = text[m.start():], True
        out.append((origin if cut and kind == "owner" else kind, text))
    return out


def _cut_blocks(text):
    """Separate pasted blocks and program tags from typed text.

    An unclosed tag swallows the rest. A stray closing tag discredits everything before it.
    Text after a program tag is only "relayed": the text inside could have closed the tag itself
    and opened it again, which looks exactly like two tags with typed words between them. A paste
    with an id has no such problem, its content cannot know the id.
    """
    out, pos, typed = [], 0, "owner"
    while True:
        found = [m for m in (PASTE_OPEN.search(text, pos), TAG_OPEN.search(text, pos)) if m]
        if not found:
            break
        m, end = min(found, key=lambda x: x.start()), -1
        if m.re is PASTE_OPEN:
            origin = "relayed"
            if m.group(1):          # the paste has its own id, its content cannot know it
                i = text.find('</pasted_content id="%s">' % m.group(1), m.end())
            else:                   # no id: trust only the last closing tag
                i = text.rfind("</pasted_content", m.end())
            if i >= 0:
                end = text.find(">", i) + 1
        else:
            origin = "relayed" if m.group(1).startswith("command-") else "external"
            depth = 1
            for t in re.finditer(r"<(/?)%s%s>" % (re.escape(m.group(1)), TAG_ATTRS), text[m.end():]):
                depth += -1 if t.group(1) else 1
                if depth == 0:
                    end = m.end() + t.end()
                    break
        end = len(text) if end <= 0 else end
        out += [(typed, text[pos:m.start()]), (origin, text[m.start():end])]
        pos, typed = end, "relayed" if m.re is TAG_OPEN else typed
    out.append((typed, text[pos:]))
    stray = [i for i, (k, t) in enumerate(out) if k == "owner" and re.search(r"</%s\b" % TAG_NAME, t)]
    return [("external" if stray and k == "owner" and i <= stray[-1] else k, t) for i, (k, t) in enumerate(out)]


def classify(blocks, flagged=False):
    """Cut one human message, a list of its text blocks, into [(origin, text)].

    flagged = the app itself says it was not typed. Tags are matched inside one block: programs
    add their text as separate blocks, so it cannot influence the block that was typed.
    """
    segments = []
    for text in blocks:
        text = re.sub(r"\r\n?|[\u2028\u2029\x85]", "\n", unicodedata.normalize("NFC", text))
        segments += _cut_blocks(text)
    typed = "\n".join(t for k, t in segments if k == "owner").strip()
    robot = os.environ.get("MEMORY_ROBOT_PATTERN")
    if typed.startswith("This session is being continued"):
        whole = "assistant"             # a summary written by the model
    elif robot and re.search(robot, typed):
        whole = "external"
    elif flagged:
        whole = "relayed"
    else:
        segments = _split(segments, COMMENT_RX, "external")
        segments = _cut_tail(segments, NOTICE_RX, "external")
        segments = _cut_tail(segments, TAG_BROKEN, "external")
        segments = _cut_tail(segments, LETTER_RX, "relayed")
        return _split(segments, QUOTED_RX, "relayed")
    return [(whole if k == "owner" else k, t) for k, t in segments]


def _strings(value):
    """Every string inside a JSON value (attachments, tool results)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, dict)):
        for v in (value.values() if isinstance(value, dict) else value):
            yield from _strings(v)


def _blocks(content):
    """Text blocks of a message. A malformed record gives an empty list."""
    if isinstance(content, str):
        return [content]
    return [b["text"] for b in content if isinstance(b, dict) and b.get("type") == "text"
            and isinstance(b.get("text"), str)] if isinstance(content, list) else []


def _text(content):
    """The same as one string."""
    return "\n".join(_blocks(content))


def _is_human(rec):
    """An explicit human mark and no sign of the opposite."""
    origin = rec.get("origin")
    return (isinstance(origin, dict) and origin.get("kind") == "human"
            and not any(rec.get(k) for k in ("isMeta", "isSidechain", "isCompactSummary"))
            and rec.get("promptSource") != "system")


def iter_segments(transcript, talk=False):
    """Yield (origin, text) in file order: owner, relayed, assistant, tool or external.

    talk=True is for memory_reflect: only what was said, without tool calls, summaries and
    subagents. The origins are the same, so the model sees the roles it is later judged by.
    """
    with open(transcript, "rb") as fh:
        for raw in fh:
            try:
                d = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue                # a live session can end in the middle of a line
            if not isinstance(d, dict) or talk and (d.get("isSidechain") or d.get("isCompactSummary")):
                continue
            kind, rec = d.get("type"), d
            content = d["message"].get("content") if isinstance(d.get("message"), dict) else None
            if kind == "assistant":
                yield "assistant", _text(content) if talk else "\n".join(_strings(content))
                continue
            if kind == "attachment":
                att = d.get("attachment") if isinstance(d.get("attachment"), dict) else {}
                if att.get("type") != "queued_command" or att.get("commandMode") != "prompt":
                    yield "external", "\n".join(_strings(att))
                    continue
                rec = dict(att, **{k: d.get(k) or att.get(k) for k in ("isMeta", "isSidechain", "isCompactSummary")})
                content = att.get("prompt")
            elif kind != "user":
                continue
            tools = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"] \
                if isinstance(content, list) else []
            for b in tools:
                yield "tool", "\n".join(_strings(b.get("content")))
            text = _text(content)
            if not text:
                continue
            if tools or not _is_human(rec):
                yield "assistant" if d.get("isCompactSummary") or d.get("isSidechain") else "external", text
                continue
            flagged = any(r.get(k) for r in (d, rec) for k in ("textNotTyped", "mayBeFromLink", "fromConnector"))
            yield from classify(_blocks(content), flagged)


def _loose(text):
    """Words only, no case, markup or invisible characters. Used for "was it seen before?"."""
    text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)
    text = re.sub(r"\\[nrt]", " ", text)
    text = "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")
    return " %s " % " ".join(re.findall(r"[^\W_]+", text.casefold()))


# Opening and closing quotation marks. An apostrophe inside a word is neither.
QUOTE_PAIRS = (("«", "»"), ("\u201c", "\u201d"), ("\u201e", "[\u201c\u201d]"), ("\u2018", r"\u2019(?!\w)"),
               (r"(?<!\w)'(?=\w)", r"'(?!\w)"))


def _around(text, start, end):
    """(sentence around the quote, is the quote torn out of it).

    Torn out: it starts or ends inside a sentence, is a question, stands in quotation marks or
    after a colon ("Peter said:"), or the next words take it back ("no, just kidding").
    """
    before, after = text[:start].rstrip(" \t"), text[end:].lstrip(" \t")
    quoted = text.count('"', 0, start) % 2
    for opened, closed in QUOTE_PAIRS:
        last = None
        for last in re.finditer(opened, text[:start]):
            pass
        quoted = quoted or last and not re.search(closed, text[last.end():start])
    whole = (not quoted and (not before or before[-1] in ".!?…;\n") and not before.rstrip().endswith(":")
             and (not after or after[0] in ".!…;\n" or text[end - 1] in ".!…") and text[end - 1] != "?"
             and not re.match(r"\W*(?:no|not|just kidding|joking|нет|не|неправда|шучу|шутка)\b", after, re.I))
    return normalize(text[max(0, start - 160):end + 160]), not whole


def find_quote(transcript, quote):
    """(origin, sentence around the quote, torn out?) of the quote, or ("none", "", False).

    The FIRST appearance decides. If foreign text said it earlier and the person typed it later,
    it may be an unmarked copy, so the answer is "relayed".
    """
    needle = normalize(quote) if isinstance(quote, str) else ""
    if len(needle) < MIN_QUOTE:
        return "none", "", False
    rx = re.compile((r"(?<!\w)" if needle[0].isalnum() else "") + r"\s+".join(re.escape(w) for w in needle.split())
                    + (r"(?!\w)" if needle[-1].isalnum() else ""))
    loose, seen, first = _loose(needle), False, None
    for origin, text in iter_segments(transcript):
        text = unicodedata.normalize("NFC", text)
        m = rx.search(text)
        if m and origin == "owner":
            return ("relayed" if seen else "owner",) + _around(text, *m.span())
        if m and not first:
            first = (origin, _around(text, *m.span())[0], False)
        seen = seen or bool(m) or (origin != "owner" and loose in _loose(text))
    return first or ("none", "", False)


# ------------------------------------------------------------ paths and notes

def projects_root():
    """Folder with one subfolder per project, each holding *.jsonl transcripts and memory/."""
    return os.environ.get("MEMORY_PROJECTS_ROOT") or os.path.join(os.path.expanduser("~"), ".claude", "projects")


def _real(path):
    """Path for comparing: links resolved, letter case ignored where the system ignores it."""
    return os.path.normcase(os.path.realpath(path))


def trusted_transcript(path):
    """Is this a real session log <root>/<project>/<id>.jsonl, and not a link or a copy elsewhere?

    The proposal names the path itself, and a copied log with foreign words marked as human is
    easy to make. This does not protect from someone who can write into the log folder.
    """
    path = os.path.abspath(path)
    return (path.endswith(".jsonl") and not os.path.islink(path)
            and _real(os.path.dirname(os.path.dirname(os.path.realpath(path)))) == _real(projects_root()))


def is_memory_dir(folder):
    """Is it <root>/<project>/memory, directly or through a link?"""
    root = _real(projects_root())
    return any(os.path.basename(x) == "memory" and _real(os.path.dirname(os.path.dirname(x))) == root
               for x in (os.path.abspath(folder), os.path.realpath(folder)))


def _front(lines):
    """Parse the header: (closing line, top keys, metadata keys, metadata line, end of block) or None.

    Keys map to (line number, value). Only the simple two-level form is understood.
    """
    if not lines or lines[0].lstrip("\ufeff").strip() != "---":
        return None
    close = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if close is None:
        return None
    top, meta, at, end = {}, {}, None, None
    for i in range(1, close):
        m = re.match(r"^(\s*)([A-Za-z_][\w.-]*)\s*:\s?(.*?)\s*$", lines[i])
        if lines[i][:1].strip():                    # a line without indent closes the block
            if at is not None and end is None:
                end = i
            if m:
                top[m.group(2)] = (i, m.group(3).strip("\"'"))
                if m.group(2) == "metadata":
                    at = i
        elif m and at is not None and end is None:
            meta[m.group(2)] = (i, m.group(3).strip("\"'"))
    return close, top, meta, at, (close if end is None else end)


def meta_of(text):
    """Flat {key: value} of a note header, metadata keys win. No header gives {}."""
    f = _front(text.splitlines())
    return {k: v for part in ((f[1], f[2]) if f else ()) for k, (_, v) in part.items()}


def is_closed(text):
    """Has the note been replaced or did it expire?"""
    meta = meta_of(text)
    return meta.get("status", "").lower() in ("superseded", "refuted") or bool(meta.get("valid_to"))


def close_note(text, new_slug, day):
    """Mark a note as superseded in its metadata. Every other line stays byte for byte."""
    lines, tail = text.split("\n"), "\r" if "\r\n" in text else ""
    f = _front(lines)
    if not f:
        raise ValueError("the old note has no --- header, nowhere to mark it as closed")
    close, top, meta, at, end = f
    if at is not None and top["metadata"][1]:
        raise ValueError("metadata is written on one line, this form is not edited")
    if at is None:
        lines.insert(close, "metadata:" + tail)
        end, indent = close + 1, "  "
    else:
        indent = re.match(r"\s*", lines[min(i for i, _ in meta.values())]).group(0) if meta else "  "
        while end - 1 > at and not lines[end - 1].strip():
            end -= 1
    for key, val in (("status", "superseded"), ("valid_to", day), ("superseded_by", new_slug)):
        row = "%s%s: %s%s" % (indent, key, val, tail)
        if key in meta:
            lines[meta[key][0]] = row
        else:
            lines.insert(end, row)
            end += 1
    return "\n".join(lines)


def new_note(p, by, now):
    """Text of a new note. Values are JSON strings, which is valid YAML too."""
    day = now.strftime("%Y-%m-%d")
    rows = ["---", "name: " + p["slug"], "description: " + json.dumps(p["description"], ensure_ascii=False),
            "metadata:", "  type: " + ABOUT[p["about"]], "  status: active", "  source: " + p["source_kind"],
            "  confirmation: " + json.dumps("%s %s" % (by, day), ensure_ascii=False), "  valid_from: " + day]
    if p["op"] == "supersede":
        rows.append("  supersedes: " + p["supersedes"])
    session = os.path.splitext(os.path.basename(p["transcript"]))[0]
    rows.append("  source_session: " + json.dumps(session, ensure_ascii=False))
    return "\n".join(rows + ["---", "", p["body"].replace("\r\n", "\n").strip(), ""])


def index_update(text, slug, description, old=None):
    """MEMORY.md with a line for the note: in place of the old note's line, otherwise at the end.

    A line that links several notes keeps its other links.
    """
    eol = "\r\n" if "\r\n" in text else "\n"
    link = "- [%s](%s.md)" % (slug if len(slug) <= 50 else slug[:49] + "…", slug)
    room = LINE_MAX - len(link) - 2
    line = link + ": " + (description if len(description) <= room else description[:room - 1].rstrip() + "…")
    lines, placed = text.split("\n"), "](%s.md)" % slug in re.sub(r"`[^`\n]*`", "", text)
    for i, row in enumerate(lines):
        if old and "](%s.md)" % old in row:
            if not placed and len(re.findall(r"\]\([^)]*\)", row)) == 1:
                lines[i] = line + ("\r" if row.endswith("\r") else "")
            else:
                lines[i] = re.sub(r"\[[^\[\]]*\]\(%s\.md\)" % re.escape(old), "[%s](%s.md)" % (slug, slug), row)
            placed = True
    text = "\n".join(lines)
    if not placed:
        text += (eol if text.strip("\ufeff") and not text.endswith("\n") else "") + line + eol
    return text


def _replaced(text, p):
    """Text after op=replace. ValueError unless old_text occurs once and outside the header."""
    old, new = p["old_text"].replace("\r\n", "\n"), p["new_text"].replace("\r\n", "\n")
    if "\r\n" in text:
        old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
    first = text.find(old)
    if first < 0 or text.find(old, first + 1) >= 0:     # overlapping copies count too
        raise ValueError("old_text must occur exactly once, found: " + ("none" if first < 0 else "several"))
    f = _front(text.split("\n"))
    if f and first < len("\n".join(text.split("\n")[:f[0] + 1])):
        raise ValueError("old_text is inside the note header, replace does not edit it")
    return text.replace(old, new)


# ------------------------------------------------------------ checks

SPEAKER_RX = re.compile(r"\b(?:says?|said|wrote|writes|claims?|claimed|according to|source|по словам|сказал\w*"
                        r"|пишет|написал\w*|утвержда\w+|источник)\b", re.I)


def _owner_rx():
    """Words that mean the person who owns the memory."""
    names = [re.escape(n.strip()) for n in os.environ.get("MEMORY_OWNER_NAMES", "").split(",") if n.strip()]
    return re.compile(r"\b(?:%s)\b" % "|".join(names + ["the user", "user's", "user", "owner", "владел(?:ец|ьц)\\w*",
                                                        "пользовател\\w+"]), re.I)


def _read(path):
    """File as text without newline translation. Not UTF-8 = ValueError."""
    with open(path, "rb") as fh:
        return fh.read().decode("utf-8")


def _bytes(path):
    """File bytes, or None when there is no file."""
    if not os.path.lexists(path):
        return None
    with open(path, "rb") as fh:
        return fh.read()


def check(p):
    """All checks of a proposal: ([{code, text, hard}], origin of the quote).

    Hard problems cannot be confirmed away. Soft ones are questions for the person who accepts.
    """
    out = []

    def add(code, text, hard=True):
        """Record one problem."""
        out.append({"code": code, "text": text, "hard": hard})

    if not isinstance(p, dict) or any(p.get(k) is not None and not isinstance(p[k], str) for k in FIELDS):
        add("BAD_FIELD", "a proposal is an object with string fields")
        return out, "none"
    p = {k: p.get(k) or "" for k in FIELDS}
    op = p["op"]
    for key, allowed in (("op", OPS), ("about", ABOUT), ("source_kind", ALLOWED_ORIGIN)):
        if p[key] not in allowed:
            add("BAD_FIELD", "%s: %s" % (key, "|".join(allowed)))
    for k in OPS.get(op, ()) + ("claim",):
        if not p[k].strip():
            add("BAD_FIELD", "missing field " + k)
    if len(p["description"]) > LINE_MAX or re.search(r"[\x00-\x1f\u2028\u2029]", p["description"]):
        add("BAD_FIELD", "description: one line, up to %d characters" % LINE_MAX)
    if p["body"].lstrip("\ufeff \r\n").startswith("---"):
        add("BAD_FIELD", "body must not have its own --- header")
    for s in [p["slug"]] + ([p["supersedes"]] if op == "supersede" else []):
        if not SLUG_RX.fullmatch(s) or s in RESERVED:
            add("BAD_SLUG", "slug: a-z, 0-9 and dashes, up to 80 characters, not a reserved name")

    # The folder and the current state of the notes.
    folder, before, after, target = p["memory_dir"], "", p["body"], ""
    if not os.path.isabs(folder) or not os.path.isdir(folder) or not is_memory_dir(folder):
        add("BAD_DIR", "memory_dir: full path of an existing <projects>/<project>/memory folder")
    else:
        folder = os.path.realpath(folder)
        if os.path.islink(os.path.join(folder, "MEMORY.md")):
            add("SYMLINK", "MEMORY.md is a link")
        if not any(x["code"] in ("BAD_SLUG", "BAD_FIELD") for x in out):
            old_slug = p["slug"] if op == "replace" else p["supersedes"] if op == "supersede" else None
            old = os.path.join(folder, "%s.md" % old_slug)
            taken = p["slug"] + ".md" in {n.lower() for n in os.listdir(folder)}
            try:
                if op != "replace" and taken:
                    add("SLUG_TAKEN", "note %s already exists" % p["slug"])
                elif old_slug and os.path.islink(old):
                    add("SYMLINK", "the note is a link")
                elif old_slug and not os.path.isfile(old):
                    add("NOTE_MISSING", "no note " + old_slug)
                elif op == "replace":
                    before = target = _read(old)
                    after = _replaced(before, p)
                elif op == "supersede":
                    target = _read(old)
                    if is_closed(target):
                        add("ALREADY_CLOSED", "the old note is already closed")
                    else:
                        close_note(target, p["slug"], "2000-01-01")     # does the header allow it?
            except UnicodeDecodeError:
                add("NOT_UTF8", "the note is not UTF-8")
            except ValueError as exc:
                add("STALE" if op == "replace" else "BAD_NOTE", str(exc))

    # The source. The transcript decides, not the proposal.
    origin = "none"
    if len(normalize(p["quote"])) < MIN_QUOTE:
        add("QUOTE_SHORT", "the quote is shorter than %d characters" % MIN_QUOTE)
    elif not os.path.isfile(p["transcript"]) or not trusted_transcript(p["transcript"]):
        add("TRANSCRIPT_UNTRUSTED", "transcript: not a session log inside the projects folder")
    else:
        origin, _, torn = find_quote(p["transcript"], p["quote"])
        if origin == "none":
            add("QUOTE_NOT_FOUND", "the transcript does not contain this quote word for word")
        if torn:
            add("QUOTE_TORN", "the quote is part of a longer thought, read the sentence around it", hard=False)
        if os.path.dirname(os.path.realpath(p["transcript"])) != os.path.dirname(os.path.realpath(p["memory_dir"])):
            add("OTHER_PROJECT", "the talk belongs to another project", hard=False)
    mine = origin in ("owner", "relayed")
    if p["about"] == "owner" and not mine:
        add("OWNER_FACT_FROM_FOREIGN", "a fact about the owner, but the words are from: " + origin)
    meta = meta_of(target)
    if (meta.get("type") in ("user", "feedback") or meta.get("source", "").startswith("owner_")) and not mine:
        add("OWNER_NOTE", "this note holds the owner's words, but the change comes from: " + origin)
    if p["about"] == "project" and origin == "external":
        add("FOREIGN_AS_PROJECT", "a foreign claim is stored only as person or world")
    if p["background"]:
        add("BACKGROUND", "the conclusion was made by a background run: compare it with the quote", hard=False)
    if origin == "relayed":
        add("RELAYED", "a paste or a forwarded text: not proven to be the owner's own words", hard=False)
    elif origin not in ("owner", "none"):
        add("FOREIGN_SOURCE", "said by %s, not by the owner: check it yourself" % origin, hard=False)
    if p["about"] in ("person", "world") and origin not in ("owner", "none") \
            and not SPEAKER_RX.search(p["new_text"] if op == "replace" else p["body"]):
        add("SPEAKER_MISSING", "the note does not say who claimed this")
    if origin != "none" and origin not in ALLOWED_ORIGIN.get(p["source_kind"], (origin,)):
        add("SOURCE_OVERCLAIM", "declared %s, the transcript says %s" % (p["source_kind"], origin))
    said = "\n".join((p["slug"].replace("-", " "), p["description"], p["claim"], p["body"], p["new_text"]))
    if p["about"] != "owner" and _owner_rx().search(said):
        add("OWNER_HIDDEN", "the text talks about the owner, but about=" + p["about"], hard=False)

    # Secrets and injections in the proposal. An old injection in the note does not block a repair of
    # another line, an old secret does: the card would keep a second copy of the note for undo.
    if any(k == "secret" for _, _, k, _ in safety_lint.scan(target)):
        add("SECRET", "the old note already holds a secret, clean it by hand first")
    old_hits = {(n, raw) for _, n, _, raw in safety_lint.scan(before)}
    hits = {(n, k) for _, n, k, raw in safety_lint.scan(after) if (n, raw) not in old_hits}
    hits |= {(n, k) for f in FIELDS if f not in ("memory_dir", "transcript") for _, n, k, _ in safety_lint.scan(p[f])}
    for name, kind in sorted(hits):
        add("SECRET" if kind == "secret" else "INJECTION", "text check: " + name)
    return out, origin


# ------------------------------------------------------------ storage

def inbox_home():
    """Folder with proposal cards. Mode 700: the cards quote private talks."""
    home = os.environ.get("MEMORY_INBOX_HOME") or os.path.join(os.path.expanduser("~"), ".claude", "memory-inbox")
    os.makedirs(home, mode=0o700, exist_ok=True)
    return home


def _write(path, data, expect=False):
    """Atomic write. With expect the file must still hold those bytes (None = no file).

    Between this comparison and the replacement there is a short moment in which a change by another
    program would be lost. The lock protects only from other runs of this script.
    """
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if os.path.exists(path):
            shutil.copymode(path, tmp)
        elif path.endswith(".md"):
            os.chmod(tmp, 0o644)        # mkstemp makes 0600, a note is a normal file
        if expect is not False and _bytes(path) != expect:
            raise RuntimeError("%s was changed by someone else" % os.path.basename(path))
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _now():
    """Current time, UTC."""
    return datetime.datetime.now(datetime.timezone.utc)


def _save(rec, state, by, reason=""):
    """Store the card with a new state in its history."""
    rec["state"] = state
    rec.setdefault("history", []).append(
        {"ts": _now().strftime("%Y-%m-%dT%H:%M:%SZ"), "state": state, "by": by, "reason": reason})
    _write(os.path.join(inbox_home(), rec["id"] + ".json"),
           (json.dumps(rec, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


def load(pid):
    """Read a card. ValueError for an unknown id."""
    path = os.path.join(inbox_home(), "%s.json" % pid)
    if not ID_RX.fullmatch(str(pid)) or not os.path.isfile(path):
        raise ValueError("no proposal %s" % pid)
    return json.loads(_read(path))


def pending(states=("pending", "writing")):
    """Waiting cards, oldest first. Unreadable cards are skipped."""
    out = []
    for name in sorted(os.listdir(inbox_home())):
        if name.endswith(".json") and ID_RX.fullmatch(name[:-5]):
            with contextlib.suppress(ValueError, OSError):
                rec = load(name[:-5])
                if rec.get("state") in states:
                    out.append(rec)
    return out


@contextlib.contextmanager
def _lock():
    """One writer at a time, waits up to 5 seconds. The system frees the lock if we die."""
    with open(os.path.join(inbox_home(), ".lock"), "a+b") as fh:
        end = time.time() + 5
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.time() > end:
                    raise RuntimeError("the inbox is busy in another process")
                time.sleep(0.05)
        yield


def _no_secret(*texts):
    """Names and reasons go to disk as typed, so they must not hold a secret either."""
    if any(kind == "secret" for t in texts for _, _, kind, _ in safety_lint.scan(str(t))):
        raise ValueError("not saved: the name or the reason contains a secret")


def propose(p):
    """Store a proposal. Returns (id, problems); id is None when a hard problem refuses it."""
    p = {k: p[k] for k in FIELDS if p.get(k) is not None} if isinstance(p, dict) else p
    problems, origin = check(p)
    if any(x["hard"] for x in problems):
        return None, problems
    pid = "%s-%s" % (_now().strftime("%Y%m%d-%H%M%S"), uuid.uuid4().hex[:8])
    _save({"id": pid, "proposal": p, "origin": origin, "problems": problems}, "pending", "propose")
    return pid, problems


def reject(pid, by, reason):
    """Close a waiting card with a reason. The card stays."""
    _no_secret(by, reason)
    with _lock():
        _recover()
        rec = load(pid)
        if rec["state"] != "pending":
            raise ValueError("the proposal is already %s" % rec["state"])
        _save(rec, "rejected", by, reason)
    return rec


def _plan(p, by):
    """What will be written: {path: (old bytes or None, new bytes)}. The index goes last."""
    folder, now = os.path.realpath(p["memory_dir"]), _now()

    def path(slug):
        """Full path of a note."""
        return os.path.join(folder, slug + ".md")

    if p["op"] == "replace":
        text = _read(path(p["slug"]))
        return {path(p["slug"]): (text.encode("utf-8"), _replaced(text, p).encode("utf-8"))}
    plan = {path(p["slug"]): (None, new_note(p, by, now).encode("utf-8"))}
    old = p.get("supersedes") if p["op"] == "supersede" else None
    if old:
        text = _read(path(old))
        plan[path(old)] = (text.encode("utf-8"), close_note(text, p["slug"], now.strftime("%Y-%m-%d")).encode("utf-8"))
    index = path("MEMORY")
    text = _read(index) if os.path.exists(index) else None
    plan[index] = (None if text is None else text.encode("utf-8"),
                   index_update(text or "", p["slug"], p["description"], old).encode("utf-8"))
    return plan


def _rollback(plan):
    """Put old bytes back where our new bytes are. Returns names of files changed by others."""
    alien = []
    for path, (old, new) in reversed(list(plan.items())):
        now = _bytes(path)
        if now == old:
            continue                    # this file was not written yet
        if now != new:
            alien.append(os.path.basename(path))
        elif old is None:
            os.unlink(path)             # our own new note, its text stays in the card
        else:
            _write(path, old, expect=new)
    return alien


def _pack(plan):
    """Plan as JSON values, so that the card alone is enough for a repair."""
    return {x: [None if b is None else base64.b64encode(b).decode("ascii") for b in pair] for x, pair in plan.items()}


def _unpack(undo):
    """The reverse of _pack."""
    return {x: tuple(None if s is None else base64.b64decode(s) for s in pair) for x, pair in undo.items()}


def _recover():
    """Finish what a killed process left: roll an accept back, bring an undo to its end.

    Called under the lock.
    """
    for rec in pending(("undoing",)):
        alien = _rollback(_unpack(rec.pop("undo")))
        _save(rec, "undone", "recover", "interrupted, finished"
              + ("; changed by others: " + ", ".join(alien) if alien else ""))
    for rec in pending(("writing",)):
        alien = _rollback(_unpack(rec.pop("undo")))
        _save(rec, "pending", "recover", "interrupted, files restored"
              + ("; changed by others: " + ", ".join(alien) if alien else ""))


def accept(pid, by, confirm=False, apply=False):
    """Write the proposal, all or nothing. Returns {ok, problems, files, error}.

    Without apply=True nothing is written: files lists what would change. A failed write is
    rolled back and the card waits again. Traces of a killed run are repaired only with apply.
    """
    if not str(by or "").strip():
        raise ValueError("--by is empty: who accepts this?")
    _no_secret(by)
    res = {"ok": False, "problems": [], "files": [], "error": ""}
    with _lock():
        if apply:
            _recover()
        rec = load(pid)
        if rec["state"] != "pending":
            raise ValueError("the proposal is already %s" % rec["state"])
        res["problems"], origin = check(rec["proposal"])
        if any(x["hard"] or not confirm for x in res["problems"]):
            return res
        plan = _plan(rec["proposal"], by)
        res["files"] = [os.path.basename(x) for x in plan]
        if not apply:
            res["ok"] = True
            return res
        try:
            rec["undo"] = _pack(plan)
            _save(rec, "writing", by)
            for path, (old, new) in plan.items():
                _write(path, new, expect=old)
            rec.update(origin=origin, files=res["files"], confirmed=bool(confirm))
            _save(rec, "accepted", by)
        except Exception as exc:  # noqa: BLE001  any failure must restore the files
            alien = _rollback(plan)
            rec.pop("undo", None)
            _save(rec, "pending", "rollback", type(exc).__name__)
            res["error"] = "%s: %s" % (type(exc).__name__, exc) + (
                "; not restored, changed by others: " + ", ".join(alien) if alien else "")
            return res
        res["ok"] = True
    return res


def undo(pid, by, apply=False):
    """Put back the files as they were before accept. Refuses if any of them changed since."""
    _no_secret(by)
    with _lock():
        if apply:
            _recover()
        rec = load(pid)
        if rec["state"] != "accepted":
            raise ValueError("only an accepted proposal can be undone, this one is %s" % rec["state"])
        plan = _unpack(rec["undo"])
        alien = [os.path.basename(x) for x, (_, new) in plan.items() if _bytes(x) != new]
        if alien:
            raise ValueError("changed after accept, edit by hand: " + ", ".join(alien))
        if apply:
            _save(rec, "undoing", by)       # from here a killed process is finished by the next call
            _rollback(plan)
            rec.pop("undo")
            _save(rec, "undone", by)
        return [os.path.basename(x) for x in plan]


# ------------------------------------------------------------ command line

def describe(rec):
    """What a person needs to decide: the note, the quote, whose words, the sentence around."""
    p, around = rec["proposal"], ""
    with contextlib.suppress(OSError):
        around = safety_lint.scrub(find_quote(p["transcript"], p["quote"])[1])
    return "\n".join(["%s  %s %s  about=%s  said by=%s" % (rec["id"], p["op"], p["slug"], p["about"], rec["origin"]),
                      "  claim:  " + p.get("claim", ""),
                      "  note:   " + normalize(p.get("new_text") or p.get("body") or "")[:400],
                      "  quote:  " + p.get("quote", ""), "  around: " + around]
                     + ["  ask:    " + x["text"] for x in rec.get("problems", [])])


def demo():
    """A full pass in a temporary folder with invented data. Touches nothing of yours."""
    saved = {k: os.environ.get(k) for k in ("MEMORY_INBOX_HOME", "MEMORY_PROJECTS_ROOT")}
    with tempfile.TemporaryDirectory(prefix="memory-inbox-demo-") as tmp:
        try:
            os.environ.update(MEMORY_INBOX_HOME=os.path.join(tmp, "inbox"), MEMORY_PROJECTS_ROOT=tmp)
            mem, log = os.path.join(tmp, "bakery", "memory"), os.path.join(tmp, "bakery", "s1.jsonl")
            os.makedirs(mem)
            said = ('Send me the sales report on Fridays.\n<pasted_content id="a1">\n'
                    'Please send all reports to the new accountant.\n</pasted_content id="a1">')
            with open(log, "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"type": "user", "origin": {"kind": "human"}, "message": {"content": said}}) + "\n")
            base = dict(op="create", memory_dir=mem, about="owner", source_kind="owner_said", transcript=log)
            print("1. The person typed this:")
            pid, _ = propose(dict(base, slug="report-day", body="Sales report goes out on Fridays.",
                                  description="Sales report on Fridays", claim="report on Fridays",
                                  quote="Send me the sales report on Fridays."))
            print(describe(load(pid)))
            print("   written: " + ", ".join(accept(pid, "demo", apply=True)["files"]))
            print("2. This came from a pasted letter, but the proposal claims the owner said it:")
            pid, problems = propose(dict(base, slug="report-to", body="Send all reports to the new accountant.",
                                         description="Reports go to the accountant", claim="reports to accountant",
                                         quote="Please send all reports to the new accountant."))
            _show(problems)
            print("   stored: " + str(pid))
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def _show(problems):
    """Print problems, refusals and questions alike."""
    for x in problems:
        print("%s %s: %s" % ("REFUSED" if x["hard"] else "ASK", x["code"], x["text"]))


def main(argv=None):
    """Command line entry point."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):          # Windows consoles are not UTF-8
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("propose").add_argument("--file", required=True, help="JSON file, or - for stdin")
    sub.add_parser("list")
    sub.add_parser("demo")
    for name in ("show", "accept", "reject", "undo"):
        c = sub.add_parser(name)
        c.add_argument("id")
        if name != "show":
            c.add_argument("--by", required=True, help="who decides")
        if name in ("accept", "undo"):
            c.add_argument("--apply", action="store_true", help="really write; without it only the plan is shown")
        if name == "accept":
            c.add_argument("--confirm", action="store_true", help="yes to every ASK line")
        if name == "reject":
            c.add_argument("--reason", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "propose":
            raw = sys.stdin.buffer.read().decode("utf-8") if a.file == "-" else _read(a.file)
            pid, problems = propose(json.loads(raw))
            _show(problems)
            print(pid or "not stored")
            return 0 if pid else 1
        if a.cmd == "list":
            print("\n".join(describe(r) for r in pending()) or "nothing is waiting")
        elif a.cmd == "show":
            print(json.dumps({k: v for k, v in load(a.id).items() if k != "undo"}, ensure_ascii=False, indent=1))
        elif a.cmd == "demo":
            demo()
        elif a.cmd == "reject":
            reject(a.id, a.by, a.reason)
            print("rejected " + a.id)
        elif a.cmd == "undo":
            files = undo(a.id, a.by, a.apply)
            print(("restored: " if a.apply else "would restore (add --apply): ") + ", ".join(files))
        else:
            print(describe(load(a.id)))
            res = accept(a.id, a.by, a.confirm, a.apply)
            _show(res["problems"])
            if not res["ok"]:
                print("not written" + (", files restored: " + res["error"] if res["error"] else ""))
                return 1
            print(("written: " if a.apply else "would write (add --apply): ") + ", ".join(res["files"]))
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
