"""Render docs/tools/demo_capture.json into an animated terminal GIF (no screen recording, no LLM calls).

    python docs/tools/make_demo.py

Writes docs/images/demo.gif, docs/images/demo-poster.png and (if smaller) docs/images/demo.webp.
Scene 1: the real `run.py` capture, long waits compressed. Scene 2: the real pytest result.
"""
import json, math, re
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
OUT = HERE.parent / "images"
cap = json.loads((HERE / "demo_capture.json").read_text(encoding="utf-8"))

W, H, FPS = 1000, 600, 12
BG, PANEL, TEXT, MUTED = "#0d1117", "#161b22", "#e6edf7", "#8593ab"
VIOLET, TEAL, GREEN, AMBER, RED = "#8b5cf6", "#14b8a6", "#22c55e", "#f59e0b", "#ef4444"
BORDER = "#30363d"
VIOLET_L = "#a78bfa"
ACTION = {"auto_reply": GREEN, "draft_for_review": AMBER, "route_to_human": RED}
PRI = {"P0": RED, "P1": AMBER, "P2": TEXT, "P3": MUTED}
TICKET_COL = {}
_pal = [VIOLET_L, TEAL, "#60a5fa", "#f472b6", "#fbbf24"]

FONT_PATH = next(p for p in ("C:/Windows/Fonts/CascadiaMono.ttf", "C:/Windows/Fonts/consola.ttf") if Path(p).exists())
FS, LH = 15, 20
font = ImageFont.truetype(FONT_PATH, FS)
CW = font.getlength("M")
X0, Y0 = 36, 62          # text origin
TOP, ROWS = 48, 25       # body top, visible rows


# ---------------------------------------------------------------- styling
def ticket_color(tid):
    if tid not in TICKET_COL:
        TICKET_COL[tid] = _pal[len(TICKET_COL) % len(_pal)]
    return TICKET_COL[tid]


def style(text):
    """Return [(string, colour)] for one captured stdout line."""
    if not text.strip():
        return []
    m = re.match(r"^(\s*)(T-\d+)(\s+)(phase .*)$", text)
    if m:  # dim phase line; ticket id keeps its own hue so interleaved tickets are easy to follow
        return [(m[1], MUTED), (m[2], ticket_color(m[2])), (m[3], MUTED), (m[4], MUTED)]
    m = re.match(r"^(\s*\[\d+/\d+\]\s+)(T-\d+)( -> )(\w+)$", text)
    if m:
        return [(m[1], MUTED), (m[2], ticket_color(m[2])), (m[3], MUTED), (m[4], ACTION.get(m[4], TEXT))]
    if text.startswith("ticket "):
        return [(text, MUTED)]
    m = re.match(r"^(T-\d+)(\s+)(\w+)(\s+)(P\d)(\s+)(\w+)(\s+)(yes|no)(\s+)(\w+)(\s+)([\d.]+)$", text)
    if m:
        g = m.groups()
        return [(g[0], ticket_color(g[0])), (g[1], TEXT), (g[2], TEAL), (g[3], TEXT), (g[4], PRI[g[4]]),
                (g[5], TEXT), (g[6], TEXT), (g[7], TEXT), (g[8], MUTED), (g[9], TEXT),
                (g[10], ACTION.get(g[10], TEXT)), (g[11], TEXT), (g[12], MUTED)]
    m = re.match(r"^(\d+ tickets in \d+s \| )(\{.*\})$", text)
    if m:
        out, rest = [(m[1], TEXT)], m[2]
        for part in re.split(r"(\w+': \d+)", rest):
            k = re.match(r"(\w+)': \d+", part)
            out.append((part, ACTION.get(k[1], TEXT) if k else MUTED))
        return out
    m = re.match(r"^(LLM calls:.*?)(est\. cost \$[\d.]+)$", text)
    if m:
        return [(m[1], MUTED), (m[2], VIOLET_L)]
    if text.startswith("Wrote ") or text.startswith("[kb]"):
        return [(text, MUTED)]
    return [(text, TEXT)]


# ---------------------------------------------------------------- timeline
# Each event: (time, kind, payload). Kinds: type (command prefix length), line, wait, clear, cmd2, pytest...
def compress(gap):
    """Real gaps are seconds-to-minutes of LLM latency; squash them but keep their relative size."""
    if gap < 0.5:
        return 0.07
    return 0.4 + 0.4 * math.sqrt(gap)


