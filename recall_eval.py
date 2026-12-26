#!/usr/bin/env python3
"""recall_eval.py: an exam for your note search, made from your own notes. No model, no network.

Idea: take a sentence with a checkable detail (a date, a version, an amount), hide the detail and
ask the search for the rest. The right answer is known, because it is written in the note. So a
miss is a defect of the index or of the search, not an opinion.

  python3 recall_eval.py build --notes DIR --gold gold.jsonl [--n 30]
  python3 recall_eval.py run   --notes DIR --gold gold.jsonl [--search-cmd CMD] [--k 10]
                               [--n 20] [--log runs.jsonl] [--min-hit 80] [--verbose]

build only ADDS questions, so a set grows with the notes and old results stay comparable.

--search-cmd is your search. It gets the question as the last argument and prints a JSON array of
hits, best first: [{"path": "notes/a.md", "snippet": "text", "rank": 1}]. rank is optional.
Without it a small built-in keyword search is used, as a baseline to beat.

Two numbers: "note found" = the right note is in the top K. "fact shown" = the hidden detail is
visible in a returned snippet of that note. An agent that sees only snippets needs the second one.

Why a question failed:
  missing-file   the note is gone               not-retrieved  the note is not in the top K
  note-changed   the note no longer has the     fact-not-shown the note came back, the detail did
                 detail, rebuild the question                  not: snippets are cut too short
  other-note     only another note showed it    search-error   the search command failed

What it does not do: it does not test paraphrase or reasoning, the questions reuse the words of
the note. A high score here is necessary, not sufficient.
Exit 0 = done, 1 = a search error or a score below --min-hit, 2 = bad call.
"""
import argparse
import datetime
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import unicodedata

# Details that can be checked literally, most specific first.
ATOMS = [
    ("date", re.compile(r"\b(?:19|20)\d\d-\d\d-\d\d\b")),
    ("date", re.compile(r"\b\d{1,2}\.\d{1,2}\.(?:19|20)\d\d\b")),
    ("version", re.compile(r"\bv?\d+\.\d+\.\d+\b")),
    ("money", re.compile(r"[$€£]\s?\d[\d ,.]*\d\b|\b\d[\d ,.]*\s?(?:USD|EUR|GBP)\b")),
    ("percent", re.compile(r"\b\d+(?:[.,]\d+)?\s?%")),
    ("size", re.compile(r"\b\d+(?:[.,]\d+)?\s?(?:KB|MB|GB|TB|ms|km|kg)\b")),
    ("number", re.compile(r"\b\d{3,}\b")),
]
WORD = re.compile(r"[^\W\d_][\w-]{2,}")
STOP = set("the and for that with this from are was were has have not but you our its they will can all one which when "
           "into then than это как что для или при если уже они его все было был была чтобы".split())
BLANK = "___"


