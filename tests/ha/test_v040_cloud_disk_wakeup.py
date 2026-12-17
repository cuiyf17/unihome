"""v0.4.0 regression tests for cloud push, sleepy device safety, disk wear, filters & spec cache."""
from __future__ import annotations

import asyncio
import json
import os
from types import MappingProxyType, SimpleNamespace
from typing import Any

import pytest

from custom_components.unihome.core import filters as flt
from custom_components.unihome.core import latency_store
from custom_components.unihome.core.cloud import CloudAccountManager, LiveCloudApi, _snapshot_sig
from custom_components.unihome.core.mesh_self_heal import MeshResetSelfHealer
from custom_components.unihome.core.supervisor import (
    ReadScheduler,
    Supervisor,
    is_sleepy_or_passive_device,
)
from unihome.core.bus import EventBus
from unihome.core.spec import SpecLoader, parse_spec
from unihome.core.types import DeviceInfo, PropKey, TransportKind
from unihome.transports.cloud.api import AuthError, CloudApi
from unihome.transports.cloud.http_transport import CloudHttpTransport
from unihome.transports.cloud.mqtt_transport import CloudMqttTransport
from unihome.transports.cloud.regions import CloudEndpoints


def _make_spec(urn: str, services: list[dict[str, Any]]) -> Any:
    return parse_spec({"type": urn, "services": services})


# ---------------------------------------------------------------------------
# 1. CloudMqttTransport push coverage, chunking & auth pause/retry
# ---------------------------------------------------------------------------


async def test_cloud_mqtt_has_push_defaults_and_auth_pause_resume() -> None:
    bus = EventBus()
    ep = CloudEndpoints.for_region("cn").with_overrides(mqtt_tls=False)
    created_kw: dict[str, Any] = {}

    class _FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            created_kw.update(kwargs)
            self.connected = False
            self.reconnect = True
            self.backoff_resets = 0
            self.stopped = 0
            self.started = 0
            self.backoff = SimpleNamespace(reset=self._reset_backoff)

        def _reset_backoff(self) -> None:
            self.backoff_resets += 1

        async def start(self) -> None:
            self.started += 1

        async def stop(self) -> None:
            self.stopped += 1

        def add_subscription(self, topic: str, qos: int = 0) -> None:
            pass

        async def subscribe_many(self, subs: dict[str, int]) -> None:
            pass

    calls = 0

    class _RevokedOAuth:
        client_id = "cid"
        device_id = "ha.dev1"
        endpoints = ep

        async def access_token(self, *, force_refresh: bool = False, failed_token: str | None = None) -> str:
            nonlocal calls
            calls += 1
            if force_refresh:
                raise AuthError("revoked refresh token")
            return "tok-1"

    auth_errors: list[BaseException] = []
    tr = CloudMqttTransport(
        bus,
        _RevokedOAuth(),
        endpoints=ep,
        initial_dids=["1001", "1002"],
        on_auth_error=auth_errors.append,
        client_factory=_FakeClient,
    )
    assert created_kw["subscribe_chunk"] == 48
    assert created_kw["ready_after_restore"] is True
    assert CloudHttpTransport.multi_device_batch is True

    await tr.start()
    assert tr.push_dids() == {"1001", "1002"}
    assert tr.has_push("1001") is False
    tr._on_connect()
    assert tr.has_push("1001") is True

    # First broker credential refusal resets backoff once for immediate retry
    tr._on_auth_failed()
    assert tr.client.backoff_resets == 1
    assert tr._force_refresh is True
    tr._on_auth_failed()
    assert tr.client.backoff_resets == 1  # only once per failure streak

    # force_refresh AuthError pauses reconnect spin until update_oauth()
    with pytest.raises(ConnectionError):
        await tr._credentials()
    assert tr.client.reconnect is False
    assert len(auth_errors) == 1
    tr._on_disconnect(ConnectionError("auth dead"))
    assert tr.health.state == "error"

    class _GoodOAuth:
        client_id = "cid"
        device_id = "ha.dev1"
        endpoints = ep

        async def access_token(self, *, force_refresh: bool = False) -> str:
            return "tok-2"

    await tr.update_oauth(_GoodOAuth())
    assert tr.client.reconnect is True
    assert tr.client.started == 2
    assert await tr._credentials() == ("cid", "tok-2")
    await tr.stop()


