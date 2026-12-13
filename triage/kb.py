"""Knowledge base: split the kb/*.md articles into sections and search them.

Search uses Gemini embeddings (multilingual, so a Spanish ticket still finds English
articles). If embeddings are unavailable we fall back to simple keyword overlap,
so the pipeline never stops just because retrieval degraded.

Embeddings are cached per text (see embed_cached): only new or edited KB sections are ever re-embedded.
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
        # prune=True: vectors of deleted/edited sections are dropped from the store.
        return _normalize(np.array(embed_cached([c["text"] for c in self.chunks], "RETRIEVAL_DOCUMENT",
                                                prune=True, label="KB sections")))

    def embed_queries(self, queries):
        """Embed many queries in one batch. Returns None if embeddings are unavailable."""
        if self.vectors is None:
            return None
        try:
            return _normalize(np.array(embed_cached(queries, "RETRIEVAL_QUERY")))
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


def embed_cached(texts, task_type, prune=False, label=""):
    """Embed only texts we have never embedded before; reuse stored vectors for the rest.

    Vectors are stored per text, keyed by the sha256 of the text, in one JSON file per
    (model, dimensions, task). So adding a KB file embeds only its sections, editing a section
    re-embeds only that section, and an unchanged KB costs zero API calls.
    prune=True drops stored vectors that are no longer in `texts` (deleted or edited sections).
    """
    path = config.CACHE_DIR / "embeddings" / f"{config.EMBED_MODEL}-{config.EMBED_DIM}-{task_type}.json"
    store = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    keys = [hashlib.sha256(t.encode("utf-8")).hexdigest() for t in texts]
    missing = list(dict.fromkeys(k for k in keys if k not in store))  # unique, in order
    if missing:
        text_of = dict(zip(keys, texts))
        store.update(zip(missing, llm.embed([text_of[k] for k in missing], task_type)))
    removed = len(set(store) - set(keys)) if prune else 0  # sections that were deleted or edited away
    if removed:
        store = {k: store[k] for k in keys}
    if label:
        print(f"[kb] {label}: {len(set(keys)) - len(missing)} unchanged (reused), "
              f"{len(missing)} new/changed (embedded), {removed} removed")
    if missing or removed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(store), encoding="utf-8")
    return [store[k] for k in keys]


def _normalize(m):
    return m / np.linalg.norm(m, axis=1, keepdims=True)
