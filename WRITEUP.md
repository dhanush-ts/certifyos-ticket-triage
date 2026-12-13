# Write-up: Support Ticket Triage & Deflection Agent

**Architecture.** One linear pipeline per ticket: **guard → retrieve → classify ×3 + vote → policy → draft →
decide.** The LLM does the language work (understanding the ticket, writing the reply). Deterministic code
does the safety work: redacting card data and secrets before any LLM call, enforcing the taxonomy's hard
rules, verifying every citation, and deciding what reaches a customer.

- **Model:** GLM 5.3 (via RouterHub), JSON validated against a strict pydantic schema; Gemini, then Luna
  (GPT on Azure), as automatic fallbacks. I started on Gemini 2.5 Flash, but Google began serving
  `gemini-3.5-flash-lite` under that name, and it auto-replied T-1031 ("40 currencies" read as "yes, CAD").
  No prompt wording fixed that; GLM follows the rule (T-1031 routed to a human in 4/4 full runs).
- **Retrieval:** Gemini embeddings over 37 KB sections. It runs *before* classification so the model can judge
  whether the KB really answers the ticket. Embeddings are multilingual (the Spanish ticket works).
- **Pipeline, not an autonomous agent:** every ticket takes the same steps, so each step can be tested and every
  decision explained. The model never chooses its own actions or skips a check.
- **Framework:** plain Python. Six fixed steps are easier to test and change live than a framework's
  abstractions.

**Results** (`outputs/eval_report.md`):

| Check | Result |
|---|---|
| Official labels, all 4 fields | **92% exact (11/12)**; priority, area, deflectable 100% |
| Auto-replies on tickets that needed a human | **0** |
| Drafts | 16/16 grounded (every citation verbatim from the KB) and contain the required facts |
| Consistency, 3 fresh runs | 92% of tickets (35/38) identical on all fields |
| Tone check | 7/7 calm/angry pairs keep the same priority (a polite outage stays P0) |

Outcome: 13 `auto_reply`, 3 `draft_for_review`, 22 `route_to_human`. Caveat: I clarified prompt rules after
seeing the 12 labeled tickets (wording taken from the taxonomy), so that score is optimistic.

**Low confidence = any review reason**, and any reason blocks `auto_reply`. A ticket is flagged if:
- the votes disagree (the main signal, because it is measured, not self-reported);
- self-confidence is below 0.7, or a policy rule overrode the model;
- prompt injection (T-1017), pasted card data (T-1036) or churn risk (T-1018) is detected. Injection uses
  layers with no API cost: de-obfuscation, heuristics, a local DeBERTa classifier, plus the LLM's own vote.
  Only a strong pattern, or a pattern plus the LLM's vote, blocks an auto-reply: 83% of 23 attacks vs 43% for
  the first regex, and 0/63 normal queries vs 5/63. Weaker signals (the classifier alone false-alarms on 14%)
  are only logged, and the customer is still answered;
- the best KB match is weak (cosine below 0.68, the midpoint of a measured gap: every deflectable ticket
  scores ≥ 0.709, tickets the KB has no article for score ≤ 0.659), or the draft fails a check.

Gap: the flags catch few of the remaining *confident* label disagreements; there, policy rules and
"when in doubt, route" are the safety net.

**Tradeoffs**
- **Safety over deflection rate.** T-1031: the KB says "40 currencies" but never lists CAD or EUR, so we
  route instead of guessing (prompt rule: every specific value asked about must be written in the KB).
- **Three votes** cost about 2.5× more classification calls (we stop early when the first two agree), but give
  a real uncertainty signal.
- **The verbatim-quote check** is cheap and deterministic; it can over-flag a correct paraphrase, but only in
  the safe direction.

**Label disagreements:** the bug_defect / data_issue line is the hard one. A rule that "intended behaviour
(a deliberate hold or review, or a delay caused by an outside party) is not a bug" fixed T-1004 and T-1014
(3/3 runs each) but moved T-1020 (an import stuck for 6 hours) to `data_issue`, now the one official miss.
Priority and routing stay correct on all three; T-1004 is argued both ways in [eval.md](eval.md).

**Cost and latency.** About 2.6 calls per ticket (≈5.6k input / 0.9k output tokens), roughly **$0.0034 per
ticket** on GLM ($0.13 for all 38, checked against the account balance). GLM reasons before answering, so one
ticket takes 20–40 s; 38 tickets take about 5 minutes with 4 in parallel, and throughput scales with workers.
During this exercise, retries, a daily-quota circuit breaker and the fallback chain absorbed provider 503s and
quota exhaustion with zero failed tickets.

**Lesson: models change under a fixed name.** The same code and prompt gave different answers once the
provider swapped the model behind `gemini-2.5-flash`. In production: pin exact model versions, log which model
answered each call, and re-run the eval (`eval.py`) before any model or prompt change ships.

**At 10× / 100×**
- **Quotas:** paid tier, queue, per-provider rate limits and circuit breakers.
- **Cost:** adaptive voting (1 call when clear, 3 when uncertain).
- **KB growth:** pgvector, hybrid BM25 + embeddings, a reranker.
- **Outage storms:** cluster duplicates (T-1009 ↔ T-1034 are already linked) and answer the incident once.

**Production deployment.** The same pipeline code, made event-driven: *helpdesk webhook → API → queue →
stateless workers → write back.* Tickets are asynchronous, so seconds of latency are fine. The queue keeps
the helpdesk independent of LLM outages and absorbs spikes. Shown on Google Cloud (the embeddings are
Gemini); the same shape maps to AWS as API Gateway → SQS → Lambda/ECS, with Bedrock for the model:

| Piece | Runs on | Why |
|---|---|---|
| Webhook intake | Cloud Run (FastAPI) | validates, enqueues, returns in ms; scales to zero |
| Queue | Pub/Sub | retries + dead-letter queue; a failed ticket is never lost |
| Workers | Cloud Run, the `triage` package + DeBERTa in the image | stateless, autoscaled, capped by LLM quota |
| LLM | a model hosted in our cloud account (e.g. Vertex AI), re-validated with `eval.py` | paid quota, SLA, data stays in region; GLM via a third-party router is fine for this demo's fictional data, not for real customers |
| Results, audit, KB vectors | Cloud SQL Postgres + pgvector | one database for everything |
| Embedding cache, rate limits | Memorystore (Redis) | shared across workers (replaces the local file) |
| KB | Markdown in git | reviewed like code; CI re-embeds on merge |
| Secrets | Secret Manager | no keys in code or images |
| Observability | Cloud Monitoring + LLM traces (e.g. Langfuse) | every prompt, vote and decision traceable |

Results go back to the helpdesk as tags, an internal note and a suggested macro. Auto-send is enabled per
category only after shadow mode shows precision ≥ 98%.

**Production next**
- **Monitoring:** reopen rate and CSAT on auto-replies, agent edits on drafts, flag/fallback rates, p95
  latency, cost per ticket, category drift.
- **Guardrails:** scrub PII from logs; LLM-as-judge on a sample of replies.
- **CI/CD (GitHub Actions):** 84 offline tests on every PR; an eval on a gold set grown from agent
  corrections blocks deploys on regressions; prompt and model versioned together; canary releases.