# ---------------------------------------------------------------------------
# 2. Sleepy/passive device detection & Supervisor / ReadScheduler / on_path_back
# ---------------------------------------------------------------------------


def test_is_sleepy_or_passive_device_and_read_scheduler_exclusions() -> None:
    ble_dev = DeviceInfo(did="blt.3.abc", model="miaomiaoce.sensor_ht.t2", name="TH", protocol="ble", online=False)
    lock_spec = _make_spec(
        "urn:miot-spec-v2:device:lock:0000A038:lumi-mcn01:1",
        [
            {"iid": 2, "type": "urn:miot-spec-v2:service:lock:00007855:lumi-mcn01:1", "properties": []},
            {"iid": 3, "type": "urn:miot-spec-v2:service:battery:00007805:lumi-mcn01:1", "properties": []},
        ],
    )
    lock_dev = DeviceInfo(did="lumi.lock1", model="lumi.lock.mcn01", name="Lock", protocol="zigbee", urn=lock_spec.type)
    switch_spec = _make_spec(
        "urn:miot-spec-v2:device:switch:0000A003:linju-sw0a01:1",
        [
            {
                "iid": 2,
                "type": "urn:miot-spec-v2:service:switch:0000780C:linju-sw0a01:1",
                "properties": [{"iid": 1, "type": "urn:miot-spec-v2:property:on:00000006:linju-sw0a01:1", "format": "bool", "access": ["read", "write"]}],
            }
        ],
    )
    switch_dev = DeviceInfo(did="1001", model="linju.switch.sw0a01", name="Switch", protocol="mesh", online=True)
    unreadable_hints = SimpleNamespace(unreadable=True)

    assert is_sleepy_or_passive_device(ble_dev, switch_spec) is True
    assert is_sleepy_or_passive_device(lock_dev, lock_spec) is True
    assert is_sleepy_or_passive_device(switch_dev, switch_spec) is False
    assert is_sleepy_or_passive_device(switch_dev, switch_spec, hints=unreadable_hints) is True

    devs = {"blt.3.abc": ble_dev, "lumi.lock1": lock_dev, "1001": switch_dev}
    specs = {"blt.3.abc": switch_spec, "lumi.lock1": lock_spec, "1001": switch_spec}
    rt = SimpleNamespace(
        hass=None,
        hub=SimpleNamespace(devices=devs, device=devs.get, spec_for=specs.get),
        excluded=set(),
        _notify=lambda *_a: None,
        _spawn=lambda *_a: None,
    )
    clk = [1000.0]
    sched = ReadScheduler(rt, clock=lambda: clk[0])
    assert sched._eligible("blt.3.abc") is False
    assert sched._eligible("lumi.lock1") is False
    assert sched._eligible("1001") is True

    # check_silence skips sleepy devices even when silent past silence_limit
    for d in devs:
        sched._last_push[d] = 100.0
    clk[0] = 5000.0
    sched._next_silence = 0.0
    quiet = sched.check_silence(devs.keys())
    assert quiet == ["1001"]

    # on_path_back reconciles non-sleepy watched DIDs on push-only CloudMqttTransport
    sup = Supervisor(rt, "unihome", clock=lambda: clk[0])
    queued: list[tuple[list[str], bool]] = []
    sup.reads.request_many = lambda dids, **_kw: queued.append((list(dids), bool(_kw.get("boot"))))  # type: ignore[method-assign]
    push_t = SimpleNamespace(
        kind=TransportKind.CLOUD_MQTT,
        can_reach=lambda _d: False,
        push_dids=lambda: {"blt.3.abc", "lumi.lock1", "1001"},
    )
    sup.on_path_back(push_t, boot=False)
    assert queued == [(["1001"], False)]


