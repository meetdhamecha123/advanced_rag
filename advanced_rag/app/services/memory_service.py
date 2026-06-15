"""
Long-term user memory (feat #3).

Stores salient facts per user with a dense embedding and recalls the most
relevant ones for a new query via cosine similarity. Recalled facts are injected
into synthesis (see UnifiedAgentService) so the assistant carries context across
separate chat sessions.

Embeddings are normalized (sentence-transformers), so cosine == dot product.
Recall scans a single user's facts in Python — fine for personal-scale memory;
swap to a Qdrant collection if a user accumulates tens of thousands of facts.
"""

import json
import uuid

from loguru import logger
from sqlalchemy import select, func, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import UserMemory


class MemoryService:
    def __init__(self):
        self._embedder = None

    def _embed(self, text: str) -> list[float]:
        if self._embedder is None:
            from app.vectorstore.embedder import Embedder
            self._embedder = Embedder()
        return self._embedder.embed_query(text)

    async def add(self, db: AsyncSession, user_id: str, content: str) -> UserMemory:
        content = (content or "").strip()
        if not content:
            raise ValueError("Memory content is empty")
        try:
            embedding = self._embed(content)
        except Exception as e:
            logger.warning(f"Memory embedding failed (storing without vector): {e}")
            embedding = []
        mem = UserMemory(
            id=str(uuid.uuid4()),
            user_id=user_id or "default",
            content=content,
            embedding_json=json.dumps(embedding) if embedding else None,
        )
        db.add(mem)
        await db.commit()
        await db.refresh(mem)
        logger.info(f"🧠 Stored memory for {user_id!r}: {content[:60]}")
        return mem

    async def list(self, db: AsyncSession, user_id: str, limit: int = 50) -> list[UserMemory]:
        result = await db.execute(
            select(UserMemory)
            .where(UserMemory.user_id == (user_id or "default"))
            .order_by(UserMemory.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def delete(self, db: AsyncSession, user_id: str, memory_id: str) -> bool:
        result = await db.execute(
            delete(UserMemory).where(
                UserMemory.id == memory_id, UserMemory.user_id == (user_id or "default")
            )
        )
        await db.commit()
        return result.rowcount > 0

    async def recall(
        self, db: AsyncSession, user_id: str, query: str, top_k: int = 3, min_sim: float = 0.35
    ) -> list[str]:
        """Return the most relevant stored facts for a query (highest cosine first)."""
        if not user_id:
            return []
        try:
            rows = await self.list(db, user_id, limit=500)
            if not rows:
                return []
            q_vec = self._embed(query)
            scored: list[tuple[float, str]] = []
            for r in rows:
                if not r.embedding_json:
                    continue
                vec = json.loads(r.embedding_json)
                sim = sum(a * b for a, b in zip(q_vec, vec))
                if sim >= min_sim:
                    scored.append((sim, r.content))
            scored.sort(key=lambda x: x[0], reverse=True)
            return [c for _, c in scored[:top_k]]
        except Exception as e:
            logger.debug(f"Memory recall skipped: {e}")
            return []

    async def count(self, db: AsyncSession, user_id: str) -> int:
        result = await db.execute(
            select(func.count()).select_from(UserMemory).where(
                UserMemory.user_id == (user_id or "default")
            )
        )
        return result.scalar_one()
