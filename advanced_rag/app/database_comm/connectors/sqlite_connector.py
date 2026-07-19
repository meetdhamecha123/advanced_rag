import asyncio, time
import sqlite3 as stdlib_sqlite3
import re
from pathlib import Path
import duckdb
from loguru import logger
from app.database_comm.connectors.base_connector import (
    BaseConnector, ConnectorType, SchemaInfo, TableInfo, ColumnInfo, QueryResult, WriteResult,
    derive_sample_values, sample_settings,
)


class SQLiteConnector(BaseConnector):
    connector_type = ConnectorType.SQLITE

    def __init__(self):
        self._conn = None
        self._db_path = None
        self._alias = "user_sqlite"

    def get_attach_spec(self) -> dict:
        """Info for attaching this DB into a shared (federated) DuckDB session."""
        return {"type": "sqlite", "path": self._db_path, "default_alias": self._alias}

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
        # Verify the file is a readable SQLite DB via stdlib (read-only). This
        # avoids DuckDB's `SHOW ALL TABLES`, which parses every view/table DDL
        # and fails on non-DuckDB dialects (see get_schema).
        if not self._db_path:
            return False

        def _check():
            try:
                conn = stdlib_sqlite3.connect(f"file:{self._db_path}?mode=ro", uri=True)
                try:
                    conn.execute("SELECT 1 FROM sqlite_master LIMIT 1")
                    return True
                finally:
                    conn.close()
            except Exception as e:
                logger.error(f"SQLite test failed: {e}")
                return False

        return await asyncio.to_thread(_check)

    async def get_schema(self) -> SchemaInfo:
        if not self._db_path:
            raise RuntimeError("Not connected")

        db_path = self._db_path
        alias = self._alias
        # Per-column example values (governance-gated): one cheap LIMIT query per table,
        # distinct examples derived in memory. Off → no sample queries run at all.
        want_samples, sample_n = sample_settings()

        def _inspect():
            # Introspect with stdlib sqlite3 (read-only) instead of DuckDB's
            # `SHOW ALL TABLES`. DuckDB's SQLite scanner parses the DDL of every
            # table AND view, and chokes on non-DuckDB dialects — e.g. SQL-Server
            # `[bracketed]` identifiers inside views of databases converted from
            # SQL Server (northwind.db etc.), raising
            # `Parser Error: syntax error at or near "["`. Reading sqlite_master
            # and PRAGMAs directly is the native, dialect-agnostic path and never
            # fails on a view it can't parse.
            conn = stdlib_sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            try:
                cur = conn.cursor()
                cur.execute(
                    "SELECT name FROM sqlite_master "
                    "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' "
                    "ORDER BY name"
                )
                names = [r[0] for r in cur.fetchall()]

                tables = []
                for name in names:
                    # Foreign keys: from_col → "ref_table.ref_col"  (plan F13)
                    fk_map: dict[str, str] = {}
                    try:
                        cur.execute(f'PRAGMA foreign_key_list("{name}")')
                        for fk in cur.fetchall():
                            # cols: id, seq, table, from, to, on_update, on_delete, match
                            ref_table, from_col, to_col = fk[2], fk[3], fk[4]
                            if from_col and ref_table:
                                fk_map[from_col] = f"{ref_table}.{to_col}" if to_col else str(ref_table)
                    except Exception:
                        pass

                    columns = []
                    try:
                        cur.execute(f'PRAGMA table_info("{name}")')
                        for ci in cur.fetchall():
                            # cols: cid, name, type, notnull, dflt_value, pk
                            col_name = ci[1]
                            columns.append(ColumnInfo(
                                name=col_name,
                                data_type=(ci[2] or "TEXT"),
                                nullable=not bool(ci[3]),
                                is_primary_key=bool(ci[5]),
                                default_value=(str(ci[4]) if ci[4] is not None else None),
                                foreign_key=fk_map.get(col_name),
                            ))
                    except Exception as e:
                        logger.debug(f"Column introspection failed for {name}: {e}")

                    try:
                        count = cur.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
                    except Exception:
                        count = None

                    # Attach a few real distinct example values to each column.
                    if want_samples and columns:
                        try:
                            cur.execute(f'SELECT * FROM "{name}" LIMIT 20')
                            sample_rows = cur.fetchall()
                            if sample_rows:
                                order = [d[0] for d in cur.description]
                                samples = derive_sample_values(order, sample_rows, per_col=sample_n)
                                by_name = {c.name: c for c in columns}
                                for cname, vals in samples.items():
                                    if cname in by_name:
                                        by_name[cname].sample_values = vals
                        except Exception as e:
                            logger.debug(f"Sample-value fetch failed for {name}: {e}")

                    tables.append(TableInfo(
                        name=name, columns=columns, row_count=count, schema_name=alias,
                    ))
                return SchemaInfo(
                    tables=tables, database_name=db_path,
                    connector_type="sqlite", duckdb_alias=alias,
                )
            finally:
                conn.close()

        return await asyncio.to_thread(_inspect)

    @staticmethod
    def _quote_ident(ident: str) -> str:
        """Double-quote a SQLite identifier so names with spaces / reserved words
        ("Order Details", "Current Product List") are valid."""
        return '"' + str(ident).replace('"', '""') + '"'

    @staticmethod
    def _coerce_cell(v):
        """Make a cell value JSON-safe. BLOB columns (e.g. an image `Picture`)
        come back as raw bytes, which the REST response serializer tries to
        UTF-8 decode and fails on → the whole row disappears. Represent binary
        as a compact, readable placeholder so the row still renders."""
        if isinstance(v, (bytes, bytearray, memoryview)):
            return f"<BLOB {len(bytes(v))} bytes>"
        return v

    async def execute_query(self, sql: str, page: int = 1, page_size: int = 50) -> QueryResult:
        # Reads run on the native sqlite3 engine (read-only), NOT DuckDB. DuckDB's
        # SQLite scanner re-parses table/view DDL and fails on non-DuckDB dialects
        # (SQL-Server `[brackets]` inside views) and on unquoted spaced names.
        # Native sqlite3 reads its own tables and views perfectly. Still paginated:
        # only `page_size` rows are fetched, never the whole table.
        if not self._db_path:
            raise RuntimeError("Not connected")

        def _run():
            # Strip the federation/DuckDB alias prefix (e.g. "user_sqlite.") —
            # native sqlite3 has no attached alias.
            clean = re.sub(rf"\b{re.escape(self._alias)}\.", "", sql, flags=re.IGNORECASE)
            start = time.perf_counter()
            pg_sql = clean if "LIMIT" in clean.upper() else f"{clean} LIMIT {page_size} OFFSET {(page-1)*page_size}"
            conn = stdlib_sqlite3.connect(f"file:{self._db_path}?mode=ro", uri=True)
            try:
                r = conn.execute(pg_sql)
                cols = [d[0] for d in r.description] if r.description else []
                rows = [[self._coerce_cell(c) for c in row] for row in r.fetchall()]
                ms = (time.perf_counter() - start) * 1000
                try:
                    total = conn.execute(f"SELECT COUNT(*) FROM ({clean}) AS _s").fetchone()[0]
                except Exception:
                    total = None
                return QueryResult(columns=cols, rows=rows, row_count=len(rows),
                                   total_rows=total, execution_time_ms=round(ms, 2), query=pg_sql)
            finally:
                conn.close()
        return await asyncio.to_thread(_run)

    async def get_table_data(self, table_name: str, page: int = 1, page_size: int = 50,
        sort_column=None, sort_order: str = "asc", filter_expr=None) -> QueryResult:
        # Paginated browse on native sqlite3: fetch ONLY the current page (LIMIT/
        # OFFSET) — never the whole table — and get the row total via a separate
        # COUNT(*). Identifiers are quoted so spaced names and views work.
        if not self._db_path:
            raise RuntimeError("Not connected")

        tbl = self._quote_ident(table_name)
        where = f" WHERE {filter_expr}" if filter_expr else ""
        order = ""
        if sort_column:
            order = f" ORDER BY {self._quote_ident(sort_column)} {'DESC' if sort_order.lower() == 'desc' else 'ASC'}"
        offset = (page - 1) * page_size

        def _run():
            conn = stdlib_sqlite3.connect(f"file:{self._db_path}?mode=ro", uri=True)
            try:
                start = time.perf_counter()
                page_sql = f"SELECT * FROM {tbl}{where}{order} LIMIT {page_size} OFFSET {offset}"
                r = conn.execute(page_sql)
                cols = [d[0] for d in r.description] if r.description else []
                rows = [[self._coerce_cell(c) for c in row] for row in r.fetchall()]
                ms = (time.perf_counter() - start) * 1000
                # Row total for the pager — a COUNT only, loads no row data.
                try:
                    total = conn.execute(f"SELECT COUNT(*) FROM {tbl}{where}").fetchone()[0]
                except Exception:
                    total = None
                return QueryResult(columns=cols, rows=rows, row_count=len(rows),
                                   total_rows=total, execution_time_ms=round(ms, 2), query=page_sql)
            finally:
                conn.close()
        return await asyncio.to_thread(_run)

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

