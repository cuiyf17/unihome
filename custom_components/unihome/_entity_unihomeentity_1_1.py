from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'entity' == '__init__' else _il.import_module('.entity', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _UniHomeEntitySplitMixin1:
    __slots__ = ()

    @property
    def info(self) -> Any:
        """Return live core ``DeviceInfo`` for this entity without adding a per-instance slot."""
        if "info" in self.__dict__:
            return self.__dict__["info"]
        hub = getattr(self.rt, "hub", None)
        fn = getattr(hub, "device", None)
        return fn(self.did) if callable(fn) else None

    @info.setter
    def info(self, value: Any) -> None:
        self.__dict__["info"] = value
    def _value(self, siid: int, piid: int) -> Any:
        opt = self._optimistic
        if opt:
            hit = opt.get((siid, piid))
            if hit is not None:
                return hit[0]
        return self.rt.value(self.did, siid, piid)
    def _state_snapshot(self) -> tuple[Any, ...]:
        srefs = self._sorted_refs
        avail = self.available
        if not srefs:
            return _SNAP_AVAIL if avail is True else (_SNAP_UNAVAIL if avail is False else (avail,))
        if not self._optimistic:
            val_fn = self.rt.value
            did = self.did
            if len(srefs) == 1:
                r0 = srefs[0]
                v0 = val_fn(did, r0[0], r0[1])
                if type(avail) is bool:
                    if v0 is None:
                        return _SNAP_NONE[avail]
                    if type(v0) is bool:
                        return _SNAP_BOOL[(avail, v0)]
                return (avail, type(v0), v0)
            flat: list[Any] = [avail]
            for s, p in srefs:
                v = val_fn(did, s, p)
                flat.append(type(v))
                flat.append(v)
            return tuple(flat)
        flat = [avail]
        for s, p in srefs:
            v = self._value(s, p)
            flat.append(type(v))
            flat.append(v)
        return tuple(flat)
    def _unchanged_or_update(self) -> bool:
        """Fast path when ``_last_snap`` exists, ``_sorted_refs`` is non-empty, and ``_optimistic`` is None.
        Returns True if state is unchanged (caller skips write); otherwise updates ``_last_snap`` and returns False."""
        last = self._last_snap
        if last is None:
            self._last_snap = self._state_snapshot()
            return False
        avail = self.available
        srefs = self._sorted_refs
        val_fn = self.rt.value
        did = self.did
        if len(srefs) == 1:
            r0 = srefs[0]
            v0 = val_fn(did, r0[0], r0[1])
            if avail == last[0] and type(v0) is last[1] and (v0 is last[2] or v0 == last[2]):
                return True
            if type(avail) is bool:
                if v0 is None:
                    self._last_snap = _SNAP_NONE[avail]
                    return False
                if type(v0) is bool:
                    self._last_snap = _SNAP_BOOL[(avail, v0)]
                    return False
            self._last_snap = (avail, type(v0), v0)
            return False
        if avail != last[0]:
            flat: list[Any] = [avail]
            for s, p in srefs:
                v = val_fn(did, s, p)
                flat.append(type(v))
                flat.append(v)
            self._last_snap = tuple(flat)
            return False
        for i, (s, p) in enumerate(srefs):
            v = val_fn(did, s, p)
            j = 1 + 2 * i
            if type(v) is not last[j] or (v is not last[j + 1] and v != last[j + 1]):
                flat = list(last[:j])
                flat.append(type(v))
                flat.append(v)
                for rs, rp in srefs[i + 1:]:
                    rv = val_fn(did, rs, rp)
                    flat.append(type(rv))
                    flat.append(rv)
                self._last_snap = tuple(flat)
                return False
        return True
    # ---- push

    async def async_added_to_hass(self) -> None:
        self._last_snap = self._state_snapshot()
        self.async_on_remove(self._cancel_coalesce)
        sub_ent = getattr(self.rt, "_subscribe_entity", None)
        if callable(sub_ent):
            self.async_on_remove(sub_ent(self))
        else:
            self.async_on_remove(self.rt.subscribe(self.did, self._on_push))
        if getattr(self.desc, "primary", False) and feature_enabled(self.rt, "primary_labels"):
            apply_primary_label(getattr(self, "hass", None), getattr(self, "entity_id", None))
    def _release_manager_object(self) -> None:
        mgr = getattr(getattr(self, "rt", None), "manager", None)
        objs = getattr(mgr, "objects", None)
        if isinstance(objs, dict):
            uid = getattr(self, "_attr_unique_id", None)
            if uid is not None and objs.get(uid) is self:
                objs.pop(uid, None)
    def _cancel_coalesce(self) -> None:
        h = self._coalesce_handle
        if h is not None:
            self._coalesce_handle = None
            h.cancel()
    def _flush_coalesced_write(self) -> None:
        self._coalesce_handle = None
        if getattr(self, "hass", None) is None:
            return
        self._last_write_ts = time.monotonic()
        self._safe_write_ha_state()
    def _is_numeric_snapshot(self, snap: tuple[Any, ...] | None) -> bool:
        if not self._throttle_numeric or not snap or len(snap) < 3:
            return False
        if len(snap) == 3:
            t = snap[1]
            return t is float or t is int
        return any(t is float or t is int for t in snap[1::2])
    def _schedule_coalesced_write(self, window_s: float) -> None:
        now = time.monotonic()
        last_ts = self._last_write_ts
        if last_ts is None or (now - last_ts) >= window_s:
            self._cancel_coalesce()
            self._last_write_ts = now
            self._safe_write_ha_state()
            return
        if self._coalesce_handle is not None:
            return
        loop = getattr(getattr(self, "hass", None), "loop", None)
        call_later = getattr(loop, "call_later", None)
        if not callable(call_later):
            try:
                call_later = asyncio.get_running_loop().call_later
            except RuntimeError:
                self._last_write_ts = now
                self._safe_write_ha_state()
                return
        delay = max(0.0, window_s - (now - last_ts))
        self._coalesce_handle = call_later(delay, self._flush_coalesced_write)
    def _write_or_coalesce(self, kind: str, prev_snap: tuple[Any, ...] | None) -> None:
        snap = self._last_snap
        prev_avail = prev_snap[0] if prev_snap is not None else None
        prev_is_none = (
            prev_snap is None
            or (len(prev_snap) == 3 and prev_snap[1] is _NONE_TYPE)
        )
        if (
            kind != "prop"
            or self._optimistic
            or snap is None
            or prev_avail is None
            or snap[0] != prev_avail
            or not self._is_numeric_snapshot(snap)
            or prev_is_none
        ):
            self._safe_write_ha_state()
            return
        self._schedule_coalesced_write(_NUMERIC_SENSOR_COALESCE_S)
    def _safe_write_ha_state(self) -> None:
        if getattr(self, "hass", None) is None:
            return
        if not hasattr(Entity, "_async_write_ha_state"):
            # Test stub Entity.async_write_ha_state does not invoke _async_write_ha_state.
            self._async_write_ha_state()
        self.async_write_ha_state()
    @callback
    def _on_push(self, kind: str, payload: Any = None) -> None:
        if kind not in _PUSH_KINDS:
            return
        if kind == "prop" and payload is not None:
            if payload not in self._refs:
                return
            if not self._optimistic:
                prev_snap = self._last_snap
                if self._unchanged_or_update():
                    return
                self._write_or_coalesce(kind, prev_snap)
                return
        elif kind == "event":
            if self._handle_event(payload):
                self._safe_write_ha_state()
            return
        elif kind == "avail" and not self._sorted_refs:
            avail = self.available
            if self._last_snap is not None and avail == self._last_snap[0]:
                return
            self._last_snap = _SNAP_AVAIL if avail is True else (_SNAP_UNAVAIL if avail is False else (avail,))
            self._safe_write_ha_state()
            return
        elif kind in ("avail", "device", "prop") and self._sorted_refs and not self._optimistic:
            prev_snap = self._last_snap
            if self._unchanged_or_update():
                return
            self._write_or_coalesce(kind, prev_snap)
            return
        prev_snap = self._last_snap
        snap = self._state_snapshot()
        # Forced full refresh (kind == "display") and ref-less diagnostic entities always write;
        # prop/avail/device pushes skip no-op writes.
        if kind in ("avail", "device", "prop") and self._last_snap is not None and snap == self._last_snap:
            return
        self._last_snap = snap
        self._write_or_coalesce(kind, prev_snap)
    def _handle_event(self, ev: Any) -> bool:
        return False
    @property
    def available(self) -> bool:
        return self.rt.available(self.did)
    # ---- helpers

    @property
    def desc_opts(self) -> dict[str, Any]:
        return getattr(self.desc, "options", None) or {}
    def has(self, role: str) -> bool:
        return role_ref(self.desc, role) is not None
    def pv(self, role: str = "value") -> Any:
        ref = role_ref(self.desc, role)
        if ref is None:
            return None
        return self._value(*ref)
    def pv_bool(self, role: str = "value") -> bool | None:
        v = self.pv(role)
        return None if v is None else bool(v)
    def pv_float(self, role: str = "value") -> float | None:
        v = self.pv(role)
        return None if v is None else float(v)
    def pv_describe(self, role: str = "value") -> str | None:
        v = self.pv(role)
        return None if v is None else self.describe(role, v)
    def vlist_descriptions(self, role: str = "value") -> list[str]:
        return [d for _, d in self.vlist(role)]
    def init_temperature_range(self, entity_cls: Any, desc: Any, *, with_step: bool = False) -> None:
        """Configure HA temperature unit and optional min/max/step from *desc*."""
        from homeassistant.const import UnitOfTemperature

        unit = UnitOfTemperature.FAHRENHEIT if desc.unit == "°F" else UnitOfTemperature.CELSIUS
        if entity_cls is not None:
            from ._platform_helpers import set_temperature_unit

            set_temperature_unit(self, entity_cls, unit)
        else:
            self._attr_native_temperature_unit = unit
        tr = self.desc_opts.get("temp_range")
        if tr:
            self._attr_min_temp, self._attr_max_temp = float(tr[0]), float(tr[1])
            if with_step and len(tr) > 2 and tr[2]:
                self._attr_target_temperature_step = float(tr[2])
    async def async_restore_last_value(self, role: str = "value") -> str | None:
        """Return the last persisted HA state string when the cached prop value is None."""
        if self.pv(role) is not None:
            return None
        get_last = getattr(self, "async_get_last_state", None)
        if not callable(get_last):
            return None
        last = await get_last()
        if last is None or last.state in (None, "unknown", "unavailable"):
            return None
        return str(last.state)
    def vlist(self, role: str = "value") -> list[tuple[Any, str]]:
        ref = role_ref(self.desc, role)
        if ref is None:
            return []
        lst = self.rt.value_list(self.did, *ref)
        if lst:
            return lst
        vals = self.desc_opts.get("values")
        if role == "value" and isinstance(vals, Mapping):
            return [(k, str(v)) for k, v in vals.items()]
        return []
    def _spec_prop(self, ref: tuple[int, int]) -> Any | None:
        spec_for = getattr(getattr(self.rt, "hub", None), "spec_for", None)
        spec = spec_for(self.did) if callable(spec_for) else None
        return spec.prop(*ref) if spec is not None else None
    def role_prop(self, role: str) -> Any | None:
        """Return the MIoT spec property object for *role*, or None if unavailable."""
        ref = role_ref(self.desc, role)
        return self._spec_prop(ref) if ref is not None else None
    def prange(self, role: str) -> tuple[float, float, float | None] | None:
        """(min, max, step) of a role's spec value range, if the spec has one."""
        p = self.role_prop(role)
        r = getattr(p, "value_range", None)
        if r is None:
            return None
        return float(r.min), float(r.max), (float(r.step) if r.step else None)
    def _value_labels_bundle(
        self,
    ) -> tuple[list[tuple[Any, str]], list[str], dict[Any, str], dict[str, str], dict[str, Any]]:
        """Compute and cache ``(pairs, option_labels, val_map, str_map, rev_map)`` for ``value``."""
        rt = getattr(self, "rt", None)
        has_custom_vl = "value_list" in getattr(rt, "__dict__", {}) if rt is not None else True
        hub = getattr(rt, "hub", None)
        spec_for = getattr(hub, "spec_for", None)
        spec_obj = spec_for(self.did) if (not has_custom_vl and callable(spec_for)) else None
        tr = self.desc_opts.get("value_labels")
        cached = self._enum_cache
        if spec_obj is not None:
            if cached is not None and cached[0] is spec_obj and (cached[1] is tr or cached[1] == tr):
                return cached[2], cached[3], cached[4], cached[5], cached[6]
            lst = self.vlist("value")
            cache_key: Any = spec_obj
        else:
            lst = self.vlist("value")
            cache_key = tuple(lst)
            if cached is not None and cached[0] == cache_key and (cached[1] is tr or cached[1] == tr):
                return cached[2], cached[3], cached[4], cached[5], cached[6]
        if not lst:
            self._enum_cache = (cache_key, tr, *_EMPTY_LABEL_BUNDLE)
            return _EMPTY_LABEL_BUNDLE
        tr_key = (
            tuple(
                (k, str(v))
                for k, v in sorted(tr.items(), key=lambda kv: (type(kv[0]).__name__, str(kv[0])))
            )
            if isinstance(tr, Mapping)
            else None
        )
        try:
            bundle = _cached_label_bundle(tuple(lst), tr_key)
        except TypeError:
            bundle = _build_label_bundle_uncached(lst, tr if isinstance(tr, Mapping) else None)
        self._enum_cache = (cache_key, tr, *bundle)
        return bundle
    def _enum_label_of(self, value: Any) -> str | None:
        pairs, _opts, val_map, str_map, _rev = self._value_labels_bundle()
        if not pairs:
            return None
        if isinstance(value, Hashable):
            hit = val_map.get(value)
            if hit is not None:
                return hit
        if not isinstance(value, bool) and isinstance(value, (int, str)):
            hit = str_map.get(str(value))
            if hit is not None:
                return hit
        return _match_value_label(pairs, value)
    # Value labels in the user's language (display only; rules use spec text)
    def labels(self, role: str = "value") -> list[tuple[Any, str]]:
        if role == "value":
            return list(self._value_labels_bundle()[0])
        lst = self.vlist(role)
        if not lst:
            return []
        rvl = self.desc_opts.get("role_value_labels")
        tr = rvl.get(role) if isinstance(rvl, Mapping) else None
        if isinstance(tr, Mapping):
            raw = [(v, str(_map_get(tr, v, d))) for v, d in lst]
        else:
            raw = [(v, str(d)) for v, d in lst]
        return _disambiguate_labels(raw)
    def label_of(self, role: str, value: Any) -> str | None:
        if role == "value":
            return self._enum_label_of(value)
        return _match_value_label(self.labels(role), value)
    def lookup_label(self, role: str, label: str) -> Any:
        if role == "value":
            rev = self._value_labels_bundle()[4]
            want = label.strip().lower()
            if want in rev:
                return rev[want]
            return self.lookup(role, label)
        found, v = _find_value_by_text(self.labels(role), label)
        return v if found else self.lookup(role, label)
    def describe(self, role: str, value: Any) -> str | None:
        return _match_value_label(self.vlist(role), value)
    def lookup(self, role: str, description: str) -> Any:
        found, v = _find_value_by_text(self.vlist(role), description)
        if found:
            return v
        raise ValueError(f"{description!r} is not a valid option")
    def _coerce_for_role_write(self, ref: tuple[int, int], value: Any) -> Any:
        p = self._spec_prop(ref)
        if p is None:
            return value
        try:
            return coerce_value(p, value, clamp=True)
        except Exception:
            return value
    async def async_set_roles(self, values: Mapping[str, Any]) -> None:
        out: dict[tuple[int, int], Any] = {}
        for role, v in values.items():
            ref = role_ref(self.desc, role)
            if ref is not None:
                out[ref] = self._coerce_for_role_write(ref, v)
        if not out:
            return
        token = self._show_optimistic(out)
        try:
            await self.rt.async_set(self.did, out)
        finally:
            # success: the cache has the written value now; failure: back to what the
            # device has (the error still reaches the caller)
            if token is not None:
                self._end_optimistic(token)
    def _shown(self, ref: tuple[int, int], value: Any, *, coerced: bool = False) -> Any:
        """``value`` as the cache would hold it after the write (same type and units)."""
        p = self._spec_prop(ref)
        if p is None or not getattr(p, "readable", True):
            return value
        try:
            val = value if coerced else self._coerce_for_role_write(ref, value)
            return decode_value(p, val)
        except Exception:
            return value
    def _show_optimistic(self, out: Mapping[tuple[int, int], Any]) -> object | None:
        shown = {
            ref: self._shown(ref, v, coerced=True)
            for ref, v in out.items()
            if ref in self._refs
        }
        if not shown:
            return None
        token = object()
        opt = dict(self._optimistic or {})
        for ref, v in shown.items():
            opt[ref] = (v, token)
        self._optimistic = opt
        self._write_now()
        return token
    def _end_optimistic(self, token: object) -> None:
        opt = self._optimistic
        if not opt:
            return
        left = {ref: hit for ref, hit in opt.items() if hit[1] is not token}
        if len(left) == len(opt):
            return
        self._optimistic = left or None
        self._write_now()
    def _write_now(self) -> None:
        if getattr(self, "hass", None) is None:
            return
        snap = self._state_snapshot()
        if self._last_snap is not None and snap == self._last_snap:
            return
        self._last_snap = snap
        self._safe_write_ha_state()
    async def async_run_action(self, role: str, params: Iterable[Any] = ()) -> Any:
        ref = (getattr(self.desc, "actions", None) or {}).get(role)
        if ref is None:
            return None
        return await self.rt.async_action(self.did, int(ref.siid), int(ref.aiid), tuple(params))
    def action(self, role: str) -> Any:
        return (getattr(self.desc, "actions", None) or {}).get(role)
    def has_action(self, role: str) -> bool:
        return self.action(role) is not None
