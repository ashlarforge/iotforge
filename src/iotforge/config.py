"""Configuration loading from YAML file."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 8765
    transport: str = "stdio"
    sse_api_key: str = ""


@dataclass
class DatabaseConfig:
    path: str = "iot_gate.db"


@dataclass
class ScannerConfig:
    network_range: str = "192.168.1.0/24"
    ble_adapter: str = "hci0"
    scan_method: str = "nmap"


@dataclass
class ScheduledScanConfig:
    enabled: bool = False
    cron: str = "0 */6 * * *"
    scan_type: str = "all"


@dataclass
class DiscoveryConfig:
    auto_register: bool = True
    scheduled_scan: ScheduledScanConfig = field(
        default_factory=ScheduledScanConfig
    )
    staleness_threshold: int = 3600


@dataclass
class RateLimitConfig:
    control_commands: int = 60
    discovery_scans: int = 5


@dataclass
class Settings:
    server: ServerConfig = field(default_factory=ServerConfig)
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    scanner: ScannerConfig = field(default_factory=ScannerConfig)
    discovery: DiscoveryConfig = field(default_factory=DiscoveryConfig)
    rate_limit: RateLimitConfig = field(default_factory=RateLimitConfig)
    adapters: dict[str, dict[str, Any]] = field(default_factory=dict)


def load_settings(config_path: str | Path | None = None) -> Settings:
    """Load settings from YAML file, env var, or defaults."""
    if config_path is None:
        config_path = os.environ.get("IOT_GATE_CONFIG", "config.yaml")
    path = Path(config_path)
    if not path.exists():
        return Settings()

    with open(path) as f:
        raw = yaml.safe_load(f) or {}

    settings = Settings()
    if "server" in raw:
        settings.server = ServerConfig(**raw["server"])
    if "database" in raw:
        settings.database = DatabaseConfig(**raw["database"])
    if "scanner" in raw:
        settings.scanner = ScannerConfig(**raw["scanner"])
    if "discovery" in raw:
        disc = raw["discovery"].copy()
        sched = disc.pop("scheduled_scan", {})
        settings.discovery = DiscoveryConfig(
            scheduled_scan=ScheduledScanConfig(**sched),
            **disc,
        )
    if "rate_limit" in raw:
        settings.rate_limit = RateLimitConfig(**raw["rate_limit"])
    if "adapters" in raw:
        settings.adapters = raw["adapters"]
    return settings
