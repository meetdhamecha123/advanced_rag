"""
Router Agent — classifies queries to pick a retrieval strategy.

Two-tier design:
  1. FAST PATH — keyword set-intersection. Zero cost (~0ms), catches the common,
     explicitly-worded queries.
  2. FALLBACK — when no keyword matches, classify by embedding similarity against
     a few canonical exemplars per query type. This catches paraphrases,
     misspellings, and non-English queries that the keyword path misses, instead
     of blindly defaulting everything to "factual". Reuses the dense Embedder
     (already loaded for retrieval) and degrades gracefully to the old default
     if embedding is unavailable.
"""

from loguru import logger

from app.agents.base_agent import BaseAgent, AgentRole
from app.agents.agent_context import AgentContext


# Keyword patterns for the fast path
_ANALYTICAL_KEYWORDS = {
    "compare", "contrast", "analyze", "evaluate", "assess", "difference",
    "differences", "pros and cons", "advantages", "disadvantages", "trade-off",
    "versus", "vs", "better", "worse", "impact", "effect", "why",
}

_MULTI_HOP_KEYWORDS = {
    "relationship", "connection", "relate", "linked", "cause", "consequence",
    "how does", "what happens when", "chain", "sequence", "lead to",
}

_SUMMARY_KEYWORDS = {
    "summarize", "summary", "overview", "brief", "outline", "main points",
    "key points", "tldr", "gist", "recap", "highlights", "about this document",
    "about this", "information about", "tell me about",
}

# Strategy per query type
_STRATEGY = {
    "analytical": "hybrid",
    "multi_hop": "hybrid",
    "summary": "hybrid",
    "factual": "dense",
}

# Canonical exemplars per type — used only for the embedding fallback.
_EXEMPLARS: dict[str, list[str]] = {
    "analytical": [
        "Compare the two approaches and weigh their pros and cons.",
        "Why did the results differ between the two methods?",
        "Evaluate the impact of this decision on revenue.",
    ],
    "multi_hop": [
        "How does the supplier delay relate to the final shipment date?",
        "What is the connection between these two events?",
        "Trace the chain of causes that led to the outage.",
    ],
    "summary": [
        "Give me an overview of this document.",
        "Summarize the main points of the report.",
        "What is this file about?",
    ],
    "factual": [
        "What was the total revenue in Q1?",
        "When was the contract signed?",
        "Who is the project owner?",
    ],
}

# Minimum cosine similarity (normalized embeddings) to trust the fallback.
_SIM_THRESHOLD = 0.45


class RouterAgent(BaseAgent):
    """Classifies queries via keywords, falling back to embedding similarity."""

    role = AgentRole.ROUTER
    name = "Router Agent"
    icon = "🔍"

    # Cached exemplar vectors: {query_type: [vector, ...]}. Built once, lazily.
    _exemplar_vectors: dict[str, list[list[float]]] | None = None

    async def execute(self, context: AgentContext) -> None:
        """Classify the query type and choose a search strategy."""
        query = context.query.lower().strip()
        words = set(query.split())

        # ── Fast path: keyword overlap ────────────────────────────────────
        if words & _ANALYTICAL_KEYWORDS:
            query_type = "analytical"
            matched = "keyword"
        elif words & _MULTI_HOP_KEYWORDS:
            query_type = "multi_hop"
            matched = "keyword"
        elif words & _SUMMARY_KEYWORDS:
            query_type = "summary"
            matched = "keyword"
        else:
            # ── Fallback: embedding similarity ────────────────────────────
            query_type = self._classify_by_embedding(context.query)
            matched = "embedding" if query_type != "factual" else "default"

        context.query_type = query_type
        context.search_strategy = _STRATEGY.get(query_type, "dense")
        context.needs_decomposition = False

        logger.debug(
            f"Router: {context.query_type}/{context.search_strategy} ({matched})"
        )

    def _classify_by_embedding(self, query: str) -> str:
        """Return the best-matching query type by cosine similarity, or 'factual'."""
        try:
            from app.vectorstore.embedder import Embedder

            embedder = Embedder()
            self._ensure_exemplar_vectors(embedder)

            q_vec = embedder.embed_query(query)
            if not q_vec:
                return "factual"

            best_type, best_sim = "factual", 0.0
            for qtype, vectors in (self._exemplar_vectors or {}).items():
                # Embeddings are normalized → cosine == dot product.
                sim = max(
                    (sum(a * b for a, b in zip(q_vec, v)) for v in vectors),
                    default=0.0,
                )
                if sim > best_sim:
                    best_type, best_sim = qtype, sim

            if best_sim >= _SIM_THRESHOLD:
                logger.debug(f"Router embedding match: {best_type} (sim={best_sim:.2f})")
                return best_type
            return "factual"

        except Exception as e:
            # Never block routing on the optional fallback.
            logger.debug(f"Router embedding fallback unavailable: {e}")
            return "factual"

    @classmethod
    def _ensure_exemplar_vectors(cls, embedder) -> None:
        """Embed the canonical exemplars once and cache them on the class."""
        if cls._exemplar_vectors is not None:
            return
        vectors: dict[str, list[list[float]]] = {}
        for qtype, phrases in _EXEMPLARS.items():
            vectors[qtype] = embedder.embed_texts(phrases)
        cls._exemplar_vectors = vectors
        logger.info("🧭 Router exemplar embeddings cached")

    def _get_summary(self, context: AgentContext) -> str:
        return f"{context.query_type} → {context.search_strategy}"
