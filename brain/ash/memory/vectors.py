"""Search indexes over records.

Two implementations:
- ChromaIndex: semantic search. Stores ids and embeddings only, never the text, so the
  plaintext stays inside the encrypted SQLite store.
- KeywordIndex: no extra dependencies. Scores records by word overlap at query time.
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter
from pathlib import Path
from typing import Callable, Iterable, Protocol

log = logging.getLogger(__name__)

_WORD = re.compile(r"[a-z0-9']+")
_STOP = {
    "the", "a", "an", "and", "or", "to", "of", "in", "on", "at", "for", "is", "was", "it",
    "that", "this", "with", "about", "what", "did", "do", "does", "i", "me", "my", "you",
    "he", "she", "they", "we", "be", "by", "from", "as", "are", "has", "have", "had",
}


def tokens(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if w not in _STOP]


def keyword_score(query: str, text: str) -> float:
    q = Counter(tokens(query))
    if not q:
        return 0.0
    t = Counter(tokens(text))
    if not t:
        return 0.0
    overlap = sum(min(q[w], t[w]) for w in q)
    # prefix matches catch plurals and simple inflections ("deadline" ~ "deadlines")
    for w in q:
        if w not in t and len(w) > 3 and any(x.startswith(w) or w.startswith(x) for x in t if len(x) > 3):
            overlap += 0.5
    return overlap / math.sqrt(len(t) + 1)


class Index(Protocol):
    def upsert(self, rid: str, text: str) -> None: ...
    def remove(self, rid: str) -> None: ...
    def query(self, text: str, k: int, candidates: Callable[[], Iterable[tuple[str, str]]]) -> list[tuple[str, float]]: ...


class KeywordIndex:
    def upsert(self, rid: str, text: str) -> None:  # nothing stored
        pass

    def remove(self, rid: str) -> None:
        pass

    def query(self, text, k, candidates):
        scored = [(rid, keyword_score(text, body)) for rid, body in candidates()]
        scored = [s for s in scored if s[1] > 0]
        scored.sort(key=lambda s: s[1], reverse=True)
        return scored[:k]


class ChromaIndex:
    def __init__(self, path: Path):
        import chromadb  # type: ignore
        from chromadb.utils import embedding_functions  # type: ignore

        self._client = chromadb.PersistentClient(path=str(path))
        self._embed = embedding_functions.DefaultEmbeddingFunction()
        self._col = self._client.get_or_create_collection("records", metadata={"hnsw:space": "cosine"})

    def upsert(self, rid: str, text: str) -> None:
        emb = self._embed([text])
        self._col.upsert(ids=[rid], embeddings=emb)

    def remove(self, rid: str) -> None:
        try:
            self._col.delete(ids=[rid])
        except Exception:  # missing ids are fine
            pass

    def query(self, text, k, candidates):
        if self._col.count() == 0:
            return []
        res = self._col.query(query_embeddings=self._embed([text]), n_results=min(k, self._col.count()))
        ids = res.get("ids", [[]])[0]
        dists = res.get("distances", [[]])[0]
        return [(rid, 1.0 - d) for rid, d in zip(ids, dists)]


def make_index(backend: str, data_dir: Path) -> Index:
    if backend in ("auto", "chroma"):
        try:
            return ChromaIndex(data_dir / "chroma")
        except ImportError:
            if backend == "chroma":
                raise
            log.info("chromadb not installed; using keyword search")
    return KeywordIndex()
