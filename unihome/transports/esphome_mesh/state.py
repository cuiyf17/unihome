# ruff: noqa: E402, F401, F811, F821, F822
"""Persisted Mesh state: SEQ/IV tracking, learned rules, 0x7E88 RPL isolation & +64 stride."""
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
import contextlib
import json
import logging
import os
import secrets
import stat
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from unihome.ble.mibeacon import normalize_mac
from unihome.core._io import atomic_write_bytes

_LOG = logging.getLogger(__name__)
CONTROLLER_RPL_DEFAULT = 0x7E88
STARTUP_SEQ_STRIDE = 64
SEQ_PERSIST_STEP = 32
SEQ_BLOCK_RESERVE = 4096
SEQ_REFILL_WATERMARK = 1024
_MAX_STATE_BYTES = 256 * 1024
_MAX_META_BYTES = 4 * 1024 * 1024
_META_DEBOUNCE_S = 60.0


class MeshSeqUnavailableError(RuntimeError):
    """Raised when Mesh SEQ allocation is paused due to storage failure or corruption."""


def _seeds_within_epsilon(
    cur: dict[str, dict[str, float]],
    prev: dict[str, dict[str, float]] | None,
) -> bool:
    if prev is None or cur.keys() != prev.keys():
        return False
    for pid, metrics in cur.items():
        old = prev.get(pid)
        if old is None or metrics.keys() != old.keys():
            return False
        rtt_cur = float(metrics.get("rtt_ms", 0.0))
        rtt_old = float(old.get("rtt_ms", 0.0))
        if abs(rtt_cur - rtt_old) > max(15.0, rtt_old * 0.25):
            return False
        rssi_cur = float(metrics.get("ema_rssi", 0.0))
        rssi_old = float(old.get("ema_rssi", 0.0))
        if abs(rssi_cur - rssi_old) > 4.0:
            return False
        sr_cur = float(metrics.get("success_rate", 0.0))
        sr_old = float(old.get("success_rate", 0.0))
        if abs(sr_cur - sr_old) > 0.05:
            return False
    return True


@dataclass(frozen=True, slots=True)
class MeshRule:
    """One MIoT-Spec property to Mesh opcode mapping rule."""

    siid: int
    piid: int
    fmt: str = "bool"
    index: int = 0
    notify: str = "C5"


@dataclass(slots=True)
class MeshDeviceSpec:
    """Persisted metadata and learned rules for one Mesh node."""

    did: str
    mac: str = ""
    pri_address: int = 0
    ele_num: int = 1
    pdid: int = 0
    model: str = ""
    category: str = "switch"
    proto: str = "auto"
    learned_proto: str = ""
    dev_key: bytes | None = field(default=None, repr=False)
    learned_rules: dict[tuple[int, int], MeshRule] = field(default_factory=dict)
    formats: dict[tuple[int, int], str] = field(default_factory=dict)
    prop_ranges: dict[tuple[int, int], tuple[float, float]] = field(default_factory=dict)


_SINGLE_LIGHT_CATEGORIES = frozenset({"light", "dimmer", "cct_light", "rgb_light"})
_SINGLE_LIGHT_SIG_PIIDS = {
    "824E": 2,
    "8260": 3,
    "8266": 3,
    "8278": 4,
}


def normalize_single_light_sig_rules(dev: MeshDeviceSpec) -> bool:
    """Relocate stale sub-element SIG light rules onto primary light service ``siid=2``."""
    if dev.category not in _SINGLE_LIGHT_CATEGORIES or not dev.learned_rules:
        return False
    changed = False
    for old_key, r in list(dev.learned_rules.items()):
        notify_u = r.notify.upper()
        default_piid = _SINGLE_LIGHT_SIG_PIIDS.get(notify_u)
        if default_piid is None:
            continue
        target_key = (2, default_piid)
        if old_key == target_key:
            continue
        dev.learned_rules.pop(old_key, None)
        dev.formats.pop(old_key, None)
        existing = dev.learned_rules.get(target_key)
        if existing is None or (existing.index == 0 and r.index > 0):
            eff_fmt = r.fmt or ("uint8" if default_piid == 2 else ("uint16" if default_piid == 3 else "uint32"))
            dev.learned_rules[target_key] = MeshRule(
                siid=target_key[0],
                piid=target_key[1],
                fmt=eff_fmt,
                index=r.index,
                notify=notify_u,
            )
            dev.formats[target_key] = eff_fmt
        changed = True
    return changed


