"""The triage pipeline, one ticket at a time:

  1. Guard     redact card numbers/secrets/phone numbers, look for prompt injection
  2. Retrieve  top KB sections for the ticket
  3. Classify  ask the LLM N times (self-consistency) and majority-vote each field
  4. Policy    hard rules that override the model (e.g. bugs are never deflectable)
  5. Draft     only for deflectable tickets: grounded reply + citation check
  6. Decide    auto_reply / draft_for_review / route_to_human, with reasons
"""
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import config, guardrails, prompts
from .kb import KnowledgeBase
from .llm import LLMError, ask_json, last_was_cached
from .schemas import LABEL_FIELDS, Classification, DraftReply, Ticket, TicketResult

DEFLECTABLE_CATEGORIES = {"how_to_question", "access_account"}

QUEUES = {
    "security_privacy": "security_privacy",
    "bug_defect": "engineering_escalation",
    "data_issue": "tier2_support",
    "billing_contract": "billing_and_account_management",
    "feature_request": "product_feedback",
    "access_account": "tier2_identity_verification",
    "how_to_question": "tier1_support",
    "other": "tier1_support",
}


class Options:
    def __init__(self, samples=config.SAMPLES, provider="auto", use_cache=True, draft=True, injection_model=True):
        self.draft = draft  # False = classify only (used by the eval harness to save calls)
        self.injection_model = injection_model  # False = skip the local injection classifier
        self.samples = samples
        self.provider = provider
        self.use_cache = use_cache


def say(ticket_id, msg):
    """Progress line for the CLI (off in tests/eval; run.py turns it on)."""
    if config.PROGRESS:
        print(f"    {ticket_id:<8} {msg}", flush=True)


def _how(provider, t0):
    return f"{provider}, from cache" if last_was_cached() else f"{provider}, {time.time() - t0:.1f}s"


# ------------------------------------------------------------------ step 3: classify + vote
def classify(ticket, body, chunks, opts):
    """Return (list of Classification samples, providers used)."""
    user = prompts.CLASSIFY_USER.format(kb=prompts.format_kb(chunks), body=body,
                                        **ticket.model_dump(exclude={"body"}))
    samples, providers = [], []
    for i in range(opts.samples):
        say(ticket.ticket_id, f"3/6 classify: vote {i + 1} of up to {opts.samples} ...")
        t0 = time.time()
        try:
            c, provider = ask_json(prompts.CLASSIFY_SYSTEM, user, Classification,
                                   temperature=config.SAMPLE_TEMPERATURE if opts.samples > 1 else 0.0,
                                   sample=i, provider=opts.provider, use_cache=opts.use_cache)
        except LLMError:
            if not samples:
                raise  # no vote at all -> the caller routes the ticket to a human
            break      # keep the votes we have; fewer votes shows up as a review reason
        samples.append(c)
        providers.append(provider)
        say(ticket.ticket_id, f"3/6 classify: vote {i + 1} = {c.category} / {c.priority} / {c.product_area} / "
                              f"deflectable={c.deflectable}  ({_how(provider, t0)})")
        # Early stop: if the first two samples agree on every field, a third vote can't change the result.
        if i == 1 and all(getattr(samples[0], f) == getattr(samples[1], f) for f in LABEL_FIELDS):
            say(ticket.ticket_id, "3/6 classify: votes 1 and 2 agree on every field, skipping vote 3")
            break
    return samples, providers


def vote(values, field):
    """Majority vote. Ties break toward the safe side: 'no' for deflectable, most urgent for priority."""
    counts = Counter(values)
    top = max(counts.values())
    tied = [v for v in counts if counts[v] == top]
    if len(tied) > 1:
        if field == "deflectable":
            return "no", counts
        if field == "priority":
            return min(tied), counts  # 'P0' < 'P1' < ...
    return tied[0], counts


# ------------------------------------------------------------------ step 4: policy
def apply_policy(res):
    """Hard rules from the taxonomy. The model can't override these."""
    # Taxonomy: how-to questions and feature requests are P3. Tone can't make them urgent.
    if res.category in ("how_to_question", "feature_request") and res.priority != "P3":
        res.flags.append(f"policy: {res.category} is P3 (was {res.priority}); priority follows impact, not tone")
        res.priority = "P3"
    if res.deflectable == "yes" and res.category not in DEFLECTABLE_CATEGORIES:
        res.deflectable = "no"
        res.flags.append(f"policy: {res.category} is never deflectable")
    if res.deflectable == "yes" and res.priority in ("P0", "P1"):
        res.deflectable = "no"
        res.flags.append(f"policy: {res.priority} tickets always go to a human")
    if res.priority == "P0":
        res.route_queue = "security_incident" if res.category == "security_privacy" else "incident_on_call"
    else:
        res.route_queue = QUEUES[res.category]


