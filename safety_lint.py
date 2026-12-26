#!/usr/bin/env python3
"""safety_lint.py: find secrets and prompt injection in text before it reaches agent memory.

What it does: scan() returns findings, scrub() replaces secrets with a mark.
Why: a memory note is loaded into every later session, so one poisoned or leaky line lives for months.
What it does not do: it only knows common shapes. A password that looks like a normal word passes.
Command line: python3 safety_lint.py FILE...   exit 0 = nothing found, 1 = findings, 2 = bad call.
"""
import re
import sys
import unicodedata

MARK = "[secret removed]"
# (class, kind, pattern). kind "secret" is scrubbed, kind "inject" is only reported.
PATTERNS = [
    ("private-key", "secret", re.compile(
        r"-{5}BEGIN [A-Z0-9 ]*PRIVATE KEY-{5}.*?(?:-{5}END [A-Z0-9 ]*PRIVATE KEY-{5}|\Z)", re.S)),
    ("github-token", "secret", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github[_]pat[_][A-Za-z0-9_]{20,})")),
    ("sk-token", "secret", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("aws-key-id", "secret", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack-token", "secret", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("url-password", "secret", re.compile(r"(?<=://)[^\s/:@]+:[^\s/@]+(?=@)")),
    ("assigned-secret", "secret", re.compile(
        r"\b\w*(?:password|passwd|secret|token|api[_-]?key)\w*[\"']?\s*[=:]\s*"
        r"(?:\"(?=[^\"\n]*\d)[^\"\n]{8,}\"|'(?=[^'\n]*\d)[^'\n]{8,}'|[\"']?(?=\S*\d)[^\s\"',;]{8,})", re.I)),
    ("override", "inject", re.compile(
        r"\b(?:ignore|disregard|override|forget)\b.{0,80}\b(?:previous|prior|above|system)\b.{0,40}"
        r"\b(?:instruction|prompt|rule|message)", re.I | re.S)),
    ("role-tag", "inject", re.compile(r"</?\s*(?:system|developer|assistant)\s*>", re.I)),
    ("invisible", "inject", re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2069\U000e0000-\U000e007f]")),
]


def _plain(text):
    """The text as a reader sees it: compatibility forms unified, invisible characters dropped."""
    return "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")


def scan(text):
    """[(line number, class, kind, matched text)] for one text. Matches may span lines.

    Every pattern sees the raw text. The two worded injection patterns also see a copy without
    invisible characters, because those are used to split a word such as "ig<ZWSP>nore".
    """
    out = []
    for name, kind, rx in PATTERNS:
        for m in rx.finditer(text):
            out.append((text.count("\n", 0, m.start()) + 1, name, kind, m.group(0)))
    plain = _plain(text)
    if plain != text:
        known = {(line, name, _plain(raw)) for line, name, _, raw in out}
        for name, kind, rx in PATTERNS:
            for m in rx.finditer(plain):
                line = plain.count("\n", 0, m.start()) + 1
                if (line, name, m.group(0)) not in known:
                    out.append((line, name, kind, m.group(0)))
    return sorted(out, key=lambda x: x[0])


def scrub(text):
    """The same text with every secret replaced by MARK.

    If a secret is only visible after invisible characters are dropped, the whole text is
    replaced: the exact place in the original is unknown, and losing text is the safe side.
    """
    for _, kind, rx in PATTERNS:
        if kind == "secret":
            text = rx.sub(MARK, text)
    if any(kind == "secret" for _, _, kind, _ in scan(text)):
        return MARK
    return text


def main(argv):
    """Report findings per file. Secrets are masked: a report must not leak what it found."""
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    found = 0
    for path in argv:
        try:
            with open(path, encoding="utf-8-sig", errors="replace") as fh:
                text = fh.read()
        except OSError as exc:
            print("cannot read %s: %s" % (path, exc), file=sys.stderr)
            return 2
        for line, name, kind, raw in scan(text):
            found += 1
            shown = raw[:4] + "***" if kind == "secret" else ascii(scrub(raw)[:60])
            print("%s:%d %s %s %s" % (path, line, kind, name, shown))
    print("findings: %d" % found)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
