# Generates docs/images/pipeline.svg (pure SVG, no external assets). Run: python docs/tools/make_pipeline.py
import os
from xml.sax.saxutils import escape

W = 1200
FONT = "Segoe UI, Inter, system-ui, sans-serif"
MONO = "Cascadia Mono, Consolas, monospace"
BG, PANEL, BORDER = "#0d1117", "#161b22", "#30363d"
TXT, SUB, MUTED = "#e6edf7", "#b4c0d3", "#8593ab"
VIOLET, TEAL, GREEN, AMBER, RED = "#8b5cf6", "#14b8a6", "#22c55e", "#f59e0b", "#ef4444"
LIGHT = {VIOLET: "#c4b5fd", TEAL: "#5eead4", GREEN: "#86efac", AMBER: "#fcd34d", RED: "#fca5a5"}
LINE = "#6e7b91"

out = []
def add(s): out.append(s)

def rich(s, mono_fill):
    """`code` spans become monospace tspans."""
    parts = s.split("`")
    return "".join(escape(p) if i % 2 == 0 else f'<tspan font-family="{MONO}" font-size="14" fill="{mono_fill}">{escape(p)}</tspan>'
                   for i, p in enumerate(parts))

def text(x, y, s, size=15, fill=SUB, weight=None, anchor=None, family=None, ls=None, fit=None, mono_fill=TXT):
    a = f'x="{x}" y="{y}" font-size="{size}" fill="{fill}"'
    if weight: a += f' font-weight="{weight}"'
    if anchor: a += f' text-anchor="{anchor}"'
    if family: a += f' font-family="{family}"'
    if ls: a += f' letter-spacing="{ls}"'
    if fit and os.environ.get("SVG_FIT"): a += f' data-fit="{fit[0]},{fit[1]}"'
    add(f'<text {a}>{rich(s, mono_fill)}</text>')

def rect(x, y, w, h, fill, stroke=None, sw=1.2, rx=12, dash=None, op=None, sop=None):
    a = f'x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}"'
    if op is not None: a += f' fill-opacity="{op}"'
    if stroke: a += f' stroke="{stroke}" stroke-width="{sw}"'
    if sop is not None: a += f' stroke-opacity="{sop}"'
    if dash: a += f' stroke-dasharray="{dash}"'
    add(f'<rect {a}/>')

def path(d, color=LINE, sw=2, mk="line", dash=None):
    a = f' stroke-dasharray="{dash}"' if dash else ""
    m = f' marker-end="url(#ah-{mk})"' if mk else ""
    add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}" stroke-linejoin="round"{a}{m}/>')

def label(y, s):
    text(48, y, s, 13, MUTED, 700, ls="2.2")

ICONS = {
    "ticket": '<path d="M3 8a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v2a2 2 0 0 0 0 4v2a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-2a2 2 0 0 0 0-4z"/><path d="M14 6.5v11" stroke-dasharray="2 2.6"/>',
    "book": '<path d="M4 4.5A2.5 2.5 0 0 1 6.5 2H20v16H6.5A2.5 2.5 0 0 0 4 20.5z"/><path d="M4 20.5A2.5 2.5 0 0 0 6.5 22H20v-4"/><path d="M8.5 7h7M8.5 11h5"/>',
    "sparkle": '<path d="M11 3l2.1 6.4L19.5 11.5l-6.4 2.1L11 20l-2.1-6.4L2.5 11.5l6.4-2.1z"/><path d="M19.5 2.5v4M17.5 4.5h4"/>',
    "file": '<path d="M6 2.5h8l5 5V21a.5.5 0 0 1-.5.5h-12A.5.5 0 0 1 6 21z"/><path d="M14 2.5v5h5M9.500 13h6M9.5 17h6"/>',
    "table": '<rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M3 10h18M3 15h18M9.500 4v16"/>',
    "board": '<rect x="3" y="3.500" width="18" height="17" rx="2.5"/><path d="M8 7.5v8M12 7.5v5M16 7.5v10"/>',
}
def icon(name, x, y, color, size=24):
    s = size / 24
    add(f'<g transform="translate({x} {y}) scale({s:g})" fill="none" stroke="{color}" stroke-width="{1.8/s:.2f}" stroke-linecap="round" stroke-linejoin="round">{ICONS[name].replace(".500", ".5")}</g>')

