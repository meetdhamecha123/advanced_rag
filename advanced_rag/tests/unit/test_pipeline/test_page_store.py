"""
Unit tests for PageStore and PageIndexer — validates page storage,
retrieval, deletion, and document listing.
"""

import json
from pathlib import Path

import pytest
from app.loaders.base_loader import LoadedPage
from app.page_index.page_store import PageStore, PageIndexer


@pytest.fixture
def page_store(tmp_page_store):
    """Create a PageStore with a temporary directory."""
    return PageStore(store_dir=tmp_page_store)


@pytest.fixture
def sample_loaded_pages():
    """Create LoadedPage objects for testing."""
    return [
        LoadedPage(
            page_number=1,
            content="Introduction to machine learning and AI.",
            metadata={"section": "intro"},
        ),
        LoadedPage(
            page_number=2,
            content="Deep learning uses neural networks with multiple layers.",
            metadata={"section": "deep_learning"},
        ),
        LoadedPage(
            page_number=3,
            content="Reinforcement learning trains agents through rewards.",
            metadata={"section": "rl"},
        ),
    ]


class TestPageStoreBasic:
    """Basic PageStore operations."""

    def test_store_and_retrieve(self, page_store, sample_loaded_pages):
        count = page_store.store_pages("doc1", sample_loaded_pages)
        assert count == 3

        pages = page_store.get_pages("doc1")
        assert len(pages) == 3
        assert pages[0]["page_number"] == 1
        assert "machine learning" in pages[0]["content"]

    def test_get_single_page(self, page_store, sample_loaded_pages):
        page_store.store_pages("doc1", sample_loaded_pages)
        page = page_store.get_page("doc1", 2)
        assert page is not None
        assert page["page_number"] == 2
        assert "neural networks" in page["content"]

    def test_get_nonexistent_page(self, page_store, sample_loaded_pages):
        page_store.store_pages("doc1", sample_loaded_pages)
        assert page_store.get_page("doc1", 99) is None

    def test_get_nonexistent_document(self, page_store):
        assert page_store.get_pages("nonexistent") == []


class TestPageStoreDelete:
    """Deletion tests."""

    def test_delete_document(self, page_store, sample_loaded_pages):
        page_store.store_pages("doc1", sample_loaded_pages)
        assert page_store.delete_document("doc1") is True
        assert page_store.get_pages("doc1") == []

    def test_delete_nonexistent_document(self, page_store):
        assert page_store.delete_document("nonexistent") is False


class TestPageStoreList:
    """Document listing tests."""

    def test_list_documents(self, page_store, sample_loaded_pages):
        page_store.store_pages("doc_alpha", sample_loaded_pages)
        page_store.store_pages("doc_beta", sample_loaded_pages)
        docs = page_store.list_documents()
        assert "doc_alpha" in docs
        assert "doc_beta" in docs

    def test_list_empty(self, page_store):
        assert page_store.list_documents() == []


class TestPageStoreEmptyPages:
    """Tests for empty page handling."""

    def test_empty_pages_skipped(self, page_store):
        pages = [
            LoadedPage(page_number=1, content="Real content."),
            LoadedPage(page_number=2, content=""),  # empty
            LoadedPage(page_number=3, content="   "),  # whitespace-only
            LoadedPage(page_number=4, content="More content."),
        ]
        count = page_store.store_pages("doc1", pages)
        # Empty pages should be skipped
        assert count == 2
        stored = page_store.get_pages("doc1")
        page_nums = [p["page_number"] for p in stored]
        assert 1 in page_nums
        assert 4 in page_nums
        assert 2 not in page_nums


class TestPageStoreDataIntegrity:
    """Tests for data persistence and integrity."""

    def test_data_persists_on_disk(self, page_store, sample_loaded_pages, tmp_page_store):
        page_store.store_pages("doc1", sample_loaded_pages)
        # Verify the JSON file exists
        json_path = Path(tmp_page_store) / "doc1.json"
        assert json_path.exists()
        # Verify it's valid JSON
        data = json.loads(json_path.read_text(encoding="utf-8"))
        assert len(data) == 3

    def test_unicode_content_handled(self, page_store):
        pages = [
            LoadedPage(
                page_number=1,
                content="日本語テスト — Unicode content with émojis 🚀 and accénts.",
            ),
        ]
        page_store.store_pages("unicode_doc", pages)
        retrieved = page_store.get_pages("unicode_doc")
        assert "日本語" in retrieved[0]["content"]
        assert "🚀" in retrieved[0]["content"]