def _running_loop() -> asyncio.AbstractEventLoop | None:
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


def _serialize_payload(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")


_atomic_write_bytes = atomic_write_bytes


def _read_json_capped_ex(
    path: Path, *, max_bytes: int = _MAX_STATE_BYTES
) -> tuple[str, dict[str, Any] | None, str]:
    try:
        st_l = os.lstat(path)
    except FileNotFoundError:
        return ("missing", None, "")
    except OSError as exc:
        return ("corrupt", None, str(exc))
    if stat.S_ISLNK(st_l.st_mode):
        return ("corrupt", None, "symlink not allowed")

    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return ("missing", None, "")
    except OSError as exc:
        return ("corrupt", None, str(exc))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return ("corrupt", None, "not a regular file")
        chunks: list[bytes] = []
        total = 0
        limit = max_bytes + 1
        while total < limit:
            part = os.read(fd, limit - total)
            if not part:
                break
            chunks.append(part)
            total += len(part)
        raw = chunks[0] if len(chunks) == 1 else b"".join(chunks)
    except OSError as exc:
        return ("corrupt", None, str(exc))
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)
    if not raw:
        return ("corrupt", None, "empty file")
    if len(raw) > max_bytes:
        return ("oversize", None, "file exceeds maximum size")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        return ("corrupt", None, f"invalid JSON: {exc}")
    if not isinstance(doc, dict):
        return ("corrupt", None, "JSON root is not an object")
    return ("ok", doc, "")


def _read_json_capped(path: Path) -> dict[str, Any] | None:
    status, doc, _ = _read_json_capped_ex(path)
    return doc if status == "ok" else None


def _require_int(val: Any, field: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"{field}: expected int, got {type(val).__name__}")
    return int(val)


