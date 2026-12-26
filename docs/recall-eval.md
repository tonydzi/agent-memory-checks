# recall_eval.py: an exam for your note search

## The pain

You changed the embedding model, or the index stopped updating three weeks ago. Search still returns ten confident results, so nobody notices. "It feels worse" is not a number.

## The command

```bash
python3 recall_eval.py build --notes ~/notes --gold gold.jsonl --n 50
python3 recall_eval.py run --notes ~/notes --gold gold.jsonl --k 10 --search-cmd "my-search --json" --log runs.jsonl
python3 recall_eval.py run --notes ~/notes --gold gold.jsonl --verbose        # built-in keyword search
```

Your search command gets the question as its last argument and prints a JSON array, best first: `[{"path": "a.md", "snippet": "text", "rank": 1}]`. With `--min-hit 80` the exit code is 1 below 80%, so a nightly job can complain.

## Real output

40 invented notes about bakeries. The first run uses the built-in keyword search, the second one a deliberately weak search that returns only note titles.

```
$ python3 examples/make_notes.py try/notes
wrote 40 notes
$ python3 recall_eval.py build --notes try/notes --gold try/gold.jsonl --n 40
notes: 40  questions added: 40  total: 40
$ python3 recall_eval.py run --notes try/notes --gold try/gold.jsonl --k 3
questions: 40  usable: 40  note found in top 3: 40 (100.0%)  fact shown: 40 (100.0%)
failures: none
$ python3 recall_eval.py run --notes try/notes --gold try/gold.jsonl --k 3 --search-cmd "python3 examples/title_search.py try/notes"
questions: 40  usable: 40  note found in top 3: 40 (100.0%)  fact shown: 0 (0.0%)
failures: fact-not-shown 40
```

The second result is the reason for two numbers. The search looks perfect by "note found", and an agent that reads only snippets would not see a single fact.

## How it works

1. `build` takes a sentence with a checkable detail: a date, a version, a price, a percent, a size, a number. The detail becomes `___`, the rest is the question.
2. A question is kept only if no other note contains all of its words. Otherwise a miss would be the fault of the exam.
3. `run` asks the search and compares. The detail must match as a whole token: `431` is not found inside `18431`.
4. Every failure gets a reason: `not-retrieved`, `fact-not-shown`, `other-note`, `note-changed`, `missing-file`, `search-error`. The last one makes the exit code 1: a broken search must not look like a low score.
5. Questions about changed or deleted notes are left out of the percent and counted separately.
6. `build` only adds questions. With `--n 10` a run takes a different slice each day.

## Limits

- Questions reuse the words of the note, so keyword search has an advantage. A high score is necessary, not sufficient. It says nothing about paraphrase or reasoning.
- The example notes are regular and easy. 100% there says that the exam works, not that keyword search is good.
- Only `.md` files, one question per note.
- `gold.jsonl` quotes your notes. Keep it private.

## How to undo

It only creates the files you name in `--gold` and `--log`. Delete them.
