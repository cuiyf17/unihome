# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_sleepy_and_multi_source_availability' == '__init__' else _il.import_module('.test_sleepy_and_multi_source_availability', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

@pytest.mark.asyncio
async def test_esphome_mesh_skips_pri_zero_and_requires_active_tx_for_offline_authority() -> None:
    from unihome.transports.esphome_mesh import state as mesh_state
    from unihome.transports.esphome_mesh import transport as mesh_transport

    bus = EventBus()
    router = TransportRouter([], bus)
    hub = Hub(bus, router)
    hub.start()
    net_hex = "11" * 16
    app_hex = "22" * 16
    state = mesh_state.MeshStateStore(
        net_key=bytes.fromhex(net_hex),
        app_key=bytes.fromhex(app_hex),
        devices={
            # Simulate legacy persisted pri_address == 0 entry for dual-mode Wi-Fi lamp.
            "845917354": mesh_state.MeshDeviceSpec(
                did="845917354",
                mac="E8:4A:54:A7:9F:AF",
                pri_address=0,
                model="jdjz.light.grf2",
                category="light",
            )
        },
    )

    class _KeyProv:
        def ble_mesh_keys(self) -> dict[str, Any]:
            return {
                "830287674": {
                    "net_key": net_hex,
                    "app_key": app_hex,
                    "iv_index": 0,
                    "mac": "C4:93:BB:E2:45:FF",
                    "model": "xiaomi.light.lamp34",
                },
                "1089505014": {
                    "net_key": net_hex,
                    "app_key": app_hex,
                    "iv_index": 0,
                    "pri_address": 84,
                    "mac": "B8:50:D8:16:E8:25",
                    "model": "giot.plug.v6shsm",
                },
            }

    tr = mesh_transport.EspHomeMeshTransport(
        bus,
        state,
        key_provider=_KeyProv(),
        health_monitor=False,
    )
    avails: list[Any] = []
    devs_events: list[Any] = []
    bus.subscribe(topics.AVAILABILITY, avails.append)
    bus.subscribe(topics.DEVICES, devs_events.append)

    try:
        # Unconfirmed online votes from central_mips + cloud_http at boot.
        cm_origin = _FakeOrigin(connected=True, confirmed=False)
        ch_origin = _FakeOrigin(connected=True, confirmed=False)
        bus.publish(
            topics.DEVICES,
            topics.DevicesEvent(
                TransportKind.CLOUD_HTTP,
                [
                    DeviceInfo(did="845917354", model="jdjz.light.grf2", protocol="wifi", online=True),
                    DeviceInfo(did="830287674", model="xiaomi.light.lamp34", protocol="wifi", online=True),
                ],
                origin=ch_origin,
            ),
        )
        bus.publish(
            topics.DEVICES,
            topics.DevicesEvent(
                TransportKind.CENTRAL_MIPS,
                [
                    DeviceInfo(did="845917354", model="jdjz.light.grf2", protocol="wifi", online=True),
                    DeviceInfo(did="830287674", model="xiaomi.light.lamp34", protocol="wifi", online=True),
                ],
                origin=cm_origin,
            ),
        )
        avails.clear()
        devs_events.clear()

        await tr.start()
        # _ingest_key_provider must NOT register pri_address==0 & no dev_key lamp34.
        assert "830287674" not in tr.state.devices
        assert "1089505014" in tr.state.devices

        # _device_infos() / start() must NOT emit persisted pri_address==0 entry 845917354.
        emitted_dids = {d.did for ev in devs_events for d in ev[1]}
        assert "845917354" not in emitted_dids
        assert "830287674" not in emitted_dids
        assert "1089505014" in emitted_dids
        assert all(ev[0] != "845917354" for ev in avails)

        # Without connected proxy/TX, offline authority is False even for real mesh device.
        assert tr.is_device_offline_authoritative("845917354") is False
        assert tr.is_device_offline_authoritative("1089505014") is False

        # Both lamps stay online in Hub despite esphome_mesh passive/no-proxy state.
        assert hub.device("845917354").online is True
        assert hub.device("830287674").online is True

        # Even if a legacy offline event arrives for 845917354, Hub rejects it.
        bus.publish(
            topics.AVAILABILITY,
            topics.AvailEvent("845917354", False, TransportKind.ESPHOME_MESH, origin=tr),
        )
        assert hub.device("845917354").online is True

        # With an active TX proxy, unreachable/reset real mesh device IS offline-authoritative.
        async def _noop_close() -> None:
            return None

        tr.pool._clients = {
            "px1": SimpleNamespace(connected=True, connections_free=1, supports_adv_tx=True, close=_noop_close)
        }
        assert tr.is_device_offline_authoritative("1089505014") is False
        tr.mark_device_unreachable("1089505014", emit=False)
        assert tr.is_device_offline_authoritative("1089505014") is True
        assert tr.is_device_offline_authoritative("845917354") is False

        # Disconnect/stop must NOT emit offline for pri_address==0 entry.
        avails.clear()
        tr.pool._clients = {}
        tr._on_gatt_disconnected()
        assert all(ev[0] != "845917354" for ev in avails)
        assert any(ev[0] == "1089505014" and ev[1] is False for ev in avails)

        avails.clear()
        await tr.stop()
        assert all(ev[0] != "845917354" for ev in avails)
        assert tr.is_device_offline_authoritative("1089505014") is False
    finally:
        hub.stop()
