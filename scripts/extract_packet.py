"""Rebuild the take-home packet files (tickets, kb/, taxonomy, labels) from the .docx.

The assignment .docx embeds the packet as appendices. Only the .docx was provided, so this
script regenerates the machine-readable files from it. Run once:

    python scripts/extract_packet.py "CertifyOS - AI Support Automation Take-Home.docx"
"""
from __future__ import annotations

import csv
import json
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
ROOT = Path(__file__).resolve().parent.parent


def _text(el) -> str:
    parts = []
    for node in el.iter():
        if node.tag == W + "t":
            parts.append(node.text or "")
        elif node.tag in (W + "br",):
            parts.append("\n")
    return "".join(parts)


def read_blocks(docx: Path) -> list[tuple]:
    """Return a flat list of ('p', style, is_list, text) and ('table', rows) blocks."""
    root = ET.fromstring(zipfile.ZipFile(docx).read("word/document.xml"))
    blocks: list[tuple] = []
    for el in root.find(W + "body"):
        if el.tag == W + "p":
            st = el.find(f"{W}pPr/{W}pStyle")
            style = st.get(W + "val") if st is not None else ""
            is_list = el.find(f"{W}pPr/{W}numPr") is not None
            blocks.append(("p", style, is_list, _text(el)))
        elif el.tag == W + "tbl":
            rows = []
            for tr in el.iter(W + "tr"):
                rows.append([_text(tc).strip() for tc in tr.iter(W + "tc")])
            blocks.append(("table", rows))
    return blocks


def section(blocks, start_title: str, end_title: str | None):
    s = next(i for i, b in enumerate(blocks) if b[0] == "p" and b[1] == "Heading1" and b[3].startswith(start_title))
    e = len(blocks)
    if end_title:
        e = next(i for i, b in enumerate(blocks) if b[0] == "p" and b[1] == "Heading1" and b[3].startswith(end_title))
    return blocks[s + 1 : e]


def md_table(rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * len(rows[0])]
    out += ["| " + " | ".join(c.replace("|", "\\|") for c in r) + " |" for r in rows[1:]]
    return "\n".join(out)


def blocks_to_md(blocks, heading_offset: int) -> str:
    lines: list[str] = []
    for b in blocks:
        if b[0] == "table":
            lines += ["", md_table(b[1]), ""]
            continue
        _, style, is_list, text = b
        text = text.strip()
        if not text:
            continue
        m = re.match(r"Heading(\d)", style)
        if m:
            level = max(1, int(m.group(1)) - heading_offset)
            lines += ["", "#" * level + " " + text, ""]
        elif is_list:
            lines.append("- " + text)
        else:
            # Inline " - item" lists that were flattened into one paragraph.
            if " - " in text and text.count(" - ") >= 2 and ":" in text:
                head, *items = re.split(r"\s+-\s+", text)
                lines += ["", head] + ["- " + i for i in items] + [""]
            elif re.search(r"\s\d\.\s", text):
                head, *items = re.split(r"\s(?=\d\.\s)", text)
                lines += ["", head] + [i for i in items] + [""]
            else:
                lines += ["", text, ""]
    md = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", md).strip() + "\n"


def extract_kb(blocks):
    kb = section(blocks, "Appendix B", "Appendix C")
    articles: list[tuple[str, list]] = []
    current = None
    for b in kb:
        if b[0] == "p" and b[1] == "Heading2":
            current = {"title": b[3].strip(), "file": None, "blocks": []}
            articles.append(current)
        elif current is not None:
            if b[0] == "p" and b[3].strip().startswith("File: kb/"):
                current["file"] = b[3].strip()[len("File: ") :]
            else:
                current["blocks"].append(b)
    out_dir = ROOT / "kb"
    out_dir.mkdir(exist_ok=True)
    for a in articles:
        md = f"# {a['title']}\n\n" + blocks_to_md(a["blocks"], heading_offset=1)
        (ROOT / a["file"]).write_text(md, encoding="utf-8")
    return [a["file"] for a in articles]


def extract_taxonomy(blocks):
    tax = section(blocks, "Appendix A", "Appendix B")
    md = "# Taxonomy\n\n" + blocks_to_md(tax, heading_offset=0)
    (ROOT / "data" / "taxonomy.md").write_text(md, encoding="utf-8")


META = re.compile(r"Channel:\s*(?P<channel>\S+)\s*·\s*Customer:\s*(?P<org>.+?)\s*·\s*Requester:\s*(?P<req>.+?)\s*·\s*Created:\s*(?P<ts>\S+)")


def extract_tickets(blocks):
    sec = section(blocks, "Appendix C", "Appendix D")
    tickets, cur = [], None
    for b in sec:
        if b[0] != "p":
            continue
        _, style, _, text = b
        m = re.match(r"^(T-\d+):\s*(.*)$", text.strip())
        if style.startswith("Heading") and m:
            cur = {"ticket_id": m.group(1), "subject": m.group(2).strip(), "body_parts": []}
            tickets.append(cur)
            continue
        if cur is None:
            continue
        mm = META.search(text)
        if mm and "channel" not in cur:
            cur.update(channel=mm["channel"], customer_org=mm["org"], requester=mm["req"], created_at=mm["ts"])
        else:
            cur["body_parts"].append(text.strip())
    rows = []
    for t in tickets:
        body = "\n\n".join(p for p in t.pop("body_parts") if p)
        rows.append({k: t[k] for k in ("ticket_id", "created_at", "channel", "customer_org", "requester", "subject")} | {"body": body})
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "tickets.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    with open(ROOT / "data" / "tickets.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return rows


def extract_labels(blocks):
    sec = section(blocks, "Appendix D", None)
    table = next(b for b in sec if b[0] == "table")
    with open(ROOT / "data" / "labeled_sample.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(table[1])
    return len(table[1]) - 1


def main():
    docx = Path(sys.argv[1]) if len(sys.argv) > 1 else next(ROOT.glob("*.docx"))
    blocks = read_blocks(docx)
    (ROOT / "data").mkdir(exist_ok=True)
    files = extract_kb(blocks)
    extract_taxonomy(blocks)
    rows = extract_tickets(blocks)
    n = extract_labels(blocks)
    print(f"kb articles: {len(files)}, tickets: {len(rows)}, labels: {n}")


if __name__ == "__main__":
    main()