# ---------------------------------------------------------------------------
# 3. CloudApi.prop_get empty datasource=1 fallback to datasource=2
# ---------------------------------------------------------------------------


async def test_cloud_api_prop_get_empty_datasource1_falls_back_to_datasource2() -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    class _Api(CloudApi):
        path_prop_get = "/v2/miotspec/prop/get"
        path_prop_set = "/v2/miotspec/prop/set"
        path_action = "/v2/miotspec/action"

        async def device_list(self) -> list[DeviceInfo]:
            return []

        async def _call(self, path: str, payload: dict[str, Any]) -> Any:
            calls.append((path, dict(payload)))
            if payload.get("datasource") == 1:
                return {"code": 0, "result": []}
            return {"code": 0, "result": [{"did": "d1", "siid": 2, "piid": 1, "code": 0, "value": 42}]}

    api = _Api()
    res = await api.prop_get([PropKey("d1", 2, 1)], TransportKind.CLOUD_HTTP)
    assert len(calls) == 2
    assert calls[0][1]["datasource"] == 1
    assert calls[1][1]["datasource"] == 2
    assert res[0].code == 0 and res[0].value == 42

    # Explicit datasource=2 does not retry datasource=2 again
    calls.clear()
    res2 = await api.prop_get([PropKey("d2", 2, 1)], TransportKind.CLOUD_HTTP, datasource=2)
    assert len(calls) == 1
    assert calls[0][1]["datasource"] == 2
    assert res2[0].code != 0


# ---------------------------------------------------------------------------
# 4. MeshResetSelfHealer backoff, GATT cap, deduped saves, idle 0 scans, sleepy read skip
# ---------------------------------------------------------------------------


