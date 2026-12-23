# ruff: noqa: E402, F401, F811, F821, F822
"""Unit and simulation tests for Phase-2 power-aware BLE Mesh health monitor."""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


from pathlib import Path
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
    LifeguardObserver,
    MeshHealthTracker,
    MeshProbeScheduler,
    PowerSource,
    PowerSupplyBinding,
    ProbeOutcome,
    SupplyBindingMode,
    TrafficSource,
    classify_power_source,
)
from unihome.transports.esphome_mesh.state import MeshDeviceSpec, MeshStateStore
from unihome.transports.esphome_mesh.transport import EspHomeMeshTransport
_load_split_part('_test_esphome_mesh_health_part_1', globals())
_load_split_part('_test_esphome_mesh_health_part_2', globals())


def test_13_offline_non_failure_probe_advances_backoff() -> None:
    now = [100.0]
    cfg = HealthMonitorConfig(
        startup_grace_min_s=0.0,
        startup_grace_jitter_s=0.0,
        offline_backoff_s=180.0,
    )
    tracker = MeshHealthTracker(cfg, clock=lambda: now[0], rng=lambda: 0.0)
    tracker.register("spot_off", PowerSource.MAINS, now=now[0], initial_online=False)
    rec = tracker.get("spot_off")
    assert rec is not None
    rec.next_probe_at = now[0]

    assert tracker.record_probe_result("spot_off", outcome=ProbeOutcome.TX_FAILED, now=now[0]) is None
    assert rec.next_probe_at == pytest.approx(280.0)

    rec.next_probe_at = now[0]
    from unihome.transports.esphome_mesh.health import ProbeCommand

    assert (
        tracker.record_probe_result(
            "spot_off",
            outcome=ProbeOutcome.NO_RESPONSE,
            cmd=ProbeCommand(2, 1, verified=False),
            now=now[0],
        )
        is None
    )
    assert rec.next_probe_at == pytest.approx(280.0)


@pytest.mark.asyncio
async def test_14_ingest_metadata_update_marks_meta_dirty(tmp_path: Path) -> None:
    from unihome.core.bus import EventBus
    from unihome.transports.esphome_mesh.state import MeshDeviceSpec, MeshStateStore
    from unihome.transports.esphome_mesh.transport import EspHomeMeshTransport

    bus = EventBus()
    state = MeshStateStore(tmp_path / "mesh_state.json", net_key=bytes([1]) * 16, app_key=bytes([2]) * 16)
    tr = EspHomeMeshTransport(bus, state)
    tr.state.register_device(
        MeshDeviceSpec(did="d1", mac="AA:BB:CC:DD:EE:01", pri_address=0x0010, model="lemesh.light.wy0c15")
    )
    tr.state._meta_dirty = False
    tr.state._dirty = False
    tr._key_provider = lambda: {
        "d1": {"mac": "AA:BB:CC:DD:EE:02", "pri_address": 0x0010, "model": "lemesh.light.wy0c15"}
    }
    assert tr._ingest_key_provider(persist=False) is True
    assert tr.state._meta_dirty is True
    assert tr.state.devices["d1"].mac == "AA:BB:CC:DD:EE:02"


async def test_stack_fresh_online_checker_suppresses_stale_mesh_probe(tmp_path: Path) -> None:
    import time as _time
    from types import SimpleNamespace

    from unihome.core.bus import EventBus
    from unihome.core.types import TransportKind
    from unihome.stack import Stack, StackParts
    from unihome.transports.esphome_mesh.state import MeshDeviceSpec, MeshStateStore
    from unihome.transports.esphome_mesh.transport import EspHomeMeshTransport

    bus = EventBus()
    state = MeshStateStore(tmp_path / "mesh_state.json", net_key=bytes([1]) * 16, app_key=bytes([2]) * 16)
    tr = EspHomeMeshTransport(bus, state)
    tr.state.register_device(
        MeshDeviceSpec(did="sw1", mac="AA:BB:CC:DD:EE:11", pri_address=0x0020, model="lemesh.switch.sw0a02")
    )

    now = _time.monotonic()
    fake_central = SimpleNamespace(
        kind=TransportKind.CENTRAL_MIPS,
        connected=True,
        _confirmed_online_dids={"sw1": now - 10.0},
    )
    stack = Stack(options={}, bus=bus, providers=SimpleNamespace(), parts=StackParts())
    stack.transports = [fake_central, tr]
    stack._wire_esphome_mesh_fresh_checker(tr)

    assert tr._fresh_online_checker is not None
    assert tr._probe_scheduler._is_fresh_on_other_path is tr._fresh_online_checker
    # Fresh within 45s -> suppressed.
    assert tr._fresh_online_checker("sw1") is True
    # Older than 45s -> probe allowed.
    fake_central._confirmed_online_dids["sw1"] = now - 60.0
    assert tr._fresh_online_checker("sw1") is False
    # Disconnected central hub -> probe allowed.
    fake_central._confirmed_online_dids["sw1"] = now - 5.0
    fake_central.connected = False
    assert tr._fresh_online_checker("sw1") is False


