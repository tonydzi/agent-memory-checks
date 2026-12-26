#!/usr/bin/env python3
"""title_search.py DIR QUESTION: a deliberately weak search for the docs.

It looks only at the first line of each note and returns that line as the snippet, so the note is
often found while the fact is never shown. Prints the JSON that recall_eval.py --search-cmd expects.
"""
import json
import os
import re
import sys

folder, question = sys.argv[1], set(re.findall(r"\w+", sys.argv[2].lower()))
hits = []
for name in sorted(os.listdir(folder)):
    with open(os.path.join(folder, name), encoding="utf-8") as fh:
        title = fh.readline().strip()
    score = len(question & set(re.findall(r"\w+", title.lower())))
    if score:
        hits.append((-score, {"path": name, "snippet": title}))
print(json.dumps([h for _, h in sorted(hits, key=lambda x: (x[0], x[1]["path"]))[:10]]))
