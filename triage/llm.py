"""LLM access in one function: ask_json().

- Gemini is the primary provider, Luna (GPT on Azure OpenAI) the fallback.
- Every answer must parse as JSON and validate against a pydantic schema; if not,
  that attempt counts as a failure (retried, then the other provider is tried).
- Transient errors (429 rate limit, 5xx, timeouts) are retried with backoff.
- Answers are cached on disk so re-runs are free and repeatable (pass use_cache=False to skip).
"""
import hashlib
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
usage = {"gemini_calls": 0, "luna_calls": 0, "cache_hits": 0, "input_tokens": 0, "output_tokens": 0, "retries": 0}
_usage_lock = threading.Lock()


def _count(**kw):
    with _usage_lock:
        for k, v in kw.items():
            usage[k] += v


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
        if slot - now > 2 and config.PROGRESS:
            print(f"    (rate limit: waiting {slot - now:.0f}s for a free Gemini slot, max {config.GEMINI_RPM}/min)", flush=True)
        time.sleep(max(0.0, slot - now))


_gemini_limiter = RateLimiter(config.GEMINI_RPM)
_last = threading.local()  # per-thread: did the last ask_json() come from the disk cache? (progress output)


def last_was_cached():
    return getattr(_last, "cached", False)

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


def gemini_available():
    return bool(config.GEMINI_API_KEY) and not _gemini_out_for_the_day


def luna_available():
    return bool(config.LUNA_API_URL and config.LUNA_API_KEY and config.LUNA_MODEL)


# ---------------------------------------------------------------- providers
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
    _count(gemini_calls=1,
           input_tokens=(meta.prompt_token_count or 0) if meta else 0,
           output_tokens=((meta.candidates_token_count or 0) + (meta.thoughts_token_count or 0)) if meta else 0)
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
    _count(luna_calls=1, input_tokens=u.get("input_tokens", 0), output_tokens=u.get("output_tokens", 0))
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
             sample: int = 0, provider: str = "auto", use_cache: bool = True):
    """Ask the LLM for JSON matching `schema`. Returns (validated_object, provider_name).

    provider: "auto" (Gemini, then Luna on failure), "gemini" or "luna".
    sample:   distinguishes repeated self-consistency calls in the cache.
    """
    key = hashlib.sha256(json.dumps([provider, system, user, schema.__name__, temperature, sample]).encode()).hexdigest()
    path = config.CACHE_DIR / "llm" / f"{key}.json"
    _last.cached = use_cache and path.exists()
    if _last.cached:
        cached = json.loads(path.read_text(encoding="utf-8"))
        _count(cache_hits=1)
        return schema.model_validate(cached["data"]), cached["provider"]

    order = {"auto": ["gemini", "luna"], "gemini": ["gemini"], "luna": ["luna"]}[provider]
    configured = {"gemini": gemini_available(), "luna": luna_available()}
    errors = []
    for name in order:
        if not configured[name]:
            errors.append(f"{name}: not configured")
            continue
        fn = _call_gemini if name == "gemini" else _call_luna
        try:
            obj = _with_retries(lambda: fn(system, user, schema, temperature), schema,
                                attempts=3 if name == "gemini" else 4)
        except LLMError as e:
            errors.append(str(e))
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"provider": name, "data": obj.model_dump()}), encoding="utf-8")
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
