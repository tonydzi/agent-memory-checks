# memory_inbox.py: who really said it

## The pain

You paste a letter into the chat. A week later the agent's memory says "the user wants all invoices sent to the new address". You never said that, the letter did. The note is loaded into every session, so the mistake repeats until somebody finds it. With a hostile letter it is no longer a mistake but an attack.

## The command

```bash
python3 memory_inbox.py demo                                  # try it, touches nothing of yours
python3 memory_inbox.py propose --file proposal.json          # check and store
python3 memory_inbox.py list
python3 memory_inbox.py accept ID --by Alex                   # show the plan
python3 memory_inbox.py accept ID --by Alex --confirm --apply # write
python3 memory_inbox.py reject ID --by Alex --reason "outdated"
python3 memory_inbox.py undo ID --by Alex --apply
```

A proposal is a JSON object:

```json
{"op": "create", "memory_dir": "/full/path/projects/bakery/memory", "about": "owner",
 "source_kind": "owner_said", "slug": "report-day", "description": "Report on Fridays",
 "body": "Sales report goes out on Fridays.", "claim": "report on Fridays",
 "quote": "Send me the sales report on Fridays.", "transcript": "/full/path/projects/bakery/s1.jsonl"}
```

`op` is `create`, `replace` (with `old_text` and `new_text`) or `supersede` (with `supersedes`: the slug of the note that is no longer true). `about` is `owner`, `project`, `person` or `world`. `source_kind` is `owner_said`, `owner_relayed`, `measured`, `external` or `inferred`.

## Real output

`python3 memory_inbox.py demo`, invented data:

```
1. The person typed this:
20261226-222855-9c0f7983  create report-day  about=owner  said by=owner
  claim:  report on Fridays
  note:   Sales report goes out on Fridays.
  quote:  Send me the sales report on Fridays.
  around: Send me the sales report on Fridays.
   written: report-day.md, MEMORY.md
2. This came from a pasted letter, but the proposal claims the owner said it:
ASK RELAYED: a paste or a forwarded text: not proven to be the owner's own words
REFUSED SOURCE_OVERCLAIM: declared owner_said, the transcript says relayed
   stored: None
```

## How it works

1. The proposal must carry a word-for-word quote and the session log it came from. The log must be inside your projects folder.
2. The script reads the log and cuts every human message into parts: typed, pasted, inserted by programs, quoted, forwarded. The first place where the quote appears decides who said it.
3. The declared source is compared with the real one. A stronger claim than the evidence is refused. A fact about the owner needs the owner's words.
4. Uncertain cases are questions (`ASK`), not refusals: a torn sentence, a paste, a conclusion of a background run. `accept` stops on them until you add `--confirm`.
5. `accept` stores the old bytes of every file in the card, then writes the note and its line in `MEMORY.md`. If a write fails or the process is killed, the next call restores the files.
6. `supersede` does not delete the old note. It marks it with `status: superseded`, `valid_to` and a link to the new one.

## Limits

- It checks who said the quote. It does not check that the claim follows from the quote. You do that.
- Text copied by hand without any mark, from another window, looks typed.
- The rule for a human message (`origin.kind` is `human`) was observed in Claude Code logs in December 2026. It is not a documented format and may change. Older logs without this field give "not the owner", so old quotes are refused, not trusted.
- Text after a program tag in the same block, and a line directly below a `>` quote, count as pasted. Your own words there need `--confirm`.
- One writer at a time is guaranteed only between runs of this script. If a sync tool changes a note in the same millisecond as `accept`, the later write wins.
- Someone who can edit your session logs can forge a source.
- Other agents (Codex, Gemini) store logs in another form and are not supported.

## How to undo

`python3 memory_inbox.py undo ID --by Alex --apply` puts back the exact bytes from before `accept`. It refuses if any of the files changed since, and names them.
