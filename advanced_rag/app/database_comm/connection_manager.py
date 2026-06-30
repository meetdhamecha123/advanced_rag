import asyncio, uuid, json, os
from typing import Optional
from datetime import datetime, timezone
from dataclasses import dataclass, field, asdict
from loguru import logger
from app.database_comm.security import CredentialEncryptor
from app.database_comm.connectors.base_connector import BaseConnector, SchemaInfo, QueryResult, WriteResult


@dataclass
class ConnectionConfig:
    id: str
    name: str
    connector_type: str
    created_at: str = ""
    file_path: Optional[str] = None
    host: Optional[str] = None
    port: Optional[int] = None
    database: Optional[str] = None
    username: Optional[str] = None
    encrypted_password: Optional[str] = None
    ssl: bool = False
    options: dict = field(default_factory=dict)


class ConnectionManager:
    def __init__(self, storage_dir: str, encryption_key: Optional[str] = None):
        from pathlib import Path
        self._storage_dir = Path(storage_dir)
        self._storage_dir.mkdir(parents=True, exist_ok=True)
        self._config_file = self._storage_dir / "connections.json"
        self._encryptor = CredentialEncryptor(encryption_key if encryption_key else None)
        self._connections: dict = {}
        self._active_connectors: dict = {}
        # Per-connection async locks so two concurrent first-time requests (e.g.
        # the sidebar loading schema while the chat stream starts) don't both
        # build a connector and ATTACH — which leaks a connection and worsens the
        # shared-handle concurrency problem.
        self._connect_locks: dict = {}
        self._last_mtime: float = 0.0  # Track file modification time for multi-worker sync
        self._load_configs()

    def _load_configs(self):
        if self._config_file.exists():
            try:
                for item in json.loads(self._config_file.read_text()):
                    c = ConnectionConfig(**item)
                    self._connections[c.id] = c
                self._last_mtime = os.path.getmtime(self._config_file)
                logger.info(f"Loaded {len(self._connections)} DB connections")
            except Exception as e:
                logger.warning(f"Failed to load connections: {e}")

    def _sync_from_disk(self):
        """Reload connections.json if another worker has modified it.

        With multiple Uvicorn workers, each process has its own in-memory
        ConnectionManager. When Worker A creates a connection and saves to
        connections.json, Worker B's dict is stale. This method checks the
        file's mtime and reloads only when the file has actually changed.
        """
        if not self._config_file.exists():
            return
        try:
            current_mtime = os.path.getmtime(self._config_file)
            if current_mtime > self._last_mtime:
                logger.debug(f"connections.json changed on disk, reloading (mtime {self._last_mtime} → {current_mtime})")
                new_connections: dict = {}
                for item in json.loads(self._config_file.read_text()):
                    c = ConnectionConfig(**item)
                    new_connections[c.id] = c
                self._connections = new_connections
                self._last_mtime = current_mtime
        except Exception as e:
            logger.warning(f"Failed to sync connections from disk: {e}")

    def _save_configs(self):
        self._config_file.write_text(json.dumps([asdict(c) for c in self._connections.values()], indent=2))
        # Update our mtime so we don't immediately re-read our own write
        try:
            self._last_mtime = os.path.getmtime(self._config_file)
        except OSError:
            pass

    async def create_connection(self, name: str, connector_type: str, file_path=None,
        host=None, port=None, database=None, username=None, password=None, ssl=False, options=None) -> ConnectionConfig:
        conn_id = str(uuid.uuid4())
        encrypted_pw = self._encryptor.encrypt(password) if password else None
        config = ConnectionConfig(id=conn_id, name=name, connector_type=connector_type,
            created_at=datetime.now(timezone.utc).isoformat(), file_path=file_path,
            host=host, port=port, database=database, username=username,
            encrypted_password=encrypted_pw, ssl=ssl, options=options or {})
        self._connections[conn_id] = config
        self._save_configs()
        logger.info(f"Connection created: {name} ({connector_type})")
        return config

    def list_connections(self):
        self._sync_from_disk()
        return list(self._connections.values())

    def get_connection(self, conn_id):
        self._sync_from_disk()
        return self._connections.get(conn_id)

    async def delete_connection(self, conn_id: str) -> bool:
        if conn_id in self._active_connectors:
            await self._active_connectors[conn_id].disconnect()
            del self._active_connectors[conn_id]
        if conn_id in self._connections:
            del self._connections[conn_id]
            self._save_configs()
            return True
        return False

    def _create_connector(self, config):
        ct = config.connector_type.lower()
        if ct == "sqlite":
            from app.database_comm.connectors.sqlite_connector import SQLiteConnector
            return SQLiteConnector()
        elif ct in ("csv", "excel", "parquet", "json"):
            from app.database_comm.connectors.csv_connector import CSVConnector
            return CSVConnector()
        elif ct in ("mysql", "mariadb"):
            from app.database_comm.connectors.mysql_connector import MySQLConnector
            return MySQLConnector()
        else:
            raise ValueError(f"Unsupported connector: {ct}")

    async def connect(self, conn_id: str):
        self._sync_from_disk()
        config = self._connections.get(conn_id)
        if not config: raise ValueError(f"Connection not found: {conn_id}")
        if conn_id in self._active_connectors: return self._active_connectors[conn_id]
        # Serialize concurrent connects for the same id. Creating the lock has no
        # await before it's stored, so this get-or-create is atomic for coroutines.
        lock = self._connect_locks.get(conn_id)
        if lock is None:
            lock = self._connect_locks[conn_id] = asyncio.Lock()
        async with lock:
            # Re-check: another coroutine may have connected while we waited.
            if conn_id in self._active_connectors:
                return self._active_connectors[conn_id]
            connector = self._create_connector(config)
            kwargs = {}
            if config.file_path: kwargs["file_path"] = config.file_path
            if config.host:
                kwargs.update(host=config.host, port=config.port, database=config.database,
                              username=config.username, ssl=config.ssl)
                if config.encrypted_password:
                    kwargs["password"] = self._encryptor.decrypt(config.encrypted_password)
            await connector.connect(**kwargs)
            self._active_connectors[conn_id] = connector
            return connector

    async def get_connector(self, conn_id):
        if conn_id not in self._active_connectors:
            return await self.connect(conn_id)
        return self._active_connectors[conn_id]

    async def test_connection(self, conn_id):
        try:
            c = await self.get_connector(conn_id)
            return await c.test_connection()
        except Exception as e:
            logger.error(f"Test failed: {e}")
            return False

    async def get_schema(self, conn_id):
        return await (await self.get_connector(conn_id)).get_schema()

    async def execute_query(self, conn_id, sql, page=1, page_size=50):
        return await (await self.get_connector(conn_id)).execute_query(sql, page, page_size)

    async def get_table_data(self, conn_id, table_name, page=1, page_size=50, sort_column=None, sort_order="asc", filter_expr=None):
        return await (await self.get_connector(conn_id)).get_table_data(table_name, page, page_size, sort_column, sort_order, filter_expr)

    async def execute_write(self, conn_id: str, sql: str) -> WriteResult:
        """Execute a write (DML/DDL) operation via the connector."""
        connector = await self.get_connector(conn_id)
        return await connector.execute_write(sql)

    async def get_federation_specs(self, conn_ids: list) -> list:
        """Collect attach specs for the given connections (connecting as needed)
        and assign each a unique DuckDB alias for cross-database queries."""
        from app.database_comm.federation import FederationManager
        specs = []
        for cid in conn_ids:
            connector = await self.get_connector(cid)
            spec = connector.get_attach_spec()
            if spec:
                spec["connection_id"] = cid
                specs.append(spec)
        FederationManager.assign_aliases(specs)
        return specs

    async def execute_federated_query(self, specs: list, sql: str, page: int = 1, page_size: int = 200):
        """Run a read query across multiple attached connections."""
        from app.database_comm.federation import FederationManager
        return await FederationManager.execute_query(specs, sql, page, page_size)

    async def disconnect_all(self):
        for c in self._active_connectors.values():
            try: await c.disconnect()
            except Exception: pass
        self._active_connectors.clear()
