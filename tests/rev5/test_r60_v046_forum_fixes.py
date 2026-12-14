"""Regression tests for Hassbian #311 (linp.sensor_occupy.hb01) and #313 (post-v0.3.6 login freeze)."""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_ROOT / "tests" / "ha" / "stubs"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from custom_components.unihome._util import get_device_by_did  # noqa: E402
from custom_components.unihome.const import DOMAIN  # noqa: E402
from custom_components.unihome.core.cloud import _snapshot_sig  # noqa: E402
from custom_components.unihome.runtime import UniHomeRuntime  # noqa: E402
from custom_components.unihome.services import _get_property, _renew_devices  # noqa: E402
from unihome.ble.sources import BleakSource  # noqa: E402
from unihome.core.bus import EventBus  # noqa: E402
from unihome.core.spec import HttpSpecFetcher, SpecLoader  # noqa: E402
from unihome.core.types import DeviceInfo, PropKey, PropValue, TransportKind  # noqa: E402
from unihome.router.router import TransportRouter  # noqa: E402
from unihome.transports.cloud.account import CloudAccount  # noqa: E402
from unihome.transports.cloud.mqtt_transport import CloudMqttTransport  # noqa: E402
from unihome.transports.gateway_root.mqtt_bridge import (  # noqa: E402
    CODE_NO_VALUE,
    GatewayRootConfig,
    GatewayRootTransport,
    MqttBridge,
)


class _FakePropSpec:
    def __init__(self, siid: int, piid: int, *, readable: bool = True) -> None:
        self.siid = siid
        self.piid = piid
        self.readable = readable


class _FakeSpec:
    def __init__(self, props: list[_FakePropSpec]) -> None:
        self._props = props

    def iter_props(self) -> list[_FakePropSpec]:
        return list(self._props)


class _DummyGwTransport:
    kind = TransportKind.GATEWAY_ROOT
    supports_push = True

    def __init__(self, pushed_keys: set[tuple[int, int]], *, can_reach: bool = True) -> None:
        self._pushed_keys = pushed_keys
        self._can_reach = can_reach
        self._stale_keys: set[tuple[int, int]] = set()
        self.get_props_calls: list[list[PropKey]] = []

    def can_reach(self, did: str) -> bool:
        return self._can_reach

    def has_push(self, did: str) -> bool:
        return bool(self._pushed_keys)

    def is_push_only_read(self, did: str) -> bool:
        return True

    def has_pushed_key(self, did: str, siid: int, piid: int) -> bool:
        return (siid, piid) in self._pushed_keys

    async def get_props(self, keys: list[PropKey]) -> list[PropValue]:
        self.get_props_calls.append(list(keys))
        return [
            PropValue(
                key=k,
                value=100 if (k.siid, k.piid) in self._pushed_keys and (k.siid, k.piid) not in self._stale_keys else None,
                code=0
                if (k.siid, k.piid) in self._pushed_keys and (k.siid, k.piid) not in self._stale_keys
                else CODE_NO_VALUE,
                source=self.kind,
            )
            for k in keys
        ]


class _DummyCloudTransport:
    kind = TransportKind.CLOUD_HTTP
    supports_push = False

    def __init__(self, values: dict[tuple[int, int], tuple[int, object]]) -> None:
        self._values = values
        self.get_props_calls: list[list[PropKey]] = []

    def can_reach(self, did: str) -> bool:
        return True

    async def get_props(self, keys: list[PropKey]) -> list[PropValue]:
        self.get_props_calls.append(list(keys))
        out: list[PropValue] = []
        for k in keys:
            code, val = self._values.get((k.siid, k.piid), (-4001, None))
            out.append(PropValue(key=k, value=val, code=code, source=self.kind))
        return out


@pytest.mark.asyncio
async def test_gateway_root_tracks_per_key_pushes_and_skips_fake_rtt() -> None:
    bus = EventBus()
    did = "1161972700"
    gw_dev = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", protocol="wifi")
    hb01 = DeviceInfo(did=did, model="linp.sensor_occupy.hb01", parent_did="gw1", protocol="ble_mesh")
    cfg = GatewayRootConfig(host="10.0.0.10", gateway_did="gw1", devices=[gw_dev, hb01], cache_ttl=30.0)
    bridge = MqttBridge(bus, MagicMock(), cfg)
    bridge.connected = True
    transport = GatewayRootTransport(bus, cfg, bridge=bridge)
    transport.health.connected = True

    bridge._emit_prop(PropValue(key=PropKey(did, 2, 5), value=32, code=0, source=TransportKind.GATEWAY_ROOT), from_push=True)

    assert transport.has_push(did) is True
    assert transport.is_push_only_read(did) is True
    assert transport.has_pushed_key(did, 2, 5) is True
    assert transport.has_pushed_key(did, 2, 1) is False

    miss_res = await transport.get_props([PropKey(did, 2, 1)])
    assert len(miss_res) == 1
    assert miss_res[0].code == CODE_NO_VALUE
    assert did not in transport._last_op_rtt_ms

    bridge._mark_offline(did)
    assert transport.has_pushed_key(did, 2, 5) is False


