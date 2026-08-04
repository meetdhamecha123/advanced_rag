"""
Retrieval Pipeline — orchestrates all retrieval strategies.
Runs hybrid search (Qdrant) and page index (BM25) in parallel,
merges results, deduplicates, and reranks with cross-encoder.
"""

import asyncio
import hashlib
from typing import Optional

from loguru import logger

from app.pipelines.retrieval.hybrid_retriever import HybridRetriever, RetrievedChunk
from app.pipelines.retrieval.page_index_retriever import PageIndexRetriever
from app.pipelines.retrieval.query_expander import QueryExpander
from app.pipelines.retrieval.reranker import Reranker
from app.config.settings import get_settings


class RetrievalPipeline:
    """
    Orchestrates parallel retrieval from multiple strategies:
    
    1. Expand query (simple reformulation)
    2. [Parallel] Qdrant hybrid search (dense + sparse)
    3. [Parallel] PageIndex BM25 search (vectorless)
    4. Merge & deduplicate results
    5. Cross-encoder reranking
    
    Returns the top-K most relevant chunks.
    """

    def __init__(self):
        self.settings = get_settings()
        self.hybrid_retriever = HybridRetriever()
        self.page_retriever = PageIndexRetriever()
        self.query_expander = QueryExpander()
        self.reranker = Reranker()

    async def retrieve(
        self,
        query: str,
        top_k: int = 10,
        document_id: Optional[str] = None,
        document_ids: Optional[list[str]] = None,
        use_page_index: bool = True,
        use_reranker: bool = True,
        use_query_expansion: bool = False,
    ) -> list[RetrievedChunk]:
        """
        Run the full retrieval pipeline.
        
        Args:
            query: User search query.
            top_k: Final number of chunks to return.
            document_id: Single doc scope (backward compat).
            document_ids: Multi-doc scope (preferred).
            use_page_index: Include PageIndex retrieval.
            use_reranker: Apply cross-encoder reranking.
            use_query_expansion: Use LLM-based query expansion (HyDE + Multi-Query).
                Defaults to False to save tokens. Set True for analytical/summary queries.
            
        Returns:
            List of RetrievedChunk sorted by relevance.
        """
        # ── Explicit empty selection → retrieve NOTHING ───────────────────
        # `None` means "no scope given" (search everything); `[]` means the user
        # deselected every document. Those must not behave the same: an empty list
        # used to fall through to an unfiltered search, so "nothing selected"
        # silently answered from EVERY indexed document — the exact opposite of the
        # per-document scoping the selector promises.
        if document_ids is not None and len(document_ids) == 0 and not document_id:
            logger.info("Retrieval skipped — no documents selected")
            return []

        # Normalize: single → list
        if document_id and not document_ids:
            document_ids = [document_id]

        # ── Fast path: Warm cache (skip Qdrant entirely) ──────────────────
        if document_ids:
            try:
                from app.cache.warm_cache import DocumentWarmCache
                warm_cache = DocumentWarmCache()

                if warm_cache.all_warmed(document_ids):
                    # Embed query → in-memory cosine search → done in ~10ms
                    from app.vectorstore.embedder import Embedder
                    query_embedding = Embedder().embed_query(query)

                    cached_results = warm_cache.search(
                        query_embedding=query_embedding,
                        document_ids=document_ids,
                        top_k=top_k,
                    )

                    if cached_results is not None and len(cached_results) > 0:
                        logger.info(
                            f"⚡ Warm cache hit: {len(cached_results)} chunks "
                            f"(skipped Qdrant)"
                        )
                        # Still rerank for quality if we have enough results
                        if use_reranker and len(cached_results) > top_k:
                            cached_results = await self.reranker.rerank(
                                query=query,
                                chunks=cached_results,
                                top_k=top_k,
                            )
                        return cached_results
            except Exception as e:
                logger.debug(f"Warm cache check failed, using Qdrant: {e}")

        # ── Step 1: Query expansion ───────────────────────────────────────
        # LLM expansion (HyDE + Multi-Query) only when explicitly requested
        # to avoid burning ~1,150 tokens on simple factual queries
        expanded_queries = await self.query_expander.expand(
            query, use_llm=use_query_expansion,
        )
        logger.debug(f"Expanded queries: {len(expanded_queries)}")

        # ── Step 2: Parallel retrieval ────────────────────────────────────
        retrieval_tasks = []

        # Hybrid search for each expanded query
        for q in expanded_queries:
            retrieval_tasks.append(
                self.hybrid_retriever.retrieve(
                    query=q,
                    top_k=self.settings.retrieval_top_k,
                    document_ids=document_ids,
                )
            )

        # PageIndex search (only the original query)
        if use_page_index:
            retrieval_tasks.append(
                self.page_retriever.retrieve(
                    query=query,
                    top_k=self.settings.page_index_top_k,
                    document_ids=document_ids,
                )
            )

        # Run all retrieval strategies in parallel
        results = await asyncio.gather(*retrieval_tasks, return_exceptions=True)

        # ── Step 3: Merge results ─────────────────────────────────────────
        all_chunks: list[RetrievedChunk] = []
        for result in results:
            if isinstance(result, Exception):
                logger.warning(f"Retrieval strategy failed: {result}")
                continue
            all_chunks.extend(result)

        logger.info(f"Raw retrieval: {len(all_chunks)} chunks from {len(retrieval_tasks)} strategies")

        # ── Step 4: Deduplicate ───────────────────────────────────────────
        deduped = self._deduplicate(all_chunks)
        logger.debug(f"After dedup: {len(deduped)} unique chunks")

        # ── Step 5: Rerank ────────────────────────────────────────────────
        if use_reranker and len(deduped) > top_k:
            final = await self.reranker.rerank(
                query=query,
                chunks=deduped,
                top_k=top_k,
            )
        else:
            # Sort by score and truncate
            deduped.sort(key=lambda c: c.score, reverse=True)
            final = deduped[:top_k]

        logger.info(
            f"Retrieval complete: {len(final)} chunks",
            query=query[:80],
            document_ids=document_ids,
        )

        return final

    def _deduplicate(self, chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
        """
        Deduplicate chunks by full normalized content, keeping the highest-scored
        copy of each true duplicate.

        We hash the whole chunk (whitespace-collapsed, lower-cased) rather than a
        200-char prefix. Prefix keying silently dropped distinct chunks that
        happened to share an opening line — common in templated/boilerplate
        documents (cover pages, repeated headers, form letters).
        """
        seen_content: dict[str, RetrievedChunk] = {}

        for chunk in chunks:
            normalized = " ".join(chunk.content.split()).lower()
            key = hashlib.md5(normalized.encode("utf-8")).hexdigest()

            if key not in seen_content or chunk.score > seen_content[key].score:
                seen_content[key] = chunk

        return list(seen_content.values())
