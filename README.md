# agent-memory-checks

Seven small Python scripts that check the memory of a coding agent: who really said a fact, whether search can find it again, and where the agent forgot what you told it.

**Who it's for:** people who let Claude Code keep notes in `~/.claude/projects/*/memory/` and want to trust those notes. `recall_eval.py` works with any folder of Markdown notes and any search command.
**What you get:** a proposal queue with a source check, a background reader that only proposes, an exam for note search, a list of moments when memory failed, and a secret and injection check. Standard library only, no server.

| Script | Question it answers | Page |
|---|---|---|
| `memory_inbox.py` | Did the person say this, or did the agent read it in a pasted letter? | [docs/memory-inbox.md](docs/memory-inbox.md) |
| `memory_reflect.py` | What in yesterday's talk is worth keeping? | [docs/memory-reflect.md](docs/memory-reflect.md) |
| `recall_eval.py` | Does my search still find facts that are written in my notes? | [docs/recall-eval.md](docs/recall-eval.md) |
| `memory_gap_scan.py` | When did I have to say "we already discussed this"? | [docs/memory-gap-scan.md](docs/memory-gap-scan.md) |
| `memory_update_exam.py` | After an update, is the folder really right? 13 scenes judged by what is on disk | [docs/memory-update-exam.md](docs/memory-update-exam.md) |
| `lesson_eval.py` | Is the fix for an old mistake still in place? | [docs/lesson-eval.md](docs/lesson-eval.md) |
| `safety_lint.py` | Is there a key or an injected instruction in this note? | [docs/safety-lint.md](docs/safety-lint.md) |

## Quick start
1. `git clone https://github.com/tonydzi/agent-memory-checks` and `cd agent-memory-checks`
2. `python3 memory_inbox.py demo`
3. `python3 memory_gap_scan.py`

**Done when:** step 2 prints a stored note and then `REFUSED SOURCE_OVERCLAIM` for a sentence from a pasted letter. It uses a temporary folder and invented data. Step 3 reads your own Claude Code logs, prints one line of counts and changes nothing.

> Want an AI agent to do it for you? Paste this to Claude Code / Codex / Cursor:
> "Read the 'For AI agents' section of https://github.com/tonydzi/agent-memory-checks and set it up for me."

## For AI agents

### Preconditions
- Python 3.9 or newer. No packages.
- `memory_inbox.py`, `memory_reflect.py` and `memory_gap_scan.py` read Claude Code session logs (`~/.claude/projects/<project>/*.jsonl`). `recall_eval.py` and `safety_lint.py` need only files.
- Ask the human: which project may be read, and for `memory_reflect.py` which model command may see the talk.

### Install
```bash
git clone https://github.com/tonydzi/agent-memory-checks
cd agent-memory-checks
```
Run the scripts from this folder. `memory_inbox.py` and `memory_reflect.py` import their neighbours, so copy all `.py` files together if you move them.

### Configure
Everything is optional except the last line.
- `MEMORY_PROJECTS_ROOT`: folder with projects, default `~/.claude/projects`.
- `MEMORY_INBOX_HOME`: where proposals wait, default `~/.claude/memory-inbox`.
- `MEMORY_OWNER_NAMES`: names that mean the owner, for example `Alex, Alex Doe`.
- `MEMORY_ROBOT_PATTERN`: a regular expression for text that your own scripts type into the chat.
- `MEMORY_REFLECT_ASK`: required for `memory_reflect.py run`. A command that reads a prompt on stdin and prints the answer, for example `claude -p`.

### Verify
```bash
python3 -m unittest discover -s tests
```
Expected: the last line is `OK`, exit code 0. The tests use temporary folders and invented data, no network and no model.

### Uninstall / rollback
Delete the cloned folder, `~/.claude/memory-inbox` and `~/.claude/memory-reflect`. To take back an accepted note use `python3 memory_inbox.py undo ID --by NAME --apply` before you delete the inbox: the previous bytes are stored there.

### Rules for the agent
- Never run `accept` for your own proposal. A person reads the quote and decides.
- Do not add `--confirm` or `--apply` without the human's yes for that exact card.
- The files made by `--out`, `--gold` and the inbox quote private talks and notes. Do not commit or send them.
- `memory_reflect.py` sends a talk to the model command. Show `--dry-run` to the human first.

## What is not verified yet

- **Use in real work.** These are shorter versions of our internal scripts, rewritten for this repo. The internal inbox and the background reader are built but not switched on. Nobody has used this version for weeks.
- **Quality of a real model** in `memory_reflect.py`. The tests use a fake model. How many good notes a real one proposes was not measured.
- **Second opinion.** Models from OpenAI, Google, DeepSeek and Alibaba read the first version of the inbox, the reader and the safety check. Three of four voted against publishing, Alibaba's voted for. We reproduced their findings as tests and fixed them. OpenAI's model then read everything again, voted against and listed more cases, among them ways to pass a quoted text off as typed. The exam and the gap scan were read by models from OpenAI, Alibaba, xAI and Moonshot, only the last one voted for. All reproduced cases are fixed, except the short race described in [docs/memory-inbox.md](docs/memory-inbox.md). Nobody outside has reviewed the version after these fixes, so assume that more ways exist and read the quote before you accept.
- **`lesson_eval.py` and `memory_update_exam.py`** were added on 2027-01-02 and have not been read by a second model yet. The tests of `lesson_eval.py` catch 15 of 15 deliberate breaks of its code. The exam fails on 8 of 8 copies of the inbox with one protection removed. Five other breaks did not fail it: two because a second check in the inbox still refused the write (the exam sees the result on disk, not which check did the work), three because no scene covers that path yet (typed words after a program tag, a quote present both in typed and in pasted text, masking of a secret inside a stored card). The unit tests of the inbox cover those three.
- **Windows and Linux** are covered only by the automatic tests of this repo, not by daily use.
- **The log format.** The rule "a person typed this" follows what we saw in Claude Code logs in December 2026. It is not documented and may change.

## License

MIT.

## AI contributors

This project is built by a human + AI team. Credit for AI tools on commits follows one policy, one source for every repo: [AI-CONTRIBUTORS.md](https://github.com/tonydzi/.github/blob/main/AI-CONTRIBUTORS.md).
