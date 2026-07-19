"""
Few-Shot Memory — stores the best Q&A pairs and injects them as
examples in future prompts to improve answer quality over time.

How it works:
  1. After a query gets a HIGH confidence score (>= 0.85), store the
     Q&A pair as a "successful example" in a JSON file-based store.
  2. When a new query comes in, search past examples for similar queries
     using embedding cosine similarity.
  3. Inject the top 2-3 matching examples into the synthesis prompt
     as few-shot demonstrations.

The system literally learns what "good" looks like and gets better
with every high-quality interaction.

Storage: Simple JSON file (no extra dependencies needed).
"""

import json
import time
import hashlib
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, asdict

import numpy as np
from loguru import logger

from app.config.settings import get_settings, STORAGE_DIR
from app.vectorstore.embedder import Embedder


# ── Storage path ──────────────────────────────────────────────────────────
MEMORY_DIR = STORAGE_DIR / "few_shot_memory"
MEMORY_FILE = MEMORY_DIR / "qa_memory.json"
MAX_MEMORY_SIZE = 500       # Max stored examples
MAX_EXAMPLES_TO_INJECT = 3  # Max examples per prompt
SIMILARITY_THRESHOLD = 0.65  # Min similarity to consider a match


@dataclass
class QAExample:
    """A stored high-quality Q&A pair."""
    id: str
    query: str
    answer: str
    query_type: str
    confidence_score: float
    document_context: str        # Abbreviated chunk info
    embedding: list[float]       # Query embedding for similarity search
    created_at: float
    use_count: int = 0           # How many times this example was used


