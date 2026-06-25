from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional
from enum import Enum


class ConnectorType(str, Enum):
    SQLITE = "sqlite"
    CSV = "csv"
    EXCEL = "excel"
    POSTGRESQL = "postgresql"
    MYSQL = "mysql"


@dataclass
class ColumnInfo:
    name: str
    data_type: str
    nullable: bool = True
    is_primary_key: bool = False
    default_value: Optional[str] = None
    foreign_key: Optional[str] = None


@dataclass
class TableInfo:
    name: str
    columns: list = field(default_factory=list)
    row_count: Optional[int] = None
    schema_name: Optional[str] = None


@dataclass
class SchemaInfo:
    tables: list = field(default_factory=list)
    database_name: Optional[str] = None
    connector_type: Optional[str] = None
    duckdb_alias: Optional[str] = None  # The alias used in DuckDB ATTACH (e.g. "user_sqlite")



@dataclass
class QueryResult:
    columns: list
    rows: list
    row_count: int
    total_rows: Optional[int] = None
    execution_time_ms: float = 0.0
    query: str = ""


@dataclass
class WriteResult:
    """Result of a write (DML/DDL) operation."""
    affected_rows: int
    operation: str       # INSERT, UPDATE, DELETE, CREATE, ALTER, etc.
    success: bool
    message: str


class BaseConnector(ABC):
    connector_type: ConnectorType

    @abstractmethod
    async def connect(self, **kwargs) -> bool: ...

    @abstractmethod
    async def disconnect(self) -> None: ...

    @abstractmethod
    async def test_connection(self) -> bool: ...

    @abstractmethod
    async def get_schema(self) -> SchemaInfo: ...

    @abstractmethod
    async def execute_query(self, sql: str, page: int = 1, page_size: int = 50) -> QueryResult: ...

    @abstractmethod
    async def get_table_data(
        self, table_name: str, page: int = 1, page_size: int = 50,
        sort_column: Optional[str] = None, sort_order: str = "asc",
        filter_expr: Optional[str] = None,
    ) -> QueryResult: ...

    async def execute_write(self, sql: str) -> WriteResult:
        """
        Execute a write operation (DML/DDL).

        Default implementation raises NotImplementedError.
        Connectors that support writes should override this method.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} does not support write operations"
        )

    def get_attach_spec(self) -> Optional[dict]:
        """Return info to attach this source into a shared (federated) DuckDB
        session for cross-database joins, or None if not federatable."""
        return None

