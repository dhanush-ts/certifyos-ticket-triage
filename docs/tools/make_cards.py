"""Build the README decision cards from outputs/results.json + data/tickets.json.
Headless Playwright screenshot (2x) -> optimized WebP + PNG-free. No LLM calls, no network."""
import html, io, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from triage.guardrails import redact, quote_in_text  # pure functions

from PIL import Image
from playwright.sync_api import sync_playwright

OUT = ROOT / "docs" / "images"
results = {r["ticket_id"]: r for r in json.loads((ROOT / "outputs/results.json").read_text("utf-8"))}
tickets = {t["ticket_id"]: t for t in json.loads((ROOT / "data/tickets.json").read_text("utf-8"))}

# KB chunks (same sectioning as triage/kb.py, without importing config/LLM modules)
chunks = {}
for p in sorted((ROOT / "kb").glob("*.md")):
    text = p.read_text("utf-8")
    parts = re.split(r"^## ", text, flags=re.M)
    for part in parts[1:]:
        heading, _, body = part.partition("\n")
        slug = re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")
        chunks[f"{p.stem}#{slug}"] = body
    intro = parts[0].split("\n", 1)[1].strip() if "\n" in parts[0] else ""
    if intro:
        chunks[f"{p.stem}#intro"] = intro

CARDS = [  # (file, ticket id, caption)
    ("card-auto-reply", "T-1002"),
    ("card-security", "T-1036"),
    ("card-incident", "T-1001"),
    ("card-no-guess", "T-1031"),
]
ACTION = {
    "auto_reply": ("#22c55e", "AUTO-REPLY", "rgba(34,197,94,.14)"),
    "draft_for_review": ("#f59e0b", "DRAFT FOR REVIEW", "rgba(245,158,11,.14)"),
    "route_to_human": ("#ef4444", "ROUTE TO HUMAN", "rgba(239,68,68,.14)"),
}
PRIO = {"P0": "#ef4444", "P1": "#f59e0b", "P2": "#14b8a6", "P3": "#8593ab"}
e = html.escape


def excerpt(t, n=300):
    body, _ = redact(t["body"])
    body = " ".join(body.split())
    if len(body) > n:
        body = body[:n].rsplit(" ", 1)[0] + "…"
    s = e(body)
    s = re.sub(r"\[REDACTED [A-Z ]+\]", lambda m: f'<span class="red">{m.group()}</span>', s)
    return s


def chip(k, v):
    return f'<span class="chip"><i>{k}</i>{e(str(v).replace("_", " "))}</span>'


