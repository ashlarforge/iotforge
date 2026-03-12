"""Adapter auto-discovery. Import all adapters to register them."""
from __future__ import annotations

from iotforge.adapters.base import DeviceAdapter

# Registry of adapter_name → adapter class
_ADAPTER_REGISTRY: dict[str, type[DeviceAdapter]] = {}


def register_adapter(cls: type[DeviceAdapter]) -> type[DeviceAdapter]:
    """Decorator to register an adapter class."""
    _ADAPTER_REGISTRY[cls.adapter_name] = cls
    return cls


def get_adapter(name: str) -> type[DeviceAdapter]:
    """Get adapter class by name."""
    if name not in _ADAPTER_REGISTRY:
        raise KeyError(f"Unknown adapter: {name}")
    return _ADAPTER_REGISTRY[name]


def list_adapters() -> dict[str, type[DeviceAdapter]]:
    return dict(_ADAPTER_REGISTRY)


def _auto_load() -> None:
    """Import all adapter modules to trigger @register_adapter."""
    import importlib
    import pkgutil
    from pathlib import Path

    pkg_dir = Path(__file__).parent
    for info in pkgutil.iter_modules([str(pkg_dir)]):
        if info.name in ("base", "__init__"):
            continue
        importlib.import_module(f"iotforge.adapters.{info.name}")


_auto_load()
