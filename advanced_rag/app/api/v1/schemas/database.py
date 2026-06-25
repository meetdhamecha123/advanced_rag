from typing import Optional, Any
from pydantic import BaseModel, Field


class ConnectionCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    connector_type: str
    file_path: Optional[str] = None
    host: Optional[str] = None
    port: Optional[int] = None
    database: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    ssl: bool = False


class ConnectionResponse(BaseModel):
    id: str
    name: str
    connector_type: str
    created_at: str
    file_path: Optional[str] = None
    host: Optional[str] = None
    port: Optional[int] = None
    database: Optional[str] = None
    username: Optional[str] = None
    ssl: bool = False
    is_active: bool = False


class ConnectionListResponse(BaseModel):
    connections: list[ConnectionResponse]
    total: int


class ConnectionTestResponse(BaseModel):
    connection_id: str
    success: bool
    message: str


class ColumnSchema(BaseModel):
    name: str
    data_type: str
    nullable: bool = True
    is_primary_key: bool = False
    default_value: Optional[str] = None
    foreign_key: Optional[str] = None


class TableSchema(BaseModel):
    name: str
    columns: list[ColumnSchema]
    row_count: Optional[int] = None


class SchemaResponse(BaseModel):
    connection_id: str
    database_name: Optional[str] = None
    connector_type: Optional[str] = None
    tables: list[TableSchema]


class QueryRequest(BaseModel):
    connection_id: str
    query: str = Field(..., min_length=1, max_length=4096)
    is_natural_language: bool = False
    page: int = Field(1, ge=1)
    page_size: int = Field(50, ge=1, le=500)


class QueryResultResponse(BaseModel):
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    total_rows: Optional[int] = None
    execution_time_ms: float
    query: str
    page: int = 1
    page_size: int = 50


class FileUploadResponse(BaseModel):
    connection_id: str
    name: str
    connector_type: str
    tables: list[TableSchema]
    message: str


# ── Confirmation Workflow Schemas ─────────────────────────────────────────────


class ConfirmationRequest(BaseModel):
    """User's decision on a pending DML/DDL operation."""
    confirmation_id: str
    action: str = Field(..., pattern=r"^(execute|cancel|edit)$")
    edited_sql: Optional[str] = None
    # Resilience: the client echoes back the SQL + connection so the operation
    # still executes if the in-memory pending state was lost (server reload,
    # TTL expiry, or a different worker). The SQL is re-validated server-side.
    sql: Optional[str] = None
    connection_ids: Optional[list[str]] = None
    session_id: Optional[str] = None


class IntentResponse(BaseModel):
    """Intent detection result."""
    intent: str          # READ, DML, DDL, ADMIN
    operation: str       # SELECT, INSERT, UPDATE, DELETE, etc.
    risk_level: str      # safe, low, medium, high, critical
    summary: str
    requires_confirmation: bool = False


class SafetyAnalysisResponse(BaseModel):
    """Safety analysis of a SQL operation."""
    operation: str
    target_tables: list[str] = []
    risk_level: str
    estimated_affected_rows: Optional[int] = None
    warnings: list[str] = []
    is_safe: bool = True


class ConfirmationResponse(BaseModel):
    """Result of executing a confirmed operation."""
    success: bool
    confirmation_id: str
    action: str
    results: Optional[QueryResultResponse] = None
    answer: Optional[str] = None
    error: Optional[str] = None

