# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'pool' == '__init__' else _il.import_module('.pool', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class SharedProxyAdapter:
    """Socket-sharing adapter reusing an existing ``EspHomeManager`` node connection."""

    __slots__ = (
        "_bound_client",
        "_conn_unsubs",
        "_mgr",
        "_notify_unsubs",
        "_on_gatt_notify",
        "_rtt_ms",
        "name",
    )

    def __init__(self, manager: Any, node_id: str, on_gatt_notify: Callable[[str, int, int, bytes], None]) -> None:
        self._mgr = manager
        self.name = node_id
        self._on_gatt_notify = on_gatt_notify
        self._bound_client: Any = None
        self._notify_unsubs: dict[tuple[int, int], Callable[[], Any]] = {}
        self._conn_unsubs: dict[int, Callable[[], Any]] = {}
        self._rtt_ms: float | None = None

    @property
    def rtt_ms(self) -> float | None:
        client = self._client
        live = _finite_float(getattr(client, "rtt_ms", None)) if client is not None else None
        if live is not None:
            self._rtt_ms = live
            return live
        if client is not None:
            cid = int(getattr(client, "_native_conn_id", 0) or 0)
            if cid > 0:
                with contextlib.suppress(Exception):
                    from unihome.net.io_hub import get_io_hub

                    hub = get_io_hub()
                    if hub is not None and callable(getattr(hub, "esphome_rtt_ms", None)):
                        hub_rtt = _finite_float(hub.esphome_rtt_ms(cid))
                        if hub_rtt is not None:
                            self._rtt_ms = hub_rtt
                            return hub_rtt
        return self._rtt_ms

    @rtt_ms.setter
    def rtt_ms(self, value: float | None) -> None:
        self._rtt_ms = _finite_float(value) if value is not None else None

    @property
    def _client(self) -> Any | None:
        return self._mgr.get_client(self.name)

    @property
    def device_info_obj(self) -> Any | None:
        client = self._client
        return getattr(client, "device_info_obj", None) if client is not None else None

    @property
    def host(self) -> str:
        client = self._client
        if client is not None:
            h = str(getattr(client, "host", "") or "").strip()
            if h:
                return h
        health = self._mgr.node_health(self.name)
        return str(health.get("host") or "") if isinstance(health, Mapping) else ""

    @property
    def port(self) -> int:
        client = self._client
        if client is not None:
            with contextlib.suppress(TypeError, ValueError):
                p = int(getattr(client, "port", 0) or 0)
                if p > 0:
                    return p
        health = self._mgr.node_health(self.name)
        with contextlib.suppress(TypeError, ValueError):
            if isinstance(health, Mapping):
                p = int(health.get("port") or 6053)
                if p > 0:
                    return p
        return 6053

    @property
    def supports_active_ble(self) -> bool:
        client = self._client
        if client is not None and hasattr(client, "supports_active_ble"):
            return bool(client.supports_active_ble)
        fn = getattr(self._mgr, "ble_feature_flags", None)
        if callable(fn):
            flags = int(fn(self.name))
            return bool(flags & BLE_PROXY_FEATURE_ACTIVE_CONNECTIONS)
        health = self._mgr.node_health(self.name)
        flags = int(health.get("bluetooth_proxy_feature_flags") or 0) if isinstance(health, Mapping) else 0
        return bool(flags & BLE_PROXY_FEATURE_ACTIVE_CONNECTIONS)

    @property
    def supports_active_connections(self) -> bool:
        return self.supports_active_ble

    @property
    def connections_limit(self) -> int:
        client = self._client
        if client is not None and hasattr(client, "connections_limit"):
            with contextlib.suppress(TypeError, ValueError):
                return max(0, int(client.connections_limit or 0))
        health = self._mgr.node_health(self.name)
        if isinstance(health, Mapping):
            with contextlib.suppress(TypeError, ValueError):
                return max(0, int(health.get("ble_slots_limit") or 0))
        return 0

    @property
    def subscription_confirmed(self) -> bool:
        client = self._client
        return bool(getattr(client, "subscription_confirmed", False)) if client is not None else False

    @property
    def subscription_conflict(self) -> bool:
        client = self._client
        return bool(getattr(client, "subscription_conflict", False)) if client is not None else False

    @property
    def scanner_state(self) -> Any:
        client = self._client
        return getattr(client, "scanner_state", None) if client is not None else None

    @property
    def scanner_mode(self) -> Any:
        client = self._client
        return getattr(client, "scanner_mode", None) if client is not None else None

    @property
    def connected(self) -> bool:
        return self._client is not None

    @property
    def ble_connected_addrs(self) -> frozenset[int] | None:
        client = self._client
        if client is None:
            return frozenset()
        addrs = getattr(client, "ble_connected_addrs", None)
        if isinstance(addrs, (set, frozenset)):
            return frozenset(addrs)
        if self._conn_unsubs:
            return frozenset(self._conn_unsubs)
        return None

    def _ensure_gatt_notify(self, client: Any) -> None:
        if hasattr(client, "_on_gatt_notify") and getattr(client, "_on_gatt_notify", None) is None:
            client._on_gatt_notify = self._on_gatt_notify
            self._bound_client = client

    @property
    def connections_free(self) -> int:
        fn = getattr(self._mgr, "ble_connections_free", None)
        if callable(fn):
            return int(fn(self.name))
        health = self._mgr.node_health(self.name)
        if isinstance(health, Mapping) and health.get("ble_slots_free") is not None:
            with contextlib.suppress(TypeError, ValueError):
                limit = int(health.get("ble_slots_limit") or 0)
                free = int(health["ble_slots_free"])
                if free > 0 or limit > 0:
                    return max(0, free)
        client = self._client
        if client is not None and hasattr(client, "connections_free"):
            return max(0, int(client.connections_free or 0))
        flags = int(health.get("bluetooth_proxy_feature_flags") or 0) if isinstance(health, Mapping) else 0
        return 1 if (flags & 0x02) and int(health.get("ble_slots_limit") or 0) == 0 else 0

    @property
    def supports_remote_caching(self) -> bool:
        client = self._client
        if client is not None and hasattr(client, "supports_remote_caching"):
            return bool(client.supports_remote_caching)
        fn = getattr(self._mgr, "ble_feature_flags", None)
        if callable(fn):
            flags = int(fn(self.name))
            return bool(flags & BLE_PROXY_FEATURE_REMOTE_CACHING) if flags else True
        health = self._mgr.node_health(self.name)
        flags = int(health.get("bluetooth_proxy_feature_flags") or 0)
        return bool(flags & BLE_PROXY_FEATURE_REMOTE_CACHING) if flags else True

    @property
    def supports_adv_tx(self) -> bool:
        fn = getattr(self._mgr, "has_service", None)
        if callable(fn):
            return bool(fn(self.name, "send_mesh_pdu"))
        health = self._mgr.node_health(self.name)
        if health.get("supports_mesh_service"):
            return True
        return "send_mesh_pdu" in self._mgr.list_services(self.name)

    @property
    def room(self) -> str:
        health = self._mgr.node_health(self.name)
        if isinstance(health, Mapping):
            return str(health.get("room") or health.get("area") or "")
        return ""

    async def send_adv_mesh_pdu(self, net_pdu: bytes | Sequence[bytes]) -> bool:
        if isinstance(net_pdu, (bytes, bytearray)):
            raw = net_pdu if type(net_pdu) is bytes else bytes(net_pdu)
            data: dict[str, Any] = {"net_pdu": raw, "pdu_hex": raw.hex()}
        else:
            pdu_list = [p if type(p) is bytes else bytes(p) for p in net_pdu]
            if not pdu_list:
                return False
            data = {"net_pdus": pdu_list, "pdu_hex": " ".join(p.hex() for p in pdu_list)}
        return bool(await self._mgr.execute_service(self.name, "send_mesh_pdu", data))

    async def ble_connect(
        self,
        address: int,
        *,
        address_type: int = 0,
        use_cache: bool = False,
        timeout: float = 15.0,
    ) -> int:
        client = self._client
        if client is None:
            raise EspHomeApiError(f"shared client disconnected: {self.name}")
        if callable(getattr(client, "ble_connect", None)):
            self._ensure_gatt_notify(client)
            return int(await client.ble_connect(address, address_type=address_type, use_cache=use_cache, timeout=timeout))
        conn_fn = getattr(client, "bluetooth_device_connect", None)
        if not callable(conn_fn):
            raise EspHomeApiError(f"client {self.name} lacks BLE connect API")
        fut: asyncio.Future[tuple[bool, int, int]] = asyncio.get_running_loop().create_future()

        def _on_conn(connected: bool, mtu: int, error: int) -> None:
            if not fut.done():
                fut.set_result((bool(connected), int(mtu or 23), int(error or 0)))
            elif not connected:
                self._conn_unsubs.pop(address, None)
                self._on_gatt_notify(self.name, address, 0, b"")

        ff_fn = getattr(self._mgr, "ble_feature_flags", None)
        feature_flags = int(ff_fn(self.name)) if callable(ff_fn) else 0
        if not feature_flags:
            health = self._mgr.node_health(self.name)
            feature_flags = int(health.get("bluetooth_proxy_feature_flags") or 0)
        if not feature_flags and self.supports_remote_caching:
            feature_flags = (
                BLE_PROXY_FEATURE_PASSIVE
                | BLE_PROXY_FEATURE_ACTIVE_CONNECTIONS
                | BLE_PROXY_FEATURE_REMOTE_CACHING
            )

        conn_kwargs: dict[str, Any] = {"timeout": timeout, "address_type": address_type}
        try:
            sig_params = inspect.signature(conn_fn).parameters
        except (TypeError, ValueError):
            sig_params = {}
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig_params.values())
        if has_varkw or "feature_flags" in sig_params:
            conn_kwargs["feature_flags"] = feature_flags
        if has_varkw or "has_cache" in sig_params:
            conn_kwargs["has_cache"] = bool(use_cache)

        unsub = await conn_fn(address, _on_conn, **conn_kwargs)
        if callable(unsub):
            self._conn_unsubs[address] = unsub
        try:
            connected, mtu, err = await asyncio.wait_for(fut, timeout=timeout)
            if not connected or err != 0:
                raise EspHomeApiError(
                    f"BLE connect failed (connected={connected}, err={err})",
                    error_code=err,
                )
            return mtu or 23
        except BaseException:
            cunsub = self._conn_unsubs.pop(address, None)
            if callable(cunsub):
                with contextlib.suppress(Exception):
                    cunsub()
            with contextlib.suppress(BaseException):
                await finish_cleanup(self.ble_disconnect(address), grace=3.0)
            raise

    async def ble_disconnect(self, address: int) -> None:
        if self._notify_unsubs:
            for key in [k for k in self._notify_unsubs if k[0] == address]:
                unsub = self._notify_unsubs.pop(key, None)
                if callable(unsub):
                    with contextlib.suppress(Exception):
                        unsub()
        cunsub = self._conn_unsubs.pop(address, None)
        if callable(cunsub):
            with contextlib.suppress(Exception):
                cunsub()
        client = self._client
        if client is None:
            return
        if callable(getattr(client, "ble_disconnect", None)):
            await client.ble_disconnect(address)
        elif callable(getattr(client, "bluetooth_device_disconnect", None)):
            await client.bluetooth_device_disconnect(address)

    async def ble_get_services(self, address: int, timeout: float = 10.0) -> list[GattService]:
        client = self._client
        if client is None:
            raise EspHomeApiError(f"shared client disconnected: {self.name}")
        if callable(getattr(client, "ble_get_services", None)):
            return list(await asyncio.wait_for(client.ble_get_services(address, timeout=timeout), timeout=timeout))
        resp = await asyncio.wait_for(client.bluetooth_gatt_get_services(address), timeout=timeout)
        svcs = getattr(resp, "services", resp)
        return list(svcs or ())

    async def ble_start_notify(self, address: int, handle: int, *, enable: bool = True, timeout: float = 6.0) -> None:
        client = self._client
        if client is None:
            raise EspHomeApiError(f"shared client disconnected: {self.name}")
        if callable(getattr(client, "ble_start_notify", None)):
            self._ensure_gatt_notify(client)
            await client.ble_start_notify(address, handle, enable=enable, timeout=timeout)
            return
        if not enable:
            unsub = self._notify_unsubs.pop((address, handle), None)
            if callable(unsub):
                with contextlib.suppress(Exception):
                    unsub()
            return

        def _on_data(*args: Any) -> None:
            if len(args) >= 2:
                cb_handle = int(args[0] or handle)
                raw_data = bytes(args[1])
            elif len(args) == 1:
                cb_handle = handle
                raw_data = bytes(args[0])
            else:
                return
            self._on_gatt_notify(self.name, address, cb_handle, raw_data)

        res = await asyncio.wait_for(client.bluetooth_gatt_start_notify(address, handle, _on_data), timeout=timeout)
        if isinstance(res, tuple) and len(res) >= 2 and callable(res[1]):
            self._notify_unsubs[(address, handle)] = res[1]
        elif callable(res):
            self._notify_unsubs[(address, handle)] = res

    async def ble_write_gatt(
        self,
        address: int,
        handle: int,
        data: bytes,
        *,
        response: bool = False,
        timeout: float = 6.0,
    ) -> None:
        client = self._client
        if client is None:
            raise EspHomeApiError(f"shared client disconnected: {self.name}")
        if callable(getattr(client, "ble_write_gatt", None)):
            await client.ble_write_gatt(address, handle, data, response=response, timeout=timeout)
            return
        await asyncio.wait_for(
            client.bluetooth_gatt_write(address, handle, data, response=response),
            timeout=timeout,
        )

    async def ble_write_descriptor(self, address: int, handle: int, data: bytes, *, timeout: float = 6.0) -> None:
        client = self._client
        if client is None:
            raise EspHomeApiError(f"shared client disconnected: {self.name}")
        if callable(getattr(client, "ble_write_descriptor", None)):
            await client.ble_write_descriptor(address, handle, data, timeout=timeout)
            return
        await asyncio.wait_for(client.bluetooth_gatt_write_descriptor(address, handle, data), timeout=timeout)

    def close_sync(self) -> None:
        for client in (self._client, self._bound_client):
            if client is not None and getattr(client, "_on_gatt_notify", None) is self._on_gatt_notify:
                client._on_gatt_notify = None
        self._bound_client = None
        for unsub in list(self._notify_unsubs.values()):
            if callable(unsub):
                with contextlib.suppress(Exception):
                    unsub()
        self._notify_unsubs.clear()
        for unsub in list(self._conn_unsubs.values()):
            if callable(unsub):
                with contextlib.suppress(Exception):
                    unsub()
        self._conn_unsubs.clear()

    async def close(self) -> None:
        self.close_sync()
