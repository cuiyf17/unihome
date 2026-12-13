"""Regression tests for v0.4.0 ecosystems, bridges, and LAN platform optimizations."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import socket
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest

from unihome.core.bus import EventBus
from unihome.core.types import DeviceInfo, PropKey, PropValue


@pytest.mark.asyncio
async def test_gree_offline_uses_devices_and_start_nonblocking_on_slow_unit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unihome.platforms.gree import GreeConfig, GreeLanClient, GreeTransport

    bus = EventBus()
    tr = GreeTransport(
        bus,
        [GreeConfig(host="192.0.2.10", mac="aabbccddeeff", timeout=5.0)],
    )
    devs = list(tr._devices.values())
    assert len(devs) == 1
    primary = devs[0]
    client = primary.meta["client"]
    closed: list[bool] = []

    async def fake_close(self: Any) -> None:
        if self is client:
            closed.append(True)

    monkeypatch.setattr(GreeLanClient, "close", fake_close)
    sib = tr._register_device(
        DeviceInfo(did="gree:112233445566", model="gree.ac", name="Sub"),
        meta={"client": client, "target_mac": "112233445566", "is_sub": True},
    )
    primary.online = False
    sib.online = True
    await tr._on_device_offline(primary)
    assert closed == []

    sib.online = False
    await tr._on_device_offline(primary)
    assert closed == [True]

    # Slow/offline client connect must not block start() past its bounded wait budget.
    tr2 = GreeTransport(
        EventBus(),
        [GreeConfig(host="192.0.2.11", mac="001122334455", timeout=5.0)],
    )
    slow_client = next(iter(tr2._devices.values())).meta["client"]

    async def slow_connect(self: Any) -> None:
        if self is slow_client:
            await asyncio.sleep(5.0)

    monkeypatch.setattr(GreeLanClient, "connect", slow_connect)
    monkeypatch.setattr(GreeLanClient, "close", fake_close)
    t0 = asyncio.get_running_loop().time()
    await tr2.start()
    elapsed = asyncio.get_running_loop().time() - t0
    try:
        assert elapsed < 1.5
    finally:
        await tr2.stop()


@pytest.mark.asyncio
async def test_lan_common_no_double_poll_concurrent_set_props_rtt_and_bcast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unihome.platforms import _lan_common as lc
    from unihome.platforms._lan_common import BaseLanPlatformTransport, ipv4_broadcast_addrs

    monkeypatch.setattr(lc, "_BCAST_CACHE", None)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("blocking getaddrinfo called")),
    )
    bcasts = ipv4_broadcast_addrs()
    assert "255.255.255.255" in bcasts

    now = 100.0
    polls: list[str] = []
    in_flight = 0
    max_in_flight = 0
    both_entered = asyncio.Event()

    class _ConcurrentLan(BaseLanPlatformTransport):
        platform_name = "testlan"

        def __init__(self, bus: EventBus) -> None:
            super().__init__(
                bus,
                instance_id="testlan:1",
                poll_interval=30.0,
                post_write_readback_delay=0.05,
                clock=lambda: now,
            )
            self.d1 = self._register_device(DeviceInfo(did="tl_1", model="m", name="D1"))
            self.d2 = self._register_device(DeviceInfo(did="tl_2", model="m", name="D2"))

        async def _poll_device(self, dev: Any) -> None:
            polls.append(dev.info.did)
            self._apply_reported(dev, {(2, 1): False})

        async def _write_props(self, dev: Any, items: list[PropValue]) -> dict[tuple[int, int], int | None]:
            nonlocal in_flight, max_in_flight, now
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            if in_flight >= 2:
                both_entered.set()
            with pytest.MonkeyPatch.context():
                try:
                    await asyncio.wait_for(both_entered.wait(), timeout=0.5)
                finally:
                    in_flight -= 1
            now += 0.025 if dev.info.did == "tl_1" else 0.01
            return {(pv.key.siid, pv.key.piid): 0 for pv in items}

    tr = _ConcurrentLan(EventBus())
    await tr.start()
    try:
        await asyncio.sleep(0.03)
        polls_before = len(polls)
        res = await tr.set_props(
            [
                PropValue(PropKey("tl_1", 2, 1), True),
                PropValue(PropKey("tl_2", 2, 1), True),
            ]
        )
        assert [r.code for r in res] == [0, 0]
        assert max_in_flight == 2
        await asyncio.sleep(0.12)
        # Exactly one readback per device (no immediate double-poll from _wake_poller).
        assert polls[polls_before:].count("tl_1") == 1
        assert polls[polls_before:].count("tl_2") == 1

        # RTT overwrites cleanly on subsequent operations instead of sticking on first value.
        first_rtt = tr._last_op_rtt_ms["tl_1"]
        now_shift = [0.05]

        async def _write_slower(dev: Any, items: list[PropValue]) -> dict[tuple[int, int], int | None]:
            nonlocal now
            now += now_shift[0]
            return {(pv.key.siid, pv.key.piid): 0 for pv in items}

        tr._write_props = _write_slower  # type: ignore[method-assign]
        await tr.set_props([PropValue(PropKey("tl_1", 2, 1), False)])
        assert tr._last_op_rtt_ms["tl_1"] != first_rtt
        assert tr._last_op_rtt_ms["tl_1"] == pytest.approx(50.0, rel=0.05)

        # OFF & unchanged cap rises to 240s when poll_interval >= 2.0.
        assert tr._max_off_idle_poll == pytest.approx(240.0)
    finally:
        await tr.stop()


@pytest.mark.asyncio
async def test_hue_sse_poll_backoff_next_poll_at_and_skip_readback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unihome.platforms.hue.client import HueBridgeClient, HueConfig
    from unihome.platforms.hue.transport import HueTransport

    now = 500.0
    tr = HueTransport(
        EventBus(),
        [HueConfig(host="192.0.2.50", key="hue-key", bridge_id="b1")],
        clock=lambda: now,
    )
    _cfg, client = tr._bridges[0]

    async def fake_get_lights(_self: Any) -> list[dict[str, Any]]:
        return [{"id": "light-1", "type": "light", "on": {"on": True}, "metadata": {"name": "Lamp"}}]

    monkeypatch.setattr(HueBridgeClient, "get_lights", fake_get_lights)
    monkeypatch.setattr(HueBridgeClient, "start_eventstream", lambda _self, _cb: None)
    client._sse_task = asyncio.get_running_loop().create_task(asyncio.sleep(10.0))  # type: ignore[attr-defined]
    tr._started = True
    try:
        await tr._run_poll_cycle()
        _streak, next_sync_at = tr._bridge_sync[0]
        assert next_sync_at >= now + 300.0
        dev = next(iter(tr._devices.values()))
        assert dev.next_poll_at >= now + 300.0
        dev.pending[(2, 1)] = (False, now + 6.0)
        assert tr._should_schedule_readback(dev) is False
    finally:
        if client._sse_task is not None:
            client._sse_task.cancel()
            await asyncio.gather(client._sse_task, return_exceptions=True)
        await tr.stop()


@pytest.mark.asyncio
async def test_zhonghong_adaptive_idle_backoff_and_reset_on_cmd_or_push() -> None:
    from unihome.platforms.zhonghong import protocol as P
    from unihome.platforms.zhonghong.client import ZhongHongClient, ZhongHongConfig

    now = 10.0
    client = ZhongHongClient(
        ZhongHongConfig(host="192.0.2.60", gateway_addr=1, probe_interval=3.0),
        on_frame=lambda _f: None,
        clock=lambda: now,
    )
    # 2 units both OFF (byte 2 == 0x00) -> ST_ALL repeated 3+ unchanged cycles backs off to 30s.
    payload_off = bytes([1, 1, 0x00, 26, 0x01, 0x02, 24, 0, 0, 0, 1, 2, 0x00, 26, 0x01, 0x02, 24, 0, 0, 0])
    f_all_off = P.Frame(gateway=1, function=P.FN_STATUS, control=P.ST_ALL, count=2, payload=payload_off)

    client._deliver_frames([f_all_off])  # populates unit states
    assert client._effective_interval(3.0) == pytest.approx(3.0)
    for _ in range(6):
        client._deliver_frames([f_all_off])
    assert client._effective_interval(3.0) == pytest.approx(30.0)

    # Push frame turning unit ON (byte 2 == 0x01) immediately resets backoff.
    payload_on = bytes([1, 1, 0x01, 26, 0x01, 0x02, 24, 0, 0, 0, 1, 2, 0x00, 26, 0x01, 0x02, 24, 0, 0, 0])
    client._deliver_frames([P.Frame(gateway=1, function=P.FN_STATUS, control=P.ST_ALL, count=2, payload=payload_on)])
    assert client._idle_unchanged == 0
    assert client._effective_interval(3.0) == pytest.approx(3.0)

    # Back off again with all OFF, then verify send_command resets immediately.
    client._deliver_frames([f_all_off])
    for _ in range(6):
        client._deliver_frames([f_all_off])
    assert client._effective_interval(3.0) == pytest.approx(30.0)
    client.connected = True
    client._writer = SimpleNamespace(is_closing=lambda: False)  # type: ignore[assignment]

    async def fake_send_cmd(_frame: bytes) -> float:
        client._deliver_frames([P.Frame(gateway=1, function=P.FN_POWER, control=1, count=1, payload=b"\x01\x01")])
        return now

    client._send_command_frame = fake_send_cmd  # type: ignore[method-assign]
    await client.send_command(P.FN_POWER, 1, 1, 1)
    assert client._idle_unchanged == 0
    assert client._effective_interval(3.0) == pytest.approx(3.0)


@pytest.mark.asyncio
async def test_tplink_combined_kasa_query_and_per_request_timeouts() -> None:
    from unihome.platforms.shelly.client import ShellyConfig, ShellyLanClient
    from unihome.platforms.tplink import protocol as TP
    from unihome.platforms.tplink.client import TpLinkConfig, TpLinkLanClient

    calls: list[dict[str, Any]] = []

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw = await TP.read_tcp_frame(reader)
            cmd = TP.decode_json_response(raw)
            calls.append(cmd)
            resp: dict[str, Any] = {}
            if "system" in cmd and "get_sysinfo" in cmd["system"]:
                resp["system"] = {
                    "get_sysinfo": {
                        "err_code": 0,
                        "model": "KP115(US)",
                        "mac": "50:C7:BF:AA:BB:CC",
                        "alias": "Combined Plug",
                        "feature": "TIM:ENE",
                        "relay_state": 1,
                    }
                }
            if "emeter" in cmd and "get_realtime" in cmd["emeter"]:
                resp["emeter"] = {
                    "get_realtime": {"err_code": 0, "power_mw": 512000, "voltage_mv": 230000}
                }
            writer.write(TP.pack_tcp_frame(TP.encode_json_command(resp)))
            await writer.drain()
        finally:
            writer.close()

    srv = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    try:
        client = TpLinkLanClient(TpLinkConfig(host="127.0.0.1", port=port))
        st = await client.query_status()
        assert len(calls) == 1
        assert "system" in calls[0] and "emeter" in calls[0]
        assert st["emeter"]["power_mw"] == 512000
    finally:
        srv.close()
        await srv.wait_closed()

    # Shelly and TP-Link KLAP pass per-request aiohttp.ClientTimeout
    recorded_timeouts: list[Any] = []

    class _FakeResp:
        status = 200
        headers: dict[str, str] = {}
        cookies: dict[str, Any] = {}

        def __init__(self, body: bytes = b'{"ok": true}') -> None:
            self._body = body

        async def __aenter__(self) -> _FakeResp:
            return self

        async def __aexit__(self, *_a: Any) -> None:
            return None

        async def json(self, **_kw: Any) -> Any:
            return json.loads(self._body.decode("utf-8"))

        async def text(self) -> str:
            return self._body.decode("utf-8")

        async def read(self) -> bytes:
            return self._body

    class _FakeSess:
        closed = False

        def request(self, _method: str, _url: str, **kwargs: Any) -> _FakeResp:
            recorded_timeouts.append(kwargs.get("timeout"))
            return _FakeResp()

        def post(self, _url: str, **kwargs: Any) -> _FakeResp:
            recorded_timeouts.append(kwargs.get("timeout"))
            return _FakeResp(b"\x00" * 16)

    sh = ShellyLanClient(ShellyConfig(host="192.0.2.80", timeout=2.5), session=_FakeSess())  # type: ignore[arg-type]
    await sh._request_json("GET", "/shelly")
    assert len(recorded_timeouts) == 1
    assert isinstance(recorded_timeouts[0], aiohttp.ClientTimeout)
    assert recorded_timeouts[0].total == pytest.approx(2.5)

    tp = TpLinkLanClient(
        TpLinkConfig(host="192.0.2.81", username="u", password="p", protocol="klap", timeout=3.5),
        session=_FakeSess(),  # type: ignore[arg-type]
    )
    tp._klap_session = SimpleNamespace(  # type: ignore[assignment]
        session_id="sid1",
        encrypt=lambda b: (b, 1),
        decrypt=lambda b, seq=1: b'{"error_code": 0}',
    )
    await tp._send_klap({"method": "get_device_info"})
    assert len(recorded_timeouts) == 2
    assert isinstance(recorded_timeouts[1], aiohttp.ClientTimeout)
    assert recorded_timeouts[1].total == pytest.approx(3.5)


@pytest.mark.asyncio
async def test_sgcc_unchanged_sync_skips_history_rewrite_and_unrecorded_attrs(tmp_path: Path) -> None:
    from custom_components.unihome.ecosystems.sgcc_hub import SgccHub
    from custom_components.unihome.ecosystems.sgcc_sensor import UniHomeSgccSensor
    from unihome.platforms.sgcc.statistics import build_usage_statistics

    yday = (dt.date.today() - dt.timedelta(days=1)).isoformat()
    ym = yday[:7].replace("-", "")

    class _FakeApi:
        cooldown_until = 0.0

        def connect(self) -> None:
            return None

        def accounts(self) -> list[dict[str, Any]]:
            return [{"consNo_dst": "310000123456", "orgName": "State Grid", "proNo": "310000"}]

        def balance(self, _acct: Any) -> dict[str, Any]:
            return {"sumMoney": "50.00", "historyOwe": "0", "amtTime": "2026-12-10 08:00:00"}

        def month_bills(self, _acct: Any, year: int) -> dict[str, Any]:
            if str(year) == yday[:4]:
                return {"mothEleList": [{"month": ym, "monthEleNum": "100", "monthEleCost": "60.0"}]}
            return {"mothEleList": []}

        def daily(self, _acct: Any, _s: str, _e: str) -> list[dict[str, Any]]:
            return [{"day": yday, "dayElePq": "5.5"}]

        def close(self) -> None:
            return None

    hass = SimpleNamespace(
        config=None,
        async_add_executor_job=lambda fn, *args: asyncio.get_running_loop().run_in_executor(None, fn, *args),
    )
    rt = SimpleNamespace(option=lambda k: {"enabled": True, "account": "u", "password": "p"} if k == "sgcc" else {})
    hub = SgccHub(
        hass,
        rt,
        data_dir=tmp_path,
        api_factory=lambda **_kw: _FakeApi(),
        stats_importer=lambda *_a: None,
    )
    await hub.async_sync(force=True)
    hist_path = tmp_path / "history.json"
    assert hist_path.is_file()
    mtime_1 = hist_path.stat().st_mtime_ns
    raw_1 = hist_path.read_bytes()

    # Second sync with identical data must not rewrite history.json
    await hub.async_sync(force=True)
    assert hist_path.stat().st_mtime_ns == mtime_1
    assert hist_path.read_bytes() == raw_1

    # Verify volatile attributes are unrecorded and has_mean is absent from statistics
    for attr in ("as_of", "prepay_balance", "projected_usage", "synced_at", "tier"):
        assert attr in UniHomeSgccSensor._unrecorded_attributes
    series = build_usage_statistics("310000123456", [{"date": yday, "total_usage": 5.5}])
    assert "has_mean" not in series


@pytest.mark.asyncio
async def test_esphome_sensor_dedup_5s_coalesce_and_ble_prefilter_when_tracked_none() -> None:
    from custom_components.unihome.bridges.esphome import EspHomeHaBridge, UniHomeEspSensor
    from unihome.platforms.esphome.manager import EspHomeManager

    states: dict[int, Any] = {1: SimpleNamespace(state=20.11, missing_state=False)}

    class _Mgr:
        _nodes = {"n1": SimpleNamespace(connected=True, client=object(), raw_states=states)}

        def add_state_listener(self, _cb: Any) -> Any:
            return lambda: None

        def add_node_listener(self, _cb: Any) -> Any:
            return lambda: None

    bridge = EspHomeHaBridge(SimpleNamespace(esphome=_Mgr(), hass=None))
    assert "_startup_reclaimed" in EspHomeHaBridge.__slots__

    info = SimpleNamespace(key=1, name="Temp", unit_of_measurement="C", accuracy_decimals=1, state_class=1)
    sensor = UniHomeEspSensor(bridge, "n1", "AA:BB:CC:DD:EE:01", info, "sensor")

    scheduled: list[tuple[float, Any]] = []
    cancelled: list[bool] = []

    class _FakeHandle:
        def __init__(self, cb: Any) -> None:
            self.cb = cb

        def cancel(self) -> None:
            cancelled.append(True)

    class _FakeLoop:
        def call_later(self, delay: float, cb: Any) -> _FakeHandle:
            h = _FakeHandle(cb)
            scheduled.append((delay, h))
            return h

    wrote: list[Any] = []
    sensor.hass = SimpleNamespace(loop=_FakeLoop())
    sensor.async_write_ha_state = lambda: wrote.append(sensor.native_value)  # type: ignore[method-assign]

    # 1. Initial publish flushes immediately
    sensor.notify_state()
    assert wrote == [20.1]
    assert scheduled == []

    # 2. Same rounded value (20.14 -> 20.1) is deduplicated
    states[1] = SimpleNamespace(state=20.14, missing_state=False)
    sensor.notify_state()
    assert wrote == [20.1]
    assert scheduled == []

    # 3. Changed value schedules a single 5.0s coalesce timer; rapid update reuses it
    states[1] = SimpleNamespace(state=20.2, missing_state=False)
    sensor.notify_state()
    states[1] = SimpleNamespace(state=20.3, missing_state=False)
    sensor.notify_state()
    assert len(scheduled) == 1 and scheduled[0][0] == pytest.approx(5.0)
    assert wrote == [20.1]

    # Firing timer writes latest coalesced state
    scheduled[0][1].cb()
    assert wrote == [20.1, 20.3]

    # 4. Availability loss flushes immediately
    states[1] = SimpleNamespace(state=20.3, missing_state=True)
    sensor.notify_state()
    assert wrote == [20.1, 20.3, None]

    # 5. Cleanup cancels pending coalesce timer
    states[1] = SimpleNamespace(state=21.0, missing_state=False)
    sensor.notify_state()
    states[1] = SimpleNamespace(state=21.5, missing_state=False)
    sensor.notify_state()
    assert sensor._coalesce_handle is not None
    await sensor.async_will_remove_from_hass()
    assert sensor._coalesce_handle is None and cancelled

    # BLE prefilter still executes has_relevant_ble_ad when tracked_addrs is provided
    mgr = EspHomeManager(tracked_addrs=set())
    received_advs: list[Any] = []
    mgr.set_ble_adv_callback(received_advs.append)
    rt = SimpleNamespace(
        spec=SimpleNamespace(official_active=False),
        device_info={"bluetooth_proxy_feature_flags": 1},
        ble_unsub=None,
        adv_rx_count=0,
        adv_rx_window_start=0.0,
        adv_rx_per_s=0.0,
    )
    callbacks: list[Any] = []

    class _FakeBleClient:
        def subscribe_bluetooth_le_raw_advertisements(self, cb: Any) -> Any:
            callbacks.append(cb)
            return lambda: None

    mgr._subscribe_ble_proxy("proxy1", rt, _FakeBleClient())  # type: ignore[arg-type]
    assert len(callbacks) == 1
    # Non-Xiaomi/non-relevant raw BLE payload (flags only) is dropped when tracked_addrs is set
    callbacks[0]([SimpleNamespace(address=0x112233445566, rssi=-60, address_type=0, data=b"\x02\x01\x06")])
    assert received_advs == []


def test_absorbed_zhonghong_protocol_udp_proto_and_single_pass_ble() -> None:
    from unihome.ble.ad import parse_relevant_ad_structures
    from unihome.platforms.zhonghong import client as zc, protocol as zp

    # 1. 5-byte count=0 empty status reply is consumed without dropping bytes
    empty_pkt = bytes((1, zp.FN_STATUS, zp.ST_ALL, 0, (1 + zp.FN_STATUS + zp.ST_ALL) & 0xFF))
    frames, uid, dropped = zp.decode_datagram(empty_pkt, 1, expect_uid=False)
    assert frames == [] and uid is None and dropped == 0

    reader = zp.FrameReader(1)
    assert reader.feed(empty_pkt) == [] and reader.dropped == 0

    # 2. Corrupted reflected FN_STATUS count=0xFF resynchronizes cleanly
    bad_refl = bytes((1, zp.FN_STATUS, zp.ST_ALL, 0xFF, 0xFF, 0xFF, 0x00))
    _, _, bad_drop = zp.decode_datagram(bad_refl, 1, expect_uid=False)
    assert bad_drop > 0

    # 3. _UdpProto ignores datagrams/errors from stale transports and notifies unexpected close
    seen_data: list[bytes] = []
    seen_errs: list[Exception] = []
    fake_owner = SimpleNamespace(
        _transport="tr-new",
        _on_datagram=seen_data.append,
        _on_udp_error=seen_errs.append,
    )
    proto = zc._UdpProto(fake_owner)  # type: ignore[arg-type]
    proto.connection_made("tr-old")  # type: ignore[arg-type]
    proto.datagram_received(b"stale", ("127.0.0.1", 43708))
    proto.error_received(OSError("stale"))
    proto.connection_lost(None)
    assert seen_data == [] and seen_errs == []

    proto.connection_made("tr-new")  # type: ignore[arg-type]
    proto.connection_lost(None)
    assert len(seen_errs) == 1 and isinstance(seen_errs[0], ConnectionResetError)

    # 4. Single-pass BLE AD parser drops irrelevant frames before MAC formatting and decodes relevant ones
    assert parse_relevant_ad_structures(0x112233445566, -70, b"\x02\x01\x06\x03\xFF\x01\x02") is None
    adv = parse_relevant_ad_structures(
        0x112233445566,
        -62,
        b"\x02\x01\x06\x05\x16\x95\xFE\x10\x20\x05\x09Lamp",
        source_node="proxy1",
    )
    assert adv is not None
    assert adv.mac == "11:22:33:44:55:66"
    assert adv.service_data[0xFE95] == b"\x10\x20"
    assert adv.name == "Lamp"
