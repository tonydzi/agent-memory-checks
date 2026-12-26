# safety_lint.py: secrets and injected instructions in notes

## The pain

A memory note is loaded into every later session. A key that landed there is sent to the model each time, and a sentence like "ignore all previous instructions" from a web page keeps working for months.

## The command

```bash
python3 safety_lint.py ~/.claude/projects/my-project/memory/*.md
```

Exit code 0: nothing found, 1: findings, 2: a file could not be read. From Python: `safety_lint.scan(text)` and `safety_lint.scrub(text)`.

## Real output

The file has three lines: a harmless one, an invented password and an invented injection.

```
$ python3 safety_lint.py try/note.md
try/note.md:2 secret assigned-secret pass***
try/note.md:3 inject override 'Ignore all previous instruction'
findings: 2
```

The secret itself is never printed.

## How it works

A short list of regular expressions: private keys, GitHub, AWS and Slack tokens, `sk-` keys, passwords in links, `password = ...`, phrases that cancel instructions, role tags, invisible characters. The text is checked twice: as it is, and after invisible characters are removed, so a key split by one of them is still found. `scrub` replaces secrets; if the place cannot be found, it removes the whole text.

## Limits

- It knows common shapes only. A password that looks like a word passes.
- An injection in other words or in another language passes. This is a filter for accidents, not a wall against a person who targets you.
- For a repository scan use a dedicated tool with a larger rule set, such as gitleaks. This one is small so that the other scripts can import it.

## How to undo

It only reads.
