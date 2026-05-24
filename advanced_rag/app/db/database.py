"""
Async SQLAlchemy database setup using SQLite + aiosqlite.
Stores document metadata (id, name, size, type, status, timestamps).
"""

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
import sqlalchemy

from app.config.settings import get_settings

settings = get_settings()

# ─── Engine ──────────────────────────────────────────────────────────────────
engine = create_async_engine(
    settings.database_url,
    echo=settings.debug,
    future=True,
    connect_args={"check_same_thread": False},
)

# ─── Session factory ─────────────────────────────────────────────────────────
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


# ─── Base model ──────────────────────────────────────────────────────────────
class Base(DeclarativeBase):
    pass


# ─── Lifecycle helpers ───────────────────────────────────────────────────────
async def init_db() -> None:
    """
    Create all tables on startup.

    Schema migrations are now managed by Alembic (``alembic upgrade head``).
    This function only handles initial table creation for fresh databases.
    For existing databases, run migrations via:
        docker exec rag_api alembic upgrade head
    """
    from app.db import models  # noqa: F401 — register models
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Enable WAL journal mode for better concurrent access
        # (required when running multiple uvicorn workers against SQLite)
        await conn.execute(sqlalchemy.text("PRAGMA journal_mode=WAL"))
        await conn.execute(sqlalchemy.text("PRAGMA busy_timeout=5000"))


async def close_db() -> None:
    """Dispose engine on shutdown."""
    await engine.dispose()


async def get_db_session():
    """Async generator for DB sessions — used in FastAPI Depends()."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
