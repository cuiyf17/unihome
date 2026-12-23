from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'omni_bridge' == '__init__' else _il.import_module('.omni_bridge', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _SmartCoreOmniManagerSplitMixin2:
    __slots__ = ()

    def _unihome_did_map(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        mgr = getattr(self.rt, "manager", None)
        if mgr is None:
            return mapping
        objs = getattr(mgr, "objects", None)
        if isinstance(objs, Mapping) and objs:
            for ent in objs.values():
                eid = getattr(ent, "entity_id", None)
                did = getattr(ent, "did", None)
                if isinstance(eid, str) and eid and did:
                    mapping[eid] = str(did)
            if mapping:
                return mapping
        hub = getattr(self.rt, "hub", None)
        if hasattr(mgr, "entity_rows") and hub is not None:
            for did in list(getattr(hub, "devices", {}) or ()):
                with suppress(Exception):
                    for row in mgr.entity_rows(did):
                        eid = row.get("entity_id")
                        if isinstance(eid, str) and eid:
                            mapping[eid] = str(did)
        for eid, (did, _desc) in self._bridge_only_desc_map.items():
            mapping.setdefault(eid, did)
        return mapping
    def _push_snapshots_to_switchboard(
        self,
        sb: Any,
        snaps: list[dict[str, Any]],
        origin: str,
    ) -> None:
        if not snaps:
            return
        batch_fn = getattr(sb, "update_states_batch_py", None)
        if callable(batch_fn):
            batch_fn(snaps, origin)
            return
        one_fn = getattr(sb, "update_state_py", None)
        if callable(one_fn):
            for s in snaps:
                one_fn(s, origin)
            return
        for s in snaps:
            sb.update_state_json(_json_dumps(s, allow_nan=False, ensure_ascii=False), origin)
    def _push_snapshot_to_switchboard(self, sb: Any, snap: dict[str, Any], origin: str) -> None:
        one_fn = getattr(sb, "update_state_py", None)
        if callable(one_fn):
            one_fn(snap, origin)
            return
        sb.update_state_json(_json_dumps(snap, allow_nan=False, ensure_ascii=False), origin)
    def sync_all_to_switchboard(
        self,
        origin: str = "ha",
        *,
        snapshots: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        self._invalidate_entity_index()
        sb = self._ensure_rust_core()
        snaps = self.build_entity_snapshots() if snapshots is None else snapshots
        eng = self._state_engine
        if eng is not None and callable(getattr(eng, "sync_full_snapshots_py", None)):
            eng.sync_full_snapshots_py(snaps, self._entity_meta, origin)
            self._sync_rust_filter_topology()
            return snaps
        self._push_snapshots_to_switchboard(sb, snaps, origin)
        return snaps
    # ------------------------------------------------------------ Start / Stop

    def _ensure_listeners(self) -> None:
        if self._started or self._stopped:
            return
        self._started = True
        self._ensure_rust_core()

        ha_bus = getattr(self.hass, "bus", None)
        listen = getattr(ha_bus, "async_listen", None)
        if callable(listen):
            if self._ha_unsub is None:
                self._ha_unsub = listen("state_changed", self._on_ha_state_changed)
            if self._er_unsub is None:
                self._er_unsub = listen("entity_registry_updated", self._on_entity_registry_updated)

        rt_bus = getattr(self.rt, "bus", None)
        if rt_bus is not None and not self._bus_unsubs:
            with suppress(Exception):
                from ..core import stack_adapter as sa

                prop_topic, *_ = sa.bus_topics()
                self._bus_unsubs.append(rt_bus.subscribe(prop_topic, self._on_unihome_prop))

        if self._wakeup_fd is None and self._drain_task is None:
            sb = self._ensure_rust_core()
            fd_fn = getattr(sb, "wakeup_fd", None)
            loop = getattr(self.hass, "loop", None)
            add_reader = getattr(loop, "add_reader", None)
            if callable(fd_fn) and callable(add_reader):
                with suppress(Exception):
                    fd = fd_fn()
                    if isinstance(fd, int) and fd >= 0:
                        add_reader(fd, self._on_switchboard_wakeup)
                        self._wakeup_fd = fd
                        self._on_switchboard_wakeup()
        if self._wakeup_fd is None and self._drain_task is None:
            coro = self._drain_loop()
            create_bg = getattr(self.hass, "async_create_background_task", None)
            if callable(create_bg):
                self._drain_task = create_bg(coro, name="unihome_smartcore_omni_drain")
            else:
                self._drain_task = asyncio.create_task(coro)
    @callback
    def _on_entity_registry_updated(self, event: Any) -> None:
        if self._stopped or self._state_engine is None:
            return
        data = getattr(event, "data", None) or {}
        eid = str(data.get("entity_id") or "").strip()
        if not eid:
            return
        action = str(data.get("action") or "").strip().lower()
        if action == "remove":
            self._entity_meta.pop(eid, None)
            self._invalidate_entity_index(eid)
            with suppress(Exception):
                self._state_engine.drop_last_pushed(eid)
                self._switchboard.remove_device(eid)
            return
        old_eid = str(data.get("old_entity_id") or "").strip()
        if old_eid and old_eid != eid:
            self._entity_meta.pop(old_eid, None)
            self._invalidate_entity_index(old_eid)
            with suppress(Exception):
                self._state_engine.drop_last_pushed(old_eid)
                self._switchboard.remove_device(old_eid)
        self._populate_missing_entity_meta(eid, self.hass.states.get(eid) if getattr(self.hass, "states", None) else None)
    def ensure_active(self) -> None:
        """Reactivate listeners and switchboard after an earlier stop."""
        self._stopped = False
        self._ensure_listeners()
    def start_enabled(self) -> None:
        """Start only SmartCore modules explicitly enabled in ``entry.options['smartcore']``."""
        opts = self.smartcore_options()
        hap_en = bool((opts.get("hap") or {}).get("enabled"))
        mat_en = bool((opts.get("matter") or {}).get("enabled"))
        gem_en = bool((opts.get("gemini") or {}).get("enabled"))
        if not (hap_en or mat_en or gem_en):
            return
        self._stopped = False
        self._ensure_listeners()
        snaps = self.sync_all_to_switchboard("ha")
        if hap_en:
            self._spawn_bg(self.hap.async_ensure_started(snapshots=snaps))
        if mat_en:
            self._spawn_bg(self.matter.async_ensure_started(snapshots=snaps))
        if gem_en:
            self._spawn_bg(
                self.gemini.async_apply_module_options(
                    opts.get("gemini") or {}, enabled=True, sync_snapshots=False
                )
            )
        if not getattr(self.hass, "is_running", True) and self._ha_started_unsub is None:
            ha_bus = getattr(self.hass, "bus", None)
            listen_once = getattr(ha_bus, "async_listen_once", None)
            if callable(listen_once):
                self._ha_started_unsub = listen_once("homeassistant_started", self._on_ha_started)
    @callback
    def _on_ha_started(self, _event: Any = None) -> None:
        self._ha_started_unsub = None
        if self._stopped:
            return
        self._spawn_bg(self._async_post_ha_start_refresh())
    async def _async_post_ha_start_refresh(self) -> None:
        await self.async_refresh_snapshots()
    async def async_refresh_snapshots(self) -> list[dict[str, Any]]:
        if self._stopped:
            return []
        snaps = self.sync_all_to_switchboard("ha")
        if self._hap is not None and self._hap._running:
            await self._hap.async_refresh_devices(snapshots=snaps)
        if self._matter is not None and self._matter._running:
            await self._matter.async_refresh_devices(snapshots=snaps)
        return snaps
    def update_module_options(self, section: str, patch: Mapping[str, Any]) -> None:
        """Persist a SmartCore section into ``entry.options['smartcore']`` without triggering reload loops."""
        sc = dict(self.smartcore_options())
        sec = dict(sc.get(section) or {})
        sec.update(patch)
        sc[section] = sec
        self._internal_opt_snapshot = _json_dumps(sc, sort_keys=True, ensure_ascii=False, default=str)
        with suppress(Exception):
            update_entry_options(self.hass, self.rt.entry, smartcore=sc)
    async def async_apply_options(self) -> None:
        """Apply live ``entry.options['smartcore']`` enable/disable and config transitions."""
        opts = self.smartcore_options()
        if self._internal_opt_snapshot is not None:
            prev_sig = self._internal_opt_snapshot
            self._internal_opt_snapshot = None
            cur_sig = _json_dumps(opts, sort_keys=True, ensure_ascii=False, default=str)
            if cur_sig == prev_sig:
                return
        hap_opt = opts.get("hap") if isinstance(opts.get("hap"), Mapping) else {}
        mat_opt = opts.get("matter") if isinstance(opts.get("matter"), Mapping) else {}
        gem_opt = opts.get("gemini") if isinstance(opts.get("gemini"), Mapping) else {}
        hap_en = bool(hap_opt.get("enabled"))
        mat_en = bool(mat_opt.get("enabled"))
        gem_en = bool(gem_opt.get("enabled"))

        if not (hap_en or mat_en or gem_en):
            if self._hap is not None:
                await self._hap._async_load_store()
                self._hap._config["enabled"] = False
                await self._hap._async_save_store()
            if self._matter is not None:
                await self._matter._async_load_store()
                self._matter._config["enabled"] = False
                await self._matter._async_save_store()
            if self._gemini is not None:
                await self._gemini.async_apply_module_options({}, enabled=False)
            await self.async_stop()
            return

        self._stopped = False
        self._ensure_listeners()
        self.sync_all_to_switchboard("ha")

        if hap_en:
            hap_mgr = self.hap
            await hap_mgr._async_load_store(need_import_state=True)
            hap_patch: dict[str, Any] = {}
            if hap_opt.get("bridge_name"):
                hap_patch["bridge_name"] = str(hap_opt["bridge_name"]).strip()
            if hap_opt.get("port") is not None:
                hap_patch["port"] = int(hap_opt["port"])
            if hap_patch and isinstance(hap_mgr._config.get("active"), Mapping):
                active = dict(hap_mgr._config["active"])
                changed = any(active.get(k) != v for k, v in hap_patch.items())
                if changed:
                    active.update(hap_patch)
                    hap_mgr._config["active"] = active
                    hap_mgr._config["enabled"] = True
                    await hap_mgr._async_save_store()
                    await hap_mgr.async_start(active)
                else:
                    await hap_mgr.async_ensure_started()
            else:
                await hap_mgr.async_ensure_started()
        elif self._hap is not None:
            await self._hap._async_load_store()
            self._hap._config["enabled"] = False
            await self._hap._async_save_store()
            await self._hap.async_stop()

        if mat_en:
            mat_mgr = self.matter
            await mat_mgr._async_load_store()
            mat_overrides: dict[str, Any] = {}
            for k in ("listen_port", "node_label", "strip_global_ipv6"):
                if k in mat_opt and mat_opt[k] is not None:
                    mat_overrides[k] = mat_opt[k]
            changed = any(mat_mgr._config.get(k) != v for k, v in mat_overrides.items())
            if not mat_mgr._running or changed:
                await mat_mgr.async_start(mat_overrides or None)
        elif self._matter is not None:
            await self._matter._async_load_store()
            self._matter._config["enabled"] = False
            await self._matter._async_save_store()
            await self._matter.async_stop()

        if gem_en:
            await self.gemini.async_apply_module_options(gem_opt, enabled=True)
        elif self._gemini is not None:
            await self._gemini.async_apply_module_options({}, enabled=False)
    def _spawn_bg(self, coro: Any) -> bool:
        if self._stopped:
            coro.close()
            return False
        create_bg = getattr(self.hass, "async_create_background_task", None)
        if callable(create_bg):
            task = create_bg(coro, name="unihome_smartcore_init")
        elif callable(create_t := getattr(self.hass, "async_create_task", None)):
            task = create_t(coro)
        else:
            task = asyncio.create_task(coro)
        if isinstance(task, asyncio.Task):
            self._bg_tasks.add(task)
            task.add_done_callback(self._bg_tasks.discard)
        return True
    def smartcore_options(self) -> dict[str, Any]:
        opts = getattr(self.rt, "options", None)
        if callable(getattr(self.rt, "option", None)):
            raw = self.rt.option("smartcore")
        elif isinstance(opts, Mapping):
            raw = opts.get("smartcore")
        else:
            raw = None
        return dict(raw) if isinstance(raw, Mapping) else {}
    def _sync_legacy_self_ctx(self) -> None:
        """Flush any test-injected `self._self_ctx` entries into Rust `SelfContextTable`."""
        eng = self._state_engine
        if not self._self_ctx or eng is None:
            return
        now = time.monotonic()
        for cid, exp in list(self._self_ctx.items()):
            rem_ms = int((exp - now) * 1000.0)
            if rem_ms > 0:
                eng.register_self_context(cid, rem_ms)
        self._self_ctx.clear()
    def _gemini_exposed_allowlist(self) -> frozenset[str] | None:
        gem = self._gemini
        if gem is None:
            return None
        cfg_exp = getattr(gem, "_config", {}).get("exposed_entities")
        target = cfg_exp if cfg_exp is not None else getattr(gem, "_resolved_exposed", None)
        if target is None:
            return None
        return frozenset(str(e).strip() for e in target if str(e).strip())
    def _schedule_bridge_refresh(self) -> None:
        if self._bridge_refresh_pending or self._stopped:
            return
        self._bridge_refresh_pending = True

        async def _refresh() -> None:
            try:
                await asyncio.sleep(0)
                if self._stopped:
                    return
                if self._hap is not None and self._hap._running:
                    await self._hap.async_refresh_devices()
                if self._matter is not None and self._matter._running:
                    await self._matter.async_refresh_devices()
            finally:
                self._bridge_refresh_pending = False

        if not self._spawn_bg(_refresh()):
            self._bridge_refresh_pending = False
    def _populate_missing_entity_meta(
        self,
        eid: str,
        state_obj: Any = None,
    ) -> dict[str, Any] | None:
        """Resolve HA registry metadata once on cold start / dynamic entity creation and cache in Rust."""
        if not eid or "." not in eid:
            return None
        entry: Any = None
        with suppress(Exception):
            ent_reg = self._get_entity_registry()
            entry = get_entity_entry(ent_reg, eid)
        if self._is_entry_filtered(entry):
            self._entity_meta.pop(eid, None)
            if self._state_engine is not None:
                self._state_engine.mark_entity_filtered_out(eid)
            return None
        attrs = getattr(state_obj, "attributes", None) or {}
        area_names, dev_areas, _ = self._load_registries()
        unihome_did = self._unihome_did_map().get(eid, "")
        meta = self._meta_from_sources(
            eid,
            attrs,
            entry,
            area_names,
            dev_areas,
            unihome_did,
            bridge_only=(eid in self._bridge_only_desc_map),
        )
        self._entity_meta[eid] = meta
        if unihome_did and eid not in self._did_to_eids.get(unihome_did, ()):
            self._did_to_eids[unihome_did] = (*self._did_to_eids.get(unihome_did, ()), eid)
        if self._state_engine is not None:
            with suppress(Exception):
                self._state_engine.upsert_entity_meta(eid, meta)
        return meta
    def _apply_rust_admission_flags(self, eid: str, flags: int) -> None:
        admitted = False
        if (flags & _INGEST_ADMITTED_HAP) and self._hap is not None and getattr(self._hap, "_bridged_eids", None) is not None:
            self._hap._bridged_eids = self._hap._bridged_eids | {eid}
            admitted = True
        if (flags & _INGEST_ADMITTED_MATTER) and self._matter is not None and getattr(self._matter, "_bridged_eids", None) is not None:
            self._matter._bridged_eids = self._matter._bridged_eids | {eid}
            admitted = True
        if admitted:
            if self._tracked_eids is not None:
                self._tracked_eids = self._tracked_eids | {eid}
            self._schedule_bridge_refresh()
    def _admit_untracked_entity(
        self,
        eid: str,
        *,
        state_obj: Any = None,
        meta: Mapping[str, Any] | None = None,
        entry: Any = None,
    ) -> bool:
        """Fallback dynamic admission for complex multi-clause HAMH `include_mode=all` filters."""
        if not eid or "." not in eid:
            return False
        if entry is None:
            with suppress(Exception):
                ent_reg = self._get_entity_registry()
                entry = get_entity_entry(ent_reg, eid)
        if self._is_entry_filtered(entry):
            return False
        if meta is None:
            meta = self._entity_meta.get(eid) or self._populate_missing_entity_meta(eid, state_obj)
        if meta is None:
            return False
        domain = eid.split(".", 1)[0].lower()
        cand_snap = {
            "entity_id": eid,
            "domain": domain,
            "room": meta.get("room", ""),
            "area_id": meta.get("area_id", ""),
            "area_name": meta.get("area_name", ""),
            "labels": list(meta.get("labels") or ()),
            "platform": meta.get("platform", ""),
        }
        admitted = False
        if (
            self._hap is not None
            and getattr(self._hap, "_running", False)
            and getattr(self._hap, "_bridged_eids", None) is not None
            and self._hap.matches_entity(cand_snap)
        ):
            self._hap._bridged_eids = self._hap._bridged_eids | {eid}
            admitted = True
        if (
            self._matter is not None
            and getattr(self._matter, "_running", False)
            and getattr(self._matter, "_bridged_eids", None) is not None
            and self._matter.matches_entity(cand_snap)
        ):
            self._matter._bridged_eids = self._matter._bridged_eids | {eid}
            admitted = True
        if admitted:
            self.recompute_tracked_entities()
            self._schedule_bridge_refresh()
        return admitted
    def _handle_ha_event_slow_path(self, event: Any, flags: int) -> None:
        data = getattr(event, "data", None) or {}
        eid = str(data.get("entity_id") or "").strip()
        if not eid:
            return
        if flags & _INGEST_REMOVED:
            self._entity_meta.pop(eid, None)
            self._invalidate_entity_index(eid)
            return
        if flags & _INGEST_NEED_META:
            new_st = data.get("new_state")
            meta = self._populate_missing_entity_meta(eid, new_st)
            if meta is None or self._state_engine is None:
                return
            # Check complex Matter filter fallback when Rust Matter filter was None
            if (
                self._tracked_eids is not None
                and eid not in self._tracked_eids
                and self._matter is not None
                and getattr(self._matter, "_running", False)
                and getattr(self._matter, "_bridged_eids", None) is not None
                and _compile_matter_rust_filter(self._native, self._matter) is None
            ):
                self._admit_untracked_entity(eid, state_obj=new_st, meta=meta)
            flags = self._state_engine.ingest_ha_event(event)
        if (flags & _INGEST_PUSHED) and type(self)._push_snapshot_to_switchboard is not _ORIG_PUSH_ONE:
            self._notify_push_spy(event)
        if flags & (_INGEST_ADMITTED_HAP | _INGEST_ADMITTED_MATTER):
            self._apply_rust_admission_flags(eid, flags)
    @callback
    def _on_ha_state_changed(self, event: Any) -> None:
        """Ultra-thin C-call entrypoint: 99.99% of `state_changed` events execute 100% inside Rust."""
        eng = self._state_engine
        if self._stopped or eng is None:
            return
        if self._self_ctx:
            self._sync_legacy_self_ctx()
        flags = eng.ingest_ha_event(event)
        if flags == _INGEST_NOOP:
            return
        if flags == _INGEST_PUSHED:
            if type(self)._push_snapshot_to_switchboard is not _ORIG_PUSH_ONE:
                self._notify_push_spy(event)
            return
        self._handle_ha_event_slow_path(event, flags)
    def _notify_push_spy(self, event: Any) -> None:
        data = getattr(event, "data", None) or {}
        eid = str(data.get("entity_id") or "").strip()
        if not eid or self._switchboard is None:
            return
        raw_dev = self._switchboard.get_device_json(eid)
        if raw_dev:
            self._push_snapshot_to_switchboard(self._switchboard, _json_loads(raw_dev), "ha")
    def _resolve_eids_for_did(self, did: str) -> tuple[str, ...]:
        cached = self._did_to_eids.get(did)
        if cached is not None:
            return cached
        mgr = getattr(self.rt, "manager", None)
        if mgr is None:
            return ()
        eids: list[str] = []
        objs = getattr(mgr, "objects", None)
        if isinstance(objs, Mapping) and objs:
            for ent in objs.values():
                if getattr(ent, "did", None) == did:
                    eid = getattr(ent, "entity_id", None)
                    if isinstance(eid, str) and eid:
                        eids.append(eid)
        if not eids and hasattr(mgr, "entity_rows"):
            for row in mgr.entity_rows(did):
                eid = row.get("entity_id")
                if isinstance(eid, str) and eid:
                    eids.append(eid)
        if not eids and did in (getattr(self.rt, "bridge_only", ()) or ()):
            for eid, (b_did, _desc) in self._bridge_only_desc_map.items():
                if b_did == did:
                    eids.append(eid)
            if not eids:
                ent_reg = None
                with suppress(Exception):
                    ent_reg = self._get_entity_registry()
                for desc in (getattr(mgr, "descs", None) or {}).get(did, ()) or ():
                    if getattr(desc, "disabled", False):
                        continue
                    eid = self._bridge_only_eid(did, desc, ent_reg=ent_reg)
                    if not eid:
                        continue
                    entry = get_entity_entry(ent_reg, eid) if ent_reg is not None else None
                    if self._is_entry_filtered(entry):
                        continue
                    self._bridge_only_desc_map[eid] = (did, desc)
                    eids.append(eid)
        res = tuple(eids)
        if res:
            self._did_to_eids[did] = res
            if self._state_engine is not None:
                with suppress(Exception):
                    self._state_engine.set_did_eids(did, list(res))
        return res
    def _on_unihome_prop(self, msg: Any) -> None:
        eng = self._state_engine
        if self._stopped or eng is None:
            return
        msg_key = getattr(msg, "key", None)
        did = str(
            getattr(msg_key, "did", None)
            or getattr(msg, "did", None)
            or (msg.get("did") if isinstance(msg, Mapping) else "")
            or ""
        )
        if not did:
            return
        with suppress(Exception):
            eids = self._resolve_eids_for_did(did)
            if not eids:
                return
            items: list[tuple[str, str, str, Any]] = []
            for eid in eids:
                if self._tracked_eids is not None and eid not in self._tracked_eids:
                    if not self._admit_untracked_entity(eid):
                        continue
                bo_entry = self._bridge_only_desc_map.get(eid)
                if bo_entry is not None:
                    bo_did, bo_desc = bo_entry
                    hub = getattr(self.rt, "hub", None)
                    bo_info = hub.device(bo_did) if hub is not None and callable(getattr(hub, "device", None)) else None
                    state_str, raw_attrs = self._bridge_only_state_attrs(bo_did, bo_info, bo_desc)
                    fallback_name = ""
                else:
                    st = self.hass.states.get(eid)
                    if st is None:
                        continue
                    raw_attrs = getattr(st, "attributes", None) or {}
                    state_str = str(getattr(st, "state", "unknown") or "unknown")
                    fallback_name = str(getattr(st, "name", None) or "")
                items.append((eid, fallback_name, state_str, raw_attrs))
            if items:
                flags = eng.ingest_driver_states(did, items)
                if flags & (_INGEST_ADMITTED_HAP | _INGEST_ADMITTED_MATTER):
                    for eid, *_ in items:
                        if eng.is_entity_tracked(eid):
                            self._apply_rust_admission_flags(eid, flags)
    @callback
    def _on_switchboard_wakeup(self) -> None:
        if self._stopped or self._switchboard is None:
            return
        drain_w = getattr(self._switchboard, "drain_wakeup", None)
        if callable(drain_w):
            with suppress(Exception):
                drain_w()
        if self._drain_running:
            self._drain_pending = True
            return
        self._drain_running = True
        try:
            if not self._spawn_bg(self._drain_until_empty()):
                self._drain_running = False
        except BaseException:
            self._drain_running = False
            raise