def test_infer_device_protocol_dual_mode_wifi_vs_mesh() -> None:
    from unihome.transports.cloud.api import infer_device_protocol, parse_device

    # Unknown future model with pid=8 or pid=0 + localip + :0000C801 URN -> wifi.
    for pid in (0, 8, "0", "8"):
        dev = parse_device({
            "did": "900001",
            "model": "vendor.light.future1",
            "spec_type": "urn:miot-spec-v2:device:light:0000A001:vendor-future1:1:0000C801",
            "localip": "192.0.2.40",
            "pid": pid,
            "token": FAKE_TOKEN,
        })
        assert dev is not None and dev.protocol == "wifi"

    # Cached jdjz.light.grf2 and xiaomi.light.lamp34 (explicit="mesh", no pid) heal to wifi.
    assert infer_device_protocol(
        "845917354",
        urn="urn:miot-spec-v2:device:light:0000A001:jdjz-grf2:1:0000C801",
        model="jdjz.light.grf2",
        explicit="mesh",
        ip="192.0.2.41",
    ) == "wifi"
    assert infer_device_protocol(
        "830287674",
        urn="urn:miot-spec-v2:device:light:0000A001:xiaomi-lamp34:1:0000C801",
        model="xiaomi.light.lamp34",
        explicit="mesh",
        ip="192.0.2.42",
    ) == "wifi"

    # Pure BLE Mesh bulb without pid still resolves to mesh.
    assert infer_device_protocol(
        "1003233046",
        urn="urn:miot-spec-v2:device:light:0000A001:yeelink-mbulb3:1:0000C802",
        model="yeelink.light.mbulb3",
        ip="192.0.2.43",
    ) == "mesh"
@pytest.mark.asyncio
async def test_xiaomihub_and_miio_lan_offline_authority() -> None:
    from unihome.transports.xiaomihub.link.transport import LinkedXiaomiHubTransport
    from unihome.transports.xiaomihub.transport import XiaomiHubTransport

    bus = EventBus()

    xh = XiaomiHubTransport(bus)
    xh._client = SimpleNamespace(is_connected=lambda: True)  # type: ignore[assignment]
    xh._state = "connected"
    xh.health.connected = True
    xh._bridge_online = False
    assert xh.is_device_offline_authoritative("845917354") is False
    xh._bridge_online = True
    assert xh.is_device_offline_authoritative("845917354") is True
    xh.health.connected = False
    assert xh.is_device_offline_authoritative("845917354") is False

    xhl = LinkedXiaomiHubTransport(bus)
    xhl.health.connected = True
    xhl._active = "link"
    xhl._bridge_online = False
    assert xhl.is_device_offline_authoritative("845917354") is False
    xhl._bridge_online = True
    assert xhl.is_device_offline_authoritative("845917354") is True
    xhl._active = "mqtt"
    xhl._fallback = xh
    xh.health.connected = True
    xh._bridge_online = False
    assert xhl.is_device_offline_authoritative("845917354") is False
    xh._bridge_online = True
    assert xhl.is_device_offline_authoritative("845917354") is True

    cateye = DeviceInfo(
        did="397000173",
        model="loock.cateye.v02",
        protocol="wifi",
        ip="192.0.2.50",
        token=FAKE_TOKEN,
    )
    lamp = DeviceInfo(
        did="845917354",
        model="jdjz.light.grf2",
        protocol="wifi",
        ip="192.0.2.51",
        token=FAKE_TOKEN,
    )
    miio_tr = MiioLanTransport(
        bus, [cateye, lamp], subscribe=False, offline_after=2, timeout=0.05, retries=0
    )
    await miio_tr.start()
    try:
        miio_tr.health.connected = True
        assert miio_tr.is_device_offline_authoritative("unknown") is False
        assert miio_tr.is_device_offline_authoritative("845917354") is False  # never seen on LAN
        miio_tr._devs["845917354"].last_seen = 123.0
        assert miio_tr.is_device_offline_authoritative("845917354") is True
        miio_tr._devs["397000173"].last_seen = 123.0
        assert miio_tr.is_device_offline_authoritative("397000173") is False  # sleepy device
        miio_tr.health.connected = False
        assert miio_tr.is_device_offline_authoritative("845917354") is False
    finally:
        await miio_tr.stop()
