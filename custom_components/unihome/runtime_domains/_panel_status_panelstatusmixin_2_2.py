# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get("__load_split_active__"):
    from . import panel_status as _pm
    globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith("__")})


class _PanelStatusMixinSplitMixin2:
    __slots__ = ()

    def hubs_payload(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        opts = self.options
        built: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            if r.get("built"):
                built.setdefault(r["kind"], []).append(r)
        xr = (built.get("xiaomihub") or [None])[0]
        xh_disabled = ((opts.get("transports") or {}).get("xiaomihub") or {}).get("enabled") is False
        xh = {"found": xr is not None, "name": "xiaomihub", "host": opts["xiaomihub"].get("host") or "",
              "state": xr["state"] if xr else ("disabled" if xh_disabled else "idle"),
              "rtt_ms": xr["rtt_ms"] if xr else None, "devices": xr["devices"] if xr else None,
              "channel": xr.get("channel") if xr else None}
        hosts = [str(h.get("host") or "") for h in opts.get("central_hosts") or []]
        exp_fn = getattr(self.account, "central_cert_expires", None)
        cert_exp = exp_fn() if callable(exp_fn) else None
        central = [{"name": r["name"], "host": r.get("host") or (hosts[i] if i < len(hosts) else ""),
                    "state": r["state"],
                    "channel": r.get("channel") or "mtls",
                    "rtt_ms": r["rtt_ms"], "devices": r["devices"],
                    "cert_expires": int(cert_exp) if cert_exp else None}
                   for i, r in enumerate(built.get("central_mips") or [])]
        if not central:
            pending_central: dict[str, dict[str, Any]] = {}
            snap_fn = getattr(getattr(self, "stack", None), "snapshot", None)
            snap = snap_fn() if callable(snap_fn) else None
            extra_hubs = snap.get("extra_hubs") if isinstance(snap, Mapping) else None
            for item in (*(extra_hubs or ()), *(opts.get("central_hosts") or ())):
                if isinstance(item, Mapping):
                    h_host = str(item.get("host") or "").strip()
                    h_name = str(item.get("name") or "").strip()
                else:
                    h_host = str(getattr(item, "host", "") or "").strip()
                    h_name = str(getattr(item, "name", "") or "").strip()
                if not h_host:
                    continue
                cur = pending_central.get(h_host)
                if cur is None:
                    pending_central[h_host] = {
                        "name": h_name or h_host,
                        "host": h_host,
                        "state": "waiting_certs",
                        "channel": "mtls",
                        "rtt_ms": None,
                        "devices": None,
                        "cert_expires": int(cert_exp) if cert_exp else None,
                    }
                elif h_name and cur["name"] == h_host:
                    cur["name"] = h_name
            central = list(pending_central.values())
        gw_rows = built.get("gateway_root") or []
        gw_by_host = {str(r["host"]): r for r in gw_rows if r.get("host")}
        raw_gateways = opts.get("gateways") or ()
        ip_to_model: dict[str, str] = {}
        if raw_gateways:
            for d_info in self.hub.devices.values():
                if d_info.ip and d_info.model and d_info.ip not in ip_to_model:
                    ip_to_model[d_info.ip] = d_info.model
        gateways = []
        for g in raw_gateways:
            if not isinstance(g, Mapping):
                continue
            g_host = g.get("host")
            r = gw_by_host.get(str(g_host), {}) if g_host else {}
            model = ip_to_model.get(g_host, "") if g_host else ""
            auto_rec = bool(g.get("auto_recover_mqtt", False))
            rec_snap = r.get("mqtt_recovery")
            if not isinstance(rec_snap, Mapping):
                rec_snap = {
                    "enabled": auto_rec,
                    "status": "idle",
                    "reason": "",
                    "hint": "",
                    "attempts": 0,
                    "max_attempts": 3,
                }
            gateways.append({
                "host": g_host,
                "name": g.get("model_class") or g_host,
                "model": model,
                "rooted": True,
                "state": r.get("state") or "idle",
                "devices": r.get("devices"),
                "last_error": str(r.get("last_error") or "")[:200],
                "auto_recover_mqtt": auto_rec,
                "mqtt_recovery": dict(rec_snap),
            })
        from ..ecosystems import aqara as aqara_mod

        platforms = list(getattr(self.stack, "platforms", None) or [])
        aqara = aqara_mod.hub_rows(opts, platforms)
        central_hosts = [
            {"host": str(h.get("host") or ""), "port": int(h.get("port") or 18883),
             "name": str(h.get("name") or "")}
            for h in opts.get("central_hosts") or []
            if isinstance(h, Mapping) and h.get("host")
        ]
        out: dict[str, Any] = {
            "xiaomihub": xh,
            "central": central,
            "central_hosts": central_hosts,
            "central_ssh": self.central_ssh_payload(opts),
            "gateways": gateways,
            "aqara": aqara,
        }
        zh_fn = getattr(aqara_mod, "zhonghong_hub_row", None)
        if callable(zh_fn):
            out["zhonghong"] = zh_fn(opts, platforms, getattr(self.stack, "transports", ()))
        return out
    def _migrate_in_advanced(self) -> bool:
        """Fast in-memory check for demoting the migration tab into Advanced."""
        opts = getattr(getattr(self, "entry", None), "options", None)
        if isinstance(opts, Mapping):
            panel = opts.get("panel")
            if isinstance(panel, Mapping) and panel.get("migration_adapted"):
                return True
        hub = getattr(self, "hub", None)
        devices = getattr(hub, "devices", None)
        if not devices:
            return False
        ce = getattr(getattr(self, "hass", None), "config_entries", None)
        async_entries = getattr(ce, "async_entries", None)
        if not callable(async_entries):
            return False
        try:
            entries = async_entries()
        except TypeError:
            entries = []
            for dom in _base.rt._MIGRATION_SOURCE_DOMAINS:
                try:
                    entries.extend(async_entries(dom) or ())
                except Exception:
                    return False
        except Exception:
            return False
        if entries is None:
            return False
        for ent in entries:
            if (
                getattr(ent, "domain", None) in _base.rt._MIGRATION_SOURCE_DOMAINS
                and getattr(ent, "disabled_by", None) is None
            ):
                return False
        return True
    def esphome_ble_proxies_payload(self) -> list[dict[str, Any]]:
        """Return BLE-proxy / Mesh-0x2A ESP32 nodes managed by ESPHome (zero I/O)."""
        from ..ecosystems.payload import find_mesh_pool_and_transport

        pool, _ = find_mesh_pool_and_transport(self)
        esp_mgr = getattr(self, "_esphome", None) or getattr(self, "esphome", None)
        esp_on = bool(esp_mgr is not None and self.is_esphome_enabled())

        mgr_by_id: dict[str, dict[str, Any]] = {}
        mgr_by_host: dict[str, dict[str, Any]] = {}
        if esp_on:
            alive_fn = getattr(esp_mgr, "_client_is_alive", None)
            for nid, rt_n in list((getattr(esp_mgr, "_nodes", None) or {}).items()):
                spec = getattr(rt_n, "spec", None)
                dinfo = getattr(rt_n, "device_info", None) or {}
                flags = int(dinfo.get("bluetooth_proxy_feature_flags") or 0) if isinstance(dinfo, Mapping) else 0
                mesh_svc = bool(getattr(rt_n, "supports_mesh_service", False))
                host = str(getattr(spec, "host", "") or "").strip()
                fname = str(getattr(spec, "friendly_name", "") or getattr(spec, "name", "") or nid).strip()
                conn = bool(alive_fn(rt_n)) if callable(alive_fn) else bool(getattr(rt_n, "connected", False))
                cl_rtt = getattr(getattr(rt_n, "client", None), "rtt_ms", None)
                rec = {
                    "node_id": str(nid),
                    "name": fname or str(nid),
                    "host": host,
                    "connected": conn,
                    "rtt_ms": round(float(cl_rtt), 1) if isinstance(cl_rtt, (int, float)) and cl_rtt > 0 else None,
                    "ble_capable": flags > 0 or mesh_svc,
                    "supports_adv_tx": mesh_svc,
                }
                mgr_by_id[str(nid)] = rec
                if host:
                    mgr_by_host[host.lower()] = rec

        merged: dict[str, dict[str, Any]] = {}
        seen_hosts: set[str] = set()
        raw_proxies = getattr(pool, "proxies", None) if pool is not None else None
        if isinstance(raw_proxies, Mapping):
            for pkey, prow in raw_proxies.items():
                if not isinstance(prow, Mapping):
                    continue
                pid = str(prow.get("node_id") or prow.get("proxy_id") or pkey).strip()
                phost = str(prow.get("host") or "").strip()
                mrec = mgr_by_id.get(pid) or (mgr_by_host.get(phost.lower()) if phost else None)
                host = phost or (mrec["host"] if mrec else "")
                raw_name = str(prow.get("name") or "").strip()
                name = (
                    mrec["name"]
                    if (mrec and (not raw_name or raw_name == pid))
                    else (raw_name or (mrec["name"] if mrec else pid))
                )
                prtt = prow.get("rtt_ms")
                rtt_ms = (
                    round(float(prtt), 1)
                    if isinstance(prtt, (int, float)) and prtt > 0
                    else (mrec["rtt_ms"] if mrec else None)
                )
                conn = bool(prow.get("connected")) or bool(mrec and mrec["connected"])
                key = host.lower() if host else pid.lower()
                if host:
                    seen_hosts.add(host.lower())
                merged[key] = {
                    "proxy_id": str(prow.get("proxy_id") or pid),
                    "node_id": mrec["node_id"] if mrec else pid,
                    "name": name,
                    "room": str(prow.get("room") or "").strip(),
                    "host": host,
                    "connected": conn,
                    "rtt_ms": rtt_ms,
                    "role": str(prow.get("role") or "").strip(),
                    "assigned_devices": int(prow.get("assigned_devices") or 0),
                    "supports_adv_tx": bool(prow.get("supports_adv_tx") or (mrec and mrec["supports_adv_tx"])),
                }

        for nid, mrec in mgr_by_id.items():
            if not mrec["ble_capable"]:
                continue
            hlow = mrec["host"].lower() if mrec["host"] else ""
            if (hlow and hlow in seen_hosts) or nid.lower() in merged:
                continue
            key = hlow or nid.lower()
            merged[key] = {
                "proxy_id": nid,
                "node_id": nid,
                "name": mrec["name"],
                "room": "",
                "host": mrec["host"],
                "connected": mrec["connected"],
                "rtt_ms": mrec["rtt_ms"],
                "role": "",
                "assigned_devices": 0,
                "supports_adv_tx": mrec["supports_adv_tx"],
            }

        role_rank = {"primary": 0, "secondary": 1, "follower": 2, "standby": 3}
        return sorted(
            merged.values(),
            key=lambda r: (
                0 if r["connected"] else 1,
                role_rank.get(r["role"], 4),
                r["name"].lower(),
            ),
        )
    def status_payload(self) -> dict[str, Any]:
        """``unihome/status`` (docs/ui.md)."""
        rows = self.transport_rows()
        if not self.latency_history:
            self.sample_latency(rows)
        return {
            "version": self._cached_integration_version(),
            "counts": self.counts(),
            "transports": rows,
            "latency_history": {k: list(v) for k, v in self.latency_history.items()},
            "cloud": self.cloud_payload(),
            "hubs": self.hubs_payload(rows),
            "mode": self.entry.data.get("mode"),
            "warnings": list(getattr(self.stack, "warnings", None) or []),
            "uptime_s": round(_base.rt.time.time() - self.started),
            "excluded": len(self.excluded),
            "hidden_tabs": hidden_tabs_from_options(dict(self.entry.options)),
            "features": {
                **DEFAULT_FEATURES,
                **(raw_feat if isinstance((raw_feat := self.option("features")), Mapping) else {}),
            },
            "migrate_in_advanced": self._migrate_in_advanced(),
            "ble_self_heal_history": (
                self._mesh_self_healer.history_list()
                if getattr(self, "_mesh_self_healer", None) is not None
                else []
            ),
            "ble_self_heal_pending": (
                self._mesh_self_healer._pending_manual_rows()
                if getattr(self, "_mesh_self_healer", None) is not None
                else []
            ),
            "esphome_ble_proxies": self.esphome_ble_proxies_payload(),
            "router_ble_proxies": (
                self._router_ble.snapshot()
                if getattr(self, "_router_ble", None) is not None
                else []
            ),
        }
    def devices_payload(self) -> dict[str, Any]:
        from ..core.ha_entity_cards import collect_panel_device_rows as collect_ha_entity_card_rows
        from ..ecosystems.appliances import collect_bridged_ha_devices

        dids = list(self.hub.devices)
        home_overrides = self._home_overrides()
        if dids:
            routes = self._routes_batch(dids)
            transports = self._router_transports()
            manual_keys = {k.upper() for k in (self.option("ble_bindkeys") or {})}
            dev_reg, area_reg = self._reg_lookups()
            ent_reg = self._ent_reg_lookup()
            dev_rows = [
                self.device_payload(
                    d,
                    _route=routes.get(d),
                    _transports=transports,
                    _manual_keys=manual_keys,
                    _dev_reg=dev_reg,
                    _area_reg=area_reg,
                    _ent_reg=ent_reg,
                    _home_overrides=home_overrides,
                    _from_batch=True,
                )
                for d in dids
            ]
        else:
            dev_rows = []
        bridged = collect_bridged_ha_devices(self.hass, dev_rows, excluded=self.excluded, lang=self.language)
        video = getattr(self, "video", None)
        if video is not None:
            bridged.extend(video.collect_panel_device_rows())
        lg_mgr = getattr(self, "light_groups", None)
        if lg_mgr is not None:
            bridged.extend(lg_mgr.collect_panel_device_rows())
        if self.is_esphome_enabled() and self.esphome_bridge is not None:
            existing_esp = dev_rows if not bridged else (bridged if not dev_rows else dev_rows + bridged)
            bridged.extend(
                self.esphome_bridge.collect_panel_device_rows(
                    existing_esp, excluded=self.excluded, lang=self.language
                )
            )
        raw_cards = self.option("ha_entity_cards")
        if raw_cards:
            existing_eids = {
                str(e.get("entity_id") or "").strip().lower()
                for row in (dev_rows + bridged)
                for e in (row.get("entities") or ())
                if isinstance(e, Mapping) and e.get("entity_id")
            }
            bridged.extend(
                collect_ha_entity_card_rows(
                    self.hass,
                    raw_cards,
                    existing_entity_ids=existing_eids,
                    lang=self.language,
                )
            )
        if home_overrides:
            for r in bridged:
                did_s = str(r.get("did") or "")
                ov = home_overrides.get(did_s)
                if ov:
                    r["home"] = ov
        self._bridged_ha_cache = {str(r["did"]): r for r in bridged if r.get("did")}
        if bridged:
            dev_rows.extend(bridged)
        room_homes = self._home_lookup_maps(dev_rows, overrides=home_overrides)
        for r in dev_rows:
            if not r.get("home") and r.get("room"):
                inferred_home = self._resolve_device_home(
                    str(r.get("did") or ""),
                    str(r.get("room") or ""),
                    "",
                    overrides=home_overrides,
                    room_homes=room_homes,
                )
                if inferred_home:
                    r["home"] = inferred_home
        rooms_set = {
            str(r["room"])
            for r in dev_rows
            if not r.get("removed") and not r.get("excluded") and r.get("room")
        }
        if not dids and self.account is not None:
            rooms_set |= {str(r) for r in (self.account.summary().get("rooms") or []) if r}
        return {
            "devices": dev_rows,
            "rooms": sorted(rooms_set),
            "rev": int(getattr(self, "_devices_rev", 1) or 1),
        }
    def _routes_batch(self, dids: list[str]) -> dict[str, dict[str, Any]]:
        fn = getattr(self.stack.router, "snapshot", None)
        if not callable(fn) or not dids:
            return {}
        try:
            snap = fn(dids) or {}
            return {d: dict(v) for d, v in snap.items() if isinstance(v, Mapping)}
        except Exception:
            return {}
    def _bindkey(self, info: Any, _manual_keys: set[str] | None = None) -> tuple[str, str | None] | None:
        if info.protocol not in ("ble", "mesh", "ble_mesh") and not info.mac:
            return None
        manual = (
            _manual_keys
            if _manual_keys is not None
            else {k.upper() for k in (self.option("ble_bindkeys") or {})}
        )
        if info.mac and info.mac.upper() in manual:
            return "set", "manual"
        src = self.account.bindkey_source(info.did) if self.account is not None and hasattr(
            self.account, "bindkey_source") else None
        if src:
            return "set", src
        if info.protocol in ("ble", "mesh", "ble_mesh"):
            return "missing", None
        return None
    def _badge_explain(self, did: str, route: Mapping[str, Any]) -> Any:
        if "reason" in route:
            router = getattr(self.stack, "router", None)
            cls, orig_ex = _base.rt._transport_router_explain()
            if (
                cls is not None
                and type(router) is cls
                and "explain" not in getattr(router, "__dict__", {})
                and type(router).explain is orig_ex
            ):
                p0 = route.get("path")
                order = [p0, *(route.get("fallbacks") or ())] if p0 else []
                return {"order": order, "reason": route.get("reason")}
        return self.explain(did)
    def _device_route_state(
        self,
        did: str,
        info: Any,
        *,
        _route: Mapping[str, Any] | None = None,
        _transports: list[tuple[str, Any]] | None = None,
        _skip_ha_merge: bool = False,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Compute live route telemetry, path list, and route badge for *did*."""
        route = dict(_route) if _route is not None else self.route(did)
        router = getattr(self.stack, "router", None)
        tr_cls, _ = _base.rt._transport_router_explain()
        fast_summary = (
            getattr(router, "path_summary", None)
            if tr_cls is not None
            and type(router) is tr_cls
            and "metrics" not in getattr(router, "__dict__", {})
            and "path_metrics" not in self.__dict__
            else None
        )
        metrics = None if callable(fast_summary) else self.path_metrics(did)
        paths = []
        for name, t in (_transports if _transports is not None else self._router_transports()):
            kind_s = sa.kind_str(t.kind)
            try:
                reachable = bool(t.can_reach(did))
            except Exception:
                continue
            if not reachable:
                if kind_s not in _base.rt.LOCAL_KINDS:
                    continue
                has_p = getattr(t, "has_push", None)
                try:
                    if not (callable(has_p) and bool(has_p(did))):
                        continue
                except Exception:
                    continue
            h = getattr(t, "health", None)
            if fast_summary is not None:
                p50, is_open = fast_summary(t, did, name)
            else:
                m = (metrics or {}).get(name) or {}
                p50 = m.get("p50_ms")
                is_open = m.get("circuit") == "open"
            if p50 is None:
                p50 = getattr(h, "rtt_ms_ewma", None)
            paths.append({
                "name": name,
                "kind": kind_s,
                "p50_ms": p50,
                "available": bool(getattr(h, "connected", False)) and not is_open,
            })
        pinned = route.get("pinned", self.pins.get(did))
        sources = sorted(sa.kind_str(s) for s in self.hub.sources(did))
        chosen_path = route.get("path") or (paths[0]["name"] if paths else None)
        chosen_kind = route.get("kind") or (paths[0]["kind"] if paths else None)
        chosen_p50 = route.get("p50_ms")
        if chosen_p50 is None and chosen_path:
            for p_row in paths:
                if p_row.get("name") == chosen_path and p_row.get("p50_ms") is not None:
                    chosen_p50 = p_row["p50_ms"]
                    break
        fallbacks = list(route.get("fallbacks") or [p["name"] for p in paths[1:]])
        promoted_local_push = False
        if not pinned and (not chosen_kind or chosen_kind in bdg.CLOUD_KINDS):
            for p_row in paths:
                if p_row.get("available") and p_row.get("kind") in _base.rt.LOCAL_KINDS and p_row.get("kind") != "ble":
                    if chosen_path and chosen_path != p_row["name"] and chosen_path not in fallbacks:
                        fallbacks.insert(0, chosen_path)
                    chosen_path = p_row["name"]
                    chosen_kind = p_row["kind"]
                    chosen_p50 = p_row.get("p50_ms")
                    promoted_local_push = True
                    break
        ble = getattr(getattr(self, "stack", None), "ble", None)
        can_reach_ble = getattr(ble, "can_reach", None) if ble is not None else None
        router_push = getattr(router, "push_sources", None)
        ble_seen = bool(
            "ble" in sources
            or (callable(can_reach_ble) and can_reach_ble(did))
            or (callable(router_push) and any(sa.kind_str(k) == "ble" for k in (router_push(did) or ())))
        )
        promoted_ble = False
        if ble_seen:
            if not any(p.get("kind") == "ble" for p in paths):
                ble_entry = {"name": "ble", "kind": "ble", "p50_ms": None, "available": True}
                if not chosen_kind or chosen_kind in bdg.CLOUD_KINDS:
                    paths.insert(0, ble_entry)
                else:
                    paths.append(ble_entry)
            if not pinned and (not chosen_kind or chosen_kind in bdg.CLOUD_KINDS):
                if chosen_path and chosen_path != "ble" and chosen_path not in fallbacks:
                    fallbacks.insert(0, chosen_path)
                chosen_path = "ble"
                chosen_kind = "ble"
                chosen_p50 = None
                promoted_ble = True
        healer = getattr(self, "_mesh_self_healer", None)
        pending_reset = bool(healer is not None and healer.is_pending_reset_did(did))
        state_row: dict[str, Any] = {
            "did": did,
            "online": self.available(did),
            "pending_reset": pending_reset,
            "path": chosen_path,
            "kind": chosen_kind,
            "p50_ms": chosen_p50,
            "p95_ms": route.get("p95_ms"),
            "circuit": route.get("circuit"),
            "fallbacks": fallbacks,
            "pinned": pinned or None,
            "paths": paths,
            "sources": sources,
        }
        explain = (
            {"order": [chosen_path, *fallbacks], "reason": "ble_push"}
            if promoted_ble
            else (
                {"order": [chosen_path, *fallbacks], "reason": "local_push"}
                if promoted_local_push
                else self._badge_explain(did, route)
            )
        )
        state_row["badge"] = bdg.route_badge(state_row, explain, lang=self.language)
        if (
            not _skip_ha_merge
            and getattr(getattr(self, "hass", None), "config_entries", None) is not None
            and (
                did.startswith(_base.rt._APPLIANCE_PREFIXES)
                or getattr(info, "protocol", "") in _base.rt._BRIDGED_PROTOCOLS
            )
        ):
            from ..ecosystems.appliances import _active_bridged_entries, merge_matched_ha_into_row

            if _active_bridged_entries(self.hass):
                tmp_keys: list[str] = []
                for k, v in (
                    ("mac", getattr(info, "mac", None)),
                    ("model", getattr(info, "model", None)),
                    ("name", getattr(info, "name", None)),
                ):
                    if v and k not in state_row:
                        state_row[k] = v
                        tmp_keys.append(k)
                info_extra = getattr(info, "extra", None)
                if isinstance(info_extra, Mapping):
                    for k in ("ha_id", "vib"):
                        v = info_extra.get(k)
                        if v and k not in state_row:
                            state_row[k] = v
                            tmp_keys.append(k)
                try:
                    merge_matched_ha_into_row(
                        self.hass, state_row, include_entities=False, lang=self.language
                    )
                finally:
                    for k in tmp_keys:
                        state_row.pop(k, None)
        return state_row, route
    def _missing_device_payload(self, did: str) -> dict[str, Any]:
        cached = self._bridged_ha_cache.get(did)
        if cached is not None:
            return dict(cached)
        if did.startswith("ha_"):
            from ..ecosystems.appliances import collect_bridged_ha_devices

            for row in collect_bridged_ha_devices(self.hass, (), excluded=self.excluded):
                self._bridged_ha_cache[str(row["did"])] = row
            if did in self._bridged_ha_cache:
                return dict(self._bridged_ha_cache[did])
        if did.startswith("video_") and getattr(self, "video", None) is not None:
            for row in self.video.collect_panel_device_rows():
                self._bridged_ha_cache[str(row["did"])] = row
            if did in self._bridged_ha_cache:
                return dict(self._bridged_ha_cache[did])
        if did.startswith("group.uh_") and getattr(self, "light_groups", None) is not None:
            for row in self.light_groups.collect_panel_device_rows():
                self._bridged_ha_cache[str(row["did"])] = row
            if did in self._bridged_ha_cache:
                return dict(self._bridged_ha_cache[did])
        if did.startswith("ha_ent:"):
            from ..core.ha_entity_cards import collect_panel_device_rows as collect_ha_entity_card_rows

            for row in collect_ha_entity_card_rows(self.hass, self.option("ha_entity_cards"), lang=self.language):
                self._bridged_ha_cache[str(row["did"])] = row
            if did in self._bridged_ha_cache:
                return dict(self._bridged_ha_cache[did])
        return {"did": did, "removed": True}
    def device_state_payload(
        self,
        did: str,
        *,
        _route: Mapping[str, Any] | None = None,
        _transports: list[tuple[str, Any]] | None = None,
        _ent_reg: Any = None,
    ) -> dict[str, Any]:
        """Lightweight incremental push payload for prop/availability/route updates."""
        info = self.hub.device(did)
        if info is None:
            return self._missing_device_payload(did)
        row, _ = self._device_route_state(did, info, _route=_route, _transports=_transports)
        cur_vals_fn = getattr(self.manager, "entity_cur_vals", None)
        if callable(cur_vals_fn):
            evals = cur_vals_fn(did, _ent_reg=_ent_reg)
            if evals:
                row["entity_vals"] = evals
        return row
