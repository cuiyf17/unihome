# ruff: noqa: E402, F401, F811, F821, F822
"""BLE Mesh factory-reset self-healing engine for accidentally reset switches & relays."""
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
from collections import deque
from collections.abc import Awaitable, Callable, Iterable, Mapping
import contextlib
from dataclasses import dataclass, field
import hashlib
import inspect
import ipaddress
import json
import logging
import re
import sys
import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from unihome.ble.mesh_provision import ProvisionResult

from .. import _util
from unihome.net.jsonwire import dumps_compact as _json_dumps, loads as _json_loads
from ..const import MESH_GATEWAY_MODEL_TOKENS
from ..ecosystems.payload import find_mesh_pool_and_transport
from .proximity_room import is_ble_or_mesh_device
from .supervisor import is_sleepy_or_passive_device

_MESH_PROVISION_EXPORTS = frozenset({
    "BleakClient",
    "BleakGattSession",
    "EspHomeGattSession",
    "ProvisionResult",
    "RouterMiioCloudRpc",
    "async_provision_mesh_secure",
    "select_best_esphome_proxies",
})


def __getattr__(name: str) -> Any:
    if name in _MESH_PROVISION_EXPORTS:
        from unihome.ble import mesh_provision as _mp

        val = getattr(_mp, name)
        globals()[name] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

_LOG = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"^[0-9a-fA-F]{32}$")
_GATEWAY_MODEL_TOKENS = MESH_GATEWAY_MODEL_TOKENS
_FLEX_ENABLED_VAL_RE = re.compile(r"^(?:on|open|enable|enabled|1|true)$", re.I)
_DEFAULT_POWER_PROP_RE = re.compile(r"^(?:default|default[-_]?power[-_]?on[-_]?state)$")
_NEG_CACHE_TTL_S = 3600.0
_MAC_COOLDOWN_S = 60.0
_BEACON_TS_TTL_S = 86400.0
_BEACON_TS_MAX = 256
_MAC_COOLDOWN_SCHEDULE_S = (60.0, 120.0, 300.0, 900.0, 1800.0)
_MAX_GATT_RETRIES = 5
_RECENT_OFFLINE_WINDOW_S = 900.0
_SAVE_DEBOUNCE_S = 3.0
_MAX_META_RETRIES = 5
_CRED_HASH_PREFIX = "b2b:"
_MESH_BINDING_FIELDS = ("dev_key", "unicast_addr", "pri_address", "net_key", "app_key")
_PERMANENT_ROOM_SKIP_REASONS = frozenset({
    "cross_home_mismatch",
    "shared_home_not_owner",
    "target_room_ambiguous_or_missing",
    "nothing_to_restore",
})
_NON_BLOCKING_RESET_STAGES = frozenset({"live_verified", "metadata_pending", "rebound"})
_SUSPECTED_RESET_STAGES = frozenset({"detected", "mesh_v1_prov_failed"})
_LIVE_CLEAR_SOURCES = frozenset({
    "ble", "esphome_mesh", "central_mips", "gateway_root", "xiaomihub", "miio_lan", "cloud_mqtt", "user_write",
})
_QUIET_CLOUD_ONLINE_CLEAR_AGE_S = 180.0
_SNAP_STR_FIELDS = (
    "old_did", "mac", "model", "name", "room", "home", "home_id", "room_id", "old_token", "old_bindkey", "old_mesh_key_fp",
)

RpcSender = Callable[[str, str, str, dict[str, Any], float], Awaitable[dict[str, Any]]]


async def _call_incremental_refresh(
    inc_fn: Callable[..., Awaitable[Any]],
    refresh_mesh_dids: Iterable[str] = (),
) -> Any:
    dids = tuple(dict.fromkeys(str(d).strip() for d in refresh_mesh_dids if str(d).strip()))
    try:
        params = inspect.signature(inc_fn).parameters
    except (TypeError, ValueError):
        params = {}
    if dids and (
        "refresh_mesh_dids" in params
        or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    ):
        return await inc_fn(refresh_mesh_dids=dids)
    return await inc_fn()


def _parse_key_hex_and_idx(raw: Any, default_idx: int = 0) -> tuple[bytes, int, int | None]:
    idx = default_idx
    bind_idx: int | None = None
    key_hex = ""
    if isinstance(raw, Mapping):
        key_hex = str(raw.get("key") or raw.get("value") or "").strip()
        for field_name, target in (("id", "idx"), ("bind_id", "bind")):
            v = raw.get(field_name)
            parsed: int | None = None
            if isinstance(v, int) and not isinstance(v, bool):
                parsed = v
            elif isinstance(v, str) and v.strip():
                with contextlib.suppress(ValueError):
                    parsed = int(v.strip(), 16)
            if parsed is not None:
                if target == "idx":
                    idx = parsed & 0x0FFF
                else:
                    bind_idx = parsed & 0x0FFF
    elif isinstance(raw, str):
        key_hex = raw.strip()
    if len(key_hex) == 32:
        with contextlib.suppress(ValueError):
            return bytes.fromhex(key_hex), idx & 0x0FFF, bind_idx
    return b"", idx & 0x0FFF, bind_idx


