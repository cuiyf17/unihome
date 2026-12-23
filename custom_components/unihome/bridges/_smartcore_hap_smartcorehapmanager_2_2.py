from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'smartcore_hap' == '__init__' else _il.import_module('.smartcore_hap', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _SmartCoreHapManagerSplitMixin2:
    __slots__ = ()

    async def async_set_room_bridges(
        self,
        *,
        enabled: bool,
        pause_primary: bool | None = None,
        start_port: int = 21065,
        snapshots: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Toggle opt-in per-room HAP sub-bridges on/off without losing pairings."""
        await self._async_load_store(need_import_state=True)
        bridges = self._config.setdefault("bridges", {})
        if pause_primary is None:
            pause_primary_eff = bool(self._config.get("pause_primary_for_room_bridges", True))
        else:
            pause_primary_eff = bool(pause_primary)
        self._config["pause_primary_for_room_bridges"] = pause_primary_eff

        if not enabled:
            self._config["room_bridges_enabled"] = False
            for bid, bcfg in list(bridges.items()):
                if isinstance(bcfg, dict) and bcfg.get("managed_by_room_split"):
                    await self._async_stop_sub_bridge(bid)
                    bcfg["enabled"] = False
            if self._config.get("enabled") and isinstance(self._config.get("active"), Mapping) and self._server is None:
                await self.async_start(dict(self._config["active"]), snapshots=snapshots)
            else:
                self._sync_mdns_records()
                self._recompute_bridged_eids()
            await self._async_save_store()
            self._release_heavy_ram()
            self.omni.update_module_options("hap", {"room_bridges_enabled": False})
            return {"ok": True, **self.status()}

        # enabled == True
        src_filter, src_ec = self._active_source_filter_and_ec()
        base_snaps = (
            self.omni.sync_all_to_switchboard("ha")
            if snapshots is None and callable(getattr(self.omni, "sync_all_to_switchboard", None))
            else (self.omni.build_entity_snapshots() if snapshots is None else snapshots)
        )
        filtered_snaps = _filter_hap_snapshots(base_snaps, src_filter)
        hk_room_by_area = await self._async_load_curator_hk_rooms()
        plan = self._group_snapshots_by_room(filtered_snaps, hk_room_by_area)

        if pause_primary_eff and self._server is not None:
            await self._async_stop_primary()

        planned_by_id: dict[str, dict[str, Any]] = {}
        existing_by_rkey = {
            str(bcfg.get("room_key") or ""): bid
            for bid, bcfg in bridges.items()
            if isinstance(bcfg, Mapping) and bcfg.get("managed_by_room_split") and bcfg.get("room_key")
        }

        for grp in plan:
            rkey = grp["room_key"]
            bid = existing_by_rkey.get(rkey) or grp["bridge_id"]
            prev = bridges.get(bid) if isinstance(bridges.get(bid), Mapping) else {}
            prev_port = int(prev.get("port") or 0)
            reserved_ports = self._reserved_ports(exclude_bridge_id=bid)
            if not (prev_port > 0 and prev_port not in reserved_ports):
                prev_port = _alloc_free_port(start_port, reserved_ports)
            if prev_port <= 0:
                _LOG.warning("SmartCore HAP room bridge skipped for %s: no free port", rkey)
                continue
            eid_set = set(grp["entity_ids"])
            sub_ec = {k: v for k, v in src_ec.items() if k in eid_set}
            bname = str(prev.get("bridge_name") or "") or _unique_bridge_name(
                grp["bridge_name"], self._reserved_names(exclude_bridge_id=bid)
            )
            cfg_entry: dict[str, Any] = {
                "bridge_id": bid,
                "bridge_name": bname,
                "bind_ip": "0.0.0.0",
                "port": prev_port,
                "mac": str(prev.get("mac") or _random_mac()),
                "pincode": str(prev.get("pincode") or _random_pincode()),
                "setup_id": str(prev.get("setup_id") or _random_setup_id()),
                "category": 2,
                "config_version": int(prev.get("config_version") or 1),
                "room": grp["room"],
                "room_key": rkey,
                "enabled": True,
                "managed_by_room_split": True,
                "filter": {"include_entities": list(grp["entity_ids"])},
                "entity_config": sub_ec,
            }
            bridges[bid] = cfg_entry
            planned_by_id[bid] = cfg_entry

        # Stop & disable managed room bridges that have no remaining entities
        for bid, bcfg in list(bridges.items()):
            if isinstance(bcfg, dict) and bcfg.get("managed_by_room_split") and bid not in planned_by_id:
                await self._async_stop_sub_bridge(bid)
                bcfg["enabled"] = False
                bcfg["filter"] = {"include_entities": []}

        self._config["room_bridges_enabled"] = True
        self._config["enabled"] = True
        if not pause_primary_eff and isinstance(self._config.get("active"), Mapping) and self._server is None:
            await self.async_start(dict(self._config["active"]), snapshots=base_snaps)

        for bid, bcfg in planned_by_id.items():
            if bid in self._sub_servers:
                srv = self._sub_servers[bid]
                if hasattr(srv, "set_entity_config_json"):
                    with suppress(Exception):
                        await run_blocking(
                            self.hass,
                            srv.set_entity_config_json,
                            _json_dumps(bcfg.get("entity_config") or {}, ensure_ascii=False),
                        )
                await self._async_sync_sub_devices(bid, srv, bcfg.get("filter"), snapshots=base_snaps)
            else:
                await self._async_start_sub_bridge(bid, bcfg, snapshots=base_snaps)

        self._sync_mdns_records()
        self._recompute_bridged_eids()
        await self._async_save_store()
        self._release_heavy_ram()
        self.omni.update_module_options("hap", {"enabled": True, "room_bridges_enabled": True})
        return {"ok": True, **self.status()}
    async def async_apply_config_update(
        self,
        *,
        entry_id: str = "",
        filter_cfg: Mapping[str, Any] | None = None,
        entity_config: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Sync updated HomeKit Curator filter & entity_config into live SmartCore HAP."""
        await self._async_load_store()
        active = self._config.get("active")
        if not isinstance(active, dict):
            return {"synced": False, "reason": "no_active_bridge"}
        tid = str(active.get("takeover_entry_id") or "").strip()
        if entry_id and tid and tid != entry_id:
            return {"synced": False, "reason": "entry_id_mismatch"}

        if filter_cfg is not None:
            active["filter"] = dict(filter_cfg)
        if entity_config is not None:
            active["entity_config"] = _sanitize_entity_config(entity_config)
        await self._async_save_store()
        self._release_heavy_ram()

        if self._config.get("room_bridges_enabled"):
            res = await self.async_set_room_bridges(enabled=True)
            return {
                "synced": bool(res.get("ok")),
                "room_bridges": True,
                "bridged_count": sum(int(b.get("entity_count") or 0) for b in res.get("bridges") or ()),
            }

        srv = self._server
        if srv is not None and self._running:
            if entity_config is not None and hasattr(srv, "set_entity_config_json"):
                with suppress(Exception):
                    await run_blocking(
                        self.hass,
                        srv.set_entity_config_json,
                        _json_dumps(active.get("entity_config") or {}, ensure_ascii=False),
                    )
            count = await self.async_refresh_devices()
            return {"synced": True, "bridged_count": count}

        return {"synced": True, "bridged_count": 0, "running": False}
    def matches_entity(self, snap: Mapping[str, Any]) -> bool:
        """Return True if *snap* matches the active primary or any running sub-bridge filter."""
        if self._server is not None:
            active = self._config.get("active")
            flt = active.get("filter") if isinstance(active, Mapping) else None
            if not isinstance(flt, Mapping) or not flt or _filter_hap_snapshots([dict(snap)], flt):
                return True
        bridges = self._config.get("bridges") or {}
        for bid in self._sub_servers:
            bcfg = bridges.get(bid)
            flt = bcfg.get("filter") if isinstance(bcfg, Mapping) else None
            if not isinstance(flt, Mapping) or not flt or _filter_hap_snapshots([dict(snap)], flt):
                return True
        return self._server is None and not self._sub_servers
    async def _async_sync_srv_core(
        self,
        srv: Any,
        flt: Any,
        snapshots: list[dict[str, Any]] | None,
    ) -> tuple[int, frozenset[str] | None]:
        base_snaps = self.omni.build_entity_snapshots() if snapshots is None else snapshots
        snaps = _filter_hap_snapshots(base_snaps, flt)
        if flt:
            bridged: set[str] = {str(s["entity_id"]) for s in snaps if s.get("entity_id")}
            if isinstance(flt, Mapping):
                bridged |= _lower_set(flt.get("include_entities")) - _lower_set(flt.get("exclude_entities"))
            bridged_frozen: frozenset[str] | None = frozenset(bridged)
        else:
            bridged_frozen = None
        if hasattr(srv, "sync_from_switchboard"):
            if snapshots is None and snaps:
                self.omni._push_snapshots_to_switchboard(self.omni.switchboard, snaps, "ha")
            eids = [str(s["entity_id"]) for s in snaps if s.get("entity_id")] if flt else None
            await run_blocking(self.hass, srv.sync_from_switchboard, eids)
            return len(snaps), bridged_frozen
        await run_blocking(
            self.hass,
            srv.update_devices_json,
            _json_dumps(snaps, allow_nan=False, ensure_ascii=False),
        )
        return len(snaps), bridged_frozen
    async def _async_sync_srv_devices(
        self,
        srv: Any,
        flt: Any,
        snapshots: list[dict[str, Any]] | None = None,
    ) -> int:
        count, bridged_frozen = await self._async_sync_srv_core(srv, flt, snapshots)
        self._primary_bridged = bridged_frozen
        self._recompute_bridged_eids()
        return count
    async def _async_sync_sub_devices(
        self,
        bid: str,
        srv: Any,
        flt: Any,
        snapshots: list[dict[str, Any]] | None = None,
    ) -> int:
        count, bridged_frozen = await self._async_sync_srv_core(srv, flt, snapshots)
        self._sub_bridged[bid] = bridged_frozen
        if bid in self._sub_meta:
            self._sub_meta[bid]["entity_count"] = count
        return count
    def _resolve_state_persist_path(
        self,
        config: Mapping[str, Any],
        *,
        bridge_id: str = "",
    ) -> Path | None:
        hass = self.hass
        if hass is None:
            return None
        cfg_obj = getattr(hass, "config", None)
        if cfg_obj is None:
            return None
        raw_dir = getattr(cfg_obj, "config_dir", None)
        if isinstance(raw_dir, str) and raw_dir.strip() == "/nonexistent-ha-config":
            return None
        bid = str(bridge_id or config.get("bridge_id") or "").strip()
        tid = str(config.get("takeover_entry_id") or "").strip()
        if bid:
            safe_bid = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in bid)
            filename = f"unihome.smartcore_hap_state.{safe_bid}.json"
        elif tid:
            safe_tid = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in tid)
            filename = f"unihome.smartcore_hap_state.{safe_tid}.json"
        else:
            filename = "unihome.smartcore_hap_state.json"
        path_fn = getattr(cfg_obj, "path", None)
        if callable(path_fn):
            with suppress(Exception):
                raw_path = path_fn(".storage", filename)
                if isinstance(raw_path, (str, Path)):
                    s = str(raw_path).strip()
                    if s and not s.startswith("/nonexistent-ha-config"):
                        return Path(s).expanduser()
        if isinstance(raw_dir, (str, Path)) and str(raw_dir).strip():
            return Path(raw_dir).expanduser() / ".storage" / filename
        return None
    async def _async_persist_srv_state(
        self,
        srv: Any,
        persist_path: Path | None,
        last_pgen: int,
        *,
        is_primary: bool,
    ) -> tuple[bool, int]:
        native_persists = persist_path is not None and callable(getattr(srv, "set_state_persist_path", None))
        persisted = native_persists
        cur_pgen = (
            int(srv.pairing_generation())
            if callable(getattr(srv, "pairing_generation", None))
            else last_pgen
        )
        # Only export to Python disk/Store when Rust native file persistence is unavailable or persist_path is None
        need_export = (persist_path is not None and not native_persists) or (
            is_primary
            and persist_path is None
            and isinstance(self._config.get("active"), dict)
        )
        if need_export and callable(getattr(srv, "export_state_json", None)):
            raw = ""
            with suppress(Exception):
                raw = await run_blocking(self.hass, srv.export_state_json)
            if raw:
                exported = _json_loads(raw)
                if isinstance(exported, dict):
                    if persist_path is not None and not native_persists:
                        try:
                            await run_blocking(
                                self.hass, atomic_write_json, persist_path, exported, mode=0o600
                            )
                            persisted = True
                        except Exception as err:
                            _LOG.warning("SmartCore HAP fallback persist failed (%s): %s", persist_path, err)
                    if is_primary and persist_path is None and isinstance(self._config.get("active"), dict):
                        self._config["active"]["import_state"] = exported
                        self._trimmed_import_state = False
                        await self._async_save_store()
                        self._release_heavy_ram()
                        persisted = True
        return persisted, cur_pgen
    async def _async_persist_dirty_state(self, srv: Any) -> bool:
        persisted, cur_pgen = await self._async_persist_srv_state(
            srv, self._state_persist_path, self._last_pairing_gen, is_primary=True
        )
        self._last_pairing_gen = cur_pgen
        return persisted
    async def async_poll_state_changes(self) -> dict[str, bool]:
        """Check native HAP server dirty flags, persist state, and refresh mDNS TXT ``sf``/``c#``."""
        if not self._running:
            return {
                "state_dirty": False,
                "mdns_dirty": False,
                "persisted": False,
                "mdns_updated": False,
            }
        any_state_dirty = False
        any_mdns_dirty = False
        any_persisted = False
        any_mdns_updated = False

        srv = self._server
        if srv is not None:
            take_state = getattr(srv, "take_state_dirty", None)
            take_mdns = getattr(srv, "take_mdns_dirty", None)
            state_dirty = bool(take_state()) if callable(take_state) else False
            mdns_dirty = bool(take_mdns()) if callable(take_mdns) else False
            any_state_dirty |= state_dirty
            any_mdns_dirty |= mdns_dirty
            if state_dirty:
                any_persisted |= await self._async_persist_dirty_state(srv)
            if mdns_dirty and self._server is srv and self._running:
                await self._async_advertise_mdns(srv, int(self._bridge_meta.get("port") or 0))
                any_mdns_updated = True

        for bid, sub_srv in list(self._sub_servers.items()):
            take_state = getattr(sub_srv, "take_state_dirty", None)
            take_mdns = getattr(sub_srv, "take_mdns_dirty", None)
            state_dirty = bool(take_state()) if callable(take_state) else False
            mdns_dirty = bool(take_mdns()) if callable(take_mdns) else False
            any_state_dirty |= state_dirty
            any_mdns_dirty |= mdns_dirty
            if state_dirty:
                persisted, cur_pgen = await self._async_persist_srv_state(
                    sub_srv,
                    self._sub_persist.get(bid),
                    self._sub_pairing_gen.get(bid, 0),
                    is_primary=False,
                )
                self._sub_pairing_gen[bid] = cur_pgen
                any_persisted |= persisted
            if mdns_dirty and self._sub_servers.get(bid) is sub_srv and self._running:
                await self._async_advertise_mdns(
                    sub_srv,
                    int((self._sub_meta.get(bid) or {}).get("port") or 0),
                    bridge_id=bid,
                )
                any_mdns_updated = True

        return {
            "state_dirty": any_state_dirty,
            "mdns_dirty": any_mdns_dirty,
            "persisted": any_persisted,
            "mdns_updated": any_mdns_updated,
        }
    def _schedule_state_poll(self) -> None:
        if self._poll_handle is not None or not self._running or (self._server is None and not self._sub_servers):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if loop.is_closed():
            return
        self._poll_handle = loop.call_later(2.0, self._on_state_poll_timer)
    def _on_state_poll_timer(self) -> None:
        self._poll_handle = None
        if not self._running or (self._server is None and not self._sub_servers):
            return
        if self._poll_task is not None and not self._poll_task.done():
            self._schedule_state_poll()
            return
        coro = self._async_state_poll_tick()
        create_t: Any = getattr(self.hass, "async_create_task", None) if self.hass is not None else None
        if callable(create_t):
            self._poll_task = create_t(coro)
        else:
            self._poll_task = asyncio.create_task(coro)
    async def _async_state_poll_tick(self) -> None:
        try:
            await self.async_poll_state_changes()
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOG.debug("SmartCore HAP state poll failed", exc_info=True)
        finally:
            self._poll_task = None
            if self._running and (self._server is not None or self._sub_servers):
                self._schedule_state_poll()
    def _cancel_state_poll(self) -> None:
        if self._poll_handle is not None:
            self._poll_handle.cancel()
            self._poll_handle = None
        if self._poll_task is not None and not self._poll_task.done():
            self._poll_task.cancel()
        self._poll_task = None
    async def async_refresh_devices(
        self,
        *,
        snapshots: list[dict[str, Any]] | None = None,
    ) -> int:
        """Re-apply active HAP filters against current HA states across primary and sub-bridges."""
        if not self._running:
            return 0
        total = 0
        base_snaps = (
            self.omni.sync_all_to_switchboard("ha")
            if snapshots is None and callable(getattr(self.omni, "sync_all_to_switchboard", None))
            else (self.omni.build_entity_snapshots() if snapshots is None else snapshots)
        )
        need_primary_mdns: tuple[Any, int] | None = None
        need_sub_mdns: list[tuple[str, Any, int]] = []

        srv = self._server
        if srv is not None:
            prev_cv = srv.metrics().get("config_version")
            active = self._config.get("active")
            flt = active.get("filter") if isinstance(active, Mapping) else None
            total += await self._async_sync_srv_devices(srv, flt, base_snaps)
            new_cv = srv.metrics().get("config_version")
            if new_cv != prev_cv and self._server is srv and self._running:
                need_primary_mdns = (srv, int(self._bridge_meta.get("port") or 0))

        bridges = self._config.get("bridges") or {}
        for bid, sub_srv in list(self._sub_servers.items()):
            prev_cv = sub_srv.metrics().get("config_version")
            bcfg = bridges.get(bid)
            flt = bcfg.get("filter") if isinstance(bcfg, Mapping) else None
            total += await self._async_sync_sub_devices(bid, sub_srv, flt, base_snaps)
            new_cv = sub_srv.metrics().get("config_version")
            if new_cv != prev_cv and self._sub_servers.get(bid) is sub_srv and self._running:
                need_sub_mdns.append((bid, sub_srv, int((self._sub_meta.get(bid) or {}).get("port") or 0)))

        self._recompute_bridged_eids()
        poll_res = await self.async_poll_state_changes()
        if not poll_res.get("mdns_updated"):
            if need_primary_mdns is not None:
                p_srv, p_port = need_primary_mdns
                if self._server is p_srv and self._running:
                    await self._async_advertise_mdns(p_srv, p_port)
            for bid, s_srv, s_port in need_sub_mdns:
                if self._sub_servers.get(bid) is s_srv and self._running:
                    await self._async_advertise_mdns(s_srv, s_port, bridge_id=bid)
        return total
    async def async_ensure_started(
        self,
        *,
        snapshots: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        await self._async_load_store(need_import_state=True)
        if self._running:
            return {"ok": True, "already_running": True, **self.status()}

        cfg = self._config.get("active")
        bridges = self._config.get("bridges") or {}
        has_enabled_subs = any(
            isinstance(bcfg, Mapping) and bcfg.get("enabled", True) for bcfg in bridges.values()
        )
        if not isinstance(cfg, Mapping) and not has_enabled_subs:
            return await self.async_create_bridge()

        was_enabled = bool(self._config.get("enabled"))
        room_enabled = bool(self._config.get("room_bridges_enabled", False))
        pause_primary = bool(self._config.get("pause_primary_for_room_bridges", True))

        primary_res: dict[str, Any] = {"ok": True}
        if isinstance(cfg, Mapping) and not (room_enabled and pause_primary):
            primary_res = await self.async_start(dict(cfg), snapshots=snapshots)

        if has_enabled_subs:
            for bid, bcfg in list(bridges.items()):
                if not isinstance(bcfg, Mapping) or not bcfg.get("enabled", True):
                    continue
                if bcfg.get("managed_by_room_split") and not room_enabled:
                    continue
                await self._async_start_sub_bridge(bid, dict(bcfg), snapshots=snapshots)

        if primary_res.get("ok") or self._sub_servers:
            self._config["enabled"] = True
            await self._async_save_store()
            if isinstance(cfg, Mapping):
                desired_port = primary_res.get("port", cfg.get("port", 21065))
                desired_name = str(cfg.get("bridge_name") or "UniHome SmartCore Bridge")
                cur_hap_opt = self.omni.smartcore_options().get("hap") or {}
                if (
                    not was_enabled
                    or not bool(cur_hap_opt.get("enabled"))
                    or cur_hap_opt.get("port") != desired_port
                    or cur_hap_opt.get("bridge_name") != desired_name
                    or bool(cur_hap_opt.get("room_bridges_enabled", False)) != room_enabled
                ):
                    patch: dict[str, Any] = {
                        "enabled": True,
                        "port": desired_port,
                        "bridge_name": desired_name,
                        "room_bridges_enabled": room_enabled,
                    }
                    if cfg.get("takeover_entry_id"):
                        patch["takeover_entry_id"] = str(cfg["takeover_entry_id"])
                    self.omni.update_module_options("hap", patch)
            self._schedule_state_poll()
        return {"ok": bool(self._running), **self.status()}
    async def _build_and_start_server(
        self,
        config: Mapping[str, Any],
        *,
        bridge_id: str = "",
        _fresh_bridge: bool = False,
        _prefer_config_import: bool = False,
    ) -> tuple[Any, Path | None, dict[str, Any], int]:
        effective_cfg = dict(config)
        persist_path = self._resolve_state_persist_path(effective_cfg, bridge_id=bridge_id)

        # Bug 5: prefer latest persist_path on restarts unless takeover explicitly supplied fresh state
        if not _fresh_bridge and not _prefer_config_import and persist_path is not None:
            disk_state = await run_blocking(self.hass, read_json_file, persist_path, dict_only=True)
            if isinstance(disk_state, dict) and disk_state.get("private_key_hex"):
                exp_mac = str(effective_cfg.get("mac") or "").strip().lower()
                disk_mac = str(disk_state.get("mac") or "").strip().lower()
                if not exp_mac or not disk_mac or exp_mac == disk_mac:
                    effective_cfg["import_state"] = disk_state

        if effective_cfg.get("takeover_entry_id") and effective_cfg.get("import_state") is None and not bridge_id:
            await self._async_load_store(need_import_state=True)
            disk_active = self._config.get("active")
            if isinstance(disk_active, Mapping) and disk_active.get("import_state") is not None:
                effective_cfg["import_state"] = disk_active["import_state"]

        effective_cfg["entity_config"] = _sanitize_entity_config(effective_cfg.get("entity_config"))
        nat = self.omni._native or get_native_core()
        self.omni.ensure_active()
        srv = await run_blocking(
            self.hass,
            nat.HapBridgeServer,
            _json_dumps(effective_cfg, ensure_ascii=False),
            self.omni.switchboard,
        )
        if persist_path is not None and callable(getattr(srv, "set_state_persist_path", None)):
            try:
                await run_blocking(self.hass, srv.set_state_persist_path, str(persist_path))
            except Exception as err:
                _LOG.warning("SmartCore HAP set_state_persist_path(%s) failed: %s", persist_path, err)
        return srv, persist_path, effective_cfg, 0
    async def async_start(
        self,
        config: Mapping[str, Any],
        *,
        snapshots: list[dict[str, Any]] | None = None,
        _fresh_bridge: bool = False,
        _prefer_config_import: bool = False,
    ) -> dict[str, Any]:
        await self._async_stop_primary()
        srv, persist_path, effective_cfg, _ = await self._build_and_start_server(
            config,
            _fresh_bridge=_fresh_bridge,
            _prefer_config_import=_prefer_config_import,
        )
        count = await self._async_sync_srv_devices(srv, effective_cfg.get("filter"), snapshots)
        bound_port = await run_blocking(self.hass, srv.start)
        self._server = srv
        self._state_persist_path = persist_path
        self._last_pairing_gen = (
            int(srv.pairing_generation())
            if callable(getattr(srv, "pairing_generation", None))
            else 0
        )
        self._bridge_meta = {
            "bridge_name": effective_cfg.get("bridge_name", "UniHome SmartCore Bridge"),
            "port": bound_port,
            "mac": effective_cfg.get("mac", ""),
            "takeover_entry_id": str(effective_cfg.get("takeover_entry_id") or ""),
            "setup_uri": srv.setup_uri(),
            "entity_count": count,
        }
        self._recompute_bridged_eids()
        self._release_heavy_ram()
        await self._async_advertise_mdns(srv, bound_port)
        if callable(getattr(srv, "take_state_dirty", None)):
            srv.take_state_dirty()
        if callable(getattr(srv, "take_mdns_dirty", None)):
            srv.take_mdns_dirty()
        self._schedule_state_poll()
        return {"ok": True, "port": bound_port, **self.status()}
