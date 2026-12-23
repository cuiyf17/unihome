from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'runtime' == '__init__' else _il.import_module('.runtime', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _UniHomeRuntimeSplitMixin2:
    __slots__ = ()

    # -------------------------------------------------------------- wiring

    def start(self) -> None:
        self._started_at = time.monotonic()
        prop, event, avail, devices = sa.bus_topics()
        self._unsubs += [
            self.bus.subscribe(devices, self.notices.on_devices),
            self.bus.subscribe(devices, self._on_devices_refresh),
            self.bus.subscribe(prop, self._on_prop),
            self.bus.subscribe(event, self._on_event),
            self.bus.subscribe(avail, self._on_avail),
            self.hub.on_device(self._on_device),
        ]
        on_spec = getattr(self.hub, "on_spec", None)
        if callable(on_spec):
            unsub_spec = on_spec(self._on_spec)
            if callable(unsub_spec):
                self._unsubs.append(unsub_spec)
        ha_bus = getattr(self.hass, "bus", None)
        listen = getattr(ha_bus, "async_listen", None)
        if callable(listen):
            self._unsubs.append(listen("device_registry_updated", self._on_ha_reg_updated))
            self._unsubs.append(listen("area_registry_updated", self._on_ha_reg_updated))
            self._unsubs.append(listen("entity_registry_updated", self._on_entity_reg_updated))
        for name in ("unihome", "custom_components.unihome"):
            logging.getLogger(name).addHandler(self.logs)
        if self.account is not None:
            self.account.on_auth_error = self._on_auth_error
            self.account.on_auth_ok = self._on_auth_ok
        self.supervisor.start()
        sgcc_opt = self.option("sgcc")
        if self.attached_sgcc is not None or (isinstance(sgcc_opt, Mapping) and sgcc_opt.get("enabled")):
            self.sgcc.start()
        self.apply_ble_discovery_options()
        if self.option("ble_mesh_reset_self_heal", True):
            self._spawn(self._async_load_mesh_self_heal_if_saved())
        self.start_ble_mesh_self_heal_watchdog()
        vid_opt = self.option("video")
        if self.attached_video is not None or (
            isinstance(vid_opt, Mapping)
            and (
                vid_opt.get("sources")
                or vid_opt.get("lock_cameras")
                or vid_opt.get("enabled") is True
                or (isinstance(vid_opt.get("archive"), Mapping) and vid_opt["archive"].get("enabled"))
            )
        ):
            self.video.start()
        self._start_seed_load()
        self._spawn(self.notices.async_start())
        if self.account is not None:
            self._spawn(self._async_warm_product_names())
        if self.is_esphome_enabled():
            self._spawn(self._async_start_esphome())
        if getattr(self, "_router_ble", None) is not None or self.option("ble_ssh_proxies"):
            self._spawn(self.router_ble.start())
        self.reconfigure_auto_trim()
        self.reconfigure_cloud_room_sync(initial_delay_s=60.0)
        if _INTEGRATION_VERSION is None and callable(getattr(self.hass, "async_add_executor_job", None)):
            self._spawn(_util.run_blocking(self.hass, integration_version), name="unihome_warm_version")
    def _start_seed_load(self) -> None:
        if getattr(self, "_stopped", False) or getattr(self, "_seeds_loaded", False):
            return
        if getattr(self, "_seed_load_task", None) is not None:
            return
        router = getattr(getattr(self, "stack", None), "router", None)
        if router is None or getattr(self, "hass", None) is None:
            self._seeds_loaded = True
            return
        bg = getattr(getattr(self, "entry", None), "async_create_background_task", None)
        if callable(bg):
            t = bg(self.hass, self._run_seed_load(), "unihome_seed_load")
        elif callable(hbg := getattr(self.hass, "async_create_background_task", None)):
            t = hbg(self._run_seed_load(), name="unihome_seed_load")
        else:
            t = self.hass.async_create_task(self._run_seed_load())
        self._seed_load_task = t
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
    async def _run_seed_load(self) -> int:
        try:
            router = getattr(getattr(self, "stack", None), "router", None)
            if router is None or getattr(self, "hass", None) is None:
                return 0
            return await async_load_seeds(self.hass, router)
        finally:
            self._seeds_loaded = True
            self._seed_load_task = None
    async def _async_ensure_seeds(self) -> int:
        if getattr(self, "_seeds_loaded", False):
            return 0
        task = getattr(self, "_seed_load_task", None)
        if task is not None:
            if not task.done():
                try:
                    return await asyncio.shield(task)
                except Exception:
                    return 0
            return 0
        return await self._run_seed_load()
    def _ui_lang(self) -> str:
        return str(getattr(getattr(self.hass, "config", None), "language", "") or "zh")
    def _allow_product_names_io(self) -> bool:
        """Never open ``product_names.json.gz`` synchronously on HA's event loop."""
        from unihome.core.customizes.product_names import (
            _use_rodata_product_names,
            is_product_names_cached,
            load_product_names,
        )

        if is_product_names_cached() or _use_rodata_product_names():
            return True
        hass = getattr(self, "hass", None)
        if hass is not None and callable(getattr(hass, "async_add_executor_job", None)):
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return True
            task = getattr(self, "_product_names_preload_task", None)
            if (task is None or task.done()) and not getattr(self, "_stopped", False):
                async def _preload() -> None:
                    try:
                        await _util.run_blocking(hass, load_product_names)
                    finally:
                        self._product_names_preload_task = None

                t = self._spawn(_preload(), background=True, name="unihome_product_names_preload")
                self._product_names_preload_task = t
            return False
        return True
    def product_name(self, model: str | None, *, lang: str | None = None) -> str:
        if not model:
            return ""
        m = str(model).strip()
        if not m:
            return ""
        extra = getattr(self, "_product_names", None)
        if extra is not None:
            ev = extra.get(m)
            if isinstance(ev, str):
                ev_s = ev.strip()
                if ev_s:
                    return ev_s
        resolved_lang = lang or self._ui_lang()
        is_zh = str(resolved_lang or "zh").strip().lower().startswith("zh")
        active = getattr(self, "_active_product_names", None)
        if active:
            hit = active.get((is_zh, m))
            if hit:
                return hit
        from unihome.core.customizes.product_names import product_name as _pname

        return _pname(
            model,
            lang=resolved_lang,
            extra=extra,
            allow_io=self._allow_product_names_io(),
        )
    def model_names_map(self, models: Iterable[str], *, lang: str | None = None) -> dict[str, str]:
        from unihome.core.customizes.product_names import disambiguate_model_names

        return disambiguate_model_names(
            models,
            lang=lang or self._ui_lang(),
            extra=getattr(self, "_product_names", None),
            allow_io=self._allow_product_names_io(),
        )
    async def _async_warm_product_names(self) -> None:
        if self.account is None or getattr(self, "_stopped", False) or getattr(self, "hass", None) is None:
            return
        if self._product_names_warming:
            return
        self._product_names_warming = True
        try:
            from homeassistant.helpers import aiohttp_client
            from homeassistant.helpers.storage import Store
            from unihome.core.customizes.product_names import (
                _use_rodata_product_names,
                async_fetch_product_names,
                is_queryable_miot_model,
                load_product_names,
                product_name as _rodata_pname,
            )

            if getattr(self, "_product_names", None) is None:
                self._product_names = {}
            store = getattr(self, "_product_names_store", None)
            if store is None:
                store = self._product_names_store = Store(self.hass, 1, f"{DOMAIN}.product_names")
            if not self._product_names_loaded:
                try:
                    raw = await store.async_load()
                    if isinstance(raw, Mapping):
                        for k, v in raw.items():
                            if isinstance(k, str) and isinstance(v, str):
                                self._product_names.setdefault(k, v)
                except Exception:
                    pass
                self._product_names_loaded = True

            cands = sorted({
                str(d.model).strip()
                for d in self.hub.devices.values()
                if getattr(d, "model", None)
                and is_queryable_miot_model(d.model)
                and str(d.model).strip() not in self._product_names
            })
            if not cands:
                return
            if _use_rodata_product_names():
                def _missing_rodata() -> list[str]:
                    return [m for m in cands if not _rodata_pname(m, lang="zh", allow_io=True)]

                missing = await _util.run_blocking(self.hass, _missing_rodata)
            else:
                zh_map, _en_map = await _util.run_blocking(self.hass, load_product_names)
                missing = [m for m in cands if m not in zh_map]
            if not missing:
                return
            session = aiohttp_client.async_get_clientsession(self.hass)
            fetched = await async_fetch_product_names(session, missing)
            if not fetched or getattr(self, "_stopped", False):
                return
            self._product_names.update(fetched)
            with contextlib.suppress(Exception):
                await store.async_save(self._product_names)
            named_models = {m for m, nm in fetched.items() if nm}
            if named_models:
                for d in list(self.hub.devices.values()):
                    if d.model in named_models and d.did not in self.excluded:
                        self.async_register_device(d)
        except asyncio.CancelledError:
            raise
        except Exception as err:
            _LOG.debug("product name warm failed: %s", type(err).__name__)
        finally:
            self._product_names_warming = False
    async def _async_load_mesh_self_heal_if_saved(self) -> None:
        if getattr(self, "_stopped", False) or getattr(self, "entry", None) is None:
            return
        if getattr(self, "_mesh_self_healer", None) is None:
            eid = str(getattr(self.entry, "entry_id", "") or "")
            skey = f"unihome.{eid}.mesh_self_heal"
            stores_mem = (getattr(self.hass, "data", None) or {}).get("_stores")
            has_mem = isinstance(stores_mem, Mapping) and skey in stores_mem
            if not has_mem:
                cfg_path = getattr(getattr(self.hass, "config", None), "path", None)
                if callable(cfg_path):
                    try:
                        spath = Path(cfg_path(".storage", skey))
                        if not await _util.run_blocking(self.hass, spath.is_file):
                            return
                    except Exception:
                        pass
        await self.mesh_self_healer.async_load()
        if getattr(self.mesh_self_healer, "_pending_reset_macs", None):
            self.schedule_ble_mesh_self_heal(delay_s=3.0)
    async def _async_start_esphome(self) -> None:
        if getattr(self, "_stopped", False) or not self.is_esphome_enabled():
            return
        from .ecosystems import async_sync_esphome_specs

        try:
            esp_opt = self.option("esphome") or {}
            await async_sync_esphome_specs(
                self.hass,
                self.esphome,
                yaml_dir=str(esp_opt.get("yaml_dir") or ""),
                options=self.options,
            )
            if getattr(self, "_stopped", False):
                return
            nids = self.esphome.node_ids()
            if nids:
                try:
                    from homeassistant.components import zeroconf as ha_zc

                    zc = await ha_zc.async_get_instance(self.hass)
                    if getattr(self, "_stopped", False):
                        return
                    self.esphome.set_zeroconf_instance(zc)
                except Exception:
                    pass
            if getattr(self, "_stopped", False):
                return
            for nid in nids:
                self.esphome_bridge.sync_node_entities(nid, only_domain="update")
            if self.mesh_pool is not None and self._mesh_mgr_detach is None:
                attach = getattr(self.mesh_pool, "attach_esphome_manager", None)
                if callable(attach):
                    self._mesh_mgr_detach = attach(self.esphome)
            if self.esphome.persistent and not getattr(self, "_stopped", False):
                await self.esphome.start_persistent()
            if getattr(self, "_stopped", False):
                return
            if nids:
                self._spawn(self.esphome_bridge.async_refresh_versions())
                self._schedule_esphome_room_warmup()
        except Exception as err:
            _LOG.warning("ESPHome startup failed: %s", err)
    async def async_ensure_esphome_mesh_ready(
        self,
        *,
        sync_keys: bool = True,
        replay_bt: bool = True,
    ) -> tuple[Any, Any]:
        """Dynamically create/attach/start ESPHome Mesh transport when keys or proxies arrive post-boot."""
        if getattr(self, "_stopped", False):
            return None, None
        from .ecosystems.payload import find_mesh_pool_and_transport
        from unihome.core.types import TransportKind

        pool, mesh_tr = find_mesh_pool_and_transport(self)
        esp_opt = self.option("esphome") or {}
        proxies_cfg: list[dict[str, Any]] = []
        for p in esp_opt.get("proxies") or ():
            if not isinstance(p, Mapping) or p.get("enabled") is False:
                continue
            host = str(p.get("host") or "").strip()
            if not host:
                continue
            row: dict[str, Any] = {"host": host, "port": int(p.get("port") or 6053)}
            pid = str(p.get("proxy_id") or p.get("node_id") or p.get("name") or "").strip()
            if pid:
                row["proxy_id"] = pid
                row["name"] = str(p.get("name") or pid)
            if p.get("noise_psk"):
                row["noise_psk"] = str(p["noise_psk"])
            if p.get("mac"):
                row["mac"] = str(p["mac"]).strip().upper()
            proxies_cfg.append(row)

        if mesh_tr is None and self.stack is not None:
            tr_map = getattr(self.stack, "options", {}).setdefault("transports", {})
            cfg = tr_map.setdefault(TransportKind.ESPHOME_MESH, {"enabled": None})
            opts = cfg.setdefault("options", {})
            opts["allow_shared_manager"] = True
            cfg_dir = getattr(getattr(self.hass, "config", None), "config_dir", None)
            if cfg_dir:
                opts.setdefault("state_path", str(Path(str(cfg_dir)) / ".storage" / "unihome_mesh_state.json"))
            if proxies_cfg:
                opts["proxies"] = proxies_cfg
            rescan_fn = getattr(self.stack, "rescan", None)
            if callable(rescan_fn):
                try:
                    await rescan_fn()
                except Exception as err:
                    _LOG.warning("ESPHome Mesh rescan failed: %s", err)
                if getattr(self, "_stopped", False):
                    return pool, mesh_tr
            pool, mesh_tr = find_mesh_pool_and_transport(self)

        if getattr(self, "_stopped", False):
            return pool, mesh_tr

        if pool is not None:
            if getattr(self, "mesh_pool", None) is None:
                self.mesh_pool = pool
            if self._mesh_mgr_detach is None and self.is_esphome_enabled():
                attach = getattr(pool, "attach_esphome_manager", None)
                if callable(attach):
                    self._mesh_mgr_detach = attach(self.esphome)
            if getattr(self, "_router_ble", None) is not None:
                excl_fn = getattr(pool, "set_excluded_sources", None)
                ids_fn = getattr(self._router_ble, "proxy_ids", None)
                if callable(excl_fn) and callable(ids_fn):
                    excl_fn(ids_fn())
            add_fn = getattr(pool, "add_proxy", None)
            if callable(add_fn):
                existing_cfgs = getattr(pool, "_configs", {}) or {}
                shared_nodes = getattr(pool, "_shared_nodes", set()) or set()
                for row in proxies_cfg:
                    pkey = str(row.get("proxy_id") or row.get("name") or f"{row['host']}:{row['port']}")
                    if pkey not in shared_nodes and (
                        pkey not in existing_cfgs or (row.get("mac") and not getattr(existing_cfgs[pkey], "mac", ""))
                    ):
                        add_fn(dict(row))
            if not getattr(pool, "_running", False) and not getattr(self, "_stopped", False):
                start_fn = getattr(pool, "start", None)
                if callable(start_fn):
                    try:
                        res = start_fn()
                        if inspect.isawaitable(res):
                            await res
                    except Exception as err:
                        _LOG.debug("ESPHome Mesh pool start skipped: %s", err)
                    if getattr(self, "_stopped", False):
                        return pool, mesh_tr

        if getattr(self, "_stopped", False):
            return pool, mesh_tr

        if sync_keys and mesh_tr is not None:
            sk_fn = getattr(mesh_tr, "sync_keys", None)
            if callable(sk_fn):
                try:
                    sk_fn()
                except Exception as err:
                    _LOG.debug("ESPHome Mesh sync_keys failed: %s", err)

        if replay_bt:
            ble_src = getattr(self.stack, "ble_source", None) if self.stack is not None else None
            replay_fn = getattr(ble_src, "replay_mesh_proxies", None) if ble_src is not None else None
            if callable(replay_fn):
                replay_fn()
            if pool is not None:
                recheck = getattr(pool, "recheck_nearby_network_matches", None)
                if callable(recheck):
                    recheck()
                if getattr(pool, "_candidates", None) and not getattr(pool, "has_active_gatt", False):
                    wake = getattr(pool, "_gatt_wake", None)
                    if wake is not None:
                        wake.set()

        return pool, mesh_tr
    def _schedule_esphome_room_warmup(self, *, delay_s: float = 25.0) -> None:
        """Schedule a one-shot proximity room check after ESPHome proxies warm up BLE scan data."""
        if (
            getattr(self, "_stopped", False)
            or getattr(self, "entry", None) is None
            or not self.option("auto_assign_ble_mesh_room", True)
            or getattr(self, "_esphome_room_warmup_handle", None) is not None
        ):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        def _fire() -> None:
            self._esphome_room_warmup_handle = None
            if not getattr(self, "_stopped", False):
                self._spawn(self.async_assign_esphome_rooms())

        self._esphome_room_warmup_handle = loop.call_later(delay_s, _fire)
    async def async_stop(self) -> None:
        if getattr(self, "_stop_done", False):
            return
        running = getattr(self, "_stop_task", None)
        me = asyncio.current_task()
        if running is not None and not running.done() and running is not me:
            with contextlib.suppress(BaseException):
                await asyncio.shield(running)
            return
        lock = getattr(self, "_stop_lock", None)
        if lock is None:
            lock = self._stop_lock = asyncio.Lock()
        async with lock:
            if getattr(self, "_stop_done", False):
                return
            self._stop_task = me
            try:
                await self._async_stop_impl()
                self._stop_done = True
            finally:
                if getattr(self, "_stop_task", None) is me:
                    self._stop_task = None