def _did_prefixes(did: str) -> tuple[str, ...]:
    return tuple(f"{did}{s}" for s in "_:-.")


def _ha_registries(hass: Any) -> tuple[Any, Any, Any, Any]:
    if hass is None:
        return None, None, None, None
    with contextlib.suppress(Exception):
        from homeassistant.helpers import (
            area_registry as ar,
            device_registry as dr,
            entity_registry as er,
        )

        return dr.async_get(hass), ar.async_get(hass), er.async_get(hass), er
    return None, None, None, None


def _coerce_subclass_id(raw: Any) -> int | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        return raw if raw >= 0 else None
    if isinstance(raw, str) and raw.strip().isdigit():
        return int(raw.strip())
    return None


@dataclass(slots=True)
class KnownDeviceSnapshot:
    """Captured identity and configuration for a known BLE/Mesh device."""

    old_did: str
    mac: str
    model: str
    name: str
    room: str
    home: str
    had_flex_on: bool = False
    had_user_name: bool = False
    power_on_prop: tuple[int, int, Any] | None = None
    entity_map: dict[tuple[str, str], str] = field(default_factory=dict)
    old_token: str = ""
    old_bindkey: str = ""
    old_mesh_key_fp: str = ""
    detected_ts: float = 0.0
    home_id: str = ""
    room_id: str = ""
    subclass_id: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            **{f: getattr(self, f) for f in (*_SNAP_STR_FIELDS, "had_flex_on", "had_user_name", "detected_ts")},
            "subclass_id": self.subclass_id,
            "power_on_prop": list(self.power_on_prop) if self.power_on_prop is not None else None,
            "entity_map": [[d, s, eid] for (d, s), eid in sorted(self.entity_map.items())],
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> KnownDeviceSnapshot:
        pop_raw = raw.get("power_on_prop")
        pop = (int(pop_raw[0]), int(pop_raw[1]), pop_raw[2]) if isinstance(pop_raw, (list, tuple)) and len(pop_raw) == 3 else None
        emap = {
            (str(r[0]), str(r[1])): str(r[2])
            for r in (raw.get("entity_map") or ())
            if isinstance(r, (list, tuple)) and len(r) == 3
        }
        s = {k: str(raw.get(k) or "") for k in _SNAP_STR_FIELDS}
        s["mac"] = _util.norm_mac_colon(s["mac"]) or s["mac"]
        return cls(
            **s,
            had_flex_on=bool(raw.get("had_flex_on")),
            had_user_name=bool(raw.get("had_user_name")),
            power_on_prop=pop,
            entity_map=emap,
            detected_ts=float(raw.get("detected_ts") or 0.0),
            subclass_id=_coerce_subclass_id(raw.get("subclass_id")),
        )


def _hash_cred(raw: str) -> str:
    if not raw:
        return ""
    if raw.startswith(_CRED_HASH_PREFIX):
        return raw
    digest = hashlib.sha256(f"unihome-cred-v1:{raw}".encode()).hexdigest()[:32]
    return f"{_CRED_HASH_PREFIX}{digest}"


