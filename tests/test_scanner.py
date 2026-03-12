# iotforge/tests/test_scanner.py
"""Tests for dual-transport scanner."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from iotforge.config import ScannerConfig
from iotforge.core.scanner import Scanner
from iotforge.models import DiscoveredDevice

NMAP_XML = """<?xml version="1.0"?>
<nmaprun>
  <host>
    <status state="up"/>
    <address addr="192.168.1.49" addrtype="ipv4"/>
    <address addr="48:E1:E9:AA:BB:CC" addrtype="mac"
             vendor="Chengdu Meross Technology"/>
    <hostnames><hostname name="meross-plug"/></hostnames>
  </host>
</nmaprun>
"""


class TestLANScanner:
    @pytest.mark.asyncio
    async def test_lan_scan_parses_nmap(self) -> None:
        config = ScannerConfig(
            network_range="192.168.1.0/24", scan_method="nmap"
        )
        scanner = Scanner(config)
        with patch(
            "iotforge.core.scanner._run_nmap",
            return_value=NMAP_XML,
        ):
            results = await scanner.scan_lan()
        assert len(results) == 1
        assert results[0].mac == "48:E1:E9:AA:BB:CC"
        assert results[0].ip == "192.168.1.49"

    @pytest.mark.asyncio
    async def test_scan_all_merges_transports(self) -> None:
        config = ScannerConfig()
        scanner = Scanner(config)
        lan_device = DiscoveredDevice(
            mac="AA:BB:CC:DD:EE:FF", ip="192.168.1.1",
            ble_address=None, name="LAN Dev",
            transport="lan", adapter_type="unknown", metadata={},
        )
        ble_device = DiscoveredDevice(
            mac="BE:27:1F:00:12:79", ip=None,
            ble_address="BE:27:1F:00:12:79", name="ELK-BLEDDM",
            transport="ble", adapter_type="ble_light", metadata={},
        )
        with patch.object(
            scanner, "scan_lan", return_value=[lan_device]
        ), patch.object(
            scanner, "scan_ble", return_value=[ble_device]
        ):
            results = await scanner.discover(scan_type="all")
        assert len(results) == 2


class TestBLEScanner:
    @pytest.mark.asyncio
    async def test_ble_scan_discovers_elk(self) -> None:
        config = ScannerConfig(ble_adapter="hci0")
        scanner = Scanner(config)

        mock_device = MagicMock()
        mock_device.address = "BE:27:1F:00:12:79"
        mock_device.name = "ELK-BLEDDM"
        mock_device.rssi = -55

        with patch(
            "iotforge.core.scanner.BleakScanner"
        ) as MockScanner:
            instance = MockScanner.return_value
            instance.discover = AsyncMock(
                return_value=[mock_device]
            )
            results = await scanner.scan_ble()

        assert len(results) == 1
        assert results[0].ble_address == "BE:27:1F:00:12:79"
        assert results[0].adapter_type == "ble_light"