class FewShotMemory:
    """
    Stores and retrieves successful Q&A pairs as few-shot examples.

    The memory persists across restarts via a JSON file.
    Embeddings are stored alongside examples for fast similarity search.
    """

    def __init__(self):
        self._embedder = Embedder()
        self._examples: list[QAExample] = []
        self._loaded = False

    def _ensure_loaded(self) -> None:
        """Lazy-load from disk on first access."""
        if self._loaded:
            return

        MEMORY_DIR.mkdir(parents=True, exist_ok=True)

        if MEMORY_FILE.exists():
            try:
                data = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
                self._examples = [
                    QAExample(**item) for item in data
                ]
                logger.debug(
                    f"Loaded {len(self._examples)} few-shot examples from disk"
                )
            except Exception as e:
                logger.warning(f"Failed to load few-shot memory: {e}")
                self._examples = []

        self._loaded = True

    def _save(self) -> None:
        """Persist examples to disk."""
        try:
            MEMORY_DIR.mkdir(parents=True, exist_ok=True)
            data = [asdict(ex) for ex in self._examples]
            MEMORY_FILE.write_text(
                json.dumps(data, indent=2),
                encoding="utf-8",
            )
        except Exception as e:
            logger.warning(f"Failed to save few-shot memory: {e}")

    def store_example(
        self,
        query: str,
        answer: str,
        query_type: str,
        confidence_score: float,
        chunk_context: str = "",
    ) -> bool:
        """
        Store a high-quality Q&A pair as a few-shot example.

        Only stores if confidence >= 0.85 (HIGH quality answers).

        Args:
            query: The user's original query.
            answer: The high-quality answer.
            query_type: Router classification.
            confidence_score: Validator confidence score.
            chunk_context: Abbreviated source context.

        Returns:
            True if stored, False if skipped.
        """
        if confidence_score < 0.85:
            return False

        self._ensure_loaded()

        # Check for duplicate queries
        query_hash = hashlib.sha256(query.lower().strip().encode()).hexdigest()[:16]
        for ex in self._examples:
            if ex.id == query_hash:
                # Update existing example if new score is higher
                if confidence_score > ex.confidence_score:
                    ex.answer = answer
                    ex.confidence_score = confidence_score
                    ex.created_at = time.time()
                    self._save()
                return False

        # Generate embedding for similarity search
        embedding = self._embedder.embed_query(query)
        if not embedding:
            return False

        # Truncate answer and context to save space
        truncated_answer = answer[:2000] if len(answer) > 2000 else answer
        truncated_context = chunk_context[:500] if chunk_context else ""

        example = QAExample(
            id=query_hash,
            query=query,
            answer=truncated_answer,
            query_type=query_type,
            confidence_score=confidence_score,
            document_context=truncated_context,
            embedding=embedding,
            created_at=time.time(),
        )

        self._examples.append(example)

        # Enforce max size: remove oldest low-score examples
        if len(self._examples) > MAX_MEMORY_SIZE:
            # Sort by confidence (keep best) then by recency
            self._examples.sort(
                key=lambda e: (e.confidence_score, e.created_at),
                reverse=True,
            )
            self._examples = self._examples[:MAX_MEMORY_SIZE]

        self._save()
        logger.info(
            f"📝 Stored few-shot example: {query[:60]}... "
            f"(confidence={confidence_score:.2f}, total={len(self._examples)})"
        )
        return True

    def find_similar_examples(
        self,
        query: str,
        query_type: Optional[str] = None,
        max_examples: int = MAX_EXAMPLES_TO_INJECT,
    ) -> list[QAExample]:
        """
        Find the most similar past Q&A examples for a new query.

        Args:
            query: The incoming query to find examples for.
            query_type: Optional filter by query type.
            max_examples: Maximum examples to return.

        Returns:
            List of similar QAExamples, sorted by similarity.
        """
        self._ensure_loaded()

        if not self._examples:
            return []

        # Embed the new query
        query_embedding = self._embedder.embed_query(query)
        if not query_embedding:
            return []

        # Compute similarity against all stored examples
        scored: list[tuple[float, QAExample]] = []

        for example in self._examples:
            if not example.embedding:
                continue

            # Optionally filter by query type
            if query_type and example.query_type != query_type:
                # Slight penalty for different query type but still consider
                type_penalty = 0.05
            else:
                type_penalty = 0.0

            similarity = self._cosine_similarity(
                query_embedding, example.embedding
            ) - type_penalty

            if similarity >= SIMILARITY_THRESHOLD:
                scored.append((similarity, example))

        # Sort by similarity (highest first)
        scored.sort(key=lambda x: x[0], reverse=True)

        # Return top N
        results = [ex for _, ex in scored[:max_examples]]

        if results:
            logger.debug(
                f"Found {len(results)} few-shot examples "
                f"(best similarity: {scored[0][0]:.3f})"
            )
            # Track usage
            for ex in results:
                ex.use_count += 1
            self._save()

        return results

    def format_examples_for_prompt(
        self,
        examples: list[QAExample],
    ) -> str:
        """
        Format examples as a few-shot prompt section.

        Args:
            examples: List of QAExamples to format.

        Returns:
            Formatted string to inject into the synthesis prompt.
        """
        if not examples:
            return ""

        parts = [
            "\n\n--- REFERENCE EXAMPLES (from previous high-quality answers) ---\n"
            "Use these as style and quality references:\n"
        ]

        for i, ex in enumerate(examples, 1):
            parts.append(
                f"\nExample {i}:\n"
                f"Q: {ex.query}\n"
                f"A: {ex.answer[:800]}\n"
            )

        parts.append(
            "\n--- END EXAMPLES ---\n"
            "Now answer the current question in the same quality and style:\n"
        )

        return "\n".join(parts)

    def get_stats(self) -> dict:
        """Get memory statistics."""
        self._ensure_loaded()
        if not self._examples:
            return {"total_examples": 0}

        return {
            "total_examples": len(self._examples),
            "avg_confidence": sum(
                e.confidence_score for e in self._examples
            ) / len(self._examples),
            "total_uses": sum(e.use_count for e in self._examples),
            "query_types": {
                qt: sum(1 for e in self._examples if e.query_type == qt)
                for qt in set(e.query_type for e in self._examples)
            },
        }

    @staticmethod
    def _cosine_similarity(a: list[float], b: list[float]) -> float:
        """Compute cosine similarity between two vectors."""
        a_arr = np.array(a)
        b_arr = np.array(b)
        dot = np.dot(a_arr, b_arr)
        norm = np.linalg.norm(a_arr) * np.linalg.norm(b_arr)
        if norm == 0:
            return 0.0
        return float(dot / norm)