def _parse_meta_fields(
    src_meta: dict[str, Any],
) -> tuple[dict[str, dict[str, float]] | None, dict[str, Any] | None, list[MeshDeviceSpec]]:
    seeds: dict[str, dict[str, float]] | None = None
    raw_seeds = src_meta.get("proxy_health_seeds")
    if raw_seeds is not None:
        if not isinstance(raw_seeds, dict):
            raise ValueError(f"proxy_health_seeds: expected dict, got {type(raw_seeds).__name__}")
        seeds = {
            str(k): {
                str(mk): float(mv)
                for mk, mv in v.items()
                if mk in ("rtt_ms", "ema_rssi", "success_rate")
                and isinstance(mv, (int, float))
                and not isinstance(mv, bool)
            }
            for k, v in raw_seeds.items()
            if isinstance(k, str) and k.strip() and isinstance(v, dict)
        }
    stats: dict[str, Any] | None = None
    raw_stats = src_meta.get("runtime_stats")
    if raw_stats is not None:
        if not isinstance(raw_stats, dict):
            raise ValueError(f"runtime_stats: expected dict, got {type(raw_stats).__name__}")
        stats = dict(raw_stats)
    parsed_devices: list[MeshDeviceSpec] = []
    raw_devices = src_meta.get("devices")
    if raw_devices is not None:
        if not isinstance(raw_devices, list):
            raise ValueError(f"devices: expected list, got {type(raw_devices).__name__}")
        for idx_dev, item in enumerate(raw_devices):
            if not isinstance(item, dict):
                raise ValueError(f"devices[{idx_dev}]: expected dict, got {type(item).__name__}")
            raw_did = item.get("did")
            if not isinstance(raw_did, str) or not raw_did.strip():
                raise ValueError(f"devices[{idx_dev}].did: expected non-empty str")
            did = raw_did
            pri_address = (
                _require_int(item["pri_address"], f"devices[{idx_dev}].pri_address")
                if "pri_address" in item and item["pri_address"] is not None
                else 0
            )
            ele_num = (
                _require_int(item["ele_num"], f"devices[{idx_dev}].ele_num")
                if "ele_num" in item and item["ele_num"] is not None
                else 1
            )
            pdid = (
                _require_int(item["pdid"], f"devices[{idx_dev}].pdid")
                if "pdid" in item and item["pdid"] is not None
                else 0
            )
            rules: dict[tuple[int, int], MeshRule] = {}
            formats: dict[tuple[int, int], str] = {}
            raw_rules = item.get("learned_rules")
            if raw_rules is not None:
                if not isinstance(raw_rules, list):
                    raise ValueError(
                        f"devices[{idx_dev}].learned_rules: expected list, got {type(raw_rules).__name__}"
                    )
                for idx_r, raw_r in enumerate(raw_rules):
                    if not isinstance(raw_r, dict):
                        raise ValueError(
                            f"devices[{idx_dev}].learned_rules[{idx_r}]: expected dict, got {type(raw_r).__name__}"
                        )
                    siid = _require_int(raw_r.get("siid"), f"devices[{idx_dev}].learned_rules[{idx_r}].siid")
                    piid = _require_int(raw_r.get("piid"), f"devices[{idx_dev}].learned_rules[{idx_r}].piid")
                    fmt = str(raw_r.get("fmt") or "bool")
                    idx = (
                        _require_int(raw_r["index"], f"devices[{idx_dev}].learned_rules[{idx_r}].index")
                        if "index" in raw_r and raw_r["index"] is not None
                        else 0
                    )
                    notify = str(raw_r.get("notify") or "C5")
                    if siid > 0 and piid > 0:
                        rules[(siid, piid)] = MeshRule(siid=siid, piid=piid, fmt=fmt, index=idx, notify=notify)
                        formats[(siid, piid)] = fmt
            parsed_devices.append(
                MeshDeviceSpec(
                    did=did,
                    mac=str(item.get("mac") or ""),
                    pri_address=pri_address,
                    ele_num=max(1, min(16, ele_num)),
                    pdid=pdid,
                    model=str(item.get("model") or ""),
                    category=str(item.get("category") or "switch"),
                    proto=str(item.get("proto") or "auto"),
                    learned_proto=str(item.get("learned_proto") or ""),
                    learned_rules=rules,
                    formats=formats,
                )
            )
    return seeds, stats, parsed_devices


def _validate_seq_doc(doc: dict[str, Any]) -> tuple[bool, str]:
    raw_seq = doc.get("seq")
    if isinstance(raw_seq, bool) or not isinstance(raw_seq, int) or raw_seq < 1 or raw_seq > 0xFFFFFF:
        return (False, "missing or invalid seq")
    is_v2 = doc.get("schema") == 2
    raw_iv = doc.get("iv_index")
    if is_v2 or "iv_index" in doc:
        if isinstance(raw_iv, bool) or not isinstance(raw_iv, int) or raw_iv < 0:
            return (False, "missing or invalid iv_index")
    raw_unicast = doc.get("unicast_address")
    if is_v2 or "unicast_address" in doc:
        if isinstance(raw_unicast, bool) or not isinstance(raw_unicast, int) or not (1 <= raw_unicast <= 0x7FFF):
            return (False, "missing or invalid unicast_address")
    if "iv_update_in_progress" in doc and not isinstance(doc["iv_update_in_progress"], bool):
        return (False, "invalid iv_update_in_progress")
    return (True, "")


