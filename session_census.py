#!/usr/bin/env python3
"""session_census.py: how many agent sessions ended without a summary.

An agent session that goes quiet without a written summary is knowledge that the next
session cannot find. This script counts such sessions. It reads only file names, sizes
and modification times of the transcripts, and the names and first bytes of the summaries.
It never reads what was said.

Each transcript (<id>.jsonl) gets exactly one class, checked in this order:
  small       smaller than --min-bytes: too short to be worth a summary
  summarized  a file in --summaries names the session id in its name or in its first 2 KB
  live        changed less than --stale-after seconds ago: still being worked on
  lost        everything else: quiet and without a summary

Rules that keep the numbers honest:
  * "No data" is never written as 0. A folder that is missing or cannot be listed gives
    null and a line in "blind".
  * Whatever could not be looked at (a folder, a file, a broken time) is named in "blind",
    and any line in "blind" makes the exit code 1: the numbers are then too small.
  * A transcript with a time in the future (more than 5 minutes ahead) is not classified.
    Up to 5 minutes ahead is a clock that runs a little fast and counts as changed now.
  * A session belongs to the window of N days when now - changed <= N * 86400.
  * The same file reached through two folders or a link is counted once.

What it does not do: it does not write summaries, does not delete or move anything, does
not judge whether a summary is good, and does not know a session whose transcript is gone.
The modification time is the only clock: a sync tool that touches files makes them younger.
The id is looked up as plain text, so a very short file name can match by accident.

Exit 0 = everything was counted, 1 = not counted or counted in part ("blind" is not empty,
or the report could not be written), 2 = bad call.
Python 3.9+, standard library only, macOS, Linux and Windows.
"""
import argparse
import datetime
import json
import os
import sys

FUTURE_S = 300      # a clock may be a little ahead; more than this is a broken time
HEAD_BYTES = 2048   # how much of a summary is read to find the session id


def transcripts(folders, blind):
    """[(id, path, bytes, changed)] of every *.jsonl under the folders, or None when none can be read.

    Folders named "subagents" are skipped: those files belong to a parent session.
    """
    found, readable, seen = [], 0, set()
    for folder in folders:
        if not os.path.isdir(folder):
            blind.append("sessions: no folder %s" % folder)
            continue
        failed = []
        for base, dirs, files in os.walk(folder, onerror=failed.append):    # os.walk hides errors without this
            dirs[:] = sorted(d for d in dirs if d.lower() != "subagents")
            for name in sorted(files):
                if not name.endswith(".jsonl") or name == ".jsonl":         # a file without an id is not a session
                    continue
                path = os.path.join(base, name)
                try:
                    st, real = os.stat(path), os.path.realpath(path)
                except OSError as exc:
                    blind.append("sessions: cannot stat %s (%s)" % (path, type(exc).__name__))
                    continue
                if real not in seen:
                    seen.add(real)
                    found.append((name[:-len(".jsonl")], path, st.st_size, st.st_mtime))
        for exc in failed:
            blind.append("sessions: cannot list %s (%s)" % (getattr(exc, "filename", folder), type(exc).__name__))
        if not any(getattr(exc, "filename", None) == folder for exc in failed):
            readable += 1
    return found if readable else None


def summary_text(folder, blind):
    """Names and first bytes of every file under the summaries folder as one text, or None."""
    if not folder or not os.path.isdir(folder):
        blind.append("summaries: no folder %s" % folder)
        return None
    parts, failed = [], []
    for base, dirs, files in os.walk(folder, onerror=failed.append):
        dirs.sort()
        for name in sorted(files):
            parts.append(name)
            try:
                with open(os.path.join(base, name), "rb") as fh:
                    parts.append(fh.read(HEAD_BYTES).decode("utf-8", "replace"))
            except OSError as exc:
                blind.append("summaries: cannot read %s (%s)" % (name, type(exc).__name__))
    for exc in failed:
        blind.append("summaries: cannot list %s (%s)" % (getattr(exc, "filename", folder), type(exc).__name__))
    if any(getattr(exc, "filename", None) == folder for exc in failed):
        return None             # the folder itself is closed: nothing was seen, so nothing can be said
    return "\n".join(parts)


def classify(size, changed, session_id, now, summaries, min_bytes, stale_after):
    """One class for one transcript. summaries=None means the summaries could not be read."""
    if size < min_bytes:
        return "small"
    if summaries is None:
        return "unknown"        # without the summaries nobody can tell summarized from lost
    if session_id in summaries:
        return "summarized"
    return "live" if now - changed < stale_after else "lost"


