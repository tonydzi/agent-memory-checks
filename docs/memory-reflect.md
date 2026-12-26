# memory_reflect.py: a background reader that only proposes

## The pain

Useful facts are said in the middle of work: "not on Mondays, on Mondays we count the flour". Nobody stops to write them down. If an agent writes them by itself in the background, its guesses become facts and you find out months later.

## The command

```bash
python3 memory_reflect.py run --dry-run                      # the exact text that would be sent
MEMORY_REFLECT_ASK="claude -p" python3 memory_reflect.py run  # up to 2 sessions
python3 memory_reflect.py stats
```

By default it takes sessions that have been quiet for 3 to 72 hours. `--session FILE` takes one session now, `--max N` changes the number per run.

## Real output

The session is made by `python3 examples/make_project.py try/projects`. Instead of a model the example uses `examples/fake_model.py`, which returns one honest proposal and one that passes a pasted letter off as the owner's words.

```
$ export MEMORY_PROJECTS_ROOT=$PWD/try/projects MEMORY_INBOX_HOME=$PWD/try/inbox MEMORY_REFLECT_STATE=$PWD/try/state
$ MEMORY_REFLECT_ASK="python3 examples/fake_model.py" python3 memory_reflect.py run --session try/projects/bakery/s1.jsonl
s1.jsonl: proposed 1, refused ['SOURCE_OVERCLAIM']
$ python3 memory_inbox.py list
20261226-222854-be421360  create report-day  about=owner  said by=owner
  claim:  The report is sent on Fridays
  note:   The sales report goes out on Fridays, because the flour is counted on Mondays.
  quote:  Send me the sales report on Fridays.
  around: Send me the sales report on Fridays. Not on Mondays, on Mondays we count the flour.
  ask:    the quote is part of a longer thought, read the sentence around it
  ask:    the conclusion was made by a background run: compare it with the quote
```

## How it works

1. The log becomes a plain talk with roles: `[owner]`, `[relayed]`, `[assistant]`, `[external]`. Tool results are dropped.
2. `safety_lint.py` cuts known kinds of secrets. A talk over 60,000 characters loses its middle.
3. The prompt goes to your command on stdin. The answer must contain a JSON array. No array is a failure, not "no facts".
4. Each item goes through `memory_inbox.py propose`. The model cannot choose the folder or the transcript, and every quote is checked against the log.
5. The session is marked as done only after a usable answer. A failed one is tried up to 3 times.

## Limits

- The model command sees your talk. Secrets of an unknown shape are not cut. Look at `--dry-run` first.
- `claude -p` creates a session log of its own. Its messages are not marked as typed by a person, so they cannot become the owner's words, but the scan will visit that log too.
- How often a real model finds something useful was not measured.
- Only `create` proposals. It does not notice that a new fact replaces an old note.

## How to undo

Nothing is written to your notes. Reject the cards, or delete `~/.claude/memory-reflect` to forget which sessions were read.
