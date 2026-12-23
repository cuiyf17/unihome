from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'stack' == '__init__' else _il.import_module('.stack', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _StackSplitMixin1:
    __slots__ = ()

    def _on_hub_spec(self, did: str, spec: Any) -> None:
        """Backfill resolved MIoT URNs onto seeded ``gateway_root`` devices and populate Mesh formats."""
        urn = getattr(spec, "type", "")
        formats = _format_map_from_spec(spec)
        ranges = _range_map_from_spec(spec)
        if not urn and not formats and not ranges:
            return
        for t in self.transports:
            if t.kind is TransportKind.GATEWAY_ROOT and urn:
                bridge = getattr(t, "bridge", None)
                dev = bridge.devices.get(did) if bridge is not None else None
                if dev is not None and not dev.urn:
                    dev.urn = urn
            elif t.kind is TransportKind.ESPHOME_MESH and (formats or ranges):
                state = getattr(t, "state", None)
                mdev = state.devices.get(did) if state is not None else None
                if mdev is not None:
                    _apply_spec_to_mesh_device(
                        state,
                        mdev,
                        getattr(self.ble, "_mesh_nodes", None),
                        formats,
                        ranges,
                    )
    def _is_device_fresh_online_elsewhere(self, did: str, *, max_age_s: float = 45.0) -> bool:
        """Return True when another connected local transport confirmed *did* within *max_age_s*."""
        if not did:
            return False
        now = time.monotonic()
        for t in self.transports:
            if t.kind not in (
                TransportKind.CENTRAL_MIPS,
                TransportKind.XIAOMIHUB,
                TransportKind.GATEWAY_ROOT,
                TransportKind.MIIO_LAN,
            ):
                continue
            if not getattr(t, "connected", False):
                continue
            confirmed = getattr(t, "_confirmed_online_dids", None)
            if isinstance(confirmed, Mapping):
                ts = confirmed.get(did)
                if ts is not None and (now - float(ts)) < max_age_s:
                    return True
        return False
    def _wire_esphome_mesh_fresh_checker(self, t: Any) -> None:
        if getattr(t, "_fresh_online_checker", None) is not None:
            return
        setter = getattr(t, "set_fresh_online_checker", None)
        if callable(setter):
            setter(self._is_device_fresh_online_elsewhere)
    def _backfill_esphome_mesh_formats(self, t: Any) -> None:
        """Populate ``formats`` and ranges on ``ESPHOME_MESH`` state and BLE nodes from resolved hub specs."""
        spec_for = getattr(self.hub, "spec_for", None)
        if not callable(spec_for):
            return
        state = getattr(t, "state", None)
        devices = getattr(state, "devices", None)
        if not isinstance(devices, dict):
            return
        mnode = getattr(self.ble, "_mesh_nodes", None)
        for did, mdev in devices.items():
            spec = spec_for(did)
            if spec is None:
                continue
            formats = _format_map_from_spec(spec)
            ranges = _range_map_from_spec(spec)
            if not formats and not ranges:
                continue
            _apply_spec_to_mesh_device(state, mdev, mnode, formats, ranges)
    # -- detection --------------------------------------------------------
    async def _probe(self, host: str, port: int) -> bool:
        fn = self.providers.probe or tcp_probe
        return bool(await fn(host, port, float(self.options["probe_timeout"])))
    async def _probe_cloud_central_hubs(self, raw_devs: Iterable[Any]) -> list[ServiceRecord]:
        """Fallback when mDNS multicast is unavailable (e.g. Docker bridge / cross-VLAN):
        probe candidate Xiaomi Central Hub / Router LAN IPs from the cloud device list."""
        cands: list[tuple[str, str]] = []
        seen_ips: set[str] = set()
        for raw in raw_devs:
            d = raw if isinstance(raw, DeviceInfo) else _device_from_dict(raw) if isinstance(raw, Mapping) else None
            if d is None or not d.ip or d.ip in seen_ips:
                continue
            m = (d.model or "").lower()
            if m.startswith(("xiaomi.gateway.", "xiaomi.router.")) or m in ("lumi.gateway.mgl001", "lumi.gateway.mcn001"):
                seen_ips.add(d.ip)
                cands.append((d.ip, d.name or d.did or d.ip))
        if not cands:
            return []

        async def _check(ip: str, label: str) -> ServiceRecord | None:
            for port in (8883, 18883):
                try:
                    if await self._probe(ip, port):
                        return ServiceRecord(name=label, host=ip, port=port)
                except Exception:
                    continue
            return None

        res = await asyncio.gather(*(_check(ip, label) for ip, label in cands))
        return [r for r in res if r is not None]
    async def _detect(self, kind: TransportKind) -> tuple[bool, str, dict[str, Any], list[DeviceInfo]]:
        """Return (source_found, reason, extra transport options, devices). Read-only."""
        p, o = self.providers, self.options
        if kind is TransportKind.MIIO_LAN:
            devs: dict[str, DeviceInfo] = {}
            subs: list[DeviceInfo] = []
            if p.tokens is not None:
                fresh, subs = await _collect_miio_lan_devices(p.tokens.devices() or ())
                for d in fresh:
                    devs[d.did] = d
            for raw in o["miio_devices"]:
                d = _device_from_dict(raw)
                devs[d.did] = d
            if devs:
                extra = {"subdevices": subs} if subs else {}
                return True, f"{len(devs)} device(s) with ip and token", extra, list(devs.values())
            return False, "no device with ip and token known", {}, []
        if kind in (TransportKind.CLOUD_HTTP, TransportKind.CLOUD_MQTT):
            session = p.tokens.cloud() if p.tokens is not None else None
            if session:
                return True, "cloud login present", {"session": session}, []
            return False, "not logged in to the cloud", {}, []
        if kind is TransportKind.XIAOMIHUB:
            # Any of the hub's channels counts; the transport itself picks link first, MQTT as
            # fallback. MQTT is probed first so the common case costs a single connect.
            host = str(o["xiaomihub"].get("host") or DEFAULT_XIAOMIHUB_HOST)
            port = int(o["xiaomihub"].get("port") or DEFAULT_XIAOMIHUB_PORT)
            found_on = {"host": host, "port": port}
            if await self._probe(host, port):
                return True, f"MQTT port open on {host}:{port}", found_on, []
            topts = o["transports"].get(kind, {}).get("options", {})
            if topts.get("link", True) is not False and topts.get("link_enabled", True) is not False:
                present = p.socket_present
                for path in topts.get("link_socket_paths") or DEFAULT_LINK_SOCKETS:
                    ok = present(str(path)) if present is not None else await asyncio.to_thread(_unix_socket_present, str(path))
                    if ok:
                        return True, f"link socket {path}", found_on, []
                lport = int(topts.get("link_tcp_port") or DEFAULT_LINK_TCP_PORT)
                if await self._probe(host, lport):
                    return True, f"link port open on {host}:{lport}", found_on, []
            return False, f"nothing listening on {host}:{port}", {}, []
        if kind is TransportKind.CENTRAL_MIPS:
            st = self.status.get(kind)
            if st is not None:
                st.extra_hubs = []
            topts = o["transports"].get(kind, {}).get("options", {})
            ssh = topts.get("ssh")
            if isinstance(ssh, Mapping) and ssh.get("enabled") and ssh.get("host"):
                found_hubs: list[dict[str, Any]] = []
                if p.zeroconf is not None:
                    try:
                        found = await p.zeroconf.browse(CENTRAL_SERVICE, float(o["browse_timeout"]))
                        found_hubs = _dedup_central_hubs(
                            {"name": r.name, "host": r.host, "port": r.port} for r in found
                        )
                    except Exception:
                        found_hubs = []
                if not found_hubs:
                    found_hubs = [{"name": str(ssh["host"]), "host": str(ssh["host"]), "port": 18883}]
                return True, f"SSH fast-link configured ({ssh['host']})", {"hubs": found_hubs}, []
            found: list[Any] = []
            zc_err: Exception | None = None
            if p.zeroconf is not None:
                try:
                    found = list(await p.zeroconf.browse(CENTRAL_SERVICE, float(o["browse_timeout"])))
                except Exception as exc:
                    zc_err = exc
            if not found and p.tokens is not None:
                found = await self._probe_cloud_central_hubs(p.tokens.devices() or ())
            found = _dedup_service_records(found)
            if not found:
                if p.zeroconf is None and p.tokens is None:
                    return False, "no zeroconf browser provided", {}, []
                if zc_err is not None:
                    return False, f"zeroconf browse failed: {type(zc_err).__name__}", {}, []
                return False, "no central hub announced on the network", {}, []
            hubs = [{"name": r.name, "host": r.host, "port": r.port} for r in found]
            if p.cert is None or p.cert.central_cert() is None:
                if st is None:
                    st = self.status.setdefault(kind, TransportStatus(kind))
                st.extra_hubs = hubs
                return False, "central hub found, client certificate missing (cloud login needed)", {}, []
            return True, f"{len(hubs)} central hub(s) found", {"hubs": hubs}, []
        if kind is TransportKind.GATEWAY_ROOT:
            gws = [g for g in o["gateways"] if isinstance(g, Mapping) and g.get("host")]
            if gws:
                return True, f"{len(gws)} rooted gateway(s) configured", {"gateways": gws}, []
            return False, "no rooted gateway configured (use the root wizard)", {}, []
        if kind is TransportKind.ESPHOME_MESH:
            topts = o["transports"].get(kind, {}).get("options", {})
            proxies = [p for p in (topts.get("proxies") or ()) if isinstance(p, Mapping) and p.get("host")]
            has_cloud_keys = False
            if p.tokens is not None:
                mesh_fn = getattr(p.tokens, "ble_mesh_keys", None)
                if callable(mesh_fn):
                    with contextlib.suppress(Exception):
                        has_cloud_keys = bool(mesh_fn())
            allow_mgr = bool(topts.get("allow_shared_manager"))
            if ((proxies or allow_mgr) and has_cloud_keys) or (topts.get("net_key") and topts.get("app_key")):
                extra_mesh: dict[str, Any] = {"proxies": proxies}
                if self.ble is not None:
                    extra_mesh["adapter"] = self.ble
                msg = (
                    f"{len(proxies)} ESPHome Mesh proxy/proxies configured"
                    if proxies
                    else "ESPHome shared BLE Mesh manager enabled"
                )
                return True, msg, extra_mesh, []
            return False, "no ESPHome Mesh proxies or keys configured", {}, []
        return False, "unsupported kind", {}, []
    async def _build_transport(self, kind: TransportKind, *, only_new: bool) -> list[Any]:
        """Build every instance of ``kind`` whose source was found (one per rooted gateway)."""
        cfg = self.options["transports"].get(kind, {})
        st = self.status.get(kind) or TransportStatus(kind)
        self.status[kind] = st
        st.priority = cfg.get("priority", DEFAULT_PRIORITY[kind])
        explicit = cfg.get("enabled")
        if explicit is False:
            st.enabled, st.source, st.reason, st.error = False, "config", "switched off", ""
            return []
        if only_new and st.enabled and not st.error and kind not in (
            TransportKind.GATEWAY_ROOT,
            TransportKind.CENTRAL_MIPS,
        ):
            return []
        found, reason, extra, devices = await self._detect(kind)
        if explicit is None and not found:
            st.enabled, st.source, st.reason, st.error = False, "none", reason, ""
            return []
        base = {**cfg.get("options", {}), **extra}
        if kind is TransportKind.GATEWAY_ROOT and base.get("gateways"):
            shared = {k: v for k, v in base.items() if k != "gateways"}
            # Expose each gateway both as flat keys and under ``gateways: [gw]`` for factory compatibility.
            instances = [{**shared, **dict(gw), "gateways": [dict(gw)]} for gw in base["gateways"]]
        elif kind is TransportKind.CENTRAL_MIPS and base.get("hubs") and not base.get("host") and not base.get("ssh"):
            deduped = _dedup_central_hubs(base["hubs"])
            if len(deduped) > 1:
                # Build one central-hub transport per hub so multi-hub devices fail over per request.
                shared = {k: v for k, v in base.items() if k != "hubs"}
                instances = [{**shared, "hubs": [dict(h)], "host": h.get("host"), "port": h.get("port")}
                             for h in deduped]
            else:
                instances = [{**base, "hubs": deduped}] if deduped else [base]
        else:
            instances = [base]
        factory = self.parts.factories.get(kind, default_factory)
        seen = self._built_keys.setdefault(kind, set())
        if only_new and seen:
            instances = [t for t in instances if _instance_key(kind, t) not in seen]
            if not instances:
                return []
        built: list[Any] = []
        errors: list[str] = []
        unavailable: FactoryUnavailable | None = None
        for topts in instances:
            key = _instance_key(kind, topts)
            if kind is TransportKind.ESPHOME_MESH and self.ble is not None:
                topts = {**topts, "adapter": self.ble}
            providers = self._central_providers(topts) if kind is TransportKind.CENTRAL_MIPS else self.providers
            prio = topts.pop("priority", None) if kind is TransportKind.GATEWAY_ROOT else None
            ctx = BuildContext(kind, self.bus, topts, providers, devices)
            try:
                transport = await _maybe_await(factory(ctx))
            except FactoryUnavailable as exc:
                unavailable = exc
                continue
            except Exception as exc:   # one broken transport must not stop the others
                _LOG.warning("transport %s could not be built: %s", kind.value, type(exc).__name__)
                errors.append(f"{type(exc).__name__}: {exc}")
                continue
            seen.add(key)
            if isinstance(prio, int) and not isinstance(prio, bool):
                self.instance_priority[id(transport)] = prio
            built.append(transport)
        if only_new and not built and seen:
            if errors:
                st.error = "; ".join(errors)
            return []
        if built:
            st.enabled, st.source, st.reason = True, ("config" if explicit else "auto"), reason
            st.error = "; ".join(errors)
        elif errors:
            st.enabled, st.source, st.reason, st.error = False, "none", reason, "; ".join(errors)
        elif isinstance(unavailable, SourceUnavailable):
            st.enabled, st.source, st.reason, st.error = False, "none", str(unavailable), ""
        else:
            st.enabled, st.source, st.reason = False, "none", "transport module not installed"
            st.error = str(unavailable or "")
        return built
    def _central_providers(self, topts: Mapping[str, Any]) -> Providers:
        """Providers whose ``cert`` adds the hub CA: options, stored pin, or TOFU pin."""
        try:
            from unihome.account_providers import PinningCertProvider
        except ImportError:
            return self.providers
        central = self.options["central"]
        pins = central.setdefault("pins", {})
        ca = topts.get("ca_pem") or central.get("ca_pem") or None
        user_persist = self.providers.persist

        def persist(key: str, value: Any) -> Any:
            if isinstance(value, Mapping):
                if central.get("pins") is not value:
                    pins.clear()
                    pins.update(value)
                central["pins"] = pins
            return user_persist(key, dict(pins)) if user_persist is not None else None

        hubs = topts.get("hubs") or (
            [{"name": topts.get("name"), "host": topts["host"], "port": topts.get("port")}]
            if topts.get("host")
            else []
        )
        cert = PinningCertProvider(self.providers.cert, hubs=hubs,
            ca_pem=ca, pins=pins, persist=persist, fetch=self.providers.tls_fetch,
            root_paths=central.get("root_ca_paths") or getattr(self.providers, "root_ca_paths", ()) or ())
        return dataclasses.replace(self.providers, cert=cert)
    async def apply_account(self, snapshot: Any, session: Mapping[str, Any] | None = None) -> list[TransportKind]:
        """A cloud account sync finished: refresh tokens / cert / BLE keys and add new transports."""
        async with self._lock:
            upd = getattr(self.providers.tokens, "update", None)
            if callable(upd):
                upd(snapshot, session)
            eff_session = (
                session
                if isinstance(session, Mapping)
                else (
                    self.providers.tokens.cloud()
                    if self.providers.tokens is not None and callable(getattr(self.providers.tokens, "cloud", None))
                    else None
                )
            )
            new_oauth = eff_session.get("oauth") if isinstance(eff_session, Mapping) else None
            for t in self.transports:
                if t.kind is TransportKind.CLOUD_MQTT and callable(getattr(t, "update_oauth", None)):
                    await t.update_oauth(new_oauth)
                    if new_oauth is not None and self.started and getattr(t, "_stopped", False):
                        await t.start()
            if self.started:
                self._seed_devices()
            # running miio LAN transports learn new tokens / ips in place
            tokens = self.providers.tokens
            if tokens is not None:
                miio_transports = [
                    t for t in self.transports
                    if t.kind is TransportKind.MIIO_LAN and callable(getattr(t, "add_device", None))
                ]
                if miio_transports:
                    fresh, subs = await _collect_miio_lan_devices(tokens.devices() or ())
                    for t in miio_transports:
                        add = t.add_device
                        for d in fresh:
                            add(d)
                        add_sub = getattr(t, "add_subdevice", None)
                        if callable(add_sub):
                            for s in subs:
                                add_sub(s)
                for t in self.transports:
                    if t.kind is TransportKind.GATEWAY_ROOT:
                        add_many = getattr(t, "add_devices", None)
                        cfg = getattr(t, "config", None)
                        if callable(add_many) and cfg is not None:
                            from unihome.transports.gateway_root import _resolve_gateway_seed

                            gw_did, seeded = _resolve_gateway_seed(
                                {"host": getattr(cfg, "host", ""), "gateway_did": getattr(cfg, "gateway_did", "")},
                                self.providers,
                            )
                            if seeded or gw_did:
                                add_many(seeded, gateway_did=gw_did)
            if self.ble is not None and hasattr(self.ble, "forget_cache"):
                self.ble.forget_cache()
            for t in self.transports:
                if t.kind is TransportKind.ESPHOME_MESH:
                    sync_fn = getattr(t, "sync_keys", None)
                    if callable(sync_fn):
                        with contextlib.suppress(Exception):
                            sync_fn()
                    self._backfill_esphome_mesh_formats(t)
            return await self._rescan_locked()
    async def _preload_modules(self, kinds: Iterable[TransportKind] = (), *, extra: Iterable[str] = ()) -> None:
        needed: list[str] = []
        seen: set[str] = set()
        for kind in kinds:
            if kind in self.parts.factories:
                continue
            if (self.options.get("transports") or {}).get(kind, {}).get("enabled") is False:
                continue
            mod = TRANSPORT_MODULES.get(kind)
            if mod and mod not in sys.modules and mod not in seen:
                seen.add(mod)
                needed.append(mod)
        for mod in extra:
            if mod and mod not in sys.modules and mod not in seen:
                seen.add(mod)
                needed.append(mod)
        if needed:
            await asyncio.to_thread(_preload_modules_sync, needed)
    async def _build_all(self, *, only_new: bool) -> list[Any]:
        kinds = [kind for kind in TransportKind if kind is not TransportKind.BLE]
        await self._preload_modules(kinds)
        batches = await asyncio.gather(*(self._build_transport(kind, only_new=only_new) for kind in kinds))
        return [tr for batch in batches for tr in batch]
    # -- lifecycle --------------------------------------------------------
    async def start(self) -> None:
        async with self._lock:
            if self.started:
                return
            self.started = True
            try:
                if self.hub is not None:
                    await _maybe_await(self.hub.start())     # subscribe before transports publish devices
                    on_spec = getattr(self.hub, "on_spec", None)
                    if callable(on_spec) and self._spec_unsub is None:
                        self._spec_unsub = on_spec(self._on_hub_spec)
                    self._seed_devices()
                if self.router is not None:
                    await _maybe_await(self.router.start())
                for t in self.transports:
                    if t.kind is TransportKind.ESPHOME_MESH:
                        self._wire_esphome_mesh_fresh_checker(t)
                        self._backfill_esphome_mesh_formats(t)
                if self.ble_source is not None:
                    try:
                        await _maybe_await(self.ble_source.start())
                    except Exception as exc:
                        self.warnings.append(f"local BLE radio not started: {type(exc).__name__}")
                        _LOG.info("local BLE radio not started: %s", type(exc).__name__)
                        self.ble_source = None
                if self.mesh_pool is not None:
                    recheck = getattr(self.mesh_pool, "recheck_nearby_network_matches", None)
                    if callable(recheck):
                        recheck()
                    if getattr(self.mesh_pool, "_candidates", None) and not getattr(
                        self.mesh_pool, "has_active_gatt", False
                    ):
                        wake = getattr(self.mesh_pool, "_gatt_wake", None)
                        if wake is not None:
                            wake.set()
            except BaseException:
                await self._stop_locked()
                raise
    def _seed_devices(self) -> None:
        """Known devices (name, room, parent) from the token provider, before any transport speaks.

        Merged with no source, so every transport report outranks it. Tokens stay in DeviceInfo
        only (never logged)."""
        merge = getattr(self.hub, "merge_devices", None)
        if self.providers.tokens is None or not callable(merge):
            return
        try:
            devices = list(self.providers.tokens.devices() or ())
        except Exception as exc:
            self.warnings.append(f"token provider failed: {type(exc).__name__}")
            return
        if devices:
            merge(None, devices)
    async def _stop_locked(self) -> None:
        if not self.started:
            return
        self.started = False
        if self._spec_unsub is not None:
            with contextlib.suppress(Exception):
                self._spec_unsub()
            self._spec_unsub = None
        for name, obj in (("ble_source", self.ble_source), ("router", self.router), ("hub", self.hub)):
            if obj is None:
                continue
            try:
                await _maybe_await(obj.stop())
            except Exception:
                _LOG.exception("stopping %s failed", name)
    async def stop(self) -> None:
        async with self._lock:
            await self._stop_locked()
    async def rescan(self) -> list[TransportKind]:
        """Re-run detection (e.g. after a cloud login) and add newly available transports.

        Already running transports are left alone; switching one off needs a rebuild of the stack.
        """
        async with self._lock:
            return await self._rescan_locked()
    async def _rescan_locked(self) -> list[TransportKind]:
        added: list[TransportKind] = []
        new = await self._build_all(only_new=True)
        for t in new:
            self.transports.append(t)
            if t.kind is TransportKind.ESPHOME_MESH:
                self._wire_esphome_mesh_fresh_checker(t)
                if self.mesh_pool is None:
                    self.mesh_pool = getattr(t, "pool", None)
                if self.ble is None:
                    self.ble = getattr(t, "adapter", None)
                elif getattr(t, "adapter", None) is not self.ble:
                    if callable(getattr(t, "set_adapter", None)):
                        t.set_adapter(self.ble)
                    elif hasattr(t, "pool"):
                        t.adapter = self.ble
                        t.pool.adapter = self.ble
            if self.router is not None:
                prio = self.instance_priority.get(id(t))
                if prio is None:
                    self.router.add_transport(t)
                else:
                    self.router.add_transport(t, priority=prio)
                if self.started:
                    try:
                        await t.start()
                    except Exception as exc:   # keep it, like router.start does
                        _LOG.warning("transport %s failed to start: %s", t.kind.value,
                                     type(exc).__name__)
                        self.warnings.append(f"{t.kind.value} failed to start: {type(exc).__name__}")
            if t.kind is TransportKind.ESPHOME_MESH and self.started:
                sync_adapter_fn = getattr(t, "_sync_mesh_to_adapter", None)
                if callable(sync_adapter_fn):
                    sync_adapter_fn()
                self._backfill_esphome_mesh_formats(t)
            added.append(t.kind)
        if self.ble is not None and hasattr(self.ble, "forget_cache"):
            self.ble.forget_cache()
        if TransportKind.ESPHOME_MESH in added:
            replay_fn = getattr(self.ble_source, "replay_mesh_proxies", None) if self.ble_source is not None else None
            if callable(replay_fn):
                replay_fn()
            if self.mesh_pool is not None:
                recheck = getattr(self.mesh_pool, "recheck_nearby_network_matches", None)
                if callable(recheck):
                    recheck()
                if getattr(self.mesh_pool, "_candidates", None) and not getattr(
                    self.mesh_pool, "has_active_gatt", False
                ):
                    wake = getattr(self.mesh_pool, "_gatt_wake", None)
                    if wake is not None:
                        wake.set()
        _link_gateway_peers(self.transports)
        return added
    # -- introspection ----------------------------------------------------
    def status_rows(self) -> list[dict[str, Any]]:
        return [self.status[k].as_dict() for k in TransportKind if k in self.status]
    def snapshot(self) -> dict[str, Any]:
        """JSON-able state for status panels: per-transport decision, health, router latency."""
        health: dict[str, dict[str, Any]] = {}
        instances: dict[str, list[dict[str, Any]]] = {}
        for t in self.transports:
            h = getattr(t, "health", None)
            if h is not None:
                item = {
                    "connected": h.connected,
                    "rtt_ms_ewma": h.rtt_ms_ewma,
                    "errors": h.errors,
                    "last_error": h.last_error,
                    "last_error_type": getattr(h, "last_error_type", ""),
                }
                kv = t.kind.value
                instances.setdefault(kv, []).append(item)
                prev = health.get(kv)
                if prev is None:
                    health[kv] = dict(item)
                else:
                    prev["connected"] = prev["connected"] or item["connected"]
                    rtts = [r for r in (prev["rtt_ms_ewma"], item["rtt_ms_ewma"]) if r is not None]
                    prev["rtt_ms_ewma"] = min(rtts) if rtts else None
                    prev["errors"] += item["errors"]
                    if not prev["last_error"] and item["last_error"]:
                        prev["last_error"] = item["last_error"]
                        prev["last_error_type"] = item["last_error_type"]
        rows = []
        for row in self.status_rows():
            k = row["kind"]
            merged_row = {**row, **health.get(k, {})}
            if len(instances.get(k, ())) > 1:
                merged_row["instances"] = instances[k]
            rows.append(merged_row)
        snap: dict[str, Any] = {"transports": rows, "warnings": list(self.warnings), "started": self.started,
                                "platforms": [dict(p) for p in self.platforms]}
        fn = getattr(self.router, "snapshot", None)
        if callable(fn):
            with contextlib.suppress(Exception):
                snap["router"] = fn()
        if self.ble is not None and hasattr(self.ble, "stats"):
            snap["ble"] = dict(self.ble.stats)
        return snap
