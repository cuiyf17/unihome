# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'state' == '__init__' else _il.import_module('.state', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _MeshStateStoreSplitMixin1:
    __slots__ = ()

    @property
    def seq_corrupted(self) -> bool:
        """Return True when an existing critical SEQ file failed integrity validation."""
        return self._seq_corrupted
    @property
    def meta_corrupted(self) -> bool:
        """Return True when an existing metadata/rules file failed size or JSON validation."""
        return self._meta_corrupted
    @property
    def meta_unavailable_reason(self) -> str:
        """Explicit reason when metadata persistence is paused due to unreadable state."""
        return self._meta_unavailable_reason
    def _has_reserved_seq_locked(self, count: int = 1) -> bool:
        if self.path is None:
            return True
        if self._seq_corrupted or not self._loaded:
            return False
        if self.iv_index != self._persisted_iv or self.unicast_address != self._persisted_unicast:
            return False
        n = max(1, int(count))
        val = self.seq & 0xFFFFFF or 1
        return (val + n) <= self._reserved_seq
    def has_reserved_seq(self, count: int = 1) -> bool:
        """Return True if *count* SEQ values are already backed by a persisted reservation."""
        with self._lock:
            return self._has_reserved_seq_locked(count)
    @property
    def seq_unavailable_reason(self) -> str:
        """Explicit reason when critical SEQ allocation is paused or unavailable."""
        with self._lock:
            if self._seq_corrupted:
                return self._seq_unavailable_reason or f"corrupted mesh SEQ state file: {self.path}"
            if self.path is not None and not self._loaded and os.path.lexists(self.path):
                return f"unloaded existing mesh SEQ state file: {self.path}"
            if (self._seq_write_error or self._seq_paused) and not self._has_reserved_seq_locked(1):
                return self._seq_write_error or "mesh SEQ segment exhausted; waiting for durable persistence"
            return ""
    @property
    def seq_available(self) -> bool:
        """Return True when SEQ allocation is safe to proceed."""
        with self._lock:
            if self.path is None:
                return True
            if self._seq_corrupted:
                return False
            if not self._loaded and os.path.lexists(self.path):
                return False
            if (self._seq_write_error or self._seq_paused) and not self._has_reserved_seq_locked(1):
                return False
            return True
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
    def ensure_rpl_isolation(
        self,
        *,
        extra_used: set[int] | None = None,
        persist: bool = True,
        force_rotate: bool = False,
    ) -> int:
        """Rotate controller address away from ``0x0001`` or colliding addresses onto ``0x7E88``."""
        with self._lock:
            if self._seq_corrupted or (self.path is not None and not self._loaded and os.path.lexists(self.path)):
                return self.unicast_address
            used = self._used_unicast_locked(extra_used)
            cur = self.unicast_address
            if not force_rotate and cur != 1 and cur not in used and 1 <= cur <= 0x7FFF:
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
            self._reserved_seq = 1 if self.path is None else 0
            self._target_reserved_seq = 1
            self._seq_gen += 1
            self._seq_dirty = True
            need_save = bool(persist)
        if need_save:
            self.save_seq(fsync=True)
        return chosen
    def apply_startup_stride(self, stride: int = STARTUP_SEQ_STRIDE, *, persist: bool = True) -> int:
        """Advance SEQ by ``+stride`` at startup so unclean restarts never trigger node RPL drops."""
        with self._lock:
            if self._seq_corrupted or (self.path is not None and not self._loaded and os.path.lexists(self.path)):
                return self.seq
            if not self.keys_ready:
                return self.seq
            step = max(1, int(stride))
            bumped = min(0xFFFFFF, self.seq + step)
            self.seq = bumped
            self._target_reserved_seq = max(self._target_reserved_seq, bumped)
            self._seq_gen += 1
            self._seq_dirty = True
            need_save = bool(persist)
        if need_save:
            self.save_seq(fsync=True)
        return bumped
    def recover_corrupted_state(
        self,
        *,
        seq: int | None = None,
        iv_index: int | None = None,
        unicast_address: int | None = None,
        persist: bool = True,
    ) -> None:
        """Trusted recovery path after a corrupted SEQ file has been inspected or repaired."""
        with self._lock:
            if unicast_address is not None:
                self.unicast_address = max(1, min(0x7FFF, int(unicast_address)))
            if iv_index is not None:
                self.iv_index = max(0, int(iv_index)) & 0xFFFFFFFF
            if seq is not None:
                self.seq = max(1, min(0xFFFFFF, int(seq)))
            self._seq_corrupted = False
            self._seq_paused = False
            self._seq_unavailable_reason = ""
            self._seq_write_error = ""
            self._loaded = True
            self._reserved_seq = 0 if self.path is not None else self.seq
            self._target_reserved_seq = min(0xFFFFFF, self.seq + SEQ_BLOCK_RESERVE)
            self._last_seq_raw = None
            self._seq_gen += 1
            self._seq_dirty = True
        if persist and self.path is not None:
            self.save_seq(fsync=True)
    def reserve_seq(self, count: int = 1, *, fsync: bool = True) -> int:
        """Reliably persist a SEQ reservation block before issuing any sequence numbers in it."""
        n = max(1, int(count))
        with self._lock:
            if self._seq_corrupted:
                raise MeshSeqUnavailableError(
                    self._seq_unavailable_reason or f"corrupted mesh SEQ state file: {self.path}"
                )
            if self.path is not None and not self._loaded and os.path.lexists(self.path):
                raise MeshSeqUnavailableError(f"unloaded existing mesh SEQ state file: {self.path}")
            val = self.seq & 0xFFFFFF or 1
            if val + n > 0xFFFFFF:
                raise MeshSeqUnavailableError("SIG Mesh SEQ exhausted on current IV Index; trigger IV Update")
            if self.path is None:
                return 0xFFFFFF
            if self._has_reserved_seq_locked(n):
                return self._reserved_seq
            ctx_changed = self.iv_index != self._persisted_iv or self.unicast_address != self._persisted_unicast
            target = min(0xFFFFFF, val + n + SEQ_BLOCK_RESERVE)
            self._target_reserved_seq = target if ctx_changed else max(self._target_reserved_seq, target)
            self._seq_dirty = True
        try:
            self.save_seq(fsync=fsync)
        except OSError as exc:
            raise MeshSeqUnavailableError(
                self.seq_unavailable_reason or f"mesh SEQ persist failed: {exc}"
            ) from exc
        with self._lock:
            if not self._has_reserved_seq_locked(n):
                raise MeshSeqUnavailableError(
                    self.seq_unavailable_reason or "mesh SEQ reservation did not advance durable bound"
                )
            return self._reserved_seq
    async def ensure_seq_reserved(self, count: int = 1, *, fsync: bool = True) -> int:
        """Ensure *count* SEQ values are durably reserved off the asyncio event loop."""
        if self.has_reserved_seq(count):
            return self._reserved_seq if self.path is not None else 0xFFFFFF
        prev = self._save_task
        if prev is not None and not prev.done():
            try:
                await asyncio.shield(prev)
            except Exception:
                pass
        if self.has_reserved_seq(count):
            return self._reserved_seq
        return await asyncio.to_thread(self.reserve_seq, count, fsync=fsync)
    def next_seq(self, count: int = 1) -> int:
        """Allocate *count* contiguous 24-bit SEQ numbers only within durably persisted bounds."""
        n = max(1, int(count))
        with self._lock:
            if self._seq_corrupted:
                raise MeshSeqUnavailableError(
                    self._seq_unavailable_reason or f"corrupted mesh SEQ state file: {self.path}"
                )
            if self.path is not None and not self._loaded and os.path.lexists(self.path):
                raise MeshSeqUnavailableError(f"unloaded existing mesh SEQ state file: {self.path}")
            val = self.seq & 0xFFFFFF or 1
            if val + n > 0xFFFFFF:
                raise MeshSeqUnavailableError("SIG Mesh SEQ exhausted on current IV Index; trigger IV Update")
            if self.path is None:
                self.seq = val + n
                self._seq_gen += 1
                return val

            need_reserve = not self._has_reserved_seq_locked(n)
            loop = _running_loop() if need_reserve else None

            if need_reserve and loop is not None:
                ctx_changed = self.iv_index != self._persisted_iv or self.unicast_address != self._persisted_unicast
                target = min(0xFFFFFF, val + n + SEQ_BLOCK_RESERVE)
                self._target_reserved_seq = target if ctx_changed else max(self._target_reserved_seq, target)
                self._seq_dirty = True
                self._seq_paused = True
                err_msg = (
                    self._seq_write_error
                    or "mesh SEQ segment exhausted; waiting for durable persistence"
                )
            else:
                err_msg = ""

        if err_msg:
            self._schedule_urgent_save()
            raise MeshSeqUnavailableError(err_msg)

        if need_reserve:
            # No running event loop: persist durable reservation synchronously before issuing SEQ.
            self.reserve_seq(n, fsync=True)

        schedule_mode = ""
        with self._lock:
            if self._seq_corrupted:
                raise MeshSeqUnavailableError(
                    self._seq_unavailable_reason or f"corrupted mesh SEQ state file: {self.path}"
                )
            val = self.seq & 0xFFFFFF or 1
            if val + n > 0xFFFFFF:
                raise MeshSeqUnavailableError("SIG Mesh SEQ exhausted on current IV Index; trigger IV Update")
            if not self._has_reserved_seq_locked(n):
                raise MeshSeqUnavailableError(
                    self._seq_write_error or "mesh SEQ segment exhausted; waiting for durable persistence"
                )
            self.seq = val + n
            self._seq_gen += 1
            if self._reserved_seq - self.seq <= SEQ_REFILL_WATERMARK and self._reserved_seq < 0xFFFFFF:
                refill = min(0xFFFFFF, self.seq + SEQ_BLOCK_RESERVE)
                if refill > self._target_reserved_seq:
                    self._target_reserved_seq = refill
                self._seq_dirty = True
                schedule_mode = "urgent"
            elif self.seq > self._persisted_seq and (self.seq - self._persisted_seq) >= SEQ_PERSIST_STEP:
                self._seq_dirty = True
                schedule_mode = "debounced"
        if schedule_mode == "urgent":
            self._schedule_urgent_save()
        elif schedule_mode == "debounced":
            self._schedule_debounced_save()
        return val
    def next_tid(self) -> int:
        with self._lock:
            val = self._tid & 0xFF
            self._tid = (val + 1) & 0xFF or 1
            return val
    def update_iv_index(self, iv_index: int, *, iv_update: bool = False, persist: bool = True) -> None:
        need_urgent = False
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
                need_urgent = bool(persist)
        if need_urgent:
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
        changed = False
        with self._lock:
            dev = self.devices.get(did)
            if dev is None:
                return
            if rule.notify.upper() == "824E" and (rule.siid, rule.piid) == (2, 2) and rule.fmt == "uint8":
                rng = (getattr(dev, "prop_ranges", None) or {}).get((2, 2))
                is_raw16 = (
                    rng[1] >= 65535.0
                    if rng is not None and rng[1] > rng[0]
                    else dev.formats.get((2, 2)) == "uint16"
                )
                if is_raw16:
                    rule = MeshRule(
                        siid=rule.siid,
                        piid=rule.piid,
                        fmt="uint16",
                        index=rule.index,
                        notify=rule.notify,
                    )
            changed = dev.learned_rules.get((rule.siid, rule.piid)) != rule
            dev.learned_rules[(rule.siid, rule.piid)] = rule
            dev.formats[(rule.siid, rule.piid)] = rule.fmt
            if learned_proto and dev.learned_proto != learned_proto:
                dev.learned_proto = learned_proto
                changed = True
            if changed:
                self._meta_gen += 1
                self._meta_dirty = True
        if changed:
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
    def _build_seq_snapshot_locked(self) -> tuple[dict[str, Any], int, int, int, int]:
        """Build critical SEQ/IV JSON payload without mutating confirmed persisted watermarks."""
        snap_gen = self._seq_gen
        snap_iv = self.iv_index
        snap_unicast = self.unicast_address
        # When IV index or source unicast changed relative to confirmed persisted state,
        # don't let stale old-context _reserved_seq inflate seq on the new context.
        if snap_iv != self._persisted_iv or snap_unicast != self._persisted_unicast:
            snap_seq = max(self.seq, self._target_reserved_seq)
        else:
            snap_seq = max(self.seq, self._reserved_seq, self._target_reserved_seq)
        payload = {
            "schema": 2,
            "iv_index": snap_iv,
            "iv_update_in_progress": self.iv_update_in_progress,
            "unicast_address": snap_unicast,
            "seq": snap_seq,
        }
        return payload, snap_gen, snap_seq, snap_iv, snap_unicast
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
        if self.path is None or self._seq_corrupted:
            return False
        if not self._loaded and os.path.lexists(self.path):
            return False
        if not os.path.lexists(self.path):
            return True
        if self._legacy_migrated:
            return True
        if self._seq_dirty:
            return True
        if self.seq > self._persisted_seq or self.seq > self._reserved_seq:
            return True
        if self._target_reserved_seq > self._persisted_seq:
            return True
        if self.iv_index != self._persisted_iv or self.unicast_address != self._persisted_unicast:
            return True
        return bool(fsync and self._seq_unfsynced)
    def save_seq(self, *, fsync: bool = True) -> None:
        """Atomically persist critical SEQ/IV/unicast state; watermarks update only after write succeeds."""
        if self.path is None:
            return
        with self._io_lock:
            with self._lock:
                if self._seq_corrupted or (not self._loaded and os.path.lexists(self.path)):
                    _LOG.warning("Refusing to overwrite unloaded or corrupted mesh state file: %s", self.path)
                    return
                if self._last_seq_raw is not None and not self._has_pending_seq_write_locked(fsync=fsync):
                    return
                payload, snap_gen, snap_seq, snap_iv, snap_unicast = self._build_seq_snapshot_locked()
            raw = _serialize_payload(payload)
            if not (raw == self._last_seq_raw and not (fsync and self._seq_unfsynced)):
                try:
                    _atomic_write_bytes(self.path, raw, mode=0o600, fsync=fsync)
                except OSError as exc:
                    with self._lock:
                        self._seq_paused = True
                        self._seq_write_error = f"mesh SEQ persist failed: {exc}"
                        self._seq_dirty = True
                    raise
                self._last_seq_raw = raw
                self._seq_unfsynced = not fsync
            with self._lock:
                self._loaded = True
                ctx_changed = snap_iv != self._persisted_iv or snap_unicast != self._persisted_unicast
                self._persisted_seq = snap_seq
                self._reserved_seq = snap_seq if ctx_changed else max(self._reserved_seq, snap_seq)
                self._target_reserved_seq = snap_seq if ctx_changed else max(self._target_reserved_seq, snap_seq)
                self._persisted_iv = snap_iv
                self._persisted_unicast = snap_unicast
                self._persisted_seq_gen = max(self._persisted_seq_gen, snap_gen)
                self._seq_paused = False
                self._seq_write_error = ""
                self._legacy_migrated = False
                if (
                    self._seq_gen == snap_gen
                    and self.seq <= self._persisted_seq
                    and self.iv_index == self._persisted_iv
                    and self.unicast_address == self._persisted_unicast
                ):
                    self._seq_dirty = False
    def save_meta(self, *, fsync: bool = False) -> None:
        """Atomically persist volatile device rules, proxy seeds, and stats without fsync wear."""
        if self.meta_path is None:
            return
        with self._io_lock:
            with self._lock:
                if self._seq_corrupted or self._meta_corrupted:
                    _LOG.warning(
                        "Refusing to overwrite protected mesh metadata file %s (%s)",
                        self.meta_path,
                        self._meta_unavailable_reason or "corrupted state",
                    )
                    return
                if not self._loaded and (
                    (self.path is not None and os.path.lexists(self.path))
                    or os.path.lexists(self.meta_path)
                ):
                    _LOG.warning("Refusing to overwrite unloaded mesh metadata file: %s", self.meta_path)
                    return
                payload, snap_gen = self._build_meta_snapshot_locked()
            raw = _serialize_payload(payload)
            if len(raw) > _MAX_META_BYTES:
                raw = (
                    json.dumps(payload, separators=(",", ":"), ensure_ascii=False, sort_keys=True)
                    + "\n"
                ).encode("utf-8")
            if len(raw) > _MAX_META_BYTES:
                _LOG.error(
                    "Refusing to write oversize mesh metadata (%d > %d bytes): %s",
                    len(raw),
                    _MAX_META_BYTES,
                    self.meta_path,
                )
                with self._lock:
                    self._meta_dirty = True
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
            if self._seq_corrupted or (not self._loaded and os.path.lexists(self.path)):
                _LOG.warning("Refusing to overwrite unloaded or corrupted mesh state file: %s", self.path)
                return
            need_seq = self._has_pending_seq_write_locked(fsync=fsync)
            need_meta = self._meta_dirty and self.meta_path is not None and not self._meta_corrupted
        if need_seq or (not need_meta and self._last_seq_raw is None):
            self.save_seq(fsync=fsync)
        if need_meta:
            self.save_meta(fsync=False)
