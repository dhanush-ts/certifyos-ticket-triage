"""docs/images/outcomes.svg: triage board, one row per ticket, from outputs/results.json."""
import json
from collections import Counter
from pathlib import Path
from xml.sax.saxutils import escape as e

ROOT = Path(__file__).resolve().parents[2]
res = json.loads((ROOT / "outputs/results.json").read_text("utf-8"))
cnt = Counter(r["action"] for r in res)
COL = {"auto_reply": "#22c55e", "draft_for_review": "#f59e0b", "route_to_human": "#ef4444"}
LAB = {"auto_reply": "Auto-reply", "draft_for_review": "Draft for review", "route_to_human": "Route to human"}
SANS = "Segoe UI, Inter, system-ui, sans-serif"; MONO = "Cascadia Mono, Consolas, monospace"
ROWS, COLS, CW, RH, X0, Y0 = 13, 3, 360, 30, 40, 96
W, H = 1200, Y0 + ROWS * RH + 44
o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="Triage board">',
     f'<rect width="{W}" height="{H}" fill="#0d1117"/>',
     f'<text x="40" y="40" font-size="20" font-weight="600" fill="#e6edf7" font-family="{SANS}">Triage board: what happened to each ticket</text>']
lx = 40
for k in COL:
    o.append(f'<rect x="{lx}" y="56" width="12" height="12" rx="3" fill="{COL[k]}"/>')
    s = f"{LAB[k]} ({cnt[k]})"
    o.append(f'<text x="{lx+20}" y="67" font-size="13" fill="#b4c0d3" font-family="{SANS}">{s}</text>')
    lx += 40 + len(s) * 7.4
for i, r in enumerate(res):
    c, row = divmod(i, ROWS)
    x, y = X0 + c * (CW + 20), Y0 + row * RH
    col = COL[r["action"]]
    dest = r["route_queue"] if r["action"] == "route_to_human" else ("auto-reply" if r["action"] == "auto_reply" else "draft, human reviews")
    o.append(f'<rect x="{x}" y="{y}" width="{CW}" height="{RH-4}" rx="8" fill="#161b22" stroke="#30363d"/>')
    o.append(f'<rect x="{x}" y="{y}" width="5" height="{RH-4}" rx="2" fill="{col}"/>')
    o.append(f'<text x="{x+16}" y="{y+18}" font-size="12" fill="#b4c0d3" font-family="{MONO}">{e(r["ticket_id"])}</text>')
    o.append(f'<text x="{x+CW-12}" y="{y+18}" font-size="12" font-weight="600" fill="{col}" text-anchor="end" font-family="{MONO}">{e(dest)}</text>')
    pri = r["priority"]
    o.append(f'<text x="{x+84}" y="{y+18}" font-size="12" font-weight="600" fill="{"#ef4444" if pri=="P0" else "#f59e0b" if pri=="P1" else "#8593ab"}" font-family="{SANS}">{pri}</text>')
o.append(f'<text x="40" y="{H-16}" font-size="12" fill="#8593ab" font-family="{SANS}">Ticket ID, priority, then the queue (or auto-reply / draft). Source: outputs/results.json</text>')
o.append("</svg>")
(ROOT / "docs/images/outcomes.svg").write_text("\n".join(o), "utf-8")
