import asyncio, time
import sqlite3 as stdlib_sqlite3
import re
from pathlib import Path
import duckdb
from loguru import logger
from app.database_comm.connectors.base_connector import (
    BaseConnector, ConnectorType, SchemaInfo, TableInfo, ColumnInfo, QueryResult, WriteResult,
)


class SQLiteConnector(BaseConnector):
    connector_type = ConnectorType.SQLITE

    def __init__(self):
        self._conn = None
        self._db_path = None
        self._alias = "user_sqlite"

    async def connect(self, **kwargs) -> bool:
        file_path: str = kwargs.get("file_path") or kwargs.get("database", "")
        if not file_path:
            raise ValueError("SQLiteConnector.connect() requires 'file_path' in kwargs")
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"SQLite file not found: {file_path}")
        self._db_path = str(path.resolve())

        def _attach():
            conn = duckdb.connect(":memory:")
            conn.install_extension("sqlite")
            conn.load_extension("sqlite")
            conn.execute(f"ATTACH '{self._db_path}' AS {self._alias} (TYPE SQLITE, READ_ONLY)")
            return conn

        self._conn = await asyncio.to_thread(_attach)
        logger.info(f"SQLite attached: {path.name}")
        return True

    async def disconnect(self):
        if self._conn:
            await asyncio.to_thread(self._conn.close)
            self._conn = None

    async def test_connection(self) -> bool:
        if not self._conn:
            return False
        try:
            await asyncio.to_thread(self._conn.execute, "SHOW ALL TABLES")
            return True
        except Exception as e:
            logger.error(f"SQLite test failed: {e}")
            return False

    async def get_schema(self) -> SchemaInfo:
        if not self._conn:
            raise RuntimeError("Not connected")

        alias = self._alias

        def _inspect():
            # SHOW ALL TABLES returns: (database, schema, table, col_names[], col_types[], temporary)
            all_tables = self._conn.execute("SHOW ALL TABLES").fetchall()
            db_tables = [row for row in all_tables if row[0] == alias]

            tables = []
            for row in db_tables:
                table_name = row[2]
                col_names = row[3]
                col_types = row[4]
                columns = [ColumnInfo(name=n, data_type=t) for n, t in zip(col_names, col_types)]
                try:
                    count = self._conn.execute(
                        f"SELECT COUNT(*) FROM {alias}.{table_name}"
                    ).fetchone()[0]
                except Exception:
                    count = None
                tables.append(TableInfo(
                    name=table_name, columns=columns,
                    row_count=count, schema_name=alias,
                ))
            return SchemaInfo(tables=tables, database_name=self._db_path, connector_type="sqlite", duckdb_alias=self._alias)

        return await asyncio.to_thread(_inspect)

    async def execute_query(self, sql: str, page: int = 1, page_size: int = 50) -> QueryResult:
        if not self._conn:
            raise RuntimeError("Not connected")
        def _run():
            start = time.perf_counter()
            pg_sql = sql if "LIMIT" in sql.upper() else f"{sql} LIMIT {page_size} OFFSET {(page-1)*page_size}"
            r = self._conn.execute(pg_sql)
            cols = [d[0] for d in r.description]
            rows = [list(row) for row in r.fetchall()]
            ms = (time.perf_counter()-start)*1000
            try:
                total = self._conn.execute(f"SELECT COUNT(*) FROM ({sql}) AS _s").fetchone()[0]
            except Exception:
                total = None
            return QueryResult(columns=cols, rows=rows, row_count=len(rows), total_rows=total, execution_time_ms=round(ms,2), query=pg_sql)
        return await asyncio.to_thread(_run)

    async def get_table_data(self, table_name: str, page: int = 1, page_size: int = 50,
        sort_column=None, sort_order: str = "asc", filter_expr=None) -> QueryResult:
        sql = f"SELECT * FROM {self._alias}.{table_name}"
        if filter_expr:
            sql += f" WHERE {filter_expr}"
        if sort_column:
            sql += f" ORDER BY {sort_column} {'DESC' if sort_order.lower()=='desc' else 'ASC'}"
        return await self.execute_query(sql, page, page_size)

    async def execute_write(self, sql: str) -> WriteResult:
        """
        Execute a write operation (DML/DDL) against the SQLite database.

        DuckDB's SQLite scanner attaches in READ_ONLY mode, so we use
        Python's stdlib sqlite3 for writes, then re-attach in DuckDB
        so subsequent reads reflect the changes.
        """
        if not self._db_path:
            raise RuntimeError("Not connected — no database path")

        def _write():
            # Strip the DuckDB alias prefix from the SQL
            # e.g., "INSERT INTO user_sqlite.albums" → "INSERT INTO albums"
            clean_sql = re.sub(
                rf"\b{re.escape(self._alias)}\.", "", sql,
                flags=re.IGNORECASE,
            )

            conn = stdlib_sqlite3.connect(self._db_path)
            try:
                cursor = conn.execute(clean_sql)
                conn.commit()
                affected = cursor.rowcount
                # Detect the operation type
                operation = clean_sql.strip().split()[0].upper()
                return WriteResult(
                    affected_rows=max(affected, 0),
                    operation=operation,
                    success=True,
                    message=f"{operation} completed: {max(affected, 0)} row(s) affected",
                )
            except Exception as e:
                conn.rollback()
                raise RuntimeError(f"SQLite write failed: {e}") from e
            finally:
                conn.close()

        result = await asyncio.to_thread(_write)

        # Re-attach in DuckDB to refresh the schema/data cache
        await self._reattach()

        return result

    async def _reattach(self) -> None:
        """
        Detach and re-attach the SQLite database in DuckDB.
        This refreshes DuckDB's view of the data after a write operation.
        """
        if not self._conn or not self._db_path:
            return

        def _do_reattach():
            try:
                self._conn.execute(f"DETACH {self._alias}")
            except Exception:
                pass  # May fail if not attached
            self._conn.execute(
                f"ATTACH '{self._db_path}' AS {self._alias} (TYPE SQLITE, READ_ONLY)"
            )

        await asyncio.to_thread(_do_reattach)
        logger.debug(f"Re-attached SQLite: {self._alias}")

