# MCP Tool Integration — Technical Implementation Reference

> Full implementation guide for integrating MCP (Model Context Protocol) tools  
> into the Advanced RAG System.

---

## Directory Structure (New Files)

```
app/
├── integrations/                    # ← NEW: All MCP/workspace integrations
│   ├── __init__.py
│   ├── oauth/                       # OAuth2 token management
│   │   ├── __init__.py
│   │   ├── token_store.py           # Fernet-encrypted token persistence
│   │   ├── google_oauth.py          # Google OAuth2 flow
│   │   ├── slack_oauth.py           # Slack OAuth2 flow
│   │   ├── token_refresher.py       # Background token refresh
│   │   └── scopes.py                # Scope definitions + incremental consent
│   │
│   ├── providers/                   # MCP tool providers
│   │   ├── __init__.py
│   │   ├── base.py                  # Abstract MCPProvider interface
│   │   ├── gmail/
│   │   │   ├── __init__.py
│   │   │   ├── client.py            # Gmail API wrapper (async httpx)
│   │   │   └── tools.py             # MCP tool definitions
│   │   ├── drive/
│   │   │   ├── __init__.py
│   │   │   ├── client.py            # Drive API wrapper
│   │   │   └── tools.py
│   │   ├── docs/
│   │   │   ├── __init__.py
│   │   │   ├── client.py
│   │   │   └── tools.py
│   │   ├── sheets/
│   │   │   ├── __init__.py
│   │   │   ├── client.py
│   │   │   └── tools.py
│   │   └── slack/
│   │       ├── __init__.py
│   │       ├── client.py
│   │       └── tools.py
│   │
│   └── mcp/                         # MCP protocol layer
│       ├── __init__.py
│       ├── orchestrator.py          # MCP workflow orchestrator
│       ├── confirmation_gate.py     # Human-in-the-loop confirmation
│       ├── action_classifier.py     # READ_ONLY / WRITE / DESTRUCTIVE
│       └── execution_store.py       # Execution state persistence
│
├── api/v1/endpoints/
│   ├── integrations.py              # ← NEW: OAuth callbacks, connection mgmt
│   └── mcp.py                       # ← NEW: MCP execute, confirm, status
│
├── tools/
│   └── tool_manifest.json           # ← EXTEND: Add MCP tool entries
│
├── db/
│   └── models.py                    # ← EXTEND: Add OAuth token models
│
└── config/
    └── settings.py                  # ← EXTEND: Add OAuth client IDs/secrets
```

---

## Core Interfaces

### 1. Abstract MCP Provider

```python
# app/integrations/providers/base.py

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional


class ActionSafety(Enum):
    """Classification of action risk level."""
    READ_ONLY = "read_only"           # Auto-execute (search, list, read)
    WRITE_SAFE = "write_safe"         # Auto-execute (draft, create temp)
    WRITE_DESTRUCTIVE = "write"       # Requires confirmation (send, delete)
    IRREVERSIBLE = "irreversible"     # Double confirmation (permanent delete)


@dataclass
class MCPToolResult:
    """Standardized result from any MCP tool execution."""
    success: bool
    data: Any = None
    error: Optional[str] = None
    provider: str = ""
    action: str = ""
    metadata: dict = None


class MCPProvider(ABC):
    """Abstract base for all MCP tool providers (Gmail, Drive, etc.)."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """e.g., 'gmail', 'drive', 'slack'"""

    @property
    @abstractmethod
    def required_scopes(self) -> list[str]:
        """OAuth scopes needed for this provider."""

    @abstractmethod
    async def execute(
        self,
        action: str,
        params: dict,
        access_token: str,
    ) -> MCPToolResult:
        """Execute an action with the given parameters."""

    @abstractmethod
    def get_action_safety(self, action: str) -> ActionSafety:
        """Classify the safety level of an action."""

    @abstractmethod
    def list_actions(self) -> list[dict]:
        """List all available actions with their schemas."""
```

### 2. OAuth2 Token Store

```python
# app/integrations/oauth/token_store.py

from cryptography.fernet import Fernet
from sqlalchemy.ext.asyncio import AsyncSession


class TokenStore:
    """
    Encrypted OAuth2 token storage.
    
    Tokens are encrypted with Fernet (AES-128-CBC) before persistence.
    Each user has isolated token storage — no cross-user access possible.
    """

    def __init__(self, encryption_key: str):
        self._fernet = Fernet(encryption_key.encode())

    async def store_tokens(
        self,
        user_id: str,
        provider: str,  # "google", "slack"
        access_token: str,
        refresh_token: str,
        expires_at: float,
        scopes: list[str],
        db: AsyncSession,
    ) -> None:
        """Encrypt and store OAuth tokens for a user."""

    async def get_tokens(
        self,
        user_id: str,
        provider: str,
        db: AsyncSession,
    ) -> dict | None:
        """Retrieve and decrypt tokens. Returns None if not found."""

    async def refresh_if_needed(
        self,
        user_id: str,
        provider: str,
        db: AsyncSession,
    ) -> str:
        """Return a valid access token, refreshing if expired."""

    async def revoke(
        self,
        user_id: str,
        provider: str,
        db: AsyncSession,
    ) -> None:
        """Revoke tokens and delete from storage."""
```

