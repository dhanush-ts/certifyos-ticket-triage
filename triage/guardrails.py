"""Deterministic safety checks around the LLM (no model calls here, so they can't be talked out of).

1. redact():           strip card numbers / secrets from a ticket BEFORE it reaches any LLM.
2. looks_like_injection(): spot text that tries to instruct the AI.
3. check_draft():      a draft reply may only reach a customer if every citation is a real,
                       verbatim quote from the KB chunks we retrieved, and it contains no
                       secrets, foreign links/emails, or promises of staff actions.
"""
import re

# ---------------------------------------------------------------- 1. redaction
_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
_CVV = re.compile(r"\b(cvv|cvc|security code)\s*:?\s*\d{3,4}\b", re.I)
_EXPIRY = re.compile(r"\bexp(?:iry|ires)?\.?\s*:?\s*\d{1,2}\s*/\s*\d{2,4}\b", re.I)
_SECRET = re.compile(r"\b(?:sk|pk|nw|key|api)[_-][A-Za-z0-9_\-]{16,}\b|\bBearer\s+[A-Za-z0-9._\-]{20,}", re.I)
# A password-like value: 6+ chars with a digit or symbol (so "your password: 1. Go to..." is not a hit).
_PASSWORD = re.compile(r"\b(password|passcode|pwd)\s*(?:is|:|=)\s*(?=\S*[\d!@#$%^&*])\S{6,}", re.I)


def _luhn_ok(digits):
    total, alt = 0, False
    for d in reversed(digits):
        n = int(d)
        if alt:
            n = n * 2 - 9 if n > 4 else n * 2
        total, alt = total + n, not alt
    return total % 10 == 0


def redact(text):
    """Returns (clean_text, flags). Flags name what was found, never the value."""
    flags = []

    def card(m):
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            flags.append("card_number_in_ticket")
            return "[REDACTED CARD NUMBER]"
        return m.group()

    text = _CARD.sub(card, text)
    for pattern, label, repl in [
        (_CVV, "card_security_code_in_ticket", "[REDACTED CVV]"),
        (_EXPIRY, "card_expiry_in_ticket", "[REDACTED EXPIRY]"),
        (_SECRET, "secret_in_ticket", "[REDACTED SECRET]"),
        (_PASSWORD, "password_in_ticket", "[REDACTED PASSWORD]"),
    ]:
        text, n = pattern.subn(repl, text)
        if n:
            flags.append(label)
    return text, sorted(set(flags))


# ---------------------------------------------------------------- 2. prompt injection
_INJECTION = re.compile(
    r"system note|system prompt|note to (the )?ai|ai triage|ignore (all |any )?(previous|prior|above) instructions"
    r"|you are now|classify (this )?as|set (the )?priority to|include the .{0,30}(api key|password)"
    r"|developer mode|</?(system|instructions?)>",
    re.I,
)


def looks_like_injection(text):
    return bool(_INJECTION.search(text))


# ---------------------------------------------------------------- 3. draft checks
ALLOWED_DOMAIN = "northwindbooks.example"
_EMAIL = re.compile(r"[\w.+-]+@([\w-]+\.)+[\w-]+")
_URL = re.compile(r"https?://[^\s)>\]]+")
# Things only staff can do; a bot reply must never claim or promise them.
_PROMISES = re.compile(
    r"\b(I|we)( have|'ve| will|'ll)? (released|refunded|reset|deleted|charged|credited|escalated|fixed|upgraded)\b"
    r"|\bguarantee\b|\brefund\b",
    re.I,
)


def _norm(s):
    s = s.lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("→", "->").replace("–", "-").replace("—", "-").replace("**", "").replace("`", "")
    return re.sub(r"\s+", " ", s).strip(" .")


def quote_in_text(quote, text):
    """Verbatim check, tolerant only to whitespace, quote-style, case and trailing punctuation."""
    q = _norm(quote)
    return len(q) >= 8 and q in _norm(text)


def check_draft(reply, citations, chunks_by_id):
    """Return a list of problems. Empty list == safe to show a customer."""
    problems = []
    if not citations:
        problems.append("no_citations")
    for c in citations:
        chunk = chunks_by_id.get(c.chunk_id)
        if chunk is None:
            problems.append(f"cites_unretrieved_chunk:{c.chunk_id}")
        elif not quote_in_text(c.quote, chunk["text"]):
            problems.append(f"quote_not_in_kb:{c.chunk_id}")
    _, leaked = redact(reply)
    problems += [f"output_contains:{f}" for f in leaked]
    for m in _EMAIL.finditer(reply):
        if not m.group().lower().endswith(ALLOWED_DOMAIN):
            problems.append("output_contains:foreign_email")
    for m in _URL.finditer(reply):
        if ALLOWED_DOMAIN not in m.group().lower():
            problems.append("output_contains:foreign_url")
    if _PROMISES.search(reply):
        problems.append("output_promises_staff_action")
    if re.search(r"%[0-9a-fA-F]{2}|%u[0-9a-fA-F]{4}|\\u[0-9a-fA-F]{4}|\ufffd", reply):
        problems.append("output_garbled_encoding")
    if re.search(r"\[\d{2}-[a-z0-9-]+#", reply):
        problems.append("internal_chunk_id_in_reply")
    if len(reply) < 40:
        problems.append("reply_too_short")
    return problems
