# iotforge/tests/adapters/test_ble_light.py
"""Tests for BLE light adapter (ELK-BLEDOM + LampSmart)."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

from iotforge.adapters.ble_light import (
    BLELightAdapter,
    ELKBledomProtocol,
)
from iotforge.models import RegisteredDevice

NOW = datetime(2026, 3, 12, tzinfo=timezone.utc)


def _elk_device(**kwargs):
    defaults = {
        "device_id": "d1", "name": "ELK Light", "room": "bedroom",
        "transport": "ble", "adapter_type": "ble_light",
        "mac": "BE:27:1F:00:12:79", "ip": None,
        "ble_address": "BE:27:1F:00:12:79",
        "credentials": {},
        "rbac_scope": "lan:control:ble_light",
        "last_seen": NOW, "online": True,
    }
    defaults.update(kwargs)
    return RegisteredDevice(**defaults)


class TestELKBledomProtocol:
    def test_power_on_command(self) -> None:
        cmd = ELKBledomProtocol.build_command("on", {})
        assert cmd == bytes.fromhex("7e0004f00001ff00ef")

    def test_power_off_command(self) -> None:
        cmd = ELKBledomProtocol.build_command("off", {})
        assert cmd == bytes.fromhex("7e0004000000ff00ef")

    def test_set_rgb_command(self) -> None:
        cmd = ELKBledomProtocol.build_command(
            "set_rgb", {"r": 255, "g": 0, "b": 128}
        )
        assert cmd == bytes.fromhex("7e000503ff008000ef")

    def test_set_brightness_command(self) -> None:
        cmd = ELKBledomProtocol.build_command(
            "set_brightness", {"brightness": 50}
        )
        assert cmd == bytes.fromhex("7e00013200000000ef")


class TestBLELightAdapter:
    @pytest.mark.asyncio
    async def test_execute_on(self) -> None:
        adapter = BLELightAdapter()
        device = _elk_device()

        mock_client = AsyncMock()
        mock_client.write_gatt_char = AsyncMock()

        with patch.object(
            adapter, "_get_ble_client", return_value=mock_client
        ):
            result = await adapter.execute(device, "on", {})
        assert result.success is True
        mock_client.write_gatt_char.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_execute_set_rgb(self) -> None:
        adapter = BLELightAdapter()
        device = _elk_device()

        mock_client = AsyncMock()
        mock_client.write_gatt_char = AsyncMock()

        with patch.object(
            adapter, "_get_ble_client", return_value=mock_client
        ):
            result = await adapter.execute(
                device, "set_rgb", {"r": 255, "g": 0, "b": 0}
            )
        assert result.success is True

    @pytest.mark.asyncio
    async def test_unknown_command(self) -> None:
        adapter = BLELightAdapter()
        device = _elk_device()
        result = await adapter.execute(device, "dance", {})
        assert result.success is False
