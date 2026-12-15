"""Persisted Mesh state: SEQ/IV tracking, learned rules, 0x7E88 RPL isolation & +64 stride."""
from __future__ import annotations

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
from unihome.core._io import _close_quietly, _matches_existing_nofollow

_LOG = logging.getLogger(__name__)
CONTROLLER_RPL_DEFAULT = 0x7E88
STARTUP_SEQ_STRIDE = 64
SEQ_PERSIST_STEP = 32
SEQ_BLOCK_RESERVE = 4096
_MAX_STATE_BYTES = 256 * 1024
_META_DEBOUNCE_S = 60.0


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


def _atomic_write_bytes(path: Path, raw: bytes, *, mode: int = 0o600, fsync: bool = True) -> None:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        st = None
    if st is not None and stat.S_ISLNK(st.st_mode):
        raise OSError(f"refusing to overwrite symlink: {path}")
    if st is not None and stat.S_ISREG(st.st_mode) and st.st_size == len(raw):
        if _matches_existing_nofollow(path, raw, mode=mode, fsync=fsync):
            return
    if st is None:
        path.parent.mkdir(parents=True, exist_ok=True)
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    fd: int | None = None
    tmp = ""
    for _ in range(16):
        cand = str(path.parent / f".{path.name}-{secrets.token_hex(6)}.tmp")
        try:
            fd = os.open(cand, flags, mode)
            tmp = cand
            break
        except FileExistsError:
            continue
    if fd is None:
        raise FileExistsError(f"could not allocate unique temp file for {path}")
    try:
        with contextlib.suppress(OSError, AttributeError):
            os.fchmod(fd, mode)
        mv = memoryview(raw)
        try:
            written = 0
            total = len(raw)
            while written < total:
                n = os.write(fd, mv[written:])
                if n <= 0:
                    raise OSError(f"short write on {tmp}")
                written += n
        finally:
            mv.release()
        if fsync:
            os.fsync(fd)
        _close_quietly(fd)
        fd = None
        os.replace(tmp, path)
    except BaseException:
        _close_quietly(fd)
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _read_json_capped(path: Path) -> dict[str, Any] | None:
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None
        chunks: list[bytes] = []
        total = 0
        limit = _MAX_STATE_BYTES + 1
        while total < limit:
            part = os.read(fd, limit - total)
            if not part:
                break
            chunks.append(part)
            total += len(part)
        raw = chunks[0] if len(chunks) == 1 else b"".join(chunks)
    except OSError:
        return None
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)
    if not raw or len(raw) > _MAX_STATE_BYTES:
        return None
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return None
    return doc if isinstance(doc, dict) else None


