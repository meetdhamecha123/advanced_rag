"""
Aggregates all v1 routers into a single APIRouter.
Add new endpoint modules here as they are implemented.
"""

from fastapi import APIRouter

from app.api.v1.endpoints import (
    health, documents, query, cache, chat,
    analytics, ws_chat, monitoring,
)

router = APIRouter()

router.include_router(health.router)
router.include_router(documents.router)
router.include_router(query.router)
router.include_router(cache.router)
router.include_router(chat.router)
router.include_router(analytics.router)
router.include_router(ws_chat.router)
router.include_router(monitoring.router)