### 3. Confirmation Gate

```python
# app/integrations/mcp/confirmation_gate.py

import asyncio
from dataclasses import dataclass
from typing import Optional


@dataclass
class PendingConfirmation:
    """A paused action waiting for user confirmation."""
    execution_id: str
    action: str
    provider: str
    params: dict
    description: str         # Human-readable: "Send email to finance@co.com"
    safety_level: str        # "write", "irreversible"
    created_at: float
    confirmed: Optional[bool] = None
    _event: asyncio.Event = None

    def __post_init__(self):
        self._event = asyncio.Event()


class ConfirmationGate:
    """
    Human-in-the-loop confirmation for dangerous actions.
    
    Flow:
    1. Orchestrator hits a WRITE action
    2. Gate pauses execution and sends SSE to frontend
    3. Frontend shows confirmation modal
    4. User confirms/rejects
    5. Gate resumes or cancels execution
    """

    def __init__(self):
        self._pending: dict[str, PendingConfirmation] = {}

    async def request_confirmation(
        self,
        execution_id: str,
        action: str,
        provider: str,
        params: dict,
        description: str,
        safety_level: str,
        timeout_seconds: float = 300,  # 5 min timeout
    ) -> bool:
        """
        Pause execution and wait for user confirmation.
        
        Returns True if confirmed, False if rejected or timed out.
        """

    def confirm(self, execution_id: str) -> None:
        """User confirmed the action."""

    def reject(self, execution_id: str) -> None:
        """User rejected the action."""

    def get_pending(self, execution_id: str) -> PendingConfirmation | None:
        """Get pending confirmation details for the frontend."""
```

### 4. MCP Orchestrator

```python
# app/integrations/mcp/orchestrator.py

from app.orchestration.task_planner import TaskPlanner, TaskGraph
from app.orchestration.executor import WaveExecutor
from app.integrations.mcp.confirmation_gate import ConfirmationGate
from app.integrations.providers.base import ActionSafety


class MCPOrchestrator:
    """
    Extends WaveExecutor with MCP-specific features:
    - Confirmation gate for write actions
    - OAuth token injection
    - Cross-provider workflow chaining
    - SSE progress streaming
    """

    def __init__(self):
        self._planner = TaskPlanner()
        self._executor = WaveExecutor()
        self._gate = ConfirmationGate()

    async def execute_workflow(
        self,
        workflow_plan: list[dict],  # [{"action": "search_drive", "params": {...}}, ...]
        user_id: str,
        stream_callback=None,  # SSE callback for progress
    ) -> dict:
        """
        Execute a multi-step MCP workflow with confirmation gates.
        
        Steps:
        1. Build DAG from workflow plan
        2. For each step:
           a. If READ_ONLY → auto-execute
           b. If WRITE → pause for confirmation
           c. Stream progress via SSE
        3. Return execution results
        """
```

---

## Tool Manifest Extensions

Add these entries to your existing `tool_manifest.json`:

```json
{
  "tools": [
    // ... existing tools (rag_retrieval, semantic_cache, etc.) ...

    {
      "tool_id": "gmail_read",
      "action": "READ_EMAIL",
      "service": "gmail",
      "description": "Read, search, and fetch emails from Gmail inbox",
      "module": "app.integrations.providers.gmail.tools",
      "class": "GmailReadTool",
      "entry_method": "execute",
      "tags": ["email", "gmail", "read", "search", "inbox", "unread"],
      "auth_required": true,
      "timeout_ms": 15000
    },
    {
      "tool_id": "gmail_send",
      "action": "SEND_EMAIL",
      "service": "gmail",
      "description": "Draft, send, reply, and forward emails via Gmail",
      "module": "app.integrations.providers.gmail.tools",
      "class": "GmailSendTool",
      "entry_method": "execute",
      "tags": ["email", "gmail", "send", "draft", "reply", "forward"],
      "auth_required": true,
      "timeout_ms": 30000
    },
    {
      "tool_id": "drive_files",
      "action": "MANAGE_DRIVE",
      "service": "drive",
      "description": "Search, read, upload, download, and manage Google Drive files",
      "module": "app.integrations.providers.drive.tools",
      "class": "DriveTool",
      "entry_method": "execute",
      "tags": ["drive", "file", "upload", "download", "search", "folder"],
      "auth_required": true,
      "timeout_ms": 30000
    },
    {
      "tool_id": "sheets_data",
      "action": "MANAGE_SHEETS",
      "service": "sheets",
      "description": "Read, write, update, and append data in Google Sheets",
      "module": "app.integrations.providers.sheets.tools",
      "class": "SheetsTool",
      "entry_method": "execute",
      "tags": ["sheets", "spreadsheet", "data", "row", "column", "table"],
      "auth_required": true,
      "timeout_ms": 20000
    },
    {
      "tool_id": "docs_content",
      "action": "MANAGE_DOCS",
      "service": "docs",
      "description": "Read, create, and edit Google Docs documents",
      "module": "app.integrations.providers.docs.tools",
      "class": "DocsTool",
      "entry_method": "execute",
      "tags": ["docs", "document", "create", "edit", "write"],
      "auth_required": true,
      "timeout_ms": 20000
    },
    {
      "tool_id": "slack_messaging",
      "action": "SLACK_MESSAGE",
      "service": "slack",
      "description": "Send messages, post files, and manage Slack channels",
      "module": "app.integrations.providers.slack.tools",
      "class": "SlackTool",
      "entry_method": "execute",
      "tags": ["slack", "message", "channel", "post", "notify", "file"],
      "auth_required": true,
      "timeout_ms": 15000
    }
  ]
}
```