CMD1 = cap["command"]
CMD2 = "python -m pytest -q"
TYPE_DT = 0.028

segments = []   # (t_start, t_end, state_fn_data)
timeline = []   # list of dicts describing state changes with absolute compressed time
t = 0.4
timeline.append(dict(t=t, op="scene", n=1))
t += 0.3
for i, _ in enumerate(CMD1):
    t += TYPE_DT
    timeline.append(dict(t=t, op="type", n=i + 1))
t += 0.45
timeline.append(dict(t=t, op="enter"))
prev = None
for ln in cap["lines"]:
    if prev is not None:
        g = ln["t"] - prev["t"]
        dt = compress(g)
        if g >= 0.5:
            m = re.search(r"phase (\d)/6", prev["text"])
            label = {"1": "guarding", "2": "retrieving", "3": "classifying", "4": "checking policy",
                     "5": "drafting"}.get(m[1] if m else "", "working") + "\u2026"
            timeline.append(dict(t=t + 0.05, op="spin", label=label, until=t + dt))
        t += dt
    else:
        t += 0.5
    timeline.append(dict(t=t, op="line", text=ln["text"]))
    prev = ln
t += 0.3
timeline.append(dict(t=t, op="spin_off"))
SCENE1_END = t
t += 3.0                       # hold the summary
timeline.append(dict(t=t, op="scene", n=2))
t += 0.4
for i, _ in enumerate(CMD2):
    t += 0.045
    timeline.append(dict(t=t, op="type2", n=i + 1))
t += 0.4
timeline.append(dict(t=t, op="enter2"))
pt = cap["pytest"]
dots_total = sum(l.count(".") for l in pt[:-1])
shown = 0
t += 0.5
for k, l in enumerate(pt[:-1]):
    nd = l.count(".")
    for j in range(1, nd + 1):
        if j % 6 == 0 or j == nd:
            t += 0.07
            timeline.append(dict(t=t, op="dots", row=k, n=j))
    t += 0.1
timeline.append(dict(t=t + 0.3, op="result", text=pt[-1]))
t += 0.3
END = t + 3.0                  # final hold, then the GIF loops
TOTAL = END


def state_at(now):
    """Replay the timeline up to `now` and return the terminal state."""
    s = dict(scene=0, typed=0, entered=False, lines=[], spin=None, typed2=0, entered2=False, dots={}, result=None)
    for e in timeline:
        if e["t"] > now:
            break
        op = e["op"]
        if op == "scene":
            s["scene"] = e["n"]
        elif op == "type":
            s["typed"] = e["n"]
        elif op == "enter":
            s["entered"] = True
        elif op == "line":
            s["lines"].append(e["text"])
        elif op == "spin":
            s["spin"] = (e["label"], e["t"], e["until"])
        elif op == "spin_off":
            s["spin"] = None
        elif op == "type2":
            s["typed2"] = e["n"]
        elif op == "enter2":
            s["entered2"] = True
        elif op == "dots":
            s["dots"][e["row"]] = e["n"]
        elif op == "result":
            s["result"] = e["text"]
    if s["spin"] and not (s["spin"][1] <= now < s["spin"][2]):
        s["spin"] = None
    return s


# ---------------------------------------------------------------- drawing
def chrome(d):
    d.rounded_rectangle((12, 12, W - 13, H - 13), 10, fill=BG, outline=BORDER, width=1)
    d.rounded_rectangle((12, 12, W - 13, 48), 10, fill=PANEL, outline=BORDER, width=1)
    d.rectangle((13, 36, W - 14, 48), fill=PANEL)
    d.line((13, 48, W - 14, 48), fill=BORDER)
    for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        d.ellipse((30 + i * 22, 24, 42 + i * 22, 36), fill=c)
    title = "northwind-triage"
    d.text((W / 2 - font.getlength(title) / 2, 22), title, font=font, fill=MUTED)


def put(d, row, parts):
    x, y = X0, Y0 + row * LH
    for txt, col in parts:
        d.text((x, y), txt, font=font, fill=col)
        x += CW * len(txt)


