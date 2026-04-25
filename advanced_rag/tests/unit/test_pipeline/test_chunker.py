"""
Unit tests for Chunker — validates text splitting, page-aware chunking,
overlap handling, and metadata assignment.
"""

import pytest
from app.pipelines.ingestion.chunker import Chunker, Chunk


class TestChunkerBasic:
    """Basic chunking behavior."""

    def setup_method(self):
        self.chunker = Chunker(chunk_size=200, chunk_overlap=30)

    def test_empty_text_returns_empty(self):
        assert self.chunker.chunk_text("") == []
        assert self.chunker.chunk_text("   ") == []

    def test_short_text_single_chunk(self):
        text = "This is a short document."
        chunks = self.chunker.chunk_text(text, document_id="doc1")
        assert len(chunks) == 1
        assert chunks[0].content == text
        assert chunks[0].document_id == "doc1"
        assert chunks[0].chunk_index == 0

    def test_long_text_produces_multiple_chunks(self):
        # Generate text longer than chunk_size
        text = " ".join(["This is sentence number {}.".format(i) for i in range(50)])
        chunks = self.chunker.chunk_text(text, document_id="doc1")
        assert len(chunks) > 1

    def test_chunks_have_sequential_indices(self):
        text = " ".join(["Testing chunk indexing for sentence {}.".format(i) for i in range(30)])
        chunks = self.chunker.chunk_text(text, document_id="doc1")
        for i, chunk in enumerate(chunks):
            assert chunk.chunk_index == i

    def test_chunk_content_covers_full_text(self):
        """All original text should appear in at least one chunk."""
        text = "Alpha bravo charlie. Delta echo foxtrot. Golf hotel india."
        chunks = self.chunker.chunk_text(text)
        combined = " ".join(c.content for c in chunks)
        for word in ["Alpha", "bravo", "foxtrot", "india"]:
            assert word in combined


class TestChunkerMetadata:
    """Tests for metadata assignment."""

    def setup_method(self):
        self.chunker = Chunker(chunk_size=200, chunk_overlap=30)

    def test_document_id_propagated(self):
        chunks = self.chunker.chunk_text("Some text here.", document_id="test-123")
        assert all(c.document_id == "test-123" for c in chunks)

    def test_base_metadata_included(self):
        chunks = self.chunker.chunk_text(
            "Test content",
            document_id="doc1",
            base_metadata={"source": "test.pdf", "language": "en"},
        )
        assert chunks[0].metadata["source"] == "test.pdf"
        assert chunks[0].metadata["language"] == "en"

    def test_word_count_property(self):
        chunk = Chunk(content="hello world test", chunk_index=0)
        assert chunk.word_count == 3

    def test_char_count_property(self):
        chunk = Chunk(content="hello", chunk_index=0)
        assert chunk.char_count == 5


class TestChunkerPageAware:
    """Tests for page-aware chunking."""

    def setup_method(self):
        self.chunker = Chunker(chunk_size=200, chunk_overlap=30)

    def test_page_numbers_preserved(self, sample_pages):
        chunks = self.chunker.chunk_pages(sample_pages, document_id="doc1")
        # All chunks should have a page_number set
        assert all(c.page_number is not None for c in chunks)

    def test_global_index_continuous(self, sample_pages):
        chunks = self.chunker.chunk_pages(sample_pages, document_id="doc1")
        indices = [c.chunk_index for c in chunks]
        assert indices == list(range(len(chunks)))

    def test_total_chunks_metadata_correct(self, sample_pages):
        chunks = self.chunker.chunk_pages(sample_pages, document_id="doc1")
        total = len(chunks)
        for chunk in chunks:
            assert chunk.metadata["total_chunks"] == total

    def test_empty_pages_skipped(self):
        pages = [
            {"content": "Real content here", "page_number": 1},
            {"content": "   ", "page_number": 2},  # empty
            {"content": "", "page_number": 3},       # empty
            {"content": "More content here", "page_number": 4},
        ]
        chunks = self.chunker.chunk_pages(pages, document_id="doc1")
        page_numbers = {c.page_number for c in chunks}
        assert 2 not in page_numbers
        assert 3 not in page_numbers
        assert 1 in page_numbers
        assert 4 in page_numbers


class TestChunkerConfiguration:
    """Tests for chunk size and overlap configuration."""

    def test_custom_chunk_size(self):
        chunker = Chunker(chunk_size=50, chunk_overlap=10)
        text = "A" * 200  # 200 chars
        chunks = chunker.chunk_text(text)
        # With chunk_size=50 and 200 chars, expect multiple chunks
        assert len(chunks) > 1
        # Each chunk should be ≤ chunk_size
        for c in chunks:
            assert c.char_count <= 55  # some tolerance for separators

    def test_no_overlap(self):
        chunker = Chunker(chunk_size=100, chunk_overlap=0)
        text = " ".join(["word"] * 100)
        chunks = chunker.chunk_text(text)
        assert len(chunks) > 1
