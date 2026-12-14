# Generates docs/images/banner.svg (pure SVG, no external assets). Run: python docs/tools/make_banner.py
import os
from xml.sax.saxutils import escape

W, H = 1200, 300
FONT = "Segoe UI, Inter, system-ui, sans-serif"
MONO = "Cascadia Mono, Consolas, monospace"
BG, PANEL, BORDER = "#0d1117", "#161b22", "#30363d"
TXT, SUB, MUTED = "#e6edf7", "#b4c0d3", "#8593ab"
VIOLET, TEAL, GREEN, AMBER, RED = "#8b5cf6", "#14b8a6", "#22c55e", "#f59e0b", "#ef4444"
VIOLET_L = "#c4b5fd"

out = []
def add(s): out.append(s)

def text(x, y, s, size=15, fill=SUB, weight=None, anchor=None, family=None, ls=None, fit=None):
    a = f'x="{x}" y="{y}" font-size="{size}" fill="{fill}"'
    if weight: a += f' font-weight="{weight}"'
    if anchor: a += f' text-anchor="{anchor}"'
    if family: a += f' font-family="{family}"'
    if ls: a += f' letter-spacing="{ls}"'
    if fit and os.environ.get("SVG_FIT"): a += f' data-fit="{fit[0]},{fit[1]}"'
    add(f'<text {a}>{escape(s)}</text>')

add(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}" role="img" aria-labelledby="t d">')
add('<title id="t">Support Ticket Triage &amp; Deflection Agent</title>')
add('<desc id="d">LLM triage, grounded RAG replies, guardrails and an eval harness. Tickets flow through the agent into three lanes: auto_reply, draft_for_review and route_to_human. 0 unsafe auto-replies, 11/12 official labels, 17/17 drafts grounded.</desc>')
add('<defs>')
add(f'<radialGradient id="glow" cx="0.72" cy="0.5" r="0.55"><stop offset="0" stop-color="{VIOLET}" stop-opacity="0.20"/><stop offset="1" stop-color="{VIOLET}" stop-opacity="0"/></radialGradient>')
add('<pattern id="grid" width="30" height="30" patternUnits="userSpaceOnUse"><path d="M30 0H0V30" fill="none" stroke="#1b222c" stroke-width="1"/></pattern>')
add('<linearGradient id="fade" x1="0" y1="0" x2="1" y2="0"><stop offset="0.3" stop-color="#fff" stop-opacity="0"/><stop offset="0.6" stop-color="#fff" stop-opacity="1"/></linearGradient>')
add('<mask id="m"><rect width="1200" height="300" fill="url(#fade)"/></mask>')
add(f'<linearGradient id="core" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#a78bfa"/><stop offset="1" stop-color="#6d28d9"/></linearGradient>')
for n, c in (("g", GREEN), ("a", AMBER), ("r", RED)):
    add(f'<linearGradient id="l{n}" gradientUnits="userSpaceOnUse" x1="826" y1="0" x2="946" y2="0"><stop offset="0" stop-color="{VIOLET}"/><stop offset="1" stop-color="{c}"/></linearGradient>')
add(f'<linearGradient id="lin" gradientUnits="userSpaceOnUse" x1="712" y1="0" x2="770" y2="0"><stop offset="0" stop-color="#4b5563"/><stop offset="1" stop-color="{VIOLET}"/></linearGradient>')
add('</defs>')
add(f'<rect x="0.5" y="0.5" width="{W-1}" height="{H-1}" rx="14" fill="{BG}" stroke="{BORDER}"/>')
add(f'<rect x="1" y="1" width="{W-2}" height="{H-2}" rx="14" fill="url(#grid)" mask="url(#m)"/>')
add(f'<rect x="1" y="1" width="{W-2}" height="{H-2}" rx="14" fill="url(#glow)"/>')

# ---------------------------------------------------------------- left: title, subtitle, stats
LX = 56
add(f'<rect x="{LX}" y="37" width="10" height="10" rx="3" fill="{VIOLET}"/>')
text(LX + 20, 47, "NORTHWIND BOOKS  ·  SUPPORT AUTOMATION", 13, MUTED, 600, family=MONO, ls="1.5", fit=(LX, 600))
text(LX - 2, 97, "Support Ticket Triage", 43, TXT, 700, fit=(LX, 600))
text(LX - 2, 145, "& Deflection Agent", 43, TXT, 700, fit=(LX, 600))
text(LX, 180, "LLM triage · grounded RAG replies · guardrails · eval harness", 17, SUB, fit=(LX, 600))

