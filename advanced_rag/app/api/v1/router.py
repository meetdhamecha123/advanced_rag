from fastapi import APIRouter
from app.api.v1.endpoints import (
    health, documents, query, cache, chat,
    analytics, ws_chat, monitoring, database, orchestration,
    integrations, mcp, agent, graphrag, app_config, agent_sessions, auth,
)

router = APIRouter()
router.include_router(auth.router)          # Login — email + password → JWT
router.include_router(health.router)
router.include_router(documents.router)
router.include_router(query.router)
router.include_router(cache.router)
router.include_router(chat.router)
router.include_router(analytics.router)
router.include_router(ws_chat.router)
router.include_router(monitoring.router)
router.include_router(database.router)
router.include_router(orchestration.router)   # Phase 4 — observability
router.include_router(integrations.router)    # MCP Phase 2 — OAuth integrations
router.include_router(mcp.router)             # MCP Phase 2 — tool execution
router.include_router(agent.router)           # Unified Agent — RAG answer + MCP action
router.include_router(graphrag.router)        # GraphRAG — knowledge-graph build + query
router.include_router(app_config.router)      # Settings — runtime config (reasoning + research budget)
router.include_router(agent_sessions.router)  # Agent Sessions — persistent chat history (SQLite)

