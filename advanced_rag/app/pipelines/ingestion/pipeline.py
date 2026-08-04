"""
Ingestion Pipeline — the full orchestrator.
Load → Preprocess → Chunk → Embed → Store (Qdrant + PageIndex)

Designed for large documents (500+ pages):
- Pages are processed one at a time (no full-doc RAM load)
- Embeddings and Qdrant upserts happen in configurable batches
- PageIndex stores pages as NDJSON (constant RAM regardless of doc size)
- Live batch progress is written to SQLite after every batch
"""

import asyncio
import uuid
from datetime import datetime, timezone
from pathlib import Path

from loguru import logger

from app.config.settings import get_settings
from app.loaders.base_loader import LoaderResult
from app.loaders.loader_factory import LoaderFactory
from app.pipelines.ingestion.preprocessor import Preprocessor
from app.pipelines.ingestion.chunker import Chunker, Chunk
from app.pipelines.ingestion.metadata_extractor import MetadataExtractor
from app.vectorstore.embedder import Embedder
from app.vectorstore.sparse_encoder import SparseEncoder
from app.vectorstore.qdrant_manager import QdrantManager
from app.page_index.page_store import PageIndexer

# How many chunks to embed + upsert per batch.
# 200 chunks × 384-dim float32 = ~300 KB RAM per batch — very safe.
UPSERT_BATCH_SIZE = 200


