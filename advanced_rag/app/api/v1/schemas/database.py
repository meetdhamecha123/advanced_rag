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
