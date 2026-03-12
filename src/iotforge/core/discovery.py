# iotforge/src/iotforge/core/discovery.py
"""Discovery service — bridges scanning to registry."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime

from iotforge.config import DiscoveryConfig
from iotforge.core.registry import DeviceRegistry
from iotforge.models import (
    DiscoveredDevice,
    DiscoveryReport,
    PendingDevice,
    RegisteredDevice,
)

logger = logging.getLogger(__name__)


class DiscoveryService:
    """Process scan results into registry updates."""

    def __init__(
        self,
        registry: DeviceRegistry,
        config: DiscoveryConfig,
    ) -> None:
        self._registry = registry
        self._config = config

    async def process_results(
        self,
        discovered: list[DiscoveredDevice],
        scan_time: datetime,
    ) -> DiscoveryReport:
        new_ids: list[str] = []
        updated_ids: list[str] = []
        returned_ids: list[str] = []
        seen_macs: set[str] = set()

        for d in discovered:
            seen_macs.add(d.mac.upper())

            # Check if already registered
            existing = await self._registry.find_by_mac(d.mac)
            if existing is None and d.ble_address:
                existing = await self._registry.find_by_ble_address(
                    d.ble_address
                )

            if existing:
                was_offline = not existing.online
                await self._registry.update_last_seen(
                    existing.device_id, scan_time,
                    ip=d.ip, online=True,
                )
                if was_offline:
                    returned_ids.append(existing.device_id)
                else:
                    updated_ids.append(existing.device_id)
                continue

            # Unknown device
            if self._config.auto_register:
                device_id = str(uuid.uuid4())
                device = RegisteredDevice(
                    device_id=device_id,
                    name=d.name or f"Device {d.mac[-8:]}",
                    room=None,
                    transport=d.transport,
                    adapter_type=d.adapter_type,
                    mac=d.mac,
                    ip=d.ip,
                    ble_address=d.ble_address,
                    credentials={},
                    rbac_scope=f"lan:control:{d.adapter_type}",
                    last_seen=scan_time,
                    online=True,
                )
                await self._registry.register(device)
                new_ids.append(device_id)
                logger.info(
                    "Auto-registered %s (%s)", d.mac, d.adapter_type
                )
            else:
                await self._handle_pending(d, scan_time)

        # Mark stale devices offline
        lost_ids = await self._mark_stale(seen_macs, scan_time)
        pending = await self._registry.list_pending()

        return DiscoveryReport(
            new_devices=new_ids,
            updated_devices=updated_ids,
            lost_devices=lost_ids,
            returned_devices=returned_ids,
            pending_count=len(pending),
            scan_duration_ms=0,
        )

    async def _handle_pending(
        self, d: DiscoveredDevice, scan_time: datetime
    ) -> None:
        existing = await self._registry.find_pending_by_mac(d.mac)
        if existing:
            await self._registry.update_pending_seen(
                existing.id, scan_time
            )
        else:
            pd = PendingDevice(
                id=str(uuid.uuid4()),
                mac=d.mac,
                ip=d.ip,
                ble_address=d.ble_address,
                name=d.name,
                transport=d.transport,
                suggested_adapter=d.adapter_type,
                metadata=d.metadata,
                first_seen=scan_time,
                last_seen=scan_time,
            )
            await self._registry.add_pending(pd)
            logger.info("Pending: %s (%s)", d.mac, d.adapter_type)

    async def _mark_stale(
        self, seen_macs: set[str], scan_time: datetime
    ) -> list[str]:
        lost: list[str] = []
        all_devices = await self._registry.list_devices(online_only=True)
        threshold = self._config.staleness_threshold
        for dev in all_devices:
            if dev.mac in seen_macs:
                continue
            age = (scan_time - dev.last_seen).total_seconds()
            if age > threshold:
                await self._registry.mark_offline(dev.device_id)
                lost.append(dev.device_id)
                logger.info(
                    "Lost: %s (%s)", dev.mac, dev.device_id
                )
        return lost
