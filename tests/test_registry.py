# iotforge/tests/test_registry.py
"""Tests for device registry."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from iotforge.core.registry import DeviceRegistry
from iotforge.db.database import Database
from iotforge.models import PendingDevice, RegisteredDevice


@pytest.fixture
async def registry(tmp_path):
    db = Database(str(tmp_path / "test.db"))
    await db.initialize()
    reg = DeviceRegistry(db)
    yield reg
    await db.close()


NOW = datetime(2026, 3, 12, tzinfo=timezone.utc)


class TestDeviceRegistry:
    @pytest.mark.asyncio
    async def test_register_and_get(self, registry: DeviceRegistry) -> None:
        device = RegisteredDevice(
            device_id="d1", name="Plug 1", room="living_room",
            transport="lan", adapter_type="meross",
            mac="AA:BB:CC:DD:EE:FF", ip="192.168.1.49",
            ble_address=None, credentials={},
            rbac_scope="lan:control:meross",
            last_seen=NOW, online=True,
        )
        await registry.register(device)
        got = await registry.get("d1")
        assert got is not None
        assert got.name == "Plug 1"

    @pytest.mark.asyncio
    async def test_list_devices_with_filter(
        self, registry: DeviceRegistry
    ) -> None:
        for i, t in enumerate(["lan", "ble", "lan"]):
            d = RegisteredDevice(
                device_id=f"d{i}", name=f"Dev {i}", room=None,
                transport=t, adapter_type="test",
                mac=f"AA:BB:CC:DD:EE:{i:02X}", ip=None,
                ble_address=None, credentials={},
                rbac_scope="", last_seen=NOW, online=True,
            )
            await registry.register(d)
        lan = await registry.list_devices(filter_transport="lan")
        assert len(lan) == 2

    @pytest.mark.asyncio
    async def test_find_by_mac(self, registry: DeviceRegistry) -> None:
        d = RegisteredDevice(
            device_id="d1", name="Test", room=None,
            transport="lan", adapter_type="meross",
            mac="AA:BB:CC:DD:EE:FF", ip=None, ble_address=None,
            credentials={}, rbac_scope="", last_seen=NOW, online=True,
        )
        await registry.register(d)
        found = await registry.find_by_mac("AA:BB:CC:DD:EE:FF")
        assert found is not None
        assert found.device_id == "d1"

    @pytest.mark.asyncio
    async def test_update_last_seen(
        self, registry: DeviceRegistry
    ) -> None:
        d = RegisteredDevice(
            device_id="d1", name="Test", room=None,
            transport="lan", adapter_type="meross",
            mac="AA:BB:CC:DD:EE:FF", ip="192.168.1.1",
            ble_address=None, credentials={},
            rbac_scope="", last_seen=NOW, online=False,
        )
        await registry.register(d)
        new_time = datetime(2026, 3, 12, 12, 0, tzinfo=timezone.utc)
        await registry.update_last_seen(
            "d1", new_time, ip="192.168.1.2", online=True
        )
        got = await registry.get("d1")
        assert got is not None
        assert got.online is True
        assert got.ip == "192.168.1.2"

    @pytest.mark.asyncio
    async def test_mark_offline(self, registry: DeviceRegistry) -> None:
        d = RegisteredDevice(
            device_id="d1", name="Test", room=None,
            transport="lan", adapter_type="meross",
            mac="AA:BB:CC:DD:EE:FF", ip=None, ble_address=None,
            credentials={}, rbac_scope="", last_seen=NOW, online=True,
        )
        await registry.register(d)
        await registry.mark_offline("d1")
        got = await registry.get("d1")
        assert got is not None
        assert got.online is False


class TestPendingDevices:
    @pytest.mark.asyncio
    async def test_add_and_list_pending(
        self, registry: DeviceRegistry
    ) -> None:
        pd = PendingDevice(
            id="p1", mac="11:22:33:44:55:66", ip="192.168.1.99",
            ble_address=None, name="Unknown",
            transport="lan", suggested_adapter="unknown",
            metadata={}, first_seen=NOW, last_seen=NOW,
        )
        await registry.add_pending(pd)
        pending = await registry.list_pending()
        assert len(pending) == 1
        assert pending[0].id == "p1"

    @pytest.mark.asyncio
    async def test_promote_pending(
        self, registry: DeviceRegistry
    ) -> None:
        pd = PendingDevice(
            id="p1", mac="11:22:33:44:55:66", ip="192.168.1.99",
            ble_address=None, name="Unknown",
            transport="lan", suggested_adapter="meross",
            metadata={}, first_seen=NOW, last_seen=NOW,
        )
        await registry.add_pending(pd)
        device = await registry.promote_pending(
            "p1", name="My Plug", room="office",
        )
        assert device.name == "My Plug"
        assert device.adapter_type == "meross"
        # Pending entry should be gone
        pending = await registry.list_pending()
        assert len(pending) == 0

    @pytest.mark.asyncio
    async def test_dismiss_pending(
        self, registry: DeviceRegistry
    ) -> None:
        pd = PendingDevice(
            id="p1", mac="11:22:33:44:55:66", ip=None,
            ble_address=None, name=None,
            transport="lan", suggested_adapter="unknown",
            metadata={}, first_seen=NOW, last_seen=NOW,
        )
        await registry.add_pending(pd)
        await registry.dismiss_pending("p1")
        pending = await registry.list_pending()
        assert len(pending) == 0  # dismissed excluded by default

    @pytest.mark.asyncio
    async def test_find_pending_by_mac(
        self, registry: DeviceRegistry
    ) -> None:
        pd = PendingDevice(
            id="p1", mac="11:22:33:44:55:66", ip=None,
            ble_address=None, name=None,
            transport="lan", suggested_adapter="unknown",
            metadata={}, first_seen=NOW, last_seen=NOW,
        )
        await registry.add_pending(pd)
        found = await registry.find_pending_by_mac("11:22:33:44:55:66")
        assert found is not None

    @pytest.mark.asyncio
    async def test_increment_pending_scan_count(
        self, registry: DeviceRegistry
    ) -> None:
        pd = PendingDevice(
            id="p1", mac="11:22:33:44:55:66", ip=None,
            ble_address=None, name=None,
            transport="lan", suggested_adapter="unknown",
            metadata={}, first_seen=NOW, last_seen=NOW,
        )
        await registry.add_pending(pd)
        new_time = datetime(2026, 3, 12, 12, tzinfo=timezone.utc)
        await registry.update_pending_seen("p1", new_time)
        found = await registry.find_pending_by_mac("11:22:33:44:55:66")
        assert found is not None
        assert found.scan_count == 2