def prompt_parts(cmd_text):
    # command: "python" teal, rest text
    return [("$ ", VIOLET_L), (cmd_text, TEXT)]


def cursor(d, row, col, on):
    if on:
        x = X0 + CW * col
        y = Y0 + row * LH
        d.rectangle((x, y + 2, x + CW - 1, y + LH - 3), fill=TEXT)


def spinner(d, row, label, now):
    cx, cy = X0 + 5, Y0 + row * LH + 10
    ang = (now * 420) % 360
    d.arc((cx - 6, cy - 6, cx + 6, cy + 6), ang, ang + 270, fill=VIOLET_L, width=2)
    d.text((X0 + 20, Y0 + row * LH), label, font=font, fill=MUTED)


def render(now):
    s = state_at(now)
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    chrome(d)
    blink = int(now * 2.2) % 2 == 0
    if s["scene"] <= 1:
        rows = [prompt_parts(CMD1[: s["typed"]])]
        if s["entered"]:
            rows += [style(l) for l in s["lines"]]
        cur_row, cur_col = 0, 2 + s["typed"]
        # keep room for the spinner row and cursor
        extra = 1 if s["spin"] else 0
        view = rows[-(ROWS - extra):] if len(rows) > ROWS - extra else rows
        for r, parts in enumerate(view):
            put(d, r, parts)
        if s["spin"]:
            spinner(d, len(view), s["spin"][0], now)
        if not s["entered"] and s["scene"] == 1:
            cursor(d, 0, cur_col, blink)
    else:
        put(d, 0, prompt_parts(CMD2[: s["typed2"]]))
        if not s["entered2"]:
            cursor(d, 0, 2 + s["typed2"], blink)
        else:
            for k, l in enumerate(cap["pytest"][:-1]):
                n = s["dots"].get(k, 0)
                if n:
                    put(d, 1 + k, [("." * n, GREEN)])
                    mk = re.search(r"\[\s*\d+%\]$", l)
                    if mk and n == l.count("."):
                        put(d, 1 + k, [(" " * mk.start(), TEXT), (mk[0], MUTED)])
                        put(d, 1 + k, [("." * n, GREEN)])
            if s["result"]:
                m = re.match(r"(\d+ passed)(.*)", s["result"])
                put(d, 1 + len(cap["pytest"]) - 1 + 1, [(m[1], GREEN), (m[2], MUTED)] if m else [(s["result"], TEXT)])
                put(d, 5, [("offline: the LLM is faked in the test suite, so this costs nothing", MUTED)])
    return img


# ---------------------------------------------------------------- encode
def main():
    OUT.mkdir(parents=True, exist_ok=True)
    n = int(TOTAL * FPS)
    frames, durs = [], []
    last_bytes = None
    poster = None
    for i in range(n):
        now = i / FPS
        img = render(now)
        if now >= SCENE1_END + 2.9 and poster is None and state_at(now)["scene"] == 1:
            poster = img.copy()          # summary table + cost line, fully visible
        b = img.tobytes()
        if b == last_bytes:
            durs[-1] += 1000 // FPS
        else:
            frames.append(img)
            durs.append(1000 // FPS)
            last_bytes = b
    # shared global palette keeps the GIF small and colours stable
    base = frames[len(frames) // 2].quantize(colors=64, method=Image.Quantize.MEDIANCUT)
    pal = []
    for f in frames:
        pal.append(f.quantize(palette=base, dither=Image.Dither.NONE))
    pal[0].save(OUT / "demo.gif", save_all=True, append_images=pal[1:], duration=durs, loop=0, optimize=True, disposal=1)
    final = render(TOTAL - 0.05)
    (poster or final).save(OUT / "demo-poster.png", optimize=True)
    try:
        frames[0].save(OUT / "demo.webp", save_all=True, append_images=frames[1:], duration=durs, loop=0,
                       lossless=False, quality=80, method=6)
        if (OUT / "demo.webp").stat().st_size >= (OUT / "demo.gif").stat().st_size:
            (OUT / "demo.webp").unlink()
    except Exception as e:  # webp support is optional
        print("webp skipped:", e)
    print(f"{len(frames)} unique frames, {TOTAL:.1f}s total")
    for p in sorted(OUT.glob("demo*")):
        print(p.name, p.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