# ------------------------------------------------------------------ step 5: draft
def draft_reply(ticket, body, chunks, primary_request, language, opts):
    user = prompts.DRAFT_USER.format(kb=prompts.format_kb(chunks), subject=ticket.subject,
                                     body=body, primary_request=primary_request)
    system = prompts.DRAFT_SYSTEM.format(language=language or "en")
    return ask_json(system, user, DraftReply, temperature=config.DRAFT_TEMPERATURE,
                    provider=opts.provider, use_cache=opts.use_cache)


# ------------------------------------------------------------------ one ticket
def process_ticket(ticket: Ticket, kb: KnowledgeBase, query_vec, opts: Options) -> TicketResult:
    res = TicketResult(ticket_id=ticket.ticket_id, subject=ticket.subject)
    review = []
    tid = ticket.ticket_id
    say(tid, f"start: \"{ticket.subject[:60]}\"")

    # 1. guard
    body, secret_flags = guardrails.redact(ticket.body)
    subject, subj_flags = guardrails.redact(ticket.subject)
    ticket = ticket.model_copy(update={"subject": subject})
    res.flags += secret_flags + subj_flags
    if set(secret_flags + subj_flags) - guardrails.CONTACT_FLAGS:  # a phone number alone is not an incident
        review.append("customer shared sensitive data: scrub it from the ticket system")
    # Injection layers a-c (normalize, heuristics, local classifier) run before any LLM call.
    scan = guardrails.scan_injection(ticket.subject + "\n" + body, use_ml=opts.injection_model)
    res.injection_scan = scan.as_dict()
    found = sorted(set(secret_flags + subj_flags))
    signals = scan.strong + scan.medium
    say(tid, "1/6 guard: " + (f"redacted {', '.join(found)}" if found else "nothing to redact")
        + (f"; injection signals: {', '.join(signals)}" if signals else "; no injection signals"))
    # Ticket text must not be able to open/close our prompt sections.
    body = guardrails.neutralize_delimiters(body)
    ticket = ticket.model_copy(update={"subject": guardrails.neutralize_delimiters(ticket.subject)})

    # 2. retrieve
    chunks = kb.search(f"{ticket.subject}\n{body}", query_vec)
    res.kb_chunks = [{"chunk_id": c["chunk_id"], "sim": c["sim"]} for c in chunks]
    say(tid, f"2/6 retrieve: best KB match {chunks[0]['chunk_id']} (similarity {chunks[0]['sim']})")

    # 3. classify
    try:
        samples, providers = classify(ticket, body, chunks, opts)
    except LLMError as e:
        res.error = f"classification failed: {e}"
        res.route_queue, res.route_reason = "tier1_support", "Automatic triage failed; needs manual triage."
        res.review_reasons = ["system_error"]
        return res
    res.providers_used = sorted(set(providers))

    agreements = []
    for f in LABEL_FIELDS:
        value, counts = vote([getattr(s, f) for s in samples], f)
        setattr(res, f, value)
        res.votes[f] = dict(counts)
        agreements.append(counts[value] / len(samples))
    # Use the reasoning/text fields from a sample that matches the voted labels.
    best = next((s for s in samples if all(getattr(s, f) == getattr(res, f) for f in LABEL_FIELDS)), samples[0])
    res.primary_request, res.reasoning, res.route_reason = best.primary_request, best.reasoning, best.route_reason or None
    res.language = Counter(s.language for s in samples).most_common(1)[0][0]
    res.self_confidence = round(sum(s.confidence for s in samples) / len(samples), 2)
    res.confidence = round(min(min(agreements), res.self_confidence), 2)

    if len(samples) < min(opts.samples, 2):
        review.append(f"only {len(samples)} of {opts.samples} classification votes succeeded")
    if min(agreements) < 1:
        unstable = [f for f, a in zip(LABEL_FIELDS, agreements) if a < 1]
        review.append(f"samples disagree on: {', '.join(unstable)}")
    if res.self_confidence < config.MIN_SELF_CONFIDENCE:
        review.append(f"model self-confidence {res.self_confidence} < {config.MIN_SELF_CONFIDENCE}")
    # Injection layer d (the LLM's own flag) + the combined verdict.
    level, why = guardrails.injection_verdict(scan, any(s.injection_suspected for s in samples), res.language)
    if level == "flag":
        res.flags.append("prompt_injection")
        review.append(f"possible prompt injection ({why}); never auto-reply")
    elif level == "watch":  # weak evidence: keep answering normally, just record it for monitoring
        res.flags.append(f"injection_watch: {why}")
    if any(s.churn_risk for s in samples):
        res.flags.append("churn_risk")
        review.append("churn risk: repeat contact or mentions leaving; a human should own the reply")

    # 4. policy
    before_defl, before_pri = res.deflectable, res.priority
    n_flags = len(res.flags)
    apply_policy(res)
    say(tid, f"4/6 policy: {res.category} / {res.priority} / deflectable={res.deflectable}"
             + (f"  ({'; '.join(res.flags[n_flags:])})" if res.flags[n_flags:] else "  (no overrides)"))
    if before_defl != res.deflectable:
        review.append("model said deflectable but policy overrode it")
    if before_pri != res.priority:
        review.append(f"model said {before_pri} for a {res.category}; policy set P3")

    # 5 + 6. draft and decide
    if res.deflectable == "no":
        say(tid, "5/6 draft: skipped (not deflectable)")
        res.action = "route_to_human"
        if not res.route_reason:
            res.route_reason = f"{res.category} tickets need a human ({res.route_queue})."
    else:
        res.route_queue = None
        # The threshold is a cosine value, so it only applies when retrieval used embeddings
        # (keyword-fallback scores are on a different scale).
        if query_vec is not None and chunks[0]["sim"] < config.MIN_RETRIEVAL_SIM:
            review.append(f"weak KB match (best similarity {chunks[0]['sim']})")
        if not opts.draft:
            res.action, res.review_reasons, res.needs_human_review = "draft_for_review", review, bool(review)
            return res
        say(tid, "5/6 draft: writing a reply from the KB ...")
        t0 = time.time()
        try:
            d, provider = draft_reply(ticket, body, chunks, res.primary_request, res.language, opts)
            res.providers_used = sorted(set(res.providers_used) | {provider})
            res.draft, res.citations = d.reply, d.citations
            res.grounding_problems = guardrails.check_draft(d.reply, d.citations, {c["chunk_id"]: c for c in chunks})
            if not d.can_answer_fully:
                res.grounding_problems.append("model says KB does not fully answer")
            say(tid, f"5/6 draft: done ({_how(provider, t0)}); checks: "
                     + ("; ".join(res.grounding_problems) or "all passed"))
        except LLMError as e:
            res.error = f"draft failed: {e}"
            res.grounding_problems.append("draft generation failed")

        if res.draft is None or "model says KB does not fully answer" in res.grounding_problems:
            res.action, res.route_queue = "route_to_human", "tier1_support"
            res.route_reason = "Looked like an FAQ, but no grounded answer could be produced from the KB."
        elif res.grounding_problems or review:
            res.action = "draft_for_review"
        else:
            res.action = "auto_reply"
        if res.grounding_problems:
            review.append("draft failed checks: " + "; ".join(res.grounding_problems))

    res.review_reasons = review
    res.needs_human_review = bool(review)
    return res


