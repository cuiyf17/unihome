# ruff: noqa: E402, F401, F811, F821, F822
"""SmartCore HAP Bridge Manager: zero-re-pairing HA/Homebridge takeover, opt-in multi-bridge, SVG QR & rollback."""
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
from collections.abc import Iterable, Mapping
from contextlib import suppress
import fnmatch
import hashlib
import logging
from pathlib import Path
import secrets
import shutil
import socket
import string
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from unihome.net.jsonwire import dumps_compact as _json_dumps, loads as _json_loads

from .._util import run_blocking
from ..native import get_native_core
from ._common import async_register_mdns_service, atomic_write_json, read_json_file
from .hap_storage import (
    collect_ha_entity_registry_records,
    parse_ha_homekit_storage,
    parse_homebridge_persist,
    resolve_ha_aid_aliases,
    resolve_storage_dir,
)

_LOG = logging.getLogger(__name__)
_STORE_VERSION = 1
_STORE_KEY = "unihome.smartcore_hap"
_ROOM_BRIDGE_SAFE_CAP = 149
_HAP_FORBIDDEN_PINS = frozenset({
    "000-00-000",
    "111-11-111",
    "222-22-222",
    "333-33-333",
    "444-44-444",
    "555-55-555",
    "666-66-666",
    "777-77-777",
    "888-88-888",
    "999-99-999",
    "123-45-678",
    "876-54-321",
})


def _random_pincode() -> str:
    while True:
        raw = f"{secrets.randbelow(100_000_000):08d}"
        pin = f"{raw[:3]}-{raw[3:5]}-{raw[5:]}"
        if pin not in _HAP_FORBIDDEN_PINS:
            return pin


def _random_setup_id() -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(4))


def _random_mac() -> str:
    mac_bytes = [0x02, *(secrets.randbits(8) for _ in range(5))]
    return ":".join(f"{b:02X}" for b in mac_bytes)


def _parse_client_permission(val: Any) -> int:
    """Normalize HA ``client_properties`` entries (`int` or ``{\"permissions\": int}``)."""
    if isinstance(val, Mapping):
        val = val.get("permissions", 1)
    if isinstance(val, bool):
        return int(val)
    try:
        return int(val)
    except (TypeError, ValueError):
        return 1


def _lower_set(vals: Any) -> frozenset[str]:
    if not isinstance(vals, Iterable) or isinstance(vals, (str, bytes, Mapping)):
        return frozenset()
    return frozenset(str(x).strip().lower() for x in vals if str(x).strip())


def _lower_globs(vals: Any) -> tuple[str, ...]:
    if not isinstance(vals, Iterable) or isinstance(vals, (str, bytes, Mapping)):
        return ()
    return tuple(str(x).strip().lower() for x in vals if str(x).strip())


def _sanitize_entity_config(raw: Any) -> dict[str, dict[str, str]]:
    """Keep only HAP-relevant string fields (``name``, ``type``) from ``entity_config``."""
    if not isinstance(raw, Mapping):
        return {}
    out: dict[str, dict[str, str]] = {}
    for eid, cfg in raw.items():
        eid_s = str(eid or "").strip()
        if not eid_s or not isinstance(cfg, Mapping):
            continue
        cleaned: dict[str, str] = {}
        for key in ("name", "type"):
            val = cfg.get(key)
            if isinstance(val, str):
                s = val.strip()
                if s:
                    cleaned[key] = s
        if cleaned:
            out[eid_s] = cleaned
    return out


_NATIVE_HAP_FILTER_CLS: Any = False


def _get_compiled_filter_cls() -> Any:
    global _NATIVE_HAP_FILTER_CLS
    if _NATIVE_HAP_FILTER_CLS is False:
        try:
            _NATIVE_HAP_FILTER_CLS = getattr(get_native_core(), "CompiledEntityFilter", None)
        except Exception:
            _NATIVE_HAP_FILTER_CLS = None
        if not callable(_NATIVE_HAP_FILTER_CLS):
            _NATIVE_HAP_FILTER_CLS = None
    return _NATIVE_HAP_FILTER_CLS


