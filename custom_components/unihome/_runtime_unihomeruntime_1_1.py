from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'runtime' == '__init__' else _il.import_module('.runtime', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _UniHomeRuntimeSplitMixin1:
    __slots__ = ()

    def _tracked_ble_macs(self) -> frozenset[str]:
        macs: set[str] = set()
        pool = getattr(self, "mesh_pool", None)
        if pool is not None and callable(getattr(pool, "_tracked_macs", None)):
            with contextlib.suppress(Exception):
                macs.update(str(m).strip().upper() for m in pool._tracked_macs() if m)
        for d in getattr(getattr(self, "hub", None), "devices", {}).values():
            mac = getattr(d, "mac", None)
            if mac:
                macs.add(str(mac).strip().upper())
        return frozenset(macs)
    @property
    def router_ble(self) -> RouterBleProxyManager:
        """Return lazily instantiated SSH router BLE proxy manager."""
        mgr = getattr(self, "_router_ble", None)
        if mgr is None:
            from unihome.ble.router_ssh_proxy import RouterBleProxyManager

            cfg_dir = getattr(getattr(self.hass, "config", None), "config_dir", None)
            mgr = RouterBleProxyManager(
                self._on_router_ble_adv,
                known_hosts=sa.central_ssh_known_hosts(cfg_dir),
                tracked_macs=self._tracked_ble_macs,
            )
            mgr.set_proxies(self.option("ble_ssh_proxies") or ())
            self._router_ble = mgr
        return mgr

    @router_ble.setter
    def router_ble(self, value: RouterBleProxyManager | None) -> None:
        self._router_ble = value
    @property
    def ai(self) -> Any:
        ai = getattr(self, "_ai", _AI_UNSET)
        if ai is _AI_UNSET:
            if not getattr(self, "_stopped", False) and getattr(self, "hass", None) is not None:
                from .ai.control import attach as attach_ai

                ai = attach_ai(self.hass, self)
                self._ai = ai
                return ai
            return None
        return ai

    @ai.setter
    def ai(self, value: Any) -> None:
        self._ai = value
    @property
    def attached_ai(self) -> Any:
        ai = getattr(self, "_ai", _AI_UNSET)
        return None if ai is _AI_UNSET else ai
    @property
    def smartcore(self) -> Any:
        sc = getattr(self, "_smartcore", None)
        if sc is None and not getattr(self, "_stopped", False) and getattr(self, "hass", None) is not None:
            from .bridges.omni_bridge import SmartCoreOmniManager

            sc = SmartCoreOmniManager(self.hass, self)
            self._smartcore = sc
        return sc
    @property
    def attached_smartcore(self) -> Any:
        return getattr(self, "_smartcore", None)
    @property
    def sgcc(self) -> Any:
        hub = getattr(self, "_sgcc", _SGCC_UNSET)
        if hub is _SGCC_UNSET:
            if getattr(self, "hass", None) is None:
                return None
            from .ecosystems.sgcc_hub import SgccHub

            hub = SgccHub(self.hass, self)
            self._sgcc = hub
        return hub

    @sgcc.setter
    def sgcc(self, value: Any) -> None:
        self._sgcc = value
    @property
    def attached_sgcc(self) -> Any:
        hub = getattr(self, "_sgcc", _SGCC_UNSET)
        return None if hub is _SGCC_UNSET else hub
    @property
    def video(self) -> Any:
        mgr = getattr(self, "_video", _VIDEO_UNSET)
        if mgr is _VIDEO_UNSET:
            if getattr(self, "hass", None) is None or getattr(self, "_stopped", False):
                return None
            from .video import VideoManager

            mgr = VideoManager(self.hass, self.entry, self)
            self._video = mgr
            pending_cam = getattr(self, "_pending_camera_adder", None)
            if callable(pending_cam):
                self._pending_camera_adder = None
                mgr.attach_camera_platform(pending_cam)
            pending_sw = getattr(self, "_pending_switch_adder", None)
            if callable(pending_sw):
                self._pending_switch_adder = None
                mgr.attach_switch_platform(pending_sw)
        return mgr

    @video.setter
    def video(self, value: Any) -> None:
        self._video = value
    @property
    def attached_video(self) -> Any:
        mgr = getattr(self, "_video", _VIDEO_UNSET)
        return None if mgr is _VIDEO_UNSET else mgr
    @property
    def attached_router_wan(self) -> Any:
        return getattr(self, "_router_wan", None)
    async def async_ensure_router_wan(self) -> Any:
        """Create and initially refresh the RouterWanCoordinator on demand."""
        coord = getattr(self, "_router_wan", None)
        if coord is not None or getattr(self, "_stopped", False) or getattr(self, "hass", None) is None:
            return coord
        lock = getattr(self, "_router_wan_lock", None)
        if lock is None:
            lock = self._router_wan_lock = asyncio.Lock()
        async with lock:
            coord = getattr(self, "_router_wan", None)
            if coord is not None or getattr(self, "_stopped", False) or getattr(self, "hass", None) is None:
                return coord
            from .ecosystems.router_wan import RouterWanCoordinator

            coord = RouterWanCoordinator(self.hass, self.entry)
            self._router_wan = coord
            try:
                await coord.async_config_entry_first_refresh()
            except Exception as err:
                _LOG.debug("router_wan initial refresh deferred: %s", err)
            return coord
    def _spawn_gc_trim(self) -> None:
        hass = getattr(self, "hass", None)
        exec_job = getattr(hass, "async_add_executor_job", None) if hass is not None else None
        if callable(exec_job):
            res = exec_job(_gc_and_trim_os_allocator)
            if asyncio.iscoroutine(res):
                self._spawn(res, name="unihome_gc_trim")
            elif isinstance(res, asyncio.Future) or (
                hasattr(res, "add_done_callback") and inspect.isawaitable(res)
            ):
                self._tasks.add(res)
                res.add_done_callback(self._tasks.discard)
    def schedule_post_setup_trim(self, delay_s: float = 5.0) -> None:
        """Debounced one-shot trim releasing transient catalog/AST caches after setup."""
        def_task = getattr(self, "_deferred_add_task", None)
        try:
            cur_task = asyncio.current_task()
        except RuntimeError:
            cur_task = None
        if def_task is not None and def_task is not cur_task and not def_task.done():
            return
        handle = getattr(self, "_post_trim_handle", None)
        if handle is not None:
            handle.cancel()
            self._post_trim_handle = None
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        def _run_trim() -> None:
            self._post_trim_handle = None
            if getattr(self, "_stopped", False):
                return
            _trim_all_caches(getattr(getattr(self, "stack", None), "spec_loader", None))
            self._spawn_gc_trim()

        self._post_trim_handle = loop.call_later(max(0.1, float(delay_s)), _run_trim)
    def trim_runtime_caches(self) -> None:
        """Trim transient integration, spec, and manager caches on the event loop."""
        _trim_all_caches(getattr(getattr(self, "stack", None), "spec_loader", None))
        specs = getattr(getattr(self, "hub", None), "specs", None)
        trim_specs = getattr(specs, "trim_caches", None)
        if callable(trim_specs):
            with contextlib.suppress(Exception):
                trim_specs()
        mgr = getattr(self, "manager", None)
        trim_mgr = getattr(mgr, "trim_caches", None)
        if callable(trim_mgr):
            with contextlib.suppress(Exception):
                trim_mgr(panel_active=bool(getattr(self, "_panel_subs", None)))
    async def async_trim_memory(self) -> dict[str, Any]:
        """Release transient caches and purge free pages in the OS allocator."""
        self.trim_runtime_caches()
        hass = getattr(self, "hass", None)
        if hass is not None:
            res = await _util.run_blocking(hass, _gc_and_trim_os_allocator)
        else:
            res = await asyncio.to_thread(_gc_and_trim_os_allocator)
        return dict(res) if isinstance(res, Mapping) else {"allocator": "unknown", "purged": False}
    def _cancel_auto_trim_handle(self) -> None:
        old_handle, self._auto_trim_handle = getattr(self, "_auto_trim_handle", None), None
        if old_handle is not None:
            old_handle.cancel()
    def _on_auto_trim_timer(self) -> None:
        self._auto_trim_handle = None
        if getattr(self, "_stopped", False) or getattr(self, "hass", None) is None:
            return
        opt = self.option("system_optimizer")
        cfg = opt if isinstance(opt, Mapping) else {}
        if not bool(cfg.get("auto_trim_enabled", True)):
            return
        self.reconfigure_auto_trim()
        if _INTEGRATION_VERSION is None and callable(getattr(self.hass, "async_add_executor_job", None)):
            self._spawn(_util.run_blocking(self.hass, integration_version), name="unihome_warm_version")
        self._spawn(
            self.async_trim_memory(),
            background=True,
            name="unihome_auto_trim",
        )
    def reconfigure_auto_trim(self) -> None:
        """Start, stop, or reschedule the periodic background memory trim timer."""
        self._cancel_auto_trim_handle()
        if getattr(self, "_stopped", False) or getattr(self, "hass", None) is None:
            return
        opt = self.option("system_optimizer")
        cfg = opt if isinstance(opt, Mapping) else {}
        if not bool(cfg.get("auto_trim_enabled", True)):
            return
        try:
            hours = float(cfg.get("trim_interval_hours", 6))
        except (TypeError, ValueError):
            hours = 6.0
        if not math.isfinite(hours) or hours <= 0:
            hours = 6.0
        interval_s = max(60.0, min(hours, 168.0) * 3600.0)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if getattr(loop, "is_closed", lambda: False)():
            return
        self._auto_trim_handle = loop.call_later(interval_s, self._on_auto_trim_timer)
    def _cancel_cloud_room_sync_handle(self) -> None:
        old_handle, self._cloud_room_sync_handle = getattr(self, "_cloud_room_sync_handle", None), None
        if old_handle is not None:
            old_handle.cancel()
    async def _run_cloud_room_sync(self) -> None:
        acct = getattr(self, "account", None)
        inc_fn = getattr(acct, "async_refresh_devices_incremental", None) if acct is not None else None
        if acct is None or getattr(acct, "api", None) is None or not callable(inc_fn):
            return
        try:
            sync_res = await inc_fn()
        except Exception as exc:
            _LOG.debug("periodic cloud room refresh failed: %s", type(exc).__name__)
            return
        updated_rooms = sync_res.get("updated_rooms") if isinstance(sync_res, Mapping) else None
        if updated_rooms:
            await self.async_sync_cloud_rooms(updated_rooms)
        removed_dids = sync_res.get("removed_dids") if isinstance(sync_res, Mapping) else None
        if removed_dids:
            await self.async_sync_cloud_removed_devices(removed_dids)
            with contextlib.suppress(Exception):
                apply_fn = getattr(self, "_async_apply_account", None)
                if callable(apply_fn):
                    await apply_fn(acct)
                else:
                    await UniHomeRuntime._async_apply_account(self, acct)
        if isinstance(sync_res, Mapping) and sync_res.get("ok"):
            reconciled = await self.async_reconcile_cloud_deleted_devices()
            if reconciled and not removed_dids:
                with contextlib.suppress(Exception):
                    apply_fn = getattr(self, "_async_apply_account", None)
                    if callable(apply_fn):
                        await apply_fn(acct)
                    else:
                        await UniHomeRuntime._async_apply_account(self, acct)
    def _on_cloud_room_sync_timer(self) -> None:
        self._cloud_room_sync_handle = None
        if getattr(self, "_stopped", False) or getattr(self, "hass", None) is None:
            return
        if getattr(getattr(self, "account", None), "api", None) is None:
            return
        self.reconfigure_cloud_room_sync()
        self._spawn(
            self._run_cloud_room_sync(),
            background=True,
            name="unihome_cloud_room_sync",
        )
    def reconfigure_cloud_room_sync(self, *, initial_delay_s: float | None = None) -> None:
        """Start, stop, or reschedule periodic Mi Home cloud room change sync (900s interval)."""
        self._cancel_cloud_room_sync_handle()
        if getattr(self, "_stopped", False) or getattr(self, "hass", None) is None:
            return
        if getattr(getattr(self, "account", None), "api", None) is None:
            return
        delay_s = 900.0 if initial_delay_s is None else max(1.0, float(initial_delay_s))
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if getattr(loop, "is_closed", lambda: False)():
            return
        self._cloud_room_sync_handle = loop.call_later(delay_s, self._on_cloud_room_sync_timer)
    async def async_sync_cloud_rooms(
        self,
        updated_rooms: Mapping[str, Mapping[str, str]] | None = None,
        *,
        force: bool = False,
    ) -> int:
        """Apply Xiaomi Cloud room renames/moves to HA device_registry and live hub metadata."""
        if not updated_rooms or getattr(self, "_stopped", False) or getattr(self, "hass", None) is None:
            return 0
        from homeassistant.helpers import area_registry as ar, device_registry as dr

        dev_reg = dr.async_get(self.hass)
        area_reg = ar.async_get(self.hass)
        sig_cache = getattr(self, "_dev_reg_sig", None)
        moved = 0
        for did, change in updated_rooms.items():
            if getattr(self, "_stopped", False) or did in self.excluded or not isinstance(change, Mapping):
                continue
            new_room = str(change.get("room") or "").strip()
            old_room = str(change.get("old_room") or "").strip()
            new_home = str(change.get("home") or "").strip()
            if not new_room:
                continue
            hub_info = self.hub.device(did)
            if hub_info is not None and isinstance(getattr(hub_info, "extra", None), dict):
                hub_info.extra["room"] = new_room
                if new_home:
                    hub_info.extra["home"] = new_home
            dev = self._lookup_ha_device(dev_reg, did)
            if dev is None:
                continue
            cur_area_id = getattr(dev, "area_id", None)
            cur_area_name = ""
            if cur_area_id:
                cur_area = area_reg.async_get_area(cur_area_id)
                cur_area_name = str(getattr(cur_area, "name", "") or "").strip()
            if cur_area_name == new_room:
                continue
            if force or not cur_area_id or (old_room and cur_area_name == old_room):
                area = area_reg.async_get_or_create(new_room)
                dev_reg.async_update_device(dev.id, area_id=area.id)
                if isinstance(sig_cache, dict):
                    sig_cache.pop(did, None)
                moved += 1
                _LOG.info(
                    "Synced Mi Home room change for %s: %s -> %s",
                    did,
                    cur_area_name or "<none>",
                    new_room,
                )
        if moved > 0 and not getattr(self, "_stopped", False) and getattr(self, "_panel_subs", None):
            with contextlib.suppress(Exception):
                self.panel_push("devices", self.devices_payload())
        return moved
    def _authoritative_cloud_dids(self) -> set[str] | None:
        """Return the current Xiaomi Cloud DID set when logged in with a non-empty snapshot."""
        acct = getattr(self, "account", None)
        if acct is None:
            return None
        if not (getattr(acct, "logged_in", False) or getattr(acct, "api", None) is not None):
            return None
        acct_data = getattr(acct, "data", None)
        if not isinstance(acct_data, Mapping):
            return None
        cloud_dids = {
            str(r["did"]).strip()
            for r in (acct_data.get("devices") or ())
            if isinstance(r, Mapping) and r.get("did") and str(r["did"]).strip()
        }
        return cloud_dids or None
    async def async_reconcile_cloud_deleted_devices(self) -> int:
        """Prune Xiaomi Cloud DIDs present in hub/HA registry but missing from the cloud snapshot."""
        if getattr(self, "_stopped", False) or getattr(self, "hass", None) is None:
            return 0
        cloud_dids = self._authoritative_cloud_dids()
        if cloud_dids is None:
            return 0
        deleted_set = getattr(self, "_cloud_deleted_dids", None)
        if deleted_set is None:
            deleted_set = set()
            self._cloud_deleted_dids = deleted_set
        deleted_set.difference_update(cloud_dids)
        candidates: list[str] = []
        seen: set[str] = set()
        for raw_did in list(getattr(self.hub, "devices", None) or ()):
            did = str(raw_did or "").strip()
            if did and did not in seen and _is_xiaomi_cloud_did(did) and did not in cloud_dids:
                seen.add(did)
                candidates.append(did)
        entry = getattr(self, "entry", None)
        entry_id = getattr(entry, "entry_id", None) if entry is not None else None
        if entry_id:
            from homeassistant.helpers import device_registry as dr

            dev_reg = dr.async_get(self.hass)
            entries_fn = getattr(dr, "async_entries_for_config_entry", None)
            if callable(entries_fn):
                for dev in entries_fn(dev_reg, entry_id):
                    for ident in getattr(dev, "identifiers", None) or ():
                        if len(ident) == 2 and ident[0] == DOMAIN:
                            did = str(ident[1] or "").strip()
                            if did and did not in seen and _is_xiaomi_cloud_did(did) and did not in cloud_dids:
                                seen.add(did)
                                candidates.append(did)
        if not candidates:
            return 0
        deleted_set.update(candidates)
        return await self.async_sync_cloud_removed_devices(candidates)
    async def async_sync_cloud_removed_devices(
        self,
        removed_dids: Iterable[str] | None = None,
    ) -> int:
        """Remove Mi Home cloud-deleted devices from HA registry, entities, router, and hub."""
        if not removed_dids or getattr(self, "_stopped", False) or getattr(self, "hass", None) is None:
            return 0
        acct = getattr(self, "account", None)
        acct_data = getattr(acct, "data", None) if acct is not None else None
        still_present = {
            str(r["did"]).strip()
            for r in (acct_data.get("devices") or ())
            if isinstance(r, Mapping) and r.get("did") and str(r["did"]).strip()
        } if isinstance(acct_data, Mapping) else set()
        deleted_set = getattr(self, "_cloud_deleted_dids", None)
        if deleted_set is None:
            deleted_set = set()
            self._cloud_deleted_dids = deleted_set
        removed = 0
        seen: set[str] = set()
        for raw_did in removed_dids:
            if getattr(self, "_stopped", False):
                break
            did = str(raw_did or "").strip()
            if not did or did in seen:
                continue
            seen.add(did)
            if not _is_xiaomi_cloud_did(did):
                continue
            if did in still_present:
                deleted_set.discard(did)
                continue
            deleted_set.add(did)
            had_hub_dev = self.hub.device(did) is not None
            dropped = await self.async_drop_device(did, keep_hub_device=False)
            if dropped > 0 or had_hub_dev:
                removed += 1
                _LOG.info("Removed Mi Home deleted device %s from UniHome", did)
        if removed > 0 and not getattr(self, "_stopped", False) and getattr(self, "_panel_subs", None):
            with contextlib.suppress(Exception):
                self.panel_push("devices", self.devices_payload())
            with contextlib.suppress(Exception):
                rows = self.transport_rows()
                self.panel_push("status", {
                    "counts": self.counts(),
                    "transports": rows,
                    "hubs": self.hubs_payload(rows),
                    "excluded": len(self.excluded),
                })
        return removed
    @property
    def esphome(self) -> Any:
        if self._esphome is None:
            return self._ensure_esphome()
        return self._esphome

    @esphome.setter
    def esphome(self, value: Any) -> None:
        self._esphome = value
    def _ensure_esphome(self) -> Any:
        if self._esphome is not None:
            return self._esphome
        from unihome.platforms.esphome import EspHomeManager

        esp_opt = self.option("esphome") or {}
        mgr = EspHomeManager(
            idle_ttl_s=float(esp_opt.get("idle_ttl_s") or 120.0),
            persistent=bool(esp_opt.get("persistent", True)),
        )
        ble = getattr(getattr(self, "stack", None), "ble", None)
        ingest = getattr(ble, "ingest_advertisement", None)
        set_ble_cb = getattr(mgr, "set_ble_adv_callback", None)
        if callable(ingest) and callable(set_ble_cb):
            set_ble_cb(ingest)
        self._esphome = mgr
        return mgr
    @property
    def esphome_bridge(self) -> Any:
        if self._esphome_bridge is None:
            from .bridges.esphome import EspHomeHaBridge

            self._esphome_bridge = EspHomeHaBridge(self)
        return self._esphome_bridge

    @esphome_bridge.setter
    def esphome_bridge(self, value: Any) -> None:
        self._esphome_bridge = value
    def _yaml_options_ref(self) -> Any:
        hass = getattr(self, "hass", None)
        hass_data = getattr(hass, "data", None)
        if not isinstance(hass_data, Mapping):
            return None
        dom = hass_data.get(DOMAIN)
        if not isinstance(dom, Mapping):
            return None
        return dom.get(DATA_YAML_OPTIONS)
    @property
    def options(self) -> dict[str, Any]:
        raw = self.entry.options
        yaml_opts = self._yaml_options_ref()
        if (
            self._opt_merged is None
            or self._opt_raw is None
            or raw != self._opt_raw
            or (yaml_opts or {}) != (self._opt_yaml or {})
        ):
            self._opt_src = raw
            self._opt_raw = fast_copy(dict(raw))
            self._opt_yaml_src = yaml_opts
            self._opt_yaml = fast_copy(dict(yaml_opts)) if isinstance(yaml_opts, Mapping) else {}
            base = merge_yaml_options(self._opt_raw, self._opt_yaml) if self._opt_yaml else self._opt_raw
            self._opt_merged = merged_options(base)
        return fast_copy(self._opt_merged)
    def option(self, key: str, default: Any = None) -> Any:
        """``self.options.get(key, default)`` from the cached merged view. Containers come back
        as copies, so a caller can never change the cache."""
        raw = self.entry.options
        yaml_opts = self._yaml_options_ref()
        rebuild = self._opt_raw is None or self._opt_merged is None
        if not rebuild:
            if raw is self._opt_src:
                cur_val = raw.get(key, _MISSING)
                prev_val = self._opt_raw.get(key, _MISSING)
                if cur_val != prev_val or type(cur_val) is not type(prev_val):
                    rebuild = True
                elif key == "ble_bindkeys":
                    cur_bk = raw.get("bindkeys", _MISSING)
                    prev_bk = self._opt_raw.get("bindkeys", _MISSING)
                    if cur_bk != prev_bk or type(cur_bk) is not type(prev_bk):
                        rebuild = True
            elif raw != self._opt_raw:
                rebuild = True
            else:
                self._opt_src = raw
        if not rebuild:
            if yaml_opts is not self._opt_yaml_src:
                if (yaml_opts or {}) != (self._opt_yaml or {}):
                    rebuild = True
                else:
                    self._opt_yaml_src = yaml_opts
            elif key in ("ai", "features") and isinstance(yaml_opts, Mapping):
                if yaml_opts.get(key, _MISSING) != (self._opt_yaml or {}).get(key, _MISSING):
                    rebuild = True
        if rebuild:
            self._opt_src = raw
            self._opt_raw = fast_copy(dict(raw))
            self._opt_yaml_src = yaml_opts
            self._opt_yaml = fast_copy(dict(yaml_opts)) if isinstance(yaml_opts, Mapping) else {}
            base = merge_yaml_options(self._opt_raw, self._opt_yaml) if self._opt_yaml else self._opt_raw
            self._opt_merged = merged_options(base)
        v = self._opt_merged.get(key, default)
        return fast_copy(v)
    def is_esphome_enabled(self) -> bool:
        """Return True unless built-in ESPHome integration is explicitly disabled."""
        return esphome_enabled(getattr(getattr(self, "entry", None), "options", None))
