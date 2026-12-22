"""Zero-byte idle brand driver & subsystem lazy-loading registry.

All driver specs are pure immutable tuples/strings so importing this module
never imports any device brand protocol stack or optional ecosystem module.
"""

from __future__ import annotations

import asyncio
import importlib
import sys
import weakref
from collections.abc import Mapping
from dataclasses import dataclass
from types import ModuleType
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


@dataclass(frozen=True, slots=True)
class DriverSpec:
    """Declarative fingerprint & module target for one lazily loaded driver."""

    key: str
    module_path: str
    mdns_types: tuple[str, ...] = ()
    udp_ports: tuple[int, ...] = ()
    mac_ouis: tuple[str, ...] = ()
    model_prefixes: tuple[str, ...] = ()


DRIVER_REGISTRY: Final[Mapping[str, DriverSpec]] = {
    "aqara": DriverSpec(
        key="aqara",
        module_path="unihome.platforms.aqara",
        mdns_types=("_aqara._tcp.local.", "_hap._tcp.local."),
        udp_ports=(9898, 4321),
        mac_ouis=("54:ef:44", "04:cf:8c"),
        model_prefixes=("lumi.", "aqara."),
    ),
    "haier": DriverSpec(
        key="haier",
        module_path="unihome.platforms.haier",
        udp_ports=(56800,),
        model_prefixes=("haier.",),
    ),
    "zhonghong": DriverSpec(
        key="zhonghong",
        module_path="unihome.platforms.zhonghong",
        udp_ports=(9100, 9999),
        model_prefixes=("zhonghong.",),
    ),
    "gree": DriverSpec(
        key="gree",
        module_path="unihome.platforms.gree",
        udp_ports=(7000,),
        model_prefixes=("gree.",),
    ),
    "midea": DriverSpec(
        key="midea",
        module_path="unihome.platforms.midea",
        udp_ports=(6445,),
        model_prefixes=("midea.",),
    ),
    "daikin": DriverSpec(
        key="daikin",
        module_path="unihome.platforms.daikin",
        udp_ports=(30050,),
        model_prefixes=("daikin.",),
    ),
    "broadlink": DriverSpec(
        key="broadlink",
        module_path="unihome.platforms.broadlink",
        udp_ports=(80,),
        mac_ouis=("34:ea:34", "b4:43:0d", "78:0f:77", "c8:f7:42"),
        model_prefixes=("broadlink.",),
    ),
    "tuya": DriverSpec(
        key="tuya",
        module_path="unihome.platforms.tuya",
        udp_ports=(6666, 6667, 7000),
        model_prefixes=("tuya.",),
    ),
    "homeconnect": DriverSpec(
        key="homeconnect",
        module_path="unihome.platforms.homeconnect",
        mdns_types=("_homeconnect._tcp.local.",),
        model_prefixes=("homeconnect.", "bsh."),
    ),
    "tplink": DriverSpec(
        key="tplink",
        module_path="unihome.platforms.tplink",
        udp_ports=(9999, 20002),
        model_prefixes=("tplink.", "kasa.", "tapo."),
    ),
    "shelly": DriverSpec(
        key="shelly",
        module_path="unihome.platforms.shelly",
        mdns_types=("_shelly._tcp.local.",),
        udp_ports=(5683,),
        model_prefixes=("shelly.",),
    ),
    "yeelight": DriverSpec(
        key="yeelight",
        module_path="unihome.platforms.yeelight",
        udp_ports=(1982,),
        model_prefixes=("yeelink.", "yeelight."),
    ),
    "wiz": DriverSpec(
        key="wiz",
        module_path="unihome.platforms.wiz",
        udp_ports=(38899, 38900),
        model_prefixes=("wiz.",),
    ),
    "hue": DriverSpec(
        key="hue",
        module_path="unihome.platforms.hue",
        mdns_types=("_hue._tcp.local.",),
        model_prefixes=("hue.", "signify."),
    ),
    "xiaomi_miio": DriverSpec(
        key="xiaomi_miio",
        module_path="unihome.transports.miio_lan.protocol",
        mdns_types=("_miio._udp.local.",),
        udp_ports=(54321,),
        model_prefixes=("xiaomi.", "mi.", "zhimi.", "viomi.", "roborock.", "dreame."),
    ),
    "sgcc_energy": DriverSpec(
        key="sgcc_energy",
        module_path="custom_components.unihome.ecosystems.sgcc_hub",
        model_prefixes=("sgcc.", "csg."),
    ),
    "video_p2p": DriverSpec(
        key="video_p2p",
        module_path="custom_components.unihome.video",
        model_prefixes=("chuangmi.camera.", "isa.camera.", "mijia.camera.", "loock.cateye."),
    ),
    "ai_control": DriverSpec(
        key="ai_control",
        module_path="custom_components.unihome.ai.control",
    ),
}


