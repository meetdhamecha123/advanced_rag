"""
GraphRAG endpoints — build and query the knowledge graph (feat #7).

  POST /graph/build      → build the graph for one document or all documents
  POST /graph/query      → entity-graph traversal retrieval for a query
  GET  /graph/stats      → node/edge counts

Isolated from the core retrieval pipeline: opt-in and side-effect-free for
normal search. Wire GraphRetriever into synthesis later if desired.
"""

import time

from fastapi import APIRouter
from pydantic import BaseModel
from loguru import logger


router = APIRouter(prefix="/graph", tags=["graphrag"])


class GraphBuildRequest(BaseModel):
    document_id: str | None = None   # None → build across all documents


class GraphQueryRequest(BaseModel):
    query: str
    top_k: int = 10
    hops: int = 1


@router.post("/build")
async def build_graph(request: GraphBuildRequest):
    """Extract entities/relations into the graph (one doc, or all)."""
    from app.graph_rag.builder import build_document_graph, build_all_graphs

    start = time.perf_counter()
    if request.document_id:
        result = await build_document_graph(request.document_id)
    else:
        result = await build_all_graphs()
    result["elapsed_ms"] = round((time.perf_counter() - start) * 1000, 1)
    return result


@router.post("/query")
async def query_graph(request: GraphQueryRequest):
    """Run graph-traversal retrieval and return supporting chunks."""
    from app.graph_rag.graph_retriever import GraphRetriever

    chunks = await GraphRetriever().retrieve(request.query, top_k=request.top_k, hops=request.hops)
    return {
        "query": request.query,
        "count": len(chunks),
        "chunks": [
            {
                "content": c.content,
                "score": c.score,
                "document_id": c.document_id,
                "metadata": c.metadata,
            }
            for c in chunks
        ],
    }


@router.get("/stats")
async def graph_stats():
    from app.graph_rag.graph_store import GraphStore

    return GraphStore().stats()
