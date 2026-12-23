from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'light_groups' == '__init__' else _il.import_module('.light_groups', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _LightGroupManagerSplitMixin2:
    __slots__ = ()

    def _build_panel_device_row(
        self,
        gid: str,
        cfg_row: Mapping[str, Any],
        *,
        dreg: Any,
        ereg: Any,
        area_map: Mapping[str, str],
        states: Any,
        excluded: set[str],
        resolved_home: str | None = None,
    ) -> dict[str, Any]:
        did = f"group.uh_{gid}"
        entry_id = getattr(self.entry, "entry_id", None)
        ha_dev = get_device_by_did(dreg, did, entry_id) if dreg is not None else None
        custom_name = str(getattr(ha_dev, "name_by_user", None) or "").strip() if ha_dev is not None else ""
        room = (
            area_map.get(str(getattr(ha_dev, "area_id", "") or ""), "")
            if ha_dev is not None
            else ""
        ) or str(cfg_row.get("room") or "").strip()
        disp_name = custom_name or str(cfg_row.get("name") or gid)
        ent = self._entities.get(gid)
        eid = str(getattr(ent, "entity_id", "") or "")
        if not eid and ereg is not None:
            with contextlib.suppress(Exception):
                eid = ereg.async_get_entity_id("light", DOMAIN, f"unihome_lg_{gid}") or ""
        st_obj = states.get(eid) if (states is not None and eid) else None
        if st_obj is not None:
            st_val = str(getattr(st_obj, "state", "") or "unknown")
            attrs = dict(getattr(st_obj, "attributes", None) or {})
            online = st_val != STATE_UNAVAILABLE
        elif ent is not None:
            ent_on = ent.is_on
            st_val = "on" if ent_on is True else ("off" if ent_on is False else "unknown")
            online = ent.available
            attrs = {
                "supported_color_modes": [str(m) for m in ent.supported_color_modes],
                "min_color_temp_kelvin": ent.min_color_temp_kelvin,
                "max_color_temp_kelvin": ent.max_color_temp_kelvin,
                "brightness": ent.brightness,
                "color_temp_kelvin": ent.color_temp_kelvin,
                "rgb_color": ent.rgb_color,
                "color_mode": str(ent.color_mode),
                "effect_list": ent.effect_list,
                "effect": ent.effect,
                **ent.extra_state_attributes,
            }
        else:
            st_val = "off"
            online = True
            attrs = {
                "entity_id": list(cfg_row["entities"]),
                "member_dids": list(cfg_row.get("member_dids") or ()),
                "all_mode": bool(cfg_row.get("all_mode", False)),
                "sync_on_off": bool(cfg_row.get("sync_on_off", False)),
                "hide_members": bool(cfg_row.get("hide_members", False)),
                "group_id": gid,
            }
        lg_disabled = False
        if eid and ereg is not None:
            with contextlib.suppress(Exception):
                ent_reg_obj = ereg.async_get(eid)
                lg_disabled = ent_reg_obj is not None and getattr(ent_reg_obj, "disabled_by", None) is not None
        ent_list = [{
            "key": "light",
            "entity_id": eid,
            "name": disp_name,
            "platform": "light",
            "domain": "light",
            "primary": True,
            "disabled": lg_disabled,
            "cur_val": st_val,
            "state": st_val,
            "attributes": attrs,
        }]
        row_out: dict[str, Any] = {
            "did": did,
            "ha_device_id": str(getattr(ha_dev, "id", "") or ""),
            "name": disp_name,
            "model": "unihome.light.group",
            "model_name": "本地联动灯组",
            "room": room or None,
            "protocol": "light_group",
            "parent_did": "",
            "category": "light",
            "online": online,
            "local": True,
            "path": "light_group",
            "paths": [{"name": "light_group", "kind": "local", "available": True, "p50_ms": None, "history": []}],
            "p50_ms": None,
            "p95_ms": None,
            "badge": {
                "locality": "local",
                "code": "only_path",
                "why": None,
                "order": ["light_group"],
                "p50_ms": None,
            },
            "fallbacks": [],
            "entity_groups": {"control": 1, "sensor": 0, "config": 0, "diagnostic": 0},
            "entities": ent_list,
            "entity_count": 1,
            "excluded": did in excluded,
            "bridged_ha": True,
            "group_members": list(cfg_row.get("member_dids") or ()),
            "light_group_id": gid,
            "light_group_entities": list(cfg_row["entities"]),
            "light_group_member_dids": dict(cfg_row.get("member_did_map") or {}),
            "light_group_all_mode": bool(cfg_row.get("all_mode", False)),
            "light_group_sync_on_off": bool(cfg_row.get("sync_on_off", False)),
            "light_group_hide_members": bool(cfg_row.get("hide_members", False)),
        }
        home_val = str(cfg_row.get("home") or "").strip()
        if not home_val:
            if resolved_home is not None:
                home_val = str(resolved_home).strip()
            elif room and callable(home_fn := getattr(self.runtime, "resolve_device_home_for_did", None)):
                home_val = str(home_fn(did, room=room) or "").strip()
        if home_val:
            row_out["home"] = home_val
        return row_out
    def _panel_lookups(self) -> tuple[Any, Any, dict[str, str], Any, set[str]]:
        dreg = ereg = None
        area_map: dict[str, str] = {}
        states = getattr(self.hass, "states", None)
        if self.hass is not None:
            with contextlib.suppress(Exception):
                from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

                dreg = dr.async_get(self.hass)
                ereg = er.async_get(self.hass)
                areg = ar.async_get(self.hass)
                area_map = {
                    str(aid): str(getattr(aobj, "name", "") or "").strip()
                    for aid, aobj in (getattr(areg, "areas", None) or {}).items()
                    if str(getattr(aobj, "name", "") or "").strip()
                }
        excluded = getattr(self.runtime, "excluded", set())
        return dreg, ereg, area_map, states, excluded
    def panel_device_row(self, gid: str) -> dict[str, Any] | None:
        """Return a single configured Light Group row for incremental panel delta pushes."""
        want = self.config()
        cfg_row = want.get(gid)
        if cfg_row is None:
            return None
        dreg, ereg, area_map, states, excluded = self._panel_lookups()
        return self._build_panel_device_row(
            gid, cfg_row, dreg=dreg, ereg=ereg, area_map=area_map, states=states, excluded=excluded
        )
    def collect_panel_device_rows(self) -> list[dict[str, Any]]:
        """Return configured Light Groups formatted as UniHome main ``设备`` rows."""
        want = self.config()
        if not want:
            return []
        dreg, ereg, area_map, states, excluded = self._panel_lookups()
        resolved_by_gid: dict[str, str] = {}
        batch_home_fn = getattr(self.runtime, "resolve_devices_home_batch", None)
        if len(want) > 1 and callable(batch_home_fn):
            entry_id = getattr(self.entry, "entry_id", None)
            need_gids: list[str] = []
            need_items: list[tuple[str, str | None]] = []
            for gid, cfg_row in want.items():
                if str(cfg_row.get("home") or "").strip():
                    continue
                did = f"group.uh_{gid}"
                ha_dev = get_device_by_did(dreg, did, entry_id) if dreg is not None else None
                room = (
                    area_map.get(str(getattr(ha_dev, "area_id", "") or ""), "")
                    if ha_dev is not None
                    else ""
                ) or str(cfg_row.get("room") or "").strip()
                if room:
                    need_gids.append(gid)
                    need_items.append((did, room))
                else:
                    resolved_by_gid[gid] = ""
            if need_items:
                for gid, hm in zip(need_gids, batch_home_fn(need_items), strict=True):
                    resolved_by_gid[gid] = str(hm or "").strip()
        return [
            self._build_panel_device_row(
                gid,
                cfg_row,
                dreg=dreg,
                ereg=ereg,
                area_map=area_map,
                states=states,
                excluded=excluded,
                resolved_home=resolved_by_gid.get(gid),
            )
            for gid, cfg_row in want.items()
        ]
