# iotforge/src/iotforge/adapters/meross.py
"""Meross smart plug adapter (local MQTT via meross-iot)."""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

from iotforge.adapters import register_adapter
from iotforge.adapters.base import DeviceAdapter
from iotforge.models import (
    CommandResult,
    DeviceStatus,
    DiscoveredDevice,
    RegisteredDevice,
)

logger = logging.getLogger(__name__)

COMMANDS = {"on", "off", "toggle", "get_power", "get_energy"}


@register_adapter
class MerossAdapter(DeviceAdapter):
    transport = "lan"
    device_type = "smart_plug"
    adapter_name = "meross"

    def __init__(self) -> None:
        self._clients: dict[str, Any] = {}

    async def discover(self) -> list[DiscoveredDevice]:
        """Discovery is handled by the scanner, not the adapter."""
        return []

    async def connect(self, device: RegisteredDevice) -> None:  # noqa: B027
        """Lazy — connection established on first command."""

    async def _get_device_client(self, device: RegisteredDevice) -> Any:
        """Get or create a meross-iot device client."""
        if device.device_id in self._clients:
            return self._clients[device.device_id]

        try:
            from meross_iot.http_api import MerossHttpClient  # type: ignore[import]
            from meross_iot.manager import MerossManager  # type: ignore[import]
        except ImportError as exc:
            raise RuntimeError(
                "meross-iot not installed. "
                "Install with: pip install iotforge[meross]"
            ) from exc

        creds = device.credentials
        http = await MerossHttpClient.async_from_user_password(
            email=creds.get("email", ""),
            password=creds.get("password", ""),
        )
        manager = MerossManager(http_client=http)
        await manager.async_init()
        await manager.async_device_discovery()
        devs = manager.find_devices()

        # Match by MAC or IP
        for d in devs:
            if getattr(d, "mac", None) == device.mac:
                self._clients[device.device_id] = d
                return d

        raise RuntimeError(f"Meross device {device.mac} not found")

    async def execute(
        self,
        device: RegisteredDevice,
        command: str,
        args: dict[str, Any],
    ) -> CommandResult:
        if command not in COMMANDS:
            return CommandResult(
                success=False,
                data={},
                error=f"Unknown command: {command}",
            )
        start = time.monotonic()
        try:
            client = await self._get_device_client(device)
            if command == "on":
                await client.async_turn_on()
            elif command == "off":
                await client.async_turn_off()
            elif command == "toggle":
                await client.async_toggle()
            elif command == "get_power":
                power = await client.async_get_instant_metrics()
                elapsed = int((time.monotonic() - start) * 1000)
                return CommandResult(
                    success=True,
                    data={"power_w": power.power if power else 0},
                    duration_ms=elapsed,
                )
            elif command == "get_energy":
                elapsed = int((time.monotonic() - start) * 1000)
                return CommandResult(
                    success=True,
                    data={"energy": "not_implemented"},
                    duration_ms=elapsed,
                )

            elapsed = int((time.monotonic() - start) * 1000)
            return CommandResult(
                success=True,
                data={"command": command},
                duration_ms=elapsed,
            )
        except Exception as e:
            elapsed = int((time.monotonic() - start) * 1000)
            logger.error("Meross %s failed: %s", command, e)
            return CommandResult(
                success=False,
                data={},
                error=str(e),
                duration_ms=elapsed,
            )

    async def get_status(self, device: RegisteredDevice) -> DeviceStatus:
        try:
            client = await self._get_device_client(device)
            is_on = client.is_on()
            return DeviceStatus(
                online=True,
                power=is_on,
                attributes={},
                last_updated=datetime.now(timezone.utc),
            )
        except Exception as e:
            return DeviceStatus(
                online=False,
                power=None,
                attributes={"error": str(e)},
                last_updated=datetime.now(timezone.utc),
            )

    async def disconnect(self, device: RegisteredDevice) -> None:  # noqa: B027
        self._clients.pop(device.device_id, None)