def _mesh_binding_digest(mk: Any) -> str:
    if not isinstance(mk, Mapping) or not mk:
        return ""
    binding = {k: mk[k] for k in _MESH_BINDING_FIELDS if mk.get(k) not in (None, "")}
    if not binding:
        return ""
    canonical = json.dumps(binding, sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(f"unihome-mesh-v1:{canonical}".encode()).hexdigest()[:32]
    return f"{_CRED_HASH_PREFIX}{digest}"


def _normalize_legacy_mesh_fp(raw: str) -> str:
    if not raw:
        return ""
    if raw.startswith(_CRED_HASH_PREFIX):
        return raw
    if raw.lstrip().startswith("{"):
        with contextlib.suppress(Exception):
            parsed = _json_loads(raw)
            if isinstance(parsed, Mapping):
                return _mesh_binding_digest(parsed)
    return _hash_cred(raw)


def _cred_snapshot(
    acct: Any,
    did: str,
    info: Any = None,
    *,
    dev_rows: Mapping[str, Mapping[str, Any]] | None = None,
    bindkeys: Mapping[str, Any] | None = None,
    mesh_keys: Mapping[str, Any] | None = None,
) -> tuple[str, str, str]:
    tok = str(getattr(info, "token", "") or "")
    bk = mesh_fp = ""
    if acct is not None:
        data = acct.data if isinstance(getattr(acct, "data", None), Mapping) else {}
        if not tok:
            if dev_rows is not None:
                row = dev_rows.get(did)
                if isinstance(row, Mapping):
                    tok = str(row.get("token") or "")
            else:
                for row in data.get("devices") or ():
                    if isinstance(row, Mapping) and str(row.get("did") or "") == did:
                        tok = str(row.get("token") or "")
                        break
        bks = bindkeys if bindkeys is not None else (
            acct.ble_bindkeys() if callable(getattr(acct, "ble_bindkeys", None)) else (data.get("bindkeys") or {})
        )
        if isinstance(bks, Mapping):
            bk = str(bks.get(did) or "")
        mks = mesh_keys if mesh_keys is not None else (
            acct.ble_mesh_keys() if callable(getattr(acct, "ble_mesh_keys", None)) else (data.get("ble_mesh_keys") or {})
        )
        mk = mks.get(did) if isinstance(mks, Mapping) else None
        if isinstance(mk, Mapping) and mk:
            mesh_fp = _mesh_binding_digest(mk)
    return _hash_cred(tok), _hash_cred(bk), mesh_fp


@dataclass(slots=True)
class GatewayScanHit:
    """One unprovisioned device sighting reported by a Xiaomi BLE Mesh gateway."""

    gw_did: str
    gw_name: str
    gw_ip: str
    gw_token: str
    scan_did: str
    pdid: int
    raw_mac: str
    norm_mac: str
    rssi: int


def _valid_ipv4(raw: Any) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    try:
        addr = ipaddress.ip_address(s)
    except ValueError:
        return ""
    return s if isinstance(addr, ipaddress.IPv4Address) and addr.is_private else ""


def _valid_token(raw: Any) -> str:
    s = str(raw or "").strip()
    return s if _TOKEN_RE.fullmatch(s) else ""


def _looks_like_mesh_gateway(model: str) -> bool:
    ml = str(model or "").lower()
    return any(tok in ml for tok in _GATEWAY_MODEL_TOKENS)


def _send_miio_rpc_sync(
    ip: str, token: str, method: str, params: dict[str, Any], timeout: float
) -> dict[str, Any]:
    from unihome.transports.gateway_root.root import _send_miio_udp_sync

    raw_params = _json_dumps(params, ensure_ascii=False)
    last_err = ""
    for attempt in range(2):
        res = _send_miio_udp_sync(ip, token, method, raw_params, timeout)
        if res.exit_code == 0 and res.stdout:
            try:
                body = _json_loads(res.stdout)
                if isinstance(body, dict):
                    return body
            except ValueError:
                pass
        last_err = res.stderr or f"exit={res.exit_code}"
        if attempt == 0 and ("timed out" in last_err.lower() or "timeout" in last_err.lower()):
            time.sleep(0.12)
            continue
        break
    return {"error": {"code": -1, "message": last_err or "miio rpc failed"}}


async def _default_rpc_sender(
    ip: str, token: str, method: str, params: dict[str, Any], timeout: float
) -> dict[str, Any]:
    return await asyncio.to_thread(_send_miio_rpc_sync, ip, token, method, params, timeout)


def _is_unsupported_rpc_error(reply: Mapping[str, Any]) -> bool:
    err = reply.get("error")
    if not isinstance(err, Mapping):
        if isinstance(err, str):
            low = err.lower()
            return "-32601" in low or "method not found" in low or "not support" in low
        return False
    code = err.get("code")
    msg = str(err.get("message") or "").lower()
    return code in (-32601, -4001) or "method not found" in msg or "not support" in msg


def _is_flex_currently_on(cur: Any, target_val: Any = None) -> bool:
    if cur is None:
        return False
    if target_val is not None and not isinstance(cur, bool):
        if isinstance(cur, (int, float)) and isinstance(target_val, (int, float)) and not isinstance(target_val, bool):
            return cur == target_val
        if str(cur).strip().lower() == str(target_val).strip().lower():
            return True
    if isinstance(cur, bool):
        return cur
    if isinstance(cur, (int, float)):
        return cur == 1
    return bool(_FLEX_ENABLED_VAL_RE.match(str(cur).strip()))


def _find_default_power_prop(spec: Any, cur_val_fn: Callable[[int, int], Any]) -> tuple[int, int, Any] | None:
    if spec is None:
        return None
    for svc in (getattr(spec, "services", None) or {}).values():
        for p in (getattr(svc, "properties", None) or {}).values():
            if not getattr(p, "writable", False):
                continue
            p_norm = str(getattr(p, "name", "") or "").replace("_", "-").lower()
            if not _DEFAULT_POWER_PROP_RE.match(p_norm):
                continue
            siid = int(getattr(p, "siid", getattr(svc, "siid", 0)))
            piid = int(getattr(p, "piid", 0))
            val = cur_val_fn(siid, piid)
            if val is not None:
                return (siid, piid, val)
    return None


def _self_heal_payload_sig(payload: Mapping[str, Any]) -> str:
    raw = _json_dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


_load_split_part('_mesh_self_heal_meshresetselfhealer_1_1', globals())
_load_split_part('_mesh_self_heal_meshresetselfhealer_2_2', globals())
_load_split_part('_mesh_self_heal_meshresetselfhealer_3_3', globals())
_load_split_part('_mesh_self_heal_meshresetselfhealer_4_4', globals())
class MeshResetSelfHealer(_MeshResetSelfHealerSplitMixin1, _MeshResetSelfHealerSplitMixin2, _MeshResetSelfHealerSplitMixin3, _MeshResetSelfHealerSplitMixin4):
    """Detects factory-reset BLE Mesh devices and restores them into Xiaomi Cloud & HA."""
    __slots__ = (
        "runtime",
        "_rpc_fn",
        "_poll_delays",
        "_rescan_delay_s",
        "_config_retry_delay_s",
        "_lock",
        "_save_lock",
        "_neg_cache",
        "_mac_cooldown",
        "_mac_cooldown_step",
        "_mac_gatt_attempts",
        "_last_beacon_ts",
        "_offline_seen_at",
        "_logged_warn_keys",
        "_history",
        "_snapshots",
        "_pending_reset_macs",
        "_known_macs_fp",
        "_known_macs_cache",
        "_store",
        "_store_loaded",
        "_persisted_sig",
        "_save_timer",
        "_save_task",
        "_save_dirty",
        "_require_live_read",
        "_last_pending_sync_ts",
        "_mac_restore_locks",
        "_last_meta_failures",
    )
    def __init__(
        self,
        runtime: Any,
        *,
        rpc_fn: RpcSender | None = None,
        poll_delays: tuple[float, ...] = (5.0, 6.0, 7.0, 8.0),
        rescan_delay_s: float = 2.0,
        config_retry_delay_s: float = 2.0,
        store: Any | None = None,
        require_live_read: bool = True,
    ) -> None:
        self.runtime = runtime
        self._rpc_fn: RpcSender = rpc_fn or _default_rpc_sender
        self._poll_delays = tuple(float(x) for x in poll_delays)
        self._rescan_delay_s = float(rescan_delay_s)
        self._config_retry_delay_s = float(config_retry_delay_s)
        self._lock = asyncio.Lock()
        self._save_lock = asyncio.Lock()
        self._neg_cache: dict[str, float] = {}
        self._mac_cooldown: dict[str, float] = {}
        self._mac_cooldown_step: dict[str, int] = {}
        self._mac_gatt_attempts: dict[str, int] = {}
        self._last_beacon_ts: dict[str, float] = {}
        self._offline_seen_at: dict[str, float] = {}
        self._logged_warn_keys: dict[Any, Any] = {}
        self._history: deque[dict[str, Any]] = deque(maxlen=20)
        self._snapshots: dict[str, KnownDeviceSnapshot] = {}
        self._pending_reset_macs: dict[str, dict[str, Any]] = {}
        self._known_macs_fp: Any = None
        self._known_macs_cache: frozenset[str] | None = None
        self._store = store
        self._store_loaded = False
        self._persisted_sig: str | None = None
        self._save_timer: asyncio.TimerHandle | None = None
        self._save_task: asyncio.Task[None] | None = None
        self._save_dirty = False
        self._require_live_read = bool(require_live_read)
        self._last_pending_sync_ts: float = -999.0
        self._mac_restore_locks: dict[str, asyncio.Lock] = {}
        self._last_meta_failures: dict[str, list[str]] = {}
    async def async_flush_save(self) -> None:
        """Cancel any debounced save timer and flush dirty state immediately."""
        self._cancel_save_timer()
        if self._save_task is not None and not self._save_task.done():
            with contextlib.suppress(Exception):
                await self._save_task
        if self._save_dirty or _self_heal_payload_sig(self._build_persist_payload()) != self._persisted_sig:
            await self.async_save()
    async_close = async_flush_save