SY, SH, SW, SG = 206, 62, 168, 12
stats = [("0", "unsafe auto-replies", GREEN), ("11/12", "official labels", VIOLET_L), ("17/17", "drafts grounded", "#2dd4bf")]
for i, (num, label, col) in enumerate(stats):
    x = LX + i * (SW + SG)
    add(f'<rect x="{x}" y="{SY}" width="{SW}" height="{SH}" rx="12" fill="{PANEL}" stroke="{BORDER}"/>')
    add(f'<rect x="{x}" y="{SY+14}" width="3" height="{SH-28}" rx="1.5" fill="{col}"/>')
    text(x + 18, SY + 31, num, 25, col, 700, fit=(x + 8, x + SW - 8))
    text(x + 18, SY + 50, label, 14, SUB, fit=(x + 8, x + SW - 8))

# ---------------------------------------------------------------- right: tickets -> agent -> three lanes
CX, CY = 798, 150                                 # agent core
lanes = [(88, "auto_reply", GREEN, "g"), (150, "draft_for_review", AMBER, "a"), (212, "route_to_human", RED, "r")]
PX, PW, PH = 946, 198, 42                         # outcome pills

# incoming tickets
for j, ty in enumerate((84, 150, 216)):
    add(f'<path d="M712 {ty}C742 {ty} 742 {CY} 770 {CY}" fill="none" stroke="url(#lin)" stroke-width="2" stroke-opacity="0.85"/>')
for j, ty in enumerate((84, 150, 216)):
    x, y = 636, ty - 23
    add(f'<rect x="{x}" y="{y}" width="76" height="46" rx="8" fill="{PANEL}" stroke="{BORDER}"/>')
    add(f'<circle cx="{x+13}" cy="{y+13}" r="3.5" fill="{(MUTED, VIOLET, MUTED)[j]}"/>')
    add(f'<path d="M{x+23} {y+13}h{(34, 40, 28)[j]}M{x+10} {y+25}h56M{x+10} {y+35}h{(40, 30, 46)[j]}" stroke="#3d4755" stroke-width="3" stroke-linecap="round"/>')

# outgoing lanes
for cy, label, col, g in lanes:
    add(f'<path d="M826 {CY}C886 {CY} 886 {cy} {PX} {cy}" fill="none" stroke="url(#l{g})" stroke-width="2.5"/>')
for cy, label, col, g in lanes:
    add(f'<rect x="{PX}" y="{cy-PH//2}" width="{PW}" height="{PH}" rx="12" fill="{PANEL}" stroke="{col}" stroke-opacity="0.75" stroke-width="1.2"/>')
    add(f'<circle cx="{PX+21}" cy="{cy}" r="9" fill="{col}" fill-opacity="0.16"/><circle cx="{PX+21}" cy="{cy}" r="4.5" fill="{col}"/>')
    text(PX + 40, cy + 5, label, 15, TXT, 500, family=MONO, fit=(PX + 34, PX + PW - 10))

# agent core
add(f'<circle cx="{CX}" cy="{CY}" r="40" fill="{VIOLET}" fill-opacity="0.10" stroke="{VIOLET}" stroke-opacity="0.35"/>')
add(f'<circle cx="{CX}" cy="{CY}" r="28" fill="url(#core)"/>')
add(f'<g transform="translate({CX-13} {CY-13}) scale(1.0833)" fill="none" stroke="#fff" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M12 2.5l8 3v6c0 5-3.4 8.8-8 10.5-4.6-1.7-8-5.5-8-10.5v-6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/></g>')
add('</svg>')

svg = "\n".join(out)
dest = os.environ.get("SVG_OUT") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "images", "banner.svg")
os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
open(dest, "w", encoding="utf-8", newline="\n").write(svg + "\n")
print("banner.svg", f"{W}x{H}", len(svg.encode()), "bytes")