@pytest.mark.asyncio
async def test_router_per_key_unpushed_falls_through_without_arming_cloud_miss() -> None:
    did = "1161972700"
    gw = _DummyGwTransport(pushed_keys={(2, 5)})
    cloud = _DummyCloudTransport(values={(2, 1): (0, 1), (2, 5): (0, 32)})
    bus = EventBus()
    router = TransportRouter([gw, cloud], bus)

    res1 = await router.get_props([PropKey(did, 2, 1)])
    assert [(r.code, r.value, r.source) for r in res1] == [(0, 1, TransportKind.CLOUD_HTTP)]
    assert did not in router._cloud_miss

    cloud._values[(2, 1)] = (0, 0)
    res2 = await router.get_props([PropKey(did, 2, 1)])
    assert [(r.code, r.value, r.source) for r in res2] == [(0, 0, TransportKind.CLOUD_HTTP)]
    assert len(cloud.get_props_calls) == 2

    # Mixed missing keys (previously pushed-but-expired (2, 5) + unpushed (2, 1)) also bypass _cloud_miss.
    gw._stale_keys.add((2, 5))
    res3 = await router.get_props([PropKey(did, 2, 1), PropKey(did, 2, 5)])
    assert [(r.code, r.value) for r in res3] == [(0, 0), (0, 32)]
    assert did not in router._cloud_miss


@pytest.mark.asyncio
async def test_cloud_mqtt_tracks_and_clears_pushed_keys() -> None:
    bus = EventBus()
    oauth = SimpleNamespace(endpoints=SimpleNamespace(mqtt_host="m.test", mqtt_port=1883, mqtt_tls=False), device_id="d1")
    cm = CloudMqttTransport(bus, oauth, client_factory=MagicMock(return_value=SimpleNamespace(unsubscribe=AsyncMock())))
    cm.health.connected = True
    cm._watched.add("did-1")

    cm._prop("did-1", 2, 5, 10)
    assert cm.has_pushed_key("did-1", 2, 5) is True
    assert cm.has_pushed_key("did-1", 2, 1) is False

    await cm.unwatch("did-1")
    assert cm.has_pushed_key("did-1", 2, 5) is False

    cm._watched.add("did-1")
    cm._prop("did-1", 2, 1, 1)
    assert cm.has_pushed_key("did-1", 2, 1) is True
    cm._on_disconnect(None)
    assert cm.has_pushed_key("did-1", 2, 1) is False


@pytest.mark.asyncio
async def test_poll_once_polls_unpushed_keys_for_push_only_local_device_even_with_fresh_push() -> None:
    did = "1161972700"
    gw = _DummyGwTransport(pushed_keys={(2, 5)})
    router = TransportRouter([gw], EventBus())

    spec = _FakeSpec([_FakePropSpec(2, 1), _FakePropSpec(2, 5)])
    get_props_mock = AsyncMock(
        return_value=[PropValue(key=PropKey(did, 2, 1), value=1, code=0, source=TransportKind.CLOUD_HTTP)]
    )
    notified: list[tuple[str, list[tuple[int, int]]]] = []

    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt.excluded = set()
    rt._poll_interval = 60
    rt.last_seen = {did: time.time()}
    rt.stack = SimpleNamespace(transports=[gw], router=router)
    rt.hub = SimpleNamespace(
        devices={did: DeviceInfo(did=did, model="linp.sensor_occupy.hb01", protocol="ble_mesh")},
        sources=lambda d: [TransportKind.GATEWAY_ROOT, TransportKind.CLOUD_HTTP],
        spec_for=lambda d: spec,
        get_props=get_props_mock,
    )
    rt._meter_keys = lambda d: []
    rt._notify_props_batch = lambda d, pairs: notified.append((d, list(pairs)))

    await rt.async_poll_once()

    assert get_props_mock.await_count == 1
    polled_keys = get_props_mock.await_args.args[0]
    assert [(k.siid, k.piid) for k in polled_keys] == [(2, 1)]
    assert notified == [(did, [(2, 1)])]

    # Second immediate call within poll interval is throttled by _unpushed_poll_at.
    await rt.async_poll_once()
    assert get_props_mock.await_count == 1

    # Dropping the device forgets its throttle entry cleanly.
    rt.hass = SimpleNamespace()
    rt._lookup_ha_device = lambda *a, **k: None
    rt.manager = SimpleNamespace(forget=lambda d: ())
    rt._refreshed = set()
    rt._refreshing = set()
    rt._refresh_failed_at = {}
    rt.hub.device = lambda d: rt.hub.devices.get(d)
    with patch("homeassistant.helpers.device_registry.async_get", return_value=SimpleNamespace()):
        await rt.async_drop_device(did)
    assert did not in (rt._unpushed_poll_at or {})


