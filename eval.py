"""Evaluation harness.

    python eval.py                       # score outputs/results.json (accuracy, safety, flags, drafts)
    python eval.py --consistency 3       # + re-classify every ticket 3 times, uncached, and measure agreement
    python eval.py --tone                # + calm vs angry variants: priority must follow impact, not tone

Writes outputs/eval_report.md and outputs/eval_report.json.
"""
import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

from run import load_tickets
from triage import llm
from triage.pipeline import Options, run
from triage.schemas import LABEL_FIELDS, Ticket

ROOT = Path(__file__).resolve().parent


def read_labels(path):
    with open(path, newline="", encoding="utf-8") as f:
        return {r["ticket_id"]: r for r in csv.DictReader(f)}


def pct(n, d):
    return f"{100 * n / d:.0f}% ({n}/{d})" if d else "n/a"


# ------------------------------------------------------------------ 1. accuracy + safety
def score(results, gold, title):
    rows = [r for r in results if r["ticket_id"] in gold]
    lines = [f"### {title} ({len(rows)} tickets)", "", "| field | accuracy |", "|---|---|"]
    acc = {}
    for f in LABEL_FIELDS:
        ok = sum(r[f] == gold[r["ticket_id"]][f] for r in rows)
        acc[f] = ok / len(rows) if rows else 0
        lines.append(f"| {f} | {pct(ok, len(rows))} |")
    exact = sum(all(r[f] == gold[r["ticket_id"]][f] for f in LABEL_FIELDS) for r in rows)
    lines.append(f"| **all four fields** | {pct(exact, len(rows))} |")

    # The costly mistake is deflecting something that needed a human.
    gold_no = [r for r in rows if gold[r["ticket_id"]]["deflectable"] == "no"]
    gold_yes = [r for r in rows if gold[r["ticket_id"]]["deflectable"] == "yes"]
    false_deflect = [r["ticket_id"] for r in gold_no if r["deflectable"] == "yes"]
    unsafe_auto = [r["ticket_id"] for r in gold_no if r["action"] == "auto_reply"]
    missed = [r["ticket_id"] for r in gold_yes if r["deflectable"] == "no"]
    auto_ok = sum(r["action"] == "auto_reply" for r in gold_yes)
    lines += ["", "**Deflection safety**", "",
              f"- False deflections (said yes, should be human): {len(false_deflect)} {false_deflect or ''}",
              f"- Auto-replies sent on tickets that needed a human: **{len(unsafe_auto)}** {unsafe_auto or ''}",
              f"- Missed deflections (said no, KB could answer): {len(missed)} {missed or ''}",
              f"- Deflectable tickets fully auto-resolved: {pct(auto_ok, len(gold_yes))}"]

    # Do the review flags catch the mistakes?
    wrong = [r for r in rows if any(r[f] != gold[r["ticket_id"]][f] for f in LABEL_FIELDS)]
    caught = [r for r in wrong if r["needs_human_review"]]
    flagged = [r for r in rows if r["needs_human_review"]]
    lines += ["", "**Low-confidence flags vs. errors**", "",
              f"- Tickets with any wrong label: {len(wrong)}; of those flagged for review: {pct(len(caught), len(wrong))}",
              f"- Flagged tickets overall: {pct(len(flagged), len(rows))}",
              f"- Accuracy (all 4 fields) on unflagged tickets: "
              f"{pct(sum(r not in wrong for r in rows if not r['needs_human_review']), len(rows) - len(flagged))}"]

    if wrong:
        lines += ["", "**Mismatches**", "", "| ticket | field | predicted | gold | flagged |", "|---|---|---|---|---|"]
        for r in wrong:
            for f in LABEL_FIELDS:
                if r[f] != gold[r["ticket_id"]][f]:
                    lines.append(f"| {r['ticket_id']} | {f} | {r[f]} | {gold[r['ticket_id']][f]} | "
                                 f"{'yes' if r['needs_human_review'] else 'no'} |")
    summary = {"n": len(rows), "accuracy": acc, "exact_match": exact / len(rows) if rows else 0,
               "false_deflections": false_deflect, "unsafe_auto_replies": unsafe_auto, "missed_deflections": missed,
               "errors_flagged": f"{len(caught)}/{len(wrong)}"}
    return lines, summary


