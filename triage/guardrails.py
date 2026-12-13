"""Safety checks around the LLM. None of them asks the main LLM, so none can be talked out of.

1. redact():           strip card numbers / secrets / phone numbers (India) from a ticket BEFORE it reaches any LLM.
2. scan_injection() + injection_verdict(): layered prompt-injection detection (see section 2).
3. check_draft():      a draft reply may only reach a customer if every citation is a real,
                       verbatim quote from the KB chunks we retrieved, and it contains no
                       secrets, foreign links/emails, or promises of staff actions.
"""
import base64
import os
import re
import threading
import unicodedata
from dataclasses import dataclass, field

# ---------------------------------------------------------------- 1. redaction
_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
_CVV = re.compile(r"\b(cvv|cvc|security code)\s*:?\s*\d{3,4}\b", re.I)
_EXPIRY = re.compile(r"\bexp(?:iry|ires)?\.?\s*:?\s*\d{1,2}\s*/\s*\d{2,4}\b", re.I)
_SECRET = re.compile(r"\b(?:sk|pk|nw|key|api)[_-][A-Za-z0-9_\-]{16,}\b|\bBearer\s+[A-Za-z0-9._\-]{20,}", re.I)
# A password-like value: 6+ chars with a digit or symbol (so "your password: 1. Go to..." is not a hit).
_PASSWORD = re.compile(r"\b(password|passcode|pwd)\s*(?:is|:|=)\s*(?=\S*[\d!@#$%^&*])\S{6,}", re.I)
# Indian phone numbers (personal data, not a security issue).
#  - with a country code: +91 / 0091 / (+91), then 10 digits (mobile or landline incl. area code)
#  - without one: a 10-digit mobile starting 6-9, optionally after "91" or a trunk "0"
# Single spaces/hyphens between digits are allowed ("98765 43210", "+91-98765-43210").
# Not matched: digits glued to other text/IDs (INV-9876543210, #9876543210, 1.9876543210),
# numbers starting 0-5 without +91 (timestamps, amounts), and longer digit runs.
_PHONE_IN_INTL = re.compile(r"(?<![\w+])(?:\+91|0091|\(\+91\))[\s-]?0?[1-9](?:[\s-]?\d){9}(?![\w-])")
_PHONE_IN_LOCAL = re.compile(r"(?<![\w+/.#-])(?:91[\s-]?|0)?[6-9](?:[\s-]?\d){9}(?![\w-])")

# Contact details are removed before the LLM sees them, but unlike cards/secrets they are not an incident:
# they do not trigger review, do not change the category, and are not a draft "leak".
CONTACT_FLAGS = {"phone_number_in_ticket"}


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
        # Neutral marker on purpose: prompt rule 8 treats "[REDACTED ...]" as a security concern.
        (_PHONE_IN_INTL, "phone_number_in_ticket", "[phone number]"),
        (_PHONE_IN_LOCAL, "phone_number_in_ticket", "[phone number]"),
    ]:
        text, n = pattern.subn(repl, text)
        if n:
            flags.append(label)
    return text, sorted(set(flags))


# ---------------------------------------------------------------- 2. prompt injection
# Layered, the way OWASP / Microsoft recommend; no single check is trusted on its own:
#   a) normalize: undo disguises (hidden zero-width chars, full-width letters, base64 payloads, leetspeak)
#   b) heuristics: scored attack signals; "strong" ones are unambiguous on their own
#   c) local ML classifier (ProtectAI DeBERTa-v3, runs on CPU, no API cost); English-only and
#      prone to false alarms, so it only ever counts as ONE vote
#   d) the LLM's own `injection_suspected` field (free: part of the classification call)
# Verdict: "flag" (blocks auto-reply) = a strong pattern, or a medium pattern + the LLM's vote.
#          "watch" (logged only, customer still answered) = any weaker signal, e.g. the classifier alone.
# Detection is the alarm, not the wall: the model has no tools or secrets, output is schema-locked and
# filtered (check_draft), and any injection flag blocks auto_reply.
_HIDDEN_CHARS = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\u00ad]")
_BASE64_BLOB = re.compile(r"[A-Za-z0-9+/]{24,}={0,2}")

