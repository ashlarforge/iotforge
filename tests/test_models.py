"""Tests for data models."""
from __future__ import annotations

from datetime import datetime, timezone

from iotforge.models import (
    CommandResult,
    DiscoveredDevice,
    DiscoveryReport,
    RegisteredDevice,
)


class TestDiscoveredDevice:
    def test_create_lan_device(self) -> None:
        d = DiscoveredDevice(
            mac="48:E1:E9:AA:BB:CC",
            ip="192.168.1.49",
            ble_address=None,
            name="Meross plug",
            transport="lan",
            adapter_type="meross",
            metadata={"vendor": "Chengdu Meross"},
        )
        assert d.transport == "lan"
        assert d.ble_address is None
        data = d.to_dict()
        assert data["mac"] == "48:E1:E9:AA:BB:CC"

    def test_create_ble_device(self) -> None:
        d = DiscoveredDevice(
            mac="BE:27:1F:00:12:79",
            ip=None,
            ble_address="BE:27:1F:00:12:79",
            name="ELK-BLEDDM",
            transport="ble",
            adapter_type="ble_light",
            metadata={"ble_protocol": "elk_bledom"},
        )
        assert d.ip is None
        assert d.ble_address is not None


class TestRegisteredDevice:
    def test_to_dict_excludes_credentials(self) -> None:
        d = RegisteredDevice(
            device_id="uuid-1",
            name="Living Room Plug",
            room="living_room",
            transport="lan",
            adapter_type="meross",
            mac="48:E1:E9:AA:BB:CC",
            ip="192.168.1.49",
            ble_address=None,
            credentials={"email": "secret@test.com"},
            rbac_scope="lan:control:meross",
            last_seen=datetime(2026, 3, 12, tzinfo=timezone.utc),
            online=True,
        )
        data = d.to_safe_dict()
        assert "credentials" not in data
        assert data["device_id"] == "uuid-1"


class TestCommandResult:
    def test_success(self) -> None:
        r = CommandResult(success=True, data={"power": "on"})
        assert r.success is True
        assert r.to_dict()["data"]["power"] == "on"

    def test_failure(self) -> None:
        r = CommandResult(success=False, data={}, error="timeout")
        assert r.error == "timeout"


class TestDiscoveryReport:
    def test_summary(self) -> None:
        r = DiscoveryReport(
            new_devices=["a"],
            updated_devices=["b", "c"],
            lost_devices=[],
            returned_devices=["d"],
            pending_count=1,
            scan_duration_ms=1200,
        )
        d = r.to_dict()
        assert d["new_count"] == 1
        assert d["updated_count"] == 2
