"""
Graph-traversal retriever for GraphRAG.

Pipeline: query → entities → matching graph nodes → N-hop neighborhood →
supporting chunks. Returns RetrievedChunk objects (source="graph") so results
are interchangeable with the dense/sparse retrievers if wired into synthesis.

Multi-hop is the whole point: a question like "How does X relate to Z?" can be
answered by traversing X → Y → Z even when no single chunk mentions both ends.
"""

from loguru import logger

from app.graph_rag.graph_store import GraphStore
from app.graph_rag.entity_extractor import extract_entities
from app.pipelines.retrieval.hybrid_retriever import RetrievedChunk


class GraphRetriever:
    def __init__(self):
        self.store = GraphStore()

    async def retrieve(self, query: str, top_k: int = 10, hops: int = 1) -> list[RetrievedChunk]:
        entities = await extract_entities(query)
        if not entities:
            return []

        matched = self.store.find_nodes(entities)
        if not matched:
            return []

        expanded = self.store.neighborhood(matched, hops=hops)
        chunk_dicts = self.store.chunks_for_nodes(expanded)

        # Direct matches rank above neighbor-only matches.
        direct_snips = {c["snippet"] for c in self.store.chunks_for_nodes(matched)}

        chunks: list[RetrievedChunk] = []
        for i, c in enumerate(chunk_dicts):
            score = 1.0 if c["snippet"] in direct_snips else 0.6
            chunks.append(RetrievedChunk(
                chunk_id=f"graph-{i}",
                content=c["snippet"],
                score=score,
                document_id=c.get("document_id", ""),
                metadata={"strategy": "graphrag", "matched_entities": list(matched)[:8]},
                source="graph",
            ))

        chunks.sort(key=lambda c: c.score, reverse=True)
        logger.info(f"🕸️ GraphRAG: {len(matched)} matched nodes → {len(chunks)} chunks")
        return chunks[:top_k]