---

## API Endpoints (New)

### Integration Management

```
POST   /api/v1/integrations/connect/{provider}     → Start OAuth flow
GET    /api/v1/integrations/callback/{provider}     → OAuth callback
GET    /api/v1/integrations/status                  → List connected providers
DELETE /api/v1/integrations/disconnect/{provider}    → Revoke + delete tokens
```

### MCP Execution

```
POST   /api/v1/mcp/execute                          → Execute workflow from prompt
GET    /api/v1/mcp/status/{execution_id}             → Get execution status
POST   /api/v1/mcp/confirm/{execution_id}            → Confirm pending action
POST   /api/v1/mcp/cancel/{execution_id}             → Cancel pending action
GET    /api/v1/mcp/history                           → Execution history (audit log)
```

---

## Database Models (New)

```python
# Add to app/db/models.py

class OAuthToken(Base):
    __tablename__ = "oauth_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(100), index=True)
    provider: Mapped[str] = mapped_column(String(50))  # "google", "slack"
    access_token_encrypted: Mapped[str] = mapped_column(Text)
    refresh_token_encrypted: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[float] = mapped_column(Float)
    scopes: Mapped[str] = mapped_column(Text)  # JSON list
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(onupdate=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint("user_id", "provider", name="uq_user_provider"),
    )


class MCPExecution(Base):
    __tablename__ = "mcp_executions"

    id: Mapped[int] = mapped_column(primary_key=True)
    execution_id: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    user_id: Mapped[str] = mapped_column(String(100), index=True)
    prompt: Mapped[str] = mapped_column(Text)
    workflow_plan: Mapped[str] = mapped_column(Text)  # JSON
    status: Mapped[str] = mapped_column(String(20))  # pending, running, completed, failed
    result: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(timezone.utc))
    completed_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)


class MCPAuditLog(Base):
    __tablename__ = "mcp_audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    execution_id: Mapped[str] = mapped_column(String(50), index=True)
    user_id: Mapped[str] = mapped_column(String(100), index=True)
    provider: Mapped[str] = mapped_column(String(50))
    action: Mapped[str] = mapped_column(String(100))
    params_hash: Mapped[str] = mapped_column(String(64))  # SHA256 of params (no raw data)
    confirmed: Mapped[bool] = mapped_column(default=False)
    result_status: Mapped[str] = mapped_column(String(20))
    timestamp: Mapped[datetime] = mapped_column(default=lambda: datetime.now(timezone.utc))
```

---

## Settings Extensions

```python
# Add to app/config/settings.py

# ── Google OAuth2 ──────────────────────────────────────
google_client_id: str = ""
google_client_secret: str = ""
google_redirect_uri: str = "http://localhost:8000/api/v1/integrations/callback/google"

# ── Slack OAuth2 ───────────────────────────────────────
slack_client_id: str = ""
slack_client_secret: str = ""
slack_redirect_uri: str = "http://localhost:8000/api/v1/integrations/callback/slack"

# ── Token Encryption ──────────────────────────────────
oauth_encryption_key: str = ""  # Fernet key for token encryption

# ── MCP Config ─────────────────────────────────────────
mcp_confirmation_timeout_seconds: int = 300  # 5 min timeout for confirmations
mcp_max_workflow_steps: int = 10             # Max steps in a single workflow
```

---

## Implementation Priority

```
Phase 1 (Week 1-3):  Gmail read-only + OAuth2 + TokenStore
Phase 2 (Week 3-5):  Confirmation Gate + Gmail write + MCP Orchestrator  
Phase 3 (Week 5-8):  Drive + Docs + Sheets
Phase 4 (Week 8-10): Slack
Phase 5 (Week 10-12): MCP Server mode (expose RAG to external AI tools)
Phase 6 (Ongoing):   Enterprise features (RBAC, audit, multi-tenant)
```