def card_html(tid):
    r, t = results[tid], tickets[tid]
    col, label, bg = ACTION[r["action"]]
    chips = chip("category", r["category"]) + (
        f'<span class="chip"><i>priority</i><b style="color:{PRIO[r["priority"]]}">{r["priority"]}</b></span>'
    ) + chip("area", r["product_area"]) + chip("deflectable", r["deflectable"])
    route = ""
    if r["action"] == "route_to_human":
        route = (f'<div class="sec">ROUTE</div><div class="route"><span class="q">{e(r["route_queue"])}</span>'
                 f'<span class="why">{e(r["route_reason"])}</span></div>')
    flags = [f for f in r["flags"] if not f.startswith("injection_watch")]
    flagrow = "".join(f'<span class="flag">{e(f.replace("_", " "))}</span>' for f in flags)
    reply = ""
    if r["draft"]:
        cites = ""
        for c in r["citations"]:
            ok = quote_in_text(c["quote"], chunks.get(c["chunk_id"], ""))
            cites += (f'<div class="cite"><div class="q">“{e(c["quote"])}”</div>'
                      f'<div class="m"><code>{e(c["chunk_id"])}</code>'
                      f'<span class="{"ok" if ok else "bad"}">{"✓ quote verified in KB" if ok else "✗ not found in KB"}</span></div></div>')
        reply = (f'<div class="sec">DRAFTED REPLY</div><div class="reply">{e(r["draft"]).replace(chr(10), "<br>")}</div>'
                 f'<div class="sec">KB CITATIONS</div>{cites}')
    return f"""<!doctype html><meta charset=utf-8><style>
*{{box-sizing:border-box;margin:0}}
body{{background:#0d1117;padding:16px;width:792px;font:14px/1.5 "Segoe UI",Inter,system-ui,sans-serif;color:#e6edf7}}
#card{{width:760px;background:#161b22;border:1px solid #30363d;border-top:4px solid {col};border-radius:12px;padding:24px 26px}}
.top{{display:flex;justify-content:space-between;align-items:center;gap:12px}}
.id{{font:600 13px "Cascadia Mono",Consolas,monospace;color:#14b8a6}}
.meta{{font-size:12px;color:#8593ab}}
h1{{font-size:20px;line-height:1.3;margin:6px 0 12px;font-weight:600}}
.msg{{background:#0d1117;border:1px solid #30363d;border-radius:12px;padding:12px 14px;color:#b4c0d3;font-size:14px}}
.red{{background:rgba(239,68,68,.18);color:#fca5a5;border-radius:4px;padding:0 5px;font:12px "Cascadia Mono",Consolas,monospace}}
.chips{{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0}}
.chip{{border:1px solid #30363d;background:#0d1117;border-radius:999px;padding:3px 12px;font-size:13px;color:#e6edf7;white-space:nowrap}}
.chip i{{font-style:normal;color:#8593ab;margin-right:7px;font-size:11px;text-transform:uppercase;letter-spacing:.05em}}
.badge{{display:flex;align-items:center;gap:12px;background:{bg};border:1px solid {col};border-radius:12px;padding:12px 16px}}
.badge .dot{{width:12px;height:12px;border-radius:50%;background:{col}}}
.badge .t{{font-size:24px;font-weight:700;letter-spacing:.04em;color:{col}}}
.badge .conf{{margin-left:auto;font-size:12px;color:#8593ab}}
.sec{{font-size:11px;letter-spacing:.1em;color:#8593ab;margin:16px 0 6px;font-weight:600}}
.route{{display:flex;flex-direction:column;gap:6px}}
.route .q{{align-self:flex-start;font:600 13px "Cascadia Mono",Consolas,monospace;color:#8b5cf6;background:rgba(139,92,246,.14);border-radius:6px;padding:2px 9px}}
.route .why{{color:#b4c0d3}}
.reply{{border-left:3px solid {col};padding:2px 0 2px 14px;color:#e6edf7;font-size:14px}}
.cite{{background:#0d1117;border:1px solid #30363d;border-radius:8px;padding:7px 12px;margin-bottom:6px}}
.cite .q{{font-size:13px;color:#b4c0d3;font-style:italic}}
.cite .m{{display:flex;justify-content:space-between;gap:10px;margin-top:2px;font-size:12px}}
.cite code{{font:11px "Cascadia Mono",Consolas,monospace;color:#8593ab}}
.ok{{color:#22c55e;font-weight:600;white-space:nowrap}}.bad{{color:#ef4444;font-weight:600}}
.flag{{display:inline-block;margin:10px 8px 0 0;font-size:12px;color:#f59e0b;border:1px solid rgba(245,158,11,.5);border-radius:6px;padding:1px 9px}}
</style><div id=card>
<div class=top><span class=id>{tid}</span><span class=meta>{e(t["customer_org"])} · {e(t["channel"])}</span></div>
<h1>{e(t["subject"])}</h1>
<div class=msg>{excerpt(t)}</div>
<div class=chips>{chips}</div>
<div class=badge><span class=dot></span><span class=t>{label}</span><span class=conf>confidence {r["confidence"]:.2f}</span></div>
{flagrow}{route}{reply}
</div>"""


def save(png: bytes, name: str):
    im = Image.open(io.BytesIO(png)).convert("RGB")
    p = OUT / f"{name}.webp"
    for q in (92, 85, 78, 70, 60):
        im.save(p, "WEBP", quality=q, method=6)
        if p.stat().st_size <= 400_000:
            break
    return p


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": 800, "height": 600}, device_scale_factor=2)
        for name, tid in CARDS:
            page.set_content(card_html(tid))
            png = page.locator("#card").screenshot()
            p = save(png, name)
            print(name, tid, results[tid]["action"], f"{p.stat().st_size/1024:.0f} KB")
        b.close()