@pytest.mark.asyncio
async def test_cloud_api_prop_get_strict_no_cache_fallback() -> None:
    off_code = next(iter(DEVICE_OFFLINE_CODES))
    cateye = DeviceInfo(
        did="397000173",
        model="loock.cateye.v02",
        protocol="wifi",
        urn="urn:miot-spec-v2:device:video-doorbell:0000A03A:loock-v02:1",
    )
    lamp = DeviceInfo(did="830287674", model="xiaomi.light.lamp34", protocol="wifi")
    api = _FakeCloudApi([cateye, lamp])
    api.register_device_models([cateye, lamp])

    # 1. Per-row offline/error codes with allow_cache_fallback=False must never hit datasource=2.
    def _per_row_err(_path: str, payload: dict[str, Any]) -> Any:
        return {
            "code": 0,
            "result": [
                {"did": p["did"], "siid": p["siid"], "piid": p["piid"], "code": off_code}
                for p in payload["params"]
            ],
        }

    api.handler = _per_row_err
    res = await api.prop_get(
        [PropKey("397000173", 3, 1), PropKey("830287674", 2, 1)],
        TransportKind.CLOUD_HTTP,
        datasource=1,
        allow_cache_fallback=False,
    )
    assert all(pv.code == off_code for pv in res)
    assert [p["datasource"] for _, p in api.calls] == [1]

    # 2. Batch DeviceOffline with allow_cache_fallback=False must never hit datasource=2.
    api.calls.clear()

    def _batch_offline(_path: str, payload: dict[str, Any]) -> Any:
        raise DeviceOffline("offline", code=off_code)

    api.handler = _batch_offline
    res2 = await api.prop_get(
        [PropKey("397000173", 3, 1), PropKey("830287674", 2, 1)],
        TransportKind.CLOUD_HTTP,
        datasource=1,
        allow_cache_fallback=False,
    )
    assert all(pv.code == off_code for pv in res2)
    assert [p["datasource"] for _, p in api.calls] == [1]