def census(sessions, summaries, now, min_bytes=20000, stale_after=3600, windows=(1, 7, 30), top=10):
    """The whole report as a dict. Numbers that were not measured are None, never 0."""
    blind = []
    rows = transcripts(sessions, blind)
    text = summary_text(summaries, blind)
    report = {"v": 1, "now": datetime.datetime.fromtimestamp(now, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "min_bytes": min_bytes, "stale_after_s": stale_after, "windows": None, "lost_top": None, "blind": blind}
    if rows is None:
        return report
    names = [str(w) for w in windows] + ["all"]
    classes = ("small", "summarized", "live", "lost", "unknown")
    out = {w: dict({"total": 0}, **{c: 0 for c in classes}) for w in names}
    lost, future = [], 0
    for session_id, path, size, changed in rows:
        age = now - changed
        if age < -FUTURE_S:
            future += 1
            continue
        kind = classify(size, changed, session_id, now, text, min_bytes, stale_after)
        for w in names:
            if w == "all" or age <= int(w) * 86400:
                out[w]["total"] += 1
                out[w][kind] += 1
        if kind == "lost":
            lost.append({"id": session_id, "path": path, "bytes": size, "age_h": round(max(age, 0) / 3600, 1)})
    if future:
        blind.append("sessions: %d with a time in the future, not counted" % future)
    if text is None:
        for w in names:         # the two classes cannot be told apart, so neither is a number
            out[w]["summarized"] = out[w]["lost"] = None
    else:
        for w in names:
            del out[w]["unknown"]
        report["lost_top"] = sorted(lost, key=lambda r: (-r["bytes"], r["id"]))[:top]
    report["windows"] = out
    return report


def _write(path, text):
    """Replace the file in one step, so a reader never sees half a report."""
    tmp = "%s.tmp-%d" % (path, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _days(text):
    """'1,7,30' -> (1, 7, 30); anything else is a bad call."""
    days = tuple(int(x) for x in text.split(","))
    if not days or any(d <= 0 for d in days) or len(set(days)) != len(days):
        raise ValueError("windows must be different positive numbers of days")
    return days


def main(argv=None):
    ap = argparse.ArgumentParser(description="Count agent sessions that ended without a summary.")
    ap.add_argument("--sessions", action="append", required=True, help="folder with <id>.jsonl transcripts, may repeat")
    ap.add_argument("--summaries", required=True, help="folder with the summaries of finished sessions")
    ap.add_argument("--min-bytes", type=int, default=20000, help="smaller transcripts are 'small' (default 20000)")
    ap.add_argument("--stale-after", type=int, default=3600, help="seconds of silence before a session can be lost (default 3600)")
    ap.add_argument("--windows", default="1,7,30", help="windows in days (default 1,7,30)")
    ap.add_argument("--top", type=int, default=10, help="how many lost sessions to list, biggest first (default 10)")
    ap.add_argument("--out", help="write the JSON report to this file; without it the report goes to stdout")
    ap.add_argument("--now", type=float, help="seconds since 1970 to use as now (for tests and reruns)")
    a = ap.parse_args(argv)
    try:
        windows = _days(a.windows)
        if a.min_bytes < 0 or a.stale_after < 0 or a.top < 0 or (a.now is not None and a.now < 0):
            raise ValueError("--min-bytes, --stale-after, --top and --now cannot be negative")
    except ValueError as exc:
        ap.error(str(exc))
    now = a.now if a.now is not None else datetime.datetime.now(datetime.timezone.utc).timestamp()
    report = census(a.sessions, a.summaries, now, a.min_bytes, a.stale_after, windows, a.top)
    text = json.dumps(report, indent=1, ensure_ascii=False) + "\n"
    if a.out:
        try:
            _write(a.out, text)
        except OSError as exc:
            print("cannot write %s: %s" % (a.out, exc), file=sys.stderr)
            return 1
    else:
        sys.stdout.write(text)
    wide = report["windows"][str(max(windows))] if report["windows"] else None
    line = "CENSUS window=%dd total=%s lost=%s blind=%d" % (
        max(windows), wide["total"] if wide else "null", "null" if not wide or wide["lost"] is None else wide["lost"],
        len(report["blind"]))
    print(line + (" -> %s" % a.out if a.out else ""), file=sys.stderr if not a.out else sys.stdout)
    return 0 if wide and wide["lost"] is not None and not report["blind"] else 1


if __name__ == "__main__":
    sys.exit(main())
