# Northwind Books: Support Ticket Triage & Deflection Agent

The pipeline classifies support tickets against the 4-field taxonomy and drafts replies for FAQ-style tickets.
Each draft is grounded in the help-center KB and checked before it can be sent. Every other ticket goes to the
right human queue with a short reason attached.

**The one command:**

```bash
python run.py --input path/to/new_tickets.json      # .json or .csv, same fields as data/tickets.json
```

Outputs `outputs/results.json` (full detail per ticket) and `outputs/results.csv` (one row per ticket).
The write-up is [WRITEUP.md](WRITEUP.md). The latest evaluation is [outputs/eval_report.md](outputs/eval_report.md). The 12 official labels and the one T-1004 difference are explained in [eval.md](eval.md).
A full code walkthrough is in [docs/LEARN.md](docs/LEARN.md).

## Setup

```bash
python -m pip install -r requirements.txt       # Python 3.10+
cp .env.example .env                            # then add your key(s)
```

| env var | required | what |
|---|---|---|
| `GLM_API_KEY` | yes (or a fallback) | GLM 5.3 via RouterHub, the **primary** model (`glm-5.3-abliterated`) |
| `GEMINI_API_KEY` | yes | Google Gemini: KB embeddings, and the **first fallback** model |
| `LUNA_API_URL`, `LUNA_API_KEY`, `LUNA_MODEL` | optional | "Luna", a GPT model on Azure OpenAI (Responses API), the **second fallback** |
| `NW_SAMPLES` | no (3) | classification votes per ticket |
| `NW_RPM` | no (14) | Gemini requests/minute (free tier allows 15). Raise it on a paid key |

Keys are read only from the environment or `.env`, which is git-ignored.

## Usage

```bash
python run.py --input data/tickets.json                  # full run (3 votes per ticket)
python run.py --input new.csv --samples 1                # faster: 1 vote, no self-consistency
python run.py --input new.json --provider gemini         # force one provider (glm / gemini / luna)
python run.py --input data/tickets.json --ids T-1017,T-1036              # debug specific tickets

python eval.py                                           # accuracy, safety, flags, draft checks
python eval.py --consistency 3 --tone                    # + repeat-run stability and tone-invariance
python eval.py --injection                               # prompt-injection layers (offline, free)
python -m pytest -q                                      # offline unit tests (no API calls)
```

### Jira integration (optional)

Each triaged ticket becomes a Jira issue, so Jira acts as the human work queue:

- **Summary:** `[T-1015] <subject>`
- **Priority:** P0→Highest, P1→High, P2→Medium, P3→Low
- **Labels:** `nw-<ticket_id>`, category, product area, action, queue, `needs-review`
- **Description:** route reason, review flags, model reasoning, and the draft reply with its KB sources

Re-running is safe: an issue whose `nw-<ticket_id>` label already exists is skipped.
If the project hides the priority field, the issue is created without it.

```bash
# needs JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN, JIRA_PROJECT_KEY in .env
python run.py --input data/tickets.json --jira-dry-run          # print payloads, send nothing
python run.py --input data/tickets.json --push-jira             # triage + create issues
python -m triage.jira outputs/results.json                      # push an existing results file
```

LLM answers are never cached: every run calls the model fresh. Only KB embeddings are cached
(`.cache/embeddings/`), so an unchanged KB is never re-embedded.

## How it works

```
ticket ─► 1 Guard ─► 2 Retrieve ─► 3 Classify ×N ─► 4 Policy ─► 5 Draft ─► 6 Decide
          redact      KB sections    majority vote     hard rules   only if      auto_reply /
          secrets,    (Gemini        per field         from the     deflectable  draft_for_review /
          spot        embeddings,                      taxonomy     + citation   route_to_human
          injection   keyword                                       check        (+ queue, reason)
                      fallback)
```

