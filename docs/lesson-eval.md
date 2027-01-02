# lesson_eval.py: is the fix for an old mistake still in place

## The pain

The agent makes a mistake, you correct it, a "lesson" note is written. Three weeks later a cleanup removes the line that held the fix, and the same mistake comes back. Nobody noticed, because a lesson in a note is not checked by anything.

## The command

```bash
python3 lesson_eval.py add --id report-day --lesson "The agent moved the report to Mondays without asking" \
    --check '{"type": "file_regex", "path": "notes/report-day.md", "pattern": "on Fridays"}'
python3 lesson_eval.py run --save-baseline     # the first run, and after every deliberate change
python3 lesson_eval.py run --strict            # every night; exit code 1 means something broke
```

A check is a pattern in a file (`"expect": "no_match"` turns it around) or a command with an expected exit code: `{"type": "cmd", "argv": ["{py}", "tests/test_x.py"], "expect_rc": 0, "stdout_regex": "OK"}`.

## Real output

Invented notes. The second lesson has no fix yet, so it is stored as a known hole.

```
$ python3 lesson_eval.py add --id report-day --lesson "..." --check '{"type": "file_regex", "path": "notes/report-day.md", "pattern": "on Fridays"}'
stored report-day as enforced (pattern found)
$ python3 lesson_eval.py add --id no-force-push --lesson "..." --check '{"type": "file_regex", "path": "notes/rules.md", "pattern": "never force-push"}'
not stored: the check fails now (no file notes/rules.md). Fix the tool first, or add --allow-failing
$ python3 lesson_eval.py add --id no-force-push ... --allow-failing
stored no-force-push as open (no file notes/rules.md)
$ python3 lesson_eval.py run --save-baseline
PASS  report-day  [NEW]  pattern found
FAIL  no-force-push  [NEW]  no file notes/rules.md
cases: 2  pass: 1  fail: 1  regressions: 0  baseline: no
baseline saved: lesson_baseline.json
```

Then somebody rewrites the note to "Mondays":

```
$ python3 lesson_eval.py run
FAIL  report-day  [REGRESSION]  pattern not found
FAIL  no-force-push  [SAME]  no file notes/rules.md
cases: 2  pass: 0  fail: 2  regressions: 1  baseline: yes
```

Exit code 1. The known hole did not cause it, the lost fix did.

## How it works

1. `add` runs the check once. A failing check is refused: a lesson that nothing protects should not look protected. With `--allow-failing` it is stored as `open`.
2. `run` executes every check and compares with the baseline: `SAME`, `NEW`, `IMPROVED`, `REGRESSION`, `MISSING`.
3. Only passing before and failing now is a regression. A lesson that passed when it was added counts even before the first baseline.
4. A case that disappears from the file is reported as `GONE` and fails the run. A lost cases file must not look like a clean night.
5. A baseline is not saved over a regression unless you add `--force-baseline`. Otherwise the next run would call the break `SAME`.
6. A broken line in the cases file stops the run with exit code 2 and the line number. So does a check that can never run: an unknown type, a pattern that does not compile, a field of the wrong kind.
7. `--cases`, `--baseline` and `--report` must be three different files. A report written over the baseline would erase what guards the lessons.

## Limits

- A pattern in a file proves that the words are there. It does not prove that the agent obeys them. A `cmd` check that runs a test is stronger.
- You write the checks. The tool does not invent them.
- `cmd` checks run whatever is written in the cases file, with your rights and a 60 second limit. Treat that file like code and do not accept cases from people you do not trust.
- Relative paths are relative to the folder you run from. Run it from the same folder every time.

## How to undo

It writes only the cases file, the baseline and the file named in `--report`. Delete a line from the cases file to drop a lesson, then run with `--save-baseline --force-baseline`.