def test_15_unverified_command_rotation_backoff_and_silence_offline_plus_rust_engine() -> None:
    from unihome.core.native import get_native_core

    now = [100.0]
    cfg = HealthMonitorConfig(
        startup_grace_min_s=0.0,
        startup_grace_jitter_s=0.0,
        direct_jitter_max_s=0.0,
        fallback_jitter_max_s=0.0,
        fallback_silence_timeout_s=60.0,
        probe_max_retries=1,
        retry_backoff_base_s=0.6,
        offline_backoff_s=180.0,
        unverified_offline_timeout_s=300.0,
    )
    tracker = MeshHealthTracker(cfg, clock=lambda: now[0], rng=lambda: 0.0)
    tracker.register("unv_dev", PowerSource.MAINS, now=now[0])
    tracker.register_probe_candidate("unv_dev", 2, 1, verified=False)
    tracker.register_probe_candidate("unv_dev", 3, 1, verified=False)

    now[0] = 165.0
    due, off = tracker.evaluate_due(now=now[0])
    assert due == ["unv_dev"] and off == []
    c1 = tracker.select_probe_command("unv_dev")
    assert c1 is not None and (c1.siid, c1.piid) == (2, 1)
    assert tracker.record_probe_result("unv_dev", outcome=ProbeOutcome.NO_RESPONSE, cmd=c1, now=now[0]) is None

    # Candidate rotation: next probe selects untried (3, 1) instead of stuck on (2, 1)
    c2 = tracker.select_probe_command("unv_dev")
    assert c2 is not None and (c2.siid, c2.piid) == (3, 1)
    assert tracker.record_probe_result("unv_dev", outcome=ProbeOutcome.NO_RESPONSE, cmd=c2, now=now[0] + 0.6) is None
    assert tracker.state_of("unv_dev") is HealthState.SUSPECT

    # Once all unverified candidates are exhausted and total radio silence exceeds 300s -> OFFLINE
    now[0] = 405.0
    due2, off2 = tracker.evaluate_due(now=now[0])
    assert off2 == ["unv_dev"]
    assert tracker.state_of("unv_dev") is HealthState.OFFLINE
    assert tracker.get("unv_dev").offline_reason == "unverified_silence_timeout"

    # Verify standalone Rust MeshHealthEngine parity
    core = get_native_core()
    eng = core.MeshHealthEngine(probe_max_retries=1, unverified_offline_timeout_s=300.0)
    eng.register("unv_dev", "mains", 100.0, 100.0, 0.0, True)
    eng.register_probe_candidate("unv_dev", 2, 1, False)
    eng.register_probe_candidate("unv_dev", 3, 1, False)
    assert eng.evaluate_due(165.0) == (["unv_dev"], [])
    assert eng.select_probe_command("unv_dev")[:2] == (2, 1)
    assert eng.record_probe_no_response("unv_dev", 165.0, (2, 1, False)) is None
    assert eng.select_probe_command("unv_dev")[:2] == (3, 1)
    assert eng.record_probe_no_response("unv_dev", 165.6, (3, 1, False)) is None
    assert eng.evaluate_due(405.0)[1] == ["unv_dev"]
    assert eng.state_of("unv_dev") == "offline"