@pytest.mark.asyncio
async def test_get_property_service_notifies_runtime_on_success() -> None:
    notified: list[tuple[str, str, object]] = []
    did = "1161972700"
    rt = SimpleNamespace(
        hub=SimpleNamespace(
            devices={did: DeviceInfo(did=did, model="linp.sensor_occupy.hb01")},
            device=lambda d: DeviceInfo(did=d, model="linp.sensor_occupy.hb01"),
            spec_for=lambda d: None,
            get_props=AsyncMock(return_value=[PropValue(key=PropKey(did, 2, 1), value=1, code=0, source=TransportKind.CLOUD_HTTP)]),
        ),
        _notify=lambda d, kind, payload: notified.append((d, kind, payload)),
    )
    hass = SimpleNamespace()
    call = SimpleNamespace(data={"did": did, "siid": 2, "piid": 1}, context=SimpleNamespace(user_id=None))

    with patch("custom_components.unihome.services.get_runtime", return_value=rt):
        res = await _get_property(hass, call)

    assert res["code"] == 0
    assert res["value"] == 1
    assert notified == [(did, "prop", (2, 1))]


@pytest.mark.asyncio
async def test_spec_fetcher_offloads_index_decode_and_compacts_models(tmp_path) -> None:
    payload = {
        "instances": [
            {"model": "xiaomi.light.a", "type": "urn:miot-spec-v2:device:light:0000A001:xiaomi-a:1", "version": 1, "status": "released"},
            {"model": "xiaomi.light.a", "type": "urn:miot-spec-v2:device:light:0000A001:xiaomi-a:2", "version": 2, "status": "released"},
            {"model": "xiaomi.light.a", "type": "urn:miot-spec-v2:device:light:0000A001:xiaomi-a:3", "version": 3, "status": "developing"},
        ]
    }
    raw_bytes = json.dumps(payload).encode("utf-8")

    class _Resp:
        def raise_for_status(self) -> None:
            pass

        async def read(self) -> bytes:
            return raw_bytes

        async def __aenter__(self) -> _Resp:
            return self

        async def __aexit__(self, *args: object) -> bool:
            return False

    class _Session:
        def get(self, *args: object, **kwargs: object) -> _Resp:
            return _Resp()

    fetcher = HttpSpecFetcher(_Session())
    loader = SpecLoader(cache_dir=tmp_path, fetcher=fetcher)
    await loader._ensure_index()

    assert loader._model_urn["xiaomi.light.a"] == "urn:miot-spec-v2:device:light:0000A001:xiaomi-a:2"
    written = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    assert written["models"] == {"xiaomi.light.a": "urn:miot-spec-v2:device:light:0000A001:xiaomi-a:2"}


@pytest.mark.asyncio
async def test_sync_account_bindkeys_respects_budget_without_hanging() -> None:
    devs = [
        DeviceInfo(did="ble.1", name="b1", model="m1", mac="11:22:33:44:55:01", protocol="ble"),
        DeviceInfo(did="ble.2", name="b2", model="m2", mac="11:22:33:44:55:02", protocol="ble"),
        DeviceInfo(did="ble.3", name="b3", model="m3", mac="11:22:33:44:55:03", protocol="ble"),
    ]

    async def _ble_bindkey(did: str, pdid: int = 0) -> str:
        if did in ("ble.1", "ble.2"):
            return f"key-{did}"
        await asyncio.sleep(5.0)
        return f"key-{did}"

    api = SimpleNamespace(
        style="oauth",
        account_uid=lambda: "1001",
        device_list=AsyncMock(return_value=devs),
        get_homes=AsyncMock(return_value=[]),
        ble_bindkey=_ble_bindkey,
    )
    acc = CloudAccount(api, region="cn", device_id="dev1", want_central_cert=False)
    snap = await asyncio.wait_for(acc.sync_account(bindkey_budget_s=0.05), timeout=1.0)

    assert snap.ble_bindkeys["ble.1"] == "key-ble.1"
    assert snap.ble_bindkeys["ble.2"] == "key-ble.2"
    assert "ble.3" not in snap.ble_bindkeys
    assert any("ble bindkeys partial" in w for w in snap.warnings)


