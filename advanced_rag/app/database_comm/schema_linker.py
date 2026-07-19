"""
schema_linker.py — RAG-based schema linking (F1).

For databases with many tables, sending the entire schema to the LLM is expensive and
noisy (it blows the token budget and tanks accuracy). We embed a short description of each
table in a vector store (ChromaDB) and, per question, retrieve only the top-K most relevant
tables.

Ported from ``Test_db_comm/schema_linker.py`` and adapted to the target:
  * Target tables carry the target column shape — ``name`` / ``data_type`` /
    ``is_primary_key`` / ``foreign_key`` (a ``"ref_table.ref_col"`` string), not the
    reference's nested dicts.
  * Multi-connection aware: tables are indexed by a unique ``"<schema_idx>::<table>"`` key
    so identically-named tables across federated databases don't collide.
  * ChromaDB with a dependency-free **lexical fallback** so schema linking ALWAYS works —
    offline, or when chromadb / its embedding model is unavailable.
  * The index is in-memory and cheap to rebuild when a schema changes.
"""
from __future__ import annotations

import re
from loguru import logger

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")


def _tokens(s: str) -> list[str]:
    return [w.lower() for w in _TOKEN_RE.findall(s or "")]


def table_document(t: dict) -> str:
    """A compact natural-language description of a table, used as the embedding text.

    Accepts the target's table dict (from ``analyze_schema``):
      {"name": str, "columns": [{"name", "data_type", "is_primary_key", "foreign_key"}]}
    """
    cols = t.get("columns", [])
    col_bits = []
    for c in cols:
        extra = []
        if c.get("is_primary_key"):
            extra.append("PK")
        fk = c.get("foreign_key")
        if fk:
            extra.append(f"FK->{str(fk).split('.')[0]}")
        suffix = f" [{', '.join(extra)}]" if extra else ""
        col_bits.append(f"{c.get('name')} ({c.get('data_type', '')}){suffix}")
    parts = [f"Table {t.get('name')}."]
    if col_bits:
        parts.append("Columns: " + ", ".join(col_bits) + ".")
    return " ".join(parts)


class SchemaLinker:
    """Indexes table descriptions and retrieves the top-K relevant tables for a question."""

    def __init__(self, collection_name: str):
        self.collection_name = collection_name
        self.keys: list[str] = []
        self.docs: dict[str, str] = {}
        self._collection = None
        self.mode = "lexical"  # 'chroma' once embeddings are live

    def build(self, items: list[tuple[str, dict]]) -> None:
        """Build the index over ``items`` — a list of ``(unique_key, table_dict)``."""
        self.keys = [k for k, _ in items]
        self.docs = {k: table_document(t) for k, t in items}
        # Default: skip Chroma entirely and use the lexical fallback. Chroma's DEFAULT
        # embedder downloads a separate ~79 MB ONNX all-MiniLM model from S3 and
        # re-triggers on every build() — a network storm on slow links. Opt in via
        # SCHEMA_LINKER_USE_CHROMA=true (then it reuses the cached ST model below).
        from app.config.settings import get_settings
        settings = get_settings()
        if not settings.schema_linker_use_chroma:
            self._collection = None
            self.mode = "lexical"
            return
        try:
            import chromadb
            from chromadb.utils import embedding_functions
            # Reuse the SAME sentence-transformers model the RAG pipeline already caches
            # (HF_HOME) — NOT Chroma's default ONNX embedder — so no extra 79 MB download.
            ef = embedding_functions.SentenceTransformerEmbeddingFunction(
                model_name=settings.embedding_model,
            )
            try:
                client = chromadb.EphemeralClient()
            except Exception:
                client = chromadb.Client()
            self._collection = client.get_or_create_collection(
                name=self.collection_name, embedding_function=ef,
            )
            ids = list(self.docs.keys())
            if ids:
                # add() computes embeddings locally with the cached ST model (no download).
                self._collection.add(ids=ids, documents=[self.docs[i] for i in ids])
            self.mode = "chroma"
        except Exception as exc:  # offline / chromadb missing / model download blocked
            logger.warning(f"Schema linking falling back to lexical (chroma unavailable): {exc}")
            self._collection = None
            self.mode = "lexical"

    def retrieve(self, question: str, k: int = 5) -> list[str]:
        """Return up to ``k`` table keys most relevant to ``question``."""
        if len(self.keys) <= k:
            return list(self.keys)
        if self.mode == "chroma" and self._collection is not None:
            try:
                res = self._collection.query(query_texts=[question], n_results=k)
                ids = (res.get("ids") or [[]])[0]
                if ids:
                    return list(ids)
            except Exception as exc:
                logger.warning(f"Chroma query failed, using lexical: {exc}")
        return self._lexical(question, k)

    def _lexical(self, question: str, k: int) -> list[str]:
        """Token-overlap fallback: score each table by shared words with the question."""
        qtokens = set(_tokens(question))
        scored = []
        for key, doc in self.docs.items():
            overlap = len(qtokens & set(_tokens(doc)))
            # An explicit table-name mention is a strong signal.
            table_name = key.split("::")[-1].lower()
            if table_name in qtokens:
                overlap += 5
            scored.append((overlap, key))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [key for _, key in scored[:k]]
