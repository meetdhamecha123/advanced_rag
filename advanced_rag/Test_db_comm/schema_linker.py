"""
schema_linker.py
================
RAG-based schema linking. For databases with many tables, sending the entire schema to the
LLM is expensive and noisy. We embed a short description of each table in a vector store
(ChromaDB) and, per question, retrieve only the top-K most relevant tables.

Design notes:
  * Embeddings use ChromaDB's built-in default model (all-MiniLM-L6-v2). The model downloads
    on first use; if that fails (offline) or chromadb isn't importable, we fall back to a
    dependency-free lexical scorer so schema linking ALWAYS works.
  * The index is in-memory (EphemeralClient) and rebuilt per connection - cheap, and avoids
    stale state when a schema changes.
"""
from __future__ import annotations

import re
import logging

logger = logging.getLogger("nl2sql.schema_linker")

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")


def _tokens(s: str) -> list[str]:
    return [w.lower() for w in _TOKEN_RE.findall(s or "")]


def table_document(t: dict) -> str:
    """A compact natural-language description of a table, used as the embedding text."""
    cols = t.get("columns", [])
    col_bits = []
    for c in cols:
        extra = []
        if c.get("primary_key"):
            extra.append("PK")
        if c.get("foreign_key"):
            extra.append(f"FK->{c['foreign_key'].get('ref_table')}")
        suffix = f" [{', '.join(extra)}]" if extra else ""
        col_bits.append(f"{c['name']} ({c.get('type', '')}){suffix}")
    parts = [f"Table {t['name']}."]
    if col_bits:
        parts.append("Columns: " + ", ".join(col_bits) + ".")
    fks = t.get("foreign_keys", [])
    if fks:
        fk_bits = [f"{', '.join(fk.get('columns', []))} -> {fk.get('ref_table')}" for fk in fks]
        parts.append("Foreign keys: " + "; ".join(fk_bits) + ".")
    return " ".join(parts)


class SchemaLinker:
    """Indexes table descriptions and retrieves the top-K relevant tables for a question."""

    def __init__(self, collection_name: str):
        self.collection_name = collection_name
        self.tables: list[dict] = []
        self.docs: dict[str, str] = {}
        self._collection = None
        self.mode = "lexical"  # 'chroma' once embeddings are live

    def build(self, tables: list[dict]) -> None:
        self.tables = tables or []
        self.docs = {t["name"]: table_document(t) for t in self.tables}
        try:
            import chromadb
            try:
                client = chromadb.EphemeralClient()
            except Exception:
                client = chromadb.Client()
            self._collection = client.get_or_create_collection(name=self.collection_name)
            ids = list(self.docs.keys())
            if ids:
                # add() computes embeddings (downloads the model on first run).
                self._collection.add(ids=ids, documents=[self.docs[n] for n in ids])
            self.mode = "chroma"
        except Exception as exc:  # offline / chromadb missing / model download blocked
            logger.warning("Schema linking falling back to lexical (chroma unavailable): %s", exc)
            self._collection = None
            self.mode = "lexical"

    def retrieve(self, question: str, k: int = 5) -> list[str]:
        names = [t["name"] for t in self.tables]
        if len(names) <= k:
            return names
        if self.mode == "chroma" and self._collection is not None:
            try:
                res = self._collection.query(query_texts=[question], n_results=k)
                ids = (res.get("ids") or [[]])[0]
                if ids:
                    return list(ids)
            except Exception as exc:
                logger.warning("Chroma query failed, using lexical: %s", exc)
        return self._lexical(question, k)

    def _lexical(self, question: str, k: int) -> list[str]:
        """Token-overlap fallback: score each table by shared words with the question."""
        qtokens = set(_tokens(question))
        scored = []
        for name, doc in self.docs.items():
            overlap = len(qtokens & set(_tokens(doc)))
            if name.lower() in qtokens:   # explicit table mention is a strong signal
                overlap += 5
            scored.append((overlap, name))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [n for _, n in scored[:k]]
