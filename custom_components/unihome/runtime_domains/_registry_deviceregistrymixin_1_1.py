from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'registry' == '__init__' else _il.import_module('.registry', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _DeviceRegistryMixinSplitMixin1:
    __slots__ = ()

    @callback
    def _on_ha_reg_updated(self, ev: Any = None) -> None:
        event_type = getattr(ev, "event_type", None)
        data = getattr(ev, "data", None)
        sig_cache = getattr(self, "_dev_reg_sig", None)
        if event_type == "device_registry_updated" and isinstance(data, Mapping):
            dev_id = data.get("device_id")
            if dev_id:
                dev_reg, _ = self._reg_lookups()
                dev_entry = (
                    dev_reg.async_get(dev_id)
                    if dev_reg is not None and callable(getattr(dev_reg, "async_get", None))
                    else None
                )
                idents = getattr(dev_entry, "identifiers", ()) or ()
                uh_dids = [
                    str(ident[1])
                    for ident in idents
                    if isinstance(ident, (tuple, list)) and len(ident) >= 2 and ident[0] == DOMAIN
                ]
                has_ext = any(
                    isinstance(ident, (tuple, list)) and len(ident) >= 2 and ident[0] != DOMAIN
                    for ident in idents
                )
                if uh_dids and not has_ext:
                    idx = getattr(self, "_did_to_dev_id", None)
                    for d in uh_dids:
                        if isinstance(sig_cache, dict):
                            sig_cache.pop(d, None)
                        if isinstance(idx, dict):
                            idx.pop(d, None)
                    if isinstance(idx, dict):
                        self._reg_idx_fp = (-1, None)
                    return
                self._ext_reg_gen = int(getattr(self, "_ext_reg_gen", 0)) + 1
                self._ext_reg_idx = None
                self._ext_reg_idx_fp = None
                idx = getattr(self, "_did_to_dev_id", None)
                if isinstance(idx, dict):
                    gone = [d for d, did_ref in idx.items() if did_ref == dev_id]
                    for d in gone:
                        idx.pop(d, None)
                        if isinstance(sig_cache, dict):
                            sig_cache.pop(d, None)
                    if gone:
                        self._reg_idx_fp = (-1, None)
                elif isinstance(sig_cache, dict):
                    sig_cache.clear()
                return
        self._did_to_dev_id = None
        if sig_cache is not None:
            sig_cache.clear()
        self._ext_reg_gen = int(getattr(self, "_ext_reg_gen", 0)) + 1
        self._ext_reg_idx = None
        self._ext_reg_idx_fp = None
    def _resolve_did_for_reg_entry(self, reg_entry: Any) -> str | None:
        uid = str(getattr(reg_entry, "unique_id", "") or "")
        mgr = getattr(self, "manager", None)
        if uid and mgr is not None:
            ent = (getattr(mgr, "objects", None) or {}).get(uid)
            ent_did = getattr(ent, "did", None)
            if isinstance(ent_did, str) and ent_did:
                return ent_did
            descs = getattr(mgr, "descs", None) or {}
            best_did: str | None = None
            for cand in descs:
                if uid.startswith(f"{cand}_") and (best_did is None or len(cand) > len(best_did)):
                    best_did = cand
            if best_did is not None:
                return best_did
        dev_id = getattr(reg_entry, "device_id", None)
        if dev_id:
            dev_reg, _ = self._reg_lookups()
            if dev_reg is not None and callable(getattr(dev_reg, "async_get", None)):
                ha_dev = dev_reg.async_get(dev_id)
                for ident in getattr(ha_dev, "identifiers", ()) or ():
                    if isinstance(ident, tuple) and len(ident) == 2 and ident[0] == DOMAIN:
                        return str(ident[1])
        return None
    async def _async_refresh_enabled_device(self, did: str) -> None:
        if getattr(self, "_stopped", False) or did in self.excluded:
            return
        try:
            await self.hub.refresh(did)
        except Exception as err:
            _base.rt._LOG.debug("post-enable refresh of %s failed: %s", did, type(err).__name__)
        else:
            self._notify(did, "prop", None)
    @callback
    def _on_entity_reg_updated(self, ev: Any = None) -> None:
        if getattr(self, "_stopped", False):
            return
        data = getattr(ev, "data", None)
        if not isinstance(data, Mapping) or data.get("action") != "update":
            return
        changes = data.get("changes")
        if not isinstance(changes, Mapping) or "disabled_by" not in changes:
            return
        entity_id = data.get("entity_id")
        if not entity_id:
            return
        reg = self._ent_reg_lookup()
        reg_entry = reg.async_get(entity_id) if reg is not None else None
        if reg_entry is None or getattr(reg_entry, "platform", None) != DOMAIN:
            return
        did = self._resolve_did_for_reg_entry(reg_entry)
        if not did or did in self.excluded:
            return
        mgr = getattr(self, "manager", None)
        inv_did = getattr(mgr, "invalidate_did_reg_cache", None)
        if callable(inv_did):
            inv_did(did)
        loop = getattr(getattr(self, "hass", None), "loop", None)
        if getattr(self, "_panel_subs", None) and loop is not None:
            state_only = getattr(self, "_dirty_state_only", None)
            if state_only is not None:
                state_only.discard(did)
            self._dirty.add(did)
            if self._flush_handle is None:
                self._flush_handle = loop.call_later(PUSH_COALESCE_S, self._flush_panel)
        if getattr(reg_entry, "disabled_by", None) is None:
            handles = getattr(self, "_enable_refresh_handles", None)
            if handles is None:
                handles = self._enable_refresh_handles = {}
            prev = handles.pop(did, None)
            if prev is not None:
                prev.cancel()
            if loop is not None and callable(getattr(loop, "call_later", None)):
                def _fire() -> None:
                    handles.pop(did, None)
                    self._spawn(self._async_refresh_enabled_device(did))
                handles[did] = loop.call_later(0.5, _fire)
            else:
                self._spawn(self._async_refresh_enabled_device(did))
    def _invalidate_reg_cache(self) -> None:
        self._invalidate_vrf_group_cache()
        self._did_to_dev_id = None
        self._ext_reg_gen = int(getattr(self, "_ext_reg_gen", 0)) + 1
        self._ext_reg_idx = None
        self._ext_reg_idx_fp = None
        mgr = getattr(self, "manager", None)
        inv = getattr(mgr, "invalidate_reg_cache", None)
        if callable(inv):
            inv()
    def _reg_lookups(self) -> tuple[Any, Any]:
        try:
            from homeassistant.helpers import area_registry as ar
            from homeassistant.helpers import device_registry as dr

            return dr.async_get(self.hass), ar.async_get(self.hass)
        except Exception:
            return None, None
    def _ent_reg_lookup(self) -> Any:
        try:
            from homeassistant.helpers import entity_registry as er

            return er.async_get(self.hass)
        except Exception:
            return None
    def _rebuild_dev_index(self, dev_reg: Any, devices_map: Any = None) -> dict[str, str]:
        idx: dict[str, str] = {}
        entry_id = getattr(self.entry, "entry_id", None)
        for d in _util.iter_device_entries(dev_reg):
            dev_id = getattr(d, "id", None)
            if not dev_id:
                continue
            own_entry = bool(entry_id and entry_id in _util.device_config_entry_ids(d))
            for ident in getattr(d, "identifiers", ()) or ():
                if isinstance(ident, tuple) and len(ident) == 2 and ident[0] == DOMAIN:
                    if own_entry:
                        idx[ident[1]] = dev_id
                    else:
                        idx.setdefault(ident[1], dev_id)
        self._did_to_dev_id = idx
        self._reg_idx_src = dev_reg
        dm = devices_map if devices_map is not None else getattr(dev_reg, "devices", None)
        self._reg_idx_fp = (len(dm), next(reversed(dm), None) if dm else None) if isinstance(dm, Mapping) else None
        return idx
    def _lookup_ha_device(self, dev_reg: Any, did: str) -> Any:
        if dev_reg is None:
            return None
        if callable(getattr(dev_reg, "async_get_device_by_identifier", None)) or callable(
            getattr(dev_reg, "async_get_devices", None)
        ):
            return _base.rt.get_device_by_did(dev_reg, did, getattr(self.entry, "entry_id", None))
        devices_map = getattr(dev_reg, "devices", None)
        if (
            not isinstance(devices_map, Mapping)
            or "async_get_device" in getattr(dev_reg, "__dict__", {})
        ):
            return _base.rt.get_device_by_did(dev_reg, did, getattr(self.entry, "entry_id", None))
        fp = (len(devices_map), next(reversed(devices_map), None) if devices_map else None)
        idx = self._did_to_dev_id
        if idx is None or self._reg_idx_src is not dev_reg or self._reg_idx_fp != fp:
            idx = self._rebuild_dev_index(dev_reg, devices_map)
        dev_id = idx.get(did)
        if dev_id is None:
            return None
        get_dev = getattr(dev_reg, "async_get", None)
        ha_dev = get_dev(dev_id) if callable(get_dev) else devices_map.get(dev_id)
        if ha_dev is None:
            idx = self._rebuild_dev_index(dev_reg, devices_map)
            dev_id = idx.get(did)
            if dev_id is None:
                return None
            return get_dev(dev_id) if callable(get_dev) else devices_map.get(dev_id)
        return ha_dev
    def _reg_name_and_room(
        self,
        did: str,
        info: Any,
        *,
        _dev_reg: Any = None,
        _area_reg: Any = None,
    ) -> tuple[str, str | None]:
        """Resolve user-customized HA device name and area name without exposing registry IDs."""
        name = (getattr(info, "name", None) or getattr(info, "model", None) or did)
        room = _base.rt.room_of(info)
        dev_reg = _dev_reg
        area_reg = _area_reg
        if dev_reg is None:
            dev_reg, area_reg = self._reg_lookups()
        if dev_reg is not None:
            try:
                ha_dev = self._lookup_ha_device(dev_reg, did)
                if ha_dev is not None:
                    custom = (getattr(ha_dev, "name_by_user", None) or "").strip()
                    if custom:
                        name = custom
                    area_id = getattr(ha_dev, "area_id", None)
                    if area_id and area_reg is not None:
                        get_area = getattr(area_reg, "async_get_area", None)
                        area = get_area(area_id) if callable(get_area) else None
                        if area is None:
                            areas = getattr(area_reg, "areas", None)
                            area = areas.get(area_id) if isinstance(areas, Mapping) else None
                        aname = getattr(area, "name", None) if area is not None else None
                        if aname:
                            room = str(aname)
            except Exception:
                pass
        return str(name), room
    def rooms(self) -> list[str]:
        active = [d for d in self.hub.devices.values() if d.did not in self.excluded]
        dev_reg, area_reg = self._reg_lookups()
        rooms = {
            r
            for r in (
                self._reg_name_and_room(d.did, d, _dev_reg=dev_reg, _area_reg=area_reg)[1]
                for d in active
            )
            if r
        }
        for row in self._bridged_ha_cache.values():
            if not row.get("excluded") and row.get("room"):
                rooms.add(str(row["room"]))
        if not self.hub.devices and self.account is not None:
            rooms |= set(self.account.summary().get("rooms") or ())
        return sorted(rooms)
    def _home_overrides(self) -> dict[str, str]:
        if getattr(self, "entry", None) is None:
            return {}
        raw = self.option("device_homes")
        if not isinstance(raw, Mapping):
            return {}
        return {
            str(k).strip(): str(v).strip()
            for k, v in raw.items()
            if str(k).strip() and str(v or "").strip()
        }
    def _home_lookup_maps(
        self,
        rows: Iterable[Mapping[str, Any]] = (),
        *,
        overrides: Mapping[str, str] | None = None,
    ) -> tuple[dict[str, set[str]], dict[str, set[str]], set[str]]:
        """Build ``(exact_room_to_homes, folded_room_to_homes, known_homes)``."""
        exact: dict[str, set[str]] = {}
        folded: dict[str, set[str]] = {}
        known_homes: set[str] = set()

        def _add(room: str, home: str) -> None:
            r_s = str(room or "").strip()
            h_s = str(home or "").strip()
            if not h_s:
                return
            known_homes.add(h_s)
            if r_s:
                exact.setdefault(r_s, set()).add(h_s)
                folded.setdefault(r_s.casefold(), set()).add(h_s)

        acct = getattr(self, "account", None)
        if acct is not None:
            kr_fn = getattr(acct, "known_rooms", None)
            if callable(kr_fn):
                for rname, hname in kr_fn() or ():
                    _add(str(rname or ""), str(hname or ""))
            data = getattr(acct, "data", None)
            if isinstance(data, Mapping):
                for h_row in data.get("homes") or ():
                    if isinstance(h_row, Mapping):
                        hname = str(h_row.get("name") or "").strip()
                        if hname:
                            known_homes.add(hname)

        has_rows = False
        for row in rows:
            has_rows = True
            if not isinstance(row, Mapping):
                continue
            _add(str(row.get("room") or ""), str(row.get("home") or ""))

        if not has_rows:
            hub = getattr(self, "hub", None)
            devs = getattr(hub, "devices", None)
            if isinstance(devs, Mapping):
                for dev in devs.values():
                    extra = getattr(dev, "extra", None)
                    hname = (
                        str(extra.get("home") or extra.get("home_name") or "").strip()
                        if isinstance(extra, Mapping)
                        else ""
                    )
                    _add(str(_base.rt.room_of(dev) or ""), hname)

        ovr = overrides if overrides is not None else self._home_overrides()
        for h_val in ovr.values():
            h_s = str(h_val or "").strip()
            if h_s:
                known_homes.add(h_s)

        return exact, folded, known_homes
    def _resolve_device_home(
        self,
        did: str,
        room: str | None,
        base_home: str = "",
        *,
        overrides: Mapping[str, str] | None = None,
        room_homes: tuple[dict[str, set[str]], dict[str, set[str]], set[str]] | None = None,
    ) -> str:
        """Resolve effective home: explicit override -> device home -> unambiguous room/single-home inference."""
        ovr = overrides if overrides is not None else self._home_overrides()
        ov = str(ovr.get(did) or "").strip()
        if ov:
            return ov
        bh = str(base_home or "").strip()
        if bh:
            return bh
        r_s = str(room or "").strip()
        if not r_s:
            return ""
        exact, folded, known_homes = room_homes if room_homes is not None else self._home_lookup_maps(overrides=ovr)
        hits = exact.get(r_s)
        if hits:
            return next(iter(hits)) if len(hits) == 1 else ""
        fhits = folded.get(r_s.casefold())
        if fhits:
            return next(iter(fhits)) if len(fhits) == 1 else ""
        if len(known_homes) == 1:
            return next(iter(known_homes))
        return ""
    def resolve_device_home_for_did(
        self,
        did: str,
        room: str | None = None,
        *,
        _home_overrides: Mapping[str, str] | None = None,
        _room_homes: tuple[dict[str, set[str]], dict[str, set[str]], set[str]] | None = None,
        _dev_reg: Any = None,
        _area_reg: Any = None,
    ) -> str:
        """Resolve effective home for ``did`` using current options, registry area, and account rooms."""
        hub = getattr(self, "hub", None)
        info = hub.device(did) if did and hub is not None and callable(getattr(hub, "device", None)) else None
        extra = getattr(info, "extra", None) if info is not None else None
        base_home = str(extra.get("home") or extra.get("home_name") or "").strip() if isinstance(extra, Mapping) else ""
        eff_room = str(room).strip() if room is not None else ""
        if room is None:
            if info is not None:
                eff_room = str(
                    self._reg_name_and_room(did, info, _dev_reg=_dev_reg, _area_reg=_area_reg)[1] or ""
                ).strip()
            else:
                cached = getattr(self, "_bridged_ha_cache", None)
                crow = cached.get(did) if isinstance(cached, Mapping) else None
                if isinstance(crow, Mapping):
                    ha_dev_id = str(crow.get("ha_device_id") or "").strip()
                    if ha_dev_id:
                        dev_reg, area_reg = (
                            (_dev_reg, _area_reg)
                            if (_dev_reg is not None or _area_reg is not None)
                            else self._reg_lookups()
                        )
                        ha_dev = (
                            dev_reg.async_get(ha_dev_id)
                            if dev_reg is not None and callable(getattr(dev_reg, "async_get", None))
                            else None
                        )
                        area_id = getattr(ha_dev, "area_id", None) if ha_dev is not None else None
                        if area_id and area_reg is not None:
                            get_area = getattr(area_reg, "async_get_area", None)
                            area = get_area(area_id) if callable(get_area) else None
                            if area is None and isinstance(getattr(area_reg, "areas", None), Mapping):
                                area = area_reg.areas.get(area_id)
                            eff_room = str(getattr(area, "name", None) or "").strip()
                    if not eff_room:
                        eff_room = str(crow.get("room") or "").strip()
        resolved = self._resolve_device_home(
            did,
            eff_room,
            base_home,
            overrides=_home_overrides,
            room_homes=_room_homes,
        )
        cached = getattr(self, "_bridged_ha_cache", None)
        if did and isinstance(cached, Mapping) and did in cached and isinstance(cached[did], dict):
            if resolved:
                cached[did]["home"] = resolved
            else:
                cached[did].pop("home", None)
        return resolved
    def resolve_devices_home_batch(self, items: Sequence[tuple[str, str | None]]) -> list[str]:
        """Resolve effective homes for selected ``(did, room)`` pairs building room/home maps at most once."""
        if not items:
            return []
        ovr = self._home_overrides()
        dev_reg, area_reg = self._reg_lookups()
        room_homes: tuple[dict[str, set[str]], dict[str, set[str]], set[str]] | None = None
        out: list[str] = []
        hub = getattr(self, "hub", None)
        dev_fn = getattr(hub, "device", None) if hub is not None else None
        cached = getattr(self, "_bridged_ha_cache", None)

        def _ensure_room_homes() -> tuple[dict[str, set[str]], dict[str, set[str]], set[str]]:
            nonlocal room_homes
            if room_homes is None:
                room_homes = self._home_lookup_maps(overrides=ovr)
            return room_homes

        for raw_did, raw_room in items:
            did = str(raw_did or "").strip()
            if did and did in ovr:
                resolved = str(ovr[did] or "").strip()
                if resolved and isinstance(cached, Mapping) and did in cached and isinstance(cached[did], dict):
                    cached[did]["home"] = resolved
                out.append(resolved)
                continue
            info = dev_fn(did) if (did and callable(dev_fn)) else None
            extra = getattr(info, "extra", None) if info is not None else None
            base_home = (
                str(extra.get("home") or extra.get("home_name") or "").strip()
                if isinstance(extra, Mapping)
                else ""
            )
            if base_home:
                if did and isinstance(cached, Mapping) and did in cached and isinstance(cached[did], dict):
                    cached[did]["home"] = base_home
                out.append(base_home)
                continue
            eff_room = str(raw_room).strip() if raw_room is not None else ""
            if raw_room is None and info is not None:
                eff_room = str(
                    self._reg_name_and_room(did, info, _dev_reg=dev_reg, _area_reg=area_reg)[1] or ""
                ).strip()
            elif raw_room is None and did and isinstance(cached, Mapping):
                crow = cached.get(did)
                if isinstance(crow, Mapping):
                    eff_room = str(crow.get("room") or "").strip()
            if not eff_room:
                if did and isinstance(cached, Mapping) and did in cached and isinstance(cached[did], dict):
                    cached[did].pop("home", None)
                out.append("")
                continue
            rh = _ensure_room_homes()
            out.append(
                self.resolve_device_home_for_did(
                    did,
                    room=eff_room,
                    _home_overrides=ovr,
                    _room_homes=rh,
                    _dev_reg=dev_reg,
                    _area_reg=area_reg,
                )
            )
        return out
    def value(self, did: str, siid: int, piid: int) -> Any:
        hub = self.hub
        cv = getattr(hub, "cached_value", None)
        if cv is not None and "cached" not in getattr(hub, "__dict__", {}):
            return cv(did, siid, piid)
        pv = hub.cached(sa.prop_key(did, siid, piid))
        return None if pv is None else pv.value
    def available(self, did: str) -> bool:
        healer = getattr(self, "_mesh_self_healer", None)
        if healer is not None and healer.is_pending_reset_did(did):
            return False
        info = self.hub.device(did)
        if info is None:
            return False
        # Proxy devices (proxy.*) do not keep persistent cloud/hub sessions;
        # real online status is respected for all other devices including blt.*.
        return info.online is not False or did.startswith("proxy.")
    def value_list(self, did: str, siid: int, piid: int) -> list[tuple[Any, str]]:
        spec = self.hub.spec_for(did)
        p = spec.prop(siid, piid) if spec is not None else None
        if p is None:
            return []
        return [(i.value, i.description) for i in p.value_list]
    async def async_set(self, did: str, values: Mapping[tuple[int, int], Any]) -> None:
        from unihome.core.types import is_write_ok

        try:
            res = await self.hub.set_props(did, dict(values))
        except Exception as e:
            raise HomeAssistantError(f"UniHome: set failed on {did}: {e}") from e
        bad = [r for r in res if not is_write_ok(getattr(r, "code", 0))]
        ok_keys = tuple(
            (r.key.siid, r.key.piid)
            for r in res
            if is_write_ok(getattr(r, "code", 0)) and getattr(r, "key", None) is not None
        )
        if not ok_keys and res and not bad:
            ok_keys = tuple(values)
        if ok_keys:
            self._notify_props_batch(did, ok_keys)
        if not bad and res:
            healer = getattr(self, "_mesh_self_healer", None)
            if healer is not None and getattr(healer, "_pending_reset_macs", None):
                healer.note_live_device_activity(did=did, source="user_write")
            reads = getattr(getattr(self, "supervisor", None), "reads", None)
            note = getattr(reads, "note_push", None)
            if callable(note):
                note(did)
            self.schedule_vrf_write_confirm(did, values)
        if bad or not res:
            code = bad[0].code if bad else -1
            raise HomeAssistantError(f"UniHome: device {did} rejected the write (code {code})")
    def _cached_integration_version(self) -> str:
        """Return cached manifest version without synchronous file I/O on the event loop."""
        ver = _base.rt._INTEGRATION_VERSION
        if ver is not None:
            self._cached_version = ver
            return ver
        cached = getattr(self, "_cached_version", None)
        if cached is not None:
            return cached
        if _base.rt._STALE_INTEGRATION_VERSION is not None:
            return _base.rt._STALE_INTEGRATION_VERSION
        hass = getattr(self, "hass", None)
        if not getattr(self, "_stopped", False) and callable(getattr(hass, "async_add_executor_job", None)):
            try:
                _base.rt.asyncio.get_running_loop()
            except RuntimeError:
                pass
            else:
                self._spawn(_util.run_blocking(hass, _base.rt.integration_version), name="unihome_warm_version")
        return "0"
    async def async_action(self, did: str, siid: int, aiid: int, params: tuple = ()) -> Any:
        try:
            return await self.hub.action(did, siid, aiid, params)
        except Exception as e:
            raise HomeAssistantError(f"UniHome: action {siid}.{aiid} failed on {did}: {e}") from e
    # ---------------------------------------------------------------- areas

    def _parent_device_id(self, info: Any, _seen: set[str] | None = None) -> str | None:
        p_did = getattr(info, "parent_did", None)
        if not p_did or p_did == info.did or p_did in self.excluded or self.hub.device(p_did) is None:
            return None
        from homeassistant.helpers import device_registry as dr

        dev_reg = dr.async_get(self.hass)
        parent_entry = self._lookup_ha_device(dev_reg, p_did)
        if parent_entry is None:
            seen = (_seen or set()) | {info.did}
            if p_did not in seen:
                parent = self.hub.device(p_did)
                if parent is not None:
                    parent_entry = self.async_register_device(parent, _seen=seen)
        return getattr(parent_entry, "id", None)
    def _device_reg_fields(self, info: Any) -> tuple[str, str | None, str, str | None, str | None, str | None]:
        raw_mfg = (getattr(info, "extra", None) or {}).get("manufacturer")
        mfg = str(raw_mfg).strip() if raw_mfg and str(raw_mfg).strip() else _base.rt.manufacturer(info.model)
        pname = self.product_name(info.model)
        dev_model = f"{pname} ({info.model})" if pname and info.model and pname != info.model else (info.model or None)
        eff_name = info.name or info.model or info.did
        return eff_name, dev_model, mfg, _base.rt.sw_version(info), _base.rt.room_of(info), getattr(info, "parent_did", None)
