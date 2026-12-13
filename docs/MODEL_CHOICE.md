# Which LLM should the pipeline use? (researched 2026-12-13)

## What the model has to do

Per ticket, about 2.6 calls, roughly 4.4k input and 0.6k output tokens:

1. **Classify.** Return strict JSON (enums for category, priority, area and deflectable), up to 3 samples for a majority vote. Some tickets are in Spanish, and some contain prompt-injection attempts.
2. **Draft.** Write a short reply grounded only in 4 KB sections, with verbatim-quote citations.

So the model needs reliable structured output, good instruction following, a low hallucination rate when grounded, multilingual support, low cost and moderate latency. It does not need frontier reasoning.

## First finding: `gemini-2.5-flash` is no longer what answers

The config asks for `gemini-2.5-flash`, but the API reports a different serving model (checked live today with one call, `resp.model_version`):

```
models.get:  models/gemini-2.5-flash | Gemini 2.5 Flash | 001
served by:   gemini-3.5-flash-lite
```

Google's deprecations page is the source for this redirect. Web snapshots disagree on the date (Oct 16, 2026, Dec 1, 2026, or "no date announced"), but the live response above settles what actually happens.

What it means:
- **Pin the model by name.** Set `NW_GEMINI_MODEL=gemini-3.5-flash-lite`, so the config states what really runs.
- **Re-run the eval on it.** Some of the cached results were produced before the switch.
- **The LLM cache key does not include the model name.** Pinning changes nothing for cached answers; use `--no-cache` to measure the new model fresh.

## Shortlist

Cost per ticket = 4.4k input + 0.6k output at list price. Thinking tokens are extra and billed as output.

| # | Model | $ / 1M in / out | ≈ $ / ticket | Evidence |
|---|---|---|---|---|
| 1 | **Claude Haiku 5.5** (`claude-haiku-5-5`, Oct 2026) | $0.10 / $0.50 (prompts ≤ 100k) | ≈ $0.0007 | Artificial Analysis Intelligence Index 19 at low effort, 25 medium, 37 max; 217–258 tok/s; AA-Omniscience non-hallucination 65.8% (max). Anthropic positions it for high-volume classification, extraction and routing and calls it its most prompt-injection-resistant Haiku (vendor claim). |
| 2 | **Gemini 3.5 Flash-Lite** (what we run today) | $0.30 / $2.50 | ≈ $0.0028 (today's cost) | AA Intelligence Index 12; 326 tok/s; Omniscience non-hallucination 73.3% (the best of this list) |
| 3 | **GPT-6 Luna** (Azure Foundry) | $0.10 / $0.50 | ≈ $0.0007 | AA Index 9 non-reasoning, 18 medium, 28 max; first token in 1.4s. **Omniscience non-hallucination only 20.7%**, a grounding risk. |
| 4 | Gemini 2.5 Flash-Lite | $0.10 / $0.40 | ≈ $0.0007 | Vectara hallucination rate **3.3%** (3rd overall) vs 7.8% for `gemini-2.5-flash` |
| 5 | GPT-5.4 nano | $0.20 / $1.25 | ≈ $0.0016 | Vectara hallucination rate **3.1%** (2nd overall); IFBench 75.9%. Marked deprecated by AA. |

**Rejected on cost:**
- **Gemini 3.6/3.8 Flash** ($0.75 / $3.75, rising to $1.50 / $7.50 in Jan 2027) and **Gemini 4 Hydrogen** ($1.50 / $7.50) score higher but cost 2–4× more. Not needed for a 4-field classification.
- **Open-weight: DeepSeek-V4.1-Flash** (Vectara 4.2%, AA Index 32 at max) is strong, but there is no clear per-token price, and self-hosting adds operations work.

## Recommendation

**Today, with no code change:** pin `gemini-3.5-flash-lite` and re-run `python run.py --input data/tickets.json --no-cache` and `python eval.py`. It is what is already serving us, it has the best grounding score in the shortlist, and the cost stays at about $0.003 per ticket.

**Best value, if we add a provider: Claude Haiku 5.5 as primary.**
- **Why:** about ¼ of the current cost, a higher AA index than 3.5 Flash-Lite at low effort, built for classification and routing, and stated injection hardening.
- **Cost of switching:** a third client in `llm.py`, and two caveats.
  - **It rejects a non-default `temperature`.** Our 3-vote self-consistency sets temperature 0.7, so the votes would rely on the model's default sampling instead. Measure consistency again after switching.
  - **Effort is the quality knob,** and the default is `medium`. Use `low` for classification and `medium` for drafting. Verify token counts with `count_tokens` because the tokenizer differs.
- **Fallback:** keep the Azure GPT model (Luna) we already use. Our verbatim-quote check catches its grounding weakness, but watch `grounding_problems` in the eval.

**Decide with our own eval, not leaderboards.** The deciding numbers are ours:
- official-label accuracy;
- 0 unsafe auto-replies;
- consistency;
- the draft fact checks.

Any candidate must match today's 11/12, 0 unsafe and 17/17 drafts before it replaces the current model.

## Caveats on the evidence

- No public source yet scores the late-2026 models (Haiku 5.5, GPT-6 Luna, Gemini 3.5+) on the Vectara grounded-summary leaderboard. Its newest entries are early 2026.
- AA-Omniscience measures knowledge questions, not grounded RAG writing, so it is only a proxy for our draft step.
- FACTS Grounding returned no data. LMArena, JSON-mode reliability and multilingual scores were not found for these models.
- Prompt-injection resistance for Haiku 5.5 is Anthropic's claim, not an independent test. Our own `python eval.py --injection` suite is the real check.
- Prices and model lifecycles change monthly. Re-check the pricing pages before deciding.

## Sources

- Gemini deprecations: https://ai.google.dev/gemini-api/docs/deprecations
- Gemini pricing: https://ai.google.dev/gemini-api/docs/pricing
- Forum: early 2.5-flash shutdown reports: https://discuss.ai.google.dev/t/gemini-2-5-flash-deprecated-without-warning-earlier-than-shutdown-date/174217
- Gemini 3.5 Flash-Lite model card: https://deepmind.google/models/model-cards/gemini-3-5-flash-lite/
- Claude pricing: https://platform.claude.com/docs/en/about-claude/pricing
- Claude models overview: https://platform.claude.com/docs/en/about-claude/models/overview
- Claude Haiku 5.5: https://platform.claude.com/docs/en/models/haiku-5-5/overview
- OpenAI pricing: https://developers.openai.com/api/docs/pricing
- GPT-6 Luna on Azure: https://azure.microsoft.com/en-us/blog/gpt-6-astra-sol-and-luna-for-production-agents-in-microsoft-foundry/
- Artificial Analysis model pages:
  - https://artificialanalysis.ai/models/claude-haiku-5-5
  - https://artificialanalysis.ai/models/gemini-3-5-flash-lite
  - https://artificialanalysis.ai/models/gpt-6-luna
  - https://artificialanalysis.ai/models/gpt-5-4-nano
  - https://artificialanalysis.ai/leaderboards/models
- Vectara hallucination leaderboard: https://github.com/vectara/hallucination-leaderboard
- MTEB leaderboard (embeddings): https://huggingface.co/spaces/mteb/leaderboard
