from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'light_groups' == '__init__' else _il.import_module('.light_groups', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _UniHomeLightGroupEntitySplitMixin2:
    __slots__ = ()

    @callback
    def _on_member_event(self, event: Any = None) -> None:
        hass = getattr(self, "hass", None)
        if self._disabled or hass is None:
            return
        now = time.monotonic()
        eid = ""
        is_edge = False
        is_recovery_edge = False
        is_own_sync = False
        is_ha_origin = False
        is_straggler_rollback = False
        edge_on = False
        new_s = ""

        if event is not None:
            ev_data = getattr(event, "data", None) or {}
            eid = str(
                ev_data.get("entity_id")
                or getattr(ev_data.get("new_state"), "entity_id", "")
                or getattr(ev_data.get("old_state"), "entity_id", "")
                or ""
            ).strip().lower()
            old_s = str(getattr(ev_data.get("old_state"), "state", "") or "").lower()
            new_s = str(getattr(ev_data.get("new_state"), "state", "") or "").lower()
            is_edge = old_s in ("on", "off") and new_s in ("on", "off") and old_s != new_s
            is_recovery_edge = old_s in (STATE_UNAVAILABLE, STATE_UNKNOWN, "") and new_s in ("on", "off")

            ev_ctx = getattr(event, "context", None)
            ev_ctx_id = str(getattr(ev_ctx, "id", "") or "") if ev_ctx is not None else ""
            ev_parent_id = str(getattr(ev_ctx, "parent_id", "") or "") if ev_ctx is not None else ""
            ev_user_id = str(getattr(ev_ctx, "user_id", "") or "") if ev_ctx is not None else ""

            own_ids = self._own_sync_ctx_ids
            is_own_sync = bool(
                (ev_ctx_id and ev_ctx_id in own_ids)
                or (ev_parent_id and ev_parent_id in own_ids)
                or (self._sync_sending and eid and eid in self._pending_sync_eids)
            )
            grp_ctx_id = str(getattr(getattr(self, "_context", None), "id", "") or "")
            is_group_cmd_echo = bool(
                self._group_cmd_inflight
                or (
                    grp_ctx_id
                    and (ev_ctx_id == grp_ctx_id or ev_parent_id == grp_ctx_id)
                    and now < self._group_cmd_until
                )
            )
            is_ha_origin = bool((ev_user_id or ev_parent_id) and not is_own_sync and not is_group_cmd_echo)

            if is_edge:
                edge_on = new_s == "on"
                is_straggler_rollback = bool(
                    not is_own_sync
                    and not is_ha_origin
                    and self._sync_target_on is not None
                    and now < self._sync_target_until
                    and eid
                    and eid in self._pending_sync_eids
                    and edge_on != self._sync_target_on
                    and (self._sync_sending or self._sync_retries > 0)
                )

        prev_edge_on = self._last_member_edge_on
        if is_edge and not is_own_sync and not self._group_cmd_inflight and not is_straggler_rollback:
            self._last_member_edge_on = edge_on
            if is_ha_origin and self._target_on is not None and edge_on != self._target_on:
                self._target_on = None
                self._group_cmd_until = 0.0
            in_active_cycle = bool(
                (self._sync_task is not None and not self._sync_task.done())
                or self._sync_retries > 0
                or now < self._sync_cooldown_until
                or now < self._sync_target_until
            )
            if self._sync_target_on is not None and in_active_cycle and edge_on != self._sync_target_on:
                self._sync_target_on = edge_on
                self._sync_target_until = now + _SYNC_CMD_WINDOW_S
                if not self._group_cmd_inflight:
                    self._target_on = None
                    self._group_cmd_until = 0.0
                self._sync_retries = 0
                self._sync_cooldown_until = 0.0
                self._sync_reschedule = True
                self._split_since = 0.0
                self._first_edge_eid = None
            elif not self._sync_sending and now >= self._sync_cooldown_until:
                self._sync_retries = 0

        if self._sync_on_off and not self._group_cmd_inflight:
            on_eids, off_eids = self._avail_on_off_members()
            if on_eids and off_eids:
                if is_edge and not is_own_sync and not is_straggler_rollback:
                    base = self._base_sync_debounce_s(
                        is_ha_origin=is_ha_origin,
                        avail_eids=(*on_eids, *off_eids),
                    )
                    if (
                        not is_ha_origin
                        and self._split_since > 0.0
                        and (now - self._split_since) <= 1.0
                        and self._first_edge_eid
                        and eid
                        and eid != self._first_edge_eid
                        and prev_edge_on is not None
                        and edge_on == prev_edge_on
                    ):
                        ema = max(base, self._flex_skew_s)
                        self._flex_skew_s = min(0.55, max(base, ema * 1.4 + 0.04))
                        self._flex_clean_syncs = 0
                        self._first_edge_eid = ""

                    debounce_s = base if is_ha_origin else max(base, self._flex_skew_s)
                    if self._split_since <= 0.0 or (now - self._split_since) > 1.0:
                        self._split_since = now
                        self._first_edge_eid = eid or None
                        delay_s = debounce_s
                    else:
                        max_window = min(0.55, debounce_s + 0.15)
                        delay_s = min(debounce_s, max(0.03, self._split_since + max_window - now))

                    if self._sync_task is None or self._sync_task.done():
                        self._schedule_sync_check(delay_s)
                elif (
                    is_recovery_edge
                    and not is_own_sync
                    and self._consensus_on is not None
                    and (new_s == "on") != self._consensus_on
                ):
                    if self._sync_target_on is None or now >= self._sync_target_until:
                        self._sync_target_on = self._consensus_on
                        self._sync_target_until = now + _SYNC_CMD_WINDOW_S
                    if self._sync_task is None or self._sync_task.done():
                        self._schedule_sync_check(0.05)
            elif not self._sync_sending:
                self._cancel_sync_timer()
                if len(on_eids) + len(off_eids) >= 2:
                    self._consensus_on = bool(on_eids)
                self._sync_retries = 0
                self._sync_target_on = None
                self._sync_target_until = 0.0
                self._pending_sync_eids.clear()
                self._sync_reschedule = False
                self._split_since = 0.0
                self._first_edge_eid = None

        if self._coalesce_handle is not None:
            last_on = self._last_written_edge[0] if self._last_written_edge is not None else None
            # Only probe all member states during an armed coalesce window if an on/off
            # edge event could plausibly flip the group's on/off edge.
            next_on = edge_on if is_edge else (new_s == "on")
            if not ((is_edge or is_recovery_edge) and (last_on is None or next_on != last_on or self._all_mode)):
                return
        cur_edge = self._fast_edge_pair()
        if self._last_written_edge is None or cur_edge != self._last_written_edge:
            self._cancel_coalesce()
            self._safe_write_ha_state()
            return
        if self._coalesce_handle is not None:
            return
        loop = getattr(hass, "loop", None)
        if loop is None:
            with contextlib.suppress(RuntimeError):
                loop = asyncio.get_running_loop()
        if loop is not None and callable(getattr(loop, "call_later", None)):
            self._coalesce_handle = loop.call_later(0.15, self._flush_coalesced_state)
        else:
            self._safe_write_ha_state()
    def _member_states(self) -> list[tuple[str, Any]]:
        if self._cached_mstates is not None:
            return self._cached_mstates
        hass = getattr(self, "hass", None)
        states = getattr(hass, "states", None) if hass is not None else None
        if states is None:
            return []
        out: list[tuple[str, Any]] = []
        for eid in self._entity_ids:
            st = states.get(eid)
            if st is not None:
                out.append((eid, st))
        return out
    def _compute_rust_agg(self) -> tuple[Any, ...] | None:
        if _NATIVE_AGG_LIGHT_GROUP is None or not self._entity_ids:
            return None
        if self._cached_agg is not None:
            return self._cached_agg
        if self._cached_raw_states is not None:
            raw_states = self._cached_raw_states
        else:
            hass = getattr(self, "hass", None)
            states = getattr(hass, "states", None) if hass is not None else None
            if states is None:
                return None
            raw_states = [states.get(eid) for eid in self._entity_ids]
        snaps: list[tuple[bool, str, int | None, int | None, tuple[int, int, int] | None, str, str]] = []
        any_present = False
        for eid, st in zip(self._entity_ids, raw_states, strict=False):
            is_light = eid.startswith("light.")
            if st is None:
                snaps.append((is_light, STATE_UNAVAILABLE, None, None, None, "", ""))
                continue
            any_present = True
            st_val = str(getattr(st, "state", "") or "")
            attrs = getattr(st, "attributes", None) or {}
            if is_light and st_val.lower() == "on":
                br = _safe_int_attr(attrs, "brightness")
                ct = _safe_int_attr(attrs, "color_temp_kelvin")
                rgb = _safe_rgb_attr(attrs)
                cm = str(attrs.get("color_mode") or "")
                fx_raw = attrs.get("effect")
                fx = fx_raw.strip() if isinstance(fx_raw, str) else ""
            else:
                br = None
                ct = None
                rgb = None
                cm = ""
                fx = ""
            snaps.append((is_light, st_val, br, ct, rgb, cm, fx))
        if not any_present:
            agg: tuple[Any, ...] = (False, None, None, None, None, False, None)
        else:
            agg = _NATIVE_AGG_LIGHT_GROUP(snaps, bool(self._all_mode))
        if self._cached_raw_states is not None:
            self._cached_agg = agg
        return agg
    @property
    def available(self) -> bool:
        if self._disabled:
            return False
        agg = self._compute_rust_agg()
        if agg is not None:
            return bool(agg[0])
        m_states = self._member_states()
        return any(str(getattr(st, "state", "")) != STATE_UNAVAILABLE for _, st in m_states)
    @property
    def is_on(self) -> bool | None:
        if not self._entity_ids:
            return None
        agg = self._compute_rust_agg()
        if agg is not None:
            return agg[1]
        if self._cached_raw_states is not None:
            raw_states = self._cached_raw_states
        else:
            hass = getattr(self, "hass", None)
            states = getattr(hass, "states", None) if hass is not None else None
            if states is None:
                return None
            raw_states = [states.get(eid) for eid in self._entity_ids]
        mode = all if self._all_mode else any
        valid = mode(
            st is not None
            and str(getattr(st, "state", "")).lower() not in (STATE_UNAVAILABLE, STATE_UNKNOWN, "")
            for st in raw_states
        )
        if not valid:
            return None
        return mode(
            st is not None and str(getattr(st, "state", "")).lower() == "on"
            for st in raw_states
        )
    def _member_int_attrs(self, attr: str, *, on_only: bool = False) -> list[int]:
        vals: list[int] = []
        for eid, st in self._member_states():
            if not eid.startswith("light."):
                continue
            if on_only and str(getattr(st, "state", "")).lower() != "on":
                continue
            v = _safe_int_attr(getattr(st, "attributes", None) or {}, attr)
            if v is not None and v > 0:
                vals.append(v)
        return vals
    def _sync_legacy_cap_views(self) -> None:
        self._cap_modes = self._members.aggregate_color_modes()
        self._cap_min_k = self._members.aggregate_min_k()
        self._cap_max_k = self._members.aggregate_max_k()
        self._cap_effects = self._members.aggregate_effects()
    def _observe_member_states(self, m_states: list[tuple[str, Any]]) -> None:
        now = time.monotonic()
        for eid, st in m_states:
            attrs = getattr(st, "attributes", None) or {}
            is_light = eid.startswith("light.")
            ms = _member_mode_strs(attrs) if is_light else set()
            cmodes = _mode_strs_to_color_modes(ms) if ms else set()
            lo_k = _safe_int_attr(attrs, "min_color_temp_kelvin") if is_light else None
            hi_k = _safe_int_attr(attrs, "max_color_temp_kelvin") if is_light else None
            raw_fx = attrs.get("effect_list") if is_light else None
            effects = (
                [str(fx).strip() for fx in raw_fx if str(fx or "").strip()]
                if isinstance(raw_fx, (list, tuple))
                else ()
            )
            sf = int(attrs.get("supported_features") or 0) if is_light else 0
            self._members.observe_state(
                eid,
                st,
                mode_strs=ms,
                color_modes=cmodes,
                min_k=lo_k,
                max_k=hi_k,
                effects=effects,
                supported_features=sf,
                now=now,
            )
        self._sync_legacy_cap_views()
    def _ensure_observed(self) -> None:
        if self._observed_in_write:
            return
        self._observe_member_states(self._member_states())
        if self._cached_mstates is not None:
            self._observed_in_write = True
    @property
    def supported_color_modes(self) -> set[ColorMode]:
        self._ensure_observed()
        return _filter_color_modes(set(self._cap_modes))
    @property
    def min_color_temp_kelvin(self) -> int:
        self._ensure_observed()
        return self._cap_min_k if self._cap_min_k is not None else 2700
    @property
    def max_color_temp_kelvin(self) -> int:
        self._ensure_observed()
        return self._cap_max_k if self._cap_max_k is not None else 6500
    @property
    def brightness(self) -> int | None:
        agg = self._compute_rust_agg()
        if agg is not None:
            return agg[2]
        vals = self._member_int_attrs("brightness", on_only=True)
        return round(sum(vals) / len(vals)) if vals else None
    @property
    def color_temp_kelvin(self) -> int | None:
        agg = self._compute_rust_agg()
        if agg is not None:
            return agg[3]
        vals = self._member_int_attrs("color_temp_kelvin", on_only=True)
        return round(sum(vals) / len(vals)) if vals else None
    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        agg = self._compute_rust_agg()
        if agg is not None:
            return agg[4]
        vals: list[tuple[int, int, int]] = []
        for eid, st in self._member_states():
            if eid.startswith("light.") and str(getattr(st, "state", "")).lower() == "on":
                rgb = _safe_rgb_attr(getattr(st, "attributes", None) or {})
                if rgb is not None:
                    vals.append(rgb)
        if not vals:
            return None
        n = len(vals)
        return (
            round(sum(c[0] for c in vals) / n),
            round(sum(c[1] for c in vals) / n),
            round(sum(c[2] for c in vals) / n),
        )
    @property
    def color_mode(self) -> ColorMode:
        supported = self.supported_color_modes
        if ColorMode.RGB in supported:
            agg = self._compute_rust_agg()
            if agg is not None:
                if agg[5]:
                    return ColorMode.RGB
            else:
                for eid, st in self._member_states():
                    if eid.startswith("light.") and str(getattr(st, "state", "")).lower() == "on":
                        cm = str((getattr(st, "attributes", None) or {}).get("color_mode") or "").lower()
                        if cm in _COLOR_CAPABLE_MODES:
                            return ColorMode.RGB
        if ColorMode.COLOR_TEMP in supported:
            return ColorMode.COLOR_TEMP
        return next(iter(supported))
    @property
    def effect_list(self) -> list[str] | None:
        self._ensure_observed()
        return list(self._cap_effects) if self._cap_effects else None
    @property
    def effect(self) -> str | None:
        agg = self._compute_rust_agg()
        if agg is not None:
            return agg[6]
        for eid, st in self._member_states():
            if eid.startswith("light.") and str(getattr(st, "state", "")).lower() == "on":
                fx = (getattr(st, "attributes", None) or {}).get("effect")
                if isinstance(fx, str) and fx.strip():
                    return fx
        return None
    @property
    def supported_features(self) -> LightEntityFeature:
        feat = LightEntityFeature(LightEntityFeature.TRANSITION)
        if self.effect_list:
            feat |= LightEntityFeature.EFFECT
        return feat
    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "entity_id": list(self._entity_ids),
            "member_dids": list(self._member_dids),
            "all_mode": self._all_mode,
            "sync_on_off": self._sync_on_off,
            "hide_members": self._hide_members,
            "group_id": self.group_id,
        }
    async def async_turn_on(self, **kwargs: Any) -> None:
        hass = getattr(self, "hass", None)
        if hass is None or not self._entity_ids:
            return
        self._cancel_sync_timer()
        self._target_on = True
        self._group_cmd_until = time.monotonic() + _SYNC_CMD_WINDOW_S
        self._sync_retries = 0
        self._sync_cooldown_until = 0.0
        self._sync_target_on = None
        self._sync_target_until = 0.0
        self._sync_reschedule = False
        self._split_since = 0.0
        self._first_edge_eid = None
        ctx = getattr(self, "_context", None)
        attr_t = ATTR_TRANSITION
        tasks: list[Any] = []
        sw_eids = [e for e in self._entity_ids if e.startswith("switch.")]
        if sw_eids:
            for se in sw_eids:
                self._members.mark_command(se)
            tasks.append(
                hass.services.async_call("switch", "turn_on", {"entity_id": sw_eids}, blocking=True, context=ctx)
            )
        rebound = self._reconcile_member_identities()
        if rebound:
            self._observe_member_states(self._member_states())
        states = getattr(hass, "states", None)
        buckets: dict[tuple[tuple[str, Any], ...], tuple[dict[str, Any], list[str]]] = {}
        for le in self._entity_ids:
            if not le.startswith("light."):
                continue
            st = states.get(le) if states is not None else None
            attrs = getattr(st, "attributes", None) or {}
            st_low = str(getattr(st, "state", "") or "").lower()
            is_online = st is not None and st_low in ("on", "off")
            learned = self._members.member_caps(le)
            ms = _member_mode_strs(attrs)
            has_live_modes = is_online and bool(ms)
            if not ms and learned is not None and learned.raw_mode_strs:
                ms = set(learned.raw_mode_strs)
            sf = int(attrs.get("supported_features") or 0)
            if sf <= 0 and not has_live_modes and learned is not None and learned.supported_features > 0:
                sf = learned.supported_features
            params: dict[str, Any] = {}
            if attr_t in kwargs and (sf & int(LightEntityFeature.TRANSITION)):
                params[attr_t] = kwargs[attr_t]
            if ATTR_BRIGHTNESS in kwargs and (not ms or (ms & _BRIGHT_CAPABLE_MODES)):
                params[ATTR_BRIGHTNESS] = kwargs[ATTR_BRIGHTNESS]
            if ATTR_COLOR_TEMP_KELVIN in kwargs and (not ms or "color_temp" in ms):
                lo_k = (
                    _safe_int_attr(attrs, "min_color_temp_kelvin")
                    or (None if has_live_modes else (learned.min_color_temp_kelvin if learned is not None else None))
                    or 2000
                )
                hi_k = (
                    _safe_int_attr(attrs, "max_color_temp_kelvin")
                    or (None if has_live_modes else (learned.max_color_temp_kelvin if learned is not None else None))
                    or 6500
                )
                req_k = round(float(kwargs[ATTR_COLOR_TEMP_KELVIN]))
                params[ATTR_COLOR_TEMP_KELVIN] = max(lo_k, min(hi_k, req_k))
            if ATTR_RGB_COLOR in kwargs and (ms & _COLOR_CAPABLE_MODES):
                params[ATTR_RGB_COLOR] = tuple(kwargs[ATTR_RGB_COLOR])
            if ATTR_EFFECT in kwargs:
                live_fx = attrs.get("effect_list")
                if isinstance(live_fx, (list, tuple)) and live_fx:
                    fx_list = live_fx
                elif not has_live_modes and learned is not None and learned.effect_list:
                    fx_list = learned.effect_list
                else:
                    fx_list = ()
                if kwargs[ATTR_EFFECT] in fx_list:
                    params[ATTR_EFFECT] = kwargs[ATTR_EFFECT]
            self._members.mark_command(le)
            bkey = tuple(sorted(params.items()))
            bucket = buckets.get(bkey)
            if bucket is None:
                buckets[bkey] = (params, [le])
            else:
                bucket[1].append(le)
        for params, eids in buckets.values():
            target: str | list[str] = eids[0] if len(eids) == 1 else eids
            tasks.append(
                hass.services.async_call(
                    "light",
                    "turn_on",
                    {"entity_id": target, **params},
                    blocking=True,
                    context=ctx,
                )
            )
        errors: list[BaseException] = []
        self._group_cmd_count += 1
        self._group_cmd_inflight = True
        try:
            if tasks:
                errors = await self._async_run_branch_calls(tasks, label="turn_on")
        finally:
            self._group_cmd_count = max(0, self._group_cmd_count - 1)
            self._group_cmd_inflight = self._group_cmd_count > 0
        if self._sync_on_off and not self._disabled:
            self._schedule_sync_check(_SYNC_CMD_VERIFY_S)
        if errors:
            raise errors[0]
    async def async_turn_off(self, **kwargs: Any) -> None:
        hass = getattr(self, "hass", None)
        if hass is None or not self._entity_ids:
            return
        self._cancel_sync_timer()
        self._target_on = False
        self._group_cmd_until = time.monotonic() + _SYNC_CMD_WINDOW_S
        self._sync_retries = 0
        self._sync_cooldown_until = 0.0
        self._sync_target_on = None
        self._sync_target_until = 0.0
        self._sync_reschedule = False
        self._split_since = 0.0
        self._first_edge_eid = None
        ctx = getattr(self, "_context", None)
        attr_t = ATTR_TRANSITION
        tasks: list[Any] = []
        light_eids = [e for e in self._entity_ids if e.startswith("light.")]
        sw_eids = [e for e in self._entity_ids if e.startswith("switch.")]
        if light_eids:
            svc_data: dict[str, Any] = {"entity_id": light_eids}
            if attr_t in kwargs:
                svc_data[attr_t] = kwargs[attr_t]
            tasks.append(
                hass.services.async_call("light", "turn_off", svc_data, blocking=True, context=ctx)
            )
        if sw_eids:
            tasks.append(
                hass.services.async_call("switch", "turn_off", {"entity_id": sw_eids}, blocking=True, context=ctx)
            )
        errors: list[BaseException] = []
        self._group_cmd_count += 1
        self._group_cmd_inflight = True
        try:
            if tasks:
                errors = await self._async_run_branch_calls(tasks, label="turn_off")
        finally:
            self._group_cmd_count = max(0, self._group_cmd_count - 1)
            self._group_cmd_inflight = self._group_cmd_count > 0
        if self._sync_on_off and not self._disabled:
            self._schedule_sync_check(_SYNC_CMD_VERIFY_S)
        if errors:
            raise errors[0]
