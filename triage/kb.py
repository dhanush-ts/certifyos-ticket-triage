"""Knowledge base: split the kb/*.md articles into sections and search them.

Search uses Gemini embeddings (multilingual, so a Spanish ticket still finds English
articles). If embeddings are unavailable we fall back to simple keyword overlap,
so the pipeline never stops just because retrieval degraded.
"""
import hashlib
import json
import re

import numpy as np

from . import config, llm


def load_chunks(kb_dir=config.KB_DIR):
    """One chunk per '## ' section (sub-sections stay inside their section).

    chunk_id looks like '02-invoicing#recurring-invoices'.
    """
    chunks = []
    for path in sorted(kb_dir.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title = text.splitlines()[0].lstrip("# ").strip()
        parts = re.split(r"^## ", text, flags=re.M)
        intro = parts[0].split("\n", 1)[1].strip() if "\n" in parts[0] else ""
        if intro:
            chunks.append({"chunk_id": f"{path.stem}#intro", "title": title, "text": f"{title}\n{intro}"})
        for part in parts[1:]:
            heading, _, body = part.partition("\n")
            slug = re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")
            chunks.append({
                "chunk_id": f"{path.stem}#{slug}",
                "title": f"{title} > {heading.strip()}",
                "text": f"{title} > {heading.strip()}\n{body.strip()}",
            })
    return chunks


def _words(text):
    return set(re.findall(r"[a-z0-9]{3,}", text.lower()))


class KnowledgeBase:
    def __init__(self, kb_dir=config.KB_DIR):
        self.chunks = load_chunks(kb_dir)
        self.by_id = {c["chunk_id"]: c for c in self.chunks}
        self.vectors = None
        self.degraded = False
        try:
            self.vectors = self._chunk_vectors()
        except Exception as e:  # no key / network / quota: keyword search still works
            print(f"[kb] embeddings unavailable, using keyword search ({str(e)[:80]})")
            self.degraded = True

    def _chunk_vectors(self):
        texts = [c["text"] for c in self.chunks]
        digest = hashlib.sha256(json.dumps([config.EMBED_MODEL, texts]).encode()).hexdigest()[:16]
        path = config.CACHE_DIR / f"kb_vectors_{digest}.npy"
        if path.exists():
            return np.load(path)
        vecs = _normalize(np.array(llm.embed(texts, "RETRIEVAL_DOCUMENT")))
        path.parent.mkdir(parents=True, exist_ok=True)
        np.save(path, vecs)
        return vecs

    def embed_queries(self, queries):
        """Embed many queries in one batch. Returns None if embeddings are unavailable."""
        if self.vectors is None:
            return None
        try:
            return _normalize(np.array(llm.embed(queries, "RETRIEVAL_QUERY")))
        except Exception as e:
            print(f"[kb] query embedding failed, using keyword search ({str(e)[:80]})")
            self.degraded = True
            return None

    def search(self, query, query_vec=None, k=config.TOP_K):
        """Return the top-k chunks as dicts with a 'sim' score in [0, 1]."""
        if query_vec is not None:
            sims = self.vectors @ query_vec
        else:
            q = _words(query)
            sims = np.array([len(q & _words(c["text"])) / (len(q) or 1) for c in self.chunks])
        top = np.argsort(-sims)[:k]
        return [{**self.chunks[i], "sim": round(float(sims[i]), 3)} for i in top]


def _normalize(m):
    return m / np.linalg.norm(m, axis=1, keepdims=True)