@pytest.mark.asyncio
async def test_bleak_source_falls_back_from_passive_error_on_linux() -> None:
    calls: list[dict[str, object]] = []

    class _FakeScanner:
        def __init__(self, **kw: object) -> None:
            calls.append(kw)
            self._kw = kw

        async def start(self) -> None:
            if self._kw.get("scanning_mode") == "passive":
                raise RuntimeError("BlueZ or_pattern passive scan not supported")

        async def stop(self) -> None:
            pass

    src = BleakSource(MagicMock(), scanner_factory=_FakeScanner)
    with patch("unihome.ble.sources.sys.platform", "linux"):
        await src.start()
        try:
            assert src.running is True
            assert len(calls) == 2
            assert calls[0].get("scanning_mode") == "passive"
            assert "scanning_mode" not in calls[1]
        finally:
            await src.stop()


@pytest.mark.asyncio
async def test_runtime_stop_is_bounded_and_on_auth_ok_skips_during_reload() -> None:
    spawned: list[object] = []

    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt._STOP_TIMEOUT_S = 0.05
    rt._stopped = False
    rt.reload_scheduled = True
    rt.reauth_started = True
    rt.supervisor = SimpleNamespace(issues=SimpleNamespace(clear=MagicMock(), clear_all=MagicMock()), stop=MagicMock())
    rt.invalidate_ble_cache = lambda: None
    rt._spawn = lambda c: spawned.append(c)

    rt._on_auth_ok()
    assert spawned == []

    async def _hang() -> None:
        await asyncio.sleep(10.0)

    rt._poll_task = None
    rt._unsubs = []
    rt.logs = SimpleNamespace(listeners=set())
    rt._flush_handle = None
    rt._sample_handle = None
    rt._poll_backoff = {}
    rt._meter_poll_at = {}
    rt._unpushed_poll_at = {}
    rt._dirty = set()
    rt._panel_subs = set()
    rt._listeners = {}
    rt._tasks = set()
    rt._esphome_bridge = None
    rt.hass = None
    rt.notices = SimpleNamespace(async_stop=AsyncMock())
    rt.sgcc = SimpleNamespace(async_close=AsyncMock())
    rt.light_groups = SimpleNamespace(async_stop=_hang)
    rt.stack = SimpleNamespace(stop=AsyncMock(), router=None)
    rt.account = SimpleNamespace(async_close=AsyncMock())
    rt.stop_ble_mesh_self_heal_watchdog = lambda: None

    await asyncio.wait_for(rt.async_stop(), timeout=1.0)
    rt.stack.stop.assert_awaited_once()


def test_get_device_by_did_uses_ha_index_without_scanning_devices() -> None:
    target = SimpleNamespace(identifiers={(DOMAIN, "d1")}, config_entries={"e1"})

    class FakeHAReg:
        __module__ = "homeassistant.helpers.device_registry"

        def __init__(self) -> None:
            self.called_fast = 0

        @property
        def devices(self) -> dict[str, object]:
            raise AssertionError("should not linearly scan dev_reg.devices on HA registry")

        def async_get_device(self, *, identifiers=None):
            self.called_fast += 1
            if (DOMAIN, "d1") in (identifiers or set()):
                return target
            return None

    reg = FakeHAReg()
    assert get_device_by_did(reg, "d1", "e1") is target
    assert get_device_by_did(reg, "d1", "other-entry") is target
    assert get_device_by_did(reg, "missing", "e1") is None
    assert reg.called_fast == 3


def test_snapshot_sig_is_deterministic() -> None:
    a = {"devices": [{"did": "2", "b": 1, "a": 2}, {"did": "1"}], "fetched_at": 100}
    b = {"devices": [{"did": "1"}, {"did": "2", "a": 2, "b": 1}], "fetched_at": 200}
    assert _snapshot_sig(a) == _snapshot_sig(b)


@pytest.mark.asyncio
async def test_renew_devices_uses_async_locked_reload() -> None:
    scheduled: list[object] = []

    def _create_task(coro: object) -> MagicMock:
        scheduled.append(coro)
        if asyncio.iscoroutine(coro):
            coro.close()
        return MagicMock()

    rt = SimpleNamespace(
        account=SimpleNamespace(logged_in=True, async_renew=AsyncMock(return_value={"devices": 1, "rooms": []})),
        reload_scheduled=False,
        entry=SimpleNamespace(entry_id="entry-1"),
    )
    hass = SimpleNamespace(async_create_task=_create_task, config_entries=SimpleNamespace(async_reload=AsyncMock()))
    call = SimpleNamespace(data={}, context=SimpleNamespace(user_id=None))
    locked_mock = AsyncMock()

    with (
        patch("custom_components.unihome.services.get_runtime", return_value=rt),
        patch("custom_components.unihome.async_locked_reload", locked_mock),
    ):
        res = await _renew_devices(hass, call)

    assert res["devices"] == 1
    assert rt.reload_scheduled is True
    assert len(scheduled) == 1
    locked_mock.assert_called_once_with(hass, "entry-1")
