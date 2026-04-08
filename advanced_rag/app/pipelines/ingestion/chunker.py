"""
Document chunker — splits preprocessed text into optimal chunks for embedding.
Uses LangChain's RecursiveCharacterTextSplitter (best-in-class).
Supports page-aware chunking to preserve page boundaries.
"""

from dataclasses import dataclass, field
from typing import Optional

from langchain_text_splitters import RecursiveCharacterTextSplitter
from loguru import logger

from app.config.settings import get_settings


@dataclass
class Chunk:
    """A single chunk of text with metadata."""
    content: str
    chunk_index: int                         # 0-indexed position in document
    document_id: str = ""
    page_number: Optional[int] = None        # Source page (if available)
    start_char: Optional[int] = None         # Character offset in original text
    end_char: Optional[int] = None
    metadata: dict = field(default_factory=dict)

    @property
    def word_count(self) -> int:
        return len(self.content.split())

    @property
    def char_count(self) -> int:
        return len(self.content)


class Chunker:
    """
    Split text into chunks optimized for embedding and retrieval.
    Uses RecursiveCharacterTextSplitter from LangChain.
    """

    def __init__(
        self,
        chunk_size: Optional[int] = None,
        chunk_overlap: Optional[int] = None,
    ):
        settings = get_settings()
        self.chunk_size = chunk_size or settings.chunk_size
        self.chunk_overlap = chunk_overlap or settings.chunk_overlap

        self.splitter = RecursiveCharacterTextSplitter(
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
            length_function=len,
            separators=[
                "\n\n",    # Paragraph breaks (strongest)
                "\n",      # Line breaks
                ". ",      # Sentence boundaries
                "? ",
                "! ",
                "; ",      # Clause boundaries
                ", ",      # Phrase boundaries
                " ",       # Word boundaries (last resort)
                "",        # Character-level (absolute last resort)
            ],
            is_separator_regex=False,
        )

    def chunk_text(
        self,
        text: str,
        document_id: str = "",
        base_metadata: Optional[dict] = None,
    ) -> list[Chunk]:
        """
        Split a single text string into chunks.
        
        Args:
            text: Preprocessed text to chunk.
            document_id: ID of the source document.
            base_metadata: Metadata to attach to every chunk.
            
        Returns:
            List of Chunk objects with positional metadata.
        """
        if not text or not text.strip():
            return []

        raw_chunks = self.splitter.split_text(text)
        chunks: list[Chunk] = []

        current_offset = 0
        for idx, chunk_text in enumerate(raw_chunks):
            # Find the actual position in the original text
            start = text.find(chunk_text, current_offset)
            if start == -1:
                start = current_offset
            end = start + len(chunk_text)

            chunk_meta = {
                **(base_metadata or {}),
                "document_id": document_id,
                "chunk_index": idx,
                "total_chunks": len(raw_chunks),
            }

            chunks.append(Chunk(
                content=chunk_text,
                chunk_index=idx,
                document_id=document_id,
                start_char=start,
                end_char=end,
                metadata=chunk_meta,
            ))

            current_offset = start + 1

        logger.info(
            f"Text chunked: {len(chunks)} chunks",
            document_id=document_id,
            chunk_size=self.chunk_size,
            overlap=self.chunk_overlap,
            avg_chunk_chars=sum(c.char_count for c in chunks) // max(len(chunks), 1),
        )

        return chunks

    def chunk_pages(
        self,
        pages: list[dict],
        document_id: str = "",
    ) -> list[Chunk]:
        """
        Chunk multiple pages while preserving page number metadata.
        
        Args:
            pages: List of {'content': str, 'page_number': int, ...}
            document_id: ID of the source document.
            
        Returns:
            List of Chunk objects with page numbers preserved.
        """
        all_chunks: list[Chunk] = []
        global_idx = 0

        for page_data in pages:
            content = page_data.get("content", "")
            page_num = page_data.get("page_number", 1)

            if not content.strip():
                continue

            page_chunks = self.chunk_text(
                text=content,
                document_id=document_id,
                base_metadata={"page_number": page_num},
            )

            # Re-index with global counter and set page number
            for chunk in page_chunks:
                chunk.chunk_index = global_idx
                chunk.page_number = page_num
                chunk.metadata["chunk_index"] = global_idx
                all_chunks.append(chunk)
                global_idx += 1

        # Update total_chunks across all chunks
        for chunk in all_chunks:
            chunk.metadata["total_chunks"] = len(all_chunks)

        logger.info(
            f"Pages chunked: {len(pages)} pages → {len(all_chunks)} chunks",
            document_id=document_id,
        )

        return all_chunks
