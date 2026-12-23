from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'runtime' == '__init__' else _il.import_module('.runtime', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _UniHomeRuntimeSplitMixin3:
    __slots__ = ()

    async def _async_stop_impl(self) -> None:
        self._stopped = True
        local_ev = getattr(self, "_local_ready_ev", None)
        if local_ev is not None:
            local_ev.set()
        self.supervisor.stop()
        self.supervisor.issues.clear_all()
        me = asyncio.current_task()
        early_tasks = [t for t in tuple(self._tasks) if t is not me and not t.done()]
        for t in early_tasks:
            t.cancel()
        if self.account is not None:
            self.account.on_auth_error = None
            self.account.on_auth_ok = None
        for u in self._unsubs:
            with contextlib.suppress(Exception):
                u()
        self._unsubs.clear()
        for name in ("unihome", "custom_components.unihome"):
            logging.getLogger(name).removeHandler(self.logs)
        self.logs.listeners.clear()
        shared_log_h = getattr(self, "_shared_log_handle", None)
        if shared_log_h is not None:
            shared_log_h.cancel()
            self._shared_log_handle = None
        shared_log_pending = getattr(self, "_shared_log_pending", None)
        if shared_log_pending is not None:
            shared_log_pending.clear()
            self._shared_log_pending = None
        self._shared_log_cb = None
        for cancel_log in tuple(getattr(self, "_log_cancels", ())):
            with contextlib.suppress(Exception):
                cancel_log()
        log_cancels = getattr(self, "_log_cancels", None)
        if log_cancels is not None:
            log_cancels.clear()
        if self._flush_handle is not None:
            self._flush_handle.cancel()
            self._flush_handle = None
        if self._sample_handle is not None:
            self._sample_handle.cancel()
            self._sample_handle = None
        if getattr(self, "_health_handle", None) is not None:
            self._health_handle.cancel()
            self._health_handle = None
        if getattr(self, "_trim_handle", None) is not None:
            self._trim_handle.cancel()
            self._trim_handle = None
        if getattr(self, "_cloud_stat_handle", None) is not None:
            self._cloud_stat_handle.cancel()
            self._cloud_stat_handle = None
        er_handles = getattr(self, "_enable_refresh_handles", None)
        if er_handles:
            for handle in er_handles.values():
                handle.cancel()
            er_handles.clear()
        stop_timeout = max(0.02, float(getattr(self, "_STOP_TIMEOUT_S", 5.0) or 5.0))
        poll_task, self._poll_task = self._poll_task, None
        if poll_task is not None and not poll_task.done():
            poll_task.cancel()
            try:
                async with asyncio.timeout(min(3.0, stop_timeout)):
                    await poll_task
            except asyncio.CancelledError:
                cur_task = asyncio.current_task()
                if cur_task is not None and cur_task.cancelling():
                    raise
            except TimeoutError:
                _LOG.warning("poll task timed out after %.1fs during stop", min(3.0, stop_timeout))
            except Exception:
                _LOG.debug("poll task raised during stop", exc_info=True)
        self._cancel_auto_trim_handle()
        self._cancel_cloud_room_sync_handle()
        self._cancel_vrf_confirm_timers()
        self._cancel_vrf_read_tasks()
        vrf_inflight = getattr(self, "_vrf_inflight", None)
        if vrf_inflight is not None:
            vrf_inflight.clear()
        vrf_pilot = getattr(self, "_vrf_pilot", None)
        if vrf_pilot is not None:
            vrf_pilot.clear()
        self._poll_backoff.clear()
        fast_bo = getattr(self, "_fast_occ_backoff", None)
        if fast_bo is not None:
            fast_bo.clear()
        meter_at = getattr(self, "_meter_poll_at", None)
        if meter_at is not None:
            meter_at.clear()
        unpushed_at = getattr(self, "_unpushed_poll_at", None)
        if unpushed_at is not None:
            unpushed_at.clear()
        catchup_at = getattr(self, "_catchup_poll_at", None)
        if catchup_at is not None:
            catchup_at.clear()
        self._dirty.clear()
        state_only = getattr(self, "_dirty_state_only", None)
        if state_only is not None:
            state_only.clear()
        self._panel_subs.clear()
        self._listeners.clear()
        ent_listeners = getattr(self, "_ent_listeners", None)
        if ent_listeners is not None:
            ent_listeners.clear()
        ent_prop_idx = getattr(self, "_ent_prop_idx", None)
        if ent_prop_idx is not None:
            ent_prop_idx.clear()
        if getattr(self, "_pending_props", None):
            self._pending_props.clear()
        self._prop_notify_scheduled = False
        if getattr(self, "_ble_discover_handle", None) is not None:
            self._ble_discover_handle.cancel()
            self._ble_discover_handle = None
        self.stop_ble_mesh_self_heal_watchdog()
        room_handles = getattr(self, "_room_assign_handles", None)
        if room_handles:
            for h in list(room_handles.values()):
                h.cancel()
            room_handles.clear()

        async def _bounded_stop(label: str, target: Any, timeout_s: float = stop_timeout) -> None:
            try:
                async with asyncio.timeout(timeout_s):
                    await sa.maybe_await(target() if callable(target) else target)
            except TimeoutError:
                _LOG.warning("%s timed out after %.1fs during stop", label, timeout_s)
            except Exception:
                _LOG.debug("%s did not stop cleanly", label)

        trim_h = getattr(self, "_post_trim_handle", None)
        if trim_h is not None:
            trim_h.cancel()
            self._post_trim_handle = None
        def_task = getattr(self, "_deferred_add_task", None)
        self._deferred_add_task = None
        if def_task is not None and not def_task.done():
            def_task.cancel()
        healer = getattr(self, "_mesh_self_healer", None)
        if healer is not None and callable(getattr(healer, "async_close", None)):
            await _bounded_stop("mesh self healer", healer.async_close, min(3.0, stop_timeout))
        if getattr(self, "light_groups", None) is not None:
            await _bounded_stop("light group manager", self.light_groups.async_stop)
        if self.attached_video is not None:
            await _bounded_stop("video manager", self.attached_video.async_stop)
        if self.attached_router_wan is not None:
            rw = self._router_wan
            self._router_wan = None
            shut = getattr(rw, "async_shutdown", None)
            if callable(shut):
                await _bounded_stop("router_wan coordinator", shut)
        if self.attached_smartcore is not None:
            await _bounded_stop("smartcore omni", self.attached_smartcore.async_stop)
        if getattr(self, "notices", None) is not None:
            await _bounded_stop("device notices", self.notices.async_stop)
        try:
            if self._esphome_bridge is not None:
                self._esphome_bridge.close()
        except Exception:
            _LOG.debug("esphome bridge did not close cleanly")
        detach_mesh, self._mesh_mgr_detach = getattr(self, "_mesh_mgr_detach", None), None
        if callable(detach_mesh):
            with contextlib.suppress(Exception):
                detach_mesh()
        esp = getattr(self, "_esphome", None)
        if esp is not None:
            set_ble_cb = getattr(esp, "set_ble_adv_callback", None)
            if callable(set_ble_cb):
                with contextlib.suppress(Exception):
                    set_ble_cb(None)
            await _bounded_stop("esphome manager", esp.async_close)
        sgcc_bridge, self.sgcc_bridge = getattr(self, "sgcc_bridge", None), None
        if sgcc_bridge is not None and callable(getattr(sgcc_bridge, "close", None)):
            with contextlib.suppress(Exception):
                sgcc_bridge.close()
        if self.attached_sgcc is not None:
            await _bounded_stop("sgcc hub", self.attached_sgcc.async_close)
        if getattr(self, "_router_ble", None) is not None:
            await _bounded_stop(
                "router BLE proxy manager",
                lambda: self._router_ble.stop(restore_router=False),
            )
        self._seed_load_task = None
        mgr = getattr(self, "manager", None)
        trim_mgr = getattr(mgr, "trim_caches", None)
        if callable(trim_mgr):
            with contextlib.suppress(Exception):
                trim_mgr(panel_active=False)
        heavy_read_at = getattr(self, "_heavy_read_at", None)
        if heavy_read_at is not None:
            heavy_read_at.clear()
        last_seen = getattr(self, "last_seen", None)
        if last_seen is not None:
            last_seen.clear()
        for cache_attr in (
            "_dev_reg_sig",
            "_active_product_names",
            "_known_catalog_models",
            "_ble_checked_unknown_macs",
            "_bridged_ha_cache",
            "_vrf_group_cache",
            "latency_history",
        ):
            cache_obj = getattr(self, cache_attr, None)
            if cache_obj is not None:
                cache_obj.clear()
        self._ext_reg_idx = None
        self._ext_reg_idx_fp = None
        _trim_all_caches(getattr(getattr(self, "stack", None), "spec_loader", None))
        router = getattr(getattr(self, "stack", None), "router", None)
        if router is not None and getattr(self, "hass", None) is not None:
            await _bounded_stop("latency seed save", lambda: async_save_seeds(self.hass, router), min(3.0, stop_timeout))
        try:
            await _bounded_stop("transport stack", self.stack.stop, max(stop_timeout, min(8.0, stop_timeout * 1.6)))
        finally:
            try:
                from unihome.net.io_hub import async_close_io_hub
            except Exception:
                async_close_io_hub = None  # type: ignore[assignment]
            if async_close_io_hub is not None:
                await _bounded_stop("native io hub", async_close_io_hub, min(3.0, stop_timeout))
            close = getattr(self.account, "async_close", None)
            if callable(close):
                await _bounded_stop("cloud account", close, stop_timeout)
            rem_tasks = [t for t in dict.fromkeys((*early_tasks, *tuple(self._tasks))) if t is not me and not t.done()]
            for t in rem_tasks:
                t.cancel()
            if rem_tasks:
                try:
                    async with asyncio.timeout(3.0):
                        await asyncio.gather(*rem_tasks, return_exceptions=True)
                except TimeoutError:
                    _LOG.warning("runtime background tasks did not finish within 3.0s")
            self._tasks.clear()
            trigger_dids = getattr(self, "_trigger_dids", None)
            if isinstance(trigger_dids, dict):
                trigger_dids.clear()
            dom_data = getattr(getattr(self, "hass", None), "data", None)
            if isinstance(dom_data, dict):
                dom_bucket = dom_data.get(DOMAIN)
                if isinstance(dom_bucket, dict):
                    td_map = dom_bucket.get("_trigger_dids")
                    if isinstance(td_map, dict):
                        eid_key = str(getattr(getattr(self, "entry", None), "entry_id", "") or "_default")
                        if not td_map.get(eid_key):
                            td_map.pop(eid_key, None)
    def _spawn(
        self,
        coro: Any,
        *,
        background: bool = True,
        name: str | None = None,
    ) -> asyncio.Task[Any] | None:
        if getattr(self, "_stopped", False):
            if asyncio.iscoroutine(coro):
                coro.close()
            return None
        t: asyncio.Task[Any] | None = None
        if background:
            entry_bg = getattr(getattr(self, "entry", None), "async_create_background_task", None)
            if callable(entry_bg):
                t = entry_bg(self.hass, coro, name or "unihome_bg")
            else:
                hass_bg = getattr(self.hass, "async_create_background_task", None)
                if callable(hass_bg):
                    t = hass_bg(coro, name=name or "unihome_bg")
        if t is None:
            t = self.hass.async_create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
        return t
    def _schedule_memory_trim(self, delay_s: float = 45.0) -> None:
        if getattr(self, "_stopped", False):
            return
        if getattr(self, "_trim_handle", None) is not None:
            self._trim_handle.cancel()
            self._trim_handle = None
        loop = getattr(self.hass, "loop", None)
        if loop is not None:
            self._trim_handle = loop.call_later(delay_s, self._trim_memory)
    @callback
    def _trim_memory(self) -> None:
        self._trim_handle = None
        if getattr(self, "_stopped", False):
            return
        router = getattr(getattr(self, "stack", None), "router", None)
        if router is not None and getattr(self, "hass", None) is not None:
            self._spawn(async_save_seeds(self.hass, router, min_interval_s=1800.0))
        loader = getattr(getattr(self, "hub", None), "specs", None)
        trim = getattr(loader, "trim_caches", None)
        if callable(trim):
            with contextlib.suppress(Exception):
                trim()
        panel_active = bool(getattr(self, "_panel_subs", None))
        mgr = getattr(self, "manager", None)
        trim_mgr = getattr(mgr, "trim_caches", None)
        if callable(trim_mgr):
            with contextlib.suppress(Exception):
                trim_mgr(panel_active=panel_active)
        if not panel_active:
            with contextlib.suppress(Exception):
                self._bridged_ha_cache.clear()
            lat = getattr(self, "latency_history", None)
            if isinstance(lat, dict):
                lat.clear()
            with contextlib.suppress(Exception):
                from .core import settings as _settings
                from unihome.core.customizes.catalog import clear_market_cache
                from unihome.core.customizes.product_names import (
                    clear_product_names_cache,
                    is_product_names_cached,
                    load_product_names,
                )
                from unihome.core.customizes.store import clear_caches as clear_cust_caches

                clear_schema = getattr(_settings, "clear_schema_cache", None)
                if callable(clear_schema):
                    clear_schema()
                if is_product_names_cached():
                    zh_map, en_map = load_product_names(allow_io=False)
                    active_names: dict[tuple[bool, str], str] = {}
                    known_models: set[str] = set()
                    devices = getattr(getattr(self, "hub", None), "devices", None) or {}
                    for d in devices.values():
                        m = str(getattr(d, "model", "") or "").strip()
                        if not m:
                            continue
                        zh_val = zh_map.get(m) or en_map.get(m) or ""
                        en_val = en_map.get(m) or zh_map.get(m) or ""
                        if zh_val:
                            active_names[(True, m)] = zh_val
                        if en_val:
                            active_names[(False, m)] = en_val
                        if m in zh_map:
                            known_models.add(m)
                    self._active_product_names = active_names
                    self._known_catalog_models = known_models
                clear_product_names_cache()
                clear_market_cache()
                clear_cust_caches()
    async def _async_add_dids_paced(
        self,
        dids: list[str],
        *,
        batch_size: int = 24,
        concurrency: int = 6,
        pause_s: float = 0.04,
    ) -> int:
        if not dids or getattr(self, "_stopped", False):
            return 0
        sem = asyncio.Semaphore(concurrency)

        async def _add_one(did: str) -> int:
            if getattr(self, "_stopped", False):
                return 0
            async with sem:
                if getattr(self, "_stopped", False):
                    return 0
                return await self.async_add_device(did, force_retry=True)

        total = 0
        step = max(1, batch_size)
        for idx in range(0, len(dids), step):
            if getattr(self, "_stopped", False):
                break
            chunk = dids[idx:idx + step]
            total += sum(await asyncio.gather(*(_add_one(did) for did in chunk)))
            if pause_s > 0.0 and idx + step < len(dids) and not getattr(self, "_stopped", False):
                await asyncio.sleep(pause_s)
        return total
    def _has_panel_subs(self) -> bool:
        return bool(getattr(self, "_panel_subs", None)) or "panel_push" in getattr(self, "__dict__", ())
    async def _async_finish_deferred_add(self, dids: list[str]) -> None:
        try:
            self._bulk_adding = True
            try:
                await self._async_add_dids_paced(dids, batch_size=24, concurrency=6, pause_s=0.04)
            finally:
                self._bulk_adding = False
            if getattr(self, "_stopped", False):
                return
            self.apply_pins()
            if self._has_panel_subs():
                with contextlib.suppress(Exception):
                    self.panel_push("devices", self.devices_payload())
            if getattr(self, "entry", None) is not None and self.option("auto_enable_switch_flex_mode", False):
                self.schedule_switch_flex_mode()
            self._schedule_memory_trim()
            self._deferred_add_task = None
            self.schedule_post_setup_trim(delay_s=1.0)
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOG.debug("deferred batch device add stopped early", exc_info=True)
        finally:
            self._deferred_add_task = None
    async def async_add_all(self, *, background_threshold: int = 0) -> int:
        await self._async_ensure_seeds()
        await self._async_sync_transport_exclusions()
        with contextlib.suppress(Exception):
            await self.async_reconcile_cloud_deleted_devices()

        included_dids = [did for did in list(self.hub.devices) if not self._judge(did)]

        def _priority_key(did: str) -> tuple[int, int]:
            dev = self.hub.device(did)
            model = str(getattr(dev, "model", "") or "").lower()
            is_gw = 0 if any(tok in model for tok in (".gateway.", ".hub", ".router.")) else 1
            has_spec = 0 if self.hub.spec_for(did) is not None else 1
            return (is_gw, has_spec)

        included_dids.sort(key=_priority_key)
        self._initial_sync_done = True
        if getattr(self, "_router_ble", None) is not None:
            with contextlib.suppress(Exception):
                self._router_ble.push_tracked_macs()
        if background_threshold > 0 and len(included_dids) > background_threshold:
            first_count = min(48, background_threshold)
            first_batch = included_dids[:first_count]
            rest_batch = included_dids[first_count:]
            self._bulk_adding = True
            try:
                n = await self._async_add_dids_paced(first_batch, batch_size=24, concurrency=6, pause_s=0.04)
            finally:
                self._bulk_adding = False
            if rest_batch and not getattr(self, "_stopped", False):
                self._deferred_add_task = self._spawn(self._async_finish_deferred_add(rest_batch))
            else:
                if getattr(self, "entry", None) is not None and self.option("auto_enable_switch_flex_mode", False):
                    self.schedule_switch_flex_mode()
                self._schedule_memory_trim()
                self.schedule_post_setup_trim(delay_s=1.0)
            return n
        pause_s = 0.04 if len(included_dids) > 32 else 0.0
        self._bulk_adding = True
        try:
            n = await self._async_add_dids_paced(included_dids, batch_size=24, concurrency=6, pause_s=pause_s)
        finally:
            self._bulk_adding = False
        if getattr(self, "entry", None) is not None and self.option("auto_enable_switch_flex_mode", False):
            self.schedule_switch_flex_mode()
        self._schedule_memory_trim()
        return n
