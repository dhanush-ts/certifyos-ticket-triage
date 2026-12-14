<p align="center">
  <img src="docs/images/banner.svg" alt="Support Ticket Triage & Deflection Agent" width="100%">
</p>

<p align="center">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white">
  <img alt="Pydantic 2" src="https://img.shields.io/badge/Pydantic-2-E92063?logo=pydantic&logoColor=white">
  <img alt="LLM: GLM 5.3" src="https://img.shields.io/badge/LLM-GLM%205.3%20%E2%86%92%20Gemini%20%E2%86%92%20GPT-8b5cf6">
  <img alt="RAG" src="https://img.shields.io/badge/RAG-Gemini%20embeddings-14b8a6">
  <img alt="Jira" src="https://img.shields.io/badge/Jira-integration-0052CC?logo=jira&logoColor=white">
  <img alt="Tests" src="https://img.shields.io/badge/tests-85%20passing-22c55e">
  <img alt="Unsafe auto-replies" src="https://img.shields.io/badge/unsafe%20auto--replies-0-22c55e">
</p>

<p align="center">
  <img src="docs/images/demo.gif" alt="A real run in the terminal: each ticket goes through guard, retrieve, classify, policy, draft and decide, and ends as auto_reply, draft_for_review or route_to_human" width="100%">
  <br><sub>A real run, recorded headlessly and rendered by <a href="docs/tools/make_demo.py"><code>docs/tools/make_demo.py</code></a>. Nothing is mocked.</sub>
</p>

## The problem: every support team drowns in the same tickets

Almost every software company runs a support inbox, and most of them hit the same wall as they grow:

- **A large share of tickets are questions the help center already answers**: "how do I export to CSV?",
  "how do I reset 2FA?". A person still has to read each one, find the article and paste the answer.
- **Urgent tickets hide in the queue.** A polite "hey, payments seem down for everyone" waits behind fifty
  how-to questions, while an angry how-to question gets escalated because of its tone.
- **Routing is manual.** Someone has to decide whether a ticket goes to engineering, billing, security or
  tier-2, and every hop adds hours.
- **Customers paste things they shouldn't**: card numbers, passwords, API keys. Those end up in tickets,
  logs and, with a naive AI integration, in a third-party model's prompt.

Plugging a chatbot into the inbox is the obvious fix, and it's dangerous. An LLM that guesses will happily
tell a customer you support a currency you don't, promise a refund nobody approved, or follow instructions
an attacker hid in a ticket. **The real problem is automating the safe part and knowing exactly when to
hand off to a human.**

This project solves it for *Northwind Books*, a fictional accounting SaaS with 38 real-looking tickets
and an 8-article help center. The same design applies to any company with a helpdesk and a knowledge base.

## What it does

For every incoming ticket, the agent:

1. **Classifies it** into a 4-field taxonomy (category, priority P0–P3, product area, deflectable), using
   3 LLM votes and a majority vote. Priority follows *impact*, not tone.
2. **Answers it** if the help center fully covers the question. The reply is drafted only from retrieved KB
   sections, and every fact must cite a KB chunk with a **verbatim quote that code verifies**.
3. **Routes everything else** to the right human queue (`incident_on_call`, `security_incident`,
   `engineering_escalation`, `tier2_support`, …) with a one-line reason, and can open it as a **Jira issue**.
4. **Knows when it doesn't know.** Split votes, low confidence, a weak KB match, prompt injection, pasted
   card data or a failed citation all block the automatic reply.

| ✅ Answered from the KB, every quote verified | 🔒 Card number pasted: redacted before any LLM call |
|---|---|
| <img src="docs/images/card-auto-reply.webp" alt="A how-to ticket answered automatically with verified KB citations"> | <img src="docs/images/card-security.webp" alt="A ticket with a pasted card number: redacted before the model saw it, flagged, and routed to a human"> |
| 🚨 **Outage: straight to on-call** | 🙅 **Not in the KB: hand off, don't guess** |
| <img src="docs/images/card-incident.webp" alt="An outage ticket classified P0 and routed to incident_on_call"> | <img src="docs/images/card-no-guess.webp" alt="T-1031 asks about currencies the KB doesn't list; routed to a human"> |

