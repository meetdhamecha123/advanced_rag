"""
GraphRAG builder — populates the knowledge graph from stored document pages.

On-demand (via /graph/build) rather than inside the ingestion hot path, so it
never slows or risks normal ingestion. Reads pages from the PageStore, extracts
triples per page via the LLM, and writes them into the GraphStore.
"""

from loguru import logger

from app.graph_rag.graph_store import GraphStore
from app.graph_rag.entity_extractor import extract_triples
from app.page_index.page_store import PageStore


async def build_document_graph(document_id: str, store: GraphStore | None = None) -> dict:
    """Extract triples from one document's pages into the graph."""
    store = store or GraphStore()
    pages = await PageStore().get_pages_async(document_id)
    triples_added = 0

    for page in pages:
        content = page.get("content", "")
        if not content.strip():
            continue
        triples = await extract_triples(content)
        snippet = content[:400]
        for subj, rel, obj in triples:
            store.add_triple(subj, rel, obj, document_id, snippet)
            triples_added += 1

    store.save()
    logger.info(f"🕸️ Built graph for {document_id[:8]}: +{triples_added} triples")
    return {"document_id": document_id, "triples_added": triples_added, **store.stats()}


async def build_all_graphs() -> dict:
    """(Re)build the graph across every document in the page store."""
    store = GraphStore()
    docs = PageStore().list_documents()
    total = 0
    for doc_id in docs:
        res = await build_document_graph(doc_id, store=store)
        total += res["triples_added"]
    return {"documents": len(docs), "triples_added": total, **store.stats()}
