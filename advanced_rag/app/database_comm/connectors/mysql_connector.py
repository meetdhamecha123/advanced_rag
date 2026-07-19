import asyncio, os, time, re, threading
from pathlib import Path
import duckdb
from loguru import logger
from app.database_comm.connectors.base_connector import (
    BaseConnector, ConnectorType, SchemaInfo, TableInfo, ColumnInfo, QueryResult, WriteResult,
    derive_sample_values, sample_settings,
)


def _running_in_docker() -> bool:
    """Best-effort detection of whether this process runs inside a container."""
    if os.environ.get("RUNNING_IN_DOCKER", "").lower() in ("1", "true", "yes"):
        return True
    if Path("/.dockerenv").exists():
        return True
    try:
        return "docker" in Path("/proc/1/cgroup").read_text()
    except Exception:
        return False


def _resolve_host(host: str) -> str:
    """Inside a container, ``localhost`` points at the container itself, not the
    host machine. Rewrite loopback hosts to ``host.docker.internal`` so the
    backend can reach a MySQL server running on the user's machine."""
    if host in ("localhost", "127.0.0.1", "::1") and _running_in_docker():
        logger.info(f"Docker detected — rewriting MySQL host '{host}' → 'host.docker.internal'")
        return "host.docker.internal"
    return host


