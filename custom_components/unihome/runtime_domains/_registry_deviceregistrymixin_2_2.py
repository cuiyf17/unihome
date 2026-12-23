from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'registry' == '__init__' else _il.import_module('.registry', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _DeviceRegistryMixinSplitMixin2:
    __slots__ = ()

    def _device_info_kwargs(
        self,
        info: Any,
        _seen: set[str] | None = None,
        _fields: tuple[str, str | None, str, str | None, str | None, str | None] | None = None,
    ) -> dict[str, Any]:
        """Build kwargs for HA's ``DeviceInfo`` and ``async_get_or_create``."""
        eff_name, dev_model, mfg, sw, room, _parent_did = (
            _fields if _fields is not None else self._device_reg_fields(info)
        )
        kw: dict[str, Any] = {
            "identifiers": {(DOMAIN, info.did)},
            "name": eff_name,
            "model": dev_model,
            "manufacturer": mfg,
            "configuration_url": _base.rt._CONFIGURATION_URL,
        }
        if sw:
            kw["sw_version"] = sw
        if room:
            kw["suggested_area"] = room
        via_id = self._parent_device_id(info, _seen=_seen)
        if via_id:
            kw["via_device_id"] = via_id
        return kw
    def device_info(self, info: Any, _seen: set[str] | None = None) -> Any:
        """Build the HA DeviceInfo entry for ``info``."""
        from homeassistant.helpers.device_registry import DeviceInfo

        return DeviceInfo(**self._device_info_kwargs(info, _seen=_seen))
    def _inherited_entity_area_id(self, device_id: str) -> str | None:
        try:
            from homeassistant.helpers import entity_registry as er

            ent_reg = er.async_get(self.hass)
            entries_fn = getattr(er, "async_entries_for_device", None)
            if ent_reg is None or not callable(entries_fn):
                return None
            try:
                entries = entries_fn(ent_reg, device_id, include_disabled_entities=True)
            except TypeError:
                entries = entries_fn(ent_reg, device_id)
        except Exception:
            return None
        fallback: str | None = None
        for entry in entries or ():
            aid = getattr(entry, "area_id", None)
            if isinstance(aid, str) and aid.strip():
                if getattr(entry, "disabled_by", None) is None:
                    return aid
                if fallback is None:
                    fallback = aid
        return fallback
    def _migrate_legacy_homeconnect_device(self, dev_reg: Any, info: Any) -> Any:
        """Migrate a MAC/IP-keyed ``homeconnect:`` HA device and its entities in place to ``info.did``."""
        cands: list[str] = []
        mac_col = _util.norm_mac_colon(getattr(info, "mac", "") or "")
        if mac_col:
            cands.append(f"homeconnect:{mac_col}")
        ip_s = str(getattr(info, "ip", "") or "").strip()
        if ip_s:
            cands.append(f"homeconnect:{ip_s}")
        for legacy_did in cands:
            if not legacy_did or legacy_did == info.did or legacy_did in self.hub.devices:
                continue
            legacy_dev = self._lookup_ha_device(dev_reg, legacy_did)
            if legacy_dev is None:
                continue
            upd_dev = getattr(dev_reg, "async_update_device", None)
            if not callable(upd_dev):
                continue
            ent_reg = self._ent_reg_lookup()
            if ent_reg is not None and callable(getattr(ent_reg, "async_update_entity", None)):
                try:
                    from homeassistant.helpers import entity_registry as er

                    entries = er.async_entries_for_device(ent_reg, legacy_dev.id, include_disabled_entities=True)
                except Exception:
                    entries = ()
                old_pfx = f"{legacy_did}_"
                new_pfx = f"{info.did}_"
                for ent in entries or ():
                    if getattr(ent, "platform", None) != DOMAIN:
                        continue
                    uid = str(getattr(ent, "unique_id", "") or "")
                    if not uid.startswith(old_pfx):
                        continue
                    new_uid = new_pfx + uid[len(old_pfx):]
                    if hasattr(ent_reg, "async_get_entity_id") and ent_reg.async_get_entity_id(
                        getattr(ent, "domain", ""), DOMAIN, new_uid
                    ):
                        continue
                    with contextlib.suppress(Exception):
                        ent_reg.async_update_entity(ent.entity_id, new_unique_id=new_uid)
            idents = set(getattr(legacy_dev, "identifiers", ()) or ())
            new_idents = {
                (info.did if (isinstance(item, (tuple, list)) and len(item) >= 2 and item[0] == DOMAIN and item[1] == legacy_did) else item)
                if not (isinstance(item, (tuple, list)) and len(item) >= 2 and item[0] == DOMAIN and item[1] == legacy_did)
                else (DOMAIN, info.did, *item[2:])
                for item in idents
            }
            new_idents.add((DOMAIN, info.did))
            with contextlib.suppress(Exception):
                migrated = upd_dev(legacy_dev.id, new_identifiers=new_idents)
                self._invalidate_reg_cache()
                return migrated or legacy_dev
        return None
    def _get_external_reg_index(
        self, dev_reg: Any
    ) -> tuple[dict[str, list[tuple[int, Any]]], dict[str, list[tuple[int, Any]]], dict[str, list[tuple[int, Any]]]] | None:
        devices_map = getattr(dev_reg, "devices", None)
        if not isinstance(devices_map, Mapping):
            return None
        if getattr(self, "_unsubs", None):
            fp: Any = (id(dev_reg), "gen", int(getattr(self, "_ext_reg_gen", 0)))
        else:
            fp = (
                id(dev_reg),
                tuple(
                    (
                        id(d),
                        getattr(d, "area_id", None),
                        getattr(d, "name_by_user", None),
                        getattr(d, "disabled_by", None),
                    )
                    for d in _util.iter_device_entries(dev_reg)
                    if not any(
                        isinstance(i, (tuple, list)) and len(i) >= 2 and i[0] == DOMAIN
                        for i in (getattr(d, "identifiers", ()) or ())
                    )
                ),
            )
        if getattr(self, "_ext_reg_idx_fp", None) == fp:
            cached_idx = getattr(self, "_ext_reg_idx", None)
            if cached_idx is not None:
                return cached_idx
        by_ident: dict[str, list[tuple[int, Any]]] = {}
        by_mac: dict[str, list[tuple[int, Any]]] = {}
        by_vib: dict[str, list[tuple[int, Any]]] = {}
        for ord_idx, d in enumerate(_util.iter_device_entries(dev_reg)):
            pairs = [
                (item[0], item[1])
                for item in (getattr(d, "identifiers", ()) or ())
                if isinstance(item, (tuple, list)) and len(item) >= 2
            ]
            if any(ns == DOMAIN for ns, _ in pairs):
                continue
            item_entry = (ord_idx, d)
            for _ns, ident in pairs:
                ident_low = str(ident or "").strip().lower()
                if not ident_low:
                    continue
                by_ident.setdefault(ident_low, []).append(item_entry)
                norm_i = ident_low.replace(":", "").replace("-", "")
                if norm_i != ident_low:
                    by_ident.setdefault(norm_i, []).append(item_entry)
            for conn in getattr(d, "connections", ()) or ():
                if isinstance(conn, (tuple, list)) and len(conn) >= 2 and conn[0] == "mac":
                    cmac = _util.norm_mac_colon(str(conn[1] or ""))
                    if cmac:
                        by_mac.setdefault(cmac, []).append(item_entry)
            d_mod = str(getattr(d, "model", None) or "").strip().lower()
            if len(d_mod) >= 4:
                by_vib.setdefault(d_mod, []).append(item_entry)
        idx = (by_ident, by_mac, by_vib)
        self._ext_reg_idx = idx
        self._ext_reg_idx_fp = fp
        return idx
    def _find_matching_external_ha_device(self, dev_reg: Any, info: Any) -> Any:
        """Find an external non-UniHome HA device matching *info* by identifier, MAC, or 1:1 VIB."""
        extra = getattr(info, "extra", None) or {}
        want_ids: set[str] = set()
        want_ha_id = ""
        if isinstance(extra, Mapping) and extra.get("ha_id"):
            raw_ha = str(extra["ha_id"]).strip().lower()
            if raw_ha:
                want_ha_id = raw_ha
                want_ids.add(raw_ha)
                want_ids.add(raw_ha.replace(":", "").replace("-", ""))
        if ":" in info.did:
            suf = info.did.split(":", 1)[1].strip()
            suf_low = suf.lower()
            if suf_low:
                want_ids.add(suf_low)
                want_ids.add(suf_low.replace(":", "").replace("-", ""))
                if not want_ha_id and not _util.norm_mac_colon(suf) and "." not in suf and ":" not in suf:
                    want_ha_id = suf_low
        want_mac = _util.norm_mac_colon(getattr(info, "mac", "") or "")
        if not want_mac and ":" in info.did:
            want_mac = _util.norm_mac_colon(info.did.split(":", 1)[1].strip())
        want_vib = str(extra.get("vib") or "").strip().lower() if isinstance(extra, Mapping) else ""
        if want_vib in ("hc", "lan", ""):
            want_vib = ""
        if not want_ids and not want_mac and len(want_vib) < 4:
            return None
        if not want_ids and len(want_vib) < 4 and want_mac:
            get_devs = getattr(dev_reg, "async_get_devices", None)
            if callable(get_devs):
                try:
                    cands = get_devs(connections={("mac", want_mac)})
                except TypeError:
                    cands = None
                if cands is not None:
                    for d in cands:
                        if getattr(d, "disabled_by", None) is not None:
                            continue
                        if any(
                            isinstance(item, (tuple, list)) and len(item) >= 2 and item[0] == DOMAIN
                            for item in (getattr(d, "identifiers", ()) or ())
                        ):
                            continue
                        return d
                    return None
        want_mfg = str(extra.get("manufacturer") or "").strip().lower() if isinstance(extra, Mapping) else ""

        vib_matches: list[Any] = []
        ext_idx = self._get_external_reg_index(dev_reg)
        if ext_idx is not None:
            by_ident, by_mac, by_vib = ext_idx
            direct_hits: list[tuple[int, Any]] = []
            for wid in want_ids:
                for pair in by_ident.get(wid, ()):
                    if getattr(pair[1], "disabled_by", None) is None:
                        direct_hits.append(pair)
            if want_mac:
                for pair in by_mac.get(want_mac, ()):
                    if getattr(pair[1], "disabled_by", None) is None:
                        direct_hits.append(pair)
            if direct_hits:
                return min(direct_hits, key=lambda pair: pair[0])[1]
            if want_vib and len(want_vib) >= 4:
                for _, d in by_vib.get(want_vib, ()):
                    if getattr(d, "disabled_by", None) is not None:
                        continue
                    d_mfg = str(getattr(d, "manufacturer", None) or "").strip().lower()
                    if not want_mfg or not d_mfg or d_mfg == want_mfg:
                        vib_matches.append(d)
        else:
            for d in _util.iter_device_entries(dev_reg):
                if getattr(d, "disabled_by", None) is not None:
                    continue
                pairs = [
                    (item[0], item[1])
                    for item in (getattr(d, "identifiers", ()) or ())
                    if isinstance(item, (tuple, list)) and len(item) >= 2
                ]
                if any(ns == DOMAIN for ns, _ in pairs):
                    continue
                for _ns, ident in pairs:
                    ident_low = str(ident or "").strip().lower()
                    if not ident_low:
                        continue
                    if ident_low in want_ids or ident_low.replace(":", "").replace("-", "") in want_ids:
                        return d
                if want_mac:
                    for conn in getattr(d, "connections", ()) or ():
                        if isinstance(conn, (tuple, list)) and len(conn) >= 2 and conn[0] == "mac":
                            if _util.norm_mac_colon(str(conn[1] or "")) == want_mac:
                                return d
                if want_vib and len(want_vib) >= 4:
                    d_mod = str(getattr(d, "model", None) or "").strip().lower()
                    d_mfg = str(getattr(d, "manufacturer", None) or "").strip().lower()
                    if d_mod == want_vib and (not want_mfg or not d_mfg or d_mfg == want_mfg):
                        vib_matches.append(d)

        if len(vib_matches) != 1:
            return None
        cand = vib_matches[0]
        if want_vib:
            native_vib_count = 0
            for hub_dev in (getattr(self.hub, "devices", None) or {}).values():
                h_extra = getattr(hub_dev, "extra", None)
                h_vib = str(h_extra.get("vib") or "").strip().lower() if isinstance(h_extra, Mapping) else ""
                if not h_vib:
                    h_mod = str(getattr(hub_dev, "model", None) or "").strip().lower()
                    if "." in h_mod:
                        h_vib = h_mod.rsplit(".", 1)[-1].strip()
                if h_vib == want_vib:
                    native_vib_count += 1
                    if native_vib_count > 1:
                        return None
        if want_mac:
            for conn in getattr(cand, "connections", ()) or ():
                if isinstance(conn, (tuple, list)) and len(conn) >= 2 and conn[0] == "mac":
                    cand_mac = _util.norm_mac_colon(str(conn[1] or ""))
                    if cand_mac and cand_mac != want_mac:
                        return None
        if want_ha_id:
            for item in getattr(cand, "identifiers", ()) or ():
                if not isinstance(item, (tuple, list)) or len(item) < 2:
                    continue
                ident_s = str(item[1] or "").strip()
                ident_low = ident_s.lower()
                if (
                    ident_low
                    and not _util.norm_mac_colon(ident_s)
                    and "." not in ident_s
                    and ":" not in ident_s
                    and ident_low not in want_ids
                    and ident_low.replace(":", "").replace("-", "") not in want_ids
                ):
                    return None
        return cand
    @callback
    def async_register_device(self, info: Any, _seen: set[str] | None = None) -> Any:
        """Create / update the HA device; the cloud room becomes its area if it has none."""
        from homeassistant.helpers import area_registry as ar
        from homeassistant.helpers import device_registry as dr
        from unihome.core.hub import is_placeholder_model, is_placeholder_name

        dev_reg = dr.async_get(self.hass)
        if info.parent_did and info.parent_did != info.did and info.parent_did not in self.excluded:
            parent = self.hub.device(info.parent_did)
            seen = (_seen or set()) | {info.did}
            if parent is not None and info.parent_did not in seen and self._lookup_ha_device(dev_reg, parent.did) is None:
                self.async_register_device(parent, _seen=seen)
        existing = self._lookup_ha_device(dev_reg, info.did)
        if existing is None and getattr(info, "protocol", None) == "homeconnect":
            existing = self._migrate_legacy_homeconnect_device(dev_reg, info)
        if existing is not None:
            # Never let a fast-connecting local transport's placeholder ("BLE 2038", "miot.ble.2038")
            # clobber an existing real name/model in HA's persistent device registry;
            # hydrate the in-memory Hub info instead until cloud/hub sends an updated real value.
            if (
                existing.name
                and not is_placeholder_name(existing.name, did=info.did, model=existing.model or "")
                and is_placeholder_name(info.name, did=info.did, model=info.model)
            ):
                info.name = existing.name
            if (
                existing.model
                and not is_placeholder_model(existing.model)
                and is_placeholder_model(info.model)
            ):
                ex_m = existing.model
                if ex_m.endswith(")") and " (" in ex_m:
                    inner = ex_m.rsplit(" (", 1)[-1][:-1].strip()
                    if "." in inner and " " not in inner:
                        ex_m = inner
                info.model = ex_m
        fields = self._device_reg_fields(info)
        eff_name, dev_model, mfg, sw, room, parent_did = fields
        entry_id = self.entry.entry_id
        sig = (entry_id, eff_name, dev_model, mfg, sw, room, parent_did)
        sig_cache = getattr(self, "_dev_reg_sig", None)
        if sig_cache is None:
            sig_cache = self._dev_reg_sig = {}
        cached_hit = existing is not None and sig_cache.get(info.did) == sig
        if cached_hit and getattr(existing, "area_id", None):
            return existing
        if cached_hit:
            dev = existing
        else:
            kw = self._device_info_kwargs(info, _seen=_seen, _fields=fields)
            kw.pop("suggested_area", None)
            dev = dev_reg.async_get_or_create(config_entry_id=entry_id, **kw)
            if (
                dev is not None
                and getattr(dev, "id", None)
                and self._did_to_dev_id is not None
                and self._reg_idx_src is dev_reg
            ):
                devices_map = getattr(dev_reg, "devices", None)
                if isinstance(devices_map, Mapping):
                    self._did_to_dev_id[info.did] = dev.id
                    self._reg_idx_fp = (len(devices_map), next(reversed(devices_map), None) if devices_map else None)
        if dev is not None and (not dev.area_id or not getattr(dev, "name_by_user", None)):
            ext_dev = self._find_matching_external_ha_device(dev_reg, info)
            if ext_dev is not None:
                upd: dict[str, Any] = {}
                if not dev.area_id and getattr(ext_dev, "area_id", None):
                    upd["area_id"] = ext_dev.area_id
                if not getattr(dev, "name_by_user", None) and getattr(ext_dev, "name_by_user", None):
                    upd["name_by_user"] = ext_dev.name_by_user
                if upd and callable(getattr(dev_reg, "async_update_device", None)):
                    dev = dev_reg.async_update_device(dev.id, **upd) or dev
        if dev is not None and not dev.area_id:
            if room:
                area = ar.async_get(self.hass).async_get_or_create(room)
                dev = dev_reg.async_update_device(dev.id, area_id=area.id) or dev
            else:
                ent_area_id = self._inherited_entity_area_id(dev.id)
                if ent_area_id:
                    dev = dev_reg.async_update_device(dev.id, area_id=ent_area_id) or dev
                elif getattr(self, "entry", None) is not None and self.option("auto_assign_ble_mesh_room", True):
                    from ..core.proximity_room import resolve_nearest_ble_mesh_room

                    inferred = resolve_nearest_ble_mesh_room(self, info)
                    if inferred is not None:
                        inf_room, inf_home, _why = inferred
                        area = ar.async_get(self.hass).async_get_or_create(inf_room)
                        dev = dev_reg.async_update_device(dev.id, area_id=area.id) or dev
                        if isinstance(getattr(info, "extra", None), dict):
                            info.extra["room"] = inf_room
                            if inf_home:
                                info.extra.setdefault("home", inf_home)
                        acct = getattr(self, "account", None)
                        if acct is not None and callable(getattr(acct, "async_record_device_room", None)):
                            with contextlib.suppress(RuntimeError):
                                _base.rt.asyncio.get_running_loop()
                                self._spawn(acct.async_record_device_room(info.did, inf_room, inf_home))
        if dev is not None and getattr(dev, "id", None):
            children_fn = getattr(self.hub, "children", None)
            if callable(children_fn):
                upd_fn = getattr(dev_reg, "async_update_device", None)
                mgr = getattr(self, "manager", None)
                dinfo_cache = getattr(mgr, "_dinfo", None) if mgr is not None else None
                dev_info_cache = getattr(mgr, "_dev_info", None) if mgr is not None else None
                for child in children_fn(info.did) or ():
                    if child.did == info.did or child.did in self.excluded:
                        continue
                    child_dev = self._lookup_ha_device(dev_reg, child.did)
                    if child_dev is not None and not getattr(child_dev, "via_device_id", None) and callable(upd_fn):
                        upd_fn(child_dev.id, via_device_id=dev.id)
                    if isinstance(dinfo_cache, dict):
                        dinfo_cache.pop(child.did, None)
                    if isinstance(dev_info_cache, dict):
                        dev_info_cache.pop(child.did, None)
        if dev is not None:
            sig_cache[info.did] = sig
        return dev