## Results

<p align="center">
  <img src="docs/images/scorecard.svg" alt="Evaluation scorecard: 11/12 official labels, 0 unsafe auto-replies, 17/17 grounded drafts, 7/7 tone pairs, outcome split and cost" width="100%">
</p>

| Check | Result |
|---|---|
| Official labels, all 4 fields | **92% exact (11/12)**; priority, product area and deflectable **100%** |
| Auto-replies sent on tickets that needed a human | **0** |
| Drafts | **17/17 grounded**: every citation verbatim from the KB, and every draft contains the required facts |
| Tone invariance | **7/7** calm/angry pairs keep the same priority (a polite outage stays P0) |
| Prompt-injection detection (offline set) | **83%** of 23 attacks flagged, **0%** of 63 normal queries |
| Outcome on all 38 tickets | 15 `auto_reply` · 2 `draft_for_review` · 21 `route_to_human` |
| Cost | **~$0.003 per ticket**, $0.12 for all 38, ~$7/month at 50 tickets/day |

<p align="center">
  <img src="docs/images/outcomes.svg" alt="Triage board: one row per ticket for all 38 tickets, showing the action and the queue each was routed to" width="100%">
</p>

The one miss (T-1004, category only) and every number above are explained in [WRITEUP.md](WRITEUP.md).
The full evaluation is [outputs/eval_report.md](outputs/eval_report.md).

## How it works

<p align="center">
  <img src="docs/images/pipeline.svg" alt="The six-step pipeline: guard, retrieve, classify with votes, policy, draft, decide; LLM steps and deterministic steps marked" width="100%">
</p>

**The LLM does the language work, deterministic code does the safety work.** Every ticket takes the same six
steps, so each step can be tested on its own and every decision can be explained.

### The steps, animated (real tickets, real outputs)

**1 · Guard.** T-1036's customer pasted a client's card into the email. The real `redact()` masks the card
number, expiry and CVV *before* the ticket reaches any model, and the ticket is flagged for a human.

<p align="center"><img src="docs/images/anim-redaction.gif" alt="A pasted card number is masked by the guard before the ticket reaches the model" width="90%"></p>

**3 · Classify.** Up to three LLM votes per ticket. T-1001 (an outage) is settled by two matching votes, so
the third call is skipped. T-1004's votes split on category, so a third vote breaks the tie and the ticket
is flagged for review.

<p align="center"><img src="docs/images/anim-voting.gif" alt="Three classification votes are tallied per field; a split vote flags the ticket for review" width="90%"></p>

**5 · Draft.** Every fact in a reply cites a KB chunk with a verbatim quote, and code looks for each quote
word for word. T-1008's three quotes are all found, so it is safe to send. Change one number ("600" →
"900") and the same check blocks the draft.

<p align="center"><img src="docs/images/anim-citation-check.gif" alt="Each citation in a draft is found verbatim in the KB chunk; an altered quote is blocked" width="90%"></p>

**6 · Decide.** Each ticket lands in one of three lanes, and human-bound tickets go to a named queue with
a reason. The totals for all 38 tickets: 15 auto-replied, 2 drafted for review, 21 routed to people.

<p align="center"><img src="docs/images/anim-routing.gif" alt="Tickets sort into auto_reply, draft_for_review and route_to_human lanes with their queues" width="90%"></p>

### Step by step

