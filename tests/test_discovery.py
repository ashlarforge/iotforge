# iotforge/tests/test_discovery.py
"""Tests for discovery service."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from iotforge.config import DiscoveryConfig
from iotforge.core.discovery import DiscoveryService
from iotforge.core.registry import DeviceRegistry
from iotforge.db.database import Database
from iotforge.models import (
    DiscoveredDevice,
    RegisteredDevice,
)

NOW = datetime(2026, 3, 12, tzinfo=timezone.utc)


@pytest.fixture
async def registry(tmp_path):
    db = Database(str(tmp_path / "test.db"))
    await db.initialize()
    yield DeviceRegistry(db)
    await db.close()


@pytest.fixture
def config():
    return DiscoveryConfig(auto_register=True, staleness_threshold=3600)


class TestAutoRegister:
    @pytest.mark.asyncio
    async def test_new_device_auto_registered(
        self, registry: DeviceRegistry, config: DiscoveryConfig
    ) -> None:
        svc = DiscoveryService(registry, config)
        discovered = [
            DiscoveredDevice(
                mac="AA:BB:CC:DD:EE:FF", ip="192.168.1.49",
                ble_address=None, name="Meross Plug",
                transport="lan", adapter_type="meross", metadata={},
            )
        ]
        report = await svc.process_results(discovered, NOW)
        assert len(report.new_devices) == 1
        # Device should be in registry
        dev = await registry.find_by_mac("AA:BB:CC:DD:EE:FF")
        assert dev is not None
        assert dev.adapter_type == "meross"

    @pytest.mark.asyncio
    async def test_known_device_updated(
        self, registry: DeviceRegistry, config: DiscoveryConfig
    ) -> None:
        # Pre-register a device
        d = RegisteredDevice(
            device_id="d1", name="Plug", room=None,
            transport="lan", adapter_type="meross",
            mac="AA:BB:CC:DD:EE:FF", ip="192.168.1.49",
            ble_address=None, credentials={},
            rbac_scope="", last_seen=NOW, online=True,
        )
        await registry.register(d)

        svc = DiscoveryService(registry, config)
        discovered = [
            DiscoveredDevice(
                mac="AA:BB:CC:DD:EE:FF", ip="192.168.1.50",
                ble_address=None, name="Meross Plug",
                transport="lan", adapter_type="meross", metadata={},
            )
        ]
        later = datetime(2026, 3, 12, 1, 0, tzinfo=timezone.utc)
        report = await svc.process_results(discovered, later)
        assert len(report.updated_devices) == 1
        dev = await registry.get("d1")
        assert dev is not None
        assert dev.ip == "192.168.1.50"


class TestPendingQueue:
    @pytest.mark.asyncio
    async def test_new_device_goes_to_pending(
        self, registry: DeviceRegistry
    ) -> None:
        config = DiscoveryConfig(auto_register=False)
        svc = DiscoveryService(registry, config)
        discovered = [
            DiscoveredDevice(
                mac="AA:BB:CC:DD:EE:FF", ip="192.168.1.99",
                ble_address=None, name="Unknown",
                transport="lan", adapter_type="unknown", metadata={},
            )
        ]
        report = await svc.process_results(discovered, NOW)
        assert report.pending_count == 1
        assert len(report.new_devices) == 0
        pending = await registry.list_pending()
        assert len(pending) == 1

    @pytest.mark.asyncio
    async def test_repeat_scan_increments_count(
        self, registry: DeviceRegistry
    ) -> None:
        config = DiscoveryConfig(auto_register=False)
        svc = DiscoveryService(registry, config)
        device = DiscoveredDevice(
            mac="AA:BB:CC:DD:EE:FF", ip="192.168.1.99",
            ble_address=None, name="Unknown",
            transport="lan", adapter_type="unknown", metadata={},
        )
        await svc.process_results([device], NOW)
        later = datetime(2026, 3, 12, 1, 0, tzinfo=timezone.utc)
        await svc.process_results([device], later)
        pending = await registry.list_pending()
        assert pending[0].scan_count == 2


class TestStaleness:
    @pytest.mark.asyncio
    async def test_missing_device_marked_offline(
        self, registry: DeviceRegistry, config: DiscoveryConfig
    ) -> None:
        old = datetime(2026, 3, 11, tzinfo=timezone.utc)
        d = RegisteredDevice(
            device_id="d1", name="Plug", room=None,
            transport="lan", adapter_type="meross",
            mac="AA:BB:CC:DD:EE:FF", ip="192.168.1.49",
            ble_address=None, credentials={},
            rbac_scope="", last_seen=old, online=True,
        )
        await registry.register(d)

        svc = DiscoveryService(registry, config)
        # Scan returns empty — device not found
        report = await svc.process_results([], NOW)
        assert len(report.lost_devices) == 1
        dev = await registry.get("d1")
        assert dev is not None
        assert dev.online is False
