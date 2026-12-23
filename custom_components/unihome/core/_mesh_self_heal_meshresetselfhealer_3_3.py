from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mesh_self_heal' == '__init__' else _il.import_module('.mesh_self_heal', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _MeshResetSelfHealerSplitMixin3:
    __slots__ = ()

    async def _try_mesh_v1_secure_provision(
        self, snap: KnownDeviceSnapshot
    ) -> tuple[ProvisionResult | None, str]:
        net_key, nk_idx, iv_index, app_key, ak_idx, pdid = self._resolve_mesh_v1_params(snap)
        router_cfgs = self._iter_router_rpc_configs(preferred_room=snap.room)
        if len(net_key) != 16 or pdid <= 0 or not router_cfgs:
            return None, ""

        mod = sys.modules[__name__]
        pool, _ = find_mesh_pool_and_transport(self.runtime)
        ble_adapter = getattr(getattr(self.runtime, "stack", None), "ble", None)
        sessions: list[tuple[str, Any, float]] = []
        if pool is not None:
            for pkey, rssi, atype in mod.select_best_esphome_proxies(
                pool, snap.mac, did=snap.old_did, ble_adapter=ble_adapter
            )[:3]:
                sessions.append(
                    (
                        pkey,
                        mod.EspHomeGattSession(pool, pkey, snap.mac, address_type=atype),
                        8.0 if rssi <= -999 else 15.0,
                    )
                )
        if mod.BleakClient is not None:
            sessions.append(("local_bleak", mod.BleakGattSession(snap.mac), 15.0))
        if not sessions:
            return None, ""

        last_res: ProvisionResult | None = None
        errs: list[str] = []
        rpc_err_tokens = ("cloud error", "router", "ssh", "miio_client")
        rpc_cls = mod.RouterMiioCloudRpc
        prov_fn = mod.async_provision_mesh_secure
        for router_label, rcfg in router_cfgs[:2]:
            saw_rpc_err = False
            try:
                async with rpc_cls.from_router_config(rcfg) as rpc:
                    for proxy_label, sess, conn_to in sessions:
                        try:
                            res = await prov_fn(
                                session=sess,
                                cloud_rpc=rpc,
                                mac=snap.mac,
                                pdid=pdid,
                                net_key=net_key,
                                net_key_index=nk_idx,
                                iv_index=iv_index,
                                default_app_key=app_key,
                                default_app_key_index=ak_idx,
                                connect_timeout=conn_to,
                            )
                        except Exception as exc:
                            err_msg = str(exc) or exc.__class__.__name__
                            self._warn_once_per_change(
                                ("prov_exc", snap.mac, router_label, proxy_label),
                                err_msg,
                                "Mesh 1.0 secure provision failed (%s / %s -> %s): %s",
                                router_label,
                                proxy_label,
                                snap.mac,
                                err_msg,
                            )
                            errs.append(f"{proxy_label}:{err_msg}")
                            if any(tok in err_msg.lower() for tok in rpc_err_tokens):
                                saw_rpc_err = True
                            continue
                        last_res = res
                        if res.ok or res.device_confirmed:
                            return res, f"{router_label}/{proxy_label}"
                        err_msg = res.error or "mesh_v1_prov_failed"
                        self._warn_once_per_change(
                            ("prov_res", snap.mac, router_label, proxy_label),
                            err_msg,
                            "Mesh 1.0 secure provision failed (%s / %s -> %s): %s",
                            router_label,
                            proxy_label,
                            snap.mac,
                            err_msg,
                        )
                        errs.append(f"{proxy_label}:{err_msg}")
                        if any(tok in err_msg.lower() for tok in rpc_err_tokens):
                            saw_rpc_err = True
                if not saw_rpc_err:
                    break
            except Exception as exc:
                err_msg = str(exc) or exc.__class__.__name__
                self._warn_once_per_change(
                    ("router_rpc", snap.mac, router_label),
                    err_msg,
                    "Router cloud RPC %s unavailable for %s: %s",
                    router_label,
                    snap.mac,
                    err_msg,
                )
                errs.append(f"{router_label}:{err_msg}")

        if errs:
            self._set_pending_state(snap.mac, stage="mesh_v1_prov_failed", last_error=" | ".join(errs)[:240])
            self._schedule_save()
        return last_res, ""
    def _pick_live_read_prop(self, spec: Any) -> tuple[int, int]:
        services = getattr(spec, "services", None) or {}
        fallback: tuple[int, int] | None = None
        for svc in services.values():
            svc_name = str(getattr(svc, "name", "") or "").lower()
            siid = int(getattr(svc, "siid", 0) or 0)
            for p in (getattr(svc, "properties", None) or {}).values():
                if not getattr(p, "readable", True):
                    continue
                acc = getattr(p, "access", None)
                if isinstance(acc, (list, tuple, set)) and "read" not in acc:
                    continue
                pair = (int(getattr(p, "siid", siid) or siid), int(getattr(p, "piid", 0) or 0))
                if not pair[0] or not pair[1]:
                    continue
                pname = str(getattr(p, "name", "") or "").lower()
                if pname == "on" and ("switch" in svc_name or "light" in svc_name):
                    return pair
                if fallback is None:
                    fallback = pair
        return fallback or (2, 1)
    async def _probe_live_mesh_prop(self, did: str, siid: int, piid: int) -> bool:
        """Query the device directly via ``EspHomeMeshTransport.get_props`` (no cloud cache)."""
        _pool, mesh_tr = find_mesh_pool_and_transport(self.runtime)
        tr_get = getattr(mesh_tr, "get_props", None) if mesh_tr is not None else None
        if not callable(tr_get):
            return False
        from unihome.core.types import PropKey

        with contextlib.suppress(Exception):
            pvs = await tr_get([PropKey(did, siid, piid)])
            return bool(pvs and any(getattr(pv, "code", -1) == 0 for pv in pvs))
        return False
    async def _probe_direct_live_transports(self, did: str, siid: int, piid: int) -> bool:
        """Probe only non-shadow local transports (Mesh, Central Hub, LAN, Gateway Root, XiaomiHub Link RPC)."""
        if await self._probe_live_mesh_prop(did, siid, piid):
            return True
        from unihome.core.types import PropKey

        stack = getattr(self.runtime, "stack", None)
        transports = (
            getattr(stack, "transports", None)
            or getattr(getattr(stack, "router", None), "transports", None)
            or ()
        )
        direct_kinds = {"central_mips", "miio_lan", "gateway_root", "xiaomihub"}
        for tr in transports:
            raw_kind = getattr(tr, "kind", "")
            kind = str(getattr(raw_kind, "value", raw_kind) or "").strip().lower()
            if kind not in direct_kinds:
                continue
            if kind == "xiaomihub":
                link_fn = getattr(tr, "_link", None)
                if not callable(link_fn) or link_fn() is None:
                    continue
            can_reach = getattr(tr, "can_reach", None)
            if callable(can_reach):
                with contextlib.suppress(Exception):
                    if not can_reach(did):
                        continue
            tr_get = getattr(tr, "get_props", None)
            if not callable(tr_get):
                continue
            with contextlib.suppress(Exception):
                params = inspect.signature(tr_get).parameters
                if kind == "gateway_root" and "allow_active_mesh" in params:
                    pvs = await tr_get([PropKey(did, siid, piid)], allow_active_mesh=True)
                elif kind == "gateway_root":
                    bridge = getattr(tr, "bridge", None)
                    fresh_fn = getattr(bridge, "fresh", None)
                    if callable(fresh_fn) and fresh_fn((did, siid, piid)):
                        continue
                    pvs = await tr_get([PropKey(did, siid, piid)])
                else:
                    pvs = await tr_get([PropKey(did, siid, piid)])
                if pvs and any(getattr(pv, "code", -1) == 0 for pv in pvs):
                    return True
        return False
    async def _verify_quiet_pending_alive(self, mac: str, snap: KnownDeviceSnapshot) -> bool:
        """Clear a suspected pending reset when zero unprovisioned ads exist and the device answers live."""
        rec = self._pending_reset_macs.get(mac)
        if not isinstance(rec, Mapping):
            return False
        stage = str(rec.get("stage") or "detected")
        if stage not in _SUSPECTED_RESET_STAGES:
            return False
        hit = self._find_known_by_mac(mac)
        probe_did = str(rec.get("target_did") or "").strip() or (hit[0] if hit is not None else "") or snap.old_did
        probe_info = hit[1] if hit is not None else None
        if not probe_did:
            return False
        hub_devs = getattr(getattr(self.runtime, "hub", None), "devices", None)
        hub_info = hub_devs.get(probe_did) if isinstance(hub_devs, Mapping) else None
        if hub_info is not None and not is_ble_or_mesh_device(hub_info):
            self._pending_reset_macs.pop(mac, None)
            self._snapshots.pop(mac, None)
            self._clear_mac_runtime_state(mac)
            self._sync_mesh_reset_state(probe_did, False, notify=True)
            self._schedule_save()
            return True
        spec = await self._ensure_spec(probe_did)
        siid, piid = self._pick_live_read_prop(spec)
        self._sync_mesh_reset_state(probe_did, False, notify=False)
        alive = await self._probe_direct_live_transports(probe_did, siid, piid)
        if not alive:
            rec_ts = float(rec.get("ts") or 0.0)
            mono_ts = float(rec.get("mono_ts") or 0.0)
            info_obj = probe_info if probe_info is not None else hub_info
            if (
                (mono_ts <= 0.0 or (rec_ts > 0.0 and (time.time() - rec_ts) >= _QUIET_CLOUD_ONLINE_CLEAR_AGE_S))
                and getattr(info_obj, "online", None) is True
            ):
                alive = await self._verify_live_read(probe_did, spec)
        if not alive:
            self._sync_mesh_reset_state(probe_did, True, notify=False)
            return False
        self._sync_mesh_reset_state(probe_did, False, notify=True)
        if snap.old_did and snap.old_did != probe_did:
            self._sync_mesh_reset_state(snap.old_did, False, notify=True)
        self._pending_reset_macs.pop(mac, None)
        self._clear_mac_runtime_state(mac)
        self._schedule_save()
        return True
    async def _verify_live_read(self, did: str, spec: Any) -> bool:
        """Read one live property preferring direct Mesh RPC, else bypassing hub cache."""
        hub = getattr(self.runtime, "hub", None)
        dev_fn = getattr(hub, "device", None)
        hub_devs = getattr(hub, "devices", None)
        info = dev_fn(did) if callable(dev_fn) else (hub_devs.get(did) if isinstance(hub_devs, Mapping) else None)
        if info is not None and is_sleepy_or_passive_device(info, spec):
            return True
        siid, piid = self._pick_live_read_prop(spec)
        get_props = getattr(hub, "get_props", None)
        _pool, mesh_tr = find_mesh_pool_and_transport(self.runtime)
        tr_get = getattr(mesh_tr, "get_props", None) if mesh_tr is not None else None
        if not callable(get_props) and not callable(tr_get):
            return not self._require_live_read
        from unihome.core.types import PropKey

        for attempt in range(2):
            if callable(tr_get) and await self._probe_live_mesh_prop(did, siid, piid):
                return True
            if callable(get_props):
                try:
                    pvs = await get_props([PropKey(did, siid, piid)], max_age=None)
                    if pvs and any(getattr(pv, "code", -1) == 0 for pv in pvs):
                        return True
                except Exception:
                    _LOG.debug("self-heal live read failed for %s (%s.%s)", did, siid, piid, exc_info=True)
            if attempt == 0 and self._config_retry_delay_s > 0:
                await asyncio.sleep(min(self._config_retry_delay_s, 1.5))
                continue
            break
        return False
    async def _apply_cloud_meta_and_room(
        self,
        snap: KnownDeviceSnapshot,
        restored_did: str,
        restored_info: Any | None,
        *,
        orig_cloud_name: str | None = None,
        orig_subclass_id: int | None = None,
        want_items: Iterable[str] | None = None,
    ) -> tuple[list[str], set[str]]:
        acct = getattr(self.runtime, "account", None)
        if acct is None or not restored_did:
            return [], set()

        items_filter = {str(x) for x in want_items if str(x)} if want_items is not None else None
        failed: list[str] = []
        perm_skipped: set[str] = set()

        info_name = (
            orig_cloud_name
            if orig_cloud_name is not None
            else (str(getattr(restored_info, "name", "") or "") if restored_info is not None else "")
        )
        want_rename = (
            (items_filter is None or "rename" in items_filter)
            and bool(snap.name)
            and (items_filter is not None or info_name != snap.name)
        )
        want_sub = (
            (items_filter is None or "subclass" in items_filter)
            and snap.subclass_id is not None
            and (items_filter is not None or orig_subclass_id != snap.subclass_id)
        )
        restore_meta_fn = getattr(acct, "async_restore_cloud_device_metadata", None)
        if (want_rename or want_sub) and callable(restore_meta_fn):
            meta_res: Any = None
            meta_exc = False
            try:
                meta_res = await restore_meta_fn(
                    restored_did,
                    name=snap.name if want_rename else "",
                    subclass_id=snap.subclass_id if want_sub else None,
                )
            except Exception:
                meta_exc = True
                _LOG.debug("self-heal cloud metadata restore failed for %s", restored_did, exc_info=True)
            if meta_exc or not isinstance(meta_res, Mapping):
                if want_rename:
                    failed.append("rename")
                if want_sub:
                    failed.append("subclass")
            else:
                rename_ok = (
                    bool(meta_res.get("renamed"))
                    if "renamed" in meta_res
                    else bool(meta_res.get("ok"))
                )
                if "subclass_restored" in meta_res:
                    sub_ok = bool(meta_res.get("subclass_restored"))
                elif "subclass_updated" in meta_res:
                    sub_ok = bool(meta_res.get("subclass_updated"))
                else:
                    sub_ok = bool(meta_res.get("ok"))
                if want_rename and not rename_ok:
                    failed.append("rename")
                if want_sub and not sub_ok:
                    failed.append("subclass")
        elif want_rename:
            call_fn = getattr(getattr(acct, "api", None), "_call", None)
            if callable(call_fn):
                try:
                    rename_res = await _util.maybe_await(
                        call_fn("/v2/device/rename", {"did": restored_did, "newName": snap.name})
                    )
                    if isinstance(rename_res, Mapping) and rename_res.get("code", 0) != 0:
                        failed.append("rename")
                except Exception:
                    failed.append("rename")
                    _LOG.debug("self-heal legacy rename failed for %s", restored_did, exc_info=True)

        want_room = (items_filter is None or "room" in items_filter) and bool(snap.room_id or snap.room)
        if want_room:
            restore_room_fn = getattr(acct, "async_restore_cloud_device_room", None)
            record_room_fn = getattr(acct, "async_record_device_room", None)
            if callable(restore_room_fn):
                room_res: Any = None
                room_exc = False
                try:
                    room_res = await restore_room_fn(
                        restored_did,
                        home_id=snap.home_id,
                        home_name=snap.home,
                        room_id=snap.room_id,
                        room_name=snap.room,
                    )
                except Exception:
                    room_exc = True
                    _LOG.debug("self-heal cloud room restore failed for %s", restored_did, exc_info=True)
                if not room_exc and isinstance(room_res, Mapping) and room_res.get("ok"):
                    if callable(record_room_fn):
                        with contextlib.suppress(Exception):
                            await _util.maybe_await(
                                record_room_fn(
                                    restored_did,
                                    str(room_res.get("room_name") or snap.room),
                                    snap.home,
                                )
                            )
                else:
                    reason = (
                        str(room_res.get("reason") or "room_restore_failed")
                        if isinstance(room_res, Mapping)
                        else "room_restore_failed"
                    )
                    if reason in _PERMANENT_ROOM_SKIP_REASONS:
                        perm_skipped.add("room")
                    else:
                        failed.append("room")
            elif snap.room and callable(record_room_fn):
                with contextlib.suppress(Exception):
                    await _util.maybe_await(record_room_fn(restored_did, snap.room, snap.home))

        return list(dict.fromkeys(failed)), perm_skipped
    async def _retry_pending_metadata(self, *, force: bool = False) -> list[dict[str, Any]]:
        _ = force
        if not self._pending_reset_macs or getattr(self.runtime, "_stopped", False):
            return []
        acct = getattr(self.runtime, "account", None)
        if acct is None:
            return []
        retried: list[dict[str, Any]] = []
        changed = False
        for mac in list(self._pending_reset_macs):
            async with self._mac_restore_lock(mac):
                rec = self._pending_reset_macs.get(mac)
                if not isinstance(rec, Mapping) or rec.get("stage") != "metadata_pending":
                    continue
                snap = self._snapshots.get(mac)
                hit = self._find_known_by_mac(mac)
                restored_did = str(rec.get("target_did") or "").strip() or (hit[0] if hit else "")
                restored_info = hit[1] if hit else None
                items = [str(x) for x in (rec.get("pending_meta_items") or ()) if str(x)]
                retries = int(rec.get("meta_retries") or 0)
                gw_label = str(rec.get("gateway") or "mi_home_app")
                if snap is None or not restored_did or not items:
                    self._pending_reset_macs.pop(mac, None)
                    self._clear_mac_runtime_state(mac)
                    changed = True
                    continue
                if retries >= _MAX_META_RETRIES:
                    self._pending_reset_macs.pop(mac, None)
                    self._clear_mac_runtime_state(mac)
                    if restored_did != snap.old_did:
                        self._snapshots.pop(mac, None)
                    self._history.append({
                        "ts": int(time.time()),
                        "mac": snap.mac,
                        "old_did": snap.old_did,
                        "did": restored_did,
                        "name": snap.name,
                        "room": snap.room,
                        "gateway": gw_label,
                        "flex_restored": True,
                        "device_restored": True,
                        "metadata_pending": items,
                        "metadata_exhausted": True,
                        "retries": retries,
                        "ok": False,
                    })
                    changed = True
                    continue
                failed_retryable, _perm = await self._apply_cloud_meta_and_room(
                    snap, restored_did, restored_info, want_items=items
                )
                if not failed_retryable:
                    self._pending_reset_macs.pop(mac, None)
                    self._clear_mac_runtime_state(mac)
                    if restored_did != snap.old_did:
                        self._snapshots.pop(mac, None)
                    entry = {
                        "ts": int(time.time()),
                        "mac": snap.mac,
                        "old_did": snap.old_did,
                        "did": restored_did,
                        "name": snap.name,
                        "room": snap.room,
                        "gateway": gw_label,
                        "flex_restored": True,
                        "device_restored": True,
                        "metadata_retried": True,
                        "metadata_pending": [],
                        "ok": True,
                    }
                    self._history.append(entry)
                    retried.append(entry)
                    changed = True
                else:
                    next_retries = retries + 1
                    pending_items = sorted(set(failed_retryable))
                    if next_retries >= _MAX_META_RETRIES:
                        self._pending_reset_macs.pop(mac, None)
                        self._clear_mac_runtime_state(mac)
                        if restored_did != snap.old_did:
                            self._snapshots.pop(mac, None)
                        self._history.append({
                            "ts": int(time.time()),
                            "mac": snap.mac,
                            "old_did": snap.old_did,
                            "did": restored_did,
                            "name": snap.name,
                            "room": snap.room,
                            "gateway": gw_label,
                            "flex_restored": True,
                            "device_restored": True,
                            "metadata_pending": pending_items,
                            "metadata_exhausted": True,
                            "retries": next_retries,
                            "ok": False,
                        })
                    else:
                        self._pending_reset_macs[mac] = {
                            "ts": float(rec.get("ts") or time.time()),
                            "stage": "metadata_pending",
                            "target_did": restored_did,
                            "pending_meta_items": pending_items,
                            "meta_retries": next_retries,
                            "gateway": gw_label,
                            "last_error": f"metadata_pending:{','.join(pending_items)}",
                        }
                    changed = True
        if changed:
            self._schedule_save()
        if retried:
            self._push_devices()
        return retried
    async def _verify_registered_pending(
        self,
        mac: str,
        snap: KnownDeviceSnapshot,
        *,
        discovered_reset: bool,
    ) -> dict[str, Any] | None:
        if discovered_reset:
            return None
        rec = self._pending_reset_macs.get(mac)
        if not isinstance(rec, Mapping) or rec.get("stage") in ("metadata_pending", "rebound"):
            return None
        target_did = str(rec.get("target_did") or "").strip()
        hit = self._find_known_by_mac(mac)
        probe_did = target_did or (hit[0] if hit is not None else "") or snap.old_did
        probe_info = hit[1] if hit is not None else None
        if not probe_did:
            return None
        spec = await self._ensure_spec(probe_did)
        self._sync_mesh_reset_state(probe_did, False, notify=False)
        if not await self._verify_live_read(probe_did, spec):
            self._sync_mesh_reset_state(probe_did, True, notify=False)
            return None
        stage = str(rec.get("stage") or "detected")
        if stage in ("device_confirmed_cloud_pending", "bind_unconfirmed", "live_read_failed", "ha_pending"):
            entry = await self._complete_restore(
                snap, probe_did, probe_info, str(rec.get("gateway") or "mi_home_app")
            )
            if entry is not None:
                return entry
        self._sync_mesh_reset_state(probe_did, False, notify=True)
        if snap.old_did and snap.old_did != probe_did:
            self._sync_mesh_reset_state(snap.old_did, False, notify=True)
        self._pending_reset_macs.pop(mac, None)
        self._schedule_save()
        return None
