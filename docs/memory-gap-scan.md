# memory_gap_scan.py: when did the agent forget

## The pain

"Is the agent's memory good?" is hard to answer. But each time memory fails you write something like "we already discussed this". Those messages are in your logs, with a date and a session id.

## The command

```bash
python3 memory_gap_scan.py                                 # counts and the 10 latest cases
python3 memory_gap_scan.py --only-denials --show 30        # only where the agent denied knowing
python3 memory_gap_scan.py --out gaps.jsonl                # full text for reading
python3 memory_gap_scan.py --phrases my.json               # add your own expressions
```

`my.json`: `{"reproach": ["\\bas I said\\b"], "denial": [], "recalled": []}`. English and Russian phrases are built in.

## Real output

A session made by `examples/make_project.py`:

```
$ python3 memory_gap_scan.py --root try/projects
transcripts: 1  unreadable: 0  reminders: 2  agent denied knowing: 1
2026-03-04T10:00:00Z  DENIED    We already discussed the oven, at what temperature do we bake rye?
2026-03-05T10:00:00Z  recalled  You forgot the report day again.
```

## How it works

It reads `~/.claude/projects/*/*.jsonl`, takes messages of a person, looks for a reproach, then reads the agent's reply up to the next human message. `DENIED`: the reply says that nothing was found. `recalled`: the reply refers to the earlier talk. `unclear`: neither.

## Limits

- It matches phrases, not meaning. Read the cases before you count them as failures: "do you remember the film" is a match too.
- A reply is cut at 700 characters, so a late "found it" is missed.
- Only reproaches in English and Russian are built in.
- It sees the failures you complained about, not the ones you did not notice.

## How to undo

It writes nothing except the file named in `--out`. That file contains private text.