_load_split_part('_state_meshstatestore_1_1', globals())
_load_split_part('_state_meshstatestore_2_2', globals())
class MeshStateStore(_MeshStateStoreSplitMixin1, _MeshStateStoreSplitMixin2):
    """Thread-safe persistent Mesh state with split critical SEQ/IV journal and coalesced metadata."""
    __slots__ = (
        "_addr_cache",
        "_io_lock",
        "_last_meta_raw",
        "_last_seq_raw",
        "_legacy_migrated",
        "_loaded",
        "_lock",
        "_meta_corrupted",
        "_meta_debounce_s",
        "_meta_dirty",
        "_meta_gen",
        "_meta_save_handle",
        "_meta_save_task",
        "_meta_unavailable_reason",
        "_meta_unfsynced",
        "_persisted_iv",
        "_persisted_meta_gen",
        "_pending_bg_fsync",
        "_pending_bg_save",
        "_persisted_seq",
        "_persisted_seq_gen",
        "_persisted_unicast",
        "_reserved_seq",
        "_rev",
        "_save_debounce_s",
        "_save_handle",
        "_save_task",
        "_seq_corrupted",
        "_seq_dirty",
        "_seq_gen",
        "_seq_paused",
        "_seq_unavailable_reason",
        "_seq_unfsynced",
        "_seq_write_error",
        "_target_reserved_seq",
        "_tid",
        "app_key",
        "devices",
        "iv_index",
        "iv_update_in_progress",
        "meta_path",
        "net_key",
        "path",
        "proxy_health_seeds",
        "runtime_stats",
        "seq",
        "unicast_address",
    )
    def __init__(
        self,
        path: str | Path | None = None,
        *,
        net_key: bytes = b"",
        app_key: bytes = b"",
        iv_index: int = 0,
        unicast_address: int = CONTROLLER_RPL_DEFAULT,
        seq: int = 1,
        devices: dict[str, MeshDeviceSpec] | None = None,
        auto_load: bool = True,
    ) -> None:
        self.path = Path(path) if path is not None else None
        self.meta_path = (
            self.path.with_name(f"{self.path.stem}.meta{self.path.suffix}")
            if self.path is not None
            else None
        )
        self._lock = threading.RLock()
        self._io_lock = threading.Lock()
        self.net_key = bytes(net_key)
        self.app_key = bytes(app_key)
        self.iv_index = max(0, int(iv_index)) & 0xFFFFFFFF
        self.iv_update_in_progress = False
        self.unicast_address = int(unicast_address) & 0x7FFF or CONTROLLER_RPL_DEFAULT
        self.seq = max(1, int(seq) & 0xFFFFFF)
        self.devices: dict[str, MeshDeviceSpec] = dict(devices or {})
        self.proxy_health_seeds: dict[str, dict[str, float]] = {}
        self.runtime_stats: dict[str, Any] = {}
        self._addr_cache: dict[int, tuple[MeshDeviceSpec, int]] = {}
        self._tid = 1
        self._rev = 0
        self._loaded = False
        self._seq_corrupted = False
        self._meta_corrupted = False
        self._meta_unavailable_reason = ""
        self._seq_paused = False
        self._seq_unavailable_reason = ""
        self._seq_write_error = ""
        self._legacy_migrated = False
        self._persisted_seq = self.seq
        self._reserved_seq = self.seq if self.path is None else 0
        self._target_reserved_seq = self.seq
        self._persisted_iv = self.iv_index
        self._persisted_unicast = self.unicast_address
        self._seq_gen = 0
        self._persisted_seq_gen = 0
        self._meta_gen = 1 if self.devices else 0
        self._persisted_meta_gen = 0
        self._seq_dirty = False
        self._meta_dirty = bool(self.devices)
        self._last_seq_raw: bytes | None = None
        self._last_meta_raw: bytes | None = None
        self._seq_unfsynced = False
        self._meta_unfsynced = False
        self._save_debounce_s = 10.0
        self._meta_debounce_s = _META_DEBOUNCE_S
        self._save_handle: asyncio.TimerHandle | None = None
        self._save_task: asyncio.Task[None] | None = None
        self._pending_bg_save = False
        self._pending_bg_fsync = False
        self._meta_save_handle: asyncio.TimerHandle | None = None
        self._meta_save_task: asyncio.Task[None] | None = None
        if auto_load and self.path is not None and (
            os.path.lexists(self.path) or (self.meta_path is not None and os.path.lexists(self.meta_path))
        ):
            self.load()
