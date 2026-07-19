import asyncio, time
from pathlib import Path
import duckdb
from loguru import logger
from app.database_comm.connectors.base_connector import (
    BaseConnector, ConnectorType, SchemaInfo, TableInfo, ColumnInfo, QueryResult,
    derive_sample_values, sample_settings,
)


class CSVConnector(BaseConnector):
    connector_type = ConnectorType.CSV

    def __init__(self):
        self._conn = None
        self._file_path = None
        self._table_name = "data"

    def get_attach_spec(self) -> dict:
        """Info for loading this file into a shared (federated) DuckDB session."""
        from pathlib import Path as _P
        return {"type": "file", "path": self._file_path,
                "suffix": _P(self._file_path).suffix.lower() if self._file_path else "",
                "default_alias": self._table_name}

    async def connect(self, **kwargs) -> bool:
        file_path: str = kwargs.get("file_path") or kwargs.get("database", "")
        if not file_path:
            raise ValueError("CSVConnector.connect() requires 'file_path' in kwargs")
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")
        self._file_path = str(path.resolve())
        suffix = path.suffix.lower()

        def _load():
            conn = duckdb.connect(":memory:")
            fp = file_path.replace("\\", "/")
            if suffix in (".csv", ".tsv"):
                conn.execute(f"CREATE TABLE {self._table_name} AS SELECT * FROM read_csv_auto('{fp}')")
            elif suffix in (".xlsx", ".xls"):
                import openpyxl
                wb = openpyxl.load_workbook(file_path, read_only=True)
                ws = wb.active
                if ws is None:
                    raise ValueError("Excel file has no active worksheet")
                rows = list(ws.iter_rows(values_only=True))
                if not rows: raise ValueError("Empty Excel file")
                headers = [str(h or f"col_{i}") for i, h in enumerate(rows[0])]
                col_defs = ", ".join(f'"{h}" VARCHAR' for h in headers)
                conn.execute(f"CREATE TABLE {self._table_name} ({col_defs})")
                for row in rows[1:]:
                    vals = ", ".join(f"'{str(v).replace(chr(39),chr(39)*2)}'" if v is not None else "NULL" for v in row)
                    conn.execute(f"INSERT INTO {self._table_name} VALUES ({vals})")
                wb.close()
            elif suffix == ".parquet":
                conn.execute(f"CREATE TABLE {self._table_name} AS SELECT * FROM read_parquet('{fp}')")
            elif suffix == ".json":
                conn.execute(f"CREATE TABLE {self._table_name} AS SELECT * FROM read_json_auto('{fp}')")
            else:
                raise ValueError(f"Unsupported: {suffix}")
            return conn

        self._conn = await asyncio.to_thread(_load)
        logger.info(f"Loaded {path.name} into DuckDB")
        return True

    async def disconnect(self):
        if self._conn:
            await asyncio.to_thread(self._conn.close)
            self._conn = None

    async def test_connection(self) -> bool:
        if not self._conn: return False
        try:
            await asyncio.to_thread(self._conn.execute, f"SELECT COUNT(*) FROM {self._table_name}")
            return True
        except Exception:
            return False

    async def get_schema(self) -> SchemaInfo:
        if not self._conn: raise RuntimeError("Not connected")
        want_samples, sample_n = sample_settings()

        def _inspect():
            cols = self._conn.execute(f"DESCRIBE {self._table_name}").fetchall()
            columns = [ColumnInfo(name=c[0], data_type=c[1]) for c in cols]
            count = self._conn.execute(f"SELECT COUNT(*) FROM {self._table_name}").fetchone()[0]
            # Per-column example values — one cheap LIMIT scan, distinct examples in memory.
            if want_samples and columns:
                try:
                    r = self._conn.execute(f"SELECT * FROM {self._table_name} LIMIT 20")
                    order = [d[0] for d in r.description]
                    sample_rows = r.fetchall()
                    if sample_rows:
                        samples = derive_sample_values(order, sample_rows, per_col=sample_n)
                        by_name = {c.name: c for c in columns}
                        for cname, vals in samples.items():
                            if cname in by_name:
                                by_name[cname].sample_values = vals
                except Exception as e:
                    logger.debug(f"CSV sample-value fetch failed: {e}")
            return SchemaInfo(
                tables=[TableInfo(name=self._table_name, columns=columns, row_count=count)],
                database_name=self._file_path,
                connector_type="csv",
                duckdb_alias="",  # empty = no schema prefix; SQL uses table name directly (e.g. SELECT * FROM data)
            )
        return await asyncio.to_thread(_inspect)

    async def execute_query(self, sql: str, page: int = 1, page_size: int = 50) -> QueryResult:
        if not self._conn: raise RuntimeError("Not connected")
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
        sql = f"SELECT * FROM {self._table_name}"
        if filter_expr: sql += f" WHERE {filter_expr}"
        if sort_column: sql += f" ORDER BY \"{sort_column}\" {'DESC' if sort_order.lower()=='desc' else 'ASC'}"
        return await self.execute_query(sql, page, page_size)