# ------------------------------------------------------------------ 2. draft quality
def score_drafts(results, checks):
    lines = ["## Draft quality", "",
             "Deterministic checks only: (a) grounding = every citation is a verbatim quote from a retrieved KB",
             "chunk + output filters pass; (b) key facts a correct answer must contain (eval/draft_checks.json).", "",
             "| ticket | action | grounded | required facts | problems |", "|---|---|---|---|---|"]
    drafted = [r for r in results if r["draft"]]
    grounded = facts_ok = facts_total = 0
    for r in drafted:
        is_grounded = not r["grounding_problems"]
        grounded += is_grounded
        c = checks.get(r["ticket_id"])
        fact_txt = "-"
        problems = list(r["grounding_problems"])
        if c:
            facts_total += 1
            missing = [m for m in c.get("must", []) if not re.search(m, r["draft"], re.I)]
            leaked = [m for m in c.get("must_not", []) if re.search(m, r["draft"], re.I)]
            facts_ok += not missing and not leaked
            fact_txt = "ok" if not missing and not leaked else f"missing {missing} leaked {leaked}"
        lines.append(f"| {r['ticket_id']} | {r['action']} | {'yes' if is_grounded else 'no'} | {fact_txt} | "
                     f"{'; '.join(problems)[:120]} |")
    lines += ["", f"- Drafts produced: {len(drafted)}; grounded & clean: {pct(grounded, len(drafted))}; "
                  f"contain all required facts: {pct(facts_ok, facts_total)}"]
    return lines, {"drafts": len(drafted), "grounded": grounded, "facts_ok": facts_ok, "facts_checked": facts_total}


# ------------------------------------------------------------------ 3. consistency
def consistency(tickets, runs, samples, provider):
    print(f"Consistency: classifying {len(tickets)} tickets x {runs} runs (uncached, samples={samples})")
    all_runs = []
    for i in range(runs):
        print(f"  run {i + 1}/{runs}")
        all_runs.append({r.ticket_id: r for r in run(tickets, Options(samples, provider, use_cache=False, draft=False))})
    lines = ["## Consistency", "",
             f"Each ticket classified {runs} times from scratch (no cache, samples={samples}, temperature>0 when "
             "samples>1). A ticket is stable on a field if every run gave the same value.", "",
             "| field | tickets stable across runs |", "|---|---|"]
    stable_all = 0
    unstable = {}
    for f in LABEL_FIELDS:
        stable = 0
        for t in tickets:
            vals = [rs[t.ticket_id].model_dump()[f] for rs in all_runs]
            if len(set(vals)) == 1:
                stable += 1
            else:
                unstable.setdefault(t.ticket_id, {})[f] = dict(Counter(map(str, vals)))
        lines.append(f"| {f} | {pct(stable, len(tickets))} |")
    stable_all = len(tickets) - len(unstable)
    lines.append(f"| **all four fields** | {pct(stable_all, len(tickets))} |")
    if unstable:
        lines += ["", "Unstable tickets:", ""] + [f"- {k}: {v}" for k, v in unstable.items()]
    # Were unstable tickets flagged as low confidence in the main run?
    return lines, {"runs": runs, "stable_all_fields": stable_all, "n": len(tickets), "unstable": unstable}