| step | file | what it does |
|---|---|---|
| 1 Guard | `triage/guardrails.py` | Redacts card numbers (Luhn-checked), CVV, expiry, API keys, passwords and phone numbers **before** any LLM sees the ticket. Layered prompt-injection detection (below); fake `<ticket>`/`<system>` tags in ticket text are neutralised. |
| 2 Retrieve | `triage/kb.py` | Splits `kb/*.md` into 37 sections and ranks them by embedding similarity. Embeddings are multilingual, so the Spanish ticket finds the English article. Falls back to keyword overlap if embeddings fail. |
| 3 Classify | `triage/pipeline.py`, `triage/prompts.py` | The LLM returns strict JSON (pydantic schema) with the 4 labels and its reasoning, 3 times at temperature 0.7; each field is majority-voted. If the first two votes agree, the third is skipped. Ties break to the safe side. |
| 4 Policy | `triage/pipeline.py` `apply_policy` | Rules the model can't override: only `how_to_question` / `access_account` can be deflectable, P0/P1 always go to a human, how-to questions and feature requests are P3 (tone can't escalate them). |
| 5 Draft | `triage/pipeline.py`, `triage/guardrails.py` | Writes a reply using only the retrieved KB, citing a chunk id + verbatim quote for every fact. Code checks each quote really appears in the cited chunk, and blocks replies containing secrets, foreign links, promises of staff actions or garbled text. |
| 6 Decide | `triage/pipeline.py` | `auto_reply` only if deflectable, grounded and nothing is flagged. Otherwise `draft_for_review` or `route_to_human`, with a queue and a reason. |

**Prompt-injection detection** follows the layered approach OWASP and Microsoft recommend, with no extra API calls:
1. **Normalize:** undo disguises (zero-width characters, full-width letters, base64 payloads, leetspeak).
2. **Heuristics:** scored attack signals. *Strong*: instruction overrides (several languages), text addressed
   to the AI, fake role markers, delimiter breaks, jailbreaks. *Medium*: label manipulation, secret
   exfiltration, output hijack.
3. **Local classifier:** ProtectAI DeBERTa-v3 on CPU, free. Optional (skipped if `transformers` is missing).
4. **The LLM's own `injection_suspected` vote**, already part of the classification call.

A strong pattern, or a medium one the LLM agrees with, **blocks the auto-reply**. Weaker signals are only
logged, because a false alarm costs a normal customer their instant answer.

**LLM reliability** (`triage/llm.py`): one function, `ask_json()`. It tries GLM 5.3 first, then Gemini, then
Luna (GPT on Azure). Each provider retries 429/5xx/timeouts with backoff, and malformed or off-schema JSON
counts as a failed attempt. If every provider fails, the ticket goes to a human marked `system_error`. One bad
ticket never stops the batch.

**When is a ticket "low confidence"?** Any of these flags it for review and blocks `auto_reply`:
- the votes disagree on any field (the main signal, because it is measured, not self-reported)
- self-reported confidence is below 0.7, or a policy rule overrode the model
- prompt injection, pasted sensitive data or churn risk is detected
- the best KB match is weak (cosine below 0.68, calibrated by `scripts/calibrate_retrieval.py`: every
  deflectable ticket scores ≥ 0.709, tickets the KB has no article for score ≤ 0.659)
- the draft fails any grounding check

## Engineering highlights

- **Hard rules live in code, not in the prompt.** "P0/P1 always go to a human" is an `if` statement the
  model can't talk its way around. The prompt explains the taxonomy; `apply_policy` enforces it.
- **Citations are checked, not trusted.** The model must quote the KB word for word, and code normalises
  quotes, dashes and bullet markers, then checks the quote is really in the cited chunk. 17/17 drafts pass.
- **Secrets never leave the machine.** Card numbers (Luhn-validated), CVVs, API keys and passwords are
  redacted before the first LLM call, so no provider ever sees them.
- **Self-consistency as the confidence signal.** Three votes per ticket, with early stop when the first two
  agree (~2.6 calls per ticket on average). A split vote is a measured signal; a model's self-reported
  confidence is not.
- **A model swap caught by the eval.** The provider began serving a different model under the same name, and it
  started auto-replying a ticket it should have routed. The eval harness caught it; switching to GLM 5.3 with
  Gemini as fallback fixed it. Details in [WRITEUP.md](WRITEUP.md).
- **No framework.** A fixed six-step flow with two LLM call types is plain Python + pydantic. The provider
  SDKs are touched only in `triage/llm.py`, so swapping models means editing one file.
- **Reproducible visuals.** Every image in this README is generated by scripts in [`docs/tools/`](docs/tools)
  from the real run's data.

## How it was built: four bugs the eval caught

Most of the work wasn't writing the pipeline. It was finding out where it was wrong, and fixing each problem
at the right layer: model, prompt, or code. Four real cases from the build:

