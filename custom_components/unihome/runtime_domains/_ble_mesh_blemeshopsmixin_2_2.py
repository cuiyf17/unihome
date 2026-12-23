from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'ble_mesh' == '__init__' else _il.import_module('.ble_mesh', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _BleMeshOpsMixinSplitMixin2:
    __slots__ = ()

    def ble_discovered_candidates(self, *, max_age_s: float = 600.0) -> list[dict[str, Any]]:
        """Return nearby unprovisioned or newly spotted BLE/Mesh candidates with predicted rooms."""
        ble = getattr(getattr(self, "stack", None), "ble", None)
        fn = getattr(ble, "unknown_candidates", None) if ble is not None else None
        if not callable(fn):
            return []
        known_by_mac = {
            norm: info
            for info in self.hub.devices.values()
            if (norm := _util.norm_mac_colon(getattr(info, "mac", "") or ""))
        }
        from unihome.transports.gateway_root.converters import catalog as xg3_catalog
        from ..core.proximity_room import predict_nearest_room_for_mac

        xg3_ready = xg3_catalog.is_loaded()
        rble = getattr(self, "router_ble", None)
        rble_ids = rble.proxy_ids() if rble is not None and callable(getattr(rble, "proxy_ids", None)) else set()
        rble_label_fn = getattr(rble, "label_for", None) if rble is not None else None
        out: list[dict[str, Any]] = []
        for raw in fn(max_age_s=max_age_s) or ():
            mac = _util.norm_mac_colon(raw.get("mac") or "")
            unprov = bool(raw.get("unprovisioned"))
            is_mesh = bool(raw.get("is_mesh"))
            known_info = known_by_mac.get(mac)
            if not mac or (known_info is not None and not unprov):
                continue
            rssi_val = raw.get("rssi_ewma", raw.get("rssi"))
            if known_info is None and not unprov and not is_mesh and rssi_val is not None:
                try:
                    if float(rssi_val) < -85.0:
                        continue
                except (TypeError, ValueError):
                    pass
            pdid = int(raw.get("pdid") or 0)
            model = str(getattr(known_info, "model", "") or "") if known_info is not None else ""
            if not model and pdid and xg3_ready:
                hit = xg3_catalog.lookup(pdid)
                if hit is not None:
                    model = str(getattr(hit[1], "model", "") or "")
            name = (str(getattr(known_info, "name", "") or "") if known_info is not None else "") or (
                self.product_name(model) if model else ""
            )
            if name == model:
                name = ""
            pred = predict_nearest_room_for_mac(self, mac, is_mesh=is_mesh)
            known_room = (_base.rt.room_of(known_info) or "") if known_info is not None else ""
            best_proxy = str(raw.get("best_proxy") or raw.get("source_node") or "")
            if best_proxy.startswith("router_ble:") or best_proxy in rble_ids:
                proxy_kind = "router_ble"
                proxy_label = (rble_label_fn(best_proxy) if callable(rble_label_fn) else "") or best_proxy
            elif best_proxy == "local":
                proxy_kind = "local"
                proxy_label = best_proxy
            else:
                proxy_kind = "esphome"
                proxy_label = best_proxy
            out.append({
                "mac": mac,
                "pdid": pdid,
                "model": model,
                "name": name,
                "is_mesh": is_mesh,
                "unprovisioned": unprov,
                "factory_reset": known_info is not None,
                "known_name": str(getattr(known_info, "name", "") or "") if known_info is not None else "",
                "known_room": known_room,
                "encrypted": bool(raw.get("encrypted")),
                "rssi": rssi_val,
                "best_proxy": best_proxy,
                "proxy_kind": proxy_kind,
                "proxy_label": proxy_label,
                "predicted_room": known_room or (pred[0] if pred is not None else ""),
                "age_s": raw.get("age_s", 0.0),
            })
        return out
    async def async_discover_and_join_ble_mesh(
        self, *, force: bool = False, include_candidates: bool = True
    ) -> dict[str, Any]:
        """Sync newly paired cloud BLE/Mesh devices, hot-add them to HA, and assign nearest rooms."""
        if getattr(self, "_stopped", False):
            return {"ok": False, "joined_count": 0, "joined_dids": [], "assigned_rooms": 0, "candidates": []}
        lock = getattr(self, "_ble_join_lock", None)
        if lock is None:
            lock = _base.rt.asyncio.Lock()
            self._ble_join_lock = lock
        async with lock:
            now = _base.rt.time.monotonic()
            last_join_ts = getattr(self, "_last_auto_ble_join_ts", None)
            if not force and last_join_ts is not None and (now - float(last_join_ts)) < 900.0:
                return {
                    "ok": True,
                    "cloud_synced": False,
                    "joined_count": 0,
                    "joined_dids": [],
                    "assigned_rooms": 0,
                    "candidates": self.ble_discovered_candidates() if include_candidates else [],
                }
            self._last_auto_ble_join_ts = now
            self.apply_ble_discovery_options()
            before_dids = set(self.hub.devices)
            sync_res: dict[str, Any] = {"ok": False, "reason": "not_logged_in", "added_dids": [], "updated_keys": 0}
            acct = getattr(self, "account", None)
            inc_fn = getattr(acct, "async_refresh_devices_incremental", None) if acct is not None else None
            if acct is not None and getattr(acct, "api", None) is not None and callable(inc_fn):
                sync_res = await inc_fn()
                synced_rooms = 0
                if sync_res.get("updated_rooms"):
                    with contextlib.suppress(Exception):
                        synced_rooms = await self.async_sync_cloud_rooms(sync_res["updated_rooms"])
                removed_count = 0
                if sync_res.get("removed_dids"):
                    with contextlib.suppress(Exception):
                        removed_count = await self.async_sync_cloud_removed_devices(sync_res["removed_dids"])
                if isinstance(sync_res, Mapping) and sync_res.get("ok"):
                    with contextlib.suppress(Exception):
                        removed_count += await self.async_reconcile_cloud_deleted_devices()
                applied = False
                with contextlib.suppress(Exception):
                    apply_fn = getattr(self, "_async_apply_account", None)
                    applied = await (
                        apply_fn(acct) if callable(apply_fn) else _base.rt.UniHomeRuntime._async_apply_account(self, acct)
                    )
                if not applied and getattr(getattr(self, "stack", None), "apply_account", None) is None:
                    self.invalidate_ble_cache()
            else:
                synced_rooms = 0
                removed_count = 0
                self.invalidate_ble_cache()
            cand_dids = (set(self.hub.devices) - before_dids) | {
                str(d) for d in (sync_res.get("added_dids") or ()) if d
            }
            if acct is not None and cand_dids and callable(getattr(self.hub, "merge_devices", None)):
                missing_infos = [
                    dinfo
                    for dinfo in (acct.devices() or ())
                    if getattr(dinfo, "did", "") in cand_dids and self.hub.device(dinfo.did) is None
                ]
                if missing_infos:
                    with contextlib.suppress(Exception):
                        self.hub.merge_devices(None, missing_infos)
            joined_dids = sorted(
                d for d in cand_dids if self.hub.device(d) is not None and d not in self.excluded
            )
            for did in joined_dids:
                with contextlib.suppress(Exception):
                    await self.async_add_device(did, force_retry=True)
            if self.option("ble_mesh_reset_self_heal", True):
                with contextlib.suppress(Exception):
                    await self.mesh_self_healer.async_restore_rebound_devices(
                        added_dids=cand_dids,
                        updated_keys=int(sync_res.get("updated_keys") or 0),
                        updated_key_dids=sync_res.get("updated_key_dids") or (),
                    )
            assigned = 0
            if (joined_dids or force) and getattr(self, "entry", None) is not None and self.option("auto_assign_ble_mesh_room", True):
                assigned = await self.async_assign_ble_mesh_room(joined_dids if joined_dids else None)
            if (joined_dids or synced_rooms or removed_count) and not getattr(self, "_stopped", False) and getattr(self, "_panel_subs", None):
                with contextlib.suppress(Exception):
                    self.panel_push("devices", self.devices_payload())
            return {
                "ok": True,
                "cloud_synced": bool(sync_res.get("ok")),
                "joined_dids": joined_dids,
                "joined_count": len(joined_dids),
                "removed_devices": removed_count,
                "updated_keys": int(sync_res.get("updated_keys") or 0),
                "assigned_rooms": assigned,
                "synced_rooms": synced_rooms,
                "candidates": self.ble_discovered_candidates() if include_candidates else [],
            }
    def schedule_ble_mesh_room_assign(self, dids: Iterable[str] | None = None, *, delay_s: float = 0.0) -> None:
        """Schedule nearest-room inference for roomless BLE/BLE Mesh devices."""
        if getattr(self, "_stopped", False) or getattr(self, "entry", None) is None or not self.option("auto_assign_ble_mesh_room", True):
            return
        if delay_s <= 0.0:
            self._spawn(self.async_assign_ble_mesh_room(dids))
            return
        handles = getattr(self, "_room_assign_handles", None)
        if handles is None:
            handles = self._room_assign_handles = {}
        try:
            loop = _base.rt.asyncio.get_running_loop()
        except RuntimeError:
            self._spawn(self.async_assign_ble_mesh_room(dids))
            return
        if dids is None:
            if "*" not in handles:
                def _fire_all() -> None:
                    handles.pop("*", None)
                    if not getattr(self, "_stopped", False):
                        self._spawn(self.async_assign_ble_mesh_room(None))

                handles["*"] = loop.call_later(delay_s, _fire_all)
            return
        for did in dids:
            if did in handles:
                continue
            def _fire(target_did: str = did) -> None:
                handles.pop(target_did, None)
                if not getattr(self, "_stopped", False):
                    self._spawn(self.async_assign_ble_mesh_room([target_did]))

            handles[did] = loop.call_later(delay_s, _fire)
