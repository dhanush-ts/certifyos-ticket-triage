"""LLM access in one function: ask_json().

- GLM 5.3 (RouterHub) is the primary provider; Gemini, then Luna (GPT on Azure OpenAI), are fallbacks.
- Every answer must parse as JSON and validate against a pydantic schema; if not,
  that attempt counts as a failure (retried, then the other provider is tried).
- Transient errors (429 rate limit, 5xx, timeouts) are retried with backoff.
- Answers are never cached: every run calls the model fresh.
"""
import json
import logging
import random
import re
import sys
import threading
import time

import requests
from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from . import config

# Gemini 2.5 replies carry a "thought_signature" part next to the JSON. The SDK warns about
# it on every call while it builds response.parsed internally. It's harmless, so hide only that message.
logging.getLogger("google_genai.types").addFilter(
    lambda record: "non-text parts in the response" not in record.getMessage())


class LLMError(Exception):
    """Raised when no provider produced a valid answer."""


class RetryableError(Exception):
    def __init__(self, msg, wait_s=None):
        super().__init__(msg)
        self.wait_s = wait_s


# ---------------------------------------------------------------- usage counters
usage = {"glm_calls": 0, "gemini_calls": 0, "luna_calls": 0, "input_tokens": 0, "output_tokens": 0, "retries": 0,
         "cost_usd": 0.0}
_usage_lock = threading.Lock()


def _count(**kw):
    with _usage_lock:
        for k, v in kw.items():
            usage[k] += v


def _count_call(provider, input_tokens, output_tokens):
    """Count one successful call and its estimated cost at that provider's list price."""
    p = config.PRICE_PER_M[provider]
    _count(**{f"{provider}_calls": 1}, input_tokens=input_tokens, output_tokens=output_tokens,
           cost_usd=(input_tokens * p["input"] + output_tokens * p["output"]) / 1e6)


# ---------------------------------------------------------------- rate limiter
class RateLimiter:
    """Spaces calls evenly so we never exceed `rpm` requests per minute."""

    def __init__(self, rpm):
        self.interval = 60.0 / rpm
        self.next_slot = 0.0
        self.lock = threading.Lock()

    def wait(self):
        with self.lock:
            now = time.monotonic()
            slot = max(now, self.next_slot)
            self.next_slot = slot + self.interval
        time.sleep(max(0.0, slot - now))


_gemini_limiter = RateLimiter(config.GEMINI_RPM)
_gemini_client = None
# Circuit breaker: once Gemini says its DAILY quota is gone, stop asking it for the rest of the run.
_gemini_out_for_the_day = False


def _gemini():
    global _gemini_client
    if _gemini_client is None:
        _gemini_client = genai.Client(
            api_key=config.GEMINI_API_KEY,
            http_options=types.HttpOptions(timeout=config.REQUEST_TIMEOUT_S * 1000),
        )
    return _gemini_client


def glm_available():
    return bool(config.GLM_API_KEY)


def gemini_available():
    return bool(config.GEMINI_API_KEY) and not _gemini_out_for_the_day


def luna_available():
    return bool(config.LUNA_API_URL and config.LUNA_API_KEY and config.LUNA_MODEL)