@pytest.mark.asyncio
async def test_cloud_http_probe_device_live_verdicts() -> None:
    off_code = next(iter(DEVICE_OFFLINE_CODES))
    lamp = DeviceInfo(
        did="830287674",
        model="xiaomi.light.lamp34",
        protocol="wifi",
        online=True,
    )

    class _ProbeApi(_DummyHttpApiForTransport):
        def __init__(self, devices: list[DeviceInfo]) -> None:
            super().__init__(devices)
            self.calls: list[dict[str, Any]] = []
            self.exc: Exception | None = None

        async def prop_get(
            self,
            keys: list[PropKey],
            source: TransportKind,
            datasource: int = 1,
            *,
            allow_cache_fallback: bool = True,
        ) -> list[PropValue]:
            self.calls.append({"datasource": datasource, "allow_cache_fallback": allow_cache_fallback})
            if self.exc is not None:
                raise self.exc
            return [PropValue(k, False if self.code == 0 else None, self.code, source=source) for k in keys]

    bus = EventBus()
    avails: list[Any] = []
    bus.subscribe(topics.AVAILABILITY, avails.append)
    api = _ProbeApi([lamp])
    tr = CloudHttpTransport(bus, api, list_on_start=False, refresh_interval_s=0)  # type: ignore[arg-type]
    await tr.list_devices()
    tr.health.connected = True
    try:
        key = PropKey("830287674", 2, 1)
        # code=0 -> True and confirms online
        assert await tr.probe_device_live("830287674", key) is True
        assert tr.is_device_confirmed_online("830287674") is True
        assert api.calls[-1] == {"datasource": 1, "allow_cache_fallback": False}

        # DEVICE_OFFLINE_CODES -> False and publishes offline
        api.code = off_code
        avails.clear()
        assert await tr.probe_device_live("830287674", key) is False
        assert tr.devices["830287674"].online is False
        assert tr.is_device_confirmed_online("830287674") is False
        assert any(ev[0] == "830287674" and ev[1] is False for ev in avails)

        # DeviceOffline exception -> False
        api.exc = DeviceOffline("offline", code=off_code)
        assert await tr.probe_device_live("830287674", key) is False

        # Unsupported prop (-4004) -> None (inconclusive)
        api.exc = None
        api.code = -4004
        assert await tr.probe_device_live("830287674", key) is None

        # Transport/network error -> None (inconclusive)
        api.exc = OSError("net down")
        assert await tr.probe_device_live("830287674", key) is None
    finally:
        await tr.stop()
@pytest.mark.asyncio
async def test_miio_lan_probe_device_now_recovers_without_penalizing_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bus = EventBus()
    lamp = DeviceInfo(
        did="830287674",
        model="xiaomi.light.lamp34",
        protocol="wifi",
        ip="192.0.2.34",
        token=FAKE_TOKEN,
    )
    tr = MiioLanTransport(bus, [lamp], bind_host="127.0.0.1", subscribe=False)
    await tr.start()
    try:
        dev = tr._devs["830287674"]
        dev.online = False
        dev.fails = 1

        async def _silent(_dev: Any, _limit: float) -> float | None:
            return None

        monkeypatch.setattr(tr, "_wait_probe_wake", _silent)
        assert await tr.probe_device_now("830287674", timeout=0.4, attempts=2) is False
        assert dev.fails == 1  # must not penalize failure counters
        assert dev.online is False

        async def _reply(_dev: Any, _limit: float) -> float | None:
            return 0.012

        monkeypatch.setattr(tr, "_wait_probe_wake", _reply)
        assert await tr.probe_device_now("830287674", timeout=0.4, attempts=1) is True
        assert dev.fails == 0
        assert dev.online is True
    finally:
        await tr.stop()