| step | file | what it does |
|---|---|---|
| 1 Guard | `triage/guardrails.py` | Redacts card numbers (Luhn-checked), CVV, expiry, API keys, passwords and Indian phone numbers **before** any LLM sees the ticket. Layered prompt-injection detection (see below), and fake `<ticket>`/`<system>` tags in ticket text are neutralised. |
| 2 Retrieve | `triage/kb.py` | Splits `kb/*.md` into sections (37 chunks) and ranks them by embedding similarity. Embeddings are multilingual, so the Spanish ticket finds the English article. If embeddings fail, it falls back to keyword overlap. |
| 3 Classify | `triage/pipeline.py`, `triage/prompts.py` | The LLM returns strict JSON (pydantic schema) with the 4 labels and its reasoning. It runs N=3 times at temperature 0.7 and each field is majority-voted. If the first two votes agree, the third is skipped. Ties break to the safe side (`no`, more urgent priority). |
| 4 Policy | `triage/pipeline.py` `apply_policy` | Deterministic rules the model can't override: only `how_to_question` / `access_account` can be deflectable, P0/P1 always go to a human, and how-to questions and feature requests are P3 (tone can't escalate them). |
| 5 Draft | `triage/pipeline.py`, `triage/guardrails.py` | Writes a reply using only the retrieved KB, with a citation (chunk id + verbatim quote) for every fact. Code then checks that each quote really appears in the cited chunk. The reply is also blocked if it contains secrets, foreign emails/links, promises of staff actions, or garbled text. |
| 6 Decide | `triage/pipeline.py` | `auto_reply` only if deflectable, grounded, and nothing is flagged. Otherwise `draft_for_review` or `route_to_human` with a queue (`incident_on_call`, `security_incident`, `engineering_escalation`, `tier2_support`, …) and a reason. |

**Prompt-injection detection** (`guardrails.py`, section 2) follows the layered approach OWASP and
Microsoft recommend, with no extra API calls:

1. **Normalize:** undo disguises (zero-width characters, full-width letters, base64 payloads, leetspeak).
2. **Heuristics:** scored attack signals. "Strong" patterns are unambiguous: instruction overrides
   (in several languages), text addressed to the AI, fake role markers, delimiter breaks, jailbreaks.
   "Medium" patterns: label manipulation, secret exfiltration, output hijack.
3. **Local classifier:** ProtectAI DeBERTa-v3, running on CPU for free. Optional; skipped if
   `transformers` isn't installed, or with `--no-injection-model`.
4. **The LLM's own `injection_suspected` vote**, already part of the classification call.

There are two verdict levels, because a false alarm costs a normal customer their automatic answer:
- **FLAG** (blocks `auto_reply`): a strong pattern, or a medium pattern the LLM independently agrees with.
- **WATCH** (logged only, the customer is still answered): any weaker signal, e.g. the classifier alone,
  which false-alarms on ~14% of legitimate tickets and is English-only.

Offline result (`python eval.py --injection` → [outputs/injection_report.md](outputs/injection_report.md)),
on 23 attacks and 63 legitimate texts (including 26 normal queries that *sound* like attacks):

| | attacks caught | normal queries flagged |
|---|---|---|
| original single regex | 43% | 8% |
| **FLAG verdict now** | **83%** (and medium + LLM vote catches more live) | **0%** | Detection is the alarm, not the wall:
the model has no tools or secrets, its output is schema-locked and filtered, and a flag blocks `auto_reply`.

**LLM reliability** (`triage/llm.py`): there is one function, `ask_json()`. It tries GLM 5.3 first, then
Gemini, then Luna. Each provider retries 429/5xx/timeouts with backoff (Gemini is also rate-limited
client-side and honors the server's `retry in Ns`). Malformed or off-schema JSON counts as a failed
attempt and is retried. After 3 failed attempts it moves to the next provider. If every provider fails,
the ticket goes to a human marked `system_error`. One bad ticket never stops the batch.

**When is a ticket "low confidence"?** It is flagged (`needs_human_review`, with reasons) if any of these hold:
- the N votes disagree on any field
- the model's self-reported confidence is below 0.7
- a policy rule overrode the model
- prompt injection was detected
- the customer pasted sensitive data
- the ticket shows churn risk
- the best KB match is weak (cosine below 0.68, calibrated with `scripts/calibrate_retrieval.py`: every
  deflectable ticket scores ≥ 0.709 and tickets the KB has no article for score ≤ 0.659)
- the draft fails any grounding check

Vote agreement is the main signal because it is measured, unlike self-reported confidence.
`confidence` in the output = min(lowest field agreement, self-confidence).

## Repo layout

```
run.py                  CLI: triage a tickets file
eval.py                 evaluation harness
triage/                 config, schemas, llm, kb, guardrails, prompts, pipeline, jira
tests/                  offline pytest suite (LLM faked)
data/                   tickets.json/.csv, labeled_sample.csv, taxonomy.md
kb/                     the 8 help articles
eval/                   author_labels.csv (my labels for all 38), draft_checks.json, tone_pairs.json
outputs/                results.json/.csv from a full run, eval_report.md
scripts/extract_packet.py  rebuilds data/ and kb/ from the assignment .docx
```

## Why no framework

The pipeline is a fixed six-step flow with two LLM call types. Plain Python with pydantic keeps every step
visible and easy to change live, and avoids carrying LangChain's abstractions. The provider SDK is only
touched inside `triage/llm.py`, so swapping models means editing one file.