async def test_self_heal_backoff_gatt_cap_deduped_saves_and_idle_zero_scans(monkeypatch: pytest.MonkeyPatch) -> None:
    import custom_components.unihome.core.mesh_self_heal as msh

    mac = "AA:BB:CC:DD:EE:77"
    did = "990007777"
    dev = SimpleNamespace(
        did=did,
        mac=mac,
        model="linju.switch.sw0a01",
        name="Hall Switch",
        room="Hall",
        home="Home",
        protocol="ble_mesh",
        online=True,
        extra={"room": "Hall", "home": "Home"},
    )
    switch_spec = _make_spec(
        "urn:miot-spec-v2:device:switch:0000A003:linju-sw0a01:1",
        [{"iid": 2, "type": "urn:miot-spec-v2:service:switch:0000780C:linju-sw0a01:1", "properties": [{"iid": 1, "type": "urn:miot-spec-v2:property:on:00000006:linju-sw0a01:1", "format": "bool", "access": ["read", "write"]}]}],
    )
    ble_sleepy = DeviceInfo(did="blt.3.sleep", model="miaomiaoce.sensor_ht.t2", name="TH", protocol="ble")

    class _CountingStore:
        def __init__(self) -> None:
            self.data: dict[str, Any] | None = None
            self.loads = 0
            self.saves = 0

        async def async_load(self) -> dict[str, Any] | None:
            self.loads += 1
            return dict(self.data) if self.data is not None else None

        async def async_save(self, data: dict[str, Any]) -> None:
            self.saves += 1
            self.data = dict(data)

    store = _CountingStore()
    scan_calls = 0

    async def _rpc(ip: str, token: str, method: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        nonlocal scan_calls
        if method == "miIO.miot_scan_device":
            scan_calls += 1
        return {"result": []}

    class _FakeAcct:
        api = object()

        def devices(self) -> list[Any]:
            return [dev]

        def ble_mesh_keys(self) -> dict[str, dict[str, Any]]:
            return {
                did: {
                    "net_key": {"id": "00", "key": "11" * 16},
                    "app_key": {"id": "0000000000000000", "key": "22" * 16, "bind_id": "00"},
                    "iv_index": 1,
                    "pdid": 12261,
                    "mac": mac,
                }
            }

        async def async_refresh_devices_incremental(self, **_kw: Any) -> dict[str, Any]:
            return {"ok": True, "added_dids": [], "updated_key_dids": []}

    rt = SimpleNamespace(
        _stopped=False,
        account=_FakeAcct(),
        mesh_pool=SimpleNamespace(_clients={}, _candidates={}, state=None, _resolve_device_rssi_map=lambda **_k: {}),
        stack=SimpleNamespace(ble=None, transports=()),
        hub=SimpleNamespace(
            devices={did: dev, ble_sleepy.did: ble_sleepy},
            device=lambda d: {did: dev, ble_sleepy.did: ble_sleepy}.get(d),
            spec_for=lambda _d: switch_spec,
            get_props=lambda *_a, **_kw: asyncio.sleep(0, result=[]),
        ),
        excluded=set(),
        option=lambda k, default=None: [{"enabled": True, "name": "R1", "host": "198.51.100.1"}] if k == "ble_ssh_proxies" else default,
        ble_discovered_candidates=lambda: [],
        _spawn=lambda c: asyncio.create_task(c),
    )

    healer = MeshResetSelfHealer(rt, rpc_fn=_rpc, store=store, poll_delays=(0.0,), rescan_delay_s=0.0)
    await healer.async_load()
    await healer.async_save()
    assert store.saves == 0  # empty store load->save is a no-op

    # Healthy idle tick performs 0 gateway scans
    res_idle = await healer.async_check_and_heal(force=False)
    assert res_idle["ok"] is True
    assert scan_calls == 0

    # Sleepy BLE device skips _verify_live_read
    assert await healer._verify_live_read(ble_sleepy.did, switch_spec) is True

    # Exponential backoff + hard 5-attempt active GATT cap until fresh beacon
    gatt_attempts = 0

    async def _fail_prov(_self: Any, *_a: Any, **_kw: Any) -> tuple[None, str]:
        nonlocal gatt_attempts
        gatt_attempts += 1
        return None, ""

    monkeypatch.setattr(msh.MeshResetSelfHealer, "_try_mesh_v1_secure_provision", _fail_prov)
    healer.note_reset_detected(mac)
    await healer.async_save()
    assert store.saves == 1
    await healer.async_save()
    assert store.saves == 1  # identical payload skipped

    norm_mac = mac.lower()
    t_now = [1000.0]
    monkeypatch.setattr(msh.time, "monotonic", lambda: t_now[0])
    expected_waits = [60.0, 120.0, 300.0, 900.0, 1800.0]
    for i, wait_s in enumerate(expected_waits, start=1):
        await healer.async_check_and_heal(force=False)
        assert gatt_attempts == i
        assert healer._mac_cooldown_wait_s(norm_mac) == wait_s
        # Inside cooldown -> skipped
        t_now[0] += wait_s - 1.0
        await healer.async_check_and_heal(force=False)
        assert gatt_attempts == i
        t_now[0] += 2.0

    # 6th attempt blocked by hard GATT cap (5) even after cooldown expires
    await healer.async_check_and_heal(force=False)
    assert gatt_attempts == 5

    # Repeated passive beacon without reset_backoff=True preserves hard GATT cap (S4a#57)
    healer.note_reset_detected(mac)
    await healer.async_check_and_heal(force=False)
    assert gatt_attempts == 5

    # Explicit reset_backoff=True unlocks retry cap
    healer.note_reset_detected(mac, reset_backoff=True)
    await healer.async_check_and_heal(force=False)
    assert gatt_attempts == 6

    # forget_device prunes _mac_restore_locks
    healer._mac_restore_lock(norm_mac)
    assert norm_mac in healer._mac_restore_locks
    healer.forget_device(mac=mac)
    assert norm_mac not in healer._mac_restore_locks
    await healer.async_flush_save()


# ---------------------------------------------------------------------------
# 5. latency_store load -> save no-op
# ---------------------------------------------------------------------------


async def test_latency_store_load_populates_cache_so_immediate_save_is_noop() -> None:
    saves = 0

    class _Store:
        def __init__(self) -> None:
            self.data = {
                "seeds": {"1001": {"miio_lan": 5.0, "xiaomihub": 20.0}},
                "op_seeds": {"1001": {"miio_lan": {"read": 5.0}}},
                "saved_at": 1_700_000_000.0,
            }

        async def async_load(self) -> dict[str, Any]:
            return dict(self.data)

        async def async_save(self, payload: dict[str, Any]) -> None:
            nonlocal saves
            saves += 1
            self.data = dict(payload)

    store = _Store()
    hass = SimpleNamespace(data={latency_store._CACHE_KEY: [store, None, None, None]})
    seeded: dict[str, Any] = {}
    router = SimpleNamespace(
        seed_latencies=lambda s: seeded.update(s) or len(s),
        seed_op_latencies=lambda op: len(op),
        export_latency_seeds=lambda: {"1001": {"miio_lan": 6.2, "xiaomihub": 22.0}},  # within 2ms / 25%
        export_op_latency_seeds=lambda: {"1001": {"miio_lan": {"read": 6.0}}},
    )
    n = await latency_store.async_load_seeds(hass, router, ttl_s=0, now=1_700_000_100.0)
    assert n >= 1
    router.export_latency_seeds = lambda: {"1001": {"miio_lan": 5.8, "xiaomihub": 22.0}}
    router.export_op_latency_seeds = lambda: {"1001": {"miio_lan": {"read": 5.8}}}
    written = await latency_store.async_save_seeds(hass, router, include_op_seeds=True, saved_at=1_700_000_000.0)
    assert written == 0 and saves == 0


# ---------------------------------------------------------------------------
# 6. CompiledFilter parity & preview(include_dids=False)
# ---------------------------------------------------------------------------


def test_compiled_filter_parity_and_preview_include_dids() -> None:
    devs = [
        DeviceInfo(did="d1", model="m.light", name="L1", protocol="wifi", extra={"home": "H1", "room": "Living"}),
        DeviceInfo(did="d2", model="m.plug", name="P1", protocol="zigbee", extra={"home": "H1", "room": "Kitchen"}),
        DeviceInfo(did="d3", model="m.sensor", name="S1", protocol="ble", extra={"home": "H2", "room": "Living"}),
        DeviceInfo(did="d4", model="m.light", name="L2", protocol="mesh", extra={"home": "", "room": "Bedroom"}),
    ]
    cases = [
        flt.default_filters(),
        flt.normalize({"homes": ["H1"], "rooms": {"mode": "include", "items": ["Living"]}, "logic": "or"}),
        flt.normalize({
            "homes": ["H1"],
            "rooms": {"mode": "include", "items": ["Living", "Kitchen"]},
            "connection": {"mode": "include", "items": ["zigbee"]},
            "logic": "and",
        }),
        flt.normalize({
            "models": {"mode": "exclude", "items": ["m.plug"]},
            "devices": {"mode": "exclude", "items": ["d4"]},
            "logic": "or",
        }),
        flt.normalize({
            "rooms": {"mode": "exclude", "items": ["Living"]},
            "connection": {"mode": "exclude", "items": ["wifi"]},
            "logic": "and",
        }),
    ]
    for f in cases:
        cf = flt.compile_filters(f)
        for d in devs:
            assert cf.matches(d) is flt.matches(d, f)
        assert {d.did for d in devs if cf.matches(d)} == flt.included(devs, f)

    p_full = flt.preview(devs, cases[1])
    p_short = flt.preview(devs, cases[1], include_dids=False)
    assert "included_dids" in p_full
    assert p_short == {"total": p_full["total"], "included": p_full["included"], "excluded": p_full["excluded"]}


# ---------------------------------------------------------------------------
# 7. SpecLoader _trans LRU > 4 hit, MappingProxyType, index.json no-rewrite & cloud snapshot canon
# ---------------------------------------------------------------------------


async def test_spec_loader_trans_cap_64_index_utime_and_cloud_sig(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    trans_fetches: list[str] = []
    index_items = [{"model": "acme.light.v1", "type": "urn:miot-spec-v2:device:light:0000A001:acme-v1:1", "status": "released"}]

    class _Fetcher:
        async def fetch_instance(self, urn: str) -> dict[str, Any]:
            return {"type": urn, "services": []}

        async def fetch_index(self) -> list[dict[str, Any]]:
            return list(index_items)

        async def fetch_translations(self, urn: str) -> dict[str, dict[str, str]]:
            trans_fetches.append(urn)
            return {"zh_cn": {"service:002": f"灯-{urn.rsplit(':', 1)[-1]}"}}

    loader = SpecLoader(_Fetcher(), tmp_path, index_ttl=10.0)
    loader.patch_paths = ("a.json",)
    assert loader.patch_paths == ("a.json",)

    urns = [f"urn:miot-spec-v2:device:light:0000A001:m-{i}:1" for i in range(10)]
    for u in urns:
        raw = await loader.raw_translations(u)
        assert isinstance(raw, MappingProxyType)
    assert len(loader._trans) == 10  # > 4 stays cached in RAM

    # Re-reading urns[0] should NOT touch disk since cap is 64
    trans_fetches.clear()
    raw0 = await loader.raw_translations(urns[0])
    assert isinstance(raw0, MappingProxyType)
    assert trans_fetches == []

    # index.json with identical models refreshes mtime via os.utime without rewriting file
    await loader.urn_for_model("acme.light.v1")
    idx_path = tmp_path / "index.json"
    assert idx_path.is_file()
    old_inode = idx_path.stat().st_ino
    old_data = json.loads(idx_path.read_text(encoding="utf-8"))
    old_data["fetched_at"] = 1.0
    idx_path.write_text(json.dumps(old_data), encoding="utf-8")

    utime_calls: list[Any] = []
    orig_utime = os.utime

    def _spy_utime(path: Any, times: Any = None, **kw: Any) -> None:
        utime_calls.append(path)
        orig_utime(path, times, **kw)

    monkeypatch.setattr(os, "utime", _spy_utime)
    loader._index_loaded_at = None
    loader._index_disk_checked = False
    await loader._ensure_index()
    assert utime_calls == [idx_path]
    assert idx_path.stat().st_ino == old_inode

    # Cloud _snapshot_sig ignores device/home/scene order, fetched_at, and warnings; LiveCloudApi caches wrapper
    d_a = {"user_id": "u1", "fetched_at": 100.0, "warnings": ["w1"], "devices": [{"did": "d2"}, {"did": "d1"}], "homes": [{"id": "h2", "rooms": [{"id": "r2"}, {"id": "r1"}]}, {"id": "h1", "rooms": []}], "scenes": [{"id": "s2"}, {"id": "s1"}]}
    d_b = {"user_id": "u1", "fetched_at": 999.0, "warnings": ["w2"], "devices": [{"did": "d1"}, {"did": "d2"}], "homes": [{"id": "h1", "rooms": []}, {"id": "h2", "rooms": [{"id": "r1"}, {"id": "r2"}]}], "scenes": [{"id": "s1"}, {"id": "s2"}]}
    assert _snapshot_sig(d_a) == _snapshot_sig(d_b)

    class _DummyApi:
        async def ping(self) -> str:
            return "pong"

    acct = CloudAccountManager(None, store_factory=lambda _k: SimpleNamespace(async_load=lambda: None, async_save=lambda _d: None), restore=None)
    acct.api = _DummyApi()
    live = LiveCloudApi(acct)
    assert live.ping is live.ping
    assert await live.ping() == "pong"
