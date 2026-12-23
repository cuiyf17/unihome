from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'smartcore_hap' == '__init__' else _il.import_module('.smartcore_hap', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _SmartCoreHapManagerSplitMixin3:
    __slots__ = ()

    async def _async_start_sub_bridge(
        self,
        bridge_id: str,
        config: Mapping[str, Any],
        *,
        snapshots: list[dict[str, Any]] | None = None,
        _fresh_bridge: bool = False,
    ) -> dict[str, Any]:
        await self._async_stop_sub_bridge(bridge_id)
        try:
            srv, persist_path, effective_cfg, _ = await self._build_and_start_server(
                config,
                bridge_id=bridge_id,
                _fresh_bridge=_fresh_bridge,
            )
            count = await self._async_sync_sub_devices(bridge_id, srv, effective_cfg.get("filter"), snapshots)
            bound_port = await run_blocking(self.hass, srv.start)
        except Exception as err:
            _LOG.warning("SmartCore HAP sub-bridge %s failed to start: %s", bridge_id, err)
            return {"ok": False, "error": str(err)}
        self._sub_servers[bridge_id] = srv
        self._sub_persist[bridge_id] = persist_path
        self._sub_pairing_gen[bridge_id] = (
            int(srv.pairing_generation())
            if callable(getattr(srv, "pairing_generation", None))
            else 0
        )
        self._sub_meta[bridge_id] = {
            "bridge_id": bridge_id,
            "bridge_name": effective_cfg.get("bridge_name", bridge_id),
            "port": bound_port,
            "mac": effective_cfg.get("mac", ""),
            "room": str(effective_cfg.get("room") or ""),
            "room_key": str(effective_cfg.get("room_key") or ""),
            "managed_by_room_split": bool(effective_cfg.get("managed_by_room_split", False)),
            "setup_uri": srv.setup_uri(),
            "entity_count": count,
        }
        self._recompute_bridged_eids()
        await self._async_advertise_mdns(srv, bound_port, bridge_id=bridge_id)
        if callable(getattr(srv, "take_state_dirty", None)):
            srv.take_state_dirty()
        if callable(getattr(srv, "take_mdns_dirty", None)):
            srv.take_mdns_dirty()
        self._schedule_state_poll()
        return {"ok": True, "port": bound_port}
    def _sync_mdns_records(self) -> None:
        records: list[Any] = []
        srv = self._server
        if srv is not None:
            p = int(self._bridge_meta.get("port") or 0)
            if p > 0:
                with suppress(Exception):
                    records.append(_json_loads(srv.mdns_record_json(p)))
        for bid, sub_srv in self._sub_servers.items():
            p = int((self._sub_meta.get(bid) or {}).get("port") or 0)
            if p > 0:
                with suppress(Exception):
                    records.append(_json_loads(sub_srv.mdns_record_json(p)))
        with suppress(Exception):
            self.omni.mdns.set_records_json(_json_dumps(records, ensure_ascii=False))
    async def _async_advertise_mdns(self, srv: Any, port: int, *, bridge_id: str = "") -> None:
        try:
            rec = _json_loads(srv.mdns_record_json(port))
            self._sync_mdns_records()
            prev = self._sub_mdns.get(bridge_id) if bridge_id else self._mdns_handle
            handle = await async_register_mdns_service(
                self.hass,
                service_type="_hap._tcp.local.",
                service_name=f"{rec['instance_name']}._hap._tcp.local.",
                port=port,
                properties={str(k): str(v) for k, v in rec.get("txt") or ()},
                server=f"{rec['host_name']}.local.",
                prev_handle=prev,
            )
            if bridge_id:
                self._sub_mdns[bridge_id] = handle
            else:
                self._mdns_handle = handle
        except ImportError:
            pass
        except Exception as err:
            _LOG.warning("SmartCore HAP mDNS advertise failed: %s", err)
    def update_camera_snapshot(self, entity_id: str, jpeg_bytes: bytes) -> None:
        if not jpeg_bytes:
            return
        if self._server is not None:
            self._server.set_camera_snapshot(entity_id, jpeg_bytes)
        for sub_srv in self._sub_servers.values():
            sub_srv.set_camera_snapshot(entity_id, jpeg_bytes)
    async def async_user_stop(self) -> None:
        """Stop all HAP bridges on user request and persist ``enabled = False``."""
        await self._async_load_store()
        self._config["enabled"] = False
        await self._async_save_store()
        self.omni.update_module_options("hap", {"enabled": False})
        await self.async_stop()
    async def _async_stop_primary(self) -> None:
        if self._server is not None and self._running:
            take_state = getattr(self._server, "take_state_dirty", None)
            if not callable(take_state) or bool(take_state()):
                with suppress(Exception):
                    await self._async_persist_dirty_state(self._server)
        if self._mdns_handle is not None:
            azc, info = self._mdns_handle
            self._mdns_handle = None
            with suppress(Exception):
                await azc.async_unregister_service(info)
        if self._server is not None:
            srv, self._server = self._server, None
            with suppress(Exception):
                await run_blocking(self.hass, srv.stop)
        self._state_persist_path = None
        self._last_pairing_gen = 0
        self._primary_bridged = None
        self._sync_mdns_records()
        self._recompute_bridged_eids()
    async def _async_stop_sub_bridge(self, bridge_id: str) -> None:
        sub_srv = self._sub_servers.get(bridge_id)
        if sub_srv is not None and self._running:
            take_state = getattr(sub_srv, "take_state_dirty", None)
            if not callable(take_state) or bool(take_state()):
                with suppress(Exception):
                    await self._async_persist_srv_state(
                        sub_srv,
                        self._sub_persist.get(bridge_id),
                        self._sub_pairing_gen.get(bridge_id, 0),
                        is_primary=False,
                    )
        handle = self._sub_mdns.pop(bridge_id, None)
        if handle is not None:
            azc, info = handle
            with suppress(Exception):
                await azc.async_unregister_service(info)
        srv = self._sub_servers.pop(bridge_id, None)
        if srv is not None:
            with suppress(Exception):
                await run_blocking(self.hass, srv.stop)
        self._sub_persist.pop(bridge_id, None)
        self._sub_pairing_gen.pop(bridge_id, None)
        self._sub_bridged.pop(bridge_id, None)
        self._sub_meta.pop(bridge_id, None)
        self._sync_mdns_records()
        self._recompute_bridged_eids()
    async def async_stop(self) -> None:
        self._cancel_state_poll()
        if self._running:
            with suppress(Exception):
                await self.async_poll_state_changes()
        await self._async_stop_primary()
        for bid in list(self._sub_servers):
            await self._async_stop_sub_bridge(bid)
        self._running = False
        self._bridged_eids = None
        self._sync_mdns_records()
        self.omni.recompute_tracked_entities()
    async def async_plan_auto_shards(
        self,
        *,
        strategy: str = "preserve_single_then_domain",
        max_per_bridge: int = 149,
        snapshots: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Plan 150-accessory HomeKit auto-sharding using native Rust ``hap_plan_shards_py``."""
        await self._async_load_store()
        src_filter, _ = self._active_source_filter_and_ec()
        base_snaps = (
            self.omni.build_entity_snapshots() if snapshots is None else snapshots
        )
        filtered = _filter_hap_snapshots(base_snaps, src_filter)
        active = self._config.get("active") if isinstance(self._config.get("active"), Mapping) else {}
        base_name = str(active.get("bridge_name") or "UniHome SmartCore Bridge")
        base_mac = str(active.get("mac") or _random_mac())
        base_setup = str(active.get("setup_id") or _random_setup_id())
        pinned: dict[str, int] = {}
        if self._server is not None and callable(getattr(self._server, "aid_for_entity", None)):
            for snap in filtered:
                eid = str(snap.get("entity_id") or "")
                if eid:
                    aid = self._server.aid_for_entity(eid)
                    if isinstance(aid, int) and aid > 1:
                        pinned[eid] = aid
        nat = self.omni._native or get_native_core()
        plan_fn = getattr(nat, "hap_plan_shards_py", None)
        cap = max(1, min(149, int(max_per_bridge)))
        if callable(plan_fn):
            raw = await run_blocking(
                self.hass,
                plan_fn,
                base_name,
                base_mac,
                base_setup,
                _json_dumps(filtered, allow_nan=False, ensure_ascii=False),
                _json_dumps(pinned, ensure_ascii=False),
                strategy,
                cap,
            )
            shards = list(_json_loads(raw))
        else:
            eids = sorted(str(x.get("entity_id") or "") for x in filtered if x.get("entity_id"))
            shards = [
                {
                    "shard_index": idx,
                    "shard_key": "primary" if idx == 0 else f"overflow_{idx}",
                    "bridge_name": base_name if idx == 0 else f"{base_name} (#{idx + 1})",
                    "mac": base_mac if idx == 0 else _random_mac(),
                    "setup_id": base_setup if idx == 0 else _random_setup_id(),
                    "port_offset": idx,
                    "entity_ids": eids[pos : pos + cap],
                }
                for idx, pos in enumerate(range(0, max(1, len(eids)), cap))
            ]
        return {
            "ok": True,
            "total_entities": len(filtered),
            "max_per_bridge": cap,
            "accessory_ceiling": 150,
            "requires_sharding": len(filtered) > cap,
            "shards": shards,
        }
    def status(self, *, include_qr: bool = True) -> dict[str, Any]:
        metrics = dict(self._server.metrics()) if self._server is not None else {}
        sub_list: list[dict[str, Any]] = []
        stored_bridges = self._config.get("bridges") or {}
        for bid, bcfg in stored_bridges.items():
            if not isinstance(bcfg, Mapping):
                continue
            sub_srv = self._sub_servers.get(bid)
            smeta = self._sub_meta.get(bid) or {}
            s_metrics = dict(sub_srv.metrics()) if sub_srv is not None else {}
            raw_flt = bcfg.get("filter")
            flt = raw_flt if isinstance(raw_flt, Mapping) else {}
            raw_inc = flt.get("include_entities")
            inc = raw_inc if isinstance(raw_inc, (list, tuple, set, frozenset)) else ()
            item: dict[str, Any] = {
                "bridge_id": bid,
                "bridge_name": smeta.get("bridge_name") or bcfg.get("bridge_name") or bid,
                "port": smeta.get("port") or bcfg.get("port") or 0,
                "mac": smeta.get("mac") or bcfg.get("mac") or "",
                "room": smeta.get("room") or bcfg.get("room") or "",
                "managed_by_room_split": bool(bcfg.get("managed_by_room_split", False)),
                "enabled": bool(bcfg.get("enabled", True)),
                "running": sub_srv is not None,
                "entity_count": int(smeta.get("entity_count") or len(inc)),
                "metrics": s_metrics,
            }
            if include_qr and sub_srv is not None:
                item["setup_uri"] = smeta.get("setup_uri", "")
                qr_svg = smeta.get("setup_qr_svg", "")
                if not qr_svg:
                    with suppress(Exception):
                        qr_svg = str(sub_srv.setup_qr_svg() or "")
                item["setup_qr_svg"] = qr_svg
            sub_list.append(item)

        out: dict[str, Any] = {
            "enabled": bool(self._config.get("enabled", False)),
            "running": self._running,
            "primary_running": self._server is not None,
            "room_bridges_enabled": bool(self._config.get("room_bridges_enabled", False)),
            "pause_primary_for_room_bridges": bool(self._config.get("pause_primary_for_room_bridges", True)),
            "bridge_name": self._bridge_meta.get("bridge_name") or (self._config.get("active") or {}).get("bridge_name", ""),
            "port": self._bridge_meta.get("port") or (self._config.get("active") or {}).get("port", 0),
            "takeover_entry_id": self._bridge_meta.get("takeover_entry_id") or (self._config.get("active") or {}).get("takeover_entry_id", ""),
            "backups": {
                k: {bk: bv for bk, bv in v.items() if bk != "backup_dir"}
                for k, v in (self._config.get("backups") or {}).items()
                if isinstance(v, Mapping)
            },
            "metrics": metrics,
            "bridges": sub_list,
            "shard_summary": {
                "primary_entities": max(0, int(metrics.get("accessory_count") or (self._bridge_meta.get("entity_count") or 0))),
                "sub_bridge_entities": sum(int(b.get("entity_count") or 0) for b in sub_list),
                "shard_count": (1 if (self._server is not None or self._config.get("active")) else 0) + len(sub_list),
                "max_entities_per_bridge": 149,
                "accessory_ceiling": 150,
                "near_limit": int(metrics.get("accessory_count") or (self._bridge_meta.get("entity_count") or 0)) >= 135,
            },
        }
        if include_qr:
            out["setup_uri"] = self._bridge_meta.get("setup_uri", "")
            qr_svg = self._bridge_meta.get("setup_qr_svg", "")
            if not qr_svg and self._server is not None:
                with suppress(Exception):
                    qr_svg = str(self._server.setup_qr_svg() or "")
            out["setup_qr_svg"] = qr_svg
        return out
