# iotforge/tests/adapters/test_meross.py
"""Tests for Meross adapter."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

from iotforge.adapters.meross import MerossAdapter
from iotforge.models import RegisteredDevice

NOW = datetime(2026, 3, 12, tzinfo=timezone.utc)


def _make_device(**kwargs):
    defaults: dict = {
        "device_id": "d1", "name": "Plug", "room": None,
        "transport": "lan", "adapter_type": "meross",
        "mac": "48:E1:E9:AA:BB:CC", "ip": "192.168.1.49",
        "ble_address": None,
        "credentials": {"email": "test@test.com", "password": "pw"},
        "rbac_scope": "lan:control:meross",
        "last_seen": NOW, "online": True,
    }
    defaults.update(kwargs)
    return RegisteredDevice(**defaults)


class TestMerossExecute:
    @pytest.mark.asyncio
    async def test_turn_on(self) -> None:
        adapter = MerossAdapter()
        device = _make_device()

        mock_plug = AsyncMock()
        mock_plug.async_turn_on = AsyncMock()

        with patch.object(
            adapter, "_get_device_client", return_value=mock_plug
        ):
            result = await adapter.execute(device, "on", {})
        assert result.success is True
        mock_plug.async_turn_on.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_turn_off(self) -> None:
        adapter = MerossAdapter()
        device = _make_device()

        mock_plug = AsyncMock()
        mock_plug.async_turn_off = AsyncMock()

        with patch.object(
            adapter, "_get_device_client", return_value=mock_plug
        ):
            result = await adapter.execute(device, "off", {})
        assert result.success is True

    @pytest.mark.asyncio
    async def test_unknown_command(self) -> None:
        adapter = MerossAdapter()
        device = _make_device()

        result = await adapter.execute(device, "explode", {})
        assert result.success is False
        assert "Unknown command" in (result.error or "")
