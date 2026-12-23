from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mesh_self_heal' == '__init__' else _il.import_module('.mesh_self_heal', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _MeshResetSelfHealerSplitMixin1:
    __slots__ = ()

    def _mac_restore_lock(self, mac: str) -> asyncio.Lock:
        lk = self._mac_restore_locks.get(mac)
        if lk is None:
            lk = asyncio.Lock()
            self._mac_restore_locks[mac] = lk
        return lk
    def _get_store(self) -> Any | None:
        if self._store is not None:
            return self._store
        hass = getattr(self.runtime, "hass", None)
        if hass is None:
            return None
        entry_id = str(getattr(getattr(self.runtime, "entry", None), "entry_id", "") or "default")
        with contextlib.suppress(Exception):
            from homeassistant.helpers.storage import Store

            self._store = Store(hass, 1, f"unihome.{entry_id}.mesh_self_heal", private=True)
            return self._store
        return None
    def _build_persist_payload(self) -> dict[str, Any]:
        return {
            "pending": {m: dict(self._pending_reset_macs[m]) for m in sorted(self._pending_reset_macs)},
            "snapshots": {
                m: self._snapshots[m].to_dict()
                for m in sorted(self._pending_reset_macs)
                if m in self._snapshots
            },
            "history": list(self._history),
        }
    def _cancel_save_timer(self) -> None:
        h = self._save_timer
        if h is not None:
            h.cancel()
            self._save_timer = None
    def _track_save_task(self, task: Any) -> None:
        if not isinstance(task, asyncio.Task):
            return
        self._save_task = task

        def _clear(done_t: asyncio.Task[None]) -> None:
            if self._save_task is done_t:
                self._save_task = None

        task.add_done_callback(_clear)
    def _fire_scheduled_save(self) -> None:
        self._save_timer = None
        if getattr(self.runtime, "_stopped", False):
            return
        spawn = getattr(self.runtime, "_spawn", None)
        if callable(spawn):
            with contextlib.suppress(Exception):
                t = spawn(self.async_save())
                self._track_save_task(t)
                return
        with contextlib.suppress(RuntimeError):
            self._track_save_task(asyncio.create_task(self.async_save()))
    def _spawn_save(self) -> None:
        self._cancel_save_timer()
        self._save_dirty = True
        if self._get_store() is None:
            return
        self._fire_scheduled_save()
    def _warn_once_per_change(self, key: Any, signature: Any, msg: str, *args: Any) -> None:
        if self._logged_warn_keys.get(key) != signature:
            if len(self._logged_warn_keys) >= 512:
                self._logged_warn_keys.clear()
            self._logged_warn_keys[key] = signature
            _LOG.warning(msg, *args)
        else:
            _LOG.debug(msg, *args)
    def _clear_warn_keys_for_mac(self, mac: str) -> None:
        if not self._logged_warn_keys:
            return
        for k in [k for k in self._logged_warn_keys if isinstance(k, tuple) and mac in k]:
            self._logged_warn_keys.pop(k, None)
    def _mac_cooldown_wait_s(self, mac: str) -> float:
        step = self._mac_cooldown_step.get(mac, 0)
        if step <= 0:
            return 0.0
        idx = min(step - 1, len(_MAC_COOLDOWN_SCHEDULE_S) - 1)
        return _MAC_COOLDOWN_SCHEDULE_S[idx]
    def _is_mac_on_cooldown(self, mac: str, now: float) -> bool:
        ts = self._mac_cooldown.get(mac)
        if ts is None:
            return False
        wait_s = self._mac_cooldown_wait_s(mac) or _MAC_COOLDOWN_S
        return (now - ts) < wait_s
    def _prune_beacon_ts(self, now: float | None = None) -> None:
        if not self._last_beacon_ts:
            return
        cur = time.time() if now is None else float(now)
        cutoff = cur - _BEACON_TS_TTL_S
        for m in [m for m, ts in self._last_beacon_ts.items() if ts < cutoff]:
            self._last_beacon_ts.pop(m, None)
        while len(self._last_beacon_ts) > _BEACON_TS_MAX:
            oldest = min(self._last_beacon_ts, key=lambda k: self._last_beacon_ts[k])
            self._last_beacon_ts.pop(oldest, None)
    def _record_mac_attempt(self, mac: str, now: float) -> None:
        self._mac_cooldown[mac] = now
        self._mac_cooldown_step[mac] = self._mac_cooldown_step.get(mac, 0) + 1
    def _has_recent_offline_mesh_switch(self, now: float) -> bool:
        rt = self.runtime
        hub_devs = getattr(getattr(rt, "hub", None), "devices", None)
        if not isinstance(hub_devs, Mapping) or not hub_devs:
            return False
        spec_fn = getattr(rt.hub, "spec_for", None)
        excluded = getattr(rt, "excluded", ()) or ()
        recent = False
        seen_dids: set[str] = set()
        for did, info in hub_devs.items():
            if did in excluded or not is_ble_or_mesh_device(info):
                continue
            spec = spec_fn(did) if callable(spec_fn) else None
            if is_sleepy_or_passive_device(info, spec):
                continue
            seen_dids.add(did)
            if getattr(info, "online", None) is False:
                first_ts = self._offline_seen_at.setdefault(did, now)
                if (now - first_ts) <= _RECENT_OFFLINE_WINDOW_S:
                    recent = True
            else:
                self._offline_seen_at.pop(did, None)
        for stale_did in [d for d in self._offline_seen_at if d not in seen_dids]:
            self._offline_seen_at.pop(stale_did, None)
        return recent
    async def async_load(self) -> None:
        """Load persisted self-heal snapshots, pending tasks, and history from HA Store."""
        if self._store_loaded:
            return
        st = self._get_store()
        if st is None:
            self._store_loaded = True
            return
        try:
            raw: Any = await st.async_load()
        except Exception:
            _LOG.debug("self-heal store load failed", exc_info=True)
            return
        self._store_loaded = True
        if not isinstance(raw, Mapping):
            self._persisted_sig = _self_heal_payload_sig(self._build_persist_payload())
            return
        migrated_legacy = False
        for mac_k, sraw in (raw.get("snapshots") or {}).items():
            if not isinstance(sraw, Mapping):
                continue
            mac = _util.norm_mac_colon(str(mac_k or sraw.get("mac") or ""))
            if mac and mac not in self._snapshots:
                snap = KnownDeviceSnapshot.from_dict(sraw)
                snap.mac = mac
                raw_tok, raw_bk, raw_fp = snap.old_token, snap.old_bindkey, snap.old_mesh_key_fp
                snap.old_token = _hash_cred(raw_tok)
                snap.old_bindkey = _hash_cred(raw_bk)
                snap.old_mesh_key_fp = _normalize_legacy_mesh_fp(raw_fp)
                if (snap.old_token, snap.old_bindkey, snap.old_mesh_key_fp) != (raw_tok, raw_bk, raw_fp):
                    migrated_legacy = True
                self._snapshots[mac] = snap
        for mac_k, praw in (raw.get("pending") or {}).items():
            mac = _util.norm_mac_colon(str(mac_k or ""))
            if not mac or mac in self._pending_reset_macs:
                continue
            if isinstance(praw, Mapping):
                rec: dict[str, Any] = {
                    "ts": float(praw.get("ts") or 0.0),
                    "stage": str(praw.get("stage") or "detected"),
                    "target_did": str(praw.get("target_did") or ""),
                    "last_error": str(praw.get("last_error") or ""),
                }
                if isinstance(praw.get("pending_meta_items"), (list, tuple)):
                    rec["pending_meta_items"] = [str(x) for x in praw["pending_meta_items"] if str(x)]
                if praw.get("meta_retries") is not None:
                    rec["meta_retries"] = int(praw.get("meta_retries") or 0)
                if praw.get("gateway"):
                    rec["gateway"] = str(praw["gateway"])
                self._pending_reset_macs[mac] = rec
            elif isinstance(praw, (int, float)):
                self._pending_reset_macs[mac] = {"ts": float(praw), "stage": "detected", "target_did": "", "last_error": ""}
        if not self._history and isinstance(raw.get("history"), list):
            for h in raw["history"]:
                if isinstance(h, Mapping):
                    self._history.append(dict(h))
        hub_devs = getattr(getattr(self.runtime, "hub", None), "devices", None)
        dropped_non_ble = False
        if isinstance(hub_devs, Mapping):
            for mac in list(self._pending_reset_macs):
                snap = self._snapshots.get(mac)
                cur_info = hub_devs.get(snap.old_did) if (snap is not None and snap.old_did) else None
                if cur_info is not None and not is_ble_or_mesh_device(cur_info):
                    self._pending_reset_macs.pop(mac, None)
                    self._snapshots.pop(mac, None)
                    dropped_non_ble = True
        if not migrated_legacy and not dropped_non_ble:
            self._persisted_sig = _self_heal_payload_sig(self._build_persist_payload())
        elif dropped_non_ble:
            self._schedule_save()
        for mac, rec in list(self._pending_reset_macs.items()):
            if rec.get("stage") in _NON_BLOCKING_RESET_STAGES:
                continue
            if (snap := self._snapshots.get(mac)) is not None and snap.old_did:
                self._sync_mesh_reset_state(snap.old_did, True)
    async def async_save(self) -> None:
        """Persist active pending resets, frozen snapshots, and recovery history."""
        st = self._get_store()
        if st is None:
            return
        self._cancel_save_timer()
        async with self._save_lock:
            for _ in range(3):
                payload = self._build_persist_payload()
                sig = _self_heal_payload_sig(payload)
                if sig == self._persisted_sig:
                    self._save_dirty = False
                    return
                try:
                    await st.async_save(payload)
                except Exception:
                    self._save_dirty = True
                    return
                self._persisted_sig = sig
                cur_sig = _self_heal_payload_sig(self._build_persist_payload())
                if cur_sig == sig:
                    self._save_dirty = False
                    return
                self._save_dirty = True
    def _schedule_save(self, *, delay_s: float = _SAVE_DEBOUNCE_S) -> None:
        self._save_dirty = True
        if self._get_store() is None:
            return
        if self._save_timer is not None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            spawn = getattr(self.runtime, "_spawn", None)
            if callable(spawn):
                with contextlib.suppress(Exception):
                    self._track_save_task(spawn(self.async_save()))
            return
        self._save_timer = loop.call_later(max(0.0, delay_s), self._fire_scheduled_save)
    def _clear_mac_runtime_state(self, mac: str) -> None:
        self._mac_cooldown.pop(mac, None)
        self._mac_cooldown_step.pop(mac, None)
        self._mac_gatt_attempts.pop(mac, None)
        self._last_beacon_ts.pop(mac, None)
        self._clear_warn_keys_for_mac(mac)
    def _drop_mac(self, mac: str) -> bool:
        snap = self._snapshots.pop(mac, None)
        self._neg_cache.pop(mac, None)
        self._clear_mac_runtime_state(mac)
        self._mac_restore_locks.pop(mac, None)
        was_pending = self._pending_reset_macs.pop(mac, None) is not None
        if was_pending and snap is not None and snap.old_did:
            self._sync_mesh_reset_state(snap.old_did, False)
        return was_pending
    def is_pending_reset_did(self, did: str) -> bool:
        """Return True when *did* belongs to a device currently pending factory-reset recovery."""
        if not did:
            return False
        for mac, st in self._pending_reset_macs.items():
            if isinstance(st, Mapping) and st.get("stage") in _NON_BLOCKING_RESET_STAGES:
                continue
            snap = self._snapshots.get(mac)
            if snap is not None and snap.old_did == did:
                return True
        return False
    def _sync_mesh_reset_state(self, did: str, is_reset: bool, *, notify: bool = True) -> None:
        if not did:
            return
        stack = getattr(self.runtime, "stack", None)
        transports = getattr(stack, "transports", None) or getattr(getattr(stack, "router", None), "transports", None) or ()
        fn_name = "mark_device_reset" if is_reset else "clear_device_reset"
        for tr in transports:
            if callable(fn := getattr(tr, fn_name, None)):
                with contextlib.suppress(Exception):
                    fn(did)
        if notify and callable(notify_fn := getattr(self.runtime, "_notify", None)):
            with contextlib.suppress(Exception):
                notify_fn(did, "avail", None)
    def forget_device(self, *, did: str = "", mac: str = "") -> None:
        """Drop stale self-heal snapshots when a device is removed or excluded by the user."""
        changed = False
        if mac and (norm := _util.norm_mac_colon(mac)):
            changed |= self._drop_mac(norm)
        if did:
            for k in [k for k, snap in self._snapshots.items() if snap.old_did == did]:
                changed |= self._drop_mac(k)
        self._known_macs_fp = self._known_macs_cache = None
        if changed:
            self._schedule_save()
    def _has_active_unprov_ble_candidate(self, norm_mac: str) -> bool:
        if not norm_mac or self._has_fresh_registered_evidence(norm_mac):
            return False
        ble = getattr(getattr(self.runtime, "stack", None), "ble", None)
        unknown_seen = getattr(ble, "_unknown_seen", None)
        if isinstance(unknown_seen, Mapping):
            rec = unknown_seen.get(norm_mac.upper()) or unknown_seen.get(norm_mac)
            if rec is not None and bool(getattr(rec, "unprovisioned", False)):
                last_seen = float(getattr(rec, "last_seen", 0.0) or 0.0)
                if (time.monotonic() - last_seen) <= 120.0:
                    return True
        return False
    def note_live_device_activity(self, *, did: str = "", mac: str = "", source: str = "") -> bool:
        """Immediately clear unconfirmed reset suspicion when direct/local/authenticated device traffic arrives."""
        if not getattr(self, "_pending_reset_macs", None):
            return False
        src = str(source or "").strip().lower()
        if src and src not in _LIVE_CLEAR_SOURCES:
            return False
        norm_mac = _util.norm_mac_colon(mac) if mac else ""
        did_str = str(did or "").strip()
        if not norm_mac and not did_str:
            return False
        now_mono = time.monotonic()
        cleared_any = False
        for pmac, rec in list(self._pending_reset_macs.items()):
            stage = str(rec.get("stage") or "detected") if isinstance(rec, Mapping) else "detected"
            if stage not in _SUSPECTED_RESET_STAGES:
                continue
            snap = self._snapshots.get(pmac)
            snap_did = snap.old_did if snap is not None else ""
            target_did = str(rec.get("target_did") or "") if isinstance(rec, Mapping) else ""
            if norm_mac and pmac != norm_mac:
                continue
            if not norm_mac and did_str not in (snap_did, target_did):
                continue
            if src not in ("ble", "user_write"):
                mono_ts = float(rec.get("mono_ts") or 0.0) if isinstance(rec, Mapping) else 0.0
                if mono_ts > 0.0 and now_mono < (mono_ts + 0.5):
                    continue
                if self._has_active_unprov_ble_candidate(pmac):
                    continue
            self._pending_reset_macs.pop(pmac, None)
            self._clear_mac_runtime_state(pmac)
            if snap_did:
                self._sync_mesh_reset_state(snap_did, False, notify=True)
            if target_did and target_did != snap_did:
                self._sync_mesh_reset_state(target_did, False, notify=True)
            cleared_any = True
        if cleared_any:
            self._schedule_save()
            self._push_devices()
        return cleared_any
    def note_reset_detected(self, mac: str, *, reset_backoff: bool = False) -> KnownDeviceSnapshot | None:
        """Freeze pre-reset config for a known BLE/Mesh MAC as soon as a reset beacon arrives."""
        norm = _util.norm_mac_colon(mac)
        if not norm or not self.is_known_mac(norm):
            return None
        if norm in self._pending_reset_macs and norm in self._snapshots:
            if reset_backoff:
                self._mac_gatt_attempts.pop(norm, None)
                self._mac_cooldown_step.pop(norm, None)
                self._mac_cooldown.pop(norm, None)
            return self._snapshots.get(norm)
        snaps = self.refresh_known_snapshots()
        now = time.time()
        snap = snaps.get(norm)
        if snap is not None and not snap.detected_ts:
            snap.detected_ts = now
        added_pending = norm not in self._pending_reset_macs
        if added_pending:
            self._pending_reset_macs[norm] = {
                "ts": now,
                "mono_ts": time.monotonic(),
                "stage": "detected",
                "target_did": "",
                "last_error": "",
            }
            self._spawn_save()
        if snap is not None and snap.old_did:
            self._sync_mesh_reset_state(snap.old_did, True)
        if added_pending:
            if callable(stop_wd := getattr(self.runtime, "stop_ble_mesh_self_heal_watchdog", None)) and callable(
                start_wd := getattr(self.runtime, "start_ble_mesh_self_heal_watchdog", None)
            ):
                with contextlib.suppress(Exception):
                    try:
                        stop_wd(include_pending=False)
                    except TypeError:
                        stop_wd()
                    start_wd()
            self._push_devices()
        return snap
    def _pending_manual_rows(self, exclude_macs: set[str] | frozenset[str] = frozenset()) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for mac, state in list(self._pending_reset_macs.items()):
            if mac in exclude_macs:
                continue
            stage = state.get("stage", "detected") if isinstance(state, Mapping) else "detected"
            if stage in _NON_BLOCKING_RESET_STAGES:
                continue
            snap = self._snapshots.get(mac)
            ts_val = state.get("ts", 0.0) if isinstance(state, Mapping) else float(state or 0.0)
            out.append({
                "mac": mac,
                "did": snap.old_did if snap is not None else "",
                "name": snap.name if snap is not None else mac,
                "room": snap.room if snap is not None else "",
                "model": snap.model if snap is not None else "",
                "stage": stage,
                "detected_ts": int(ts_val or 0),
                "reason": "mesh_v1_manual_rebind",
            })
        return out
    def _has_target_join_evidence(
        self,
        snap: KnownDeviceSnapshot,
        candidate_did: str,
        candidate_info: Any,
        added_dids: Iterable[str] = (),
        updated_key_dids: Iterable[str] = (),
    ) -> bool:
        if not candidate_did:
            return False
        added_set = {str(d) for d in added_dids if d}
        updated_set = {str(d) for d in updated_key_dids if d}
        if candidate_did != snap.old_did or candidate_did in added_set or candidate_did in updated_set:
            return True
        acct = getattr(self.runtime, "account", None)
        new_tok, new_bk, new_mesh_fp = _cred_snapshot(acct, candidate_did, candidate_info)
        old_tok = _hash_cred(snap.old_token)
        old_bk = _hash_cred(snap.old_bindkey)
        old_mesh_fp = _normalize_legacy_mesh_fp(snap.old_mesh_key_fp)
        return (
            bool(old_tok and new_tok and new_tok != old_tok)
            or bool(old_bk and new_bk and new_bk != old_bk)
            or bool(old_mesh_fp and new_mesh_fp and new_mesh_fp != old_mesh_fp)
        )
    def _iter_known_objs(self) -> list[Any]:
        rt = self.runtime
        out: list[Any] = list(getattr(getattr(rt, "hub", None), "devices", {}).values())
        acct = getattr(rt, "account", None)
        if acct is not None and callable(getattr(acct, "devices", None)):
            seen = {str(getattr(d, "did", "")) for d in out}
            out.extend(d for d in (acct.devices() or ()) if str(getattr(d, "did", "")) not in seen)
        return out
    async def _complete_restore_locked(
        self, snap: KnownDeviceSnapshot, restored_did: str, restored_info: Any | None, gateway: str
    ) -> dict[str, Any] | None:
        self._last_meta_failures.pop(snap.mac, None)
        self._set_pending_state(snap.mac, stage="rebound", target_did=restored_did)
        if not await self._restore_runtime_and_ha(snap, restored_did, restored_info):
            self._last_meta_failures.pop(snap.mac, None)
            return None
        meta_failed = self._last_meta_failures.pop(snap.mac, [])
        flex_ok = await self._restore_switch_settings(snap, restored_did)
        self._sync_mesh_reset_state(restored_did, False)
        if snap.old_did and snap.old_did != restored_did:
            self._sync_mesh_reset_state(snap.old_did, False)
        if meta_failed:
            pending_items = sorted(set(meta_failed))
            prev_rec = self._pending_reset_macs.get(snap.mac)
            ts_val = float(prev_rec.get("ts") or time.time()) if isinstance(prev_rec, Mapping) else time.time()
            self._pending_reset_macs[snap.mac] = {
                "ts": ts_val,
                "stage": "metadata_pending",
                "target_did": restored_did,
                "pending_meta_items": pending_items,
                "meta_retries": 1,
                "gateway": gateway,
                "last_error": f"metadata_pending:{','.join(pending_items)}",
            }
            entry = {
                "ts": int(time.time()),
                "mac": snap.mac,
                "old_did": snap.old_did,
                "did": restored_did,
                "name": snap.name,
                "room": snap.room,
                "gateway": gateway,
                "flex_restored": flex_ok,
                "device_restored": True,
                "metadata_pending": pending_items,
                "ok": False,
            }
        else:
            self._pending_reset_macs.pop(snap.mac, None)
            self._clear_mac_runtime_state(snap.mac)
            if restored_did != snap.old_did:
                self._snapshots.pop(snap.mac, None)
            entry = {
                "ts": int(time.time()),
                "mac": snap.mac,
                "old_did": snap.old_did,
                "did": restored_did,
                "name": snap.name,
                "room": snap.room,
                "gateway": gateway,
                "flex_restored": flex_ok,
                "device_restored": True,
                "metadata_pending": [],
                "ok": True,
            }
        self._history.append(entry)
        await self.async_save()
        return entry
    async def _complete_restore(
        self, snap: KnownDeviceSnapshot, restored_did: str, restored_info: Any | None, gateway: str
    ) -> dict[str, Any] | None:
        async with self._mac_restore_lock(snap.mac):
            return await self._complete_restore_locked(snap, restored_did, restored_info, gateway)
    def _find_known_by_mac(
        self,
        mac: str,
        *,
        prefer_dids: Iterable[str] = (),
        old_did: str = "",
    ) -> tuple[str, Any] | None:
        norm = _util.norm_mac_colon(mac)
        if not norm:
            return None
        rt = self.runtime
        acct = getattr(rt, "account", None)
        sources: list[Iterable[Any]] = []
        if acct is not None and callable(getattr(acct, "devices", None)):
            sources.append(acct.devices() or ())
        hub_devs = getattr(getattr(rt, "hub", None), "devices", None)
        if isinstance(hub_devs, Mapping):
            sources.append(hub_devs.values())
        matches: list[tuple[str, Any]] = []
        seen_ids: set[int] = set()
        for src in sources:
            for info in src:
                if id(info) in seen_ids:
                    continue
                seen_ids.add(id(info))
                if _util.norm_mac_colon(getattr(info, "mac", "") or "") == norm:
                    matches.append((str(getattr(info, "did", "") or ""), info))
        if not matches:
            return None
        prefer_set = {str(d) for d in prefer_dids if d}
        if prefer_set:
            for did, info in matches:
                if did in prefer_set:
                    return did, info
        if old_did:
            for did, info in matches:
                if did and did != old_did:
                    return did, info
        return matches[0]
    async def async_restore_rebound_devices(
        self, *, added_dids: Iterable[str] = (), updated_keys: int = 0, updated_key_dids: Iterable[str] = ()
    ) -> list[dict[str, Any]]:
        """Restore HA/cloud state for any pending reset Mesh 1.0 device re-added via Mi Home App."""
        async with self._lock:
            return await self._async_restore_rebound_devices_locked(
                added_dids=added_dids,
                updated_keys=updated_keys,
                updated_key_dids=updated_key_dids,
            )
    async def _async_restore_rebound_devices_locked(
        self, *, added_dids: Iterable[str] = (), updated_keys: int = 0, updated_key_dids: Iterable[str] = ()
    ) -> list[dict[str, Any]]:
        _ = updated_keys  # Only per-DID evidence counts; ignore global key counters.
        added_list = list(added_dids)
        updated_list = list(updated_key_dids)
        prefer = (*added_list, *updated_list)
        await self.async_load()
        if not self._pending_reset_macs or getattr(self.runtime, "_stopped", False):
            return []
        restored: list[dict[str, Any]] = []
        for mac in list(self._pending_reset_macs):
            async with self._mac_restore_lock(mac):
                rec = self._pending_reset_macs.get(mac)
                if rec is None or (
                    isinstance(rec, Mapping) and rec.get("stage") == "metadata_pending"
                ):
                    continue
                snap = self._snapshots.get(mac)
                if snap is None:
                    continue
                hit = self._find_known_by_mac(mac, prefer_dids=prefer, old_did=snap.old_did)
                if hit is None:
                    continue
                restored_did, restored_info = hit
                if not self._has_target_join_evidence(
                    snap, restored_did, restored_info, added_list, updated_list
                ):
                    continue
                entry = await self._complete_restore_locked(snap, restored_did, restored_info, "mi_home_app")
                if entry is not None:
                    restored.append(entry)
        if restored:
            self._push_devices()
        return restored
    def _push_devices(self) -> None:
        rt = self.runtime
        if not getattr(rt, "_stopped", False) and callable(getattr(rt, "panel_push", None)):
            with contextlib.suppress(Exception):
                rt.panel_push("devices", rt.devices_payload())
    async def _ensure_spec(self, did: str) -> Any:
        hub = self.runtime.hub
        spec = hub.spec_for(did) if hasattr(hub, "spec_for") else None
        if spec is None and hasattr(hub, "ensure_spec"):
            with contextlib.suppress(Exception):
                spec = await hub.ensure_spec(did)
        return spec