def _filter_hap_snapshots(snaps: list[dict[str, Any]], flt: Any) -> list[dict[str, Any]]:
    """Apply an imported HA HomeKit filter (include/exclude domains, entities, globs) via Rust."""
    if not isinstance(flt, Mapping) or not flt:
        return snaps
    flt_cls = _get_compiled_filter_cls()
    if flt_cls is not None:
        with suppress(Exception):
            compiled = flt_cls(flt)
            if compiled.is_passthrough():
                return snaps
            return list(compiled.filter_snapshots(snaps))
    inc_entities = _lower_set(flt.get("include_entities"))
    inc_domains = _lower_set(flt.get("include_domains"))
    inc_globs = _lower_globs(flt.get("include_entity_globs"))
    exc_entities = _lower_set(flt.get("exclude_entities"))
    exc_domains = _lower_set(flt.get("exclude_domains"))
    exc_globs = _lower_globs(flt.get("exclude_entity_globs"))
    has_inc = bool(inc_entities or inc_domains or inc_globs)
    if not (has_inc or exc_entities or exc_domains or exc_globs):
        return snaps

    out: list[dict[str, Any]] = []
    for snap in snaps:
        eid = str(snap.get("entity_id") or "").strip().lower()
        if not eid:
            continue
        dom = str(snap.get("domain") or eid.partition(".")[0]).strip().lower()
        if (
            eid in exc_entities
            or dom in exc_domains
            or any(fnmatch.fnmatchcase(eid, g) for g in exc_globs)
        ):
            continue
        if has_inc and not (
            eid in inc_entities
            or dom in inc_domains
            or any(fnmatch.fnmatchcase(eid, g) for g in inc_globs)
        ):
            continue
        out.append(snap)
    return out


def _room_bridge_id(room_key: str) -> str:
    ascii_part = "".join(c.lower() if c.isalnum() and c.isascii() else "_" for c in room_key).strip("_")
    digest = hashlib.sha1(room_key.encode("utf-8")).hexdigest()[:10]
    return f"room_{ascii_part[:16]}_{digest}" if ascii_part else f"room_{digest}"


def _is_tcp_port_bindable(port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", int(port)))
        return True
    except OSError:
        return False
    finally:
        with suppress(OSError):
            sock.close()


def _alloc_free_port(start: int = 21065, reserved: Iterable[int] = ()) -> int:
    used = {int(p) for p in reserved if isinstance(p, int) and p > 0}
    base = max(21064, int(start))
    for cand in range(base, min(65535, base + 1000)):
        if cand in used:
            continue
        if _is_tcp_port_bindable(cand):
            return cand
    return 0


def _unique_bridge_name(base: str, reserved_names: Iterable[str]) -> str:
    used = {str(n).strip() for n in reserved_names if str(n).strip()}
    clean = base.strip() or "UniHome SmartCore Bridge"
    if clean not in used:
        return clean
    idx = 2
    while f"{clean} ({idx})" in used:
        idx += 1
    return f"{clean} ({idx})"


from .base import ManagedBridge


_load_split_part('_smartcore_hap_smartcorehapmanager_1_1', globals())
_load_split_part('_smartcore_hap_smartcorehapmanager_2_2', globals())
_load_split_part('_smartcore_hap_smartcorehapmanager_3_3', globals())
class SmartCoreHapManager(_SmartCoreHapManagerSplitMixin1, _SmartCoreHapManagerSplitMixin2, _SmartCoreHapManagerSplitMixin3, ManagedBridge):
    """Native Rust HAP R2 bridge & seamless HA HomeKit / Homebridge takeover manager."""
    __slots__ = (
        "_bridged_eids",
        "_bridge_meta",
        "_config",
        "_last_pairing_gen",
        "_last_saved_json",
        "_mdns_handle",
        "_poll_handle",
        "_poll_task",
        "_primary_bridged",
        "_running",
        "_save_lock",
        "_server",
        "_state_persist_path",
        "_store",
        "_sub_bridged",
        "_sub_mdns",
        "_sub_meta",
        "_sub_pairing_gen",
        "_sub_persist",
        "_sub_servers",
        "_trimmed_import_state",
        "hass",
        "omni",
    )
    def __init__(self, hass: HomeAssistant | None, omni: Any) -> None:
        self.hass = hass
        self.omni = omni
        self._store: Store[dict[str, Any]] | None = (
            Store(hass, _STORE_VERSION, _STORE_KEY, private=True) if hass is not None else None
        )
        self._config: dict[str, Any] = {}
        self._server: Any = None
        self._mdns_handle: Any = None
        self._poll_handle: asyncio.TimerHandle | None = None
        self._poll_task: asyncio.Task[Any] | None = None
        self._state_persist_path: Path | None = None
        self._last_pairing_gen: int = 0
        self._running = False
        self._save_lock: asyncio.Lock | None = None
        self._bridged_eids: frozenset[str] | None = None
        self._primary_bridged: frozenset[str] | None = None
        self._bridge_meta: dict[str, Any] = {}
        self._sub_servers: dict[str, Any] = {}
        self._sub_mdns: dict[str, Any] = {}
        self._sub_meta: dict[str, dict[str, Any]] = {}
        self._sub_persist: dict[str, Path | None] = {}
        self._sub_pairing_gen: dict[str, int] = {}
        self._sub_bridged: dict[str, frozenset[str] | None] = {}
        self._last_saved_json: str | None = None
        self._trimmed_import_state = False


__all__ = ["SmartCoreHapManager"]