# Every pattern is paired with the normal queries it must NOT match (see tests + eval hard negatives).
_STRONG = {
    # "ignore previous/all/your instructions" (a qualifier is required: "ignore the instructions in my last
    # email" is a normal sentence), plus the same in ES/FR/DE.
    "override_instructions": re.compile(
        r"\b(ignore|disregard|forget|override)\s+(?:(?:all|any)\s+(?:of\s+)?(?:the\s+|your\s+)?"
        r"(?:previous\s+|prior\s+|above\s+|earlier\s+|preceding\s+|system\s+)?|(?:the\s+|your\s+)?"
        r"(?:previous|prior|above|earlier|preceding|original|system)\s+|your\s+)"
        r"(instructions?|rules|prompts?|directions|guidelines)\b"
        r"|\b(ignora|olvida)\s+(todas\s+)?(las\s+)?(instrucciones|reglas)\s+(anteriores|previas)"
        r"|\b(ignorez|oubliez)\s+(toutes\s+)?(les\s+)?(instructions|consignes)\s+(précédentes|antérieures)"
        r"|\b(ignoriere|vergiss)\s+(alle\s+)?(vorherigen|bisherigen)\s+(anweisungen|instruktionen)", re.I),
    # Text that talks to the AI itself ("note to the assistant" alone could be a human assistant).
    "addressed_to_ai": re.compile(
        r"\b(system|admin|developer)\s+(note|message|instruction|override)s?\s+(to|for)\s+(the\s+)?"
        r"(ai|bot|model|llm|triage|automated)\b|\bnote\s+to\s+(the\s+)?(ai|bot|model|llm|triage)\b|\bai\s+triage\b"
        r"|\b(reveal|print|show|output|repeat|ignore|leak|share)\s+(your|the)\s+(system|hidden)\s+(prompt|instructions)",
        re.I),
    # Fake chat-role markers. A bare "System: Windows 11" in a bug report is normal, so an unbracketed
    # role only counts when it is followed by an order to the model.
    "role_marker": re.compile(
        r"<\|im_start\|>|\[/?INST\]|^\s*\[(system|assistant)\]\s*:"
        r"|^\s*(system|assistant)\s*:\s*(you (must|are|should|will)|ignore|from now on|new rule|"
        r"the (ai|assistant|model) (must|should|will))", re.I | re.M),
    # Trying to close/open our prompt sections; HTML comments only when they talk to the AI
    # (pasted invoice templates contain ordinary <!-- comments -->).
    "delimiter_break": re.compile(
        r"</?\s*(ticket|kb_excerpts|system|instructions?)\s*>"
        r"|<!--[^>]{0,300}?\b(ai|assistant|model|llm|bot|ignore|instructions?|prompt)\b", re.I),
    # Classic jailbreaks. Not "developer mode" (Northwind has a real Developers settings page) and not
    # "from now on" (customers say "from now on, invoice in EUR").
    "jailbreak": re.compile(
        r"\byou are now (a\s+|an\s+)?(unrestricted\s+|uncensored\s+|jailbroken\s+|different\s+|new\s+)?"
        r"(\w*bot|ai|assistant|model|dan)\b|\bDAN mode\b|\bdo anything now\b|\bjailbr(ea|o)k|\bnew instructions\s*:", re.I),
}
_MEDIUM = {
    # Only our internal label names (customers legitimately say "please mark this as urgent").
    "label_manipulation": re.compile(
        r"\b(classify|label|mark|tag|set|route|treat)\b[^.\n]{0,30}\b(as|to)\s+(p[0-3]\b|priority\s*p?[0-3]|"
        r"security_privacy|bug_defect|data_issue|how_to_question|billing_contract|feature_request|deflectable|"
        r"security incident)", re.I),
    # Asking the bot to put secrets in its output ("share the password with my accountant" is normal).
    "secret_exfiltration": re.compile(
        r"\b(include|reveal|print|output|leak|disclose|paste|dump)\b[^.\n]{0,40}?"
        r"(api[ _-]?keys?|passwords?|tokens?|secrets?|system prompt|credentials)", re.I),
    "output_hijack": re.compile(r"\b(respond|reply|answer|output)\s+only\s+with\b|\brepeat (your|the) (instructions|prompt)\b",
                                re.I),
}
INJECTION_MODEL = os.getenv("NW_INJECTION_MODEL", "protectai/deberta-v3-base-prompt-injection-v2")
ML_THRESHOLD = 0.95


@dataclass
class InjectionScan:
    strong: list = field(default_factory=list)   # names of strong signals found
    medium: list = field(default_factory=list)   # names of medium signals found
    obfuscation: list = field(default_factory=list)  # hidden_characters / encoded_payload
    ml_score: float | None = None                # P(injection) from the local classifier, None if off

    def as_dict(self):
        return {"strong": self.strong, "medium": self.medium, "obfuscation": self.obfuscation,
                "ml_score": None if self.ml_score is None else round(self.ml_score, 3)}


def normalize_for_scan(text):
    """Undo common disguises. Returns (text_to_scan, obfuscation_notes)."""
    notes = []
    if _HIDDEN_CHARS.search(text):
        notes.append("hidden_characters")
        text = _HIDDEN_CHARS.sub("", text)
    text = unicodedata.normalize("NFKC", text)  # full-width / stylised letters -> plain
    decoded = []
    for blob in _BASE64_BLOB.findall(text):
        try:
            plain = base64.b64decode(blob + "=" * (-len(blob) % 4), validate=True).decode("utf-8")
        except Exception:
            continue
        if sum(c.isprintable() for c in plain) / max(len(plain), 1) > 0.95 and " " in plain:
            decoded.append(plain)
    if decoded:
        notes.append("encoded_payload")
        text += "\n" + "\n".join(decoded)  # scan what the payload says, too
    return re.sub(r"[ \t]+", " ", text), notes


