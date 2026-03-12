# iotforge/src/iotforge/adapters/ble_light.py
"""BLE light adapter — ELK-BLEDOM (GATT) + LampSmart Pro (ADV)."""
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

CHAR_UUID = "0000fff3-0000-1000-8000-00805f9b34fb"


class ELKBledomProtocol:
    """ELK-BLEDOM GATT command builder."""

    COMMANDS = {
        "on", "off", "set_brightness", "set_rgb",
        "set_color_temp", "set_effect",
    }

    @staticmethod
    def build_command(command: str, args: dict[str, Any]) -> bytes:
        if command == "on":
            return bytes.fromhex("7e0004f00001ff00ef")
        elif command == "off":
            return bytes.fromhex("7e0004000000ff00ef")
        elif command == "set_rgb":
            r = args.get("r", 255)
            g = args.get("g", 255)
            b = args.get("b", 255)
            return bytes(
                [0x7e, 0x00, 0x05, 0x03, r, g, b, 0x00, 0xef]
            )
        elif command == "set_brightness":
            level = min(100, max(0, args.get("brightness", 100)))
            return bytes(
                [0x7e, 0x00, 0x01, level,
                 0x00, 0x00, 0x00, 0x00, 0xef]
            )
        elif command == "set_color_temp":
            temp = min(100, max(0, args.get("temp", 50)))
            return bytes(
                [0x7e, 0x00, 0x02, temp,
                 0x00, 0x00, 0x00, 0x00, 0xef]
            )
        elif command == "set_effect":
            effect = args.get("effect", 0x80)
            speed = min(100, max(0, args.get("speed", 50)))
            return bytes(
                [0x7e, 0x00, 0x03, effect, speed,
                 0x00, 0x00, 0x00, 0xef]
            )
        raise ValueError(f"Unknown ELK command: {command}")


class LampSmartProtocol:
    """LampSmart Pro BLE ADV command builder (placeholder)."""

    COMMANDS = {"on", "off", "set_brightness", "set_color_temp"}

    @staticmethod
    async def send_adv(command: str, args: dict[str, Any]) -> None:
        """Send BLE ADV packet. Requires bleak raw ADV support."""
        logger.warning(
            "LampSmart ADV send not yet implemented: %s", command
        )


@register_adapter
class BLELightAdapter(DeviceAdapter):
    transport = "ble"
    device_type = "light"
    adapter_name = "ble_light"

    def __init__(self) -> None:
        self._clients: dict[str, Any] = {}

    async def discover(self) -> list[DiscoveredDevice]:
        return []

    async def connect(self, device: RegisteredDevice) -> None:  # noqa: B027
        pass

    async def _get_ble_client(
        self, device: RegisteredDevice
    ) -> Any:
        if device.device_id in self._clients:
            client = self._clients[device.device_id]
            if client.is_connected:
                return client

        try:
            from bleak import BleakClient
        except ImportError as exc:
            raise RuntimeError(
                "bleak not installed. "
                "Install with: pip install iotforge[ble]"
            ) from exc
        addr = device.ble_address or device.mac
        client = BleakClient(addr)
        await client.connect()
        self._clients[device.device_id] = client
        return client

    async def execute(
        self, device: RegisteredDevice, command: str,
        args: dict[str, Any],
    ) -> CommandResult:
        protocol = device.metadata.get(
            "ble_protocol", "elk_bledom"
        )

        if protocol == "lampsmart_pro":
            valid = LampSmartProtocol.COMMANDS
        else:
            valid = ELKBledomProtocol.COMMANDS

        if command not in valid:
            return CommandResult(
                success=False, data={},
                error=f"Unknown command: {command}",
            )

        start = time.monotonic()
        try:
            if protocol == "lampsmart_pro":
                await LampSmartProtocol.send_adv(command, args)
            else:
                payload = ELKBledomProtocol.build_command(
                    command, args
                )
                client = await self._get_ble_client(device)
                await client.write_gatt_char(CHAR_UUID, payload)

            elapsed = int((time.monotonic() - start) * 1000)
            return CommandResult(
                success=True,
                data={"command": command},
                duration_ms=elapsed,
            )
        except Exception as e:
            elapsed = int((time.monotonic() - start) * 1000)
            logger.error("BLE light %s failed: %s", command, e)
            return CommandResult(
                success=False, data={}, error=str(e),
                duration_ms=elapsed,
            )

    async def get_status(
        self, device: RegisteredDevice
    ) -> DeviceStatus:
        try:
            client = await self._get_ble_client(device)
            return DeviceStatus(
                online=client.is_connected,
                power=None,
                attributes={},
                last_updated=datetime.now(timezone.utc),
            )
        except Exception:
            return DeviceStatus(
                online=False, power=None, attributes={},
                last_updated=datetime.now(timezone.utc),
            )

    async def disconnect(self, device: RegisteredDevice) -> None:
        client = self._clients.pop(device.device_id, None)
        if client:
            try:
                await client.disconnect()
            except Exception:
                pass
