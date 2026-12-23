# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'manager' == '__init__' else _il.import_module('.manager', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EspHomeManagerSplitMixin1:
    __slots__ = ()

    @property
    def idle_ttl_s(self) -> float:
        return self._idle_ttl_s
    @property
    def persistent(self) -> bool:
        return self._persistent

    @persistent.setter
    def persistent(self, value: bool) -> None:
        self._persistent = bool(value)
    def set_zeroconf_instance(self, instance: Any) -> None:
        self._zeroconf_instance = instance
    def _subscribe_missing_ble_proxies(self) -> None:
        for node_id, rt in self._nodes.items():
            if rt.connected and rt.client is not None and rt.ble_unsub is None:
                self._subscribe_ble_proxy(node_id, rt, rt.client)
    def set_ble_adv_callback(self, cb: Callable[[Any], Any] | None) -> None:
        """Set optional callback receiving parsed BLE ``Advertisement`` frames from proxies."""
        self._ble_adv_callback = cb
        if cb is not None:
            self._subscribe_missing_ble_proxies()
    def set_tracked_addrs(
        self,
        tracked_addrs: set[int] | frozenset[int] | Callable[[], set[int] | frozenset[int]] | None,
    ) -> None:
        """Set optional tracked BLE address integer set for zero-copy advertisement pre-filtering."""
        self._tracked_addrs = tracked_addrs
        for rt in self._nodes.values():
            fn = getattr(rt.client, "set_tracked_addrs", None)
            if callable(fn):
                fn(tracked_addrs)
    def add_ble_adv_listener(self, cb: Callable[[Any], Any]) -> Callable[[], None]:
        """Register an additional listener receiving parsed BLE ``Advertisement`` frames."""
        self._ble_adv_listeners.add(cb)
        self._ble_adv_listeners_snap = tuple(self._ble_adv_listeners)
        self._subscribe_missing_ble_proxies()

        def _unsub() -> None:
            self._ble_adv_listeners.discard(cb)
            self._ble_adv_listeners_snap = tuple(self._ble_adv_listeners)

        return _unsub
    def add_state_listener(self, cb: Callable[[str, int, Any], Any]) -> Callable[[], None]:
        """Register callback(node_id, key, raw_state) invoked on incoming ESPHome frames."""
        self._state_listeners.add(cb)
        self._state_listeners_snap = tuple(self._state_listeners)

        def _unsub() -> None:
            self._state_listeners.discard(cb)
            self._state_listeners_snap = tuple(self._state_listeners)

        return _unsub
    def add_node_listener(self, cb: Callable[[str, bool], Any]) -> Callable[[], None]:
        """Register callback(node_id, connected) invoked when a node connects or disconnects."""
        self._node_listeners.add(cb)
        self._node_listeners_snap = tuple(self._node_listeners)

        def _unsub() -> None:
            self._node_listeners.discard(cb)
            self._node_listeners_snap = tuple(self._node_listeners)

        return _unsub
    def _spawn_bg(self, coro: Any, *, label: str = "esphome_bg") -> None:
        spawn_bg_task(self._bg_tasks, coro, log=_LOG, label=label)
    @staticmethod
    def _clear_unsubs(rt: _NodeRuntime) -> None:
        for unsub in rt.unsubs:
            with contextlib.suppress(Exception):
                unsub()
        rt.unsubs.clear()
        ble_unsub, rt.ble_unsub = rt.ble_unsub, None
        if callable(ble_unsub):
            with contextlib.suppress(Exception):
                ble_unsub()
        ble_conn_unsub, rt.ble_conn_unsub = rt.ble_conn_unsub, None
        if callable(ble_conn_unsub):
            with contextlib.suppress(Exception):
                ble_conn_unsub()
    def _emit_state(self, node_id: str, key: int, state: Any) -> None:
        for cb in self._state_listeners_snap:
            try:
                res = cb(node_id, key, state)
                if asyncio.iscoroutine(res):
                    self._spawn_bg(res, label=f"esphome state listener {node_id}/{key}")
            except Exception as err:
                _LOG.debug("esphome state listener error for %s/%s: %s", node_id, key, err)
    def _emit_node(self, node_id: str, connected: bool) -> None:
        for cb in self._node_listeners_snap:
            try:
                res = cb(node_id, connected)
                if asyncio.iscoroutine(res):
                    self._spawn_bg(res, label=f"esphome node listener {node_id}")
            except Exception as err:
                _LOG.debug("esphome node listener error for %s: %s", node_id, err)
    def set_specs(self, specs: list[EspHomeNodeSpec]) -> None:
        """Replace known specs while keeping any still-valid live connections."""
        seen: set[str] = set()
        to_start: list[tuple[str, _NodeRuntime]] = []
        persistent_active = self._persistent and self._persistent_started
        for spec in specs:
            seen.add(spec.node_id)
            cur = self._nodes.get(spec.node_id)
            can_start = persistent_active and not spec.official_active and not is_fake_ip(spec.host)
            if cur is None:
                cur = _NodeRuntime(spec=spec)
                self._nodes[spec.node_id] = cur
                if can_start:
                    to_start.append((spec.node_id, cur))
            else:
                endpoint_changed = (
                    cur.spec.host != spec.host
                    or cur.spec.port != spec.port
                    or cur.spec.noise_psk != spec.noise_psk
                )
                cur.spec = spec
                if can_start and (endpoint_changed or cur.reconnect_logic is None):
                    if endpoint_changed and cur.reconnect_logic is not None:
                        old_rl = cur.reconnect_logic
                        cur.reconnect_logic = None
                        cur.conn_gen += 1
                        cur.connected = False
                        cur.connected_event.clear()
                        cur.client = None
                        self._clear_unsubs(cur)
                        self._spawn_bg(old_rl.stop(), label=f"esphome stop {spec.node_id}")
                    to_start.append((spec.node_id, cur))
        for nid in [k for k in self._nodes if k not in seen]:
            cur = self._nodes.pop(nid, None)
            if cur is None:
                continue
            self._clear_unsubs(cur)
            rl = cur.reconnect_logic
            cur.reconnect_logic = None
            cur.conn_gen += 1
            client = cur.client
            cur.client = None
            cur.connected = False
            cur.connected_event.clear()
            if rl is not None:
                self._spawn_bg(rl.stop(), label=f"esphome stop {nid}")
            elif client is not None:
                self._spawn_bg(client.disconnect(), label=f"esphome disconnect {nid}")
        for nid, rt_item in to_start:
            self._spawn_bg(self._start_node_persistent(nid, rt_item), label=f"esphome start {nid}")
    def node_ids(self) -> list[str]:
        return list(self._nodes)
    def raw_infos(self, node_id: str) -> dict[int, Any]:
        rt = self._nodes.get(node_id)
        return dict(rt.raw_infos) if rt is not None else {}
    def raw_states(self, node_id: str) -> dict[int, Any]:
        rt = self._nodes.get(node_id)
        return dict(rt.raw_states) if rt is not None else {}
    def device_info(self, node_id: str) -> dict[str, Any]:
        rt = self._nodes.get(node_id)
        return dict(rt.device_info) if rt is not None else {}
    def get_spec(self, node_id: str) -> EspHomeNodeSpec | None:
        rt = self._nodes.get(node_id)
        return rt.spec if rt is not None else None
    @staticmethod
    def _client_is_alive(rt: _NodeRuntime) -> bool:
        return (
            rt.connected
            and rt.client is not None
            and bool(getattr(rt.client, "connected", True))
            and getattr(rt.client, "_connection", True) is not None
        )
    def get_client(self, node_id: str) -> Any | None:
        """Return the active connected client for *node_id*, or None if disconnected."""
        rt = self._nodes.get(node_id)
        if rt is None or not self._client_is_alive(rt):
            return None
        return rt.client
    def is_connected(self, node_id: str) -> bool:
        """Return True when *node_id* is connected in O(1) without allocating snapshots."""
        return self.get_client(node_id) is not None
    def node_state(self, node_id: str, key: int | None = None, default: Any = None) -> Any:
        """Return cached state for *key* (or read-only state view) in O(1) without copying."""
        rt = self._nodes.get(node_id)
        if rt is None:
            return default if key is not None else MappingProxyType({})
        if key is None:
            return MappingProxyType(rt.states)
        return rt.get_state(key, default)
    def list_services(self, node_id: str) -> dict[str, Any]:
        """Return discovered ESPHome user services keyed by service name."""
        rt = self._nodes.get(node_id)
        return dict(rt.services) if rt is not None else {}
    def has_service(self, node_id: str, service_name: str) -> bool:
        """Return True when *service_name* is registered on *node_id* in O(1) without copying."""
        rt = self._nodes.get(node_id)
        return bool(rt is not None and service_name in rt.services)
    def ble_feature_flags(self, node_id: str) -> int:
        """Return Bluetooth proxy feature flags for *node_id* in O(1) without allocating."""
        rt = self._nodes.get(node_id)
        if rt is None:
            return 0
        return int(rt.device_info.get("bluetooth_proxy_feature_flags") or 0)
    def ble_connections_free(self, node_id: str) -> int:
        """Return available BLE proxy connection slots for *node_id* in O(1) without allocating."""
        rt = self._nodes.get(node_id)
        if rt is None:
            return 0
        if rt.ble_slots_free > 0 or rt.ble_slots_limit > 0:
            return max(0, rt.ble_slots_free)
        client = rt.client if rt.connected else None
        if client is not None and hasattr(client, "connections_free"):
            with contextlib.suppress(TypeError, ValueError):
                return max(0, int(client.connections_free or 0))
        flags = int(rt.device_info.get("bluetooth_proxy_feature_flags") or 0)
        return 1 if (flags & 0x02) and rt.ble_slots_limit == 0 else 0
    def node_health(self, node_id: str) -> dict[str, Any]:
        """Return Bluetooth proxy and connection health telemetry for *node_id*."""
        rt = self._nodes.get(node_id)
        if rt is None:
            return {}
        return {
            "node_id": node_id,
            "connected": self._client_is_alive(rt),
            "bluetooth_proxy_feature_flags": int(
                rt.device_info.get("bluetooth_proxy_feature_flags") or 0
            ),
            "ble_slots_free": rt.ble_slots_free,
            "ble_slots_limit": rt.ble_slots_limit,
            "adv_rx_per_s": round(rt.adv_rx_per_s, 2),
            "supports_mesh_service": rt.supports_mesh_service,
            "last_error": rt.last_error,
        }
    def _resolve_client(self, spec: EspHomeNodeSpec) -> Any:
        if self._client_factory is not None:
            return self._client_factory(spec)
        from .native_client import EspHomeNativeClient

        return EspHomeNativeClient(
            host=spec.host,
            port=spec.port,
            password=spec.password or None,
            noise_psk=spec.noise_psk,
            name=spec.node_id or spec.name,
            tracked_addrs=self._tracked_addrs,
        )
    async def _populate_runtime(self, node_id: str, rt: _NodeRuntime, client: Any) -> None:
        """Fetch device_info + entity list and subscribe to state updates."""
        if callable(getattr(client, "device_info", None)):
            try:
                dinfo = await asyncio.wait_for(client.device_info(), timeout=CONNECT_TIMEOUT_S)
                if dinfo is not None:
                    rt.device_info = {
                        "name": str(getattr(dinfo, "name", "") or ""),
                        "friendly_name": str(getattr(dinfo, "friendly_name", "") or ""),
                        "mac_address": str(getattr(dinfo, "mac_address", "") or ""),
                        "bluetooth_mac_address": str(getattr(dinfo, "bluetooth_mac_address", "") or ""),
                        "esphome_version": str(getattr(dinfo, "esphome_version", "") or ""),
                        "compilation_time": str(getattr(dinfo, "compilation_time", "") or ""),
                        "model": str(getattr(dinfo, "model", "") or ""),
                        "manufacturer": str(getattr(dinfo, "manufacturer", "") or ""),
                        "project_name": str(getattr(dinfo, "project_name", "") or ""),
                        "project_version": str(getattr(dinfo, "project_version", "") or ""),
                        "suggested_area": str(getattr(dinfo, "suggested_area", "") or ""),
                        "bluetooth_proxy_feature_flags": int(
                            getattr(dinfo, "bluetooth_proxy_feature_flags", 0) or 0
                        ),
                    }
                    if not rt.spec.mac and rt.device_info["mac_address"]:
                        rt.spec.mac = rt.device_info["mac_address"].upper()
            except Exception as err:
                _LOG.debug("device_info failed for %s: %s", node_id, err)

        infos, services = await asyncio.wait_for(
            client.list_entities_services(),
            timeout=CONNECT_TIMEOUT_S,
        )
        rt.client = client
        rt.connected = True
        rt.last_error = ""
        rt.last_active = time.monotonic()
        rt.adv_rx_window_start = rt.last_active
        rt.adv_rx_count = 0
        rt.adv_rx_per_s = 0.0
        rt.connected_event.set()
        rt._entities_override = None
        rt._states_override = None
        rt.raw_infos.clear()
        rt.services.clear()
        for svc in services or ():
            sname = str(getattr(svc, "name", "") or "")
            if sname:
                rt.services[sname] = svc
        client_svcs = getattr(client, "services", None)
        if isinstance(client_svcs, dict):
            for sname, svc in client_svcs.items():
                if sname:
                    rt.services.setdefault(sname if type(sname) is str else str(sname), svc)
        rt.supports_mesh_service = "send_mesh_pdu" in rt.services

        rt._by_name.clear()
        for info in infos:
            key = getattr(info, "key", None)
            if key is None:
                continue
            ikey = int(key)
            name = str(getattr(info, "name", "") or "")
            rt.raw_infos[ikey] = info
            rt._by_name[name] = ikey
        rt._by_name_keys = set(rt.raw_infos)

        def _on_state(state: Any) -> None:
            key = getattr(state, "key", None)
            if key is not None:
                ikey = int(key)
                rt.raw_states[ikey] = state
                if rt._states_override is not None:
                    rt._states_override[ikey] = _raw_state_scalar(state)
                rt.last_active = time.monotonic()
                self._emit_state(node_id, ikey, state)

        self._clear_unsubs(rt)
        try:
            unsub = client.subscribe_states(_on_state)
            if callable(unsub):
                rt.unsubs.append(unsub)
        except Exception as err:
            _LOG.debug("subscribe_states failed for %s: %s", node_id, err)

        self._subscribe_ble_slots(node_id, rt, client)
        self._subscribe_ble_proxy(node_id, rt, client)
    def _subscribe_ble_slots(self, node_id: str, rt: _NodeRuntime, client: Any) -> None:
        proxy_flags = int(rt.device_info.get("bluetooth_proxy_feature_flags") or 0)
        if proxy_flags <= 0 or rt.ble_conn_unsub is not None:
            return
        if hasattr(client, "connections_free"):
            with contextlib.suppress(TypeError, ValueError):
                rt.ble_slots_free = max(0, int(client.connections_free or 0))
        if hasattr(client, "connections_limit"):
            with contextlib.suppress(TypeError, ValueError):
                rt.ble_slots_limit = max(0, int(client.connections_limit or 0))
        sub_free = getattr(client, "subscribe_bluetooth_connections_free", None)
        if not callable(sub_free):
            return

        def _on_free(*args: Any) -> None:
            try:
                if len(args) >= 2:
                    free, limit = int(args[0]), int(args[1])
                elif len(args) == 1:
                    obj = args[0]
                    free = int(getattr(obj, "free", getattr(obj, "connections_free", 0)) or 0)
                    limit = int(getattr(obj, "limit", getattr(obj, "connections_limit", 0)) or 0)
                else:
                    return
                rt.ble_slots_free = max(0, free)
                rt.ble_slots_limit = max(0, limit)
            except (TypeError, ValueError):
                return

        try:
            unsub = sub_free(_on_free)
            if callable(unsub):
                rt.ble_conn_unsub = unsub
        except Exception as err:
            _LOG.debug("subscribe_bluetooth_connections_free failed for %s: %s", node_id, err)
    def _subscribe_ble_proxy(self, node_id: str, rt: _NodeRuntime, client: Any) -> None:
        if rt.spec.official_active:
            return
        if (self._ble_adv_callback is None and not self._ble_adv_listeners_snap) or rt.ble_unsub is not None:
            return
        proxy_flags = int(rt.device_info.get("bluetooth_proxy_feature_flags") or 0)
        if proxy_flags <= 0:
            return

        def _emit_ble_adv(adv: Advertisement) -> None:
            cb_ble = self._ble_adv_callback
            if cb_ble is not None:
                cb_ble(adv)
            for listener in self._ble_adv_listeners_snap:
                try:
                    listener(adv)
                except Exception as err:
                    _LOG.debug("ble adv listener error for %s: %s", node_id, err)

        def _on_ble_raw(resp: Any) -> None:
            if self._ble_adv_callback is None and not self._ble_adv_listeners_snap:
                return
            now = time.monotonic()
            t_raw = self._tracked_addrs
            tracked = t_raw() if callable(t_raw) else t_raw
            raw_advs = getattr(resp, "advertisements", None)
            advs = raw_advs if raw_advs is not None else (resp if isinstance(resp, (list, tuple)) else (resp,))
            for item in advs:
                if isinstance(item, Advertisement):
                    if item.source_node != node_id:
                        item.source_node = node_id
                    if not item.rx_mono:
                        item.rx_mono = now
                    rt.adv_rx_count += 1
                    elapsed = now - rt.adv_rx_window_start
                    if elapsed < 0.001:
                        elapsed = 0.001
                    rt.adv_rx_per_s = rt.adv_rx_count / elapsed
                    if elapsed >= 5.0:
                        rt.adv_rx_window_start = now
                        rt.adv_rx_count = 0
                    _emit_ble_adv(item)
                    continue
                addr = getattr(item, "address", None)
                if addr is None:
                    continue
                raw_data = getattr(item, "data", None)
                try:
                    addr_int = addr if type(addr) is int else None
                    rssi = _fast_int(getattr(item, "rssi", -75), -75)
                    atype = _fast_int(getattr(item, "address_type", 0), 0)
                    if raw_data is not None:
                        raw_bytes = raw_data if type(raw_data) is bytes else bytes(raw_data)
                        is_tracked = tracked is not None and addr_int is not None and addr_int in tracked
                        if tracked is not None and not is_tracked:
                            adv = parse_relevant_ad_structures(
                                addr_int if addr_int is not None else str(addr),
                                rssi,
                                raw_bytes,
                                address_type=atype,
                                source_node=node_id,
                                rx_mono=now,
                            )
                            if adv is None:
                                continue
                        else:
                            mac = addr if isinstance(addr, str) else mac_from_int(int(addr))
                            adv = parse_ad_structures(
                                mac,
                                rssi,
                                raw_bytes,
                                address_type=atype,
                                source_node=node_id,
                                rx_mono=now,
                            )
                    else:
                        mac = addr if isinstance(addr, str) else mac_from_int(int(addr))
                        raw_sdata = getattr(item, "service_data", None) or {}
                        sdata: dict[int, bytes] = {}
                        for k, v in raw_sdata.items():
                            if isinstance(k, int) and not isinstance(k, bool):
                                sdata[k] = v if type(v) is bytes else bytes(v)
                            elif isinstance(k, str):
                                u16 = _uuid_to_u16(k)
                                if u16 is not None:
                                    sdata[u16] = v if type(v) is bytes else bytes(v)
                        name = str(getattr(item, "name", "") or "")
                        adv = Advertisement(
                            mac=mac.upper(),
                            rssi=rssi,
                            address_type=atype,
                            name=name,
                            service_data=sdata,
                            source_node=node_id,
                            rx_mono=now,
                        )
                    rt.adv_rx_count += 1
                    elapsed = now - rt.adv_rx_window_start
                    if elapsed < 0.001:
                        elapsed = 0.001
                    rt.adv_rx_per_s = rt.adv_rx_count / elapsed
                    if elapsed >= 5.0:
                        rt.adv_rx_window_start = now
                        rt.adv_rx_count = 0
                    _emit_ble_adv(adv)
                except Exception:
                    continue

        sub_raw = getattr(client, "subscribe_bluetooth_le_raw_advertisements", None)
        if callable(sub_raw):
            try:
                unsub_ble = sub_raw(_on_ble_raw)
                if callable(unsub_ble):
                    rt.ble_unsub = unsub_ble
                    return
            except Exception as err:
                _LOG.debug("subscribe_bluetooth_le_raw_advertisements failed for %s: %s", node_id, err)
        sub_legacy = getattr(client, "subscribe_bluetooth_le_advertisements", None)
        if callable(sub_legacy):
            try:
                unsub_ble = sub_legacy(_on_ble_raw)
                if callable(unsub_ble):
                    rt.ble_unsub = unsub_ble
            except Exception as err:
                _LOG.debug("subscribe_bluetooth_le_advertisements failed for %s: %s", node_id, err)
    @staticmethod
    def _resolve_reconnect_logic_cls() -> Any:
        return None
    async def _start_node_persistent(
        self,
        node_id: str,
        rt: _NodeRuntime,
        *,
        reconnect_cls: Any = _UNSET,
    ) -> bool:
        if rt.spec.official_active or rt.reconnect_logic is not None:
            return False
        if is_fake_ip(rt.spec.host):
            rt.last_error = f"fake_ip_rejected:{rt.spec.host}"
            return False
        rl_cls = self._resolve_reconnect_logic_cls() if reconnect_cls is _UNSET else reconnect_cls
        client = self._resolve_client(rt.spec)

        rl_holder: list[Any] = [None]

        async def _on_connect(_nid: str = node_id, _rt: _NodeRuntime = rt, _cli: Any = client) -> None:
            async with _rt.lock:
                if rl_holder[0] is not _rt.reconnect_logic:
                    return
                _rt.conn_gen += 1
                try:
                    await self._populate_runtime(_nid, _rt, _cli)
                except Exception as err:
                    _rt.last_error = str(err)
                    _rt.connected = False
                    _rt.connected_event.clear()
                    _LOG.debug("esphome %s populate failed on connect (%s): %s", _nid, type(err).__name__, err)
                    self._emit_node(_nid, False)
                    with contextlib.suppress(Exception):
                        await _cli.disconnect()
                    return
            self._emit_node(_nid, True)

        async def _on_disconnect(_expected: bool, _nid: str = node_id, _rt: _NodeRuntime = rt) -> None:
            if rl_holder[0] is not _rt.reconnect_logic:
                return
            self._clear_unsubs(_rt)
            _rt.conn_gen += 1
            _rt.connected = False
            _rt.connected_event.clear()
            self._emit_node(_nid, False)

        async def _on_connect_error(err: Exception, _nid: str = node_id, _rt: _NodeRuntime = rt) -> None:
            if rl_holder[0] is not _rt.reconnect_logic:
                return
            self._clear_unsubs(_rt)
            _rt.conn_gen += 1
            _rt.last_error = str(err)
            _rt.connected = False
            _rt.connected_event.clear()
            self._emit_node(_nid, False)

        if rl_cls is not None and hasattr(client, "zeroconf_manager"):
            rl = rl_cls(
                client=client,
                on_connect=_on_connect,
                on_disconnect=_on_disconnect,
                zeroconf_instance=self._zeroconf_instance,
                name=rt.spec.name or rt.spec.node_id,
                on_connect_error=_on_connect_error,
            )
        else:
            rl = _SimpleReconnectLoop(
                client=client,
                on_connect=_on_connect,
                on_disconnect=_on_disconnect,
                on_connect_error=_on_connect_error,
                retry_delay_s=self._reconnect_retry_s,
            )
        rl_holder[0] = rl
        rt.client = client
        rt.reconnect_logic = rl
        try:
            await rl.start()
        except Exception:
            rt.reconnect_logic = None
            rt.client = None
            rt.connected = False
            with contextlib.suppress(Exception):
                await client.disconnect()
            raise
        return True
    async def start_persistent(self) -> list[str]:
        """Start persistent ReconnectLogic tasks for all configured non-fake nodes."""
        if not self._persistent:
            return []
        self._persistent_started = True
        if not self._nodes:
            return []
        started: list[str] = []
        rl_cls = self._resolve_reconnect_logic_cls()
        for node_id, rt in list(self._nodes.items()):
            if await self._start_node_persistent(node_id, rt, reconnect_cls=rl_cls):
                started.append(node_id)
        return started