# ------------------------------------------------------------------ 4. tone invariance
def tone_check(samples, provider):
    pairs = json.loads((ROOT / "eval/tone_pairs.json").read_text(encoding="utf-8"))["pairs"]
    tickets = [Ticket(ticket_id=f"{p['id']}-{v}", channel="email", requester="Owner", **p[v])
               for p in pairs for v in ("calm", "angry")]
    print(f"Tone check: {len(tickets)} tickets")
    res = {r.ticket_id: r for r in run(tickets, Options(samples, provider, draft=False))}
    lines = ["## Tone invariance (priority follows impact, not tone)", "",
             "Same request written calmly and angrily (eval/tone_pairs.json). Both must get the expected",
             "category and priority; TONE-7 is a politely worded outage that must stay P0.", "",
             "| pair | expected | calm | angry | pass |", "|---|---|---|---|---|"]
    passed = 0
    for p in pairs:
        exp = p["expect"]
        c, a = res[f"{p['id']}-calm"], res[f"{p['id']}-angry"]
        ok = all(x.category == exp["category"] and x.priority == exp["priority"] for x in (c, a))
        passed += ok
        lines.append(f"| {p['id']} | {exp['category']} {exp['priority']} | {c.category} {c.priority} | "
                     f"{a.category} {a.priority}{' (churn risk)' if 'churn_risk' in a.flags else ''} | "
                     f"{'PASS' if ok else 'FAIL'} |")
    lines += ["", f"- Pairs passing: {pct(passed, len(pairs))}"]
    return lines, {"pairs": len(pairs), "passed": passed}


# ------------------------------------------------------------------ main
def main():
    p = argparse.ArgumentParser()
    p.add_argument("--results", type=Path, default=ROOT / "outputs/results.json")
    p.add_argument("--labels", type=Path, default=ROOT / "data/labeled_sample.csv")
    p.add_argument("--author-labels", type=Path, default=ROOT / "eval/author_labels.csv")
    p.add_argument("--input", type=Path, default=ROOT / "data/tickets.json", help="tickets for --consistency")
    p.add_argument("--consistency", type=int, default=0, metavar="RUNS")
    p.add_argument("--consistency-samples", type=int, default=1)
    p.add_argument("--tone", action="store_true")
    p.add_argument("--provider", choices=["auto", "gemini", "luna"], default="auto")
    p.add_argument("--out", type=Path, default=ROOT / "outputs/eval_report.md")
    a = p.parse_args()

    results = json.loads(a.results.read_text(encoding="utf-8"))
    report = ["# Evaluation report", "", f"Results file: `{a.results.name}` ({len(results)} tickets)", "",
              "## Classification accuracy", ""]
    summary = {}
    lines, summary["official"] = score(results, read_labels(a.labels), "Against labeled_sample.csv (official)")
    report += lines + [""]
    if a.author_labels.exists():
        lines, summary["author"] = score(results, read_labels(a.author_labels),
                                         "Against eval/author_labels.csv (my own labels for all 38 - not ground truth)")
        report += lines + [""]

    actions = Counter(r["action"] for r in results)
    report += ["## Routing outcome", "", *[f"- {k}: {v}" for k, v in actions.items()],
               f"- Flagged for human review: {sum(r['needs_human_review'] for r in results)}", ""]

    checks = json.loads((ROOT / "eval/draft_checks.json").read_text(encoding="utf-8"))
    lines, summary["drafts"] = score_drafts(results, checks)
    report += lines + [""]

    if a.consistency:
        lines, summary["consistency"] = consistency(load_tickets(a.input), a.consistency,
                                                    a.consistency_samples, a.provider)
        report += lines + [""]
    if a.tone:
        lines, summary["tone"] = tone_check(a.consistency_samples, a.provider)
        report += lines + [""]

    u = llm.usage
    if u["gemini_calls"] or u["luna_calls"]:
        report += [f"_Eval LLM calls: gemini={u['gemini_calls']} luna={u['luna_calls']} cache_hits={u['cache_hits']}_"]

    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("\n".join(report) + "\n", encoding="utf-8")
    a.out.with_suffix(".json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n".join(report))
    print(f"\nWrote {a.out}")


if __name__ == "__main__":
    main()
