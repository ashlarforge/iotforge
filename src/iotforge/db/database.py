"""Async SQLite database layer."""
from __future__ import annotations

import aiosqlite

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS devices (
    device_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    room TEXT,
    transport TEXT NOT NULL,
    adapter_type TEXT NOT NULL,
    mac TEXT NOT NULL,
    ip TEXT,
    ble_address TEXT,
    credentials_enc TEXT,
    rbac_scope TEXT NOT NULL DEFAULT '',
    metadata TEXT NOT NULL DEFAULT '{}',
    last_seen TEXT NOT NULL,
    online INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS pending_devices (
    id TEXT PRIMARY KEY,
    mac TEXT NOT NULL,
    ip TEXT,
    ble_address TEXT,
    name TEXT,
    transport TEXT NOT NULL,
    suggested_adapter TEXT NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    scan_count INTEGER NOT NULL DEFAULT 1,
    dismissed INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS event_subscriptions (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    webhook_url TEXT,
    handler_name TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    action TEXT NOT NULL,
    device_id TEXT,
    details TEXT,
    user_id TEXT
);

CREATE INDEX IF NOT EXISTS idx_devices_mac ON devices(mac);
CREATE INDEX IF NOT EXISTS idx_devices_transport ON devices(transport);
CREATE INDEX IF NOT EXISTS idx_pending_mac ON pending_devices(mac);
CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON audit_log(timestamp);
"""


class Database:
    """Async SQLite wrapper for IoT Gate."""

    def __init__(self, path: str) -> None:
        self._path = path
        self._conn: aiosqlite.Connection | None = None

    async def initialize(self) -> None:
        self._conn = await aiosqlite.connect(self._path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.executescript(SCHEMA_SQL)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database not initialized")
        return self._conn

    async def execute(
        self, sql: str, params: tuple[object, ...] = ()
    ) -> aiosqlite.Cursor:
        cursor = await self.conn.execute(sql, params)
        await self.conn.commit()
        return cursor

    async def fetchone(
        self, sql: str, params: tuple[object, ...] = ()
    ) -> aiosqlite.Row | None:
        cursor = await self.conn.execute(sql, params)
        return await cursor.fetchone()

    async def fetchall(
        self, sql: str, params: tuple[object, ...] = ()
    ) -> list[aiosqlite.Row]:
        cursor = await self.conn.execute(sql, params)
        return await cursor.fetchall()

    async def list_tables(self) -> list[str]:
        rows = await self.fetchall(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
        return [r["name"] for r in rows]
