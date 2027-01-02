# session_census.py: how many sessions ended without a summary

## The pain

An agent works for two hours, the window is closed, nobody writes down what was decided. The transcript is still on disk, but no search will open a 5 MB log. A week later the same question is worked out again. You cannot fix this before you can count it, and a count that shows 0 when the folder was simply not found is worse than no count.

## The command

```bash
python3 session_census.py --sessions ~/agent/sessions --summaries ~/notes/session-summaries
python3 session_census.py --sessions A --sessions B --summaries S --windows 1,7 --out census.json
```

`--sessions` is a folder with `<id>.jsonl` transcripts (it may repeat). `--summaries` is the folder where summaries of finished sessions are kept. A session counts as summarized when a file there has the session id in its name or in its first 2 KB.

Other switches: `--min-bytes` (default 20000, smaller transcripts are not worth a summary), `--stale-after` (default 3600 seconds of silence before a session can be lost), `--top` (how many lost sessions to list, default 10).

## Real output

Five invented sessions, one summary.

```
$ python3 session_census.py --sessions sessions --summaries summaries --windows 1,7
CENSUS window=7d total=5 lost=2 blind=0
{
 "v": 1,
 "now": "2027-01-15T08:00:00Z",
 "min_bytes": 20000,
 "stale_after_s": 3600,
 "windows": {
  "1": {"total": 2, "small": 0, "summarized": 0, "live": 1, "lost": 1},
  "7": {"total": 5, "small": 1, "summarized": 1, "live": 1, "lost": 2},
  "all": {"total": 5, "small": 1, "summarized": 1, "live": 1, "lost": 2}
 },
 "lost_top": [
  {"id": "a1f3", "path": "sessions/shop/a1f3.jsonl", "bytes": 84000, "age_h": 2.0},
  {"id": "e5f7", "path": "sessions/shop/e5f7.jsonl", "bytes": 64000, "age_h": 83.3}
 ],
 "blind": []
}
```

(The inner objects are folded to one line here; the script prints one key per line.)

The same sessions when the summaries folder is not there:

```
$ python3 session_census.py --sessions sessions --summaries nowhere --windows 7 --out census.json
CENSUS window=7d total=5 lost=null blind=1 -> census.json
$ echo $?
1
```

`lost` is `null`, not 0 and not 4: without the summaries nobody can tell a lost session from a summarized one.

## How it works

1. It walks the session folders and takes the name, size and modification time of every `*.jsonl`. Folders named `subagents` are skipped. The transcripts are never opened.
2. It reads the names and the first 2 KB of every file in the summaries folder.
3. Each session gets one class, checked in this order: `small`, `summarized`, `live`, `lost`.
4. A session is in the window of N days when it changed at most N times 86400 seconds ago. `all` has no limit.
5. The biggest lost sessions are listed first: that is where the most work is buried.

## Limits

- The modification time is the only clock. A sync tool or a backup that touches files makes old sessions look live.
- The id is looked up as plain text. A transcript named `a.jsonl` matches every summary that has the letter "a". Real ids are long, so this matters only for hand-made names.
- A summary counts when it names the session. Whether it is any good is not judged.
- A session whose transcript was deleted does not exist for this script.
- A transcript with a time more than 5 minutes in the future is not classified; the number of such files is in `blind`.
- Exit code 1 whenever `blind` is not empty: a missing or closed folder, a file that could not be read, a broken time. The numbers are then too small, and `blind` says what was not seen.
- The same file reached through two folders or a link is counted once. A file named just `.jsonl` is not a session.

## How to undo

The script changes nothing except the file named in `--out`. Delete that file.