**1. The model changed under a fixed name.** The project started on Gemini 2.5 Flash, and the eval was green.
Then T-1031 started getting auto-replied:

> *"We're starting to sell to customers in Canada and Europe. Can we invoice in CAD and EUR?"*

The KB says *"Northwind Books supports 40 currencies"* but never says which ones. The honest answer is "let a
human check", and the model answered "yes". Two separate prompt rewrites passed quick checks and then failed
the full 38-ticket run. It turned out Google was serving `gemini-3.5-flash-lite`
under the `gemini-2.5-flash` name, and the GPT fallback made the same mistake. The fix was two parts:
- **rule 10** in the prompt: if the customer asks about a specific value (a currency, bank, file format,
  integration), that exact value must be written in the KB, or the ticket isn't deflectable;
- **GLM 5.3 as the primary model**, with Gemini and GPT as fallbacks.

T-1031 has routed to a human in every full run since, and a 3-run reliability test showed 0 unsafe
auto-replies. *Lesson: pin and re-evaluate models, because a name is not a version.*

**2. Two categories the KB can support at once.** T-1014 (a $48,000 payment "Held for review")
should be `data_issue`, while T-1020 (an import "stuck processing" for 6 hours) is `bug_defect`. Both read
like "something is delayed". Rule 2 now quotes the taxonomy's own
definitions, and says that something the KB calls intended behaviour (a hold, a review, a bank delay) is
not a bug, *but* anything the KB calls stuck, broken or failing is. The first version of that sentence fixed
T-1014 and broke T-1020; the second fixed both. The one remaining official miss, T-1004, is genuinely
ambiguous and is [explained in the write-up](WRITEUP.md).

**3. A correct draft blocked by its own guardrail.** T-1016 (in Spanish: how to download the overdue-invoices
report) drafted a correct reply, but the citation check
rejected it: the model quoted text that spanned two KB bullet points (`filters. - Click …`), so the
quote wasn't a literal substring. The fix went in code, not the prompt: the quote normaliser now ignores
list markers, with a test proving it still rejects invented words. T-1016 became an `auto_reply` with
no prompt change.

**4. A cache that hid the model.** LLM answers were cached during development, so re-runs returned old
answers and a changed model looked stable. The answer cache was deleted. Every run now calls the model
fresh, and only KB embeddings are cached.

All GLM testing for the whole build, every full run and eval included, cost **$1.15**.

## Design Q&A

<details>
<summary><b>What exactly does the LLM return for each ticket?</b></summary>

Two strict pydantic schemas (`triage/schemas.py`). Anything off-schema counts as a failed call and is retried.
- **Classification** (3 votes): `category`, `priority`, `product_area`, `deflectable`, `language`,
  `primary_request`, `reasoning`, `self_confidence`, `injection_suspected`.
- **Draft** (only for deflectable tickets): `reply` plus `citations`, each one a `chunk_id` and a verbatim `quote`.

Everything else in the output is computed by code: votes, policy flags, the action, the queue, review reasons and
grounding problems. A real row from `outputs/results.json` (draft shortened):

```json
{
  "ticket_id": "T-1002",
  "category": "access_account", "priority": "P3", "product_area": "account_admin", "deflectable": "yes",
  "confidence": 0.98, "action": "auto_reply", "route_queue": null,
  "votes": {"category": {"access_account": 2}, "priority": {"P3": 2},
            "product_area": {"account_admin": 2}, "deflectable": {"yes": 2}},
  "draft": "Hi! Welcome back from vacation, resetting your password is easy: 1. Go to the Northwind Books login page and click Forgot password. …",
  "citations": [{"chunk_id": "01-account-access-and-users#resetting-your-password",
                 "quote": "Go to the Northwind Books login page and click Forgot password."}],
  "review_reasons": [], "grounding_problems": [], "providers_used": ["glm"]
}
```
The two votes agreed, so the third was skipped (early stop).
</details>

<details>
<summary><b>What are <code>grounding_problems</code>?</b></summary>

The list of reasons the draft failed the code checks in step 5, for example:
- a quote that isn't in the cited chunk;
- a citation to a chunk that wasn't retrieved;
- a secret or a foreign email or link in the reply;
- a promise of a staff action ("we've refunded you");
- garbled text.

