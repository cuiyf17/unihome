# ruff: noqa: E402, F401, F811, F821, F822
"""SmartCore Matter 1.3 Dynamic Bridge Manager (Native HA Host + HAMH Migration + Google Home)."""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


import asyncio
import secrets as _secrets
from collections.abc import Iterable, Mapping
from contextlib import suppress
import ipaddress
import logging
import os
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from unihome.net.jsonwire import dumps_compact as _json_dumps

from .._util import run_blocking
from ..native import get_native_core
from ._common import async_register_mdns_service
from .hamh_migrator import (
    _probe_tcp_listening,
    check_matter_port_conflict,
    compile_hamh_filter,
    scan_hamh_installations,
)
from .hap_storage import resolve_storage_dir

_LOG = logging.getLogger(__name__)
_STORE_VERSION = 1
_STORE_KEY = "unihome.smartcore_matter"


_WEAK_MATTER_PASSCODES = frozenset({
    20202021, 12345678, 87654321,
    11111111, 22222222, 33333333, 44444444, 55555555,
    66666666, 77777777, 88888888, 99999999,
})


def _generate_random_matter_credentials() -> tuple[int, int]:
    with suppress(Exception):
        nat = get_native_core()
        fn = getattr(nat, "matter_generate_random_credentials_py", None)
        if callable(fn):
            disc, pc = fn()
            return int(disc), int(pc)
    disc = _secrets.randbelow(4096)
    while True:
        pc = 1 + _secrets.randbelow(99_999_998)
        if pc not in _WEAK_MATTER_PASSCODES:
            return disc, pc


def _resolve_matter_country(hass: Any) -> str:
    raw = str(getattr(getattr(hass, "config", None), "country", "") or "").strip().upper()
    return raw if len(raw) == 2 and raw.isalpha() and raw.isascii() else "US"


def _default_matter_cfg(hass: HomeAssistant, *, storage_dir: Path | None = None) -> dict[str, Any]:
    resolved_dir = storage_dir if storage_dir is not None else resolve_storage_dir(hass)
    fabrics_path = resolved_dir / "unihome_smartcore_matter_fabrics.json"
    _disc, _pc = _generate_random_matter_credentials()
    return {
        "enabled": False,
        "listen_port": 5540,
        "vendor_id": 0xFFF1,
        "product_id": 0x8000,
        "vendor_name": "UniHome",
        "product_name": "UniHome SmartCore Matter Bridge",
        "node_label": "UniHome SmartCore Bridge",
        "location": _resolve_matter_country(hass),
        "discriminator": _disc,
        "passcode": _pc,
        "pbkdf2_iterations": 1000,
        "storage_path": str(fabrics_path),
        "unique_id": "unihome-smartcore-matter",
        "hardware_version": 1,
        "hardware_version_string": "1.0",
        "software_version": 1,
        "software_version_string": "1.3.0",
        "auto_open_commissioning": True,
        "strip_global_ipv6": True,
        "mdns_interface": "",
        "filter": {
            "mode": "include",
            "domains": ["light", "switch", "climate", "cover", "fan"],
            "areas": [],
            "labels": [],
            "platforms": [],
            "include_entities": [],
            "include_patterns": [],
            "exclude_domains": [],
            "exclude_areas": [],
            "exclude_labels": [],
            "exclude_platforms": [],
            "exclude_entities": [],
            "exclude_patterns": [],
        },
        "feature_flags": {},
        "imported_from_hamh": None,
    }


from .base import ManagedBridge


_load_split_part('_smartcore_matter_smartcoremattermanager_1_1', globals())
_load_split_part('_smartcore_matter_smartcoremattermanager_2_2', globals())
class SmartCoreMatterManager(_SmartCoreMatterManagerSplitMixin1, _SmartCoreMatterManagerSplitMixin2, ManagedBridge):
    """Native Rust Matter Bridge supporting Google Home (Gemini Home), Apple Home, & HAMH migration."""
    __slots__ = (
        "_bridged_eids",
        "_comm_mdns_handles",
        "_config",
        "_last_port_conflict",
        "_last_saved_json",
        "_mdns_handles",
        "_mdns_watch_task",
        "_op_mdns_by_key",
        "_pairing_cache",
        "_running",
        "_save_lock",
        "_server",
        "_store",
        "hass",
        "omni",
    )
    def __init__(self, hass: HomeAssistant, omni: Any) -> None:
        self.hass = hass
        self.omni = omni
        self._store: Store[dict[str, Any]] = Store(hass, _STORE_VERSION, _STORE_KEY, private=True)
        self._config: dict[str, Any] = {}
        self._server: Any = None
        self._comm_mdns_handles: list[tuple[Any, Any]] = []
        self._op_mdns_by_key: dict[tuple[str, int, int], tuple[Any, Any]] = {}
        self._mdns_handles: list[tuple[Any, Any]] = []
        self._mdns_watch_task: asyncio.Task[None] | None = None
        self._running = False
        self._bridged_eids: frozenset[str] | None = None
        self._last_port_conflict: dict[str, Any] | None = None
        self._pairing_cache: dict[tuple[int, int, int, int], dict[str, Any]] = {}
        self._last_saved_json: str | None = None
        self._save_lock: asyncio.Lock | None = None


__all__ = ["SmartCoreMatterManager"]
