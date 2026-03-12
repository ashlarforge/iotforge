"""Data models for IoT Gate."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass(frozen=True)
class DiscoveredDevice:
    mac: str
    ip: str | None
    ble_address: str | None
    name: str | None
    transport: str
    adapter_type: str
    metadata: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RegisteredDevice:
    device_id: str
    name: str
    room: str | None
    transport: str
    adapter_type: str
    mac: str
    ip: str | None
    ble_address: str | None
    credentials: dict[str, Any]
    rbac_scope: str
    last_seen: datetime
    online: bool
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_safe_dict(self) -> dict[str, Any]:
        """Serialize without credentials."""
        d = asdict(self)
        d.pop("credentials", None)
        d["last_seen"] = self.last_seen.isoformat()
        return d

    def to_dict(self) -> dict[str, Any]:
        return self.to_safe_dict()


@dataclass
class PendingDevice:
    id: str
    mac: str
    ip: str | None
    ble_address: str | None
    name: str | None
    transport: str
    suggested_adapter: str
    metadata: dict[str, Any]
    first_seen: datetime
    last_seen: datetime
    scan_count: int = 1
    dismissed: bool = False

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["first_seen"] = self.first_seen.isoformat()
        d["last_seen"] = self.last_seen.isoformat()
        return d


@dataclass(frozen=True)
class DiscoveryReport:
    new_devices: list[str]
    updated_devices: list[str]
    lost_devices: list[str]
    returned_devices: list[str]
    pending_count: int
    scan_duration_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "new_devices": self.new_devices,
            "new_count": len(self.new_devices),
            "updated_devices": self.updated_devices,
            "updated_count": len(self.updated_devices),
            "lost_devices": self.lost_devices,
            "lost_count": len(self.lost_devices),
            "returned_devices": self.returned_devices,
            "returned_count": len(self.returned_devices),
            "pending_count": self.pending_count,
            "scan_duration_ms": self.scan_duration_ms,
        }


@dataclass(frozen=True)
class CommandResult:
    success: bool
    data: dict[str, Any]
    error: str | None = None
    duration_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DeviceStatus:
    online: bool
    power: bool | None
    attributes: dict[str, Any]
    last_updated: datetime

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["last_updated"] = self.last_updated.isoformat()
        return d


@dataclass(frozen=True)
class DeviceEvent:
    device_id: str
    event_type: str
    timestamp: datetime
    data: dict[str, Any]
    source: str

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["timestamp"] = self.timestamp.isoformat()
        return d


@dataclass
class ScheduledJob:
    id: str
    name: str
    cron: str | None
    device_id: str
    command: str
    args: dict[str, Any]
    next_run: datetime | None = None
    last_run: datetime | None = None
    last_result: str | None = None


@dataclass
class EventSubscription:
    """Persisted in SQLite. Handlers resolved at runtime by name."""
    id: str
    device_id: str
    event_type: str
    webhook_url: str | None = None
    handler_name: str | None = None
    created_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