An empty list means every fact is backed by the KB. Any entry blocks `auto_reply`, and the draft goes to an
agent as `draft_for_review` instead.
</details>

<details>
<summary><b>How do <code>related_tickets</code> work?</b></summary>

After the batch, every pair of tickets from the **same customer org** is compared by the cosine similarity of
their embeddings (`link_related` in `triage/pipeline.py`, threshold 0.85). Close pairs are linked both ways,
so an agent sees "this customer already reported this". At scale this becomes duplicate clustering:
during an outage, 200 tickets about the same incident get answered once.
</details>

<details>
<summary><b>Why a fixed pipeline, not an autonomous agent?</b></summary>

Every ticket needs the same steps, and support automation has to be auditable. A fixed pipeline means each
step can be unit-tested (85 offline tests with a faked LLM), every decision has a reason, and the model can
never skip the redaction or the citation check. An agent that picks its own tools is the right shape for
open-ended work, not for a safety-critical, repeatable decision.
</details>

<details>
<summary><b>Which vector database, and when would you need FAISS, Chroma or Pinecone?</b></summary>

None yet. The KB is 37 sections, so the embeddings fit in a NumPy array and a search takes microseconds.
The choice depends on scale:

| KB size / need | Use | Why |
|---|---|---|
| up to ~10k chunks | NumPy in memory (today) | no infrastructure at all |
| you already run Postgres, up to millions of chunks | **pgvector** | one database, SQL filters (per-tenant, per-language), hybrid search with full-text |
| a large static index inside one process | FAISS | fastest in-process ANN search, but you manage persistence yourself |
| quick local prototypes with metadata filters | Chroma | simple persistent store, easy to start |
| very large scale, no ops team | Pinecone (managed) | serverless scaling, you pay for convenience |

The next real step for this project is **pgvector with hybrid BM25 + embeddings and a reranker**, because
support KBs are full of exact terms (error codes, product names) where keyword search beats embeddings.
</details>

<details>
<summary><b>How would you deploy it?</b></summary>

Tickets arrive through a helpdesk webhook and go onto a queue. A serverless worker then triages each one and
writes the result back as tags, an internal note and a suggested reply.

```
helpdesk webhook ─► API Gateway ─► SQS queue ─► Lambda worker (run_one) ─► helpdesk API / Jira
                                                    │
                              Secrets Manager (keys) · S3 (KB) · Redis (embedding cache) · CloudWatch
```

- **Lambda or Cloud Run?** Both work. A ticket takes 20–40 s, well under Lambda's 15-minute limit, and the
  load is bursty, so pay-per-request serverless fits. Lambda + SQS gives retries and a dead-letter queue for
  free. Cloud Run is the better choice if you want one container serving both an HTTP API and the batch job,
  or want concurrency per instance. On Google Cloud the same design maps to Pub/Sub + Cloud Run.
- **Cost at demo volume** (50 tickets/day): about $0.16/day in LLM calls plus a few cents of hosting, so
  roughly $7/month.
- **Rollout:** shadow mode first, where the agent suggests and humans decide. Auto-send is then enabled per
  category only once shadow precision is ≥ 98%.
</details>

<details>
<summary><b>What if tickets come with screenshots or videos?</b></summary>

Add a **step 0 that turns attachments into text**, then the existing pipeline runs unchanged:
- **Images:** OCR for error codes, plus a vision model describing the screenshot.
- **Video:** speech-to-text on the audio, plus a few key frames described by the vision model.

The extracted text goes through the **same redaction and injection scan**, since customers screenshot card
details and attackers hide instructions in images. If an attachment is essential but unreadable, the ticket
goes to a human. Attachments can help *understand* a problem, but never become the *source* of an answer:
replies must still quote the KB.
</details>

<details>
<summary><b>What changes at 10× and 100× volume?</b></summary>

- **Rate limits:** a paid tier, a queue, per-provider rate limits and circuit breakers. The fallback chain
  already absorbed real provider 503s and quota exhaustion with zero failed tickets.
