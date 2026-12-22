"""RAG + vector memory (ChromaDB).

 * "policies"  collection: the bank's fraud SOPs / playbooks (Markdown, text or PDF). The agent retrieves and cites them.
 * "cases"     collection: every resolved case (confirmed / dismissed + investigator notes). The agent recalls similar
                past cases, which is how investigator feedback changes agent behaviour immediately (vector memory).

Embeddings use a deterministic hashing vectoriser (scikit-learn), so nothing is downloaded and it works offline.
To get stronger semantic retrieval, swap `embed()` for sentence-transformers or Chroma's default embedding model.
If chromadb cannot start, an in-memory store with the same interface is used.
"""
import re
import time
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import HashingVectorizer

from .config import CHROMA_DIR, POLICIES_DIR

_VEC = HashingVectorizer(n_features=768, alternate_sign=False, norm="l2", ngram_range=(1, 2),
                         stop_words="english", lowercase=True)


def embed(texts):
    return _VEC.transform(list(texts)).toarray().astype(np.float32)


try:
    import chromadb
    from chromadb.api.types import EmbeddingFunction

    class HashingEF(EmbeddingFunction):
        def __init__(self):
            pass

        def __call__(self, input):  # noqa: A002 (chroma's signature)
            return [v for v in embed(input)]

        @staticmethod
        def name():
            return "jatayu-hashing-v1"

        def get_config(self):
            return {}

        @staticmethod
        def build_from_config(config):
            return HashingEF()

        def default_space(self):
            return "cosine"

    CHROMA_OK = True
except Exception as _e:  # noqa: BLE001
    print(f"[rag] chromadb unavailable ({_e}); using in-memory vector store")
    CHROMA_OK = False


class VectorStore:
    NAMES = ("policies", "cases")

    def __init__(self):
        self.backend = "memory"
        self._mem = {n: {} for n in self.NAMES}
        self._col = {}
        if CHROMA_OK:
            try:
                self.client = chromadb.PersistentClient(path=str(CHROMA_DIR))
                ef = HashingEF()
                for n in self.NAMES:
                    self._col[n] = self.client.get_or_create_collection(
                        n, embedding_function=ef, metadata={"hnsw:space": "cosine"})
                self.backend = "chromadb"
            except Exception as e:  # noqa: BLE001
                print(f"[rag] chromadb failed to start ({e}); using in-memory vector store")
                self._col = {}

    def upsert(self, coll, ids, docs, metas):
        if self.backend == "chromadb":
            self._col[coll].upsert(ids=ids, documents=docs, metadatas=metas)
        else:
            for i, d, m, v in zip(ids, docs, metas, embed(docs)):
                self._mem[coll][i] = (d, m, v)

    def query(self, coll, text, k=3):
        if not text.strip() or self.count(coll) == 0:
            return []
        if self.backend == "chromadb":
            r = self._col[coll].query(query_texts=[text], n_results=min(k, self.count(coll)))
            return [{"id": i, "text": d, "meta": m, "score": round(1 - float(dist), 3)}
                    for i, d, m, dist in zip(r["ids"][0], r["documents"][0], r["metadatas"][0], r["distances"][0])]
        q = embed([text])[0]
        scored = sorted(((float(np.dot(q, v)), i, d, m) for i, (d, m, v) in self._mem[coll].items()), reverse=True)
        return [{"id": i, "text": d, "meta": m, "score": round(s, 3)} for s, i, d, m in scored[:k]]

    def count(self, coll):
        return self._col[coll].count() if self.backend == "chromadb" else len(self._mem[coll])

    def clear(self, coll):
        if self.backend == "chromadb":
            ids = self._col[coll].get()["ids"]
            if ids:
                self._col[coll].delete(ids=ids)
        else:
            self._mem[coll].clear()


store = VectorStore()


# ------------------------------------------------------------------ policies
def _chunks_from_markdown(text, fallback_title):
    title = fallback_title
    m = re.search(r"^#\s+(.+)$", text, re.M)
    if m:
        title = m.group(1).strip()
    parts = re.split(r"^##\s+", text, flags=re.M)
    out = []
    for i, part in enumerate(parts):
        part = part.strip()
        if not part:
            continue
        if i == 0:  # preamble before the first "##"
            body = re.sub(r"^#\s+.+$", "", part, flags=re.M).strip()
            if len(body) > 40:
                out.append(("Overview", body))
            continue
        head, _, body = part.partition("\n")
        out.append((head.strip(), body.strip() or head.strip()))
    return title, out


def _read_policy(path: Path):
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        pages = [p.extract_text() or "" for p in PdfReader(str(path)).pages]
        text = "\n\n".join(pages)
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        chunks, buf = [], ""
        for p in paras:
            if len(buf) + len(p) > 900 and buf:
                chunks.append(buf)
                buf = p
            else:
                buf = f"{buf}\n\n{p}".strip()
        if buf:
            chunks.append(buf)
        return path.stem.replace("_", " "), [(f"Part {i + 1}", c) for i, c in enumerate(chunks)]
    return _chunks_from_markdown(path.read_text(encoding="utf-8", errors="ignore"), path.stem.replace("_", " "))


def index_policy_file(path: Path):
    title, chunks = _read_policy(path)
    ids = [f"{path.name}#{i}" for i in range(len(chunks))]
    docs = [f"{title} - {h}. {b}" for h, b in chunks]
    metas = [{"title": title, "section": h, "source": path.name} for h, _ in chunks]
    if ids:
        store.upsert("policies", ids, docs, metas)
    return len(ids)


def load_policies():
    n = 0
    if POLICIES_DIR.exists():
        for p in sorted(POLICIES_DIR.iterdir()):
            if p.suffix.lower() in (".md", ".txt", ".pdf"):
                try:
                    n += index_policy_file(p)
                except Exception as e:  # noqa: BLE001
                    print(f"[rag] could not index {p.name}: {e}")
    return n


def search_policies(query, k=3, min_score=0.05):
    hits = store.query("policies", query, k)
    return [{"title": h["meta"].get("title"), "section": h["meta"].get("section"),
             "source": h["meta"].get("source"), "text": h["text"], "score": h["score"]}
            for h in hits if h["score"] >= min_score]


# ------------------------------------------------------------------ case memory
def remember_case(account_id, verdict, reasons, notes="", risk=0.0, case_id=None):
    label = {"confirmed": "CONFIRMED FRAUD", "dismissed": "DISMISSED as false positive"}.get(verdict, verdict)
    doc = f"{label}. Signals: {'; '.join(reasons[:8])}. Investigator notes: {notes or 'none'}"
    cid = case_id or f"{account_id}-{verdict}-{int(time.time() * 1000)}"
    store.upsert("cases", [cid], [doc], [{"account_id": account_id, "verdict": verdict, "risk": float(risk),
                                          "notes": notes or ""}])


def similar_cases(reasons, k=3, exclude_account=None, min_score=0.12):
    hits = store.query("cases", "; ".join(reasons[:8]), k + 2)
    out = [{"account_id": h["meta"].get("account_id"), "verdict": h["meta"].get("verdict"),
            "notes": h["meta"].get("notes"), "text": h["text"], "score": h["score"]}
           for h in hits if h["meta"].get("account_id") != exclude_account and h["score"] >= min_score]
    return out[:k]


def reset_cases():
    store.clear("cases")


def stats():
    return {"backend": store.backend, "policy_chunks": store.count("policies"), "case_memories": store.count("cases")}
