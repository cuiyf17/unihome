from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'omni_bridge' == '__init__' else _il.import_module('.omni_bridge', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _SmartCoreOmniManagerSplitMixin1:
    __slots__ = ()

    @property
    def bridge_id(self) -> str:
        return "smartcore_omni"
    @property
    def is_bridge_running(self) -> bool:
        return bool(self._started and not self._stopped)
    def _ensure_rust_core(self) -> Any:
        if self._switchboard is None:
            nat = _get_native()
            self._native = nat
            self._switchboard = nat.OmniSwitchboard(1500)
            eng_cls = getattr(nat, "OmniStateEngine", None)
            if callable(eng_cls):
                self._state_engine = eng_cls(self._switchboard)
            self._mdns = nat.MdnsAdvertiser(self._switchboard)
            stagger_cls = getattr(nat, "BatchStaggerQueue", None)
            if callable(stagger_cls):
                with suppress(Exception):
                    self._stagger = stagger_cls()
            with suppress(Exception):
                from unihome.net.io_hub import bind_switchboard

                bind_switchboard(self._switchboard)
            self._sync_rust_filter_topology()
        return self._switchboard
    def _sync_rust_filter_topology(self) -> None:
        eng = self._state_engine
        nat = self._native
        if eng is None or nat is None:
            return
        with suppress(Exception):
            eng.set_tracked_entities(self._tracked_eids)
            hap_dyn_en = bool(
                self._hap is not None
                and getattr(self._hap, "_running", False)
                and getattr(self._hap, "_bridged_eids", None) is not None
            )
            hap_flts = _compile_hap_rust_filters(nat, self._hap) if hap_dyn_en else []
            mat_flt = _compile_matter_rust_filter(nat, self._matter)
            allow = self._gemini_exposed_allowlist()
            eng.configure_dynamic_filters(hap_dyn_en, hap_flts, mat_flt, allow)
    def _cache_fast_path_in_rust(self, eid: str, did: str, desc: Any, ent_obj: Any) -> None:
        eng = self._state_engine
        if eng is None or not eid or not did or desc is None:
            return
        props = getattr(desc, "props", None) or {}
        hub = getattr(self.rt, "hub", None)
        spec_fn = getattr(hub, "spec_for", None) if hub is not None else None
        spec = spec_fn(did) if callable(spec_fn) else None

        def _fmt_of(siid: int, piid: int) -> str:
            if spec is not None and callable(getattr(spec, "prop", None)):
                prop = spec.prop(siid, piid)
                if prop is not None:
                    return str(getattr(prop, "format", None) or getattr(prop, "fmt", "") or "").lower()
            return ""

        on_tuple: tuple[int, int, bool, str] | None = None
        ref_on = props.get("on")
        if ref_on is not None:
            s_on, p_on = getattr(ref_on, "siid", None), getattr(ref_on, "piid", None)
            if (
                not isinstance(s_on, bool)
                and not isinstance(p_on, bool)
                and isinstance(s_on, int)
                and isinstance(p_on, int)
                and s_on > 0
                and p_on > 0
            ):
                inv = bool(getattr(ent_obj, "_invert", False)) or bool(
                    (getattr(desc, "options", None) or {}).get("invert", False)
                )
                on_tuple = (s_on, p_on, inv, _fmt_of(s_on, p_on))

        temp_tuple: tuple[int, int, str] | None = None
        ref_t = props.get("target_temperature") or props.get("temperature")
        if ref_t is not None:
            s_t, p_t = getattr(ref_t, "siid", None), getattr(ref_t, "piid", None)
            if (
                not isinstance(s_t, bool)
                and not isinstance(p_t, bool)
                and isinstance(s_t, int)
                and isinstance(p_t, int)
                and s_t > 0
                and p_t > 0
            ):
                temp_tuple = (s_t, p_t, _fmt_of(s_t, p_t))

        if on_tuple is not None or temp_tuple is not None:
            with suppress(Exception):
                eng.upsert_fast_path(eid, did, on_tuple, temp_tuple)
    def _invalidate_entity_index(self, eid: str | None = None) -> None:
        if eid is None:
            self._eid_to_ent_desc.clear()
            self._objs_index_sig = None
            if self._state_engine is not None:
                with suppress(Exception):
                    self._state_engine.invalidate_entity(None)
            return
        self._eid_to_ent_desc.pop(eid, None)
        for d_key, eids in list(self._did_to_eids.items()):
            if eid in eids:
                kept = tuple(item for item in eids if item != eid)
                if kept:
                    self._did_to_eids[d_key] = kept
                else:
                    self._did_to_eids.pop(d_key, None)
        if self._state_engine is not None:
            with suppress(Exception):
                self._state_engine.invalidate_entity(eid)
        stagger = self._stagger
        if stagger is not None and callable(getattr(stagger, "remove_target", None)):
            with suppress(Exception):
                stagger.remove_target(eid)
    def _resolve_ent_desc(self, did: str, eid: str) -> tuple[str, Any, Any]:
        mgr = getattr(self.rt, "manager", None)
        objs = getattr(mgr, "objects", None) if mgr is not None else None
        if isinstance(objs, Mapping):
            sig = (id(objs), len(objs))

            def _rebuild_idx() -> None:
                idx: dict[str, tuple[Any, str, Any, Any]] = {}
                for obj_key, ent in objs.items():
                    ent_eid = getattr(ent, "entity_id", None)
                    ent_did = str(getattr(ent, "did", "") or "")
                    ent_desc = getattr(ent, "desc", None)
                    if isinstance(ent_eid, str) and ent_eid and ent_desc is not None:
                        idx[ent_eid] = (obj_key, ent_did, ent_desc, ent)
                self._eid_to_ent_desc = idx
                self._objs_index_sig = sig

            rebuilt = False
            if self._objs_index_sig != sig:
                _rebuild_idx()
                rebuilt = True
            hit = self._eid_to_ent_desc.get(eid)
            if hit is not None:
                h_key, h_did, h_desc, h_ent = hit
                if not (
                    objs.get(h_key) is h_ent
                    and getattr(h_ent, "entity_id", None) == eid
                    and getattr(h_ent, "desc", None) is h_desc
                    and str(getattr(h_ent, "did", "") or "") == h_did
                ):
                    if not rebuilt:
                        _rebuild_idx()
                        rebuilt = True
                        hit = self._eid_to_ent_desc.get(eid)
                    else:
                        hit = None
            elif eid and not rebuilt and eid not in self._bridge_only_desc_map:
                _rebuild_idx()
                rebuilt = True
                hit = self._eid_to_ent_desc.get(eid)
            if hit is not None:
                _, h_did, h_desc, h_ent = hit
                if not did or h_did == did:
                    resolved = did or h_did
                    self._cache_fast_path_in_rust(eid, resolved, h_desc, h_ent)
                    return resolved, h_desc, h_ent
        bo_entry = self._bridge_only_desc_map.get(eid)
        if bo_entry is not None and (not did or bo_entry[0] == did):
            bo_did, bo_desc = bo_entry
            ent_obj = objs.get(f"{bo_did}_{getattr(bo_desc, 'key', '')}") if isinstance(objs, Mapping) else None
            self._cache_fast_path_in_rust(eid, bo_did, bo_desc, ent_obj)
            return bo_did, bo_desc, ent_obj
        if mgr is not None and hasattr(mgr, "entity_rows"):
            with suppress(Exception):
                rows = mgr.entity_rows(did)
                matched = next((r for r in rows if r.get("entity_id") == eid), None)
                if matched is not None:
                    descs = (getattr(mgr, "descs", None) or {}).get(did, ())
                    desc = next((d for d in descs if getattr(d, "key", None) == matched.get("key")), None)
                    if desc is not None:
                        ent_obj = objs.get(f"{did}_{getattr(desc, 'key', '')}") if isinstance(objs, Mapping) else None
                        self._cache_fast_path_in_rust(eid, did, desc, ent_obj)
                        return did, desc, ent_obj
        return did, None, None
    @property
    def switchboard(self) -> Any:
        return self._ensure_rust_core()
    @property
    def state_engine(self) -> Any:
        self._ensure_rust_core()
        return self._state_engine
    @property
    def mdns(self) -> Any:
        self._ensure_rust_core()
        return self._mdns
    @property
    def hap(self) -> Any:
        if self._hap is None:
            from .smartcore_hap import SmartCoreHapManager

            self._hap = SmartCoreHapManager(self.hass, self)
        return self._hap
    @property
    def matter(self) -> Any:
        if self._matter is None:
            from .smartcore_matter import SmartCoreMatterManager

            self._matter = SmartCoreMatterManager(self.hass, self)
        return self._matter
    @property
    def gemini(self) -> Any:
        if self._gemini is None:
            from ..ai.gemini_home import SmartCoreGeminiManager

            self._gemini = SmartCoreGeminiManager(self.hass, self)
        return self._gemini
    def is_runtime_running(self) -> bool:
        if self._switchboard is None:
            return False
        return bool(self._switchboard.is_runtime_running())
    # ------------------------------------------------------------------ HA sync

    def _get_entity_registry(self) -> Any:
        if self._er_mod is None:
            from homeassistant.helpers import entity_registry as er

            self._er_mod = er
        return self._er_mod.async_get(self.hass)
    def recompute_tracked_entities(self) -> None:
        """Restrict hot state listeners to entities exposed by active filtered bridges inside Rust."""
        sets: list[frozenset[str]] = []
        any_running = False
        unbounded = False
        if self._hap is not None and getattr(self._hap, "_running", False):
            any_running = True
            bridged = getattr(self._hap, "_bridged_eids", None)
            if bridged is None:
                unbounded = True
            else:
                sets.append(bridged)
        if not unbounded and self._matter is not None and getattr(self._matter, "_running", False):
            any_running = True
            bridged = getattr(self._matter, "_bridged_eids", None)
            if bridged is None:
                unbounded = True
            else:
                sets.append(bridged)
        if not unbounded and self._gemini is not None and getattr(self._gemini, "_running", False):
            any_running = True
            exp = getattr(self._gemini, "_resolved_exposed", None)
            cfg_exp = getattr(self._gemini, "_config", {}).get("exposed_entities")
            target = cfg_exp if cfg_exp is not None else exp
            if target is None:
                unbounded = True
            else:
                sets.append(frozenset(str(e) for e in target if e))
        if not any_running or unbounded:
            self._tracked_eids = None
            self._invalidate_entity_index()
            self._sync_rust_filter_topology()
            return
        tracked = frozenset().union(*sets) if sets else frozenset()
        self._tracked_eids = tracked
        self._invalidate_entity_index()
        self._sync_rust_filter_topology()
    def _refresh_did_index(self, did_by_eid: Mapping[str, str] | None = None) -> None:
        mapping = self._unihome_did_map() if did_by_eid is None else did_by_eid
        by_did: dict[str, list[str]] = {}
        for eid, did in mapping.items():
            by_did.setdefault(did, []).append(eid)
        self._did_to_eids = {did: tuple(eids) for did, eids in by_did.items()}
        if self._state_engine is not None:
            with suppress(Exception):
                self._state_engine.replace_did_index(list(mapping.items()))
    @staticmethod
    def _bridge_only_eid(did: str, desc: Any, ent_reg: Any = None) -> str | None:
        from ..const import DOMAIN
        from ..entity import effective_platform

        domain = effective_platform(desc)
        if domain is None:
            return None
        key = str(getattr(desc, "key", "") or "state")
        get_eid = getattr(ent_reg, "async_get_entity_id", None) if ent_reg is not None else None
        if callable(get_eid):
            with suppress(Exception):
                existing = get_eid(domain, DOMAIN, f"{did}_{key}")
                if isinstance(existing, str) and existing:
                    return existing
        slug = re.sub(r"[^a-z0-9_]+", "_", f"{did}_{key}".lower()).strip("_")
        return f"{domain}.unihome_bo_{slug}"
    def _bridge_only_state_attrs(
        self,
        did: str,
        info: Any,
        desc: Any,
    ) -> tuple[str, dict[str, Any]]:
        if not self.rt.available(did):
            return "unavailable", {}
        opts = getattr(desc, "options", None) or {}
        attrs: dict[str, Any] = {}
        dev_name = str(getattr(info, "name", None) or did).strip()
        desc_name = str(getattr(desc, "name", None) or getattr(desc, "key", "") or "").strip()
        attrs["friendly_name"] = f"{dev_name} {desc_name}".strip() if desc_name and not getattr(desc, "primary", False) else dev_name
        unit = getattr(desc, "unit", None) or opts.get("unit_of_measurement")
        if unit:
            attrs["unit_of_measurement"] = unit
        dc = getattr(desc, "device_class", None) or opts.get("device_class")
        if dc:
            attrs["device_class"] = str(dc)

        from ..entity import effective_platform

        domain = effective_platform(desc) or "sensor"
        props = getattr(desc, "props", None) or {}

        def _val(prop_key: str) -> Any:
            ref = props.get(prop_key)
            if ref is None:
                return None
            return self.rt.value(did, ref.siid, ref.piid)

        if domain in ("switch", "light", "fan"):
            raw_on = _val("on")
            inv = bool(opts.get("invert", False))
            state_str = "unknown" if raw_on is None else ("on" if (not bool(raw_on) if inv else bool(raw_on)) else "off")
            if domain == "light":
                bri = _val("brightness")
                if bri is not None:
                    attrs["brightness"] = bri
                ct = _val("color_temp_kelvin") or _val("color_temperature")
                if ct is not None:
                    attrs["color_temp_kelvin"] = ct
            elif domain == "fan":
                pct = _val("percentage") or _val("speed")
                if pct is not None:
                    attrs["percentage"] = pct
            return state_str, attrs

        if domain == "binary_sensor":
            raw_v = _val("on")
            if raw_v is None:
                raw_v = _val("value")
            if raw_v is None and props:
                first_ref = next(iter(props.values()))
                raw_v = self.rt.value(did, first_ref.siid, first_ref.piid)
            inv = bool(opts.get("invert", False))
            state_str = "unknown" if raw_v is None else ("on" if (not bool(raw_v) if inv else bool(raw_v)) else "off")
            return state_str, attrs

        if domain == "climate":
            on_val = _val("on")
            mode_val = _val("mode")
            cur_t = _val("temperature") or _val("current_temperature")
            tgt_t = _val("target_temperature")
            if cur_t is not None:
                attrs["current_temperature"] = cur_t
            if tgt_t is not None:
                attrs["temperature"] = tgt_t
            if on_val is False:
                state_str = "off"
            elif isinstance(mode_val, str) and mode_val:
                state_str = mode_val.lower()
            elif on_val is True:
                state_str = "heat_cool"
            else:
                state_str = "unknown"
            return state_str, attrs

        if domain == "cover":
            pos = _val("current_position")
            if pos is not None:
                attrs["current_position"] = pos
            status = _val("status")
            state_str = str(status).lower() if isinstance(status, str) and status else ("open" if pos and pos > 0 else "closed" if pos == 0 else "unknown")
            return state_str, attrs

        for k in ("value", "state", "status"):
            v = _val(k)
            if v is not None:
                return str(v), attrs
        for ref in props.values():
            v = self.rt.value(did, ref.siid, ref.piid)
            if v is not None:
                return str(v), attrs
        return "unknown", attrs
    def _load_registries(self) -> tuple[dict[str, str], dict[str, str], Any]:
        area_names: dict[str, str] = {}
        dev_areas: dict[str, str] = {}
        ent_reg: Any = None
        try:
            from homeassistant.helpers import (
                area_registry as ar,
                device_registry as dr,
            )

            for area in iter_area_entries(ar.async_get(self.hass)):
                aid = str(getattr(area, "id", "") or "").strip()
                name = str(getattr(area, "name", "") or "").strip()
                if aid and name:
                    area_names[aid] = name
            for dev in iter_device_entries(dr.async_get(self.hass)):
                did_reg = str(getattr(dev, "id", "") or "").strip()
                aid = str(getattr(dev, "area_id", "") or "").strip()
                if did_reg and aid:
                    dev_areas[did_reg] = aid
            ent_reg = self._get_entity_registry()
        except Exception:
            pass
        return area_names, dev_areas, ent_reg
    @staticmethod
    def _is_entry_filtered(entry: Any) -> bool:
        if entry is None:
            return False
        return bool(
            getattr(entry, "disabled_by", None) is not None
            or getattr(entry, "hidden_by", None) is not None
            or enum_str(getattr(entry, "entity_category", None)) in ("config", "diagnostic")
        )
    @staticmethod
    def _meta_from_sources(
        eid: str,
        attrs: Mapping[str, Any],
        entry: Any,
        area_names: Mapping[str, str],
        dev_areas: Mapping[str, str],
        unihome_did: str,
        *,
        bridge_only: bool = False,
    ) -> dict[str, Any]:
        aid = str(getattr(entry, "area_id", "") or "").strip() if entry is not None else ""
        if not aid and entry is not None:
            dev_id = str(getattr(entry, "device_id", "") or "").strip()
            aid = dev_areas.get(dev_id, "")
        area_name = area_names.get(aid, "") or str(attrs.get("area_name") or "")
        raw_aliases = list(getattr(entry, "aliases", None) or ()) if entry is not None else []
        aliases = list(dict.fromkeys(str(a).strip() for a in raw_aliases if str(a).strip()))
        labels = (
            [str(x).strip() for x in (getattr(entry, "labels", None) or ()) if str(x).strip()]
            if entry is not None
            else []
        )
        platform = str(getattr(entry, "platform", "") or "").strip() if entry is not None else ""
        name = str(
            (getattr(entry, "name", None) if entry is not None else None)
            or attrs.get("friendly_name")
            or (getattr(entry, "original_name", None) if entry is not None else None)
            or eid
        ).strip()
        return {
            "did": unihome_did,
            "name": name,
            "room": area_name,
            "area_id": aid,
            "area_name": area_name,
            "domain": eid.split(".", 1)[0].lower() if "." in eid else "",
            "aliases": aliases,
            "labels": labels,
            "platform": platform,
            "filtered_out": False,
            "bridge_only": bridge_only,
        }
    def build_entity_snapshots(self) -> list[dict[str, Any]]:
        """Collect all HA states enriched with live Room, Labels, Aliases, and UniHome DID."""
        states_mgr = getattr(self.hass, "states", None)
        all_states: list[Any] = []
        if states_mgr is not None:
            with suppress(Exception):
                all_states = list(states_mgr.async_all())

        area_names, dev_areas, ent_reg = self._load_registries()
        did_by_eid = self._unihome_did_map()
        self._refresh_did_index(did_by_eid)

        snapshots: list[dict[str, Any]] = []
        new_meta: dict[str, dict[str, Any]] = {}
        seen_eids: set[str] = set()
        now_ms = int(time.time() * 1000)
        for st in all_states:
            eid = str(getattr(st, "entity_id", "") or "").strip()
            if not eid or "." not in eid:
                continue
            domain = eid.split(".", 1)[0].lower()
            raw_attrs = getattr(st, "attributes", None) or {}
            entry = get_entity_entry(ent_reg, eid) if ent_reg is not None else None
            if self._is_entry_filtered(entry):
                continue
            meta = self._meta_from_sources(
                eid, raw_attrs, entry, area_names, dev_areas, did_by_eid.get(eid, "")
            )
            seen_eids.add(eid)
            new_meta[eid] = meta
            attrs_safe = _json_safe_dict(raw_attrs)
            state_str = str(getattr(st, "state", "unknown") or "unknown")
            snapshots.append({
                "entity_id": eid,
                "did": meta["did"],
                "name": meta["name"],
                "room": meta["room"],
                "area_id": meta["area_id"],
                "area_name": meta["area_name"],
                "domain": domain,
                "aliases": list(meta["aliases"]),
                "labels": list(meta["labels"]),
                "platform": meta["platform"],
                "state": state_str,
                "attributes": attrs_safe,
                "ranges": {},
                "fast_path": bool(meta["did"]),
                "updated_at_ms": now_ms,
                "revision": 0,
            })

        bo_dids = sorted(getattr(self.rt, "bridge_only", ()) or ())
        new_bo_map: dict[str, tuple[str, Any]] = {}
        bo_eids: dict[str, list[str]] = {}
        if bo_dids:
            from ..entity import effective_platform

            hub = getattr(self.rt, "hub", None)
            mgr = getattr(self.rt, "manager", None)
            descs_by_did = getattr(mgr, "descs", None) or {}
            for did in bo_dids:
                info = hub.device(did) if hub is not None and callable(getattr(hub, "device", None)) else None
                for desc in descs_by_did.get(did, ()) or ():
                    domain = effective_platform(desc)
                    if domain is None or getattr(desc, "disabled", False):
                        continue
                    eid = self._bridge_only_eid(did, desc, ent_reg=ent_reg)
                    if not eid or eid in seen_eids:
                        continue
                    entry = get_entity_entry(ent_reg, eid) if ent_reg is not None else None
                    if self._is_entry_filtered(entry):
                        continue
                    seen_eids.add(eid)
                    new_bo_map[eid] = (did, desc)
                    bo_eids.setdefault(did, []).append(eid)
                    did_by_eid[eid] = did
                    state_str, attrs_raw = self._bridge_only_state_attrs(did, info, desc)
                    attrs_safe = _json_safe_dict(attrs_raw)
                    room = str(getattr(info, "room", "") or "").strip()
                    if entry is not None:
                        meta = self._meta_from_sources(
                            eid, attrs_raw, entry, area_names, dev_areas, did, bridge_only=True
                        )
                        if not meta["room"] and room:
                            meta["room"] = room
                            meta["area_name"] = room
                    else:
                        name = str(attrs_raw.get("friendly_name") or eid)
                        meta = {
                            "did": did,
                            "name": name,
                            "room": room,
                            "area_id": "",
                            "area_name": room,
                            "domain": domain,
                            "aliases": [],
                            "labels": [],
                            "platform": "unihome",
                            "filtered_out": False,
                            "bridge_only": True,
                        }
                    new_meta[eid] = meta
                    snapshots.append({
                        "entity_id": eid,
                        "did": did,
                        "name": meta["name"],
                        "room": meta["room"],
                        "area_id": meta["area_id"],
                        "area_name": meta["area_name"],
                        "domain": domain,
                        "aliases": list(meta["aliases"]),
                        "labels": list(meta["labels"]),
                        "platform": meta["platform"] or "unihome",
                        "state": state_str,
                        "attributes": attrs_safe,
                        "ranges": {},
                        "fast_path": True,
                        "updated_at_ms": now_ms,
                        "revision": 0,
                    })
        self._bridge_only_desc_map = new_bo_map
        if hasattr(self.rt, "bridge_only_eids"):
            self.rt.bridge_only_eids = bo_eids
        if new_bo_map:
            self._refresh_did_index(did_by_eid)
        self._entity_meta = new_meta
        return snapshots
