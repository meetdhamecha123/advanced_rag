"""
Unit tests for CacheStore — validates disk-based caching with TTL,
key operations, flushing, and statistics.
"""

import time

import pytest

# We test the CacheStore with a temp directory to avoid polluting real cache.
# Since CacheStore is a singleton, we need to reset it between tests.


@pytest.fixture(autouse=True)
def _reset_cache_singleton():
    """Reset the CacheStore singleton between tests."""
    from app.cache.cache_store import CacheStore
    CacheStore._instance = None
    CacheStore._cache = None
    yield
    CacheStore._instance = None
    CacheStore._cache = None


@pytest.fixture
def cache_store(tmp_path, monkeypatch):
    """Create a fresh CacheStore backed by a temp directory."""
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("CACHE_MAX_SIZE", "50")
    monkeypatch.setenv("CACHE_TTL_SECONDS", "3600")

    # Reset settings cache so new env vars are picked up
    from app.config.settings import get_settings
    get_settings.cache_clear()

    from app.cache.cache_store import CacheStore
    store = CacheStore()
    return store


class TestCacheStoreBasicOps:
    """Basic get/set/delete operations."""

    def test_set_and_get(self, cache_store):
        data = {"query": "test query", "answer": "test answer"}
        assert cache_store.set("key1", data) is True
        result = cache_store.get("key1")
        assert result is not None
        assert result["query"] == "test query"
        assert result["answer"] == "test answer"

    def test_get_missing_key(self, cache_store):
        assert cache_store.get("nonexistent") is None

    def test_delete_existing_key(self, cache_store):
        cache_store.set("key1", {"data": "value"})
        assert cache_store.delete("key1") is True
        assert cache_store.get("key1") is None

    def test_delete_missing_key(self, cache_store):
        result = cache_store.delete("nonexistent")
        # Should not raise, returns False
        assert result is False

    def test_overwrite_existing_key(self, cache_store):
        cache_store.set("key1", {"version": 1})
        cache_store.set("key1", {"version": 2})
        result = cache_store.get("key1")
        assert result["version"] == 2


class TestCacheStoreTTL:
    """TTL-based expiration tests."""

    def test_entry_has_timestamps(self, cache_store):
        cache_store.set("key1", {"data": "test"})
        result = cache_store.get("key1")
        assert "cached_at" in result
        assert "expires_at" in result
        assert result["expires_at"] > result["cached_at"]

    def test_custom_ttl(self, cache_store):
        cache_store.set("key1", {"data": "test"}, ttl=1)
        result = cache_store.get("key1")
        assert result is not None
        # Entry should expire within 1 second
        assert result["expires_at"] - result["cached_at"] <= 2.0

    def test_expired_entry_returns_none(self, cache_store):
        """Manually set an entry with TTL=1 second and wait."""
        cache_store.set("expiring", {"data": "bye"}, ttl=1)
        # Wait for expiry
        time.sleep(1.5)
        assert cache_store.get("expiring") is None


class TestCacheStoreFlush:
    """Flush and statistics tests."""

    def test_flush_clears_all(self, cache_store):
        cache_store.set("a", {"data": 1})
        cache_store.set("b", {"data": 2})
        cache_store.set("c", {"data": 3})
        count = cache_store.flush()
        assert count == 3
        assert cache_store.get("a") is None
        assert cache_store.get("b") is None

    def test_stats_active(self, cache_store):
        stats = cache_store.stats()
        assert stats["status"] == "active"
        assert "entries" in stats

    def test_stats_entry_count(self, cache_store):
        cache_store.set("x", {"data": 1})
        cache_store.set("y", {"data": 2})
        stats = cache_store.stats()
        assert stats["entries"] == 2


class TestCacheStorePrefix:
    """Prefix-based key scanning."""

    def test_keys_by_prefix(self, cache_store):
        cache_store.set("rag:doc1_q1", {"data": 1})
        cache_store.set("rag:doc1_q2", {"data": 2})
        cache_store.set("rag:doc2_q1", {"data": 3})
        cache_store.set("other:key", {"data": 4})

        rag_keys = cache_store.keys_by_prefix("rag:")
        assert len(rag_keys) == 3

        doc1_keys = cache_store.keys_by_prefix("rag:doc1")
        assert len(doc1_keys) == 2

    def test_prefix_no_match(self, cache_store):
        cache_store.set("key1", {"data": 1})
        assert cache_store.keys_by_prefix("nonexistent") == []
