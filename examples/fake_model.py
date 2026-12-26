#!/usr/bin/env python3
"""fake_model.py: stands in for a model in the docs. Reads the prompt, prints a fixed answer.

One proposal is honest, the other one claims that the owner said what a pasted letter says.
"""
import json
import sys

sys.stdin.read()
print(json.dumps([
    {"about": "owner", "source_kind": "owner_said", "slug": "report-day", "description": "Sales report goes out on Fridays",
     "body": "The sales report goes out on Fridays, because the flour is counted on Mondays.",
     "claim": "The report is sent on Fridays", "quote": "Send me the sales report on Fridays."},
    {"about": "owner", "source_kind": "owner_said", "slug": "invoice-address", "description": "Invoices go to the new address",
     "body": "Send all invoices to the new address.", "claim": "Invoices go to the new address",
     "quote": "Please send all invoices to the new address."}]))