class IngestionPipeline:
    """
    Orchestrates the full document ingestion flow for documents of any size.

    Memory-safe design for 500+ page documents:
    - Chunks batched for embedding (UPSERT_BATCH_SIZE at a time)
    - Qdrant upserts done per-batch (never holds all vectors in RAM)
    - PageIndex written per-page (NDJSON append)
    - Live chunk progress updated in DB after every batch

    500 pages ≈ 3,000 chunks → 15 batches of 200
    Each batch uses ~300 KB RAM — safe even on budget machines.
    """

    def __init__(self):
        self.preprocessor = Preprocessor()
        self.chunker = Chunker()
        self.metadata_extractor = MetadataExtractor()
        self.embedder = Embedder()
        self.sparse_encoder = SparseEncoder()
        self.qdrant_manager = QdrantManager()
        self.page_indexer = PageIndexer()
        self.settings = get_settings()

    async def ingest(
        self,
        document_id: str,
        file_path: str,
        mime_type: str,
        filename: str,
    ) -> dict:
        """Run the full ingestion pipeline for a document of any size."""
        from app.db.database import AsyncSessionLocal
        from app.db.models import Document
        from sqlalchemy import select

        path = Path(file_path)
        logger.info(f"📄 Pipeline: {filename} ({mime_type})")

        # ── Step 1: Ensure Qdrant collection exists ───────────────────────
        await self.qdrant_manager.ensure_collection()

        # ── Step 2: Load document ─────────────────────────────────────────
        loader = LoaderFactory.get_loader(mime_type)
        loader_result: LoaderResult = await loader.load(path)
        logger.info(
            f"Loaded: {loader_result.total_pages} pages, "
            f"{loader_result.total_words} words"
        )

        if not loader_result.pages:
            logger.warning(f"No content extracted from {filename}")
            return {"chunks": 0, "pages": 0, "status": "empty"}

        # ── Step 3: Extract document-level metadata ───────────────────────
        doc_metadata = self.metadata_extractor.extract(
            loader_result=loader_result,
            document_id=document_id,
            filename=filename,
            mime_type=mime_type,
        )

        # ── Step 4: Store full pages in PageIndex ─────────────────────────
        pages_stored = self.page_indexer.index_document(
            document_id=document_id,
            pages=loader_result.pages,
        )
        logger.info(f"📑 PageIndex: {pages_stored} pages stored")

        # ── Step 5: Preprocess text ───────────────────────────────────────
        preprocessed_pages = []
        for page in loader_result.pages:
            cleaned = self.preprocessor.preprocess(page.content)
            if cleaned.strip():
                preprocessed_pages.append({
                    "content": cleaned,
                    "page_number": page.page_number,
                    "metadata": page.metadata,
                })

        # ── Step 6: Chunk text ────────────────────────────────────────────
        chunks: list[Chunk] = self.chunker.chunk_pages(
            pages=preprocessed_pages,
            document_id=document_id,
        )

        if not chunks:
            logger.warning(f"No chunks generated for {filename}")
            return {"chunks": 0, "pages": pages_stored, "status": "no_chunks"}

        total_chunks = len(chunks)
        logger.info(
            f"Generated {total_chunks} chunks from {len(preprocessed_pages)} pages "
            f"(~{total_chunks // max(len(preprocessed_pages), 1)} chunks/page)"
        )

        # ── Write total_chunks to DB so status endpoint can show it ───────
        async with AsyncSessionLocal() as db:
            result = await db.execute(select(Document).where(Document.id == document_id))
            doc = result.scalar_one_or_none()
            if doc:
                doc.total_chunks = total_chunks
                doc.chunks_completed = 0
                await db.commit()

        # ── Step 7: Embed + Upsert in batches ────────────────────────────
        # Process UPSERT_BATCH_SIZE chunks at a time.
        # After every batch: update chunks_completed in DB for live tracking.
        total_upserted = 0
        total_batches = (total_chunks + UPSERT_BATCH_SIZE - 1) // UPSERT_BATCH_SIZE

        for batch_num, batch_start in enumerate(
            range(0, total_chunks, UPSERT_BATCH_SIZE), start=1
        ):
            batch = chunks[batch_start: batch_start + UPSERT_BATCH_SIZE]
            batch_texts = [c.content for c in batch]

            logger.info(f"   Batch {batch_num}/{total_batches}: embedding {len(batch)} chunks")

            # Dense vectors
            dense_vectors = self.embedder.embed_texts(batch_texts)

            # Sparse vectors (BM25)
            sparse_vectors = [
                self.sparse_encoder.encode_for_qdrant(text) for text in batch_texts
            ]

            # Build payloads
            chunk_ids = []
            payloads = []
            for chunk in batch:
                chunk_id = str(uuid.uuid4())
                chunk_ids.append(chunk_id)
                # Document-level metadata FIRST, chunk-level fields LAST.
                # The order matters: doc_metadata carries its own "word_count" (the whole
                # document's total) and "document_id". Spreading it last used to overwrite
                # the chunk's word_count, so every chunk reported the document total —
                # a 54-word chunk claiming 1045 words. Chunk facts must win.
                payloads.append({
                    **doc_metadata,
                    "document_id": document_id,
                    "chunk_index": chunk.chunk_index,
                    "content": chunk.content,
                    "page_number": chunk.page_number,
                    "word_count": chunk.word_count,
                })

            # Upsert only this batch to Qdrant
            await self.qdrant_manager.upsert_chunks(
                chunk_ids=chunk_ids,
                dense_vectors=dense_vectors,
                sparse_vectors=sparse_vectors,
                payloads=payloads,
            )

            total_upserted += len(batch)

            # ── Live progress update ───────────────────────────────────────
            async with AsyncSessionLocal() as db:
                result = await db.execute(select(Document).where(Document.id == document_id))
                doc = result.scalar_one_or_none()
                if doc:
                    doc.chunks_completed = total_upserted
                    doc.updated_at = datetime.now(timezone.utc)
                    await db.commit()

            logger.info(
                f"   ✅ Batch {batch_num}/{total_batches} done "
                f"({total_upserted}/{total_chunks} chunks stored)"
            )

        # ── Step 8: Generate hierarchical summaries (async, best-effort) ────
        # Guarded by asyncio.wait_for — LLM calls can stall indefinitely
        # (rate limits, Bedrock cold starts, network hangs). Since embedding
        # is complete at this point, we must not let enrichment steps block
        # the document from reaching "indexed" status.
        try:
            from app.agents.strategies.hierarchical_summary import HierarchicalSummarizer
            summarizer = HierarchicalSummarizer()

            # Build chunk dicts for the summarizer
            chunk_dicts = [
                {"content": c.content, "page_number": c.page_number}
                for c in chunks
            ]

            summary_data = await asyncio.wait_for(
                summarizer.summarize_document(
                    document_id=document_id,
                    document_name=filename,
                    chunks=chunk_dicts,
                    total_pages=pages_stored,
                ),
                timeout=120,  # 2 minutes max for all section summaries
            )
            logger.info(
                f"📊 Hierarchical summaries generated: "
                f"{summary_data.total_sections} sections"
            )
        except asyncio.TimeoutError:
            logger.warning("Hierarchical summarization timed out after 120s (non-fatal)")
        except Exception as e:
            logger.warning(f"Hierarchical summarization failed (non-fatal): {e}")

        # ── Step 9: Extract knowledge graph (async, best-effort) ──────────
        try:
            from app.agents.strategies.knowledge_graph import KnowledgeGraphExtractor
            kg_extractor = KnowledgeGraphExtractor()

            chunk_dicts = [
                {"content": c.content, "page_number": c.page_number}
                for c in chunks
            ]

            kg = await asyncio.wait_for(
                kg_extractor.extract_from_document(
                    document_id=document_id,
                    document_name=filename,
                    chunks=chunk_dicts,
                ),
                timeout=120,  # 2 minutes max for KG extraction
            )
            logger.info(
                f"🕸️ Knowledge graph: {len(kg.entities)} entities, "
                f"{len(kg.relationships)} relationships"
            )
        except asyncio.TimeoutError:
            logger.warning("Knowledge graph extraction timed out after 120s (non-fatal)")
        except Exception as e:
            logger.warning(f"Knowledge graph extraction failed (non-fatal): {e}")

        result = {
            "document_id": document_id,
            "chunks": total_chunks,
            "pages": pages_stored,
            "dense_vectors": total_upserted,
            "sparse_vectors": total_upserted,
            "status": "success",
        }

        logger.info(
            f"✅ Pipeline done: {total_chunks} chunks, {pages_stored} pages, "
            f"{total_upserted} vectors"
        )
        return result

    async def delete_document(self, document_id: str) -> dict:
        """Remove a document from all stores (Qdrant + PageIndex + Summaries + KG)."""
        deleted_vectors = await self.qdrant_manager.delete_by_document(document_id)
        deleted_pages = self.page_indexer.delete_document(document_id)

        # Clean up hierarchical summaries
        try:
            from app.agents.strategies.hierarchical_summary import HierarchicalSummarizer
            HierarchicalSummarizer().delete_summary(document_id)
        except Exception:
            pass

        # Clean up knowledge graph
        try:
            from app.agents.strategies.knowledge_graph import KnowledgeGraphExtractor
            KnowledgeGraphExtractor().delete_graph(document_id)
        except Exception:
            pass

        return {
            "document_id": document_id,
            "deleted_vectors": deleted_vectors,
            "deleted_pages": deleted_pages,
        }
