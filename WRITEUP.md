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
| Drafts | 17/17 grounded (every citation verbatim from the KB) and contain the required facts |
| Consistency, 3 fresh runs, 1 vote each | 82% of tickets (31/38) identical on all fields; product area 100%, deflectable 97% |
| Tone check | 7/7 calm/angry pairs keep the same priority (a polite outage stays P0) |

Outcome: 15 `auto_reply`, 2 `draft_for_review`, 21 `route_to_human`. Caveat: I clarified prompt rules after
seeing the 12 labeled tickets (wording taken from the taxonomy), so that score is optimistic. Consistency is
measured with a single vote per run; the pipeline uses 3 votes, and a split vote flags the ticket for review.
The unstable fields are borderline category and P2/P3 calls (e.g. T-1004, T-1006), never routing to a human.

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

**Label disagreements:** the bug_defect / data_issue line is the hard one. Rule 2 now says: intended
behaviour (a deliberate hold or review, or a delay caused by an outside party) is not a bug, but if the KB says
the thing is stuck, broken or failing, it is. That fixed T-1014 and T-1020 (3/3 runs each). The one official
miss is T-1004 (a bank feed Delayed past the KB's 3-day window, so "delay" or "failing" both fit), argued both
ways in [eval.md](eval.md). Its priority (P1) and routing are correct.

**Cost and latency** (GLM 5.3 at $0.40 / $1.33 per 1M tokens; checked against the RouterHub balance):

| Run | Calls | Tokens in / out | Time | Cost |
|---|---|---|---|---|
| One ticket (3 votes, early stop, + draft) | ~2.6 | ~5.8k / 0.65k | 20–40 s | **~$0.0032** |
| All 38 tickets (`run.py`) | 98 | 222k / 25k | 3.3 min, 4 in parallel | **$0.12** |
| Full eval (`eval.py`: 3 consistency runs + tone) | 128 | — | 5.3 min | **$0.16** |
| Demo volume, 50 tickets/day (+ ~$0.07/day hosting) | ~130 | — | — | **~$0.23/day (~$7/month)** |

Embeddings (Gemini) cost a fraction of a cent: an unchanged KB is never re-embedded. All GLM testing for
this exercise cost $1.15 in total. Retries, a daily-quota circuit breaker and the fallback chain
(GLM → Gemini → Luna) absorbed provider 503s and quota exhaustion with zero failed tickets.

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
