"""
Qdrant client — async singleton.
Supports two modes:
  - Local file storage (default, for local development)
  - Remote HTTP server (for Docker / production with separate Qdrant container)

Mode is determined by QDRANT_HOST env var:
  - If QDRANT_HOST is set → connect via HTTP to that host
  - Otherwise → use local file storage at QDRANT_PATH
"""

from typing import Optional
from loguru import logger

from qdrant_client import AsyncQdrantClient
from app.config.settings import get_settings


class QdrantConnection:
    """
    Singleton async Qdrant client.
    Auto-selects local file vs remote HTTP based on QDRANT_HOST setting.
    """

    _instance: Optional["QdrantConnection"] = None
    _client: Optional[AsyncQdrantClient] = None

    def __new__(cls) -> "QdrantConnection":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    async def get_client(self) -> AsyncQdrantClient:
        """Get or create the async Qdrant client."""
        if self._client is None:
            settings = get_settings()

            if settings.qdrant_host:
                # ── Remote mode (Docker / production) ────────────────────
                logger.info(
                    f"Connecting to Qdrant server: "
                    f"{settings.qdrant_host}:{settings.qdrant_port}"
                )
                self._client = AsyncQdrantClient(
                    host=settings.qdrant_host,
                    port=settings.qdrant_port,
                    grpc_port=6334,
                    prefer_grpc=settings.qdrant_use_grpc,
                )
            else:
                # ── Local file mode (development) ─────────────────────────
                logger.info(f"Connecting to Qdrant local storage: {settings.qdrant_path}")
                self._client = AsyncQdrantClient(path=settings.qdrant_path)

            logger.info("Qdrant client connected")

        return self._client

    async def close(self) -> None:
        """Close the Qdrant connection."""
        if self._client:
            await self._client.close()
            self._client = None
            logger.info("Qdrant client closed")

    @property
    def is_connected(self) -> bool:
        return self._client is not None


# Module-level convenience function
async def get_qdrant_client() -> AsyncQdrantClient:
    """Get the singleton Qdrant client."""
    conn = QdrantConnection()
    return await conn.get_client()