_LOADED_DRIVERS: dict[str, ModuleType] = {}
_DRIVER_LOCKS: dict[str, asyncio.Lock] = {}
_LOOP_DRIVER_LOCKS: weakref.WeakKeyDictionary[Any, dict[str, asyncio.Lock]] = weakref.WeakKeyDictionary()
_FALLBACK_DRIVER_LOCKS: dict[tuple[int, str], asyncio.Lock] = {}


def _get_driver_lock(brand_key: str) -> asyncio.Lock:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return _FALLBACK_DRIVER_LOCKS.setdefault((0, brand_key), asyncio.Lock())
    try:
        bucket = _LOOP_DRIVER_LOCKS.get(loop)
        if bucket is None:
            bucket = _LOOP_DRIVER_LOCKS[loop] = {}
        return bucket.setdefault(brand_key, asyncio.Lock())
    except TypeError:
        return _FALLBACK_DRIVER_LOCKS.setdefault((id(loop), brand_key), asyncio.Lock())


def match_driver_fingerprint(
    *,
    mdns_type: str | None = None,
    udp_port: int | None = None,
    mac: str | None = None,
    model: str | None = None,
) -> str | None:
    """Resolve a brand driver key from lightweight discovery metadata without importing it."""
    if mdns_type:
        low_mdns = mdns_type.lower()
        for spec in DRIVER_REGISTRY.values():
            if low_mdns in spec.mdns_types:
                return spec.key
    if model:
        low_model = model.lower()
        for spec in DRIVER_REGISTRY.values():
            if any(low_model.startswith(prefix) for prefix in spec.model_prefixes):
                return spec.key
    if mac:
        oui = mac.lower().replace("-", ":")[:8]
        for spec in DRIVER_REGISTRY.values():
            if oui in spec.mac_ouis:
                return spec.key
    if udp_port is not None:
        for spec in DRIVER_REGISTRY.values():
            if udp_port in spec.udp_ports:
                return spec.key
    return None


async def async_get_driver(hass: HomeAssistant | Any, brand_key: str) -> ModuleType:
    """Lazily import and cache a driver module in the executor thread pool."""
    cached = _LOADED_DRIVERS.get(brand_key)
    if cached is not None:
        return cached
    spec = DRIVER_REGISTRY.get(brand_key)
    if spec is None:
        raise KeyError(f"Unknown UniHome driver key: {brand_key!r}")

    existing = sys.modules.get(spec.module_path)
    if existing is not None:
        _LOADED_DRIVERS[brand_key] = existing
        return existing

    lock = _get_driver_lock(brand_key)
    _DRIVER_LOCKS[brand_key] = lock
    try:
        async with lock:
            cached = _LOADED_DRIVERS.get(brand_key)
            if cached is not None:
                return cached
            existing = sys.modules.get(spec.module_path)
            if existing is not None:
                _LOADED_DRIVERS[brand_key] = existing
                return existing
            if hass is not None and hasattr(hass, "async_add_executor_job"):
                mod = await hass.async_add_executor_job(
                    importlib.import_module,
                    spec.module_path,
                )
            else:
                mod = await asyncio.to_thread(importlib.import_module, spec.module_path)
            _LOADED_DRIVERS[brand_key] = mod
            return mod
    finally:
        if not lock.locked():
            _DRIVER_LOCKS.pop(brand_key, None)


def unload_driver(brand_key: str) -> None:
    """Forget cached reference and idle lock for ``brand_key`` when a ConfigEntry unloads."""
    _LOADED_DRIVERS.pop(brand_key, None)
    if (lk0 := _DRIVER_LOCKS.get(brand_key)) is not None and not lk0.locked():
        _DRIVER_LOCKS.pop(brand_key, None)
    for bucket in list(_LOOP_DRIVER_LOCKS.values()):
        lk = bucket.get(brand_key)
        if lk is not None and not lk.locked():
            bucket.pop(brand_key, None)
    for key in [k for k in _FALLBACK_DRIVER_LOCKS if k[1] == brand_key]:
        lk = _FALLBACK_DRIVER_LOCKS.get(key)
        if lk is not None and not lk.locked():
            _FALLBACK_DRIVER_LOCKS.pop(key, None)


def loaded_driver_keys() -> tuple[str, ...]:
    """Return keys of drivers currently loaded in ``sys.modules``."""
    return tuple(
        sorted(
            key
            for key, spec in DRIVER_REGISTRY.items()
            if key in _LOADED_DRIVERS or spec.module_path in sys.modules
        )
    )


def dormant_driver_keys() -> tuple[str, ...]:
    """Return keys of drivers still occupying 0 bytes in ``sys.modules``."""
    active = set(loaded_driver_keys())
    return tuple(sorted(key for key in DRIVER_REGISTRY if key not in active))
