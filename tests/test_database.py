"""Tests for database layer."""
from __future__ import annotations

import pytest

from iotforge.db.database import Database


@pytest.fixture
async def db(tmp_path):
    database = Database(str(tmp_path / "test.db"))
    await database.initialize()
    yield database
    await database.close()


class TestDatabase:
    @pytest.mark.asyncio
    async def test_initialize_creates_tables(self, db: Database) -> None:
        tables = await db.list_tables()
        assert "devices" in tables
        assert "pending_devices" in tables
        assert "audit_log" in tables

    @pytest.mark.asyncio
    async def test_insert_and_get_device(self, db: Database) -> None:
        await db.execute(
            "INSERT INTO devices "
            "(device_id, name, transport, adapter_type, mac, rbac_scope, "
            "last_seen, online) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("d1", "Test", "lan", "meross", "AA:BB:CC:DD:EE:FF",
             "lan:control:meross", "2026-03-12T00:00:00+00:00", 1),
        )
        row = await db.fetchone(
            "SELECT * FROM devices WHERE device_id = ?", ("d1",)
        )
        assert row is not None
        assert row["name"] == "Test"

    @pytest.mark.asyncio
    async def test_insert_pending_device(self, db: Database) -> None:
        await db.execute(
            "INSERT INTO pending_devices "
            "(id, mac, transport, suggested_adapter, metadata, "
            "first_seen, last_seen, scan_count, dismissed) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("p1", "AA:BB:CC:DD:EE:FF", "lan", "meross", "{}",
             "2026-03-12T00:00:00+00:00",
             "2026-03-12T00:00:00+00:00", 1, 0),
        )
        row = await db.fetchone(
            "SELECT * FROM pending_devices WHERE id = ?", ("p1",)
        )
        assert row is not None
