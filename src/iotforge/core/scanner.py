# iotforge/src/iotforge/core/scanner.py
"""Dual-transport device scanner (LAN + BLE)."""
from __future__ import annotations

import asyncio
import logging
import xml.etree.ElementTree as ET
from typing import Any

from iotforge.config import ScannerConfig
from iotforge.models import DiscoveredDevice

logger = logging.getLogger(__name__)

# OUI prefix → adapter_type mapping
OUI_MAP: dict[str, str] = {
    "48:E1:E9": "meross",
    "C4:E7:AE": "meross",
    "34:29:8F": "meross",
    "18:7F:88": "arlo",
}

# BLE name prefix → (adapter_type, metadata)
BLE_NAME_MAP: dict[str, tuple[str, dict[str, Any]]] = {
    "ELK-BLEDDM": ("ble_light", {"ble_protocol": "elk_bledom"}),
    "LotusLantern": ("ble_light", {"ble_protocol": "elk_bledom"}),
    "LampSmart": ("ble_light", {"ble_protocol": "lampsmart_pro"}),
}


async def _run_nmap(network_range: str) -> str:
    """Run nmap and return XML output."""
    proc = await asyncio.create_subprocess_exec(
        "nmap", "-sn", "-oX", "-", network_range,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    if proc.returncode != 0:
        logger.warning("nmap failed: %s", stderr.decode())
    return stdout.decode()


def _parse_nmap_xml(xml_str: str) -> list[DiscoveredDevice]:
    """Parse nmap XML output into DiscoveredDevice list."""
    devices: list[DiscoveredDevice] = []
    try:
        root = ET.fromstring(xml_str)
    except ET.ParseError:
        logger.error("Failed to parse nmap XML")
        return devices

    for host in root.findall("host"):
        status = host.find("status")
        if status is None or status.get("state") != "up":
            continue

        ip = None
        mac = None
        vendor = None
        for addr in host.findall("address"):
            if addr.get("addrtype") == "ipv4":
                ip = addr.get("addr")
            elif addr.get("addrtype") == "mac":
                mac = addr.get("addr", "")
                vendor = addr.get("vendor", "")

        if not mac:
            continue

        name = None
        hostnames = host.find("hostnames")
        if hostnames is not None:
            hn = hostnames.find("hostname")
            if hn is not None:
                name = hn.get("name")

        adapter = _guess_adapter_from_oui(mac)
        devices.append(DiscoveredDevice(
            mac=mac,
            ip=ip,
            ble_address=None,
            name=name,
            transport="lan",
            adapter_type=adapter,
            metadata={"vendor": vendor},
        ))
    return devices


def _guess_adapter_from_oui(mac: str) -> str:
    prefix = mac[:8].upper()
    return OUI_MAP.get(prefix, "unknown")


def _guess_adapter_from_ble_name(name: str | None) -> tuple[str, dict[str, Any]]:
    if not name:
        return "unknown", {}
    for prefix, (adapter, meta) in BLE_NAME_MAP.items():
        if name.startswith(prefix):
            return adapter, meta
    return "unknown", {}


try:
    from bleak import BleakScanner
except ImportError:
    BleakScanner = None  # type: ignore[assignment,misc]


class Scanner:
    """Dual-transport device scanner."""

    def __init__(self, config: ScannerConfig) -> None:
        self._config = config

    async def discover(
        self,
        scan_type: str = "all",
        network_range: str | None = None,
        timeout_seconds: int = 30,
    ) -> list[DiscoveredDevice]:
        """Run discovery scan. scan_type: 'lan', 'ble', or 'all'."""
        results: list[DiscoveredDevice] = []
        tasks = []
        if scan_type in ("lan", "all"):
            tasks.append(self.scan_lan(network_range))
        if scan_type in ("ble", "all"):
            tasks.append(self.scan_ble(timeout_seconds))
        for coro in asyncio.as_completed(tasks):
            results.extend(await coro)
        return results

    async def scan_lan(
        self, network_range: str | None = None
    ) -> list[DiscoveredDevice]:
        """Scan LAN using nmap."""
        nr = network_range or self._config.network_range
        xml_out = await _run_nmap(nr)
        return _parse_nmap_xml(xml_out)

    async def scan_ble(
        self, timeout: int = 10
    ) -> list[DiscoveredDevice]:
        """Scan BLE using bleak."""
        if BleakScanner is None:
            logger.warning("bleak not installed, skipping BLE scan")
            return []

        scanner = BleakScanner(adapter=self._config.ble_adapter)
        discovered = await scanner.discover(timeout=timeout)
        devices: list[DiscoveredDevice] = []
        for d in discovered:
            adapter, meta = _guess_adapter_from_ble_name(d.name)
            meta["rssi"] = getattr(d, "rssi", None)
            devices.append(DiscoveredDevice(
                mac=d.address,
                ip=None,
                ble_address=d.address,
                name=d.name,
                transport="ble",
                adapter_type=adapter,
                metadata=meta,
            ))
        return devices
