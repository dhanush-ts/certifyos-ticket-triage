"""Re-derive MIN_RETRIEVAL_SIM from a results file + labels.

    python scripts/calibrate_retrieval.py [outputs/results.json] [eval/author_labels.csv]

Prints each ticket's best KB similarity next to its deflectable label, then suggests a threshold:
the midpoint of the largest gap in scores below the lowest-scoring deflectable ticket.
Re-run this whenever the KB, chunking or embedding model changes: cosine values are model-specific.
"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
results_path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "outputs/results.json"
labels_path = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "eval/author_labels.csv"

results = json.loads(results_path.read_text(encoding="utf-8"))
with open(labels_path, newline="", encoding="utf-8") as f:
    labels = {r["ticket_id"]: r for r in csv.DictReader(f)}

rows = sorted((r["kb_chunks"][0]["sim"], r["ticket_id"], labels[r["ticket_id"]]["deflectable"],
               labels[r["ticket_id"]]["category"], r["kb_chunks"][0]["chunk_id"])
              for r in results if r["ticket_id"] in labels and r["kb_chunks"])
for sim, tid, defl, cat, chunk in rows:
    print(f"{sim:.3f}  {tid}  deflectable={defl:3}  {cat:17}  {chunk}")

lowest_yes = min(s for s, _, d, *_ in rows if d == "yes")
below = sorted(s for s, *_ in rows if s < lowest_yes) + [lowest_yes]
# Put the threshold in the middle of the LARGEST gap under the lowest deflectable score: that gap
# separates "the KB has no article on this" from "the KB has related content". Hugging the lowest
# deflectable score instead would leave no margin for the next, slightly-worse-matching FAQ.
gaps = [(b - a, a, b) for a, b in zip(below, below[1:])]
if gaps:
    width, lo, hi = max(gaps)
    print(f"\nlowest deflectable ticket: {lowest_yes:.3f}")
    print(f"largest gap below it: {lo:.3f} -> {hi:.3f} (width {width:.3f})"
          f" -> suggested MIN_RETRIEVAL_SIM = {(lo + hi) / 2:.2f}")
else:
    print(f"\nno ticket scores below the lowest deflectable one ({lowest_yes:.3f}); keep a margin under it")
