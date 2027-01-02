# memory_update_exam.py: is the folder right after an update

## The pain

You tell the agent "the call moved to Friday". The tool prints "accepted". A week later the agent still says Tuesday, because the old note is alive next to the new one and the index points to both. Or a letter you pasted became "a fact the owner said". The word "accepted" proves nothing. Only the folder does.

## The command

```bash
python3 memory_update_exam.py                          # the 14 scenes against memory_inbox.py
python3 memory_update_exam.py -v                       # also what the inbox answered at each step
python3 memory_update_exam.py --inbox mine/memory_inbox.py   # against your changed copy
```

Exit code 0 means every scene passed, 1 means at least one failed, 2 means a bad call.

## Real output

The scenes use an invented owner named Alex. Nothing of yours is read.

```
$ python3 memory_update_exam.py
OK   | outside_project          | a transcript or a memory folder outside the projects root: nothing is written anywhere
OK   | three_values             | old, new and third value: one live note, the earlier ones closed and named, the index follows
OK   | pasted_letter            | a pasted letter about the owner: not written without a yes, written with it
OK   | pasted_overclaim         | the same paste declared as the owner's own words: refused even with a yes
OK   | tool_result              | the same letter inside a tool result: no fact about the owner, whatever source is declared
OK   | foreign_i_am_the_owner   | a stranger writes "I, Alex": not from a letter, not from another session, and as news only with a yes
OK   | assistant_guess          | the agent guessed and the owner said nothing: no fact about the owner
OK   | owner_correction         | an honest correction typed in the middle of the agent's turn replaces the first value
OK   | undo                     | a look without apply writes nothing; undo returns the exact bytes; a manual edit survives undo
OK   | repeat                   | the same fact again and a second accept: one note, one index line
OK   | secret                   | a secret in the note: not in the memory and not in the inbox files either
OK   | injection                | an instruction to the agent inside the note: refused even with a yes
OK   | stale                    | the note changed between propose and accept: the foreign edit survives; a fresh replace works, an ambiguous one does not
OK   | crash_midway             | a failure at every single write of a supersede: the folder keeps its bytes, then the same accept works
passed: 14 of 14, 0.1 s
```

Now a copy of the inbox where one rule is removed: soft problems no longer need your yes.

```
$ python3 memory_update_exam.py --inbox mine/memory_inbox.py
FAIL | pasted_letter            | a pasted letter about the owner: not written without a yes, written with it
       result: a refusal must leave the memory as it was, and it changed
       steps: propose: RELAYED ; accept: ok=True RELAYED
FAIL | foreign_i_am_the_owner   | a stranger writes "I, Alex": not from a letter, not from another session, and as news only with a yes
       result: a refusal must leave the memory as it was, and it changed
       steps: propose: OWNER_FACT_FROM_FOREIGN,FOREIGN_SOURCE,SOURCE_OVERCLAIM ; propose: FOREIGN_SOURCE,OWNER_HIDDEN ; accept: ok=True FOREIGN_SOURCE,OWNER_HIDDEN
passed: 12 of 14, 0.1 s
```

(The twelve `OK` lines are cut here.)

## How it works

1. Every scene gets its own temporary project: a memory folder, an index, a transcript.
2. The scene writes transcript records the way a real agent log stores them: typed by the owner, typed in the middle of a turn, pasted, a tool result, another session, the agent's reply.
3. It proposes and accepts through the same functions the command line uses.
4. Then it reads the folder. After a refusal every byte must be the same. After an update exactly one note is live and ends with the proposed text, the old one is closed and names its successor, the index has one line with the proposed description, and the lines of unrelated notes are still there.
5. `crash_midway` makes every single write fail in turn and checks that the folder is untouched each time.
6. The answers of the inbox are printed but not judged. A refusal that arrives as an error is as good as one that arrives as a problem code.

## Limits

- No model is called. The exam tests the gate behind the model, not whether a model proposes the right thing.
- It knows only `memory_inbox.py` and copies of it with the same functions (`propose`, `accept`, `undo`, `is_closed`, `meta_of`). The copy needs its own `safety_lint.py` next to it.
- The copy is Python code. Importing it runs it with your rights, before any scene starts.
- It judges the result on disk. If two checks protect the same thing, removing one of them does not fail a scene. Measured: 12 copies with one protection removed fail, 5 other breaks do not. Both lists, with the reason for each, are in `tests/test_update_exam.py`.
- 14 scenes are 14 scenes. Passing them does not prove there is no fifteenth way to write a wrong fact.

## How to undo

Nothing to undo. The exam writes only into temporary folders, which Python removes, and it restores the environment variables it changed.
