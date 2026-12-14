"""Render the four animated explainer GIFs used in the README (docs/images/anim-*.gif).

    python docs/tools/make_explainers.py                 # all four
    python docs/tools/make_explainers.py voting routing  # only some

Everything shown is real: ticket text from data/tickets.json, labels / votes / drafts / citations from
outputs/results.json, KB text from kb/*.md, and the redaction + quote check are the real functions from
triage/guardrails.py run offline. No LLM calls, no network.

Frames are drawn with Pillow at 2x and downsampled (crisp antialiasing), then encoded with ffmpeg's
palettegen/paletteuse (via imageio_ffmpeg) or, if that is missing, with Pillow's own GIF writer.
"""
import json
import math
import re
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from triage.guardrails import quote_in_text, redact  # noqa: E402  (pure functions, stdlib only)

OUT = ROOT / "docs" / "images"
W, H, S, FPS, HOLD = 900, 420, 2, 20, 1.5


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


BG, PANEL, BORDER = rgb("#0d1117"), rgb("#161b22"), rgb("#30363d")
TEXT, SECOND, MUTED = rgb("#e6edf7"), rgb("#b4c0d3"), rgb("#8593ab")
VIOLET, TEAL, GREEN, AMBER, RED = rgb("#8b5cf6"), rgb("#14b8a6"), rgb("#22c55e"), rgb("#f59e0b"), rgb("#ef4444")

results = {r["ticket_id"]: r for r in json.loads((ROOT / "outputs/results.json").read_text("utf-8"))}
tickets = {t["ticket_id"]: t for t in json.loads((ROOT / "data/tickets.json").read_text("utf-8"))}