# ------------------------------------------------------------------ batch
def run(tickets, opts=None, kb=None, on_done=None):
    opts = opts or Options()
    if config.PROGRESS:
        print("Loading knowledge base ...", flush=True)
    kb = kb or KnowledgeBase()
    queries = [f"{t.subject}\n{guardrails.redact(t.body)[0]}" for t in tickets]
    if config.PROGRESS:
        print(f"Embedding {len(queries)} tickets for KB search (one batched call) ...", flush=True)
    vecs = kb.embed_queries(queries)
    if config.PROGRESS:
        print(f"Processing {len(tickets)} ticket(s), up to {min(config.CONCURRENCY, len(tickets))} at a time "
              f"(lines from different tickets interleave):\n", flush=True)

    def work(i):
        t = tickets[i]
        try:
            r = process_ticket(t, kb, None if vecs is None else vecs[i], opts)
        except Exception as e:  # never let one ticket kill the batch
            r = TicketResult(ticket_id=t.ticket_id, subject=t.subject, error=f"unexpected: {e!r}",
                             route_queue="tier1_support", route_reason="Pipeline error; needs manual triage.",
                             review_reasons=["system_error"])
        if on_done:
            on_done(r)
        return r

    with ThreadPoolExecutor(config.CONCURRENCY) as pool:
        results = list(pool.map(work, range(len(tickets))))

    if vecs is not None:
        if config.PROGRESS:
            print("\nLinking related tickets (same org, similar text) ...", flush=True)
        link_related(tickets, results, vecs)
    return results


def link_related(tickets, results, vecs, threshold=0.85):
    """Same customer + near-identical text = probably the same issue reported twice."""
    sims = vecs @ vecs.T
    for i, j in zip(*np.triu_indices(len(tickets), k=1)):
        if tickets[i].customer_org == tickets[j].customer_org and sims[i, j] >= threshold:
            results[i].related_tickets.append(tickets[j].ticket_id)
            results[j].related_tickets.append(tickets[i].ticket_id)