class MySQLConnector(BaseConnector):
    """Read + write MySQL/MariaDB connector built on DuckDB's ``mysql`` extension.

    The MySQL database is ATTACHed into an in-memory DuckDB connection, exactly
    like :class:`SQLiteConnector`. Tables are addressed as ``<alias>.<table>``.
    DuckDB's mysql extension pushes DML (INSERT/UPDATE/DELETE/DDL) down to the
    live MySQL server, so reads and writes share a single connection.
    """

    connector_type = ConnectorType.MYSQL

    def __init__(self):
        self._conn = None
        self._alias = "user_mysql"
        self._database = None
        self._dsn = None
        # A DuckDB connection object is NOT thread-safe: concurrent native calls
        # into the same handle (e.g. the chat stream querying while the sidebar
        # polls schema/row-counts on the same connector) race at the C level and
        # can crash the whole process — the client then sees a "network error"
        # and every in-flight request fails at once. Since every op runs in its
        # own threadpool thread (asyncio.to_thread), we serialize all access to
        # `self._conn` through this lock. Helpers that already run under it
        # (_mysql_query / _mysql_exec) must NOT re-acquire (non-reentrant).
        self._lock = threading.Lock()

    def _call_locked(self, fn):
        """Run `fn` while holding the connection lock, in the calling thread.

        Used as the `asyncio.to_thread` target so the lock is acquired inside the
        worker thread that actually touches DuckDB, serializing native access."""
        with self._lock:
            return fn()

    def get_attach_spec(self) -> dict:
        """Info for attaching this DB into a shared (federated) DuckDB session."""
        return {"type": "mysql", "dsn": self._dsn, "database": self._database,
                "default_alias": self._alias}

    # ── connection lifecycle ──────────────────────────────────────────────
    async def connect(self, **kwargs) -> bool:
        host = _resolve_host(str(kwargs.get("host") or "localhost"))
        port = int(kwargs.get("port") or 3306)
        database = kwargs.get("database") or kwargs.get("file_path")
        username = kwargs.get("username") or "root"
        password = kwargs.get("password") or ""
        ssl = bool(kwargs.get("ssl"))

        if not database:
            raise ValueError("MySQLConnector.connect() requires a 'database' name")
        self._database = database

        # DuckDB MySQL DSN is a space-separated key=value string, so values that
        # contain spaces would corrupt it. Reject them with a clear message.
        for label, val in (("password", password), ("username", username), ("database", database)):
            if isinstance(val, str) and (" " in val or "'" in val):
                raise ValueError(f"MySQL {label} contains unsupported characters (space or quote)")

        dsn_parts = [
            f"host={host}",
            f"port={port}",
            f"user={username}",
            f"database={database}",
        ]
        if password:
            dsn_parts.append(f"password={password}")
        dsn_parts.append(f"ssl_mode={'required' if ssl else 'preferred'}")
        dsn = " ".join(dsn_parts)
        self._dsn = dsn

        def _attach():
            conn = duckdb.connect(":memory:")
            try:
                conn.load_extension("mysql")
            except Exception:
                conn.install_extension("mysql")
                conn.load_extension("mysql")
            # No READ_ONLY: the user opted into write support.
            conn.execute(f"ATTACH '{dsn}' AS {self._alias} (TYPE MYSQL)")
            return conn

        try:
            self._conn = await asyncio.to_thread(_attach)
        except Exception as e:
            raise RuntimeError(
                f"Failed to connect to MySQL at {host}:{port}/{database}: {e}"
            ) from e
        logger.info(f"MySQL attached: {host}:{port}/{database} as {self._alias}")
        return True

    async def disconnect(self):
        if self._conn:
            await asyncio.to_thread(self._call_locked, self._conn.close)
            self._conn = None

    async def test_connection(self) -> bool:
        if not self._conn:
            return False
        try:
            await asyncio.to_thread(
                self._call_locked, lambda: self._conn.execute("SHOW ALL TABLES")
            )
            return True
        except Exception as e:
            logger.error(f"MySQL test failed: {e}")
            return False

    # ── schema inspection ─────────────────────────────────────────────────
    async def get_schema(self) -> SchemaInfo:
        if not self._conn:
            raise RuntimeError("Not connected")
        alias = self._alias

        target = (self._database or "").lower()
        want_samples, sample_n = sample_settings()

        def _inspect():
            # SHOW ALL TABLES → (database, schema, table, col_names[], col_types[], temporary)
            # DuckDB's MySQL attach exposes EVERY schema/database on the server
            # under one catalog (alias). row[0] = catalog (= alias), row[1] = the
            # MySQL database name. Scope to the database the user actually selected
            # so we don't list tables from other databases on the same server.
            all_tables = self._conn.execute("SHOW ALL TABLES").fetchall()
            in_catalog = [row for row in all_tables if row[0] == alias]
            db_tables = [row for row in in_catalog if str(row[1]).lower() == target]
            # Fallback: if the name didn't match any schema (e.g. casing quirk),
            # show everything in the catalog rather than an empty list.
            if not db_tables:
                db_tables = in_catalog

            # ── Fetch rich column metadata from information_schema ────────
            # nullable, default, primary key, foreign key
            col_meta: dict[tuple[str, str], dict] = {}  # (table, col) → meta
            try:
                meta_rows = self._mysql_query(
                    "SELECT TABLE_NAME, COLUMN_NAME, IS_NULLABLE, COLUMN_DEFAULT, COLUMN_KEY "
                    "FROM information_schema.COLUMNS "
                    f"WHERE TABLE_SCHEMA='{self._database}'"
                )
                for tbl, col, nullable, default, key in meta_rows:
                    col_meta[(str(tbl), str(col))] = {
                        "nullable": str(nullable).upper() == "YES",
                        "default": str(default) if default is not None else None,
                        "is_pk": str(key).upper() == "PRI",
                    }
            except Exception as e:
                logger.debug(f"Could not fetch column metadata: {e}")

            # ── Fetch foreign key info ────────────────────────────────────
            fk_map: dict[tuple[str, str], str] = {}  # (table, col) → "ref_table.ref_col"
            try:
                fk_rows = self._mysql_query(
                    "SELECT TABLE_NAME, COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME "
                    "FROM information_schema.KEY_COLUMN_USAGE "
                    f"WHERE TABLE_SCHEMA='{self._database}' "
                    "AND REFERENCED_TABLE_NAME IS NOT NULL"
                )
                for tbl, col, ref_tbl, ref_col in fk_rows:
                    fk_map[(str(tbl), str(col))] = f"{ref_tbl}.{ref_col}"
            except Exception as e:
                logger.debug(f"Could not fetch FK metadata: {e}")

            tables = []
            for row in db_tables:
                schema_name = row[1]
                table_name = row[2]
                col_names = row[3]
                col_types = row[4]
                columns = []
                for n, t in zip(col_names, col_types):
                    meta = col_meta.get((table_name, n), {})
                    columns.append(ColumnInfo(
                        name=n, data_type=t,
                        nullable=meta.get("nullable", True),
                        is_primary_key=meta.get("is_pk", False),
                        default_value=meta.get("default"),
                        foreign_key=fk_map.get((table_name, n)),
                    ))
                try:
                    count = self._conn.execute(
                        f'SELECT COUNT(*) FROM {alias}."{schema_name}"."{table_name}"'
                    ).fetchone()[0]
                except Exception:
                    count = None
                # Per-column example values — one cheap LIMIT scan through the DuckDB attach.
                if want_samples and columns:
                    try:
                        r = self._conn.execute(
                            f'SELECT * FROM {alias}."{schema_name}"."{table_name}" LIMIT 20'
                        )
                        sample_rows = r.fetchall()
                        if sample_rows:
                            order = [d[0] for d in r.description]
                            samples = derive_sample_values(order, sample_rows, per_col=sample_n)
                            by_name = {c.name: c for c in columns}
                            for cname, vals in samples.items():
                                if cname in by_name:
                                    by_name[cname].sample_values = vals
                    except Exception as e:
                        logger.debug(f"MySQL sample-value fetch failed for {table_name}: {e}")
                tables.append(TableInfo(
                    name=table_name, columns=columns,
                    row_count=count, schema_name=schema_name,
                ))
            return SchemaInfo(
                tables=tables, database_name=self._database,
                connector_type="mysql", duckdb_alias=f"{self._alias}.{self._database}",
            )

        return await asyncio.to_thread(self._call_locked, _inspect)

    # ── reads ─────────────────────────────────────────────────────────────
    async def execute_query(self, sql: str, page: int = 1, page_size: int = 50) -> QueryResult:
        if not self._conn:
            raise RuntimeError("Not connected")

        def _run():
            start = time.perf_counter()
            pg_sql = sql if "LIMIT" in sql.upper() else f"{sql} LIMIT {page_size} OFFSET {(page-1)*page_size}"
            r = self._conn.execute(pg_sql)
            cols = [d[0] for d in r.description]
            rows = [list(row) for row in r.fetchall()]
            ms = (time.perf_counter() - start) * 1000
            try:
                total = self._conn.execute(f"SELECT COUNT(*) FROM ({sql}) AS _s").fetchone()[0]
            except Exception:
                total = None
            return QueryResult(columns=cols, rows=rows, row_count=len(rows),
                               total_rows=total, execution_time_ms=round(ms, 2), query=pg_sql)

        return await asyncio.to_thread(self._call_locked, _run)

    async def get_table_data(self, table_name: str, page: int = 1, page_size: int = 50,
        sort_column=None, sort_order: str = "asc", filter_expr=None) -> QueryResult:
        # Build the fully-qualified base reference (no LIMIT yet)
        base_ref = f'{self._alias}."{self._database}"."{table_name}"'
        count_sql = f'SELECT COUNT(*) FROM {base_ref}'
        data_sql = f'SELECT * FROM {base_ref}'
        if filter_expr:
            count_sql += f" WHERE {filter_expr}"
            data_sql += f" WHERE {filter_expr}"
        if sort_column:
            data_sql += f" ORDER BY {sort_column} {'DESC' if sort_order.lower()=='desc' else 'ASC'}"

        if not self._conn:
            raise RuntimeError("Not connected")

        def _run():
            import time as _time
            start = _time.perf_counter()

            # Get total count FIRST (unfiltered by page)
            try:
                total = self._conn.execute(count_sql).fetchone()[0]
            except Exception:
                total = None

            # Get the page of data
            pg_sql = f"{data_sql} LIMIT {page_size} OFFSET {(page-1)*page_size}"
            r = self._conn.execute(pg_sql)
            cols = [d[0] for d in r.description]
            rows = [list(row) for row in r.fetchall()]
            ms = (_time.perf_counter() - start) * 1000
            return QueryResult(columns=cols, rows=rows, row_count=len(rows),
                               total_rows=total, execution_time_ms=round(ms, 2), query=pg_sql)

        return await asyncio.to_thread(self._call_locked, _run)

    # ── raw MySQL passthrough (for ops DuckDB can't translate) ─────────────
    def _mysql_query(self, raw_sql: str):
        """Run a raw SELECT on the MySQL server, returning rows."""
        return self._conn.execute(
            f"SELECT * FROM mysql_query('{self._alias}', $q${raw_sql}$q$)"
        ).fetchall()

    def _mysql_exec(self, raw_sql: str):
        """Run a raw statement on the MySQL server (no result set)."""
        self._conn.execute(f"CALL mysql_execute('{self._alias}', $q${raw_sql}$q$)")

    @staticmethod
    def _drop_target(sql: str):
        """Extract the bare table name from a DROP TABLE statement, else None."""
        m = re.match(r"\s*DROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?(.+)", sql, re.I | re.S)
        if not m:
            return None
        ident = m.group(1).strip().rstrip(";").strip()
        # take the last dotted segment and strip quoting
        return ident.split(".")[-1].strip().strip('`"[]')

    def _drop_referencing_fks(self, target_table: str) -> list[str]:
        """Drop every foreign-key constraint that points AT target_table so it
        can be dropped. Returns the constraints removed (child.constraint)."""
        rows = self._mysql_query(
            "SELECT DISTINCT TABLE_NAME, CONSTRAINT_NAME "
            "FROM information_schema.KEY_COLUMN_USAGE "
            f"WHERE REFERENCED_TABLE_SCHEMA='{self._database}' "
            f"AND REFERENCED_TABLE_NAME='{target_table}'"
        )
        removed: list[str] = []
        for child_tbl, cname in rows:
            try:
                self._mysql_exec(f"ALTER TABLE `{child_tbl}` DROP FOREIGN KEY `{cname}`")
                removed.append(f"{child_tbl}.{cname}")
            except Exception as e:
                logger.warning(f"Could not drop FK {cname} on {child_tbl}: {e}")
        return removed

    # ── writes ────────────────────────────────────────────────────────────
    async def execute_write(self, sql: str) -> WriteResult:
        """Run a DML/DDL statement. DuckDB's mysql extension pushes the write
        down to the live MySQL server over the same attached connection."""
        if not self._conn:
            raise RuntimeError("Not connected")

        def _run(stmt: str):
            cursor = self._conn.execute(stmt)
            try:
                affected = cursor.fetchone()
                affected = affected[0] if affected and isinstance(affected[0], int) else 0
            except Exception:
                affected = 0
            return max(int(affected or 0), 0)

        def _write():
            operation = sql.strip().split()[0].upper()
            try:
                affected = _run(sql)
                return WriteResult(affected_rows=affected, operation=operation,
                                   success=True, message=f"{operation} completed on MySQL")
            except Exception as e:
                msg = str(e)
                # Auto-resolve a confirmed DROP blocked by inbound foreign keys:
                # remove the referencing FK constraints, then retry the drop.
                target = self._drop_target(sql)
                if target and "foreign key constraint" in msg.lower():
                    removed = self._drop_referencing_fks(target)
                    if removed:
                        try:
                            affected = _run(sql)
                            return WriteResult(
                                affected_rows=affected, operation=operation, success=True,
                                message=(f"{operation} completed on MySQL after removing "
                                         f"{len(removed)} referencing foreign-key constraint(s): "
                                         f"{', '.join(removed)}"),
                            )
                        except Exception as e2:
                            raise RuntimeError(f"MySQL write failed even after removing FKs: {e2}") from e2
                raise RuntimeError(f"MySQL write failed: {e}") from e

        return await asyncio.to_thread(self._call_locked, _write)
