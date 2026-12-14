"""docs/images/scorecard.svg from outputs/results.json (outcome split) + figures in outputs/eval_report.md / WRITEUP.md."""
import json, re
from collections import Counter
from pathlib import Path
from xml.sax.saxutils import escape as e

ROOT = Path(__file__).resolve().parents[2]
res = json.loads((ROOT / "outputs/results.json").read_text("utf-8"))
n = len(res)
cnt = Counter(r["action"] for r in res)

# Pull headline numbers from the reports so nothing is typed in by hand.
rep = (ROOT / "outputs/eval_report.md").read_text("utf-8")
off = rep.split("### Against labeled_sample.csv (official)")[1].split("### Against")[0]
def acc(field):
    m = re.search(rf"\| {field} \| (\d+)% \((\d+)/(\d+)\)", off); return int(m[1]), int(m[2]), int(m[3])
fields = [("Category", acc("category")), ("Priority", acc("priority")),
          ("Product area", acc("product_area")), ("Deflectable", acc("deflectable"))]
m = re.search(r"\*\*all four fields\*\* \| (\d+)% \((\d+)/(\d+)\)", off); all4 = (int(m[2]), int(m[3]))
unsafe = int(re.search(r"Auto-replies sent on tickets that needed a human: \*\*(\d+)\*\*", off)[1])
g = re.search(r"Drafts produced: (\d+); grounded & clean: \d+% \((\d+)/(\d+)\)", rep); grounded = (int(g[2]), int(g[3]))
tone = rep.split("## Tone invariance")[1]
tp, tt = tone.count("| PASS |"), tone.count("| PASS |") + tone.count("| FAIL |")
w = (ROOT / "WRITEUP.md").read_text("utf-8")
per_ticket = re.search(r"One ticket[^\n]*\*\*~\$([\d.]+)\*\*", w)[1]
all_cost = re.search(r"All 38 tickets[^\n]*\*\*\$([\d.]+)\*\*", w)[1]
print(all4, unsafe, grounded, (tp, tt), per_ticket, all_cost, dict(cnt))

BG, PANEL, BORDER = "#0d1117", "#161b22", "#30363d"
TX, T2, MU = "#e6edf7", "#b4c0d3", "#8593ab"
GREEN, AMBER, RED, VIOLET, TEAL = "#22c55e", "#f59e0b", "#ef4444", "#8b5cf6", "#14b8a6"
SANS = "Segoe UI, Inter, system-ui, sans-serif"; MONO = "Cascadia Mono, Consolas, monospace"
o = []
def t(x, y, s, size=14, fill=TX, weight=400, anchor="start", font=SANS, ls=None):
    o.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-weight="{weight}" text-anchor="{anchor}" '
             f'font-family="{font}"{f" letter-spacing={chr(34)}{ls}{chr(34)}" if ls else ""}>{e(str(s))}</text>')
def rect(x, y, w_, h, fill, rx=12, stroke=None):
    o.append(f'<rect x="{x}" y="{y}" width="{w_}" height="{h}" rx="{rx}" fill="{fill}"' + (f' stroke="{stroke}"' if stroke else "") + "/>")

o.append(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 360" width="1200" height="360" role="img" '
         f'aria-label="Evaluation scorecard">')
rect(0, 0, 1200, 360, BG, 0)
t(40, 40, "Evaluation scorecard", 20, TX, 600)
t(1160, 40, f"{n} tickets, GLM 5.3 final run", 13, MU, anchor="end")

# --- headline tiles
tiles = [(f"{all4[0]}/{all4[1]}", "official labels, all 4 correct", VIOLET),
         (str(unsafe), "unsafe auto-replies", GREEN),
         (f"{grounded[0]}/{grounded[1]}", "drafts grounded in the KB", TEAL),
         (f"{tp}/{tt}", "tone-invariance pairs held", TEAL),
         (f"~${per_ticket}", f"per ticket, ${all_cost} for all {n}", AMBER)]
tw, gap, x0 = 204, 25, 40
for i, (big, lab, c) in enumerate(tiles):
    x = x0 + i * (tw + gap)
    rect(x, 64, tw, 104, PANEL, 12, BORDER)
    rect(x, 64, 4, 104, c, 2)
    t(x + 22, 114, big, 36, c, 700)
    t(x + 22, 144, lab, 13, T2)

# --- left: per-field accuracy on official sample
t(40, 214, "Official labeled sample (12 tickets)", 13, MU, 600, ls="0.3")
bx, bw = 170, 330
for i, (name, (pct, a, b)) in enumerate(fields):
    y = 232 + i * 30
    t(40, y + 15, name, 14, T2)
    rect(bx, y, bw, 20, "#21262d", 6)
    rect(bx, y, max(8, bw * a / b), 20, VIOLET if a < b else TEAL, 6)
    t(bx + bw + 14, y + 15, f"{pct}%  ({a}/{b})", 13, TX, 600)

# --- right: stacked outcome bar
rx0, rw = 640, 520
t(rx0, 214, f"Outcome of all {n} tickets", 13, MU, 600, ls="0.3")
segs = [("auto_reply", "Auto-reply", GREEN), ("draft_for_review", "Draft for review", AMBER), ("route_to_human", "Route to human", RED)]
o.append(f'<defs><clipPath id="bar"><rect x="{rx0}" y="232" width="{rw}" height="44" rx="10"/></clipPath></defs><g clip-path="url(#bar)">')
x = rx0
for k, lab, c in segs:
    wseg = rw * cnt[k] / n
    o.append(f'<rect x="{x:.1f}" y="232" width="{wseg:.1f}" height="44" fill="{c}"/>')
    if wseg > 40:
        t(x + wseg / 2, 262, cnt[k], 20, BG, 700, "middle")
    x += wseg
o.append("</g>")
t(rx0, 304, f"{cnt['auto_reply']} Auto-reply", 14, GREEN, 600)
t(rx0 + rw * cnt['auto_reply'] / n + 8, 324, f"{cnt['draft_for_review']} Draft for review", 13, AMBER, 600)
t(rx0 + rw, 304, f"{cnt['route_to_human']} Route to human", 14, RED, 600, "end")
o.append(f'<path d="M{rx0 + rw*cnt["auto_reply"]/n + rw*cnt["draft_for_review"]/n/2:.1f} 278 V 314" stroke="{AMBER}" stroke-width="1.5" fill="none"/>')
o.append("</svg>")
(ROOT / "docs/images/scorecard.svg").write_text("\n".join(o), "utf-8")
