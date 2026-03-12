# iotforge/src/iotforge/core/registry.py
"""Device registry — CRUD for devices and pending devices."""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from iotforge.db.database import Database
from iotforge.models import PendingDevice, RegisteredDevice


class DeviceRegistry:
    """CRUD operations over the devices and pending_devices tables."""

    def __init__(self, db: Database) -> None:
        self._db = db

    # ── Registered devices ──────────────────────────────────────

    async def register(self, device: RegisteredDevice) -> None:
        await self._db.execute(
            "INSERT OR REPLACE INTO devices "
            "(device_id, name, room, transport, adapter_type, mac, ip, "
            "ble_address, credentials_enc, rbac_scope, metadata, "
            "last_seen, online) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                device.device_id, device.name, device.room,
                device.transport, device.adapter_type,
                device.mac.upper(),
                device.ip, device.ble_address,
                json.dumps(device.credentials),
                device.rbac_scope,
                json.dumps(device.metadata),
                device.last_seen.isoformat(),
                int(device.online),
            ),
        )

    async def get(self, device_id: str) -> RegisteredDevice | None:
        row = await self._db.fetchone(
            "SELECT * FROM devices WHERE device_id = ?", (device_id,)
        )
        return self._row_to_device(row) if row else None

    async def find_by_mac(self, mac: str) -> RegisteredDevice | None:
        row = await self._db.fetchone(
            "SELECT * FROM devices WHERE mac = ?", (mac.upper(),)
        )
        return self._row_to_device(row) if row else None

    async def find_by_ble_address(
        self, addr: str
    ) -> RegisteredDevice | None:
        row = await self._db.fetchone(
            "SELECT * FROM devices WHERE ble_address = ?", (addr,)
        )
        return self._row_to_device(row) if row else None

    async def list_devices(
        self,
        filter_type: str | None = None,
        filter_room: str | None = None,
        filter_transport: str | None = None,
        online_only: bool = False,
    ) -> list[RegisteredDevice]:
        sql = "SELECT * FROM devices WHERE 1=1"
        params: list[Any] = []
        if filter_type:
            sql += " AND adapter_type = ?"
            params.append(filter_type)
        if filter_room:
            sql += " AND room = ?"
            params.append(filter_room)
        if filter_transport:
            sql += " AND transport = ?"
            params.append(filter_transport)
        if online_only:
            sql += " AND online = 1"
        rows = await self._db.fetchall(sql, tuple(params))
        return [self._row_to_device(r) for r in rows]

    async def update_last_seen(
        self,
        device_id: str,
        last_seen: datetime,
        ip: str | None = None,
        online: bool = True,
    ) -> None:
        if ip is not None:
            await self._db.execute(
                "UPDATE devices SET last_seen = ?, ip = ?, online = ? "
                "WHERE device_id = ?",
                (last_seen.isoformat(), ip, int(online), device_id),
            )
        else:
            await self._db.execute(
                "UPDATE devices SET last_seen = ?, online = ? "
                "WHERE device_id = ?",
                (last_seen.isoformat(), int(online), device_id),
            )

    async def mark_offline(self, device_id: str) -> None:
        await self._db.execute(
            "UPDATE devices SET online = 0 WHERE device_id = ?",
            (device_id,),
        )

    # ── Pending devices ─────────────────────────────────────────

    async def add_pending(self, pd: PendingDevice) -> None:
        await self._db.execute(
            "INSERT OR REPLACE INTO pending_devices "
            "(id, mac, ip, ble_address, name, transport, "
            "suggested_adapter, metadata, first_seen, last_seen, "
            "scan_count, dismissed) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                pd.id, pd.mac.upper(), pd.ip, pd.ble_address, pd.name,
                pd.transport, pd.suggested_adapter,
                json.dumps(pd.metadata),
                pd.first_seen.isoformat(),
                pd.last_seen.isoformat(),
                pd.scan_count, int(pd.dismissed),
            ),
        )

    async def list_pending(
        self, filter_transport: str | None = None
    ) -> list[PendingDevice]:
        sql = "SELECT * FROM pending_devices WHERE dismissed = 0"
        params: list[Any] = []
        if filter_transport:
            sql += " AND transport = ?"
            params.append(filter_transport)
        rows = await self._db.fetchall(sql, tuple(params))
        return [self._row_to_pending(r) for r in rows]

    async def find_pending_by_mac(
        self, mac: str
    ) -> PendingDevice | None:
        row = await self._db.fetchone(
            "SELECT * FROM pending_devices WHERE mac = ?",
            (mac.upper(),),
        )
        return self._row_to_pending(row) if row else None

    async def update_pending_seen(
        self, pending_id: str, last_seen: datetime
    ) -> None:
        await self._db.execute(
            "UPDATE pending_devices "
            "SET last_seen = ?, scan_count = scan_count + 1 "
            "WHERE id = ?",
            (last_seen.isoformat(), pending_id),
        )

    async def dismiss_pending(self, pending_id: str) -> None:
        await self._db.execute(
            "UPDATE pending_devices SET dismissed = 1 WHERE id = ?",
            (pending_id,),
        )

    async def promote_pending(
        self,
        pending_id: str,
        name: str,
        room: str | None = None,
        adapter_type: str | None = None,
    ) -> RegisteredDevice:
        row = await self._db.fetchone(
            "SELECT * FROM pending_devices WHERE id = ?",
            (pending_id,),
        )
        if not row:
            raise ValueError(f"Pending device {pending_id} not found")
        pd = self._row_to_pending(row)
        device = RegisteredDevice(
            device_id=str(uuid.uuid4()),
            name=name,
            room=room,
            transport=pd.transport,
            adapter_type=adapter_type or pd.suggested_adapter,
            mac=pd.mac,
            ip=pd.ip,
            ble_address=pd.ble_address,
            credentials={},
            rbac_scope=f"lan:control:{adapter_type or pd.suggested_adapter}",
            last_seen=pd.last_seen,
            online=True,
        )
        await self.register(device)
        await self._db.execute(
            "DELETE FROM pending_devices WHERE id = ?", (pending_id,)
        )
        return device

    # ── Row mapping ─────────────────────────────────────────────

    @staticmethod
    def _row_to_device(row: Any) -> RegisteredDevice:
        creds: dict[str, Any] = {}
        if row["credentials_enc"]:
            try:
                creds = json.loads(row["credentials_enc"])
            except (json.JSONDecodeError, TypeError):
                pass
        meta: dict[str, Any] = {}
        if row["metadata"]:
            try:
                meta = json.loads(row["metadata"])
            except (json.JSONDecodeError, TypeError):
                pass
        return RegisteredDevice(
            device_id=row["device_id"],
            name=row["name"],
            room=row["room"],
            transport=row["transport"],
            adapter_type=row["adapter_type"],
            mac=row["mac"],
            ip=row["ip"],
            ble_address=row["ble_address"],
            credentials=creds,
            rbac_scope=row["rbac_scope"],
            last_seen=datetime.fromisoformat(row["last_seen"]),
            online=bool(row["online"]),
            metadata=meta,
        )

    @staticmethod
    def _row_to_pending(row: Any) -> PendingDevice:
        meta: dict[str, Any] = {}
        if row["metadata"]:
            try:
                meta = json.loads(row["metadata"])
            except (json.JSONDecodeError, TypeError):
                pass
        return PendingDevice(
            id=row["id"],
            mac=row["mac"],
            ip=row["ip"],
            ble_address=row["ble_address"],
            name=row["name"],
            transport=row["transport"],
            suggested_adapter=row["suggested_adapter"],
            metadata=meta,
            first_seen=datetime.fromisoformat(row["first_seen"]),
            last_seen=datetime.fromisoformat(row["last_seen"]),
            scan_count=row["scan_count"],
            dismissed=bool(row["dismissed"]),
        )