def io_card(x, y, w, h, ic, icol, title, sub, dash=None, stroke=BORDER, title_mono=True):
    rect(x, y, w, h, PANEL, stroke, 1.2, 12, dash)
    icon(ic, x + 16, y + (h - 26) // 2, icol, 26)
    fit = (x + 52, x + w - 10)
    text(x + 56, y + h // 2 - 4, title, 15, TXT, 600, family=MONO if title_mono else None, fit=fit)
    text(x + 56, y + h // 2 + 17, sub, 14, SUB, fit=fit)

def tag(xr, y, s, col):
    """Right-aligned tag ending at xr. Returns its left edge."""
    w = int(len(s) * 8.2 + 20)
    rect(xr - w, y, w, 22, col, col, 1, 11, op=0.16, sop=0.7)
    text(xr - w / 2, y + 15.5, s, 12, LIGHT[col], 700, "middle", ls="1", fit=(xr - w + 5, xr - 5))
    return xr - w

def step(x, y, w, h, n, title, src, col, tags, lines):
    rect(x, y, w, h, PANEL, None)
    rect(x, y, w, h, col, col, 1.4, 12, op=0.07, sop=0.75)
    add(f'<circle cx="{x+30}" cy="{y+31}" r="15" fill="{col}"/>')
    text(x + 30, y + 37, str(n), 17, "#0d1117" if col == TEAL else "#ffffff", 700, "middle")
    xr = x + w - 14
    for t, c in reversed(tags):
        xr = tag(xr, y + 14, t, c) - 6
    text(x + 56, y + 30, title, 18, TXT, 700, fit=(x + 50, xr))
    text(x + 56, y + 50, src, 13, MUTED, family=MONO, fit=(x + 50, x + w - 10))
    ly = y + 80
    for l in lines:
        cont = l.startswith("  ")
        if not cont:
            add(f'<circle cx="{x+22}" cy="{ly-5}" r="2.6" fill="{col}"/>')
        text(x + 34, ly, l.strip(), 15, SUB, fit=(x + 30, x + w - 10), mono_fill=LIGHT[col])
        ly += 21

# ------------------------------------------------------------------ layout
CX = [48, 428, 808]; CW = 344                    # three columns
MID = [x + CW // 2 for x in CX]                  # 220, 600, 980
IN_Y, IN_H = 124, 66
R1 = IN_Y + IN_H + 50; SH = 172                  # step rows
R2 = R1 + SH + 62
BUS = R2 + SH + 34
OC_Y, OC_H = BUS + 34, 142                       # outcomes
OX = [(48, 290), (362, 290), (676, 476)]
OMID = [x + w // 2 for x, w in OX]               # 193, 507, 914
COL_Y = OC_Y + OC_H + 22                         # collector line
OUT_Y, OUT_H = COL_Y + 36, 66                  # outputs container holds three cards
H = OUT_Y + OUT_H + 24 + 32

add(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}" role="img" aria-labelledby="t d">')
add('<title id="t">Triage pipeline: Guard, Retrieve, Classify, Policy, Draft, Decide</title>')
add('<desc id="d">Tickets and the help-center knowledge base flow through six steps. 1 Guard redacts secrets and detects prompt injection. 2 Retrieve ranks KB sections by embedding similarity. 3 Classify asks the LLM three times and majority-votes. 4 Policy applies hard taxonomy rules. 5 Draft writes a cited reply that code verifies. 6 Decide picks auto_reply, draft_for_review or route_to_human with a queue. Results are written to results.json, results.csv and optionally Jira.</desc>')
add('<defs>')
for n, c in (("line", LINE), ("violet", VIOLET), ("green", GREEN), ("amber", AMBER), ("red", RED)):
    add(f'<marker id="ah-{n}" markerWidth="12" markerHeight="12" refX="9" refY="6" orient="auto" markerUnits="userSpaceOnUse"><path d="M1.5 1.5L10.5 6L1.5 10.5z" fill="{c}"/></marker>')
add('</defs>')
add(f'<rect x="0.5" y="0.5" width="{W-1}" height="{H-1}" rx="14" fill="{BG}" stroke="{BORDER}"/>')

# header + legend
text(48, 52, "How one ticket is triaged", 26, TXT, 700)
text(48, 78, "The LLM proposes labels and drafts. Deterministic code redacts, votes, enforces policy and verifies.", 15, SUB, fit=(48, 760))
LGY = 36
rect(868, LGY, 284, 34, PANEL, BORDER, 1, 10)
rect(884, LGY + 10, 14, 14, VIOLET, rx=4); text(906, LGY + 22, "LLM call", 14, SUB)
rect(986, LGY + 10, 14, 14, TEAL, rx=4);   text(1008, LGY + 22, "Deterministic code", 14, SUB, fit=(1008, 1140))

# inputs
label(IN_Y - 12, "INPUTS")
io_card(CX[0], IN_Y, CW, IN_H, "ticket", LIGHT[TEAL], "tickets.json / .csv", "ticket id, subject, body, customer org")
io_card(CX[1], IN_Y, CW, IN_H, "book", LIGHT[TEAL], "kb/*.md", "8 help-center articles, split into 37 sections")
io_card(CX[2], IN_Y, CW, IN_H, "sparkle", LIGHT[VIOLET], "GLM 5.3 → Gemini → Luna", "provider fallback chain, retries with backoff",
        title_mono=False)
for i in range(3):
    path(f"M{MID[i]} {IN_Y+IN_H}V{R1-3}", VIOLET if i == 2 else LINE, mk="violet" if i == 2 else "line")

# steps
label(R1 - 16, "PIPELINE")
L, C = ("LLM", VIOLET), ("CODE", TEAL)
steps = [
    (1, "Guard", "triage/guardrails.py", TEAL, [C], [
        "Redacts card numbers, CVV, API keys,", "  passwords, phones before any LLM call",
        "Layered prompt-injection detection:", "  normalize → heuristics → classifier"]),
    (2, "Retrieve", "triage/kb.py", TEAL, [C], [
        "KB sections ranked by cosine similarity", "Embeddings: `gemini-embedding-001`",
        "Best match under `0.68` is flagged weak", "Keyword fallback if embeddings fail"]),
    (3, "Classify ×3 + vote", "triage/pipeline.py · prompts.py", VIOLET, [L, C], [
        "GLM 5.3 first, then Gemini, then Luna", "Strict pydantic JSON, 4 taxonomy labels",
        "Majority vote per field, ties go safe", "Early stop when the first 2 votes agree"]),
    (4, "Policy", "pipeline.py · apply_policy", TEAL, [C], [
        "Taxonomy rules the model can't override", "P0 / P1 always go to a human",
        "Only `how_to` / `access` can be deflectable", "Tone can't raise priority"]),
    (5, "Draft", "triage/pipeline.py · guardrails.py", VIOLET, [L, C], [
        "Runs only if the ticket is deflectable", "Every fact cites a KB chunk id and a",
        "  verbatim quote", "Code verifies the quote is in that chunk"]),
    (6, "Decide", "triage/pipeline.py", TEAL, [C], [
        "`auto_reply` only if deflectable,", "  grounded and nothing is flagged",
        "Otherwise a draft for review, or a", "  human queue with a reason"]),
]
for i, (n, title, src, col, tags, lines) in enumerate(steps):
    step(CX[i % 3], R1 if i < 3 else R2, CW, SH, n, title, src, col, tags, lines)
for ry in (R1, R2):
    for i in (0, 1):
        path(f"M{CX[i]+CW} {ry+SH//2}H{CX[i+1]-3}")
gy = R1 + SH + 31                                # 3 -> 4 return connector
path(f"M{MID[2]} {R1+SH}V{gy-10}Q{MID[2]} {gy} {MID[2]-10} {gy}H{MID[0]+10}Q{MID[0]} {gy} {MID[0]} {gy+10}V{R2-3}")

# outcomes
label(BUS + 18, "OUTCOMES")
ocol = [GREEN, AMBER, RED]; omk = ["green", "amber", "red"]
path(f"M{MID[2]} {R2+SH}V{BUS}", mk=None)
path(f"M{OMID[0]} {BUS}H{MID[2]}", mk=None)
for i in range(3):
    path(f"M{OMID[i]} {BUS}V{OC_Y-3}", ocol[i], mk=omk[i])
add(f'<circle cx="{MID[2]}" cy="{BUS}" r="3.5" fill="{LINE}"/>')
outcomes = [
    ("auto_reply", ["Sent straight to the customer.", "Deflectable, every quote verified,", "nothing flagged."]),
    ("draft_for_review", ["A human approves the draft.", "A review flag was raised or a", "grounding check failed."]),
    ("route_to_human", ["Not deflectable, or no grounded answer. Routed with a reason to:"]),
]
for i, ((x, w), (name, lines)) in enumerate(zip(OX, outcomes)):
    col = ocol[i]
    rect(x, OC_Y, w, OC_H, PANEL, None)
    rect(x, OC_Y, w, OC_H, col, col, 1.4, 12, op=0.07, sop=0.75)
    add(f'<circle cx="{x+24}" cy="{OC_Y+27}" r="9" fill="{col}" fill-opacity="0.18"/><circle cx="{x+24}" cy="{OC_Y+27}" r="4.5" fill="{col}"/>')
    text(x + 42, OC_Y + 33, name, 17, LIGHT[col], 600, family=MONO, fit=(x + 38, x + w - 10))
    for j, l in enumerate(lines):
        text(x + 18, OC_Y + 62 + 21 * j, l, 15, SUB, fit=(x + 12, x + w - 10))
# queue chips inside route_to_human
qx0, qy = OX[2][0] + 18, OC_Y + 76
rows = [["incident_on_call", "security_incident"], ["engineering_escalation", "tier2_support", "+ 5 more"]]
for r, row in enumerate(rows):
    qx = qx0
    for q in row:
        y = qy + r * 30
        if q.startswith("+"):
            text(qx + 4, y + 17, q, 14, MUTED); continue
        w = int(len(q) * 8.3 + 20)
        rect(qx, y, w, 24, BG, RED, 1, 8, sop=0.55)
        text(qx + w / 2, y + 16.5, q, 13.5, LIGHT[RED], None, "middle", MONO, fit=(qx + 5, qx + w - 5))
        qx += w + 8

# outputs
label(COL_Y + 22, "OUTPUTS")
for i in range(3):
    path(f"M{OMID[i]} {OC_Y+OC_H}V{COL_Y}", mk=None)
path(f"M{OMID[0]} {COL_Y}H{OMID[2]}", mk=None)
path(f"M{MID[1]} {COL_Y}V{OUT_Y-3}")
add(f'<circle cx="{MID[1]}" cy="{COL_Y}" r="3.5" fill="{LINE}"/>')
rect(48, OUT_Y, W - 96, OUT_H + 24, PANEL, BORDER, 1.2, 14, op=0.45)
PX = [60, 432, 804]; PW = 336
io_card(PX[0], OUT_Y + 12, PW, OUT_H, "file", TXT, "outputs/results.json", "full detail: votes, flags, citations, reasons")
io_card(PX[1], OUT_Y + 12, PW, OUT_H, "table", TXT, "outputs/results.csv", "one row per ticket")
io_card(PX[2], OUT_Y + 12, PW, OUT_H, "board", MUTED, "Jira issues", "optional · --push-jira · safe to re-run", dash="6 5", stroke=LINE,
        title_mono=False)
add('</svg>')

svg = "\n".join(out)
dest = os.environ.get("SVG_OUT") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "images", "pipeline.svg")
os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
open(dest, "w", encoding="utf-8", newline="\n").write(svg + "\n")
print("pipeline.svg", f"{W}x{H}", len(svg.encode()), "bytes")
