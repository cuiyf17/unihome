from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mesh_self_heal' == '__init__' else _il.import_module('.mesh_self_heal', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _MeshResetSelfHealerSplitMixin4:
    __slots__ = ()

    async def _restore_runtime_and_ha(
        self,
        snap: KnownDeviceSnapshot,
        restored_did: str,
        restored_info: Any | None,
    ) -> bool:
        rt = self.runtime
        acct = getattr(rt, "account", None)

        if acct is not None:
            apply_acc = getattr(rt.stack, "apply_account", None)
            if callable(apply_acc):
                cloud_fn = getattr(acct, "cloud", None)
                session = cloud_fn() if callable(cloud_fn) else None
                with contextlib.suppress(Exception):
                    n_params = len(inspect.signature(apply_acc).parameters)
                    if n_params >= 2:
                        await _util.maybe_await(apply_acc(None, session))
                    elif n_params == 1:
                        await _util.maybe_await(apply_acc(None))
                    else:
                        await _util.maybe_await(apply_acc())
            elif callable(getattr(rt, "invalidate_ble_cache", None)):
                rt.invalidate_ble_cache()

        ble = getattr(getattr(rt, "stack", None), "ble", None)
        unknown_seen = getattr(ble, "_unknown_seen", None)
        if isinstance(unknown_seen, dict):
            unknown_seen.pop(snap.mac, None)
            unknown_seen.pop(snap.mac.upper(), None)

        orig_cloud_name = str(getattr(restored_info, "name", "") or "") if restored_info is not None else ""
        restored_extra = getattr(restored_info, "extra", None) if restored_info is not None else None
        orig_subclass_id = (
            _coerce_subclass_id(restored_extra.get("subclass_id"))
            if isinstance(restored_extra, Mapping)
            else None
        )
        if restored_info is not None and callable(getattr(rt.hub, "merge_devices", None)):
            if snap.name:
                restored_info.name = snap.name
            extra = getattr(restored_info, "extra", None)
            if isinstance(extra, dict) and snap.room:
                extra["room"] = snap.room
            if isinstance(extra, dict) and snap.home:
                extra.setdefault("home", snap.home)
            if isinstance(extra, dict) and snap.subclass_id is not None:
                extra["subclass_id"] = snap.subclass_id
            with contextlib.suppress(Exception):
                rt.hub.merge_devices(None, [restored_info])

        hub_info = rt.hub.device(restored_did) if hasattr(rt.hub, "device") else None
        if hub_info is not None:
            if snap.name:
                hub_info.name = snap.name
            if isinstance(getattr(hub_info, "extra", None), dict):
                if snap.room:
                    hub_info.extra["room"] = snap.room
                if snap.subclass_id is not None:
                    hub_info.extra["subclass_id"] = snap.subclass_id

        failed_retryable, _perm_skipped = await self._apply_cloud_meta_and_room(
            snap, restored_did, restored_info, orig_cloud_name=orig_cloud_name, orig_subclass_id=orig_subclass_id
        )
        self._last_meta_failures[snap.mac] = failed_retryable

        excluded = getattr(rt, "excluded", set())
        if restored_did not in excluded and callable(getattr(rt, "async_add_device", None)):
            with contextlib.suppress(Exception):
                await rt.async_add_device(restored_did, force_retry=True)

        spec = await self._ensure_spec(restored_did)

        async def _fail(stage: str, err: str) -> bool:
            self._set_pending_state(snap.mac, stage=stage, target_did=restored_did, last_error=err)
            await self.async_save()
            return False

        self._set_pending_state(snap.mac, stage="verifying_live_read", target_did=restored_did)
        if restored_did == snap.old_did:
            self._sync_mesh_reset_state(restored_did, False, notify=False)
        if not await self._verify_live_read(restored_did, spec):
            if restored_did == snap.old_did:
                self._sync_mesh_reset_state(restored_did, True, notify=False)
            return await _fail("live_read_failed", "live_read_failed")
        self._set_pending_state(snap.mac, stage="live_verified", target_did=restored_did)
        if hub_info is not None and getattr(hub_info, "online", None) is False:
            hub_info.online = True
        self._sync_mesh_reset_state(restored_did, False, notify=True)

        hass = getattr(rt, "hass", None)
        if hass is not None:
            dev_reg, area_reg, ent_reg, er = _ha_registries(hass)

            if dev_reg is not None and ent_reg is not None and er is not None:
                lookup_ha_dev = getattr(rt, "_lookup_ha_device", None)
                new_dev = lookup_ha_dev(dev_reg, restored_did) if callable(lookup_ha_dev) else None
                old_dev = lookup_ha_dev(dev_reg, snap.old_did) if (restored_did != snap.old_did and callable(lookup_ha_dev)) else None
                if new_dev is None and (snap.entity_map or old_dev is not None):
                    return await _fail("ha_pending", "new_device_missing")
                if new_dev is not None:
                    area_id = getattr(area_reg.async_get_or_create(snap.room), "id", None) if (snap.room and area_reg is not None) else None
                    kw: dict[str, Any] = {}
                    if snap.name and not getattr(new_dev, "name_by_user", None) and (snap.had_user_name or getattr(new_dev, "name", None) != snap.name):
                        kw["name_by_user"] = snap.name
                    if area_id is not None and getattr(new_dev, "area_id", None) != area_id:
                        kw["area_id"] = area_id
                    if kw:
                        with contextlib.suppress(Exception):
                            dev_reg.async_update_device(new_dev.id, **kw)

                    new_entries = list(er.async_entries_for_device(ent_reg, new_dev.id, include_disabled_entities=True))
                    get_state = getattr(getattr(hass, "states", None), "get", None)
                    check_eids: list[str] = []
                    if restored_did != snap.old_did and snap.entity_map:
                        matches = [
                            (ne, snap.entity_map[(str(ne.domain), self._entity_suffix(ne, restored_did))])
                            for ne in new_entries
                            if (str(ne.domain), self._entity_suffix(ne, restored_did)) in snap.entity_map
                        ]
                        if not matches:
                            return await _fail("ha_pending", "entities_not_ready")
                        for ne, want_eid in matches:
                            if ne.entity_id != want_eid:
                                existing = ent_reg.async_get(want_eid)
                                if existing is not None:
                                    if old_dev is not None and getattr(existing, "device_id", None) == old_dev.id:
                                        ent_reg.async_remove(existing.entity_id)
                                    elif getattr(existing, "device_id", None) != new_dev.id:
                                        return await _fail("ha_pending", "entity_id_conflict")
                                ent_reg.async_update_entity(ne.entity_id, new_entity_id=want_eid)
                            mapped = ent_reg.async_get(want_eid)
                            if mapped is None or getattr(mapped, "device_id", None) != new_dev.id:
                                return await _fail("ha_pending", "entity_remap_failed")
                            check_eids.append(want_eid)
                    elif snap.entity_map and new_entries:
                        check_eids = list(snap.entity_map.values())
                    if callable(get_state):
                        for want_eid in check_eids:
                            st_obj = get_state(want_eid)
                            if st_obj is not None and str(getattr(st_obj, "state", "")).lower() == "unavailable":
                                return await _fail("ha_pending", "entity_unavailable")

                if old_dev is not None:
                    same_ha_dev = new_dev is not None and old_dev.id == new_dev.id
                    old_uid_prefixes = _did_prefixes(snap.old_did)
                    with contextlib.suppress(Exception):
                        for oe in list(er.async_entries_for_device(ent_reg, old_dev.id, include_disabled_entities=True)):
                            uid = str(getattr(oe, "unique_id", "") or "")
                            if not same_ha_dev or uid == snap.old_did or uid.startswith(old_uid_prefixes):
                                ent_reg.async_remove(oe.entity_id)
                        if not same_ha_dev:
                            dev_reg.async_remove_device(old_dev.id)

        if restored_did != snap.old_did:
            hub_devs = getattr(rt.hub, "devices", None)
            if isinstance(hub_devs, dict):
                hub_devs.pop(snap.old_did, None)
        return True
    async def _restore_switch_settings(
        self, snap: KnownDeviceSnapshot, restored_did: str
    ) -> bool:
        from ..runtime import find_switch_flex_prop

        rt = self.runtime
        flex_applied = getattr(rt, "_flex_applied", None)
        if isinstance(flex_applied, set):
            flex_applied.discard(snap.old_did)
            flex_applied.discard(restored_did)

        spec = await self._ensure_spec(restored_did)

        flex_ok = False
        want_flex = snap.had_flex_on or (
            bool(rt.option("auto_enable_switch_flex_mode", False))
            if callable(getattr(rt, "option", None))
            else False
        )
        flex_hit = find_switch_flex_prop(spec, snap.model) if want_flex else None
        if flex_hit is not None and callable(getattr(rt, "async_set", None)):
            siid, piid, target_val = flex_hit
            for attempt in range(2):
                try:
                    await rt.async_set(restored_did, {(siid, piid): target_val})
                    if isinstance(flex_applied, set):
                        flex_applied.add(restored_did)
                    flex_ok = True
                    break
                except Exception:
                    if attempt == 0 and self._config_retry_delay_s > 0:
                        await asyncio.sleep(self._config_retry_delay_s)
                        continue
                    _LOG.debug("self-heal flex restore failed for %s", restored_did, exc_info=True)

        if snap.power_on_prop is not None and callable(getattr(rt, "async_set", None)):
            p_siid, p_piid, p_val = snap.power_on_prop
            with contextlib.suppress(Exception):
                await rt.async_set(restored_did, {(p_siid, p_piid): p_val})

        return flex_ok
    async def _scan_with_retry(self, norm_target: str) -> dict[str, list[GatewayScanHit]]:
        hits_by_mac = await self.async_scan_gateways()
        if norm_target and norm_target not in hits_by_mac and self.is_known_mac(norm_target):
            for _ in range(2):
                if self._rescan_delay_s > 0:
                    await asyncio.sleep(self._rescan_delay_s)
                hits_by_mac = await self.async_scan_gateways()
                if norm_target in hits_by_mac:
                    break
        return hits_by_mac
    async def _sync_and_restore_pending_rebounds(self, *, force: bool) -> list[dict[str, Any]]:
        if not self._pending_reset_macs or getattr(self.runtime, "_stopped", False):
            return []
        now = time.monotonic()
        if not force and (now - self._last_pending_sync_ts) < 20.0:
            return []
        self._last_pending_sync_ts = now
        rt = self.runtime
        acct = getattr(rt, "account", None)
        inc_fn = getattr(acct, "async_refresh_devices_incremental", None) if acct is not None else None
        if acct is None or getattr(acct, "api", None) is None or not callable(inc_fn):
            return []
        try:
            pending_dids: list[str] = []
            for mac, rec in self._pending_reset_macs.items():
                if isinstance(rec, Mapping):
                    for candidate_did in (rec.get("old_did"), rec.get("target_did")):
                        cdid = str(candidate_did or "").strip()
                        if cdid:
                            pending_dids.append(cdid)
                snap = self._snapshots.get(mac)
                if snap is not None and snap.old_did:
                    pending_dids.append(snap.old_did)
            sync_res = await _call_incremental_refresh(inc_fn, pending_dids)
        except Exception:
            _LOG.debug("pending reset cloud sync failed", exc_info=True)
            return []
        if not isinstance(sync_res, Mapping):
            sync_res = {}
        added = sync_res.get("added_dids") or ()
        updated_key_dids = sync_res.get("updated_key_dids") or ()
        if (added or updated_key_dids) and callable(apply_fn := getattr(rt, "_async_apply_account", None)):
            with contextlib.suppress(Exception):
                await apply_fn(acct)
        excluded = getattr(rt, "excluded", set())
        add_fn = getattr(rt, "async_add_device", None)
        if callable(add_fn):
            for did in added:
                if did and did not in excluded:
                    with contextlib.suppress(Exception):
                        await add_fn(str(did), force_retry=True)
        return await self._async_restore_rebound_devices_locked(
            added_dids=added,
            updated_key_dids=updated_key_dids,
        )
    async def async_check_and_heal(
        self, *, target_mac: str = "", force: bool = False
    ) -> dict[str, Any]:
        """Scan LAN gateways for reset known BLE Mesh devices, re-bind, and restore state."""
        rt = self.runtime
        if getattr(rt, "_stopped", False):
            return {"ok": False, "healed_count": 0, "healed": []}
        acct = getattr(rt, "account", None)
        if acct is None or getattr(acct, "api", None) is None:
            return {"ok": False, "reason": "not_logged_in", "healed_count": 0, "healed": []}

        norm_target = _util.norm_mac_colon(target_mac) if target_mac else ""
        async with self._lock:
            await self.async_load()
            discovered_reset_macs: set[str] = set()
            cands_fn = getattr(rt, "ble_discovered_candidates", None)
            if callable(cands_fn):
                with contextlib.suppress(Exception):
                    for cand in cands_fn() or ():
                        if isinstance(cand, Mapping) and cand.get("factory_reset") and cand.get("mac"):
                            cmac = _util.norm_mac_colon(str(cand["mac"]))
                            if cmac:
                                discovered_reset_macs.add(cmac)
                                cand_ts = cand.get("last_seen")
                                if isinstance(cand_ts, (int, float)) and not isinstance(cand_ts, bool):
                                    prev_ts = self._last_beacon_ts.get(cmac, -1.0)
                                    if float(cand_ts) > prev_ts:
                                        self._last_beacon_ts[cmac] = float(cand_ts)
                                        self._prune_beacon_ts(float(cand_ts))
                                        if prev_ts >= 0.0:
                                            self._mac_gatt_attempts.pop(cmac, None)
                                if cmac not in self._pending_reset_macs or cmac not in self._snapshots:
                                    self.note_reset_detected(cmac)
            if norm_target and not self._has_fresh_registered_evidence(norm_target):
                if norm_target not in self._pending_reset_macs or norm_target not in self._snapshots:
                    self.note_reset_detected(norm_target)
            now = time.monotonic()
            has_active_pending = any(
                not (isinstance(rec, Mapping) and rec.get("stage") == "metadata_pending")
                for rec in self._pending_reset_macs.values()
            )
            should_scan = bool(
                force
                or norm_target
                or has_active_pending
                or discovered_reset_macs
                or self._has_recent_offline_mesh_switch(now)
            )
            hits_by_mac = await self._scan_with_retry(norm_target) if should_scan else {}
            snaps = self.refresh_known_snapshots()
            meta_retried = await self._retry_pending_metadata(force=force)
            if not snaps:
                rebound_healed = await self._sync_and_restore_pending_rebounds(force=force)
                combined_healed = [*meta_retried, *rebound_healed]
                rebound_macs = {h["mac"] for h in combined_healed}
                return {
                    "ok": True,
                    "scanned_unprovisioned": len(hits_by_mac),
                    "healed_count": len(combined_healed),
                    "healed": combined_healed,
                    "pending_manual": self._pending_manual_rows(exclude_macs=rebound_macs),
                    "history": self.history_list(),
                }

            now = time.monotonic()
            if self._mac_cooldown:
                for expired_mac in [
                    m for m in list(self._mac_cooldown) if not self._is_mac_on_cooldown(m, now)
                ]:
                    self._mac_cooldown.pop(expired_mac, None)
            healed: list[dict[str, Any]] = list(meta_retried)
            healed_macs: set[str] = {str(h["mac"]) for h in healed if h.get("mac")}
            gw_attempted_macs: set[str] = set()
            registered_verify_macs: set[str] = set()
            for mac, hits in hits_by_mac.items():
                if norm_target and mac != norm_target:
                    continue
                pending_rec = self._pending_reset_macs.get(mac)
                if isinstance(pending_rec, Mapping) and pending_rec.get("stage") == "metadata_pending":
                    continue
                snap = snaps.get(mac)
                if snap is None:
                    continue
                if self._has_fresh_registered_evidence(mac):
                    registered_verify_macs.add(mac)
                    continue
                cur_now = time.monotonic()
                if not force and self._is_mac_on_cooldown(mac, cur_now):
                    continue
                gw_attempted_macs.add(mac)
                chosen = await self._provision_via_best_gateway(hits)
                if chosen is None:
                    continue
                self._record_mac_attempt(mac, time.monotonic())
                restored_did, restored_info = await self._refresh_and_find_did(snap)
                if not restored_did or restored_info is None:
                    self._set_pending_state(mac, stage="bind_unconfirmed", last_error="cloud_rejoin_unconfirmed")
                    self._schedule_save()
                    continue
                entry = await self._complete_restore(snap, restored_did, restored_info, chosen.gw_name)
                if entry is None:
                    continue
                healed.append(entry)
                healed_macs.add(mac)
                _LOG.info(
                    "Self-healed reset BLE Mesh device %s (%s -> %s) via %s (room=%s, flex=%s)",
                    snap.name,
                    snap.old_did,
                    restored_did,
                    chosen.gw_name,
                    snap.room,
                    entry["flex_restored"],
                )

            v1_candidates: list[str]
            if norm_target:
                v1_candidates = [norm_target] if (norm_target in snaps and norm_target not in healed_macs) else []
            else:
                v1_candidates = [
                    m
                    for m in snaps
                    if m not in healed_macs and (m in self._pending_reset_macs or m in discovered_reset_macs)
                ]
            for mac in v1_candidates:
                pending_rec = self._pending_reset_macs.get(mac)
                if isinstance(pending_rec, Mapping) and pending_rec.get("stage") == "metadata_pending":
                    continue
                snap = snaps.get(mac)
                if snap is None:
                    continue
                if self._has_fresh_registered_evidence(mac):
                    self._warn_once_per_change(
                        ("fresh_reg_block", mac),
                        snap.name,
                        "Blocking Mesh 1.0 re-provision for %s (%s): fresh registered=1 / 0x1828 evidence present; verifying cloud & live state",
                        snap.name,
                        mac,
                    )
                    registered_verify_macs.add(mac)
                    continue
                cur_now = time.monotonic()
                if not force and self._is_mac_on_cooldown(mac, cur_now):
                    continue
                if not force and self._mac_gatt_attempts.get(mac, 0) >= _MAX_GATT_RETRIES:
                    continue
                self._record_mac_attempt(mac, cur_now)
                self._mac_gatt_attempts[mac] = self._mac_gatt_attempts.get(mac, 0) + 1
                res, gw_label = await self._try_mesh_v1_secure_provision(snap)
                if res is None or not (res.ok or res.device_confirmed):
                    continue
                if res.device_confirmed and not res.cloud_done_confirmed:
                    self._set_pending_state(
                        mac,
                        stage="device_confirmed_cloud_pending",
                        target_did=res.did,
                        last_error=res.error[:120],
                    )
                    await self.async_save()
                restored_did, restored_info = await self._refresh_and_find_did(
                    snap, extra_dids=(res.did, snap.old_did)
                )
                if not restored_did or restored_info is None:
                    self._set_pending_state(
                        mac,
                        stage="device_confirmed_cloud_pending"
                        if (res.device_confirmed and not res.cloud_done_confirmed)
                        else "bind_unconfirmed",
                        target_did=res.did,
                        last_error="cloud_rejoin_unconfirmed",
                    )
                    self._schedule_save()
                    continue
                entry = await self._complete_restore(snap, restored_did, restored_info, gw_label)
                if entry is None:
                    continue
                healed.append(entry)
                healed_macs.add(mac)
                _LOG.info(
                    "Self-healed reset Mesh 1.0 device %s (%s -> %s) via %s (room=%s, flex=%s)",
                    snap.name,
                    snap.old_did,
                    restored_did,
                    gw_label,
                    snap.room,
                    entry["flex_restored"],
                )
            for mac in gw_attempted_macs:
                if mac not in healed_macs and mac not in self._mac_cooldown:
                    self._record_mac_attempt(mac, time.monotonic())

            if self._pending_reset_macs:
                for entry in await self._sync_and_restore_pending_rebounds(
                    force=force or bool(registered_verify_macs)
                ):
                    if entry.get("mac") not in healed_macs:
                        healed.append(entry)
                        healed_macs.add(str(entry["mac"]))
            cleared_false_positive = False
            for mac in sorted(registered_verify_macs):
                if mac in healed_macs or mac not in self._pending_reset_macs:
                    continue
                snap = snaps.get(mac)
                if snap is None:
                    continue
                was_in_pending = mac in self._pending_reset_macs
                entry = await self._verify_registered_pending(
                    mac, snap, discovered_reset=mac in discovered_reset_macs
                )
                if entry is not None and entry.get("mac") not in healed_macs:
                    healed.append(entry)
                    healed_macs.add(str(entry["mac"]))
                elif was_in_pending and mac not in self._pending_reset_macs:
                    cleared_false_positive = True
            for mac in list(self._pending_reset_macs):
                if (
                    mac in healed_macs
                    or mac in registered_verify_macs
                    or mac in hits_by_mac
                    or mac in discovered_reset_macs
                ):
                    continue
                snap = snaps.get(mac) or self._snapshots.get(mac)
                if snap is None:
                    continue
                if await self._verify_quiet_pending_alive(mac, snap):
                    cleared_false_positive = True
            if healed or cleared_false_positive:
                self._push_devices()
            return {
                "ok": True,
                "scanned_unprovisioned": len(hits_by_mac),
                "healed_count": len(healed),
                "healed": healed,
                "pending_manual": self._pending_manual_rows(exclude_macs=healed_macs),
                "history": self.history_list(),
            }