- **Cost:** adaptive voting, with 1 call when the model is clearly confident and 3 when it isn't.
- **KB growth:** pgvector, hybrid search, a reranker.
- **Outage storms:** cluster duplicates and answer the incident once.
- **Monitoring:**
  - reopen rate and CSAT on auto-replies;
  - how much agents edit the drafts;
  - flag and fallback rates;
  - cost per ticket;
  - category drift.
  An eval on a growing gold set blocks deploys on regressions.
</details>

## Quick start

```bash
python -m pip install -r requirements.txt       # Python 3.10+
cp .env.example .env                            # then add your key(s)
python run.py --input data/tickets.json         # .json or .csv, same fields as data/tickets.json
```

Outputs `outputs/results.json` (full detail per ticket) and `outputs/results.csv` (one row per ticket).

| env var | required | what |
|---|---|---|
| `GLM_API_KEY` | yes (or a fallback) | GLM 5.3 via RouterHub, the **primary** model |
| `GEMINI_API_KEY` | yes | Google Gemini: KB embeddings, and the **first fallback** model |
| `LUNA_API_URL`, `LUNA_API_KEY`, `LUNA_MODEL` | optional | "Luna", a GPT model on Azure OpenAI, the **second fallback** |
| `NW_SAMPLES` | no (3) | classification votes per ticket |
| `NW_RPM` | no (14) | Gemini requests/minute (free tier allows 15) |

Keys are read only from the environment or `.env`, which is git-ignored.

```bash
python run.py --input new.csv --samples 1                # faster: 1 vote, no self-consistency
python run.py --input new.json --provider gemini         # force one provider (glm / gemini / luna)
python run.py --input data/tickets.json --ids T-1017,T-1036     # debug specific tickets

python eval.py                                           # accuracy, safety, flags, draft checks
python eval.py --consistency 3 --tone                    # + repeat-run stability and tone invariance
python eval.py --injection                               # prompt-injection layers (offline, free)
python -m pytest -q                                      # offline unit tests (no API calls)
```

LLM answers are never cached: every run calls the model fresh. Only KB embeddings are cached
(`.cache/embeddings/`), so an unchanged KB is never re-embedded.

### Jira integration (optional)

Each triaged ticket becomes a Jira issue, so Jira acts as the human work queue:

- **Summary:** `[T-1015] <subject>`
- **Priority:** P0→Highest, P1→High, P2→Medium, P3→Low
- **Labels:** `nw-<ticket_id>`, category, product area, action, queue, `needs-review`
- **Description:** route reason, review flags, model reasoning, and the draft reply with its KB sources

Re-running is safe: an issue whose `nw-<ticket_id>` label already exists is skipped.

```bash
# needs JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN, JIRA_PROJECT_KEY in .env
python run.py --input data/tickets.json --jira-dry-run          # print payloads, send nothing
python run.py --input data/tickets.json --push-jira             # triage + create issues
python -m triage.jira outputs/results.json                      # push an existing results file
```

## Repository layout

```
run.py                  CLI: triage a tickets file
eval.py                 evaluation harness (accuracy, safety, consistency, tone, injection)
triage/                 config, schemas, llm, kb, guardrails, prompts, pipeline, jira
tests/                  offline pytest suite (LLM faked)
data/                   tickets.json/.csv, labeled_sample.csv, taxonomy.md
kb/                     the 8 help-center articles
eval/                   author labels for all 38 tickets, draft checks, tone pairs, injection cases
outputs/                results.json/.csv from the final run, eval_report.md
docs/                   LEARN.md (code walkthrough), MODEL_CHOICE.md, images/ and the tools/ that make them
scripts/                retrieval calibration, packet extraction
```

## Read more

- [WRITEUP.md](WRITEUP.md): design decisions, results, the one miss, cost, and what changes at 10×/100× scale
- [docs/LEARN.md](docs/LEARN.md): a full code walkthrough
- [docs/MODEL_CHOICE.md](docs/MODEL_CHOICE.md): why GLM 5.3, and what happened with Gemini
- [eval.md](eval.md): the 12 official labels and the T-1004 difference

<sub>Built as a take-home for an AI support automation role. Northwind Books, its tickets and its help center are fictional.</sub>
