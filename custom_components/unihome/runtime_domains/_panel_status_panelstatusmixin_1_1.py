# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get("__load_split_active__"):
    from . import panel_status as _pm
    globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith("__")})


class _PanelStatusMixinSplitMixin1:
    __slots__ = ()

    def _flush_shared_logs(self) -> None:
        self._shared_log_handle = None
        pending = getattr(self, "_shared_log_pending", None)
        if not pending or getattr(self, "_stopped", False) or not self._panel_subs:
            if pending is not None:
                pending.clear()
            return
        if getattr(self, "_pushing_shared_log", False):
            return
        batch = list(pending)
        pending.clear()
        self._pushing_shared_log = True
        try:
            for item in batch:
                if getattr(self, "_stopped", False) or not self._panel_subs:
                    break
                self.panel_push("log", item)
        finally:
            self._pushing_shared_log = False
        if (
            pending
            and self._shared_log_handle is None
            and not getattr(self, "_stopped", False)
            and self._panel_subs
        ):
            loop = getattr(self.hass, "loop", None)
            if loop is not None:
                self._shared_log_handle = loop.call_later(PUSH_COALESCE_S, self._flush_shared_logs)
    def _on_shared_log_row(self, row: dict[str, Any]) -> None:
        if (
            getattr(self, "_stopped", False)
            or not self._panel_subs
            or getattr(self, "_suppress_shared_log_recursion", False)
        ):
            return
        if self._shared_log_handle is None and not getattr(self, "_pushing_shared_log", False):
            self._pushing_shared_log = True
            try:
                self.panel_push("log", row)
            finally:
                self._pushing_shared_log = False
            loop = getattr(self.hass, "loop", None)
            if (
                self._shared_log_handle is None
                and not getattr(self, "_stopped", False)
                and self._panel_subs
                and loop is not None
            ):
                self._shared_log_handle = loop.call_later(PUSH_COALESCE_S, self._flush_shared_logs)
            return
        pending = self._shared_log_pending
        if pending is None:
            pending = self._shared_log_pending = collections.deque(maxlen=128)
        pending.append(row)
        if self._shared_log_handle is None and not getattr(self, "_pushing_shared_log", False):
            loop = getattr(self.hass, "loop", None)
            if loop is not None:
                self._shared_log_handle = loop.call_later(PUSH_COALESCE_S, self._flush_shared_logs)
    def _shared_log_listener(self, row: dict[str, Any]) -> None:
        if getattr(self, "_stopped", False) or not self._panel_subs:
            return
        loop = getattr(self.hass, "loop", None)
        if loop is not None:
            try:
                if _base.rt.asyncio.get_running_loop() is loop:
                    self._on_shared_log_row(row)
                    return
            except RuntimeError:
                pass
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(self._on_shared_log_row, row)
            return
        self.panel_push("log", row)
    def panel_subscribe(self, cb: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        """Push ``{event, data}`` messages (docs/ui.md, ``unihome/subscribe``) to ``cb``."""
        closed = False

        def safe_cb(payload: dict[str, Any]) -> None:
            if closed:
                return
            try:
                cb(payload)
            except Exception:
                if payload.get("event") == "log":
                    prev_sup = getattr(self, "_suppress_shared_log_recursion", False)
                    self._suppress_shared_log_recursion = True
                    try:
                        _base.rt._LOG.debug("panel subscriber callback failed", exc_info=True)
                    finally:
                        self._suppress_shared_log_recursion = prev_sup
                else:
                    _base.rt._LOG.debug("panel subscriber callback failed", exc_info=True)

        self._panel_subs.append(safe_cb)
        loop = getattr(self.hass, "loop", None)
        if self._shared_log_pending is None:
            self._shared_log_pending = collections.deque(maxlen=128)
        if self._shared_log_cb is None:
            self._shared_log_cb = self._shared_log_listener
        if self._shared_log_cb not in self.logs.listeners:
            self.logs.listeners.append(self._shared_log_cb)
        if self._sample_handle is None and not getattr(self, "_stopped", False) and self._panel_subs and loop is not None:
            self._sample_handle = loop.call_later(_base.rt.SAMPLE_S, self._sample)

        def _unsub() -> None:
            nonlocal closed
            if closed:
                return
            closed = True
            if safe_cb in self._panel_subs:
                self._panel_subs.remove(safe_cb)
            if not self._panel_subs:
                if self._shared_log_handle is not None:
                    self._shared_log_handle.cancel()
                    self._shared_log_handle = None
                if self._shared_log_pending is not None:
                    self._shared_log_pending.clear()
                    self._shared_log_pending = None
                if self._shared_log_cb is not None and self._shared_log_cb in self.logs.listeners:
                    self.logs.listeners.remove(self._shared_log_cb)
                self._shared_log_cb = None
                if self._sample_handle is not None:
                    self._sample_handle.cancel()
                    self._sample_handle = None
                if self._flush_handle is not None:
                    self._flush_handle.cancel()
                    self._flush_handle = None
                if getattr(self, "_health_handle", None) is not None:
                    self._health_handle.cancel()
                    self._health_handle = None
                self._dirty.clear()
                state_only = getattr(self, "_dirty_state_only", None)
                if state_only is not None:
                    state_only.clear()

        return _unsub
    def bump_devices_rev(self) -> tuple[int, int]:
        """Advance and return ``(base_rev, rev)`` for versioned panel device deltas."""
        cur = int(getattr(self, "_devices_rev", 1) or 1)
        nxt = cur + 1
        self._devices_rev = nxt
        return cur, nxt
    def panel_push(self, event: str, data: Any) -> None:
        if not self._panel_subs:
            return
        msg = {"event": event, "data": data}
        for cb in tuple(self._panel_subs):
            try:
                cb(msg)
            except Exception:
                _base.rt._LOG.debug("panel push failed")
    @callback
    def _flush_panel(self) -> None:
        self._flush_handle = None
        state_only_cur = getattr(self, "_dirty_state_only", None)
        if getattr(self, "_stopped", False):
            self._dirty.clear()
            if state_only_cur is not None:
                state_only_cur.clear()
            return
        dids, self._dirty = self._dirty, set()
        if state_only_cur is not None:
            state_only = state_only_cur
            self._dirty_state_only = set()
        else:
            state_only = set()
        if not dids or not self._panel_subs:
            return
        ordered = sorted(dids)
        items = self._build_device_delta_items(ordered, state_only)
        if len(items) == 1:
            self.panel_push("device", items[0])
        elif items:
            base_rev, rev = self.bump_devices_rev()
            self.panel_push("devices_delta", {"items": items, "base_rev": base_rev, "rev": rev})
    def sample_latency(self, rows: list[dict[str, Any]] | None = None) -> list[tuple[str, float]]:
        """Record one p50 sample per path; returns what was recorded."""
        out = []
        for row in (rows if rows is not None else self.transport_rows()):
            v = row.get("rtt_ms")
            if v is None:
                continue
            h = self.latency_history.setdefault(row["name"], collections.deque(maxlen=_base.rt.HISTORY))
            h.append(round(float(v), 2))
            out.append((row["name"], h[-1]))
        return out
    def _on_path_health(self, _t: Any) -> None:
        """A path's health changed (supervisor hook): Path Health gets a ``status`` push
        within ``PUSH_COALESCE_S`` instead of waiting for the next latency sample."""
        if getattr(self, "_stopped", False) or not self._panel_subs \
                or getattr(self, "_health_handle", None) is not None:
            return
        self._health_handle = self.hass.loop.call_later(PUSH_COALESCE_S, self._push_path_health)
    @callback
    def _push_path_health(self) -> None:
        self._health_handle = None
        if getattr(self, "_stopped", False) or not self._panel_subs:
            return
        self.panel_push("status", {"counts": self.counts(), "transports": self.transport_rows(), "esphome_ble_proxies": self.esphome_ble_proxies_payload()})
    @callback
    def _sample(self) -> None:
        self._sample_handle = None
        if getattr(self, "_stopped", False) or not self._panel_subs:
            return
        rows = self.transport_rows()
        for name, v in self.sample_latency(rows):
            self.panel_push("latency", {"path": name, "p50_ms": v})
        self.panel_push("status", {"counts": self.counts(), "transports": rows, "esphome_ble_proxies": self.esphome_ble_proxies_payload()})
        self._sample_handle = self.hass.loop.call_later(_base.rt.SAMPLE_S, self._sample)
    # ------------------------------------------------------------ panel data

    def _router_transports(self) -> list[tuple[str, Any]]:
        stack = getattr(self, "stack", None)
        if stack is None:
            return []
        router = getattr(stack, "router", None)
        name_of = getattr(router, "name_of", None)
        out = []
        for t in getattr(stack, "transports", None) or []:
            try:
                name = name_of(t) if callable(name_of) else sa.kind_str(t.kind)
            except Exception:
                name = sa.kind_str(t.kind)
            out.append((name, t))
        return out
    def counts(self) -> dict[str, int]:
        excluded = self.excluded
        if "available" in self.__dict__:
            devs = [d for d in self.hub.devices.values() if d.did not in excluded]
            online = sum(1 for d in devs if self.available(d.did))
            return {"devices": len(devs), "online": online, "offline": len(devs) - online,
                    "entities": len(self.manager.known)}
        total = 0
        online = 0
        for did, info in self.hub.devices.items():
            if did in excluded:
                continue
            total += 1
            if info.online is not False or did.startswith("proxy."):
                online += 1
        return {"devices": total, "online": online, "offline": total - online,
                "entities": len(self.manager.known)}
    def transport_rows(self) -> list[dict[str, Any]]:
        """``status.transports``: one row per router path, plus decision rows for paths not built."""
        decisions = {r["kind"]: r for r in sa.health_rows(self.stack)}
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        excluded = self.excluded
        dids = [d for d in self.hub.devices if d not in excluded] if excluded else self.hub.devices
        router_trs = self._router_transports()
        prefix_counts: dict[str, int] = {}
        tr_prefixes: list[str] = []
        for _, tr in router_trs:
            iid = str(getattr(getattr(tr, "health", None), "instance_id", "") or "")
            pfx = iid.split(":", 1)[0].lower() if ":" in iid else ""
            if pfx in _base.rt._BRAND_TRANSPORT_PREFIXES:
                prefix_counts[pfx] = prefix_counts.get(pfx, 0) + 1
                tr_prefixes.append(pfx)
            else:
                tr_prefixes.append("")
        prefix_idx: dict[str, int] = {}
        tr_by_row_name: dict[str, Any] = {}
        for (name, t), pfx in zip(router_trs, tr_prefixes):
            tr_by_row_name[name] = t
            kind = sa.kind_str(t.kind)
            seen.add(kind)
            h = getattr(t, "health", None)
            d = decisions.get(kind, {})
            if pfx:
                prefix_idx[pfx] = prefix_idx.get(pfx, 0) + 1
                label = f"{pfx}#{prefix_idx[pfx]}" if prefix_counts.get(pfx, 0) > 1 else pfx
            else:
                label = name
            try:
                can_reach = t.can_reach
                standby_fn = getattr(t, "is_standby_for", None)
                if callable(standby_fn):
                    n = sum(1 for did in dids if can_reach(did) and not standby_fn(did))
                else:
                    n = sum(1 for did in dids if can_reach(did))
                if n == 0 and hasattr(t, "watched"):
                    n = sum(1 for did in (t.watched or ()) if did not in excluded)
            except Exception:
                n = 0
            connected = bool(getattr(h, "connected", False))
            raw_state = str(getattr(h, "state", "") or "")
            if connected and raw_state in ("", "idle"):
                raw_state = "connected"
            row_rtt = getattr(h, "rtt_ms_ewma", None)
            if connected:
                pool_obj = getattr(t, "pool", None)
                best_fn = getattr(pool_obj, "best_proxy_rtt_ms", None) if pool_obj is not None else None
                if callable(best_fn):
                    with contextlib.suppress(Exception):
                        proxy_rtt = best_fn()
                        if isinstance(proxy_rtt, (int, float)) and proxy_rtt > 0.0:
                            row_rtt = float(proxy_rtt)
            row_data: dict[str, Any] = {
                "name": name, "label": label, "kind": kind,
                "state": raw_state or ("connected" if connected else "idle"),
                "connected": connected,
                "rtt_ms": row_rtt,
                "errors": int(getattr(h, "errors", 0) or 0),
                "last_error": str(getattr(h, "last_error", "") or "")[:200],
                "last_error_type": str(getattr(h, "last_error_type", "") or "")[:80],
                "devices": n,
                "push": bool(getattr(t, "supports_push", False)),
                "host": _base.rt._host_of(t),
                "channel": getattr(t, "channel", None),
                "enabled": d.get("enabled", True), "source": d.get("source", "auto"),
                "reason": d.get("reason", ""), "built": True,
            }
            rec_fn = getattr(t, "recovery_snapshot", None)
            if callable(rec_fn):
                with contextlib.suppress(Exception):
                    row_data["mqtt_recovery"] = rec_fn()
            rows.append(row_data)
        for kind, d in decisions.items():
            if kind in seen:
                continue
            state = (
                "disabled"
                if d.get("enabled") is False and d.get("source") == "config"
                else (d.get("state") or "idle")
            )
            rows.append({"name": kind, "label": kind, "kind": kind,
                         "state": state,
                         "connected": False, "rtt_ms": None, "errors": 0,
                         "last_error": str(d.get("error") or "")[:200], "last_error_type": "", "devices": 0, "push": False,
                         "enabled": d.get("enabled"), "source": d.get("source"), "reason": d.get("reason", ""),
                         "built": False})
        if "ble" not in seen:
            ble = getattr(self.stack, "ble", None)
            if ble is not None:
                ble_src = getattr(self.stack, "ble_source", None)
                ble_frames = int((getattr(ble, "stats", None) or {}).get("frames", 0) or 0)
                esp_mgr = getattr(self, "_esphome", None)
                esp_ble = bool(
                    esp_mgr is not None
                    and self.is_esphome_enabled()
                    and getattr(esp_mgr, "_ble_adv_callback", None) is not None
                    and any(
                        getattr(rt_n, "connected", False)
                        and int((getattr(rt_n, "device_info", None) or {}).get("bluetooth_proxy_feature_flags") or 0) > 0
                        for rt_n in (getattr(esp_mgr, "_nodes", None) or {}).values()
                    )
                )
                can_reach_ble = getattr(ble, "can_reach", None)
                ble_devs = 0
                for did in dids:
                    if (callable(can_reach_ble) and can_reach_ble(did)) or any(
                        sa.kind_str(s) == "ble" for s in self.hub.sources(did)
                    ):
                        ble_devs += 1
                if getattr(ble_src, "active", False) or esp_ble or ble_frames > 0 or ble_devs > 0:
                    ble_rtt: float | None = None
                    if getattr(ble_src, "active", False):
                        src_rtt = getattr(ble_src, "rtt_ms", None)
                        ble_rtt = float(src_rtt) if isinstance(src_rtt, (int, float)) and src_rtt > 0.0 else 0.4
                    if esp_mgr is not None and self.is_esphome_enabled():
                        proxy_rtts: list[float] = []
                        for rt_n in (getattr(esp_mgr, "_nodes", None) or {}).values():
                            if not getattr(rt_n, "connected", False):
                                continue
                            flags = int((getattr(rt_n, "device_info", None) or {}).get("bluetooth_proxy_feature_flags") or 0)
                            if flags <= 0:
                                continue
                            cl_rtt = getattr(getattr(rt_n, "client", None), "rtt_ms", None)
                            if isinstance(cl_rtt, (int, float)) and cl_rtt > 0.0:
                                proxy_rtts.append(float(cl_rtt))
                        if proxy_rtts:
                            min_p = min(proxy_rtts)
                            ble_rtt = min_p if ble_rtt is None else min(ble_rtt, min_p)
                    if ble_rtt is None:
                        for r_item in rows:
                            if r_item.get("kind") == "esphome_mesh" and isinstance(r_item.get("rtt_ms"), (int, float)):
                                ble_rtt = float(r_item["rtt_ms"])
                                break
                    rows.append({
                        "name": "ble", "label": "ble", "kind": "ble",
                        "state": "connected", "connected": True,
                        "rtt_ms": ble_rtt, "errors": 0, "last_error": "", "last_error_type": "",
                        "devices": ble_devs, "push": True, "host": "", "channel": "passive",
                        "enabled": True, "source": "auto", "reason": "passive BLE / ESPHome proxy", "built": True,
                    })
        if any(r.get("kind") == "central_mips" and r.get("connected") for r in rows):
            for r in rows:
                if (
                    r.get("kind") == "central_mips"
                    and r.get("built")
                    and not r.get("connected")
                    and not r.get("devices")
                    and r.get("state") in ("idle", "connecting", "no_hub")
                ):
                    r["state"] = "standby"
                    r["errors"] = 0
                    r["last_error"] = ""
                    r["last_error_type"] = ""
        gw_root_connected = [r for r in rows if r.get("kind") == "gateway_root" and r.get("connected")]
        if gw_root_connected:
            connected_local_trs = [
                tr
                for _, tr in router_trs
                if bool(getattr(getattr(tr, "health", None), "connected", False))
                and sa.kind_str(tr.kind) not in ("cloud", "cloud_push", "ha_cloud")
            ]
            for r in rows:
                if r.get("kind") != "gateway_root" or not r.get("built"):
                    continue
                t = tr_by_row_name.get(r["name"])
                bridge = getattr(t, "bridge", None) if t is not None else None
                gw_did_fn = getattr(bridge, "_gateway_did", None) if bridge is not None else None
                gw_did = gw_did_fn() if callable(gw_did_fn) else ""
                if r.get("connected"):
                    if not any(o is not r for o in gw_root_connected):
                        continue
                    can_reach = getattr(t, "can_reach", None)
                    standby_fn = getattr(t, "is_standby_for", None)
                    if callable(can_reach):
                        active_subs = sum(
                            1
                            for did in dids
                            if did != gw_did and can_reach(did) and not (callable(standby_fn) and standby_fn(did))
                        )
                        standby_subs = sum(
                            1
                            for did in dids
                            if did != gw_did and can_reach(did) and callable(standby_fn) and standby_fn(did)
                        )
                        if active_subs == 0 and (
                            standby_subs > 0
                            or any(o is not r and int(o.get("devices") or 0) > 1 for o in gw_root_connected)
                        ):
                            r["state"] = "standby"
                            r["devices"] = 0
                    continue
                if not r.get("devices"):
                    br_devs = (getattr(bridge, "devices", None) or {}).values() if bridge is not None else ()
                    has_stranded = bool(
                        gw_did
                        and any(
                            d_info.did != gw_did
                            and d_info.did not in excluded
                            and getattr(d_info, "parent_did", None) == gw_did
                            and not any(tr.can_reach(d_info.did) for tr in connected_local_trs)
                            for d_info in br_devs
                        )
                    )
                    if not has_stranded:
                        r["state"] = "standby"
                        r["errors"] = 0
                        r["last_error"] = ""
                        r["last_error_type"] = ""
        entries_fn = getattr(getattr(getattr(self, "hass", None), "config_entries", None), "async_entries", None)
        if callable(entries_fn) and not any(r.get("name") == "home_connect" for r in rows):
            with contextlib.suppress(Exception):
                hc_ents = [
                    e for e in (entries_fn("home_connect") or ())
                    if getattr(e, "disabled_by", None) is None and getattr(e, "source", None) != "ignore"
                ]
                if hc_ents:
                    hc_n = sum(1 for d in dids if str(d).startswith("homeconnect:"))
                    is_zh = str(self.language or "").lower().startswith("zh")
                    rows.append({
                        "name": "home_connect",
                        "label": "Home Connect 云端" if is_zh else "Home Connect Cloud",
                        "kind": "ha_cloud",
                        "state": "connected",
                        "connected": True,
                        "rtt_ms": None,
                        "errors": 0,
                        "last_error": "",
                        "last_error_type": "",
                        "devices": hc_n,
                        "push": True,
                        "host": "",
                        "channel": "cloud",
                        "enabled": True,
                        "source": "ha_integration",
                        "reason": "Home Connect HA fallback",
                        "built": True,
                    })
        return rows
    def cloud_payload(self) -> dict[str, Any]:
        acc = self.account
        summ = acc.summary() if acc is not None else {}
        cfg_region = self.option("cloud_region", "cn")
        region = summ.get("region") or cfg_region
        methods = acc.methods(cfg_region) if acc is not None and hasattr(acc, "methods") else []
        return {"logged_in": bool(summ.get("logged_in")), "user": summ.get("user") or "",
                "region": region, "devices": summ.get("devices", 0),
                "last_sync": int(summ["fetched_at"]) if summ.get("fetched_at") else None,
                "methods": methods if acc is not None else []}
    def central_ssh_payload(self, opts: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Secret-free view of the hardware central hub SSH fast-link configuration."""
        src = opts if opts is not None else self.option("central_ssh", {})
        cssh = src.get("central_ssh") if isinstance(src, Mapping) and "central_ssh" in src else src
        if not isinstance(cssh, Mapping):
            cssh = {}
        return {
            "enabled": bool(cssh.get("enabled")),
            "host": str(cssh.get("host") or ""),
            "port": int(cssh.get("port") or 22),
            "user": str(cssh.get("user") or "root"),
            "key_path": str(cssh.get("key_path") or ""),
            "has_password": bool(cssh.get("password")),
            "mode": str(cssh.get("mode") or "ssh_tunnel"),
            "remote_port": int(cssh.get("remote_port") or 0),
            "lan_port": int(cssh.get("lan_port") or 18889),
            "plaintext": bool(cssh.get("plaintext", True)),
        }
