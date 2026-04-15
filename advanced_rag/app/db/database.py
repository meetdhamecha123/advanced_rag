"""
Async SQLAlchemy database setup using SQLite + aiosqlite.
Stores document metadata (id, name, size, type, status, timestamps).
"""

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase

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
    """Create all tables on startup. Also runs safe migrations for new columns."""
    from app.db import models  # noqa: F401 — register models
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Safe migration: add new columns if they don't exist (SQLite)
        migrations = [
            ("documents", "chunks_completed", "INTEGER DEFAULT 0"),
            ("documents", "total_chunks", "INTEGER"),
            ("chat_sessions", "document_ids_json", "TEXT"),
        ]
        for table, col, definition in migrations:
            try:
                await conn.exec_driver_sql(
                    f"ALTER TABLE {table} ADD COLUMN {col} {definition}"
                )
            except Exception:
                pass  # Column already exists — ignore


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
