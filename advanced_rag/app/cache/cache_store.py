"""
Cache Store — DiskCache backend for the CAG semantic cache.
Provides a persistent key-value store that survives restarts.
Interface is Redis-compatible for future migration.
"""

import json
import time
from typing import Optional, Any
from pathlib import Path

from loguru import logger

from app.config.settings import get_settings


class CacheStore:
    """
    Disk-persistent cache backend using DiskCache.
    Stores cached RAG responses keyed by query embedding hash.
    """

    _instance: Optional["CacheStore"] = None
    _cache = None
    _initialized = False

    def __new__(cls) -> "CacheStore":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if CacheStore._initialized:
            return
        CacheStore._initialized = True
        settings = get_settings()
        # Respect the cache_enabled toggle. When disabled, _cache stays None and
        # every get/set/etc. below short-circuits — a clean no-op cache.
        if not settings.cache_enabled:
            logger.info("🚫 Caching disabled (cache_enabled=False) — running without cache")
            CacheStore._cache = None
            return
        self._cache_dir = settings.cache_dir
        self._max_size = settings.cache_max_size
        self._default_ttl = settings.cache_ttl_seconds
        self._init_cache()

    def _init_cache(self) -> None:
        """Initialize the DiskCache backend."""
        try:
            import diskcache
            Path(self._cache_dir).mkdir(parents=True, exist_ok=True)
            CacheStore._cache = diskcache.Cache(
                directory=self._cache_dir,
                size_limit=self._max_size * 1024 * 1024,  # Convert to bytes approx
                eviction_policy="least-recently-used",
            )
            logger.info(f"DiskCache initialized at {self._cache_dir}")
        except ImportError:
            logger.warning("diskcache not installed — caching disabled")
            CacheStore._cache = None
        except Exception as e:
            logger.error(f"Failed to initialize cache: {e}")
            CacheStore._cache = None

    def get(self, key: str) -> Optional[dict]:
        """Retrieve a cached entry by key."""
        if self._cache is None:
            return None
        try:
            raw = self._cache.get(key)
            if raw is None:
                return None
            entry = json.loads(raw)
            # Check TTL
            if "expires_at" in entry and entry["expires_at"] < time.time():
                self._cache.delete(key)
                return None
            return entry
        except Exception as e:
            logger.warning(f"Cache get failed for key {key}: {e}")
            return None

    def set(
        self,
        key: str,
        value: dict,
        ttl: Optional[int] = None,
    ) -> bool:
        """Store an entry in the cache."""
        if self._cache is None:
            return False
        try:
            ttl = ttl or self._default_ttl
            value["cached_at"] = time.time()
            value["expires_at"] = time.time() + ttl
            self._cache.set(key, json.dumps(value), expire=ttl)
            return True
        except Exception as e:
            logger.warning(f"Cache set failed for key {key}: {e}")
            return False

    def delete(self, key: str) -> bool:
        """Delete a specific cache entry."""
        if self._cache is None:
            return False
        try:
            return self._cache.delete(key)
        except Exception:
            return False

    def flush(self) -> int:
        """Clear the entire cache. Returns approximate number of entries cleared."""
        if self._cache is None:
            return 0
        try:
            count = len(self._cache)
            self._cache.clear()
            logger.info(f"Cache flushed: {count} entries removed")
            return count
        except Exception as e:
            logger.error(f"Cache flush failed: {e}")
            return 0

    def stats(self) -> dict:
        """Return cache statistics."""
        if self._cache is None:
            return {"status": "disabled", "entries": 0}
        try:
            return {
                "status": "active",
                "entries": len(self._cache),
                "directory": self._cache_dir,
                "volume": self._cache.volume(),
            }
        except Exception:
            return {"status": "error", "entries": 0}

    def keys_by_prefix(self, prefix: str) -> list[str]:
        """Find all keys that start with a prefix (for document invalidation)."""
        if self._cache is None:
            return []
        try:
            # DiskCache doesn't support prefix scan natively
            # We iterate keys — fine for small-to-medium caches
            matching = []
            for key in self._cache:
                if isinstance(key, str) and key.startswith(prefix):
                    matching.append(key)
            return matching
        except Exception:
            return []