@pytest.mark.asyncio
async def test_hub_miio_lan_offline_defers_to_realtime_path_without_probing() -> None:
    bus = EventBus()
    now_box = [1000.0]

    class _MockCloud:
        kind = TransportKind.CLOUD_HTTP

        def __init__(self) -> None:
            self.health = SimpleNamespace(connected=True)
            self.probes: list[PropKey] = []

        def can_reach(self, did: str) -> bool:
            return did == "830287674"

        def is_device_confirmed_online(self, _did: str) -> bool:
            return False

        async def probe_device_live(self, did: str, key: PropKey) -> bool | None:
            self.probes.append(key)
            return True

    class _MockRealtime:
        def __init__(self, kind: TransportKind) -> None:
            self.kind = kind
            self.connected = True
            self.health = SimpleNamespace(connected=True)
            self.gets: list[list[PropKey]] = []

        def can_reach(self, did: str) -> bool:
            return did == "830287674"

        def is_device_confirmed_online(self, _did: str) -> bool:
            return False

        def is_device_offline_authoritative(self, _did: str) -> bool:
            return self.connected

        async def get_props(self, keys: list[PropKey]) -> list[PropValue]:
            self.gets.append(keys)
            return [PropValue(k, False, 0, source=self.kind) for k in keys]

    class _MockMiio:
        kind = TransportKind.MIIO_LAN

        def __init__(self) -> None:
            self.health = SimpleNamespace(connected=True)
            self.reprobes: list[str] = []

        def is_device_offline_authoritative(self, _did: str) -> bool:
            return True

        async def probe_device_now(self, did: str, *, timeout: float = 1.5, attempts: int = 2) -> bool:
            self.reprobes.append(did)
            return True

    for rt_kind in (TransportKind.CENTRAL_MIPS, TransportKind.CLOUD_MQTT):
        cloud = _MockCloud()
        realtime = _MockRealtime(rt_kind)
        miio = _MockMiio()
        hub = Hub(bus, SimpleNamespace(transports=[cloud, realtime, miio]))  # type: ignore[arg-type]
        hub.start()
        seen_merged: list[bool | None] = []
        hub.on_device(lambda info, _is_new, _seen=seen_merged: _seen.append(info.online))
        try:
            did = "830287674"
            bus.publish(
                topics.DEVICES,
                topics.DevicesEvent(
                    TransportKind.CLOUD_HTTP,
                    [DeviceInfo(did=did, model="xiaomi.light.lamp34", protocol="wifi", online=True)],
                    origin=cloud,
                ),
            )
            bus.publish(
                topics.DEVICES,
                topics.DevicesEvent(
                    rt_kind,
                    [DeviceInfo(did=did, model="xiaomi.light.lamp34", protocol="wifi", online=True)],
                    origin=realtime,
                ),
            )
            bus.publish(
                topics.DEVICES,
                topics.DevicesEvent(
                    TransportKind.MIIO_LAN,
                    [DeviceInfo(did=did, model="xiaomi.light.lamp34", protocol="wifi", online=True)],
                    origin=miio,
                ),
            )
            assert hub.device(did).online is True
            seen_merged.clear()

            # Plan A: even with 30m TTL expired, connected CENTRAL_MIPS/CLOUD_MQTT online
            # suppresses unilateral miio_lan offline with ZERO probes/wakes.
            bus.publish(topics.AVAILABILITY, topics.AvailEvent(did, False, TransportKind.MIIO_LAN, origin=miio))
            assert did not in hub._lan_verify_tasks
            assert cloud.probes == []
            assert realtime.gets == []
            assert miio.reprobes == []
            assert hub.device(did).online is True
            assert False not in seen_merged

            # Once the realtime path reports offline, device goes offline immediately.
            now_box[0] += 10.0
            bus.publish(topics.AVAILABILITY, topics.AvailEvent(did, False, rt_kind, origin=realtime))
            assert hub.device(did).online is False
        finally:
            hub.stop()
@pytest.mark.asyncio
async def test_hub_miio_lan_offline_commits_when_cloud_confirms_offline() -> None:
    bus = EventBus()
    avails: list[Any] = []
    bus.subscribe(topics.AVAILABILITY, avails.append)

    class _MockCloudOffline:
        kind = TransportKind.CLOUD_HTTP

        def __init__(self) -> None:
            self.health = SimpleNamespace(connected=True)
            self.probes = 0

        def can_reach(self, did: str) -> bool:
            return did == "845917354"

        def is_device_confirmed_online(self, _did: str) -> bool:
            return False

        async def probe_device_live(self, _did: str, _key: PropKey) -> bool | None:
            self.probes += 1
            return False

    class _MockMiio:
        kind = TransportKind.MIIO_LAN

        def __init__(self) -> None:
            self.health = SimpleNamespace(connected=True)

        def is_device_offline_authoritative(self, _did: str) -> bool:
            return True

    cloud = _MockCloudOffline()
    miio = _MockMiio()
    hub = Hub(bus, SimpleNamespace(transports=[cloud, miio]))  # type: ignore[arg-type]
    hub.start()
    try:
        did = "845917354"
        bus.publish(
            topics.DEVICES,
            topics.DevicesEvent(
                TransportKind.CLOUD_HTTP,
                [DeviceInfo(did=did, model="jdjz.light.grf2", protocol="wifi", online=True)],
                origin=cloud,
            ),
        )
        bus.publish(
            topics.DEVICES,
            topics.DevicesEvent(
                TransportKind.MIIO_LAN,
                [DeviceInfo(did=did, model="jdjz.light.grf2", protocol="wifi", online=True)],
                origin=miio,
            ),
        )
        avails.clear()
        bus.publish(topics.AVAILABILITY, topics.AvailEvent(did, False, TransportKind.MIIO_LAN, origin=miio))
        task = hub._lan_verify_tasks.get(did)
        assert task is not None
        await task
        assert cloud.probes == 1
        assert hub.device(did).online is False
        assert any(ev[0] == did and ev[1] is False and ev[2] is TransportKind.MIIO_LAN for ev in avails)
    finally:
        hub.stop()
