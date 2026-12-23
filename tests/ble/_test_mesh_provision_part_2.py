# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_mesh_provision' == '__init__' else _il.import_module('.test_mesh_provision', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def test_shared_proxy_adapter_aioesphomeapi_connect_and_2arg_notify() -> None:
    import asyncio
    from unihome.ble.mesh_provision import EspHomeGattSession
    from unihome.transports.esphome_mesh.pool import SharedProxyAdapter

    mac = "AA:BB:CC:DD:EE:07"
    seen_connect_kwargs: list[dict[str, Any]] = []
    ctrl_writes: list[bytes] = []
    auth_writes: list[bytes] = []
    notify_cbs: dict[int, Any] = {}

    class _FakeAioClient:
        connections_free = 2
        supports_remote_caching = True

        async def bluetooth_device_connect(
            self,
            address: int,
            on_bluetooth_connection_state: Callable[[bool, int, int], None],
            timeout: float = 30.0,
            disconnect_timeout: float = 20.0,
            feature_flags: int = 0,
            has_cache: bool = False,
            address_type: int | None = None,
        ) -> Callable[[], None]:
            _ = address, disconnect_timeout
            seen_connect_kwargs.append(
                {
                    "timeout": timeout,
                    "feature_flags": feature_flags,
                    "has_cache": has_cache,
                    "address_type": address_type,
                }
            )
            if not (feature_flags & 0x04):
                raise ValueError("ESPHome device does not support REMOTE_CACHING feature")
            on_bluetooth_connection_state(True, 23, 0)
            return lambda: None

        async def bluetooth_gatt_get_services(self, address: int) -> Any:
            _ = address
            return SimpleNamespace(
                services=[
                    SimpleNamespace(
                        uuid=MI_SERVICE_UUID,
                        characteristics=[
                            SimpleNamespace(uuid=MI_CONTROL_UUID, handle=0x0010, properties=0x14, descriptors=[]),
                            SimpleNamespace(uuid=MI_SECURE_AUTH_UUID, handle=0x0016, properties=0x14, descriptors=[]),
                        ],
                    )
                ]
            )

        async def bluetooth_gatt_start_notify(
            self,
            address: int,
            handle: int,
            on_bluetooth_gatt_notify: Callable[[int, bytearray], None],
            timeout: float = 10.0,
        ) -> tuple[Callable[[], Any], Callable[[], None]]:
            _ = address, timeout
            notify_cbs[handle] = on_bluetooth_gatt_notify

            async def _stop() -> None:
                pass

            return _stop, lambda: notify_cbs.pop(handle, None)

        async def bluetooth_gatt_write(
            self,
            address: int,
            handle: int,
            data: bytes,
            response: bool,
            timeout: float = 30.0,
        ) -> None:
            _ = address, response, timeout
            if handle == 0x0010:
                ctrl_writes.append(data)
            elif handle == 0x0016:
                auth_writes.append(data)

        async def bluetooth_device_disconnect(self, address: int, timeout: float = 20.0) -> None:
            _ = address, timeout

    fake_client = _FakeAioClient()

    class _FakeMgr:
        def get_client(self, node_id: str) -> Any:
            _ = node_id
            return fake_client

        def ble_connections_free(self, node_id: str) -> int:
            _ = node_id
            return 2

        def ble_feature_flags(self, node_id: str) -> int:
            _ = node_id
            return 0x07

        def node_health(self, node_id: str) -> dict[str, Any]:
            _ = node_id
            return {}

    pool_cb_log: list[tuple[str, int, int, bytes]] = []
    adapter = SharedProxyAdapter(_FakeMgr(), "proxy_shared", lambda n, a, h, d: pool_cb_log.append((n, a, h, d)))

    class _MiniPool:
        def __init__(self) -> None:
            self._clients = {"proxy_shared": adapter}
            self._connect_lock = asyncio.Lock()

    sess = EspHomeGattSession(_MiniPool(), "proxy_shared", mac, address_type=0)
    await sess.connect(timeout=5.0)
    ctrl_rx: list[bytes] = []
    auth_rx: list[bytes] = []
    await sess.start_notify(ctrl_rx.append, auth_rx.append)

    # Real aioesphomeapi invokes notify callback with 2 args: (handle, bytearray)
    notify_cbs[0x0010](0x0010, bytearray(b"\x41\x00\x00\x00"))
    notify_cbs[0x0016](0x0016, bytearray(b"\x01\x02\x03"))
    await sess.write_control(b"\x40\x00\x00\x00")
    await sess.write_auth(b"\x05\x06")
    await sess.close()

    assert len(seen_connect_kwargs) == 1
    assert seen_connect_kwargs[0]["feature_flags"] & 0x04
    assert seen_connect_kwargs[0]["has_cache"] is False
    assert ctrl_rx == [b"\x41\x00\x00\x00"]
    assert auth_rx == [b"\x01\x02\x03"]
    assert ctrl_writes == [b"\x40\x00\x00\x00"]
    assert auth_writes == [b"\x05\x06"]
