"""Unit and simulation tests for power-aware BLE Mesh health monitor and probe scheduler."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from unihome.ble import mesh
from unihome.ble.ad import Advertisement
from unihome.core import bus as topics
from unihome.core.bus import EventBus
from unihome.core.hub import Hub
from unihome.core.types import DeviceInfo, PropValue, TransportKind
from unihome.transports.cloud.http_transport import CloudHttpTransport
from unihome.transports.esphome_mesh.health import (
    HealthMonitorConfig,
    HealthState,
    MeshHealthTracker,
    MeshProbeScheduler,
    PowerSource,
    classify_power_source,
)
from unihome.transports.esphome_mesh.state import MeshDeviceSpec, MeshStateStore
from unihome.transports.esphome_mesh.transport import EspHomeMeshTransport

NET = bytes.fromhex("00112233445566778899aabbccddeeff")
APP = bytes.fromhex("ffeeddccbbaa99887766554433221100")


def test_classify_power_source_variants() -> None:
    assert classify_power_source("lemesh.light.wy0c15", "light") is PowerSource.MAINS
    assert classify_power_source("linp.switch.s2", "switch") is PowerSource.MAINS
    assert classify_power_source("lumi.curtain.acn002", "curtain") is PowerSource.MAINS
    assert classify_power_source("cuco.plug.v3", "plug") is PowerSource.MAINS
    assert classify_power_source("miaomiaoce.sensor_ht.t2", "sensor") is PowerSource.BATTERY
    assert classify_power_source("loock.lock.v5", "lock") is PowerSource.BATTERY
    assert classify_power_source("lumi.remote.b186acn01", "remote") is PowerSource.BATTERY
    assert classify_power_source("custom.dev.x1", None, has_battery_service=True) is PowerSource.BATTERY
    assert (
        classify_power_source("custom.dev.x2", None, has_battery_service=True, has_ac_service=True)
        is PowerSource.MAINS
    )
    assert (
        classify_power_source("miaomiaoce.sensor_ht.t2", "sensor", override=PowerSource.MAINS)
        is PowerSource.MAINS
    )


@pytest.mark.asyncio
async def test_1_mains_silence_suspect_two_failed_probes_marks_offline() -> None:
    now = [100.0]
    cfg = HealthMonitorConfig(
        min_silence_timeout_s=15.0,
        fallback_silence_timeout_s=60.0,
        startup_grace_min_s=0.0,
        startup_grace_jitter_s=0.0,
        direct_jitter_max_s=0.0,
        fallback_jitter_max_s=0.0,
        probe_max_retries=2,
        probe_min_interval_s=0.5,
        offline_backoff_s=180.0,
    )
    tracker = MeshHealthTracker(cfg, clock=lambda: now[0], rng=lambda: 0.0)
    tracker.register("spot2", PowerSource.MAINS, now=now[0])
    # Feed periodic traffic every 5s to establish EMA interval = 5s -> silence_timeout = 15s.
    for _ in range(3):
        now[0] += 5.0
        assert tracker.record_seen("spot2", now=now[0]) is False

    events: list[tuple[str, str]] = []
    probed: list[str] = []

    async def _probe(did: str, _timeout_s: float) -> bool:
        probed.append(did)
        return False

    async def _sleep(dt: float) -> None:
        now[0] += dt

    sched = MeshProbeScheduler(
        tracker,
        _probe,
        on_offline=lambda d: events.append(("offline", d)),
        on_online=lambda d: events.append(("online", d)),
        clock=lambda: now[0],
        sleep_fn=_sleep,
    )

    # Just before timeout: no suspect, no probe.
    now[0] += 14.0
    assert await sched.run_once() is False
    assert tracker.state_of("spot2") is HealthState.ONLINE
    assert events == []

    # Past 15s silence: transitions Online -> Suspect, 1st probe fails (NO Offline event yet!).
    now[0] += 2.0
    assert await sched.run_once() is True
    assert tracker.state_of("spot2") is HealthState.SUSPECT
    assert events == []
    assert len(probed) == 1

    # 2nd probe fails: transitions Suspect -> Offline, emits Offline once.
    assert await sched.run_once() is True
    assert tracker.state_of("spot2") is HealthState.OFFLINE
    assert events == [("offline", "spot2")]
    assert len(probed) == 2

    # Backoff prevents immediate probing while Offline.
    now[0] += 10.0
    assert await sched.run_once() is False
    assert len(probed) == 2


@pytest.mark.asyncio
async def test_2_transient_packet_loss_recovers_on_first_probe_without_offline() -> None:
    now = [0.0]
    cfg = HealthMonitorConfig(
        startup_grace_min_s=0.0,
        startup_grace_jitter_s=0.0,
        direct_jitter_max_s=0.0,
        fallback_jitter_max_s=0.0,
        fallback_silence_timeout_s=60.0,
        probe_max_retries=2,
    )
    tracker = MeshHealthTracker(cfg, clock=lambda: now[0], rng=lambda: 0.0)
    tracker.register("lamp1", PowerSource.MAINS, now=now[0])
    events: list[tuple[str, str]] = []

    async def _probe(_did: str, _timeout_s: float) -> bool:
        return True

    sched = MeshProbeScheduler(
        tracker,
        _probe,
        on_offline=lambda d: events.append(("offline", d)),
        on_online=lambda d: events.append(("online", d)),
        clock=lambda: now[0],
    )

    now[0] = 61.0
    assert await sched.run_once() is True
    assert tracker.state_of("lamp1") is HealthState.ONLINE
    assert events == []


@pytest.mark.asyncio
async def test_3_power_on_recovery_wakes_immediately() -> None:
    now = [10.0]
    cfg = HealthMonitorConfig(
        startup_grace_min_s=0.0,
        startup_grace_jitter_s=0.0,
        direct_jitter_max_s=0.0,
        probe_max_retries=1,
        offline_backoff_s=180.0,
    )
    tracker = MeshHealthTracker(cfg, clock=lambda: now[0], rng=lambda: 0.0)
    tracker.register("spot2", PowerSource.MAINS, now=now[0], initial_online=False)
    assert tracker.state_of("spot2") is HealthState.OFFLINE

    # A single boot packet / ADV transitions Offline -> Online immediately (returns True).
    now[0] += 0.1
    assert tracker.record_seen("spot2", now=now[0]) is True
    assert tracker.state_of("spot2") is HealthState.ONLINE
    # Subsequent packets stay Online without re-emitting wake-up.
    now[0] += 2.0
    assert tracker.record_seen("spot2", now=now[0]) is False


@pytest.mark.asyncio
async def test_4_battery_device_passive_only_never_probed() -> None:
    now = [0.0]
    cfg = HealthMonitorConfig(
        startup_grace_min_s=0.0,
        startup_grace_jitter_s=0.0,
        battery_timeout_s=24.0 * 3600.0,
    )
    tracker = MeshHealthTracker(cfg, clock=lambda: now[0], rng=lambda: 0.0)
    tracker.register("th_sensor", PowerSource.BATTERY, now=now[0])
    events: list[tuple[str, str]] = []
    probed: list[str] = []

    async def _probe(did: str, _timeout_s: float) -> bool:
        probed.append(did)
        return False

    sched = MeshProbeScheduler(
        tracker,
        _probe,
        on_offline=lambda d: events.append(("offline", d)),
        clock=lambda: now[0],
    )

    # Silent for 2 hours: stays Online, zero probes sent.
    now[0] = 2.0 * 3600.0
    assert await sched.run_once() is False
    assert tracker.state_of("th_sensor") is HealthState.ONLINE
    assert probed == []
    assert events == []

    # Past 24 hours: transitions Offline passively, still zero probes sent.
    now[0] = 24.0 * 3600.0 + 1.0
    assert await sched.run_once() is False
    assert tracker.state_of("th_sensor") is HealthState.OFFLINE
    assert probed == []
    assert events == [("offline", "th_sensor")]


@pytest.mark.asyncio
async def test_5_avalanche_20_mains_serialized_and_paused_when_gateway_down() -> None:
    now = [0.0]
    cfg = HealthMonitorConfig(
        startup_grace_min_s=0.0,
        startup_grace_jitter_s=0.0,
        direct_jitter_max_s=0.0,
        fallback_jitter_max_s=0.0,
        fallback_silence_timeout_s=60.0,
        probe_min_interval_s=0.5,
        probe_max_retries=2,
        avalanche_suspect_threshold=5,
    )
    tracker = MeshHealthTracker(cfg, clock=lambda: now[0], rng=lambda: 0.0)
    for i in range(20):
        tracker.register(f"d{i}", PowerSource.MAINS, now=now[0])

    gw_connected = [False]
    probe_times: list[float] = []
    events: list[tuple[str, str]] = []

    async def _probe(_did: str, _timeout_s: float) -> bool:
        probe_times.append(now[0])
        return False

    async def _sleep(dt: float) -> None:
        now[0] += dt

    sched = MeshProbeScheduler(
        tracker,
        _probe,
        on_offline=lambda d: events.append(("offline", d)),
        is_gateway_connected=lambda: gw_connected[0],
        clock=lambda: now[0],
        sleep_fn=_sleep,
    )

    # All 20 go silent simultaneously while gateway is disconnected -> avalanche pauses probing!
    now[0] = 61.0
    assert await sched.run_once() is False
    assert tracker.avalanche_detected() is True
    assert probe_times == []
    assert events == []

    # Once gateway reconnects, probes are serialized single-flight at <= 2 probes/sec (>= 0.5s apart).
    gw_connected[0] = True
    for _ in range(6):
        assert await sched.run_once() is True
    assert sched.max_observed_inflight == 1
    assert len(probe_times) == 6
    for prev_t, cur_t in zip(probe_times, probe_times[1:], strict=False):
        assert (cur_t - prev_t) >= 0.5 - 1e-9


@pytest.mark.asyncio
async def test_6_control_preemption_and_immediate_suspect_on_timeout() -> None:
    now = [0.0]
    cfg = HealthMonitorConfig(
        startup_grace_min_s=0.0,
        startup_grace_jitter_s=0.0,
        direct_jitter_max_s=0.0,
        fallback_silence_timeout_s=60.0,
        probe_min_interval_s=0.5,
    )
    tracker = MeshHealthTracker(cfg, clock=lambda: now[0], rng=lambda: 0.0)
    tracker.register("spot2", PowerSource.MAINS, now=now[0])
    tracker.register("sensor1", PowerSource.BATTERY, now=now[0])

    # Battery ignores immediate suspect trigger; Mains enters Suspect immediately.
    assert tracker.mark_suspect_immediately("sensor1", now=now[0]) is False
    assert tracker.mark_suspect_immediately("spot2", now=now[0]) is True
    assert tracker.state_of("spot2") is HealthState.SUSPECT

    control_busy = [True]
    probed: list[str] = []

    async def _probe(did: str, _timeout_s: float) -> bool:
        probed.append(did)
        return True

    sched = MeshProbeScheduler(
        tracker,
        _probe,
        is_control_busy=lambda: control_busy[0],
        clock=lambda: now[0],
    )

    # While user control is busy, probe is preempted (paused).
    assert await sched.run_once() is False
    assert probed == []

    # Immediately resumes once user control completes.
    control_busy[0] = False
    assert await sched.run_once() is True
    assert probed == ["spot2"]
    assert tracker.state_of("spot2") is HealthState.ONLINE


@pytest.mark.asyncio
async def test_7_end_to_end_esphome_mesh_hub_cloud_no_suspect_flap() -> None:
    now = [1000.0]
    cfg = HealthMonitorConfig(
        min_silence_timeout_s=15.0,
        fallback_silence_timeout_s=15.0,
        startup_grace_min_s=0.0,
        startup_grace_jitter_s=0.0,
        direct_jitter_max_s=0.0,
        fallback_jitter_max_s=0.0,
        probe_timeout_s=0.05,
        probe_max_retries=2,
        probe_min_interval_s=0.5,
        offline_backoff_s=180.0,
    )

    class _FakeCloudApi:
        async def open(self) -> None:
            return None

        async def close(self) -> None:
            return None

        async def device_list(self) -> list[DeviceInfo]:
            return [DeviceInfo(did="m_spot2", model="lemesh.light.wy0c15", name="Spot 2", online=True)]

        async def prop_get(self, keys: Any, source: Any) -> list[PropValue]:
            return [PropValue(k, False, code=0, source=source) for k in keys]

        async def prop_set(self, values: Any, source: Any) -> list[PropValue]:
            return [PropValue(v.key, v.value, code=1, source=source) for v in values]

        async def action(self, call: Any) -> dict[str, Any]:
            return {"code": 0}

    bus = EventBus()
    state = MeshStateStore(
        net_key=NET,
        app_key=APP,
        devices={
            "m_spot2": MeshDeviceSpec(
                did="m_spot2",
                mac="AA:BB:CC:DD:EE:02",
                pri_address=0x0022,
                category="light",
                model="lemesh.light.wy0c15",
            )
        },
    )
    tr = EspHomeMeshTransport(
        bus,
        state,
        ack_timeout_s=0.05,
        command_verify=False,
        clock=lambda: now[0],
        health_config=cfg,
        health_monitor=False,  # Drive scheduler deterministically via run_once()
    )

    async def _noop_close() -> None:
        return None

    tr.pool._clients = {
        "px1": SimpleNamespace(connected=True, connections_free=1, supports_adv_tx=True, close=_noop_close)
    }

    async def _fake_send(_pdus: Any, **_kw: Any) -> tuple[bool, str, str]:
        return True, "adv_0x2a", "ok"

    tr.pool.send_mesh_pdus_detailed = _fake_send  # type: ignore[method-assign]
    cloud = CloudHttpTransport(bus, _FakeCloudApi(), list_on_start=False, clock=lambda: now[0])  # type: ignore[arg-type]

    class _DummyRouter:
        def __init__(self, transports: list[Any]) -> None:
            self._transports = transports

        async def get_props(self, keys: Any) -> list[PropValue]:
            return []

        async def set_props(self, values: Any) -> list[PropValue]:
            return []

        async def call_action(self, call: Any) -> dict[str, Any]:
            return {}

    hub = Hub(bus, _DummyRouter([tr, cloud]), validate=False)
    hub.start()
    avail_log: list[tuple[str, bool, TransportKind | None]] = []
    bus.subscribe(topics.AVAILABILITY, lambda ev: avail_log.append((ev.did, ev.online, ev.source)))
    await cloud.list_devices()
    await tr.start()
    try:
        assert hub.device("m_spot2").online is True
        avail_log.clear()

        # Silence past threshold -> 1st probe fails -> Suspect (NO offline emitted, Hub stays Online).
        now[0] += 20.0
        assert await tr._probe_scheduler.run_once() is True
        assert tr._health_tracker.state_of("m_spot2") is HealthState.SUSPECT
        assert hub.device("m_spot2").online is True
        assert not any(not on for _, on, _ in avail_log)

        # 2nd probe fails -> Offline emitted, stale cloud_http does NOT keep Hub online!
        now[0] += 1.0
        assert await tr._probe_scheduler.run_once() is True
        assert tr._health_tracker.state_of("m_spot2") is HealthState.OFFLINE
        assert hub.device("m_spot2").online is False

        # Raw BLE ADV matching device MAC immediately wakes it up (Offline -> Online).
        now[0] += 6.0
        tr._on_adv_seen(Advertisement(mac="aa:bb:cc:dd:ee:02", rssi=-55, source_node="px1"))
        assert tr._health_tracker.state_of("m_spot2") is HealthState.ONLINE
        assert hub.device("m_spot2").online is True

        # Verify decoded Mesh packet also keeps device confirmed online.
        tr._learn_from_message(mesh.MeshMessage(0x0022, 0x0001, "onoff", {"on": True}), "px1")
        assert tr.is_device_confirmed_online("m_spot2") is True
    finally:
        await tr.stop()
        await cloud.stop()
        hub.stop()
