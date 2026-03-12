"""DeviceAdapter abstract base class."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Coroutine
from typing import Any, ClassVar

from iotforge.models import (
    CommandResult,
    DeviceStatus,
    DiscoveredDevice,
    RegisteredDevice,
)

EventCallback = Callable[..., Coroutine[Any, Any, None]]


class DeviceAdapter(ABC):
    """Base class for all device adapters."""

    transport: ClassVar[str]       # "lan" | "ble" | "lan+ble"
    device_type: ClassVar[str]     # "smart_plug" | "tv" | "light"
    adapter_name: ClassVar[str]    # "meross" | "lgtv" | "ble_light"

    @abstractmethod
    async def discover(self) -> list[DiscoveredDevice]:
        """Discover devices this adapter can control."""

    @abstractmethod
    async def connect(self, device: RegisteredDevice) -> None:
        """Establish connection to a device."""

    @abstractmethod
    async def execute(
        self, device: RegisteredDevice, command: str, args: dict[str, Any]
    ) -> CommandResult:
        """Execute a command on a device."""

    @abstractmethod
    async def get_status(self, device: RegisteredDevice) -> DeviceStatus:
        """Get current device status."""

    async def subscribe_events(  # noqa: B027
        self, device: RegisteredDevice, callback: EventCallback
    ) -> None:
        """Subscribe to device events. Optional — default no-op."""

    async def disconnect(self, device: RegisteredDevice) -> None:  # noqa: B027
        """Disconnect from a device. Optional — default no-op."""