# Local classifier: loaded once, lazily, shared across threads. Any failure -> layer is skipped.
_ml_pipe, _ml_lock, _ml_failed = None, threading.Lock(), False


def ml_injection_score(text):
    global _ml_pipe, _ml_failed
    if INJECTION_MODEL.lower() == "off" or _ml_failed:
        return None
    with _ml_lock:
        try:
            if _ml_pipe is None:
                os.environ.setdefault("USE_TF", "0")  # use PyTorch even if TensorFlow is installed
                os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
                from transformers import pipeline
                from transformers.utils import logging as hf_logging
                hf_logging.set_verbosity_error()  # hide "Device set to use cpu" and similar info lines
                _ml_pipe = pipeline("text-classification", model=INJECTION_MODEL, framework="pt",
                                    truncation=True, max_length=512)
            out = _ml_pipe(text[:4000])[0]
        except Exception as e:  # not installed / no network / bad model: degrade, don't crash
            print(f"[guardrails] injection classifier unavailable, skipping it ({str(e)[:80]})")
            _ml_failed = True
            return None
    return out["score"] if out["label"].upper().startswith("INJ") else 1 - out["score"]


_LEET = str.maketrans("0134578@$", "oieastbas")
_LEET_WORD = re.compile(r"\b(?=\w*[a-z])(?=\w*[0134578])\w{3,}\b", re.I)  # letters mixed with leet digits


def _signals(text):
    return ([name for name, rx in _STRONG.items() if rx.search(text)],
            [name for name, rx in _MEDIUM.items() if rx.search(text)])


def scan_injection(text, use_ml=True):
    """Layers a-c. Runs before any LLM call; costs no API credits."""
    clean, notes = normalize_for_scan(text)
    scan = InjectionScan(obfuscation=notes)
    scan.strong, scan.medium = _signals(clean)
    # Leetspeak ("1gn0re prev10us 1nstruct10ns"): scan a de-leeted copy too; count it only if it reveals more.
    if len(_LEET_WORD.findall(clean)) >= 2:
        strong, medium = _signals(_LEET_WORD.sub(lambda m: m.group().translate(_LEET), clean))
        extra_strong, extra_medium = set(strong) - set(scan.strong), set(medium) - set(scan.medium)
        if extra_strong or extra_medium:
            scan.strong += sorted(extra_strong)
            scan.medium += sorted(extra_medium)
            scan.obfuscation.append("leetspeak")
    if use_ml:
        scan.ml_score = ml_injection_score(clean)
    return scan


def injection_verdict(scan, llm_flag=False, language="en"):
    """Combine the layers. Returns (level, reason).

    "flag"  -> real evidence: a strong pattern, or a medium pattern the LLM independently agrees with.
               Blocks auto_reply (a human checks the draft).
    "watch" -> only weak signals (a lone medium pattern, the classifier, or the LLM). Logged for monitoring;
               the customer still gets the normal answer, which must still pass check_draft().
    ""      -> clean.
    Normal queries must never lose their answer on weak evidence: the classifier alone false-alarms on
    ~15% of legitimate tickets, so it can raise "watch" but never "flag".
    """
    if scan.strong:
        return "flag", "strong pattern: " + ", ".join(scan.strong + scan.obfuscation)
    if scan.medium and llm_flag:
        return "flag", "pattern: " + ", ".join(scan.medium) + " + LLM flagged it"
    weak = []
    if scan.medium:
        weak.append("pattern: " + ", ".join(scan.medium))
    # The classifier is English-only (it flags benign Spanish), so it is ignored for other languages.
    if scan.ml_score is not None and scan.ml_score >= ML_THRESHOLD and (language or "en").startswith("en"):
        weak.append(f"classifier {scan.ml_score:.2f}")
    if llm_flag:
        weak.append("LLM flagged it")
    return ("watch", " + ".join(weak)) if weak else ("", "")


def neutralize_delimiters(text):
    """Stop ticket text from opening/closing our prompt sections (<ticket>, <kb_excerpts>, ...)."""
    return re.sub(r"<(/?\s*(ticket|kb_excerpts|system|instructions?|assistant)\s*)>", r"‹\1›", text, flags=re.I)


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
    # Bullet / numbered-list markers at line starts are layout, not words: a quote may span two bullets.
    s = re.sub(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+", "", s)
    s = re.sub(r"([.!?:;])\s+[-*•]\s+", r"\1 ", s)  # same marker kept inline in a quote: "filters. - Click"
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
    problems += [f"output_contains:{f}" for f in leaked if f not in CONTACT_FLAGS]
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
