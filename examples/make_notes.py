#!/usr/bin/env python3
"""make_notes.py DIR: write 40 invented bakery notes for trying recall_eval.py. No real data."""
import os
import sys

NAMES = "Willow Harbour Maple Juniper Saffron Cobble Lantern Meadow Thistle Orchard".split()
GOODS = [("rye loaf", "sourdough starter"), ("almond tart", "pastry chef"), ("cinnamon bun", "morning shift"),
         ("oat biscuit", "packing table")]


def main(folder):
    """One note per shop and product. Every note has one date and one price."""
    os.makedirs(folder, exist_ok=True)
    for i, shop in enumerate(NAMES):
        for j, (good, who) in enumerate(GOODS):
            n = i * len(GOODS) + j
            text = ("# %s, %s\n\nThe %s branch started selling the %s on 2025-%02d-%02d after a tasting with neighbours.\n\n"
                    "The %s asked for a second oven because the queue was long.\n\nOne %s at %s costs $%d.%02d since the flour got dearer.\n"
                    % (shop, good, shop, good, n % 12 + 1, n % 28 + 1, who, good, shop, n % 7 + 2, n * 7 % 100))
            with open(os.path.join(folder, "%s-%s.md" % (shop.lower(), good.replace(" ", "-"))), "w",
                      encoding="utf-8", newline="\n") as fh:
                fh.write(text)
    print("wrote %d notes" % (len(NAMES) * len(GOODS)))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: make_notes.py DIR")
    main(sys.argv[1])