class MeshStateStore:
    """Thread-safe persistent Mesh state with split critical SEQ/IV journal and coalesced metadata."""

    __slots__ = (
        "_addr_cache",
        "_io_lock",
        "_last_meta_raw",
        "_last_seq_raw",
        "_loaded",
        "_lock",
        "_meta_debounce_s",
        "_meta_dirty",
        "_meta_gen",
        "_meta_save_handle",
        "_meta_save_task",
        "_meta_unfsynced",
        "_persisted_iv",
        "_persisted_meta_gen",
        "_persisted_seq",
        "_persisted_seq_gen",
        "_reserved_seq",
        "_rev",
        "_save_debounce_s",
        "_save_handle",
        "_save_task",
        "_seq_dirty",
        "_seq_gen",
        "_seq_unfsynced",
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
        self._persisted_seq = self.seq
        self._reserved_seq = self.seq
        self._target_reserved_seq = self.seq
        self._persisted_iv = self.iv_index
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
        self._meta_save_handle: asyncio.TimerHandle | None = None
        self._meta_save_task: asyncio.Task[None] | None = None
        if auto_load and self.path is not None and (
            self.path.exists() or (self.meta_path is not None and self.meta_path.exists())
        ):
            self.load()

    @property
    def _dirty(self) -> bool:
        return self._seq_dirty or self._meta_dirty

    @_dirty.setter
    def _dirty(self, value: bool) -> None:
        flag = bool(value)
        self._seq_dirty = flag
        self._meta_dirty = flag

    @property
    def _unfsynced(self) -> bool:
        return self._seq_unfsynced

    @_unfsynced.setter
    def _unfsynced(self, value: bool) -> None:
        self._seq_unfsynced = bool(value)

    @property
    def _last_raw(self) -> bytes | None:
        return self._last_seq_raw

    @_last_raw.setter
    def _last_raw(self, value: bytes | None) -> None:
        self._last_seq_raw = value

    @property
    def keys_ready(self) -> bool:
        return len(self.net_key) == 16 and len(self.app_key) == 16

    @property
    def tx_iv_index(self) -> int:
        if self.iv_update_in_progress and self.iv_index > 0:
            return self.iv_index - 1
        return self.iv_index

    def _used_unicast_locked(self, extra_used: set[int] | None = None) -> set[int]:
        used = set(extra_used or ())
        for dev in self.devices.values():
            if 1 <= dev.pri_address <= 0x7FFF:
                span = max(1, min(16, dev.ele_num))
                used.update(range(dev.pri_address, min(0x8000, dev.pri_address + span)))
        return used

    def ensure_rpl_isolation(self, *, extra_used: set[int] | None = None, persist: bool = True) -> int:
        """Rotate controller address away from ``0x0001`` or colliding addresses onto ``0x7E88``."""
        with self._lock:
            used = self._used_unicast_locked(extra_used)
            cur = self.unicast_address
            if cur != 1 and cur not in used and 1 <= cur <= 0x7FFF:
                return cur
            avoid = used | {cur, 1}
            if CONTROLLER_RPL_DEFAULT not in avoid:
                chosen = CONTROLLER_RPL_DEFAULT
            else:
                chosen = 0
                for _ in range(32):
                    cand = 0x7E00 + secrets.randbelow(0xEF)
                    if cand not in avoid:
                        chosen = cand
                        break
                if chosen == 0:
                    for cand in range(0x7E00, 0x7EFF):
                        if cand not in avoid:
                            chosen = cand
                            break
                if chosen == 0:
                    chosen = 0x7EFE
            self.unicast_address = chosen
            self.seq = 1
            self._target_reserved_seq = 1
            self._seq_gen += 1
            self._seq_dirty = True
            if persist:
                self.save_seq(fsync=True)
            return chosen

    def apply_startup_stride(self, stride: int = STARTUP_SEQ_STRIDE, *, persist: bool = True) -> int:
        """Advance SEQ by ``+stride`` at startup so unclean restarts never trigger node RPL drops."""
        with self._lock:
            if not self.keys_ready:
                return self.seq
            step = max(1, int(stride))
            bumped = min(0xFFFFFF, self.seq + step)
            self.seq = bumped
            self._target_reserved_seq = max(self._target_reserved_seq, bumped)
            self._seq_gen += 1
            self._seq_dirty = True
            if persist:
                self.save_seq(fsync=True)
            return bumped

    def next_seq(self, count: int = 1) -> int:
        """Allocate *count* contiguous 24-bit SEQ numbers and persist without premature watermark mutation."""
        with self._lock:
            n = max(1, int(count))
            val = self.seq & 0xFFFFFF
            if val == 0:
                val = 1
            if val + n > 0xFFFFFF:
                raise RuntimeError("SIG Mesh SEQ exhausted on current IV Index; trigger IV Update")
            self.seq = val + n
            self._seq_gen += 1
            self._seq_dirty = True
            iv_changed = self.iv_index != self._persisted_iv
            if self.seq > self._reserved_seq or iv_changed:
                self._target_reserved_seq = max(
                    self._target_reserved_seq,
                    min(0xFFFFFF, self.seq + SEQ_BLOCK_RESERVE),
                )
                self._schedule_urgent_save()
            elif self.seq > self._persisted_seq and (self.seq - self._persisted_seq) >= SEQ_PERSIST_STEP:
                self._schedule_debounced_save()
            return val

    def next_tid(self) -> int:
        with self._lock:
            val = self._tid & 0xFF
            self._tid = (val + 1) & 0xFF or 1
            return val

    def update_iv_index(self, iv_index: int, *, iv_update: bool = False, persist: bool = True) -> None:
        with self._lock:
            new_iv = int(iv_index) & 0xFFFFFFFF
            if new_iv < self.iv_index or (self.iv_index > 0 and new_iv > self.iv_index + 42):
                return
            changed = False
            if new_iv > self.iv_index:
                self.iv_index = new_iv
                self.iv_update_in_progress = iv_update
                if not iv_update:
                    self.seq = 1
                    self._target_reserved_seq = 1
                changed = True
            elif self.iv_update_in_progress and not iv_update:
                self.iv_update_in_progress = False
                self.seq = 1
                self._target_reserved_seq = 1
                changed = True
            if changed:
                self._seq_gen += 1
                self._seq_dirty = True
                if persist:
                    self._schedule_urgent_save()

    def update_proxy_health_seeds(
        self,
        seeds: dict[str, dict[str, float]],
        *,
        schedule: bool = True,
    ) -> bool:
        """Store volatile proxy RTT/RSSI/success seeds in the metadata journal only."""
        cleaned = {
            str(k): {
                str(mk): float(mv)
                for mk, mv in v.items()
                if mk in ("rtt_ms", "ema_rssi", "success_rate")
                and isinstance(mv, (int, float))
                and not isinstance(mv, bool)
            }
            for k, v in seeds.items()
            if isinstance(k, str) and k.strip() and isinstance(v, dict)
        }
        with self._lock:
            if not cleaned and not self.proxy_health_seeds:
                return False
            if self.proxy_health_seeds and _seeds_within_epsilon(cleaned, self.proxy_health_seeds):
                return False
            self.proxy_health_seeds = cleaned
            self._meta_gen += 1
            self._meta_dirty = True
            if schedule:
                self._schedule_meta_debounced_save()
            return True

    def update_runtime_stats(self, stats: dict[str, Any], *, schedule: bool = True) -> bool:
        """Store volatile runtime stats in the metadata journal only (never triggers SEQ fsync)."""
        cleaned = dict(stats)
        with self._lock:
            if cleaned == self.runtime_stats:
                return False
            self.runtime_stats = cleaned
            self._meta_gen += 1
            self._meta_dirty = True
            if schedule:
                self._schedule_meta_debounced_save()
            return True

    def record_learned_rule(self, did: str, rule: MeshRule, *, learned_proto: str = "") -> None:
        with self._lock:
            dev = self.devices.get(did)
            if dev is None:
                return
            changed = dev.learned_rules.get((rule.siid, rule.piid)) != rule
            dev.learned_rules[(rule.siid, rule.piid)] = rule
            dev.formats[(rule.siid, rule.piid)] = rule.fmt
            if learned_proto and dev.learned_proto != learned_proto:
                dev.learned_proto = learned_proto
                changed = True
            if changed:
                self._meta_gen += 1
                self._meta_dirty = True
                self._schedule_meta_debounced_save()

    def register_device(self, spec: MeshDeviceSpec) -> None:
        with self._lock:
            if spec.mac:
                with contextlib.suppress(ValueError):
                    spec.mac = normalize_mac(spec.mac)
            normalize_single_light_sig_rules(spec)
            prev = self.devices.get(spec.did)
            self.devices[spec.did] = spec
            self._addr_cache.clear()
            self._rev += 1
            if prev != spec:
                self._meta_gen += 1
                self._meta_dirty = True

    def device_by_address(self, addr: int) -> tuple[MeshDeviceSpec, int] | None:
        with self._lock:
            cached = self._addr_cache.get(addr)
            if cached is not None:
                dev, elem_idx = cached
                if self.devices.get(dev.did) is dev and dev.pri_address > 0:
                    span = max(1, min(16, dev.ele_num))
                    if dev.pri_address <= addr < dev.pri_address + span and (addr - dev.pri_address) == elem_idx:
                        return cached
                self._addr_cache.pop(addr, None)
            for dev in self.devices.values():
                if dev.pri_address > 0:
                    span = max(1, min(16, dev.ele_num))
                    if dev.pri_address <= addr < dev.pri_address + span:
                        res = (dev, addr - dev.pri_address)
                        if len(self._addr_cache) >= 4096:
                            self._addr_cache.clear()
                        self._addr_cache[addr] = res
                        return res
            return None

    def _build_seq_snapshot_locked(self) -> tuple[dict[str, Any], int, int, int]:
        """Build critical SEQ/IV JSON payload without mutating confirmed persisted watermarks."""
        snap_gen = self._seq_gen
        snap_iv = self.iv_index
        # When IV index changed relative to confirmed persisted IV, don't let stale old-IV _reserved_seq
        # inflate seq on the new IV index.
        if snap_iv != self._persisted_iv:
            snap_seq = max(self.seq, self._target_reserved_seq)
        else:
            snap_seq = max(self.seq, self._reserved_seq, self._target_reserved_seq)
        payload = {
            "schema": 2,
            "iv_index": snap_iv,
            "iv_update_in_progress": self.iv_update_in_progress,
            "unicast_address": self.unicast_address,
            "seq": snap_seq,
        }
        return payload, snap_gen, snap_seq, snap_iv

    def _build_meta_snapshot_locked(self) -> tuple[dict[str, Any], int]:
        """Build volatile metadata/rules/proxy-seeds payload without mutating dirty flags."""
        snap_gen = self._meta_gen
        payload: dict[str, Any] = {
            "devices": [
                {
                    "did": d.did,
                    "mac": d.mac,
                    "pri_address": d.pri_address,
                    "ele_num": d.ele_num,
                    "pdid": d.pdid,
                    "model": d.model,
                    "category": d.category,
                    "proto": d.proto,
                    "learned_proto": d.learned_proto,
                    "learned_rules": [
                        {
                            "siid": r.siid,
                            "piid": r.piid,
                            "fmt": r.fmt,
                            "index": r.index,
                            "notify": r.notify,
                        }
                        for r in d.learned_rules.values()
                    ],
                }
                for d in self.devices.values()
            ],
            "proxy_health_seeds": {str(k): dict(v) for k, v in self.proxy_health_seeds.items()},
        }
        if self.runtime_stats:
            payload["runtime_stats"] = dict(self.runtime_stats)
        return payload, snap_gen

    def _has_pending_seq_write_locked(self, *, fsync: bool) -> bool:
        if self.path is None:
            return False
        if not os.path.lexists(self.path):
            return True
        if self._seq_dirty:
            return True
        if self.seq > self._persisted_seq or self.seq > self._reserved_seq:
            return True
        if self._target_reserved_seq > self._persisted_seq:
            return True
        if self.iv_index != self._persisted_iv:
            return True
        return bool(fsync and self._seq_unfsynced)

    def save_seq(self, *, fsync: bool = True) -> None:
        """Atomically persist critical SEQ/IV/unicast state; watermarks update only after write succeeds."""
        if self.path is None:
            return
        with self._lock:
            if not self._loaded and os.path.lexists(self.path):
                _LOG.warning("Refusing to overwrite unloaded mesh state file: %s", self.path)
                return
            payload, snap_gen, snap_seq, snap_iv = self._build_seq_snapshot_locked()
        raw = _serialize_payload(payload)
        with self._io_lock:
            if not self._loaded and os.path.lexists(self.path):
                return
            if not (raw == self._last_seq_raw and not (fsync and self._seq_unfsynced)):
                _atomic_write_bytes(self.path, raw, mode=0o600, fsync=fsync)
                self._last_seq_raw = raw
                self._seq_unfsynced = not fsync
            self._loaded = True
        with self._lock:
            iv_rolled = snap_iv != self._persisted_iv
            self._persisted_seq = snap_seq
            self._reserved_seq = snap_seq if iv_rolled else max(self._reserved_seq, snap_seq)
            self._target_reserved_seq = snap_seq if iv_rolled else max(self._target_reserved_seq, snap_seq)
            self._persisted_iv = snap_iv
            self._persisted_seq_gen = max(self._persisted_seq_gen, snap_gen)
            if (
                self._seq_gen == snap_gen
                and self.seq <= self._persisted_seq
                and self.iv_index == self._persisted_iv
            ):
                self._seq_dirty = False

    def save_meta(self, *, fsync: bool = False) -> None:
        """Atomically persist volatile device rules, proxy seeds, and stats without fsync wear."""
        if self.meta_path is None:
            return
        with self._lock:
            if not self._loaded and self.path is not None and os.path.lexists(self.path):
                return
            payload, snap_gen = self._build_meta_snapshot_locked()
        raw = _serialize_payload(payload)
        with self._io_lock:
            if not self._loaded and self.path is not None and os.path.lexists(self.path):
                return
            if not (raw == self._last_meta_raw and not (fsync and self._meta_unfsynced)):
                _atomic_write_bytes(self.meta_path, raw, mode=0o600, fsync=fsync)
                self._last_meta_raw = raw
                self._meta_unfsynced = not fsync
        with self._lock:
            self._persisted_meta_gen = max(self._persisted_meta_gen, snap_gen)
            if self._meta_gen == snap_gen:
                self._meta_dirty = False

    def save(self, *, fsync: bool = True) -> None:
        """Persist dirty critical SEQ state and/or dirty volatile metadata."""
        if self.path is None:
            return
        with self._lock:
            if not self._loaded and os.path.lexists(self.path):
                _LOG.warning("Refusing to overwrite unloaded mesh state file: %s", self.path)
                return
            need_seq = self._has_pending_seq_write_locked(fsync=fsync)
            need_meta = self._meta_dirty and self.meta_path is not None
        if need_seq or not need_meta:
            self.save_seq(fsync=fsync)
        if need_meta:
            self.save_meta(fsync=False)

    def _schedule_debounced_save(self) -> None:
        if self.path is None:
            return
        with self._lock:
            self._seq_dirty = True
            loop = _running_loop()
            if loop is None:
                self.save_seq(fsync=False)
                return
            if self._save_handle is not None and not self._save_handle.cancelled():
                return
            self._save_handle = loop.call_later(self._save_debounce_s, self._on_save_timer)

    def _schedule_urgent_save(self) -> None:
        if self.path is None:
            return
        with self._lock:
            self._seq_dirty = True
            if self._save_handle is not None:
                self._save_handle.cancel()
                self._save_handle = None
            loop = _running_loop()
            if loop is None:
                self.save_seq(fsync=True)
                return
            self._start_bg_save(loop, fsync=True)

    def _schedule_meta_debounced_save(self) -> None:
        if self.meta_path is None:
            return
        with self._lock:
            self._meta_dirty = True
            loop = _running_loop()
            if loop is None:
                self.save_meta(fsync=False)
                return
            if self._meta_save_handle is not None and not self._meta_save_handle.cancelled():
                return
            self._meta_save_handle = loop.call_later(self._meta_debounce_s, self._on_meta_save_timer)

    def _on_save_timer(self) -> None:
        self._save_handle = None
        if self.path is None:
            return
        with self._lock:
            if not self._has_pending_seq_write_locked(fsync=False):
                return
        loop = _running_loop()
        if loop is None:
            self.save_seq(fsync=False)
            return
        self._start_bg_save(loop, fsync=False)

    def _on_meta_save_timer(self) -> None:
        self._meta_save_handle = None
        if not self._meta_dirty or self.meta_path is None:
            return
        loop = _running_loop()
        if loop is None:
            self.save_meta(fsync=False)
            return
        self._start_bg_meta_save(loop)

    def _start_bg_save(self, loop: asyncio.AbstractEventLoop, *, fsync: bool) -> None:
        prev = self._save_task

        async def _run() -> None:
            if prev is not None and not prev.done():
                with contextlib.suppress(BaseException):
                    await prev
            try:
                await asyncio.to_thread(self.save_seq, fsync=fsync)
            except OSError as exc:
                _LOG.warning("mesh SEQ persist deferred after I/O error: %s", exc)

        task = loop.create_task(_run(), name="mesh-state-save")
        self._save_task = task

        def _done(t: asyncio.Task[None]) -> None:
            if self._save_task is t:
                self._save_task = None
            if not t.cancelled():
                with contextlib.suppress(BaseException):
                    t.exception()

        task.add_done_callback(_done)

    def _start_bg_meta_save(self, loop: asyncio.AbstractEventLoop) -> None:
        prev = self._meta_save_task

        async def _run() -> None:
            if prev is not None and not prev.done():
                with contextlib.suppress(BaseException):
                    await prev
            try:
                await asyncio.to_thread(self.save_meta, fsync=False)
            except OSError as exc:
                _LOG.debug("mesh metadata persist deferred after I/O error: %s", exc)

        task = loop.create_task(_run(), name="mesh-meta-save")
        self._meta_save_task = task

        def _done(t: asyncio.Task[None]) -> None:
            if self._meta_save_task is t:
                self._meta_save_task = None
            if not t.cancelled():
                with contextlib.suppress(BaseException):
                    t.exception()

        task.add_done_callback(_done)

    async def flush(self, *, fsync: bool = True) -> None:
        """Cancel pending debounced saves and flush critical SEQ + volatile metadata off the event loop."""
        handle = self._save_handle
        self._save_handle = None
        if handle is not None:
            handle.cancel()
        mhandle = self._meta_save_handle
        self._meta_save_handle = None
        if mhandle is not None:
            mhandle.cancel()
        prev = self._save_task
        if prev is not None and not prev.done():
            with contextlib.suppress(BaseException):
                await prev
        mprev = self._meta_save_task
        if mprev is not None and not mprev.done():
            with contextlib.suppress(BaseException):
                await mprev
        with self._lock:
            need_seq = self._has_pending_seq_write_locked(fsync=fsync)
            need_meta = bool(self.meta_path is not None and self._meta_dirty)
        if need_seq:
            await asyncio.to_thread(self.save_seq, fsync=fsync)
        if need_meta:
            await asyncio.to_thread(self.save_meta, fsync=False)

    def load(self) -> None:
        if self.path is None:
            return
        doc = _read_json_capped(self.path)
        meta_doc = _read_json_capped(self.meta_path) if self.meta_path is not None else None
        if doc is None and meta_doc is None:
            return
        with self._lock:
            if doc is not None:
                if isinstance(doc.get("iv_index"), int):
                    self.iv_index = max(0, int(doc["iv_index"])) & 0xFFFFFFFF
                if isinstance(doc.get("iv_update_in_progress"), bool):
                    self.iv_update_in_progress = bool(doc["iv_update_in_progress"])
                if isinstance(doc.get("unicast_address"), int) and 1 <= int(doc["unicast_address"]) <= 0x7FFF:
                    self.unicast_address = int(doc["unicast_address"])
                if isinstance(doc.get("seq"), int):
                    self.seq = max(1, int(doc["seq"]) & 0xFFFFFF)
            # Load volatile metadata from split meta file first; fall back to legacy single-file fields.
            src_meta = meta_doc if meta_doc is not None else (doc or {})
            raw_seeds = src_meta.get("proxy_health_seeds")
            if isinstance(raw_seeds, dict):
                self.proxy_health_seeds = {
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
            raw_stats = src_meta.get("runtime_stats")
            if isinstance(raw_stats, dict):
                self.runtime_stats = dict(raw_stats)
            for item in src_meta.get("devices") or ():
                if not isinstance(item, dict) or not item.get("did"):
                    continue
                did = str(item["did"])
                rules: dict[tuple[int, int], MeshRule] = {}
                formats: dict[tuple[int, int], str] = {}
                for raw_r in item.get("learned_rules") or ():
                    if not isinstance(raw_r, dict):
                        continue
                    siid = int(raw_r.get("siid", 0))
                    piid = int(raw_r.get("piid", 0))
                    fmt = str(raw_r.get("fmt") or "bool")
                    idx = int(raw_r.get("index", 0))
                    notify = str(raw_r.get("notify") or "C5")
                    if siid > 0 and piid > 0:
                        rules[(siid, piid)] = MeshRule(siid=siid, piid=piid, fmt=fmt, index=idx, notify=notify)
                        formats[(siid, piid)] = fmt
                existing = self.devices.get(did)
                if existing is not None:
                    existing.learned_rules.update(rules)
                    existing.formats.update(formats)
                    if not existing.learned_proto and item.get("learned_proto"):
                        existing.learned_proto = str(item["learned_proto"])
                    normalize_single_light_sig_rules(existing)
                else:
                    spec = MeshDeviceSpec(
                        did=did,
                        mac=str(item.get("mac") or ""),
                        pri_address=int(item.get("pri_address") or 0),
                        ele_num=max(1, min(16, int(item.get("ele_num") or 1))),
                        pdid=int(item.get("pdid") or 0),
                        model=str(item.get("model") or ""),
                        category=str(item.get("category") or "switch"),
                        proto=str(item.get("proto") or "auto"),
                        learned_proto=str(item.get("learned_proto") or ""),
                        learned_rules=rules,
                        formats=formats,
                    )
                    normalize_single_light_sig_rules(spec)
                    self.devices[did] = spec
            self._addr_cache.clear()
            self._rev += 1
            self._loaded = True
            self._persisted_seq = self.seq
            self._reserved_seq = self.seq
            self._target_reserved_seq = self.seq
            self._persisted_iv = self.iv_index
            self._seq_dirty = False
            self._meta_dirty = False
            self._seq_unfsynced = False
            self._meta_unfsynced = False
            if doc is not None:
                seq_payload, _, _, _ = self._build_seq_snapshot_locked()
                self._last_seq_raw = _serialize_payload(seq_payload)
            if meta_doc is not None:
                meta_payload, _ = self._build_meta_snapshot_locked()
                self._last_meta_raw = _serialize_payload(meta_payload)
