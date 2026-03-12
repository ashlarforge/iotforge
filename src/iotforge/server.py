# iotforge/src/iotforge/server.py
"""FastMCP server entry point with all MCP tools."""
from __future__ import annotations

import logging
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from mcp.server.fastmcp import FastMCP

from iotforge.config import Settings, load_settings
from iotforge.core.discovery import DiscoveryService
from iotforge.core.registry import DeviceRegistry
from iotforge.core.scanner import Scanner
from iotforge.db.database import Database

logger = logging.getLogger(__name__)

mcp = FastMCP("iotforge")


@dataclass
class IoTGateState:
    db: Database
    registry: DeviceRegistry
    scanner: Scanner
    discovery: DiscoveryService
    settings: Settings
    adapter_instances: dict[str, Any] = field(default_factory=dict)

    def get_adapter_instance(self, adapter_type: str) -> Any:
        """Get or create a singleton adapter instance."""
        from iotforge.adapters import get_adapter
        if adapter_type not in self.adapter_instances:
            cls = get_adapter(adapter_type)
            self.adapter_instances[adapter_type] = cls()
        return self.adapter_instances[adapter_type]


_state: IoTGateState | None = None
_settings: Settings | None = None


async def create_app_state(settings: Settings) -> IoTGateState:
    db = Database(settings.database.path)
    await db.initialize()
    registry = DeviceRegistry(db)
    scanner = Scanner(settings.scanner)
    discovery = DiscoveryService(registry, settings.discovery)
    return IoTGateState(
        db=db,
        registry=registry,
        scanner=scanner,
        discovery=discovery,
        settings=settings,
    )


async def _get_state() -> IoTGateState:
    global _state
    if _state is None:
        if _settings is None:
            raise RuntimeError("IoT Gate not configured")
        _state = await create_app_state(_settings)
    return _state


# ── MCP Tools ───────────────────────────────────────────────


@mcp.tool()
async def lan_discover(
    network_range: str = "192.168.1.0/24",
    scan_type: str = "all",
    timeout_seconds: int = 30,
) -> dict[str, Any]:
    """Discover devices on local network and Bluetooth.

    Scans WiFi/LAN and Bluetooth LE simultaneously.
    Returns a discovery report with new, updated, lost devices.
    """
    state = await _get_state()
    start = time.monotonic()
    results = await state.scanner.discover(
        scan_type=scan_type,
        network_range=network_range,
        timeout_seconds=timeout_seconds,
    )
    now = datetime.now(timezone.utc)
    report = await state.discovery.process_results(results, now)
    elapsed = int((time.monotonic() - start) * 1000)
    d = report.to_dict()
    d["scan_duration_ms"] = elapsed
    return d


@mcp.tool()
async def lan_discover_pending(
    filter_transport: str | None = None,
) -> dict[str, Any]:
    """List devices awaiting manual registration."""
    state = await _get_state()
    pending = await state.registry.list_pending(
        filter_transport=filter_transport
    )
    return {"devices": [p.to_dict() for p in pending]}


@mcp.tool()
async def lan_device_register(
    pending_id: str,
    name: str,
    room: str | None = None,
    adapter_type: str | None = None,
) -> dict[str, Any]:
    """Promote a pending device to the registry."""
    state = await _get_state()
    device = await state.registry.promote_pending(
        pending_id, name=name, room=room,
        adapter_type=adapter_type,
    )
    return device.to_safe_dict()


@mcp.tool()
async def lan_pending_dismiss(
    pending_id: str,
) -> dict[str, Any]:
    """Dismiss a pending device (hide from pending list)."""
    state = await _get_state()
    await state.registry.dismiss_pending(pending_id)
    return {"dismissed": pending_id}


@mcp.tool()
async def lan_device_list(
    filter_type: str | None = None,
    filter_room: str | None = None,
    filter_transport: str | None = None,
    online_only: bool = False,
) -> dict[str, Any]:
    """List registered devices with current status."""
    state = await _get_state()
    devices = await state.registry.list_devices(
        filter_type=filter_type,
        filter_room=filter_room,
        filter_transport=filter_transport,
        online_only=online_only,
    )
    return {"devices": [d.to_safe_dict() for d in devices]}


@mcp.tool()
async def lan_device_control(
    device_id: str,
    command: str,
    args: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Send a command to a device."""
    state = await _get_state()
    device = await state.registry.get(device_id)
    if not device:
        return {
            "success": False,
            "error": f"Device {device_id} not found",
        }

    try:
        adapter = state.get_adapter_instance(device.adapter_type)
    except KeyError:
        return {
            "success": False,
            "error": (
                f"No adapter for type: {device.adapter_type}"
            ),
        }

    result = await adapter.execute(device, command, args or {})
    return result.to_dict()


@mcp.tool()
async def lan_device_status(
    device_id: str,
) -> dict[str, Any]:
    """Get detailed current status of a device."""
    state = await _get_state()
    device = await state.registry.get(device_id)
    if not device:
        return {"error": f"Device {device_id} not found"}

    try:
        adapter = state.get_adapter_instance(device.adapter_type)
    except KeyError:
        return {
            "error": (
                f"No adapter for type: {device.adapter_type}"
            ),
        }

    status = await adapter.get_status(device)
    return status.to_dict()


# ── MCP Resources ───────────────────────────────────────────


@mcp.resource("devices://inventory")
async def device_inventory() -> str:
    """Full device inventory as markdown for LLM context."""
    state = await _get_state()
    devices = await state.registry.list_devices()
    if not devices:
        return "No devices registered."
    lines = [
        "| Name | Type | Transport | Room | Online |",
        "|------|------|-----------|------|--------|",
    ]
    for d in devices:
        lines.append(
            f"| {d.name} | {d.adapter_type} | {d.transport} "
            f"| {d.room or '-'} | {'Yes' if d.online else 'No'} |"
        )
    return "\n".join(lines)


@mcp.resource("devices://pending")
async def pending_inventory() -> str:
    """Pending devices as markdown for LLM context."""
    state = await _get_state()
    pending = await state.registry.list_pending()
    if not pending:
        return "No pending devices."
    lines = [
        "| MAC | Transport | Suggested Adapter | Scans |",
        "|-----|-----------|-------------------|-------|",
    ]
    for p in pending:
        lines.append(
            f"| {p.mac} | {p.transport} "
            f"| {p.suggested_adapter} | {p.scan_count} |"
        )
    return "\n".join(lines)


# ── Entry Point ─────────────────────────────────────────────


def main() -> None:
    """CLI entry point."""
    global _settings
    logging.basicConfig(level=logging.INFO)

    config_path = sys.argv[1] if len(sys.argv) > 1 else None
    _settings = load_settings(config_path)

    transport = _settings.server.transport
    if transport == "sse":
        mcp.run(
            transport="sse",
            host=_settings.server.host,
            port=_settings.server.port,
        )
    else:
        mcp.run()


if __name__ == "__main__":
    main()
