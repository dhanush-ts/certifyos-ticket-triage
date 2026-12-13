"""Triage a tickets file.

    python run.py --input data/tickets.json
    python run.py --input new_tickets.csv --output outputs/new_results.json --samples 1

Input: JSON list or CSV with ticket_id, created_at, channel, customer_org, requester, subject, body.
Output: <output>.json (full detail) and <output>.csv (one row per ticket).
"""
import argparse
import csv
import json
import sys
import time
from pathlib import Path

from pydantic import ValidationError

from triage import config, jira, llm
from triage.pipeline import Options, run
from triage.schemas import Ticket


def load_tickets(path: Path):
    """Read JSON or CSV. Bad rows are reported and skipped, never crash the run."""
    if path.suffix.lower() == ".csv":
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
    else:
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(rows, dict):  # accept {"tickets": [...]}
            rows = rows.get("tickets", [])
    tickets, seen = [], set()
    for n, row in enumerate(rows, 1):
        try:
            t = Ticket.model_validate({k: ("" if v is None else str(v)) for k, v in row.items()})
        except (ValidationError, AttributeError) as e:
            print(f"  skipping row {n}: {str(e).splitlines()[0]}", file=sys.stderr)
            continue
        if t.ticket_id in seen:
            print(f"  skipping duplicate ticket_id {t.ticket_id}", file=sys.stderr)
            continue
        seen.add(t.ticket_id)
        tickets.append(t)
    return tickets


def write_outputs(results, out: Path):
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps([r.model_dump() for r in results], indent=2, ensure_ascii=False), encoding="utf-8")
    cols = ["ticket_id", "subject", "category", "priority", "product_area", "deflectable", "action",
            "route_queue", "confidence", "needs_human_review", "review_reasons", "route_reason",
            "flags", "related_tickets", "draft", "error"]
    with open(out.with_suffix(".csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in results:
            row = r.model_dump(include=set(cols))
            for k in ("review_reasons", "flags", "related_tickets"):
                row[k] = " | ".join(row[k])
            w.writerow(row)


def print_summary(results, seconds):
    print(f"\n{'ticket':8} {'category':17} {'pri':3} {'area':15} {'defl':4} {'action':17} conf  review")
    for r in results:
        print(f"{r.ticket_id:8} {str(r.category):17} {str(r.priority):3} {str(r.product_area):15} "
              f"{str(r.deflectable):4} {r.action:17} {r.confidence:4.2f}  {'yes' if r.needs_human_review else ''}")
    actions = {a: sum(r.action == a for r in results) for a in ("auto_reply", "draft_for_review", "route_to_human")}
    u = llm.usage
    cost = (u["input_tokens"] * config.PRICE_PER_M["input"] + u["output_tokens"] * config.PRICE_PER_M["output"]) / 1e6
    print(f"\n{len(results)} tickets in {seconds:.0f}s | {actions}")
    print(f"LLM calls: gemini={u['gemini_calls']} luna={u['luna_calls']} cache_hits={u['cache_hits']} "
          f"retries={u['retries']} | tokens in={u['input_tokens']:,} out={u['output_tokens']:,} | est. cost ${cost:.4f}")


def main():
    p = argparse.ArgumentParser(description="Northwind Books ticket triage + deflection")
    p.add_argument("--input", required=True, type=Path)
    p.add_argument("--output", type=Path, default=Path("outputs/results.json"))
    p.add_argument("--samples", type=int, default=config.SAMPLES, help="classification votes per ticket")
    p.add_argument("--provider", choices=["auto", "gemini", "luna"], default="auto",
                   help="auto = Gemini with Luna fallback")
    p.add_argument("--no-cache", action="store_true", help="always call the LLM")
    p.add_argument("--no-injection-model", action="store_true",
                   help="skip the local prompt-injection classifier (heuristics + LLM vote still run)")
    p.add_argument("--ids", help="comma-separated ticket ids to run (debugging)")
    p.add_argument("--push-jira", action="store_true", help="create a Jira issue per ticket (needs JIRA_* env vars)")
    p.add_argument("--jira-dry-run", action="store_true", help="print the Jira payloads instead of sending them")
    a = p.parse_args()

    if not (llm.gemini_available() or llm.luna_available()):
        sys.exit("No LLM configured: set GEMINI_API_KEY (and optionally LUNA_*) in .env - see .env.example")
    tickets = load_tickets(a.input)
    if a.ids:
        wanted = set(a.ids.split(","))
        tickets = [t for t in tickets if t.ticket_id in wanted]
    if not tickets:
        sys.exit("No valid tickets in input.")
    if a.push_jira and not jira.configured():
        sys.exit("--push-jira needs JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN, JIRA_PROJECT_KEY in .env")

    config.PROGRESS = True
    print(f"Triaging {len(tickets)} tickets (samples={a.samples}, provider={a.provider})")
    start = time.time()
    done = []
    results = run(tickets, Options(a.samples, a.provider, not a.no_cache, injection_model=not a.no_injection_model),
                  on_done=lambda r: (done.append(r), print(
                      f"  [{len(done)}/{len(tickets)} done, {time.time() - start:.0f}s] {r.ticket_id} -> {r.action}"
                      + (f"  (review: {'; '.join(r.review_reasons)})" if r.review_reasons else ""), flush=True)))
    write_outputs(results, a.output)
    print_summary(results, time.time() - start)
    print(f"\nWrote {a.output} and {a.output.with_suffix('.csv')}")

    if a.push_jira or a.jira_dry_run:
        print("\nPushing to Jira" + (" (dry run)" if a.jira_dry_run else ""))
        jira.push(results, dry_run=a.jira_dry_run)


if __name__ == "__main__":
    main()
