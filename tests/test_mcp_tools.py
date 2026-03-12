# iotforge/tests/test_mcp_tools.py
"""Integration tests for MCP tools."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from iotforge.config import (
    Settings,
)
from iotforge.models import DiscoveredDevice, RegisteredDevice
from iotforge.server import IoTGateState, create_app_state

NOW = datetime(2026, 3, 12, tzinfo=timezone.utc)


@pytest.fixture
async def state(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "test.db")
    s = await create_app_state(settings)
    yield s
    await s.db.close()


class TestLanDiscover:
    @pytest.mark.asyncio
    async def test_discover_returns_report(
        self, state: IoTGateState
    ) -> None:
        mock_devices = [
            DiscoveredDevice(
                mac="AA:BB:CC:DD:EE:FF", ip="192.168.1.49",
                ble_address=None, name="Plug",
                transport="lan", adapter_type="meross", metadata={},
            )
        ]
        with patch.object(
            state.scanner, "discover", return_value=mock_devices
        ):
            report = await state.discovery.process_results(
                mock_devices, NOW
            )
        assert report.to_dict()["new_count"] == 1


class TestLanDeviceList:
    @pytest.mark.asyncio
    async def test_list_empty(self, state: IoTGateState) -> None:
        devices = await state.registry.list_devices()
        assert devices == []

    @pytest.mark.asyncio
    async def test_list_after_register(
        self, state: IoTGateState
    ) -> None:
        d = RegisteredDevice(
            device_id="d1", name="Plug", room="office",
            transport="lan", adapter_type="meross",
            mac="AA:BB:CC:DD:EE:FF", ip="192.168.1.49",
            ble_address=None, credentials={},
            rbac_scope="lan:control:meross",
            last_seen=NOW, online=True,
        )
        await state.registry.register(d)
        devices = await state.registry.list_devices()
        assert len(devices) == 1


class TestPendingWorkflow:
    @pytest.mark.asyncio
    async def test_pending_promote_dismiss(
        self, state: IoTGateState
    ) -> None:
        # Switch to manual mode
        state.discovery._config.auto_register = False

        mock_devices = [
            DiscoveredDevice(
                mac="11:22:33:44:55:66", ip="192.168.1.99",
                ble_address=None, name="Unknown",
                transport="lan", adapter_type="unknown", metadata={},
            )
        ]
        with patch.object(
            state.scanner, "discover", return_value=mock_devices
        ):
            await state.discovery.process_results(mock_devices, NOW)

        # Should be in pending
        pending = await state.registry.list_pending()
        assert len(pending) == 1
        pid = pending[0].id

        # Promote it
        device = await state.registry.promote_pending(
            pid, name="My Device", room="lab"
        )
        assert device.name == "My Device"

        # Pending should be empty
        pending = await state.registry.list_pending()
        assert len(pending) == 0
