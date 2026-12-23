from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'esphome' == '__init__' else _il.import_module('.esphome', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EspHomeHaBridgeSplitMixin3:
    __slots__ = ()

    def _on_node_state(self, node_id: str, connected: bool) -> None:
        if connected:
            for k in [k for k in self._device_info_cache if k[0] == node_id]:
                self._device_info_cache.pop(k, None)
            for ent in self._entities_by_node.get(node_id, ()):
                if hasattr(ent, "_cached_device_info"):
                    ent._cached_device_info = None
            self.sync_node_entities(node_id)
        for ent in list(self._entities_by_node.get(node_id, ())):
            if hasattr(ent, "notify_state"):
                ent.notify_state()
    def _append_panel_entity(
        self,
        nid: str,
        states: Any,
        ent_rows: list[dict[str, Any]],
        seen_row_eids: set[str],
        node_eids: set[str],
        src: Any,
        *,
        key_id: str = "",
        default_platform: str = "",
    ) -> bool:
        eid = str(getattr(src, "entity_id", "") or "")
        if eid and eid in seen_row_eids:
            return False
        if eid:
            seen_row_eids.add(eid)
            node_eids.add(eid)
        st_obj = states.get(eid) if (states is not None and eid) else None
        attrs = getattr(st_obj, "attributes", None) or {}
        plat = str(
            getattr(src, "domain", None)
            or (eid.split(".", 1)[0] if "." in eid else "")
            or default_platform
            or "sensor"
        ).lower()
        raw_ec = getattr(src, "entity_category", None)
        ec = str(getattr(raw_ec, "value", raw_ec) or "").lower()
        dc = str(
            getattr(src, "device_class", None)
            or getattr(src, "original_device_class", None)
            or attrs.get("device_class")
            or ""
        ).lower()
        raw_name = str(
            getattr(src, "name", None)
            or getattr(src, "original_name", None)
            or attrs.get("friendly_name")
            or key_id
            or eid
        ).strip()
        k_name = str(
            key_id
            or getattr(src, "translation_key", None)
            or (eid.split(".", 1)[1] if "." in eid else "")
            or getattr(src, "unique_id", "")
            or raw_name
        )
        unit = str(
            attrs.get("unit_of_measurement")
            or getattr(src, "native_unit_of_measurement", None)
            or getattr(src, "unit_of_measurement", None)
            or ""
        )
        disabled = getattr(src, "disabled_by", None) is not None
        raw_state = getattr(st_obj, "state", None) if st_obj is not None else None
        avail_hit = st_obj is not None and raw_state not in ("unavailable", None)
        cur_val: Any = raw_state
        if raw_state is None and hasattr(src, "_key"):
            cur_val = self._manager.node_state(nid, src._key)
        erow: dict[str, Any] = {
            "key": k_name,
            "entity_id": eid,
            "platform": plat,
            "name": raw_name,
            "device_class": dc,
            "entity_category": ec,
            "unit": unit,
            "disabled": disabled,
            "cur_val": cur_val,
        }
        if plat == "number" and "min" in attrs and "max" in attrs:
            erow["vrange"] = [
                float(attrs["min"]),
                float(attrs["max"]),
                float(attrs.get("step") or 1),
            ]
        ent_rows.append(erow)
        return avail_hit
    def collect_panel_device_rows(
        self,
        existing_rows: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
        *,
        excluded: set[str] | frozenset[str] = frozenset(),
        lang: str = "zh",
    ) -> list[dict[str, Any]]:
        """Collect UniHome-bridged ESPHome nodes formatted as main panel ``设备`` rows."""
        del lang
        specs = [
            spec
            for nid in self._manager.node_ids()
            if (spec := self._manager.get_spec(nid)) is not None
        ]
        if not specs:
            return []

        hass = getattr(self._rt, "hass", None)
        states = getattr(hass, "states", None)
        dev_reg = ent_reg = area_reg = None
        area_map: dict[str, str] = {}
        if hass is not None:
            with contextlib.suppress(Exception):
                from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

                dev_reg = dr.async_get(hass)
                ent_reg = er.async_get(hass)
                area_reg = ar.async_get(hass)
                raw_areas = getattr(area_reg, "areas", None)
                if isinstance(raw_areas, Mapping):
                    area_map = {str(aid): str(getattr(a, "name", "") or "") for aid, a in raw_areas.items()}

        seen_dids = {str(r.get("did") or "") for r in existing_rows if r.get("did")}
        seen_macs = {_clean_hex_mac(r.get("mac")) for r in existing_rows if r.get("mac")}
        seen_eids = {
            str(e.get("entity_id"))
            for r in existing_rows
            for e in (r.get("entities") or ())
            if isinstance(e, Mapping) and e.get("entity_id")
        }

        rows: list[dict[str, Any]] = []
        for spec in specs:
            if self._owned_by_active_official_esphome(spec):
                continue
            nid = spec.node_id
            dinfo = _mgr_device_info(self._manager, nid)
            mac = (spec.mac or str(dinfo.get("mac_address") or "")).strip().upper()
            hex_mac = _clean_hex_mac(mac)
            did = f"esphome:{mac or nid}"
            if did in seen_dids or (hex_mac and hex_mac in seen_macs):
                continue

            ha_dev = None
            if dev_reg is not None and (
                callable(getattr(dev_reg, "async_get_devices", None))
                or callable(getattr(dev_reg, "async_get_device", None))
            ):
                for ident in (
                    (DOMAIN, f"esphome:{mac}") if mac else None,
                    (DOMAIN, f"esphome:{nid}"),
                    (DOMAIN, f"esphome:{hex_mac}") if hex_mac else None,
                ):
                    if ident is None:
                        continue
                    ha_dev = _util.get_device(dev_reg, identifiers={ident})
                    if ha_dev is not None:
                        break
                if ha_dev is None and len(mac) == 17:
                    with contextlib.suppress(TypeError):
                        ha_dev = _util.get_device(dev_reg, connections={("mac", mac.lower())})

            reg_ents: list[Any] = []
            if ent_reg is not None and ha_dev is not None:
                from homeassistant.helpers import entity_registry as er

                for_dev = getattr(er, "async_entries_for_device", None)
                if callable(for_dev):
                    reg_ents = list(for_dev(ent_reg, ha_dev.id, include_disabled_entities=True))
                else:
                    reg_ents = [
                        e
                        for e in _util.iter_entity_entries(ent_reg)
                        if getattr(e, "device_id", None) == ha_dev.id
                    ]

            ent_rows: list[dict[str, Any]] = []
            node_eids: set[str] = set()
            seen_row_eids: set[str] = set()
            any_avail = False

            for er_ent in reg_ents:
                if self._append_panel_entity(nid, states, ent_rows, seen_row_eids, node_eids, er_ent):
                    any_avail = True
            for live_ent in self._entities_by_node.get(nid, ()):
                if self._append_panel_entity(
                    nid,
                    states,
                    ent_rows,
                    seen_row_eids,
                    node_eids,
                    live_ent,
                    key_id=str(getattr(live_ent, "_attr_suggested_object_id", None) or ""),
                ):
                    any_avail = True
            upd_ent = self._update_entities.get(nid)
            if upd_ent is not None and self._append_panel_entity(
                nid,
                states,
                ent_rows,
                seen_row_eids,
                node_eids,
                upd_ent,
                key_id="firmware_update",
                default_platform="update",
            ):
                any_avail = True

            if node_eids and (node_eids & seen_eids):
                continue

            user_name = str(getattr(ha_dev, "name_by_user", None) or "").strip() if ha_dev is not None else ""
            disp_name = (
                user_name
                or str(dinfo.get("friendly_name") or "").strip()
                or spec.friendly_name
                or spec.name
                or nid
            )
            area_id = str(getattr(ha_dev, "area_id", "") or "") if ha_dev is not None else ""
            area_obj = (
                area_reg.async_get_area(area_id)
                if (area_id and area_id not in area_map and area_reg is not None and callable(getattr(area_reg, "async_get_area", None)))
                else None
            )
            room = (
                area_map.get(area_id)
                or (str(area_obj.name) if area_obj is not None else "")
                or str(dinfo.get("suggested_area") or "").strip()
            )
            model = str(dinfo.get("model") or spec.project or "ESPHome Node")

            aq_metrics: set[str] = set()
            has_hvac_ctl = False
            prim_co2: dict[str, Any] | None = None
            prim_pm25: dict[str, Any] | None = None
            prim_sens: dict[str, Any] | None = None
            for erow in ent_rows:
                pl = erow["platform"]
                if pl in ("climate", "fan", "humidifier", "water_heater", "vacuum", "lock") and erow["entity_category"] not in ("config", "diagnostic"):
                    has_hvac_ctl = True
                if pl == "sensor":
                    txt = f"{erow['key']} {erow['entity_id']} {erow['name']} {erow['device_class']}".lower()
                    has_co2 = "carbon_dioxide" in txt or bool(_CO2_RE.search(txt))
                    has_pm25 = "pm25" in txt or "pm2_5" in txt or "pm2.5" in txt
                    if has_co2:
                        aq_metrics.add("co2")
                        if prim_co2 is None:
                            prim_co2 = erow
                    if has_pm25:
                        aq_metrics.add("pm25")
                        if prim_pm25 is None:
                            prim_pm25 = erow
                    if "pm10" in txt:
                        aq_metrics.add("pm10")
                    if "pm1" in txt or "pm1_0" in txt:
                        aq_metrics.add("pm1")
                    if "tvoc" in txt or "volatile_organic" in txt:
                        aq_metrics.add("tvoc")
                    if prim_sens is None and not erow["disabled"]:
                        prim_sens = erow

            is_aq = (not has_hvac_ctl) and (
                len(aq_metrics) >= 2
                or bool(_AQ_MODEL_RE.search(f"{model} {disp_name}"))
            )
            dev_type = "sensor"
            if is_aq:
                dev_type = "sensor"
                category = "air_monitor"
                prim = prim_co2 or prim_pm25 or prim_sens
                if prim is not None:
                    prim["primary"] = True
            else:
                ctl_cands = [
                    e
                    for e in ent_rows
                    if e["platform"] in (*_MAJOR_CTL_PLATFORMS, "light", "switch")
                    and e["entity_category"] not in ("config", "diagnostic")
                    and not e["disabled"]
                ]
                major_ctl = next((e for e in ctl_cands if e["platform"] in _MAJOR_CTL_PLATFORMS), None)
                real_relays = [
                    e
                    for e in ctl_cands
                    if e["platform"] == "switch" and not _AUX_SWITCH_RE.search(f"{e['key']} {e['name']}")
                ]
                real_lights = [
                    e
                    for e in ctl_cands
                    if e["platform"] == "light" and not _AUX_LIGHT_RE.search(f"{e['key']} {e['name']}")
                ]
                is_plug = bool(_PLUG_HINT_RE.search(f"{disp_name} {model} {nid}"))
                if major_ctl is not None:
                    dev_type = major_ctl["platform"]
                    major_ctl["primary"] = True
                elif is_plug and real_relays:
                    dev_type = "plug"
                    for r in real_relays:
                        r["primary"] = True
                elif real_lights:
                    dev_type = "light"
                    real_lights[0]["primary"] = True
                elif real_relays:
                    dev_type = "plug" if is_plug else "switch"
                    for r in real_relays:
                        r["primary"] = True
                elif ctl_cands:
                    first_ctl = ctl_cands[0]
                    dev_type = "plug" if (is_plug and first_ctl["platform"] == "switch") else first_ctl["platform"]
                    first_ctl["primary"] = True
                else:
                    sens0 = next(
                        (e for e in ent_rows if e["entity_category"] not in ("config", "diagnostic") and not e["disabled"]),
                        None,
                    )
                    if sens0 is not None:
                        dev_type = sens0["platform"]
                        sens0["primary"] = True
                category = dev_type

            connected = self._manager.is_connected(nid)
            online = bool(connected or any_avail)
            seen_dids.add(did)
            if hex_mac:
                seen_macs.add(hex_mac)
            seen_eids |= node_eids
            rows.append(
                {
                    "did": did,
                    "name": disp_name,
                    "room": room,
                    "home": "",
                    "model": model,
                    "model_name": str(getattr(ha_dev, "manufacturer", None) or dinfo.get("manufacturer") or ""),
                    "fw_version": str(dinfo.get("esphome_version") or ""),
                    "type": dev_type,
                    "category": category,
                    "online": online,
                    "local": True,
                    "protocol": "esphome",
                    "path": "esphome",
                    "kind": "esphome",
                    "ip": spec.host,
                    "mac": mac,
                    "excluded": did in excluded,
                    "entities": ent_rows,
                    "paths": [{"name": "esphome", "kind": "esphome", "available": online, "routable": True}],
                }
            )
        return rows
    def close(self) -> None:
        self._unsub_state()
        self._unsub_node()
        unsub_ce = getattr(self, "_unsub_entry_changed", None)
        self._unsub_entry_changed = None
        if callable(unsub_ce):
            unsub_ce()
        rtask = getattr(self, "_reclaim_task", None)
        self._reclaim_task = None
        if rtask is not None and not rtask.done():
            rtask.cancel()
        for task in list(getattr(self, "_handover_tasks", {}).values()):
            if task is not None and not task.done():
                task.cancel()
        if hasattr(self, "_handover_tasks"):
            self._handover_tasks.clear()
        for task in list(getattr(self, "_bg_tasks", ())):
            if task is not None and not task.done():
                task.cancel()
        if hasattr(self, "_bg_tasks"):
            self._bg_tasks.clear()
        self._device_info_cache.clear()
        self._adders.clear()
        self._added_uids.clear()
        self._entities_by_key.clear()
        self._entities_by_node.clear()
        self._update_entities.clear()
        self._cleaned_dup_nodes.clear()