# ---------------------------------------------------------------- providers
def _call_glm(system, user, schema, temperature):
    """GLM 5.3 through RouterHub (OpenAI-compatible chat completions, JSON mode).
    JSON mode does not enforce a schema, so the schema goes in the system prompt and _parse validates it."""
    body = {
        "model": config.GLM_MODEL,
        "temperature": temperature,
        "max_tokens": 8000,
        "messages": [
            {"role": "system", "content": system + "\n\nReturn ONLY a JSON object matching this JSON schema:\n"
                                          + json.dumps(schema.model_json_schema())},
            {"role": "user", "content": user},
        ],
        "response_format": {"type": "json_object"},
    }
    try:
        r = requests.post(config.GLM_API_URL, json=body, timeout=config.GLM_TIMEOUT_S,
                          headers={"Authorization": f"Bearer {config.GLM_API_KEY}"})
    except requests.RequestException as e:
        raise RetryableError(f"glm: {type(e).__name__}")
    if r.status_code == 429 or r.status_code >= 500:
        raise RetryableError(f"glm: HTTP {r.status_code}", float(r.headers.get("retry-after", 0)) or None)
    if r.status_code != 200:
        raise LLMError(f"glm: HTTP {r.status_code} {r.text[:200]}")
    data = r.json()
    u = data.get("usage") or {}
    _count_call("glm", u.get("prompt_tokens", 0), u.get("completion_tokens", 0))
    return (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""


def _call_gemini(system, user, schema, temperature):
    _gemini_limiter.wait()
    try:
        resp = _gemini().models.generate_content(
            model=config.GEMINI_MODEL,
            contents=user,
            config=types.GenerateContentConfig(
                system_instruction=system,
                temperature=temperature,
                response_mime_type="application/json",
                response_schema=schema,
                thinking_config=types.ThinkingConfig(thinking_budget=512),
            ),
        )
    except Exception as e:  # the SDK raises different types per transport; classify by message
        msg = str(e)
        if "PerDay" in msg:
            global _gemini_out_for_the_day
            if not _gemini_out_for_the_day:
                print("  gemini: daily quota exhausted, using the fallback for the rest of this run", file=sys.stderr)
            _gemini_out_for_the_day = True
            raise LLMError("gemini: daily quota exhausted")
        if any(code in msg for code in ("429", "RESOURCE_EXHAUSTED", "500", "502", "503", "504", "UNAVAILABLE", "timed out", "Timeout")):
            m = re.search(r"retry in ([\d.]+)s", msg)
            raise RetryableError(f"gemini: {msg[:120]}", float(m.group(1)) if m else None)
        raise LLMError(f"gemini: {msg[:200]}")
    meta = resp.usage_metadata
    _count_call("gemini",
                (meta.prompt_token_count or 0) if meta else 0,
                ((meta.candidates_token_count or 0) + (meta.thoughts_token_count or 0)) if meta else 0)
    # Read the answer parts ourselves. resp.text warns when the reply also carries
    # thinking metadata ("thought_signature"), which we never need.
    parts = (resp.candidates[0].content.parts or []) if resp.candidates and resp.candidates[0].content else []
    return "".join(p.text for p in parts if p.text and not p.thought)


def _strict_schema(schema):
    """Pydantic JSON schema -> OpenAI strict schema (no extra keys, every field required)."""
    s = schema.model_json_schema()

    def fix(node):
        if isinstance(node, dict):
            node.pop("title", None)
            if node.get("type") == "object":
                node["additionalProperties"] = False
                node["required"] = list(node.get("properties", {}))
            for v in node.values():
                fix(v)
        elif isinstance(node, list):
            for v in node:
                fix(v)

    fix(s)
    return s


def _call_luna(system, user, schema, temperature):
    # Note: Luna is a reasoning model and ignores `temperature`; vote diversity comes from sampling.
    payload = {
        "model": config.LUNA_MODEL,
        "input": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "text": {"format": {"type": "json_schema", "name": schema.__name__, "schema": _strict_schema(schema), "strict": True}},
        "reasoning": {"effort": "low"},
        "max_output_tokens": 4000,
    }
    try:
        r = requests.post(config.LUNA_API_URL, json=payload, timeout=config.REQUEST_TIMEOUT_S,
                          headers={"api-key": config.LUNA_API_KEY})
    except requests.RequestException as e:
        raise RetryableError(f"luna: {type(e).__name__}")
    if r.status_code == 429 or r.status_code >= 500:
        raise RetryableError(f"luna: HTTP {r.status_code}", float(r.headers.get("retry-after", 0)) or None)
    if r.status_code != 200:
        raise LLMError(f"luna: HTTP {r.status_code} {r.text[:200]}")
    data = r.json()
    u = data.get("usage") or {}
    _count_call("luna", u.get("input_tokens", 0), u.get("output_tokens", 0))
    for item in data.get("output", []):
        for part in item.get("content") or []:
            if part.get("type") == "output_text":
                return part.get("text", "")
    return ""


def _parse(text, schema):
    """Model text -> validated pydantic object. Tolerates ```json fences."""
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return schema.model_validate(json.loads(text))
    except (json.JSONDecodeError, ValidationError) as e:
        raise RetryableError(f"invalid model output: {str(e)[:150]}")


def _with_retries(call, schema, attempts):
    last = None
    for i in range(attempts):
        try:
            return _parse(call(), schema)
        except RetryableError as e:
            last = e
            if i < attempts - 1:
                _count(retries=1)
                print(f"  retry {i + 1}: {e}", file=sys.stderr)
                wait = e.wait_s if e.wait_s else 2 ** i
                time.sleep(min(wait, 30) + random.random())
    raise LLMError(str(last))


# ---------------------------------------------------------------- public API
def ask_json(system: str, user: str, schema: type[BaseModel], temperature: float = 0.0,
             sample: int = 0, provider: str = "auto"):
    """Ask the LLM for JSON matching `schema`. Returns (validated_object, provider_name).

    provider: "auto" (GLM, then Gemini, then Luna on failure), or "glm" / "gemini" / "luna" alone.
    sample:   index of a repeated self-consistency call (kept for callers; not used here).
    """
    order = {"auto": ["glm", "gemini", "luna"], "glm": ["glm"], "gemini": ["gemini"], "luna": ["luna"]}[provider]
    configured = {"glm": glm_available(), "gemini": gemini_available(), "luna": luna_available()}
    errors = []
    for name in order:
        if not configured[name]:
            errors.append(f"{name}: not configured")
            continue
        fn = {"glm": _call_glm, "gemini": _call_gemini, "luna": _call_luna}[name]
        try:
            obj = _with_retries(lambda: fn(system, user, schema, temperature), schema,
                                attempts=4 if name == "luna" else 3)
        except LLMError as e:
            errors.append(str(e))
            continue
        return obj, name
    raise LLMError(" | ".join(errors))


def embed(texts: list[str], task_type: str) -> list[list[float]]:
    """Gemini embeddings (batched). Raises on failure; callers fall back to keyword search."""
    out = []
    for i in range(0, len(texts), 100):
        _gemini_limiter.wait()
        resp = _gemini().models.embed_content(
            model=config.EMBED_MODEL,
            contents=texts[i:i + 100],
            config=types.EmbedContentConfig(task_type=task_type, output_dimensionality=config.EMBED_DIM),
        )
        out += [e.values for e in resp.embeddings]
    return out
