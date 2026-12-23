from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'light_groups' == '__init__' else _il.import_module('.light_groups', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _UniHomeLightGroupEntitySplitMixin1:
    __slots__ = ()

    @property
    def unique_id(self) -> str:
        return f"unihome_lg_{self.group_id}"
    @property
    def device_info(self) -> DeviceInfo:
        room = str(self._cfg.get("room") or "").strip()
        kw: dict[str, Any] = {
            "identifiers": {(DOMAIN, f"group.uh_{self.group_id}")},
            "name": str(self._cfg.get("name") or self.group_id),
            "manufacturer": "UniHome",
            "model": "unihome.light.group",
        }
        if room:
            kw["suggested_area"] = room
        return DeviceInfo(**kw)
    def _reset_sync_cycle(self) -> None:
        self._sync_retries = 0
        self._sync_cooldown_until = 0.0
        self._sync_sending = False
        self._sync_target_on = None
        self._sync_target_until = 0.0
        self._pending_sync_eids.clear()
        self._sync_reschedule = False
        self._split_since = 0.0
        self._first_edge_eid = None
        self._own_sync_ctx_ids.clear()
        self._group_cmd_count = 0
        self._group_cmd_inflight = False
    def update_group_config(self, cfg: Mapping[str, Any]) -> None:
        old_eids = list(self._entity_ids)
        self._cfg = dict(cfg)
        self._entity_ids = list(cfg.get("entities") or ())
        self._member_dids = list(cfg.get("member_dids") or ())
        self._all_mode = bool(cfg.get("all_mode", False))
        self._sync_on_off = bool(cfg.get("sync_on_off", False))
        self._hide_members = bool(cfg.get("hide_members", False))
        self._disabled = False
        self._cancel_coalesce()
        self._cancel_sync_work()
        self._reset_sync_cycle()
        self._target_on = None
        self._group_cmd_until = 0.0
        self._last_member_edge_on = None
        self._consensus_on = None
        self._member_did_map = self._resolve_member_did_map(cfg)
        rebound_eids = self._members.sync_members(
            self._entity_ids,
            self._member_dids,
            member_did_map=self._member_did_map,
            hide_members=self._hide_members,
            sync_on_off=self._sync_on_off,
            room=str(cfg.get("room") or ""),
        )
        if rebound_eids:
            self._pending_sync_eids.difference_update(rebound_eids)
        self._cached_mstates = None
        self._cached_raw_states = None
        if rebound_eids and getattr(self, "hass", None) is not None:
            self._observe_member_states(self._member_states())
        else:
            self._sync_legacy_cap_views()
        if old_eids != self._entity_ids:
            self._flex_skew_s = 0.0
            self._flex_clean_syncs = 0
        self._last_written_edge = None
        self._refresh_consensus()
        if old_eids != self._entity_ids and getattr(self, "hass", None) is not None:
            self._resubscribe()
        if getattr(self, "hass", None) is not None:
            self._safe_write_ha_state()
    def mark_disabled(self) -> None:
        self._disabled = True
        self._unsub()
    def _cancel_coalesce(self) -> None:
        handle, self._coalesce_handle = self._coalesce_handle, None
        if handle is not None:
            with contextlib.suppress(Exception):
                handle.cancel()
    def _cancel_sync_timer(self) -> None:
        handle, self._sync_handle = self._sync_handle, None
        if handle is not None:
            with contextlib.suppress(Exception):
                handle.cancel()
    def _cancel_sync_work(self) -> None:
        self._cancel_sync_timer()
        task, self._sync_task = self._sync_task, None
        if task is not None and not task.done():
            task.cancel()
    def _unsub(self) -> None:
        self._cancel_coalesce()
        self._cancel_sync_work()
        self._reset_sync_cycle()
        self._cached_mstates = None
        self._cached_raw_states = None
        self._last_written_edge = None
        unsub, self._unsub_track = self._unsub_track, None
        if callable(unsub):
            with contextlib.suppress(Exception):
                unsub()
    def _resubscribe(self) -> None:
        self._unsub()
        hass = getattr(self, "hass", None)
        if hass is None or not self._entity_ids or self._disabled:
            return
        with contextlib.suppress(Exception):
            from homeassistant.helpers.event import async_track_state_change_event

            self._unsub_track = async_track_state_change_event(hass, self._entity_ids, self._on_member_event)
            return
        bus = getattr(hass, "bus", None)
        listen = getattr(bus, "async_listen", None) if bus is not None else None
        if callable(listen):
            wanted = set(self._entity_ids)

            @callback
            def _on_bus_state(ev: Any) -> None:
                eid = (getattr(ev, "data", None) or {}).get("entity_id")
                if eid in wanted:
                    self._on_member_event(ev)

            self._unsub_track = listen("state_changed", _on_bus_state)
    def _safe_write_ha_state(self) -> None:
        if getattr(self, "hass", None) is None:
            return
        if not hasattr(LightEntity, "_async_write_ha_state"):
            # Custom stub Entity.async_write_ha_state does not invoke _async_write_ha_state:
            # populate the single-write snapshot cache around async_write_ha_state().
            self._cancel_coalesce()
            raw_states, m_states = self._snapshot_member_states()
            self._cached_raw_states = raw_states
            self._cached_mstates = m_states
            self._observed_in_write = False
            try:
                self._last_written_edge = (self.is_on, self.available)
                self.async_write_ha_state()
            finally:
                self._cached_raw_states = None
                self._cached_mstates = None
                self._cached_agg = None
                self._observed_in_write = False
            return
        self.async_write_ha_state()
    def _snapshot_member_states(self) -> tuple[list[Any], list[tuple[str, Any]]]:
        hass = getattr(self, "hass", None)
        states = getattr(hass, "states", None) if hass is not None else None
        raw_states: list[Any] = []
        m_states: list[tuple[str, Any]] = []
        if states is not None:
            for eid in self._entity_ids:
                st = states.get(eid)
                raw_states.append(st)
                if st is not None:
                    m_states.append((eid, st))
        return raw_states, m_states
    @callback
    def _flush_coalesced_state(self) -> None:
        self._coalesce_handle = None
        if not self._disabled and getattr(self, "hass", None) is not None:
            self._safe_write_ha_state()
    def _fast_edge_pair(self) -> tuple[bool | None, bool]:
        if not self._entity_ids:
            return (None, False if self._disabled else False)
        hass = getattr(self, "hass", None)
        states = getattr(hass, "states", None) if hass is not None else None
        if states is None:
            return (None, False)
        raw_states = [states.get(eid) for eid in self._entity_ids]
        avail = (
            False
            if self._disabled
            else any(st is not None and str(getattr(st, "state", "")) != STATE_UNAVAILABLE for st in raw_states)
        )
        mode = all if self._all_mode else any
        valid = mode(
            st is not None
            and str(getattr(st, "state", "")).lower() not in (STATE_UNAVAILABLE, STATE_UNKNOWN, "")
            for st in raw_states
        )
        if not valid:
            return (None, avail)
        is_on_val = mode(
            st is not None and str(getattr(st, "state", "")).lower() == "on"
            for st in raw_states
        )
        return (is_on_val, avail)
    def _avail_on_off_members(self) -> tuple[list[str], list[str]]:
        hass = getattr(self, "hass", None)
        states = getattr(hass, "states", None) if hass is not None else None
        if states is None or not self._entity_ids:
            return [], []
        on_eids: list[str] = []
        off_eids: list[str] = []
        for eid in self._entity_ids:
            st = states.get(eid)
            if st is None:
                continue
            val = str(getattr(st, "state", "") or "").strip().lower()
            if val == "on":
                on_eids.append(eid)
            elif val == "off":
                off_eids.append(eid)
        return on_eids, off_eids
    def _refresh_consensus(self) -> None:
        on_eids, off_eids = self._avail_on_off_members()
        if len(on_eids) + len(off_eids) >= 2 and (not on_eids or not off_eids):
            self._consensus_on = bool(on_eids)
            self._sync_retries = 0
    def _build_eid_did_map(self) -> dict[str, str]:
        eid_to_did: dict[str, str] = {}
        rt = getattr(self, "rt", None)
        rt_mgr = getattr(rt, "manager", None) if rt is not None else None
        if rt_mgr is not None:
            ents = getattr(rt_mgr, "entities", None)
            if isinstance(ents, Mapping):
                for did, ent in ents.items():
                    eeid = str(getattr(ent, "entity_id", "") or "").strip().lower()
                    if eeid:
                        eid_to_did[eeid] = str(did)
            objs = getattr(rt_mgr, "objects", None)
            if isinstance(objs, Mapping):
                for ent in objs.values():
                    eeid = str(getattr(ent, "entity_id", "") or "").strip().lower()
                    edid = str(getattr(ent, "did", "") or "").strip()
                    if eeid and edid:
                        eid_to_did[eeid] = edid
        return eid_to_did
    def _lookup_authoritative_dids(self, eids: Sequence[str]) -> dict[str, str]:
        """Resolve explicit ``entity_id -> did`` bindings from manager and HA registries only."""
        want = {e for raw in eids if (e := str(raw or "").strip().lower())}
        if not want:
            return {}
        mgr_map = self._build_eid_did_map()
        out = {e: mgr_map[e] for e in want if mgr_map.get(e)}
        hass = getattr(self, "hass", None)
        if hass is not None and len(out) < len(want):
            with contextlib.suppress(Exception):
                from homeassistant.helpers import device_registry as dr, entity_registry as er

                ereg = er.async_get(hass)
                dreg = dr.async_get(hass)
                for eid in want:
                    if eid in out:
                        continue
                    reg_e = ereg.async_get(eid) if hasattr(ereg, "async_get") else None
                    if reg_e is None or not getattr(reg_e, "device_id", None):
                        continue
                    dev = dreg.async_get(reg_e.device_id) if hasattr(dreg, "async_get") else None
                    if dev is None:
                        continue
                    for ns, ident in iter_pairs(getattr(dev, "identifiers", ())):
                        if ns == DOMAIN and ident:
                            out[eid] = ident
                            break
                    else:
                        if getattr(dev, "id", None):
                            out[eid] = f"ha_{dev.id}"
        return out
    def _resolve_member_did_map(self, cfg: Mapping[str, Any]) -> dict[str, str]:
        """Bind each member entity_id explicitly without positional guessing on compressed lists."""
        auth_map = self._lookup_authoritative_dids(self._entity_ids)
        explicit_map = _norm_member_did_map(cfg.get("member_did_map"), self._entity_ids)
        raw_dids = [str(x or "").strip()[:128] for x in (cfg.get("member_dids") or ())]
        use_positional = len(raw_dids) == len(self._entity_ids)
        prev_eids = getattr(self, "_member_did_map", {}) or {}
        prev_pos = [prev_eids.get(e, "") for e in self._entity_ids]
        prefer_raw_dids = (
            use_positional
            and raw_dids != prev_pos
            and bool(explicit_map)
            and explicit_map == prev_eids
        )
        out: dict[str, str] = {}
        for idx, raw_eid in enumerate(self._entity_ids):
            eid = str(raw_eid or "").strip().lower()
            if not eid:
                continue
            did = auth_map.get(eid, "")
            if not did:
                if prefer_raw_dids and use_positional:
                    did = raw_dids[idx]
                elif explicit_map:
                    did = explicit_map.get(eid, "")
                elif use_positional:
                    did = raw_dids[idx]
            if did:
                out[eid] = did
        return out
    def _reconcile_member_identities(self) -> set[str]:
        """Detect runtime manager/registry DID changes and clear stale member state immediately."""
        auth_map = self._lookup_authoritative_dids(self._entity_ids)
        if not auth_map:
            return set()
        rebound: set[str] = set()
        for eid, new_did in auth_map.items():
            rec = self._members.member(eid)
            if rec is not None and rec.identity.did != new_did:
                if self._members.reset_member_for_rebind(eid, new_did):
                    self._member_did_map[eid] = new_did
                    self._pending_sync_eids.discard(eid)
                    rebound.add(eid)
        if rebound:
            self._sync_legacy_cap_views()
        return rebound
    @staticmethod
    def _norm_transport_kind(raw: Any) -> str:
        val = getattr(raw, "value", raw)
        s = str(val or "").strip().lower()
        if not s:
            return ""
        return s.split("#", 1)[0].split("@", 1)[0]
    def _member_transport_kind(
        self,
        eid: str,
        *,
        eid_to_did: Mapping[str, str],
        ereg: Any = None,
        dreg: Any = None,
    ) -> str:
        eid_low = eid.strip().lower()
        did = eid_to_did.get(eid_low, "")
        if not did and ereg is not None and hasattr(ereg, "async_get"):
            reg_e = None
            with contextlib.suppress(Exception):
                reg_e = ereg.async_get(eid_low)
            if reg_e is not None:
                plat = str(getattr(reg_e, "platform", "") or "").strip().lower()
                if plat and plat != DOMAIN:
                    if plat in _NON_UNIHOME_LOCAL_PLATFORMS or "local" in plat:
                        return "non_unihome_local"
                    return "unknown"
                dev_id = getattr(reg_e, "device_id", None)
                if dev_id and dreg is not None and hasattr(dreg, "async_get"):
                    with contextlib.suppress(Exception):
                        dev = dreg.async_get(dev_id)
                        for ns, ident in iter_pairs(getattr(dev, "identifiers", ())):
                            if ns == DOMAIN and ident:
                                did = ident
                                break
        if not did:
            rec = self._members.member(eid_low)
            did = (rec.identity.did if rec is not None else "") or self._member_did_map.get(eid_low, "")
        if not did:
            return "unknown"

        rt = getattr(self, "rt", None)
        if rt is None:
            return "unknown"

        raw_k: Any = None
        route_fn = getattr(rt, "route", None)
        if callable(route_fn):
            with contextlib.suppress(Exception):
                route = route_fn(did)
                if isinstance(route, Mapping):
                    raw_k = route.get("kind") or route.get("path")

        if not raw_k:
            router = getattr(getattr(rt, "stack", None), "router", None)
            if router is not None:
                active_tr = getattr(router, "active_transport", None)
                if callable(active_tr):
                    with contextlib.suppress(Exception):
                        raw_k = active_tr(did)
                elif isinstance(active_tr, Mapping):
                    raw_k = active_tr.get(did)
                if not raw_k:
                    snap_fn = getattr(router, "snapshot", None)
                    if callable(snap_fn):
                        with contextlib.suppress(Exception):
                            snap = snap_fn([did])
                            if isinstance(snap, Mapping) and isinstance(snap.get(did), Mapping):
                                raw_k = snap[did].get("kind") or snap[did].get("path")
                if not raw_k:
                    push_fn = getattr(router, "push_sources", None)
                    if callable(push_fn):
                        with contextlib.suppress(Exception):
                            srcs = [self._norm_transport_kind(s) for s in (push_fn(did) or ())]
                            for s in srcs:
                                if s in _MESH_CLOUD_TRANSPORTS:
                                    return s
                            for s in srcs:
                                if s in _LOCAL_NON_MESH_TRANSPORTS:
                                    return s

        if not raw_k:
            hub = getattr(rt, "hub", None)
            sources_fn = getattr(hub, "sources", None) if hub is not None else None
            if callable(sources_fn):
                with contextlib.suppress(Exception):
                    srcs = [self._norm_transport_kind(s) for s in (sources_fn(did) or ())]
                    for s in srcs:
                        if s in _MESH_CLOUD_TRANSPORTS:
                            return s
                    for s in srcs:
                        if s in _LOCAL_NON_MESH_TRANSPORTS:
                            return s

        k = self._norm_transport_kind(raw_k)
        if k in _MESH_CLOUD_TRANSPORTS:
            return k
        if k in _LOCAL_NON_MESH_TRANSPORTS or k in ("local", "non_unihome_local"):
            return k
        if did.startswith("esphome:") and not k:
            return "non_unihome_local"
        return "unknown"
    def _base_sync_debounce_s(self, *, is_ha_origin: bool, avail_eids: Sequence[str]) -> float:
        if is_ha_origin:
            return _SYNC_DEBOUNCE_HA_S
        if not avail_eids:
            return _SYNC_DEBOUNCE_MESH_CLOUD_S
        eid_to_did = self._build_eid_did_map()
        ereg = dreg = None
        hass = getattr(self, "hass", None)
        if hass is not None:
            with contextlib.suppress(Exception):
                from homeassistant.helpers import device_registry as dr, entity_registry as er

                ereg = er.async_get(hass)
                dreg = dr.async_get(hass)
        for eid in avail_eids:
            k = self._member_transport_kind(eid, eid_to_did=eid_to_did, ereg=ereg, dreg=dreg)
            if k not in _LOCAL_NON_MESH_TRANSPORTS and k not in ("local", "non_unihome_local"):
                return _SYNC_DEBOUNCE_MESH_CLOUD_S
        return _SYNC_DEBOUNCE_LOCAL_S
    def _schedule_sync_check(self, delay_s: float) -> None:
        if self._disabled or not self._sync_on_off or getattr(self, "hass", None) is None:
            return
        if self._group_cmd_inflight:
            self._pending_sync_eids.clear()
            self._sync_target_on = None
            self._sync_target_until = 0.0
            self._sync_reschedule = False
            return
        self._cancel_sync_timer()
        loop = getattr(self.hass, "loop", None)
        if loop is None:
            with contextlib.suppress(RuntimeError):
                loop = asyncio.get_running_loop()
        if loop is not None and callable(getattr(loop, "call_later", None)):
            self._sync_handle = loop.call_later(max(0.01, float(delay_s)), self._on_sync_timer)
    @callback
    def _on_sync_timer(self) -> None:
        self._sync_handle = None
        if self._disabled or not self._sync_on_off or getattr(self, "hass", None) is None:
            return
        if self._group_cmd_inflight:
            self._pending_sync_eids.clear()
            self._sync_target_on = None
            self._sync_target_until = 0.0
            self._sync_reschedule = False
            return
        prev = self._sync_task
        if prev is not None and not prev.done():
            return
        spawn = getattr(self.hass, "async_create_task", None)
        if not callable(spawn):
            spawn = asyncio.create_task
        task = spawn(self._async_enforce_sync_on_off())
        self._sync_task = task

        def _done(done_task: asyncio.Task[None]) -> None:
            if self._sync_task is done_task:
                self._sync_task = None
            if not done_task.cancelled():
                exc = done_task.exception()
                if exc is not None:
                    _LOG.warning(
                        "light group %s sync_on_off task failed: %s",
                        self.group_id,
                        exc,
                        exc_info=exc,
                    )

        task.add_done_callback(_done)
    async def _async_run_branch_calls(
        self, calls: Sequence[Any], *, label: str
    ) -> list[BaseException]:
        if not calls:
            return []
        tasks = [asyncio.ensure_future(c) for c in calls]
        try:
            results = await asyncio.gather(*tasks, return_exceptions=True)
        except asyncio.CancelledError:
            for t in tasks:
                if not t.done():
                    t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        errors: list[BaseException] = []
        for res in results:
            if isinstance(res, asyncio.CancelledError):
                raise res
            if isinstance(res, BaseException):
                errors.append(res)
                _LOG.warning("light group %s %s branch failed: %s", self.group_id, label, res)
        return errors
    async def _async_call_eids_on_off(self, eids: Sequence[str], turn_on: bool) -> None:
        hass = getattr(self, "hass", None)
        svcs = getattr(hass, "services", None) if hass is not None else None
        if svcs is None or not eids:
            return
        svc = "turn_on" if turn_on else "turn_off"
        ctx = Context()
        if getattr(ctx, "id", None):
            self._own_sync_ctx_ids.append(str(ctx.id))
        tasks: list[Any] = []
        light_eids = [e for e in eids if e.startswith("light.")]
        sw_eids = [e for e in eids if e.startswith("switch.")]
        if light_eids:
            tasks.append(svcs.async_call("light", svc, {"entity_id": light_eids}, blocking=True, context=ctx))
        if sw_eids:
            tasks.append(svcs.async_call("switch", svc, {"entity_id": sw_eids}, blocking=True, context=ctx))
        errors = await self._async_run_branch_calls(tasks, label=f"sync_{svc}")
        if errors:
            raise errors[0]
    async def _async_enforce_sync_on_off(self) -> None:
        if self._disabled or not self._sync_on_off or getattr(self, "hass", None) is None:
            return
        if self._group_cmd_inflight:
            self._pending_sync_eids.clear()
            self._sync_target_on = None
            self._sync_target_until = 0.0
            self._sync_reschedule = False
            return
        if self._group_cmd_inflight:
            return
        on_eids, off_eids = self._avail_on_off_members()
        if not on_eids or not off_eids:
            if len(on_eids) + len(off_eids) >= 2:
                self._consensus_on = bool(on_eids)
            self._sync_retries = 0
            self._sync_target_on = None
            self._sync_target_until = 0.0
            self._pending_sync_eids.clear()
            self._sync_reschedule = False
            self._split_since = 0.0
            self._first_edge_eid = None
            return
        now = time.monotonic()
        if now < self._sync_cooldown_until:
            return
        if self._sync_retries >= _MAX_SYNC_RETRIES:
            self._sync_cooldown_until = now + _SYNC_COOLDOWN_S
            self._sync_retries = 0
            return
        if self._target_on is not None and now < self._group_cmd_until:
            want_on = self._target_on
        elif self._sync_target_on is not None and now < self._sync_target_until:
            want_on = self._sync_target_on
        elif self._consensus_on is not None:
            want_on = not self._consensus_on
        elif self._last_member_edge_on is not None:
            want_on = self._last_member_edge_on
        elif len(on_eids) != len(off_eids):
            want_on = len(on_eids) > len(off_eids)
        else:
            want_on = True
        stragglers = off_eids if want_on else on_eids
        was_single_member_sync = bool(self._first_edge_eid)
        self._sync_retries += 1
        self._pending_sync_eids = set(stragglers)
        self._sync_target_on = want_on
        self._sync_target_until = now + _SYNC_CMD_WINDOW_S
        self._sync_reschedule = False
        self._sync_sending = True
        call_failed = False
        try:
            await self._async_call_eids_on_off(stragglers, want_on)
        except Exception as err:
            call_failed = True
            _LOG.debug("light group %s sync_on_off call failed: %s", self.group_id, err)
        finally:
            self._sync_sending = False
        if self._disabled or not self._sync_on_off or getattr(self, "hass", None) is None:
            return
        if self._group_cmd_inflight:
            self._pending_sync_eids.clear()
            self._sync_target_on = None
            self._sync_target_until = 0.0
            self._sync_reschedule = False
            return
        on2, off2 = self._avail_on_off_members()
        if self._sync_reschedule:
            self._sync_reschedule = False
            self._pending_sync_eids.clear()
            self._schedule_sync_check(0.05)
        elif not call_failed and not (on2 and off2):
            if len(on2) + len(off2) >= 2:
                self._consensus_on = bool(on2)
            self._sync_target_on = None
            self._sync_target_until = 0.0
            self._pending_sync_eids.clear()
            self._sync_retries = 0
            self._split_since = 0.0
            self._first_edge_eid = None
            if was_single_member_sync:
                self._flex_clean_syncs += 1
                if self._flex_skew_s > 0.0 and self._flex_clean_syncs >= 3:
                    base = self._base_sync_debounce_s(is_ha_origin=False, avail_eids=(*on2, *off2))
                    if self._flex_skew_s <= base + 0.01:
                        self._flex_skew_s = 0.0
                    else:
                        decayed = self._flex_skew_s - max(0.02, (self._flex_skew_s - base) * 0.35)
                        self._flex_skew_s = 0.0 if decayed <= base + 0.005 else decayed
        else:
            self._schedule_sync_check(_SYNC_CMD_VERIFY_S)
