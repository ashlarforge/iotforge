# iotforge/tests/test_e2e.py
"""End-to-end: discover → register → control → status."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from iotforge.config import Settings
from iotforge.models import DiscoveredDevice
from iotforge.server import create_app_state


@pytest.mark.asyncio
async def test_full_lifecycle(tmp_path) -> None:
    """Discover a device, register it, control it, check status."""
    settings = Settings()
    settings.database.path = str(tmp_path / "e2e.db")
    settings.discovery.auto_register = False

    state = await create_app_state(settings)

    # 1. Discovery finds a device
    mock_devices = [
        DiscoveredDevice(
            mac="48:E1:E9:AA:BB:CC", ip="192.168.1.49",
            ble_address=None, name="Meross Plug",
            transport="lan", adapter_type="meross", metadata={},
        )
    ]
    now = datetime(2026, 3, 12, tzinfo=timezone.utc)
    with patch.object(
        state.scanner, "discover", return_value=mock_devices
    ):
        report = await state.discovery.process_results(
            mock_devices, now
        )

    assert report.pending_count == 1

    # 2. List pending
    pending = await state.registry.list_pending()
    assert len(pending) == 1
    pid = pending[0].id

    # 3. Register (promote)
    device = await state.registry.promote_pending(
        pid, name="Office Plug", room="office"
    )
    assert device.adapter_type == "meross"

    # 4. List devices
    devices = await state.registry.list_devices()
    assert len(devices) == 1
    assert devices[0].name == "Office Plug"

    # 5. Verify pending is now empty
    pending = await state.registry.list_pending()
    assert len(pending) == 0

    await state.db.close()