def norm(text):
    """One form for comparing: NFKC, lower case, single spaces."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def has_atom(atom, text):
    """Is the detail in the text as a whole token? "431" inside "18431" or "431.5" is not it."""
    a = re.escape(norm(atom))
    return re.search(r"(?<![\w])(?<!\d[.,])%s(?![\w])(?![.,]\d)" % a, norm(text)) is not None


def notes_in(folder):
    """{relative path with forward slashes: text} for every .md file, hidden folders skipped."""
    out = {}
    for base, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(files):
            if name.lower().endswith(".md"):
                path = os.path.join(base, name)
                try:
                    with open(path, encoding="utf-8-sig", errors="replace") as fh:
                        rel = os.path.relpath(path, folder).replace(os.sep, "/")
                        out[unicodedata.normalize("NFC", rel)] = fh.read()
                except OSError as exc:
                    print("skipped %s: %s" % (name, exc), file=sys.stderr)
    return out


def body_of(text):
    """The note without its --- header and code blocks."""
    text = re.sub(r"\A---\r?\n.*?\r?\n---\s*(?:\r?\n|\Z)", "", text, flags=re.S)
    return re.sub(r"```.*?(?:```|\Z)", " ", text, flags=re.S)


def words(text):
    """Content words of a text, lower case."""
    return [w for w in WORD.findall(norm(text)) if w not in STOP]


def question_of(sentence):
    """(question, detail, kind) or None. Every copy of the detail is hidden."""
    for kind, rx in ATOMS:
        # "431" inside "431.5" matches the expression, but it is not a whole detail.
        atom = next((m.group(0).strip() for m in rx.finditer(sentence) if has_atom(m.group(0), sentence)), None)
        if atom:
            q = " ".join(sentence.replace(atom, BLANK).split()).strip("-*#>| ")
            if not has_atom(atom, q) and len(set(words(q))) >= 5:
                return q[:300], atom, kind
    return None


def build(notes, gold, limit):
    """New questions, at most one per note and at most `limit`.

    A question must point at one note: no other note may contain all of its content words. Without
    this check a template sentence repeated in twenty notes would count as twenty search failures.
    """
    have = {g["path"] for g in gold}
    where = {}
    for p, t in notes.items():
        for w in set(words(t)):
            where.setdefault(w, set()).add(p)
    out = []
    # A stable shuffle: the same notes give the same exam on every machine.
    for path in sorted(notes, key=lambda p: hashlib.sha256(p.encode("utf-8")).hexdigest()):
        if len(out) >= limit:
            break
        if path in have:
            continue
        for sent in re.split(r"(?<=[.!?…])\s+|\n+", body_of(notes[path])):
            made = question_of(sent) if 40 <= len(sent) <= 400 else None
            if not made:
                continue
            q, atom, kind = made
            if set.intersection(*(where.get(w, set()) for w in set(words(q)))) - {path}:
                continue
            out.append({"id": hashlib.sha256((path + "\n" + atom + "\n" + q).encode("utf-8")).hexdigest()[:12],
                        "path": path, "question": q, "atom": atom, "kind": kind})
            break
    return out


def keyword_search(notes):
    """Built-in baseline: BM25 over whole notes, snippet = the best line. Returns a function."""
    bags = {}
    for p, t in notes.items():
        bag = {}
        for w in words(t):
            bag[w] = bag.get(w, 0) + 1
        bags[p] = bag
    size = {p: sum(b.values()) for p, b in bags.items()}
    mean = sum(size.values()) / max(1, len(size)) or 1
    df = {}
    for b in bags.values():
        for w in b:
            df[w] = df.get(w, 0) + 1

    def search(question, k):
        """Top k notes for one question."""
        ask, scores = set(words(question)), {}
        for p, b in bags.items():
            s = sum(math.log(1 + (len(bags) - df[w] + .5) / (df[w] + .5)) * b[w] * 2.2
                    / (b[w] + 1.2 * (.25 + .75 * size[p] / mean)) for w in ask if w in b)
            if s > 0:
                scores[p] = s
        top = sorted(scores, key=lambda p: (-scores[p], p))[:k]
        return [{"path": p, "rank": i + 1, "snippet": max(notes[p].splitlines(), key=lambda ln: len(ask & set(words(ln))))}
                for i, p in enumerate(top)]
    return search


def split_command(cmd, windows=os.name == "nt"):
    """A command line as a list. ValueError when it is empty or has an open quote.

    On Windows backslashes are ordinary characters, and claude means claude.cmd too.
    """
    if windows:
        if cmd.count('"') % 2:
            raise ValueError("an open quote in the command")
        argv = [w.replace('"', "") for w in re.findall(r'(?:[^\s"]|"[^"]*")+', cmd)]
    else:
        argv = shlex.split(cmd)
    if not argv:
        raise ValueError("the command is empty")
    return [shutil.which(argv[0]) or argv[0]] + argv[1:]


def command_search(cmd, timeout):
    """Wrap the user's search command. RuntimeError when it fails: a failure is not an empty result."""
    argv = split_command(cmd)

    def search(question, k):
        """Run the command once. k is applied later, by rank."""
        try:
            r = subprocess.run(argv + [question], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
            hits = json.loads(r.stdout.decode("utf-8")) if r.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            raise RuntimeError("search command: %s" % type(exc).__name__)
        if hits is None:
            raise RuntimeError("search command: exit code %d" % r.returncode)
        if not isinstance(hits, list) or not all(isinstance(h, dict) and isinstance(h.get("path"), str) for h in hits):
            raise RuntimeError("search command: expected a JSON array of objects with path")
        return hits
    return search


def note_of(hit_path, notes, folder):
    """Which note does a hit mean? None for a file outside the notes folder.

    A relative path may start at a parent folder. The longest known ending wins, so "archive/a.md"
    is never taken for "a.md" when both exist. Letter case is ignored on Windows.
    """
    if os.path.isabs(hit_path):
        try:
            hit_path = os.path.relpath(os.path.realpath(hit_path), os.path.realpath(folder))
        except ValueError:              # another drive on Windows
            return None
        if hit_path.split(os.sep)[0] == os.pardir:
            return None
    known = {os.path.normcase(p): p for p in notes}
    parts = unicodedata.normalize("NFC", hit_path).replace("\\", "/").split("/")
    ends = (os.path.normcase("/".join(parts[i:])) for i in range(len(parts)))
    return next((known[e] for e in ends if e in known), None)


def score(item, notes, hits, k, folder):
    """One question: {found, shown, rank, why}."""
    ranked = []
    for i, h in enumerate(hits, 1):
        rank = h.get("rank")
        ranked.append((rank if isinstance(rank, int) and not isinstance(rank, bool) and rank > 0 else i,
                       dict(h, note=note_of(h["path"], notes, folder))))
    ranked = sorted((x for x in ranked if x[0] <= k), key=lambda x: x[0])
    right = [r for r, h in ranked if h["note"] == item["path"]]
    shows = [h for _, h in ranked if has_atom(item["atom"], str(h.get("snippet") or ""))]
    shown = any(h["note"] == item["path"] for h in shows)
    text = notes.get(item["path"])
    if text is None:
        why = "missing-file"
    elif not has_atom(item["atom"], text):
        why = "note-changed"
    elif right:
        why = "" if shown else "fact-not-shown"
    else:
        why = "other-note" if shows else "not-retrieved"
    # A question about a note that no longer holds the answer says nothing about the search.
    valid = why not in ("missing-file", "note-changed")
    return {"found": valid and bool(right), "shown": valid and shown, "rank": right[0] if right else None, "why": why}


def load_jsonl(path):
    """Questions from a file. A broken line is an error: a silently shorter exam looks better."""
    out = []
    with open(path, encoding="utf-8-sig") as fh:
        for i, line in enumerate(fh, 1):
            if line.strip():
                g = json.loads(line)
                if not isinstance(g, dict) or not all(isinstance(g.get(k), str) and g[k] for k in ("id", "path", "question", "atom")):
                    raise ValueError("line %d is not a question" % i)
                out.append(g)
    return out


def main(argv=None):
    """Command line entry point."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("build", "run"):
        c = sub.add_parser(name)
        c.add_argument("--notes", required=True, help="folder with .md files")
        c.add_argument("--gold", required=True, help="file with the questions (quotes your notes)")
        c.add_argument("--n", type=int, default=30 if name == "build" else 0)
    c.add_argument("--search-cmd")
    c.add_argument("--timeout", type=int, default=60, help="seconds per question")
    c.add_argument("--k", type=int, default=10)
    c.add_argument("--log", help="append one line per run, without note text")
    c.add_argument("--min-hit", type=float, help="exit 1 when 'note found' is below this percent")
    c.add_argument("--verbose", action="store_true", help="print failed questions (quotes your notes)")
    a = ap.parse_args(argv)
    if not os.path.isdir(a.notes):
        ap.error("no such folder: " + a.notes)
    if a.n < 0 or a.cmd == "run" and a.k < 1:
        ap.error("--n must not be negative and --k must be at least 1")
    try:
        gold = load_jsonl(a.gold) if a.cmd == "run" or os.path.exists(a.gold) else []
    except (OSError, ValueError) as exc:
        ap.error("cannot read --gold: %s" % exc)
    notes = notes_in(a.notes)
    if a.cmd == "build":
        new = build(notes, gold, a.n)
        with open(a.gold, "a+b") as fh:         # a last line without its end must not be glued to ours
            fh.seek(0, os.SEEK_END)
            if fh.tell():
                fh.seek(-1, os.SEEK_END)
                fh.write(b"" if fh.read(1) == b"\n" else b"\n")
        with open(a.gold, "a", encoding="utf-8", newline="\n") as fh:
            fh.writelines(json.dumps(g, ensure_ascii=False) + "\n" for g in new)
        print("notes: %d  questions added: %d  total: %d" % (len(notes), len(new), len(gold) + len(new)))
        return 0
    if not gold:
        ap.error("the exam has no questions, run build first")
    # --n takes a different slice every day, so a short nightly run still covers the whole set.
    if a.n and a.n < len(gold):
        start = datetime.date.today().toordinal() * a.n % len(gold)
        gold = (gold + gold)[start:start + a.n]
    if a.log and os.path.exists(a.log) and os.path.samefile(a.log, a.gold):
        ap.error("--log and --gold are the same file")
    try:
        search = keyword_search(notes) if a.search_cmd is None else command_search(a.search_cmd, a.timeout)
    except ValueError as exc:
        ap.error("--search-cmd: %s" % exc)
    why, found, shown, asked, errors = {}, 0, 0, 0, 0
    for g in gold:
        try:
            r = score(g, notes, search(g["question"], a.k), a.k, a.notes)
        except RuntimeError as exc:
            errors += 1
            r = {"found": False, "shown": False, "rank": None, "why": "search-error"}
            print("%s: %s" % (g["id"], exc), file=sys.stderr)
        if r["why"]:
            why[r["why"]] = why.get(r["why"], 0) + 1
            if a.verbose:
                print("%-15s %s | %s | %s" % (r["why"], g["path"], g["question"][:90], g["atom"]))
        if r["why"] in ("missing-file", "note-changed"):
            continue
        asked, found, shown = asked + 1, found + r["found"], shown + r["shown"]
    pct = 100.0 * found / asked if asked else 0.0
    print("questions: %d  usable: %d  note found in top %d: %d (%.1f%%)  fact shown: %d (%.1f%%)"
          % (len(gold), asked, a.k, found, pct, shown, 100.0 * shown / asked if asked else 0.0))
    print("failures: " + (", ".join("%s %d" % x for x in sorted(why.items())) or "none"))
    if a.log:
        with open(a.log, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({"ts": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                 "search": "command" if a.search_cmd else "built-in", "k": a.k, "asked": asked,
                                 "found": found, "shown": shown, "failures": why}, sort_keys=True) + "\n")
    if not asked:
        print("no usable question: rebuild the exam", file=sys.stderr)
    return 1 if errors or not asked or a.min_hit is not None and pct < a.min_hit else 0


if __name__ == "__main__":
    sys.exit(main())
