from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'panel_status' == '__init__' else _il.import_module('.panel_status', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _PanelStatusMixinSplitMixin3:
    __slots__ = ()

    def device_payload(
        self,
        did: str,
        *,
        _route: Mapping[str, Any] | None = None,
        _transports: list[tuple[str, Any]] | None = None,
        _manual_keys: set[str] | None = None,
        _dev_reg: Any = None,
        _area_reg: Any = None,
        _ent_reg: Any = None,
        _home_overrides: Mapping[str, str] | None = None,
        _room_homes: tuple[dict[str, set[str]], dict[str, set[str]], set[str]] | None = None,
        _from_batch: bool = False,
    ) -> dict[str, Any]:
        """One ``unihome/devices`` row (docs/ui.md). Never carries tokens or keys."""
        info = self.hub.device(did)
        if info is None:
            return self._missing_device_payload(did)
        state_row, _route_dict = self._device_route_state(
            did, info, _route=_route, _transports=_transports, _skip_ha_merge=True
        )
        ent_rows = self.manager.entity_rows(did, _ent_reg=_ent_reg)
        grp_counts = disp.tally_entity_groups(ent_rows)
        dev_cat = _base.rt._infer_device_category(info.model or "", str(info.urn or ""), ent_rows)
        dev_name, dev_room = self._reg_name_and_room(did, info, _dev_reg=_dev_reg, _area_reg=_area_reg)
        extra = getattr(info, "extra", None) or {}
        base_home = str(extra.get("home") or extra.get("home_name") or "").strip() if isinstance(extra, Mapping) else ""
        if _from_batch:
            ovr_val = str((_home_overrides or {}).get(did) or "").strip()
            dev_home = ovr_val or base_home
        else:
            dev_home = self._resolve_device_home(
                did,
                dev_room,
                base_home,
                overrides=_home_overrides,
                room_homes=_room_homes,
            )
        row: dict[str, Any] = {
            **state_row,
            "name": dev_name,
            "model": info.model,
            **({"model_name": pname} if (pname := self.product_name(info.model)) else {}),
            "room": dev_room,
            **({"home": dev_home} if dev_home else {}),
            "protocol": info.protocol,
            "parent_did": info.parent_did,
            "category": dev_cat,
            "entity_groups": grp_counts,
            "entities": ent_rows,
            "excluded": did in self.excluded,
        }
        if info.ip:
            row["ip"] = info.ip
        if info.mac:
            row["mac"] = info.mac.upper()
        if isinstance(extra, Mapping):
            ha_id_val = str(extra.get("ha_id") or "").strip()
            vib_val = str(extra.get("vib") or "").strip()
            if ha_id_val:
                row["ha_id"] = ha_id_val
            if vib_val:
                row["vib"] = vib_val
            for gkey in ("members", "group_members", "child_dids", "member_dids"):
                raw_m = extra.get(gkey)
                if not raw_m and isinstance(extra.get("extra"), Mapping):
                    raw_m = extra["extra"].get(gkey)
                if isinstance(raw_m, (list, tuple, set)) and raw_m:
                    row["group_members"] = [str(x) for x in raw_m if x]
                    break
        if info.urn:
            row["urn"] = info.urn
        if dev_cat == "lock" or ".lock." in str(info.model or "").lower() or ":lock:" in str(info.urn or "").lower():
            video = getattr(self, "video", None)
            if video is not None:
                lc_eid = video.resolve_lock_camera_entity(did, dev_room)
                if lc_eid:
                    row["lock_camera_eid"] = lc_eid
                if not _from_batch:
                    row["camera_choices"] = video.list_camera_choices()
        sw = _base.rt.sw_version(info)
        if sw:
            row["fw_version"] = sw
        surl = _base.rt._spec_page_url(info.model, info.urn)
        if surl:
            row["spec_url"] = surl
        bk = self._bindkey(info, _manual_keys=_manual_keys)
        if bk is not None:
            row["bindkey"] = bk[0]
            if bk[1]:
                row["bindkey_source"] = bk[1]
        if (
            not _from_batch
            and getattr(getattr(self, "hass", None), "config_entries", None) is not None
            and (
                did.startswith(_base.rt._APPLIANCE_PREFIXES)
                or getattr(info, "protocol", "") in _base.rt._BRIDGED_PROTOCOLS
            )
        ):
            from ..ecosystems.appliances import merge_matched_ha_into_row

            merge_matched_ha_into_row(self.hass, row, include_entities=True, lang=self.language)
            if not row.get("home") and row.get("room"):
                inferred = self._resolve_device_home(
                    did,
                    str(row.get("room") or ""),
                    base_home,
                    overrides=_home_overrides,
                    room_homes=_room_homes,
                )
                if inferred:
                    row["home"] = inferred
        return row
    def path_metrics(self, did: str) -> dict[str, Any]:
        fn = getattr(self.stack.router, "metrics", None)
        if not callable(fn):
            return {}
        try:
            return dict(fn(did) or {})
        except Exception:
            return {}
    def explain(self, did: str) -> Any:
        """``router.explain(did)`` when the router offers it (lane route), else None."""
        fn = getattr(self.stack.router, "explain", None)
        if not callable(fn):
            return None
        try:
            return fn(did)
        except Exception:
            return None
    def route(self, did: str) -> dict[str, Any]:
        fn = getattr(self.stack.router, "snapshot", None)
        if not callable(fn):
            return {}
        try:
            return dict((fn([did]) or {}).get(did) or {})
        except Exception:
            return {}
    def status(self) -> dict[str, Any]:
        """Compact status for diagnostics (secret free)."""
        st = self.stack
        metrics = getattr(st.router, "metrics", None)
        snap = getattr(st, "snapshot", None)
        try:
            router = (snap() or {}).get("router") if callable(snap) else None
        except Exception:
            router = None
        return {
            "mode": self.entry.data.get("mode"),
            "cloud_logged_in": self.cloud_payload()["logged_in"],
            "account": self.account.summary() if self.account is not None else None,
            "warnings": list(getattr(st, "warnings", None) or []),
            "router": router,
            "router_metrics": _base.rt._safe(metrics),
            "ble": getattr(getattr(st, "ble", None), "stats", None),
            "transports": self.transport_rows(),
            "devices": len(self.hub.devices),
            "entities": len(self.manager.known),
            "uptime_s": round(_base.rt.time.time() - self.started),
        }
    # ---------------------------------------------------------------- pins

    def apply_pins(self) -> dict[str, str]:
        """Push the stored path pins (options ``pins``) into the router.

        A pin whose path cannot reach its device yet (cold boot, path still connecting) stays
        pending and is applied when the device shows up or comes online."""
        prev_pins = dict(getattr(self, "pins", {}) or {})
        want = {str(k): str(v) for k, v in (self.option("pins") or {}).items() if v}
        for did in set(self.pins) - set(want):
            self._router_pin(did, None)
        applied = {
            did: name
            for did, name in want.items()
            if self.pins.get(did) == name or self._router_pin(did, name)
        }
        self.pins = applied
        self.pending_pins = {d: n for d, n in want.items() if d not in applied}
        changed_dids = {
            did for did in set(prev_pins) | set(applied) if prev_pins.get(did) != applied.get(did)
        }
        if changed_dids:
            fast_bo = getattr(self, "_fast_occ_backoff", None)
            poll_bo = getattr(self, "_poll_backoff", None)
            for did in changed_dids:
                if isinstance(fast_bo, dict):
                    fast_bo.pop(did, None)
                if isinstance(poll_bo, dict):
                    poll_bo.pop(did, None)
            poll_task = getattr(self, "_poll_task", None)
            if (
                poll_task is not None
                and not poll_task.done()
                and int(getattr(self, "_poll_interval", 0) or 0) > _base.rt.FAST_OCCUPANCY_POLL_S
                and self._has_fast_occupancy_targets()
            ):
                self._restart_polling()
        return want
    def _retry_pin(self, did: str) -> None:
        name = self.pending_pins.get(did)
        if name is not None and self._router_pin(did, name, quiet=True):
            self.pins[did] = name
            del self.pending_pins[did]
    def _router_pin(self, did: str, name: str | None, *, quiet: bool = False) -> bool:
        pin = getattr(self.stack.router, "pin", None)
        if not callable(pin):
            return False
        try:
            # Pin by path name so multi-instance paths (e.g. "gateway_root#2") stay distinct.
            pin(did, name or None)
            return True
        except ValueError:
            if not quiet:
                _base.rt._LOG.info("path pin for one device waits until its path can reach it")
            return False
        except Exception as e:
            _base.rt._LOG.warning("router pin for one device failed: %s", type(e).__name__)
            return False
    def can_pin(self) -> bool:
        return callable(getattr(self.stack.router, "pin", None))