def load_chunks():
    """Same sectioning as triage/kb.py:load_chunks (not imported: that module pulls in config + LLM clients)."""
    chunks = {}
    for path in sorted((ROOT / "kb").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title = text.splitlines()[0].lstrip("# ").strip()
        for part in re.split(r"^## ", text, flags=re.M)[1:]:
            heading, _, body = part.partition("\n")
            slug = re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")
            chunks[f"{path.stem}#{slug}"] = {"heading": heading.strip(), "body": body.strip(),
                                             "text": f"{title} > {heading.strip()}\n{body.strip()}"}
    return chunks


# ------------------------------------------------------------------ drawing helpers
FONT_DIR = Path("C:/Windows/Fonts")
_fonts = {}


def font(kind, size):
    key = (kind, size)
    if key not in _fonts:
        px = round(size * S)
        if kind in ("m", "mb"):
            try:
                f = ImageFont.truetype(str(FONT_DIR / "CascadiaMono.ttf"), px)
                if kind == "mb":
                    f.set_variation_by_name("Bold")
            except Exception:
                f = ImageFont.truetype(str(FONT_DIR / ("consolab.ttf" if kind == "mb" else "consola.ttf")), px)
        else:
            f = ImageFont.truetype(str(FONT_DIR / ("segoeuib.ttf" if kind == "b" else "segoeui.ttf")), px)
        _fonts[key] = f
    return _fonts[key]


def tw(s, f):
    return f.getlength(s) / S


def mix(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def lerp(a, b, t):
    return a + (b - a) * t


def p(t, a, b):
    """Progress of t through [a, b], clamped to 0..1."""
    return max(0.0, min(1.0, (t - a) / (b - a)))


def ease(x):  # in-out cubic
    return 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def eout(x):  # out cubic
    return 1 - (1 - x) ** 3


def eback(x):  # out back (small overshoot)
    c = 1.4
    return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2


def ell(s, f, maxw):
    if tw(s, f) <= maxw:
        return s
    while s and tw(s + "…", f) > maxw:
        s = s[:-1]
    return s.rstrip() + "…"


def wrap(s, f, maxw):
    """Word wrap. Returns [(start_index, line)] so character ranges can be mapped back to lines."""
    lines, start, cur = [], 0, ""
    for m in re.finditer(r"\S+\s*", s):
        if cur and tw((cur + m.group()).rstrip(), f) > maxw:
            lines.append((start, cur.rstrip()))
            start, cur = m.start(), ""
        cur += m.group()
    if cur.strip():
        lines.append((start, cur.rstrip()))
    return lines


class Canvas:
    def __init__(self):
        self.img = Image.new("RGB", (W * S, H * S), BG)
        self.d = ImageDraw.Draw(self.img)
        self.ox = self.oy = 0.0

    def _p(self, x, y):
        return ((x + self.ox) * S, (y + self.oy) * S)

    def rect(self, x0, y0, x1, y1, r=0, fill=None, outline=None, width=1.0):
        if x1 - x0 < 0.6 or y1 - y0 < 0.6:
            return
        rad = min(r, (x1 - x0) / 2, (y1 - y0) / 2) * S
        self.d.rounded_rectangle([*self._p(x0, y0), *self._p(x1, y1)], radius=rad, fill=fill, outline=outline,
                                 width=max(1, round(width * S)))

    def text(self, x, y, s, f, fill, anchor="lm"):
        self.d.text(self._p(x, y), s, font=f, fill=fill, anchor=anchor)

    def line(self, pts, fill, width=1.5):
        self.d.line([self._p(*q) for q in pts], fill=fill, width=max(1, round(width * S)), joint="curve")

    def dot(self, cx, cy, r, fill=None, outline=None, width=1.0):
        self.d.ellipse([*self._p(cx - r, cy - r), *self._p(cx + r, cy + r)], fill=fill, outline=outline,
                       width=max(1, round(width * S)))

    def group(self, alpha=1.0, dx=0.0, dy=0.0):
        """`for _ in cv.group(a, dx, dy): ...` draws the body faded to `a` and shifted by (dx, dy)."""
        if alpha <= 0.004:
            return
        self.ox, self.oy = self.ox + dx, self.oy + dy
        if alpha >= 0.996:
            yield
        else:
            before = self.img.copy()
            yield
            self.img = Image.blend(before, self.img, alpha)
            self.d = ImageDraw.Draw(self.img)
        self.ox, self.oy = self.ox - dx, self.oy - dy

    # --- small widgets
    def chip(self, x, cy, label, color, f=None, bg=PANEL, h=24, padx=10, strong=False):
        f = f or font("m", 12)
        w = tw(label, f) + 2 * padx
        self.rect(x, cy - h / 2, x + w, cy + h / 2, r=h / 2, fill=mix(bg, color, 0.26 if strong else 0.14),
                  outline=mix(bg, color, 0.75 if strong else 0.5))
        self.text(x + padx, cy - 0.5, label, f, mix(color, TEXT, 0.28))
        return w

    def check(self, cx, cy, size, color, width=2.2):
        self.line([(cx - 0.45 * size, cy + 0.02 * size), (cx - 0.12 * size, cy + 0.36 * size),
                   (cx + 0.5 * size, cy - 0.36 * size)], color, width)

    def cross(self, cx, cy, size, color, width=2.2):
        k = 0.36 * size
        self.line([(cx - k, cy - k), (cx + k, cy + k)], color, width)
        self.line([(cx + k, cy - k), (cx - k, cy + k)], color, width)

    def mark(self, cx, cy, ok, r=9, bg=PANEL):
        col = GREEN if ok else RED
        self.dot(cx, cy, r, fill=mix(bg, col, 0.2), outline=mix(bg, col, 0.7))
        (self.check if ok else self.cross)(cx, cy, r * 1.15, col, 1.9)

    def lock(self, cx, cy, color):
        self.d.arc([*self._p(cx - 5, cy - 11), *self._p(cx + 5, cy + 3)], 180, 360, fill=color, width=round(2.2 * S))
        self.rect(cx - 8, cy - 3, cx + 8, cy + 9, r=3, fill=color)
        self.dot(cx, cy + 3, 1.8, fill=PANEL)

    def chrome(self, step, title, tag, tag_color, captions, t):
        """Title row + caption bar. captions = [(start_time, text)]."""
        w = self.chip(30, 30, step, tag_color, font("b", 12), bg=BG, h=24, strong=True)
        self.text(30 + w + 12, 29, title, font("b", 19), TEXT)
        f = font("ui", 13)
        self.text(W - 30, 30, tag, f, SECOND, "rm")
        self.dot(W - 30 - tw(tag, f) - 12, 30.5, 4.5, fill=tag_color)
        self.line([(0, 382), (W, 382)], BORDER, 1)
        i = max(k for k, (t0, _) in enumerate(captions) if t0 <= t or k == 0)
        a = p(t, captions[i][0], captions[i][0] + 0.35) if i else 1.0
        f = font("ui", 14.5)
        if a < 1 and i:
            self.text(W / 2, 401, captions[i - 1][1], f, mix(BG, SECOND, 1 - a * 2), "mm")
        self.text(W / 2, 401 + (1 - eout(a)) * 5, captions[i][1], f, mix(BG, SECOND, a * 2 - 1 if i else 1), "mm")

    def panel(self, x0, y0, x1, y1, fill=PANEL, outline=BORDER, r=12):
        self.rect(x0, y0, x1, y1, r=r, fill=fill, outline=outline)

    def frame(self):
        return self.img.resize((W, H), Image.LANCZOS)


# ------------------------------------------------------------------ 1. redaction (T-1036)
def make_redaction():
    tid = "T-1036"
    tk, res = tickets[tid], results[tid]
    raw = tk["body"]
    clean, flags = redact(raw)                       # the real guardrail, run offline
    assert flags and set(flags) <= set(res["flags"]), "results.json flags do not match redact()"
    # Split into plain text and (raw value -> token) spans by aligning redact()'s output with the input.
    parts = re.split(r"(\[REDACTED [A-Z ]+\])", clean)
    items, pos = [], 0                               # items: ["word ", ...] and {"raw":..., "tok":...}
    for i, part in enumerate(parts):
        if i % 2:
            items.append({"tok": part, "raw": None})
            continue
        j = len(raw) if (not part and i == len(parts) - 1) else raw.index(part, pos)
        if i:
            items[-1]["raw"] = raw[pos:j]
        items += re.findall(r"\S+\s*", part)
        pos = j + len(part)
    spans = [it for it in items if isinstance(it, dict)]
    assert len(spans) == 3

    x0, y0, x1, y1 = 30, 58, 870, 212
    fm, bx, lh, pad = font("m", 16), 54, 30, 6
    tok_w = lambda it: tw(it["tok"], fm) + 2 * pad
    # Wrap using the (longer) redacted layout so line breaks never change while tokens swap in.
    lines, cur, cw = [], [], 0.0
    for it in items:
        w = tok_w(it) if isinstance(it, dict) else tw(it, fm)
        glued = isinstance(it, str) and it[0] in ",.;:"
        if cur and not glued and cw + (w if isinstance(it, dict) else tw(it.rstrip(), fm)) > x1 - x0 - 2 * (bx - x0):
            lines.append(cur)
            cur, cw = [], 0.0
        cur.append(it)
        cw += w
    lines.append(cur)
    trig = {}                                        # span index -> time the scanner reached it
    T0, T1 = 2.1, 4.7                                # scanner sweep
    captions = [(0, f"A customer pastes a card number, expiry and CVV into a support ticket ({tid})."),
                (T0, "Plain code (regex + Luhn check) masks them. The model only ever sees the tokens."),
                (6.2, "The ticket is flagged and routed to a human. Nothing sensitive reached an LLM.")]
    queue = res["route_queue"]
    reason = next(r for r in res["review_reasons"] if "sensitive" in r)   # real review reason
    reason_short = reason.split(": ", 1)[1]
    red_soft = mix(RED, TEXT, 0.3)

    def draw(t):
        cv = Canvas()
        cv.chrome("1 · GUARD", "Secrets are redacted before any LLM call", "deterministic code", TEAL, captions, t)
        a0 = eout(p(t, 0.0, 0.5))
        for _ in cv.group(a0, dy=(1 - a0) * 10):
            cv.panel(x0, y0, x1, y1)
            sx = lerp(x0 - 30, x1 + 70, p(t, T0, T1))
            if T0 < t < T1 + 0.2:                    # scanner glow (behind the text)
                edge = min(p(sx, x0 + 12, x0 + 40), 1 - p(sx, x1 + 10, x1 + 60))
                for k in range(60):
                    xx = sx - 2 - k * 1.5
                    if x0 + 12 < xx < x1 - 12:
                        cv.rect(xx - 1.5, y0 + 1.5, xx, y1 - 1.5, fill=mix(PANEL, TEAL, 0.3 * edge * (1 - k / 60) ** 2))
            # header
            w = cv.chip(x0 + 16, y0 + 23, tid, MUTED, font("m", 12.5))
            cv.text(x0 + 16 + w + 12, y0 + 22, tk["subject"], font("b", 16), TEXT)
            sw = p(t, T1 - 0.1, T1 + 0.3)
            for lab, col, a in (("raw ticket, as received", RED, 1 - sw), ("what the LLM sees", VIOLET, sw)):
                for _ in cv.group(a):
                    f = font("ui", 13)
                    cv.text(x1 - 18, y0 + 23, lab, f, SECOND, "rm")
                    cv.dot(x1 - 18 - tw(lab, f) - 11, y0 + 23.5, 4, fill=col)
            cv.line([(x0 + 1, y0 + 46), (x1 - 1, y0 + 46)], BORDER, 1)
            # body
            hl = p(t, 0.9, 1.4)                      # "this is sensitive" tint before the scan
            k = 0
            for li, line in enumerate(lines):
                x, cy = bx, y0 + 74 + li * lh
                for it in line:
                    if isinstance(it, str):
                        cv.text(x, cy, it, fm, TEXT)
                        x += tw(it, fm)
                        continue
                    if k not in trig and T0 < t and sx >= x:
                        trig[k] = t
                    m = p(t, trig[k], trig[k] + 0.55) if k in trig else 0.0
                    rw, tw_ = tw(it["raw"], fm), tok_w(it)
                    w = lerp(rw, tw_, ease(p(m, 0, 0.7)))
                    if m > 0:
                        fill = mix(PANEL, RED, 0.17 * m)
                        cv.rect(x, cy - 12.5, x + w, cy + 12.5, r=6, fill=fill, outline=mix(PANEL, RED, 0.6 * m))
                        cv.text(x + w / 2, cy, it["tok"], fm, mix(fill, red_soft, p(m, 0.55, 1)), "mm") if m > 0.55 else None
                    ra = 1 - p(m, 0, 0.4)
                    if ra > 0:
                        cv.text(x, cy, it["raw"], fm, mix(PANEL, mix(TEXT, red_soft, hl), ra))
                        if hl > 0:
                            cv.line([(x, cy + 12), (x + rw * eout(hl), cy + 12)], mix(PANEL, RED, ra * 0.9), 1.6)
                    x += w
                    k += 1
            if T0 < t < T1 + 0.2 and x0 + 6 < sx < x1 - 6:   # scanner line + tag
                cv.line([(sx, y0 + 2), (sx, y1 - 2)], TEAL, 2.4)
                lab, f = "redact()", font("m", 11.5)
                lw = tw(lab, f) + 14
                lx = min(max(sx - lw / 2, x0 + 8), x1 - 8 - lw)
                cv.rect(lx, y1 - 28, lx + lw, y1 - 8, r=6, fill=mix(PANEL, TEAL, 0.9))
                cv.text(lx + lw / 2, y1 - 18.5, lab, f, BG, "mm")
        # rows under the ticket
        a = eout(p(t, 4.9, 5.3))
        for _ in cv.group(a, dy=(1 - a) * 8):
            cv.lock(46, 239, TEAL)
            cv.text(66, 239, "redacted before any LLM call", font("b", 19), TEAL)
            cv.text(x1 - 4, 240, "triage/guardrails.py · redact()", font("m", 12), MUTED, "rm")
        x = 36
        for i, fl in enumerate(flags):
            a = eout(p(t, 5.5 + i * 0.16, 5.85 + i * 0.16))
            for _ in cv.group(a, dx=-(1 - a) * 10):
                if i == 0:
                    cv.text(x, 285, "flags", font("ui", 13.5), MUTED)
                x += 48 if i == 0 else 0
                x += cv.chip(x, 285, fl, RED, font("m", 12), bg=BG, h=26) + 8
        a = eout(p(t, 6.3, 6.7))
        for _ in cv.group(a, dy=(1 - a) * 8):
            cv.text(36, 333, "outcome", font("ui", 13.5), MUTED)
            x = 100
            x += cv.chip(x, 333, res["action"], RED, font("mb", 13), bg=BG, h=30, padx=13, strong=True) + 10
            cv.text(x, 332, "queue", font("ui", 13.5), MUTED)
            x += tw("queue", font("ui", 13.5)) + 8
            x += cv.chip(x, 333, queue, SECOND, font("m", 12.5), bg=BG, h=28) + 14
            x += cv.chip(x, 333, "needs human review", AMBER, font("b", 12.5), bg=BG, h=28) + 10
            cv.text(x, 333, ell(reason_short, font("ui", 13.5), x1 - x), font("ui", 13.5), SECOND)
        return cv.frame()

    return draw, 7.6, f"{tid}: redact() -> {clean!r}; flags {flags}; {res['action']} / {queue}"


# ------------------------------------------------------------------ 2. self-consistency voting (T-1001, T-1004)
LABEL_FIELDS = ["category", "priority", "product_area", "deflectable"]


def vote_spec(tid):
    """Per-vote cards rebuilt from results.json `votes` (per-field counts; the order of samples is not stored).

    The pipeline only makes a third call when votes 1 and 2 differ, so with one dissenting value per field the
    dissent sits in vote 1 or 2 and vote 3 sides with the majority. We draw it as vote 2.
    """
    r = results[tid]
    n = max(sum(c.values()) for c in r["votes"].values())
    cards = [{f: r[f] for f in LABEL_FIELDS} for _ in range(n)]
    for f in LABEL_FIELDS:
        counts = r["votes"][f]
        assert sum(counts.values()) == n and counts[r[f]] == max(counts.values())
        minority = [v for v, c in counts.items() if v != r[f] for _ in range(c)]
        assert len(minority) <= 1, "pick a ticket with a 2-1 split"
        if minority:
            cards[1][f] = minority[0]
    split = [f for f in LABEL_FIELDS if len(r["votes"][f]) > 1]
    assert (n == 2 and not split) or (n == 3 and split)
    return {"tid": tid, "r": r, "n": n, "cards": cards, "split": split}


def make_voting():
    A, B = vote_spec("T-1001"), vote_spec("T-1004")
    assert not A["r"]["needs_human_review"] and B["r"]["needs_human_review"]
    TB = 4.7
    captions = [(0, "Each ticket is classified more than once. If the first two votes agree on every field, the third is skipped."),
                (TB, "When votes disagree, a third one breaks the tie field by field, and the ticket is flagged for a human.")]
    CX, CW, CY0, CY1 = [30, 315, 600], 270, 104, 256
    RY, RH = 142, 27

    def beat(cv, sp, t):
        r, n, split = sp["r"], sp["n"], sp["split"]
        tk = tickets[sp["tid"]]
        agree = not split
        t_cmp = 1.7
        t_c3 = 2.3 if agree else 2.5
        t_maj = 3.3                                   # split only: majority highlight
        t_tally = 2.8 if agree else 3.6
        t_status = 3.3 if agree else 4.3
        # ticket strip
        a = eout(p(t, 0, 0.4))
        for _ in cv.group(a, dy=-(1 - a) * 8):
            cv.panel(30, 58, 870, 94, r=10)
            x = 42 + cv.chip(42, 76, sp["tid"], MUTED, font("m", 12.5)) + 12
            cv.text(x, 75.5, tk["subject"], font("b", 15), TEXT)
            x += tw(tk["subject"], font("b", 15)) + 14
            f = font("ui", 13.5)
            cv.text(x, 76, ell(" ".join(tk["body"].split()), f, 858 - x), f, MUTED)
        # vote cards
        for i in range(3):
            x = CX[i]
            if i >= n:                                # third call never made
                a = eout(p(t, t_c3, t_c3 + 0.4))
                for _ in cv.group(a):
                    cv.panel(x, CY0, x + CW, CY1, fill=BG, outline=mix(BG, BORDER, 0.8))
                    cv.dot(x + 20, CY0 + 19, 4.5, outline=MUTED, width=1.4)
                    cv.text(x + 32, CY0 + 18.5, "vote 3", font("b", 14), MUTED)
                    cv.text(x + CW / 2, 168, "skipped", font("b", 20), SECOND, "mm")
                    cv.text(x + CW / 2, 195, "votes 1 and 2 agree on every field,", font("ui", 13), MUTED, "mm")
                    cv.text(x + CW / 2, 213, "a third could not change the result", font("ui", 13), MUTED, "mm")
                    cw_ = tw("early stop", font("m", 12)) + 20
                    cv.chip(x + CW / 2 - cw_ / 2, 238, "early stop", TEAL, font("m", 12), bg=BG, h=22)
                continue
            t_in = [0.4, 1.0, t_c3][i]
            a = p(t, t_in, t_in + 0.4)
            for _ in cv.group(eout(a), dy=(1 - eback(a)) * 16):
                cv.panel(x, CY0, x + CW, CY1)
                cv.dot(x + 20, CY0 + 19, 4.5, fill=VIOLET)
                cv.text(x + 32, CY0 + 18.5, f"vote {i + 1}", font("b", 14), TEXT)
                cv.text(x + CW - 14, CY0 + 19, "tie-breaker" if i == 2 else "LLM sample", font("ui", 12.5),
                        VIOLET if i == 2 else MUTED, "rm")
                for j, fld in enumerate(LABEL_FIELDS):
                    val = sp["cards"][i][fld]
                    ra = p(t, t_in + 0.2 + j * 0.07, t_in + 0.45 + j * 0.07)
                    top, cy = RY + j * RH, RY + j * RH + RH / 2
                    is_split = fld in split
                    cmp_t = (t_cmp if i < 2 else t_c3 + 0.45) + j * 0.1
                    ca = eout(p(t, cmp_t, cmp_t + 0.3))
                    win = val == r[fld]
                    ma = p(t, t_maj, t_maj + 0.4) if is_split else 0.0   # majority decided
                    col = TEXT
                    if is_split and (i < 2 or ma > 0):
                        tint = mix(AMBER, GREEN, ma) if win else AMBER
                        aa = ca if i < 2 else ma
                        cv.rect(x + 7, top + 1.5, x + CW - 7, top + RH - 1.5, r=6, fill=mix(PANEL, tint, 0.15 * aa))
                        col = mix(TEXT, mix(tint, TEXT, 0.25), aa)
                        if not win:
                            col = mix(col, MUTED, ma * 0.6)
                    cv.text(x + 16, cy, fld, font("ui", 13), mix(PANEL, MUTED, ra))
                    cv.text(x + 112, cy, val, font("m", 14), mix(PANEL, col, ra))
                    if ca > 0:
                        mx = x + CW - 22
                        if is_split and not (win and ma > 0.5):
                            cv.text(mx, cy - 1, "≠", font("b", 17), mix(PANEL, AMBER, ca * (1 - 0.5 * ma)), "mm")
                        else:
                            cv.check(mx, cy, 11 * (0.6 + 0.4 * eback(ca if not is_split else ma)), mix(PANEL, GREEN, ca), 2)
        # tally bar
        a = eout(p(t, t_tally - 0.3, t_tally + 0.1))
        for _ in cv.group(a, dy=(1 - a) * 10):
            cv.panel(30, 268, 870, 368)
            cv.dot(48, 285, 4, fill=TEAL)
            cv.text(59, 284.5, "per-field majority (code)", font("b", 12.5), TEAL)
            cv.line([(652, 280), (652, 356)], BORDER, 1)
            for j, fld in enumerate(LABEL_FIELDS):
                x = 46 + j * 152
                fa = eout(p(t, t_tally + j * 0.13, t_tally + 0.35 + j * 0.13))
                top = r["votes"][fld][r[fld]]
                col = GREEN if top == n else AMBER
                for _ in cv.group(fa, dy=(1 - fa) * 6):
                    cv.text(x, 308, fld, font("ui", 12.5), MUTED)
                    cv.text(x, 330, r[fld], font("mb", 15), TEXT)
                    for k in range(n):               # one pip per vote
                        cv.rect(x + k * 15, 345, x + k * 15 + 11, 351, r=3, fill=col if k < top else mix(PANEL, MUTED, 0.45))
                    cv.text(x + n * 15 + 5, 348, f"{top}/{n}", font("m", 12), col)
            sa = p(t, t_status, t_status + 0.4)
            for _ in cv.group(eout(sa), dx=(1 - eback(sa)) * 12):
                x = 666
                if agree:
                    cv.chip(x, 297, "labels locked in", GREEN, font("b", 13), h=28, padx=12, strong=True)
                    cv.text(x + 2, 327, f"{n} of {n} agree · 3rd call skipped", font("ui", 13), SECOND)
                    cv.text(x + 2, 348, f"confidence {r['confidence']:.2f}", font("m", 12.5), MUTED)
                else:
                    reason = next(q for q in r["review_reasons"] if q.startswith("samples disagree"))
                    cv.chip(x, 297, "needs human review", AMBER, font("b", 13), h=28, padx=12, strong=True)
                    cv.text(x + 2, 327, ell(reason, font("ui", 13), 196), font("ui", 13), SECOND)
                    cv.text(x + 2, 348, f"confidence {r['confidence']:.2f}", font("m", 12.5), MUTED)

    def draw(t):
        cv = Canvas()
        cv.chrome("3 · CLASSIFY", "Self-consistency: up to three votes per ticket", "LLM, temperature 0.7", VIOLET,
                  captions, t)
        for _ in cv.group(1 - p(t, TB - 0.35, TB - 0.05)):
            beat(cv, A, t)
        for _ in cv.group(1.0 if t >= TB else 0.0):
            beat(cv, B, t - TB)
        return cv.frame()

    info = (f"T-1001 votes {A['r']['votes']} (2 votes, early stop, confidence {A['r']['confidence']}); "
            f"T-1004 votes {B['r']['votes']} (split on {B['split']}, confidence {B['r']['confidence']})")
    return draw, TB + 5.4, info


# ------------------------------------------------------------------ 3. citation check (T-1008)
def make_citation():
    tid = "T-1008"
    tk, res = tickets[tid], results[tid]
    chunks = load_chunks()
    cits = res["citations"]
    cid = cits[0]["chunk_id"]
    assert res["action"] == "auto_reply" and all(c["chunk_id"] == cid for c in cits)
    chunk = chunks[cid]
    assert all(quote_in_text(c["quote"], chunk["text"]) for c in cits)       # the real check passes
    word_old, word_new = "600", "900"
    altered = cits[0]["quote"].replace(word_old, word_new, 1)
    assert altered != cits[0]["quote"] and not quote_in_text(altered, chunk["text"])  # ...and really fails here

    LX0, LX1, RX0, RX1, Y0, Y1 = 30, 482, 498, 870, 58, 370
    fd, fq, fk, LH = font("ui", 13.5), font("m", 12.5), font("m", 13), 20
    # draft layout
    draft_lines, y = [], Y0 + 56
    for para in res["draft"].split("\n"):
        if not para.strip():
            y += 7
            continue
        for _, ln in wrap(para, fd, LX1 - LX0 - 36):
            draft_lines.append((y, ln))
            y += 18.5
    slot_y = y + 2
    assert slot_y + 90 <= Y1, "draft too long for the panel"
    # KB layout: one paragraph per bullet, with character ranges for each quote
    bullets = [b[2:].strip() for b in chunk["body"].splitlines() if b.startswith("- ")]
    kb, y = [], Y0 + 82
    for b in bullets:
        lines = wrap(b, fk, RX1 - RX0 - 58)
        kb.append({"text": b, "y": y, "lines": lines})
        y += len(lines) * LH + 9

    assert y - 9 - LH + 10 <= Y1 - 56, "KB chunk too long for the panel"

    def locate(quote):
        for bi, b in enumerate(kb):
            i = b["text"].find(quote)
            if i >= 0:
                return bi, i, i + len(quote)
        raise SystemExit(f"quote not found literally in a bullet: {quote!r}")

    targets = [locate(c["quote"]) for c in cits]
    old_at = kb[targets[0][0]]["text"].find(word_old)

    def segs(bi, a, b):
        """Rectangles (x0, cy, x1) covering characters a..b of bullet bi."""
        out = []
        for li, (st, ln) in enumerate(kb[bi]["lines"]):
            s, e = max(a, st), min(b, st + len(ln))
            if s < e:
                out.append((RX0 + 40 + tw(ln[:s - st], fk), kb[bi]["y"] + li * LH, RX0 + 40 + tw(ln[:e - st], fk)))
        return out

    N, T_C, GAP = len(cits), 0.9, 1.5
    T_OK = T_C + N * GAP                      # all verified
    T2 = T_OK + 1.3                           # illustration beat starts
    T_FLY2, T_FAIL = T2 + 0.9, T2 + 1.5
    captions = [(0, f"Every fact in a reply must cite a KB quote. Code looks for each quote, word for word, in the cited chunk ({tid})."),
                (T2, "Illustration of the check: change a single word in a quote and the draft is blocked and sent to review.")]

    def quote_block(cv, x, y, q, color, bad=None):
        for k, (st, ln) in enumerate(wrap(q, fq, LX1 - LX0 - 40)):
            cv.text(x, y + k * 19, ln, fq, color)
            if bad and st <= q.find(bad) < st + len(ln):
                bx = x + tw(ln[:q.find(bad) - st], fq)
                cv.rect(bx - 3, y + k * 19 - 10, bx + tw(bad, fq) + 3, y + k * 19 + 10, r=4, fill=mix(PANEL, RED, 0.25),
                        outline=mix(PANEL, RED, 0.8))
                cv.text(bx, y + k * 19, bad, fq, mix(RED, TEXT, 0.45))

    def draw(t):
        cv = Canvas()
        cv.chrome("5 · DRAFT CHECK", "Every citation must be a verbatim KB quote", "deterministic code", TEAL, captions, t)
        a0 = eout(p(t, 0, 0.5))
        fail = p(t, T_FAIL, T_FAIL + 0.3)
        beat2 = p(t, T2, T2 + 0.4)
        for _ in cv.group(a0, dy=(1 - a0) * 10):
            # ---- left: the draft
            cv.panel(LX0, Y0, LX1, Y1)
            cv.dot(LX0 + 20, Y0 + 20, 4.5, fill=VIOLET)
            cv.text(LX0 + 32, Y0 + 19.5, "draft reply", font("b", 14), TEXT)
            w = tw("draft reply", font("b", 14))
            cw_ = cv.chip(LX0 + 44 + w, Y0 + 20, tid, MUTED, font("m", 11.5), h=21, padx=8)
            cv.text(LX0 + 54 + w + cw_, Y0 + 20, tk["subject"], font("ui", 13), MUTED)
            cv.text(LX1 - 16, Y0 + 20, "written by the LLM", font("ui", 12.5), MUTED, "rm")
            cv.line([(LX0 + 1, Y0 + 38), (LX1 - 1, Y0 + 38)], BORDER, 1)
            for y, ln in draft_lines:
                cv.text(LX0 + 18, y, ln, fd, SECOND)
            cv.line([(LX0 + 18, slot_y - 8), (LX1 - 18, slot_y - 8)], BORDER, 1)
            # ---- right: the KB chunk
            shake = math.sin((t - T_FAIL) * 38) * 5 * (1 - p(t, T_FAIL, T_FAIL + 0.45)) if t > T_FAIL else 0
            cv.panel(RX0, Y0, RX1, Y1)
            cv.dot(RX0 + 20, Y0 + 20, 4.5, fill=TEAL)
            cv.text(RX0 + 32, Y0 + 19.5, "KB chunk", font("b", 14), TEXT)
            cv.text(RX1 - 16, Y0 + 20, cid, font("m", 11.5), MUTED, "rm")
            cv.line([(RX0 + 1, Y0 + 38), (RX1 - 1, Y0 + 38)], BORDER, 1)
            cv.text(RX0 + 18, Y0 + 58, "## " + chunk["heading"], fk, MUTED)
            for i, (bi, a, b) in enumerate(targets):        # green highlights (behind the text)
                hp = ease(p(t, T_C + i * GAP + 0.95, T_C + i * GAP + 1.35))
                rects = segs(bi, a, b)
                total = sum(r[2] - r[0] for r in rects)
                done = hp * total
                for rx0, cy, rx1 in rects:
                    wseg = min(rx1 - rx0, max(done, 0))
                    done -= rx1 - rx0
                    cv.rect(rx0 - 3, cy - 9.5, rx0 + wseg + 3, cy + 9.5, r=4, fill=mix(PANEL, GREEN, 0.24 - 0.12 * beat2))
            if fail > 0:                                    # the word that no longer matches
                for rx0, cy, rx1 in segs(targets[0][0], old_at, old_at + len(word_old)):
                    cv.rect(rx0 - 3 + shake, cy - 10, rx1 + 3 + shake, cy + 10, r=4, fill=mix(PANEL, RED, 0.3 * fail),
                            outline=mix(PANEL, RED, 0.9 * fail))
            for bi, b in enumerate(kb):
                ok = [ease(p(t, T_C + i * GAP + 1.2, T_C + i * GAP + 1.5)) for i, tg in enumerate(targets) if tg[0] == bi]
                va = max(ok, default=0)
                cv.dot(RX0 + 24, b["y"], 2.5, fill=mix(MUTED, PANEL, va))
                if va > 0:
                    cv.check(RX0 + 24, b["y"], 12 * eback(va), mix(PANEL, mix(GREEN, MUTED, beat2 * 0.75), va), 2)
                for li, (_, ln) in enumerate(b["lines"]):
                    cv.text(RX0 + 40, b["y"] + li * LH, ln, fk, TEXT)
            # result pill
            oa = p(t, T_OK - 0.05, T_OK + 0.35) * (1 - beat2)
            for alpha, col, ok, msg in ((oa, GREEN, True, f"{N}/{N} quotes verbatim in KB · safe to send"),
                                        (p(t, T_FAIL + 0.35, T_FAIL + 0.75), RED, False,
                                         "quote_not_in_kb · blocked, goes to review")):
                for _ in cv.group(eout(alpha), dy=(1 - eback(alpha)) * 10):
                    cv.rect(RX0 + 14, Y1 - 50, RX1 - 14, Y1 - 14, r=10, fill=mix(PANEL, col, 0.14), outline=mix(PANEL, col, 0.6))
                    cv.mark(RX0 + 36, Y1 - 32, ok, r=9, bg=mix(PANEL, col, 0.14))
                    cv.text(RX0 + 54, Y1 - 32.5, msg, font("b", 13.5), mix(col, TEXT, 0.35))
            # ---- citation slot (bottom of the left panel)
            sx, sy = LX0 + 18, slot_y + 8
            for i, c in enumerate(cits):
                t0 = T_C + i * GAP
                a = p(t, t0, t0 + 0.3) * (1 - p(t, t0 + GAP - 0.2, t0 + GAP) if i < N - 1 else 1 - beat2)
                for _ in cv.group(a):
                    cv.text(sx, sy, f"citation {i + 1} of {N}", font("b", 13), VIOLET)
                    quote_block(cv, sx, sy + 24, c["quote"], TEXT)
                    va = p(t, t0 + 1.2, t0 + 1.5)
                    if va > 0:
                        cv.mark(sx + 9, sy + 72, True, r=9 * eback(va))
                        cv.text(sx + 26, sy + 71.5, "verbatim in KB", font("b", 13.5), mix(PANEL, GREEN, va))
            for i in range(N):                              # progress pips
                va = p(t, T_C + i * GAP + 1.2, T_C + i * GAP + 1.5) * (1 - beat2)
                cur = p(t, T_C + i * GAP, T_C + i * GAP + 0.3) * (1 - beat2)
                x = LX1 - 22 - (N - 1 - i) * 22
                cv.dot(x, sy + 72, 7, fill=mix(PANEL, GREEN, 0.9 * va), outline=mix(mix(PANEL, BORDER, 1 - beat2), mix(VIOLET, GREEN, va), cur))
                if va > 0.3:
                    cv.check(x, sy + 72, 8, PANEL, 1.8)
            for _ in cv.group(beat2):                       # the illustration
                w = cv.chip(sx, sy, "illustration", AMBER, font("b", 12), h=22, padx=9, strong=True)
                cv.text(sx + w + 10, sy, "citation 1 with one word changed", font("ui", 13), SECOND)
                quote_block(cv, sx, sy + 24, altered, TEXT, bad=word_new)
                if fail > 0:
                    cv.mark(sx + 9 + shake, sy + 72, False, r=9)
                    cv.text(sx + 26 + shake, sy + 71.5, "not found in the KB chunk", font("b", 13.5), mix(PANEL, RED, fail))
        # ---- flying quotes
        flights = [(T_C + i * GAP + 0.45, c["quote"], targets[i], VIOLET) for i, c in enumerate(cits)]
        flights.append((T_FLY2, altered, targets[0], AMBER))
        for t0, q, (bi, a, _), col in flights:
            f = p(t, t0, t0 + 0.6)
            if 0 < f < 1:
                e = ease(f)
                lines = wrap(q, fq, 330)
                bw, bh = max(tw(ln, fq) for _, ln in lines) + 20, len(lines) * 19 + 12
                sx0, sy0 = LX0 + 10, slot_y + 20
                tx, ty = RX0 + 30, kb[bi]["y"] - 16
                x, y = lerp(sx0, tx, e), lerp(sy0, ty, e) - math.sin(e * math.pi) * 26
                for _ in cv.group(min(1, f * 6) * (1 - p(f, 0.72, 1)) * 0.96):
                    cv.rect(x, y, x + bw, y + bh, r=8, fill=mix(PANEL, col, 0.2), outline=col, width=1.3)
                    for k, (_, ln) in enumerate(lines):
                        cv.text(x + 10, y + 15.5 + k * 19, ln, fq, TEXT)
        return cv.frame()

    info = (f"{tid} draft + its {N} citations, all in KB chunk {cid} (kb/{cid.split('#')[0]}.md); "
            f"illustration: citation 1 with '{word_old}' -> '{word_new}' fails quote_in_text()")
    return draw, T_FAIL + 2.0, info


# ------------------------------------------------------------------ 4. routing (9 tickets, totals for all 38)
def make_routing():
    order = ["T-1001", "T-1002", "T-1017", "T-1015", "T-1008", "T-1004", "T-1018", "T-1016", "T-1014"]
    lanes = [("auto_reply", GREEN, "KB-grounded answer, quotes verified"),
             ("draft_for_review", AMBER, "draft written, a human checks it"),
             ("route_to_human", RED, "no reply sent, goes to a queue")]
    names = [n for n, _, _ in lanes]
    totals = {n: sum(r["action"] == n for r in results.values()) for n in names}
    total = len(results)
    assert sum(totals.values()) == total
    LX, LW, LY0, LY1 = [30, 315, 600], 270, 58, 334
    CH, CG, CTOP = 46, 6, 112
    slots, cards = {n: 0 for n in names}, []
    for i, tid in enumerate(order):
        r = results[tid]
        li = names.index(r["action"])
        if r["action"] == "route_to_human":
            sub = [(r["route_queue"], RED, "m"), (r["priority"], SECOND, "t")]
        elif r["action"] == "auto_reply":
            assert r["citations"] and not r["grounding_problems"]
            sub = [(f"{len(r['citations'])} KB quotes verified", GREEN, "t")]
        else:
            flag = next(f for f in r["flags"] if f in ("prompt_injection", "churn_risk"))
            sub = [(flag, AMBER, "m")]
        cards.append({"tid": tid, "subject": r["subject"], "lane": li, "slot": slots[r["action"]], "sub": sub,
                      "t0": 0.5 + i * 0.6})
        slots[r["action"]] += 1
    T_TOT = cards[-1]["t0"] + 1.25
    SX, SY = LX[1] + 10, 272                   # staging spot (free space in the middle lane)
    captions = [(0, "The last step is a decision. Each ticket gets exactly one of three outcomes."),
                (T_TOT - 0.1, f"All {total} tickets: {totals['auto_reply']} answered automatically, "
                              f"{totals['draft_for_review']} drafted for review, {totals['route_to_human']} routed to a human queue.")]

    def card(cv, c, x, y, col_a):
        col = lanes[c["lane"]][1]
        edge = mix(BORDER, col, col_a)
        cv.rect(x, y, x + LW - 20, y + CH, r=9, fill=mix(PANEL, BG, 0.0), outline=edge)
        cv.rect(x, y + 9, x + 3.5, y + CH - 9, r=2, fill=mix(MUTED, col, col_a))
        f = font("b", 13)
        cv.text(x + 13, y + 13.5, ell(c["subject"], f, LW - 20 - 13 - 8), f, TEXT)
        cv.text(x + 13, y + 33, c["tid"], font("m", 11.5), MUTED)
        cx = x + 13 + tw(c["tid"], font("m", 11.5)) + 9
        for label, colr, kind in c["sub"]:
            if kind == "m":
                cx += cv.chip(cx, y + 33, label, mix(MUTED, colr, col_a), font("m", 11), h=18, padx=7) + 7
            else:
                cv.text(cx, y + 33, label, font("ui", 12.5), mix(MUTED, mix(colr, TEXT, 0.2), col_a))
                cx += tw(label, font("ui", 12.5)) + 7

    def draw(t):
        cv = Canvas()
        cv.chrome("6 · DECIDE", "Every ticket ends in one of three lanes", "deterministic code", TEAL, captions, t)
        a0 = eout(p(t, 0, 0.45))
        ta = p(t, T_TOT, T_TOT + 0.9)
        for _ in cv.group(a0):
            for i, (name, col, sub) in enumerate(lanes):
                x = LX[i]
                cv.panel(x, LY0, x + LW, LY1, fill=mix(BG, PANEL, 0.55), outline=mix(BORDER, col, 0.25))
                cv.rect(x + 1, LY0 + 1, x + LW - 1, LY0 + 5, r=3, fill=mix(BG, col, 0.85))
                cv.dot(x + 18, LY0 + 21, 4.5, fill=col)
                cv.text(x + 30, LY0 + 20.5, name, font("mb", 14), mix(col, TEXT, 0.3))
                cv.text(x + 16, LY0 + 38, sub, font("ui", 11.5), MUTED)
                if ta > 0:
                    n = round(totals[name] * eout(ta))
                    f = font("b", 22)
                    cv.text(x + LW - 44, LY0 + 26, str(n), f, mix(PANEL, col, min(1, ta * 3)), "rm")
                    cv.text(x + LW - 40, LY0 + 29, f"/{total}", font("ui", 12.5), mix(PANEL, MUTED, min(1, ta * 3)))
            # proportion bar for all tickets
            for _ in cv.group(min(1, ta * 3)):
                bx0, bx1, by = 30, 870, 352
                cv.rect(bx0, by, bx1, by + 12, r=6, fill=PANEL)
                x = bx0
                for name, col, _ in lanes:
                    w = (bx1 - bx0) * totals[name] / total
                    wv = w * eout(ta)
                    if wv > 4:
                        cv.rect(x + 1.5, by, x + wv - 1.5, by + 12, r=5, fill=col)
                    x += w
        moving = []
        for c in cards:                        # settled cards first, moving ones on top
            u = t - c["t0"]
            if u <= 0:
                continue
            tx, ty = LX[c["lane"]] + 10, CTOP + c["slot"] * (CH + CG)
            if u >= 1.1:
                card(cv, c, tx, ty, 1.0)
            else:
                moving.append((c, u, tx, ty))
        for c, u, tx, ty in moving:
            drop, go = eout(p(u, 0, 0.35)), ease(p(u, 0.5, 1.1))
            x = lerp(SX, tx, go)
            y = lerp(lerp(SY - 40, SY, drop), ty, go) - math.sin(go * math.pi) * 14
            for _ in cv.group(p(u, 0, 0.2)):
                cv.rect(x + 2, y + 4, x + LW - 18, y + CH + 5, r=9, fill=mix(BG, (0, 0, 0), 0.5))   # soft shadow
                card(cv, c, x, y, p(u, 0.3, 0.55))
        return cv.frame()

    info = (f"tickets {', '.join(order)} with their real action/queue; totals of {total}: "
            + ", ".join(f"{totals[n]} {n}" for n in names))
    return draw, T_TOT + 1.9, info


# ------------------------------------------------------------------ encode
def save_gif(path, frames):
    try:
        import imageio_ffmpeg
        ff = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        ff = None
    if ff:
        vf = ("split[a][b];[a]palettegen=max_colors=224:stats_mode=full[p];"
              "[b][p]paletteuse=dither=none:diff_mode=rectangle")
        cmd = [ff, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
               "-i", "-", "-filter_complex", vf, "-final_delay", str(round(HOLD * 100)), "-loop", "0", str(path)]
        subprocess.run(cmd, input=b"".join(f.tobytes() for f in frames), check=True)
    else:
        durs = [1000 // FPS] * (len(frames) - 1) + [round(HOLD * 1000)]
        frames[0].save(path, save_all=True, append_images=frames[1:], duration=durs, loop=0, optimize=True)


SCENES = {"redaction": make_redaction, "voting": make_voting, "citation-check": make_citation, "routing": make_routing}


def main():
    want = sys.argv[1:] or list(SCENES)
    OUT.mkdir(parents=True, exist_ok=True)
    for name in want:
        draw, seconds, info = SCENES[name]()
        frames = [draw(i / FPS) for i in range(round(seconds * FPS) + 1)]
        path = OUT / f"anim-{name}.gif"
        save_gif(path, frames)
        print(f"{path.name}: {path.stat().st_size / 1024:.0f} KB, {len(frames)} frames, "
              f"{len(frames) / FPS + HOLD - 1 / FPS:.1f} s\n    {info}")


if __name__ == "__main__":
    main()
