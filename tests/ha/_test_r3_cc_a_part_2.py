# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_r3_cc_a' == '__init__' else _il.import_module('.test_r3_cc_a', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

# ---------------------------------------------------------------------------
# GitHub #117: loock.cateye.v01 sleepy Wi-Fi cloud_http startup + 600s poll
# ---------------------------------------------------------------------------


async def test_gh117_sleepy_wifi_cateye_initial_refresh_and_600s_cooldown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    did = "152479468"
    info = DeviceInfo(
        did=did,
        model="loock.cateye.v01",
        name="CatEye",
        urn="urn:miot-spec-v2:device:video-doorbell:0000A03A:loock-v01:1",
        protocol="wifi",
        online=True,
    )
    spec = SimpleNamespace(
        type=info.urn,
        services={"2": SimpleNamespace(name="video-doorbell"), "3": SimpleNamespace(name="battery")},
        iter_props=lambda: [
            SimpleNamespace(siid=3, piid=1, readable=True, urn=SimpleNamespace(name="battery-level")),
        ],
    )
    assert is_sleepy_or_passive_device(info, spec) is True
    assert _sleepy_wifi_cloud_pollable(info, [TransportKind.CLOUD_HTTP]) is True
    assert _sleepy_wifi_cloud_pollable(info, [TransportKind.XIAOMIHUB]) is False
    assert _sleepy_wifi_cloud_pollable(
        DeviceInfo(did="blt.3.x", model="loock.cateye.v01", protocol="wifi"),
        [TransportKind.CLOUD_HTTP],
    ) is False
    assert _sleepy_wifi_cloud_pollable(
        DeviceInfo(did="99", model="loock.lock.v1", protocol="ble"),
        [TransportKind.CLOUD_HTTP],
    ) is False

    cloud_http = SimpleNamespace(
        kind=TransportKind.CLOUD_HTTP,
        supports_push=False,
        health=SimpleNamespace(connected=True),
        can_reach=lambda _d: True,
    )
    cm_connected = False
    cm_pushed = False
    cloud_mqtt = SimpleNamespace(
        kind=TransportKind.CLOUD_MQTT,
        supports_push=True,
        health=SimpleNamespace(connected=False),
        has_push=lambda _d: cm_pushed,
        has_verified_push=lambda _d: cm_pushed,
    )

    refreshes: list[str] = []
    get_props_calls: list[list[Any]] = []
    recent_pushed = False

    async def _refresh(d: str) -> list[PropValue]:
        refreshes.append(d)
        return [PropValue(key=PropKey(d, 3, 1), value=80, code=0, source=TransportKind.CLOUD_HTTP)]

    async def _get_props(keys: list[Any]) -> list[PropValue]:
        get_props_calls.append(list(keys))
        return [PropValue(key=k, value=79, code=0, source=TransportKind.CLOUD_HTTP) for k in keys]

    t_mono = [1000.0]
    monkeypatch.setattr("custom_components.unihome.runtime.time.monotonic", lambda: t_mono[0])

    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt.excluded = set()
    rt._stopped = False
    rt._poll_interval = 60
    rt._poll_backoff = {}
    rt._sleepy_cloud_poll_at = {}
    rt._refreshed = set()
    rt._refreshing = {did}
    rt._refresh_failed_at = {}
    rt._init_sem = asyncio.Semaphore(4)
    rt.last_seen = {}
    rt.option = lambda _k, default=False: default
    rt._async_ensure_seeds = AsyncMock()
    rt._await_local_boot_ready = AsyncMock()
    rt._notify = lambda *_a: None
    rt._notify_props_batch = lambda *_a: None
    rt.supervisor = SimpleNamespace(reads=SimpleNamespace(mark_read=lambda _d: None))
    rt.stack = SimpleNamespace(
        transports=[cloud_http, cloud_mqtt],
        router=SimpleNamespace(
            has_recent_push=lambda _d: recent_pushed,
            is_push_active_for=lambda _t, _d: cm_connected,
        ),
    )
    rt.hub = SimpleNamespace(
        devices={did: info},
        device=lambda d: info if d == did else None,
        sources=lambda _d: [TransportKind.CLOUD_HTTP],
        spec_for=lambda d: spec if d == did else None,
        refresh=_refresh,
        get_props=_get_props,
    )

    # 1. Single startup _initial_refresh runs when cloud_http is available and no verified push exists
    await rt._initial_refresh(did)
    assert refreshes == [did]
    assert did in rt._refreshed
    assert rt._sleepy_cloud_poll_at[did] == 1000.0

    # 2. Periodic poll within 600s cooldown is skipped
    t_mono[0] = 1599.0
    assert await rt.async_poll_once() == 0
    assert get_props_calls == []

    # 3. After 600s cooldown expires, periodic poll runs once
    t_mono[0] = 1000.0 + _SLEEPY_CLOUD_POLL_INTERVAL_S
    assert await rt.async_poll_once() == 1
    assert len(get_props_calls) == 1
    assert rt._sleepy_cloud_poll_at[did] == 1600.0

    # 4. Skipped if cloud_http unavailable
    t_mono[0] += _SLEEPY_CLOUD_POLL_INTERVAL_S
    cloud_http.health.connected = False
    assert await rt.async_poll_once() == 0
    assert len(get_props_calls) == 1
    cloud_http.health.connected = True

    # 5. Skipped if verified cloud_mqtt push is active
    cloud_mqtt.health.connected = True
    cm_connected = True
    cm_pushed = True
    assert await rt.async_poll_once() == 0
    assert len(get_props_calls) == 1
    cm_connected = False
    cm_pushed = False
    cloud_mqtt.health.connected = False

    # 6. Skipped if backed off
    rt._poll_backoff[did] = (1, t_mono[0] + 120.0)
    assert await rt.async_poll_once() == 0
    assert len(get_props_calls) == 1
    rt._poll_backoff.clear()

    # 7. Skipped if pushed recently
    recent_pushed = True
    assert await rt.async_poll_once() == 0
    assert len(get_props_calls) == 1
    recent_pushed = False

    # 8. Also skipped during _initial_refresh when cloud_mqtt verified push is active
    refreshes.clear()
    rt._refreshed.clear()
    rt._refreshing.add(did)
    cloud_mqtt.health.connected = True
    cm_connected = True
    cm_pushed = True
    await rt._initial_refresh(did)
    assert refreshes == []
    assert did in rt._refreshed
