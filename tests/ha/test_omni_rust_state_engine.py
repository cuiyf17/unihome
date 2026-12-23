# ruff: noqa: E402
"""Comprehensive tests & throughput verification for Rust `OmniStateEngine` and Wave-3 Rust accelerators."""
from __future__ import annotations

from collections.abc import Iterator, Mapping
import math
import random
import time
from types import SimpleNamespace
from typing import Any

import pytest

from dataclasses import dataclass, field
from homeassistant.core import Context, HomeAssistant


class _FakeState:
    def __init__(self, entity_id: str, state: str, attributes: Mapping[str, Any] | None = None) -> None:
        self.entity_id = entity_id
        self.state = state
        self.attributes = attributes if attributes is not None else {}


class _FakeStates:
    def __init__(self) -> None:
        self._items: dict[str, _FakeState] = {}

    def async_set(self, entity_id: str, state: str, attributes: Mapping[str, Any] | None = None) -> None:
        self._items[entity_id] = _FakeState(entity_id, state, attributes)

    def async_all(self) -> list[_FakeState]:
        return list(self._items.values())

    def get(self, entity_id: str) -> _FakeState | None:
        return self._items.get(entity_id)


@dataclass
class Event:
    event_type: str
    data: dict[str, Any]
    context: Context = field(default_factory=Context)


State = _FakeState

from custom_components.unihome.bridges.hamh_migrator import compile_hamh_filter
from custom_components.unihome.bridges.omni_bridge import SmartCoreOmniManager
from custom_components.unihome.bridges.smartcore_hap import _filter_hap_snapshots
from custom_components.unihome.core.supervisor import CROSS_PATH_WINDOW_S, EVENT_KEEP, EventGate, PathWatch
from custom_components.unihome.ecosystems.curator.engine import EntityRecord, _assign_clusters
from unihome.ai.catalog import AiDevice, AiProp, Catalog
from unihome.ai.fast import KIND_BRIGHTNESS, KIND_OFF, KIND_ON, KIND_TEMPERATURE, fast_plan
from unihome.ai.rules import _cmp, find_cycle, in_window
from unihome.core.native import get_native_core
from unihome.core.spec import Urn
from unihome.core.types import PropKey, PropValue, TransportKind
from unihome.platforms.midea.protocol import (
    ACFanSpeed,
    ACMode,
    DeviceType,
    FrameType,
    MideaProtocolError,
    build_ac_query,
    build_ac_set,
    build_cc_fe_set,
    build_uart_frame,
    crc8_calculate,
    decode_ac_state,
    validate_uart_frame,
)
from unihome.platforms.sgcc.tariff import (
    FUJIAN_RESIDENT_TOU,
    day_cost,
    day_period_costs,
    estimate_month,
    fit_peak_valley,
    tier_cost,
)
from unihome.platforms.tuya.protocol import (
    CONTROL,
    CONTROL_NEW,
    PREFIX_55AA,
    PREFIX_6699,
    TuyaProtocolError,
    decode_command_frame,
    encode_command_frame,
    pack_frame,
    unpack_frame,
)
from unihome.router.metrics import PathStats
from unihome.transports.cloud.api import device_rows, parse_device


class _CustomReadOnlyAttrs(Mapping[str, Any]):
    """Simulates Home Assistant's non-dict `ReadOnlyDict` / custom `Mapping` on `State.attributes`."""

    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)


def _make_fake_runtime(hass: HomeAssistant) -> tuple[SimpleNamespace, list[tuple[str, dict[tuple[int, int], Any]]]]:
    writes: list[tuple[str, dict[tuple[int, int], Any]]] = []

    class _FakePropSpec:
        def __init__(self, fmt: str) -> None:
            self.format = fmt

    class _FakeSpec:
        def __init__(self, fmts: dict[tuple[int, int], str]) -> None:
            self._fmts = fmts

        def prop(self, siid: int, piid: int) -> Any:
            fmt = self._fmts.get((siid, piid))
            return _FakePropSpec(fmt) if fmt else None

    class _FakeHub:
        def __init__(self) -> None:
            self.devices: dict[str, Any] = {
                "did_lamp": SimpleNamespace(did="did_lamp", name="客厅主灯", room="客厅"),
                "did_inv": SimpleNamespace(did="did_inv", name="反向开关", room="主卧"),
                "did_ac": SimpleNamespace(did="did_ac", name="书房空调", room="书房"),
                "did_bo": SimpleNamespace(did="did_bo", name="仅桥接射灯", room="阳台"),
            }
            self._specs = {
                "did_lamp": _FakeSpec({(2, 1): "bool"}),
                "did_inv": _FakeSpec({(2, 1): "bool"}),
                "did_ac": _FakeSpec({(2, 1): "bool", (2, 2): "int32"}),
                "did_bo": _FakeSpec({(2, 1): "bool"}),
            }
            self._unconfirmed_writes: dict[PropKey, tuple[float, Any]] = {}

        def device(self, did: str) -> Any:
            return self.devices.get(did)

        def spec_for(self, did: str) -> Any:
            return self._specs.get(did)

        async def set_props(self, did: str, values: dict[tuple[int, int], Any]) -> list[PropValue]:
            writes.append((did, dict(values)))
            return [
                PropValue(PropKey(did, siid, piid), val, code=0, source=TransportKind.CENTRAL_MIPS)
                for (siid, piid), val in values.items()
            ]

    ref_on = SimpleNamespace(siid=2, piid=1)
    ref_temp = SimpleNamespace(siid=2, piid=2)
    desc_lamp = SimpleNamespace(
        key="light",
        platform="light",
        domain="light",
        name="",
        primary=True,
        disabled=False,
        unit=None,
        device_class=None,
        props={"on": ref_on},
        options={},
    )
    desc_inv = SimpleNamespace(
        key="switch",
        platform="switch",
        domain="switch",
        name="开关",
        primary=True,
        disabled=False,
        unit=None,
        device_class=None,
        props={"on": ref_on},
        options={"invert": True},
    )
    desc_ac = SimpleNamespace(
        key="climate",
        platform="climate",
        domain="climate",
        name="空调",
        primary=True,
        disabled=False,
        unit=None,
        device_class=None,
        props={"on": ref_on, "target_temperature": ref_temp},
        options={},
    )
    desc_bo = SimpleNamespace(
        key="light",
        platform="light",
        domain="light",
        name="射灯",
        primary=True,
        disabled=False,
        unit=None,
        device_class=None,
        props={"on": ref_on},
        options={},
    )

    objs = {
        "did_lamp_light": SimpleNamespace(entity_id="light.living_lamp", did="did_lamp", desc=desc_lamp, _invert=False),
        "did_inv_switch": SimpleNamespace(entity_id="switch.bed_invert", did="did_inv", desc=desc_inv, _invert=True),
        "did_ac_climate": SimpleNamespace(entity_id="climate.study_ac", did="did_ac", desc=desc_ac, _invert=False),
    }
    mgr = SimpleNamespace(
        objects=objs,
        descs={
            "did_lamp": (desc_lamp,),
            "did_inv": (desc_inv,),
            "did_ac": (desc_ac,),
            "did_bo": (desc_bo,),
        },
    )
    vals: dict[tuple[str, int, int], Any] = {("did_bo", 2, 1): True}
    rt = SimpleNamespace(
        hass=hass,
        hub=_FakeHub(),
        manager=mgr,
        options={"smartcore": {}},
        entry=SimpleNamespace(entry_id="entry_rust_omni", options={}),
        bridge_only={"did_bo"},
        bridge_only_eids={},
        bus=None,
        available=lambda _did: True,
        value=lambda did, s, p: vals.get((did, s, p)),
        _vals=vals,
    )
    return rt, writes


async def test_omni_state_engine_zero_dict_sanitization_anti_echo_and_10k_burst(tmp_path) -> None:
    hass = HomeAssistant(str(tmp_path))
    hass.states = _FakeStates()  # type: ignore[attr-defined]
    rt, _ = _make_fake_runtime(hass)
    hass.states.async_set(
        "light.living_lamp",
        "on",
        {
            "friendly_name": "客厅主灯",
            "brightness": 180,
            "bad_nan": float("nan"),
            "bad_inf": float("inf"),
            "icon": "mdi:lightbulb",
            "entity_picture": "/api/pic",
            "access_token": "secret_tok",
            "rgb_list": [*range(20), float("nan")],
        },
    )
    omni = SmartCoreOmniManager(hass, rt)
    snaps = omni.sync_all_to_switchboard("ha")
    assert any(s["entity_id"] == "light.living_lamp" for s in snaps)
    assert any(s["entity_id"] == "light.unihome_bo_did_bo_light" for s in snaps)

    pushed = omni._last_pushed["light.living_lamp"]
    assert pushed[0] == "on"
    assert pushed[1]["brightness"] == 180
    assert "bad_nan" not in pushed[1]
    assert "bad_inf" not in pushed[1]
    assert "icon" not in pushed[1]
    assert "entity_picture" not in pushed[1]
    assert "access_token" not in pushed[1]
    assert pushed[1]["rgb_list"] == list(range(16))

    # 1. Self-context anti-echo drops event before touching event.data
    ctx_id = omni.state_engine.generate_self_context(2500)
    st_echo = State("light.living_lamp", "off", _CustomReadOnlyAttrs({"brightness": 0}))
    ev_echo = Event("state_changed", {"entity_id": "light.living_lamp", "new_state": st_echo}, context=Context(id=ctx_id))
    omni._on_ha_state_changed(ev_echo)
    assert omni._last_pushed["light.living_lamp"][0] == "on"
    assert omni.state_engine.stats()["echo_ctx_dropped"] == 1

    # Legacy `omni._self_ctx` compatibility syncs into Rust SelfContextTable
    omni._self_ctx["sc_legacy_test_ctx"] = time.monotonic() + 2.5
    ev_echo2 = Event(
        "state_changed",
        {"entity_id": "light.living_lamp", "new_state": st_echo},
        context=Context(id="sc_legacy_test_ctx"),
    )
    omni._on_ha_state_changed(ev_echo2)
    assert omni._last_pushed["light.living_lamp"][0] == "on"
    assert omni.state_engine.stats()["echo_ctx_dropped"] == 2

    # 2. Custom ReadOnlyDict Mapping state change + identical-hash deduplication
    st_new = State(
        "light.living_lamp",
        "on",
        _CustomReadOnlyAttrs({
            "friendly_name": "客厅主灯",
            "brightness": 210,
            "nan_field": float("-inf"),
            "access_token": "leak",
            "effect_list": ("warm", "cool", float("nan")),
        }),
    )
    ev_real = Event("state_changed", {"entity_id": "light.living_lamp", "new_state": st_new})
    omni._on_ha_state_changed(ev_real)
    assert omni._last_pushed["light.living_lamp"][1]["brightness"] == 210
    assert omni._last_pushed["light.living_lamp"][1]["effect_list"] == ["warm", "cool"]
    assert "nan_field" not in omni._last_pushed["light.living_lamp"][1]

    prev_unchanged = omni.state_engine.stats()["unchanged_dropped"]
    omni._on_ha_state_changed(ev_real)
    assert omni.state_engine.stats()["unchanged_dropped"] == prev_unchanged + 1

    # 3. 10,000-event state_changed burst benchmark (5,000 unchanged + 5,000 toggling)
    st_a = State("light.living_lamp", "on", {"friendly_name": "客厅主灯", "brightness": 100})
    st_b = State("light.living_lamp", "on", {"friendly_name": "客厅主灯", "brightness": 200})
    ev_a = Event("state_changed", {"entity_id": "light.living_lamp", "new_state": st_a})
    ev_b = Event("state_changed", {"entity_id": "light.living_lamp", "new_state": st_b})
    t0 = time.perf_counter()
    for idx in range(5000):
        omni._on_ha_state_changed(ev_a if (idx & 1) == 0 else ev_b)
        omni._on_ha_state_changed(ev_a if (idx & 1) == 0 else ev_b)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    st_metrics = omni.status(include_qr=False)["switchboard"]["state_engine"]
    assert st_metrics["events_total"] >= 10004
    assert st_metrics["state_pushed"] >= 5001
    assert st_metrics["unchanged_dropped"] >= 5001
    # 10,000 HA state_changed events through PyO3 + Rust FxHash + OmniSwitchboard well under 250ms
    assert elapsed_ms < 250.0, f"10k state_changed burst took {elapsed_ms:.2f}ms"


async def test_omni_dynamic_filter_admission_driver_ingest_and_fast_path_lanes(tmp_path) -> None:
    hass = HomeAssistant(str(tmp_path))
    hass.states = _FakeStates()  # type: ignore[attr-defined]
    rt, writes = _make_fake_runtime(hass)
    hass.states.async_set("light.living_lamp", "off", {"friendly_name": "客厅主灯"})
    hass.states.async_set("switch.bed_invert", "off", {"friendly_name": "反向开关"})
    hass.states.async_set("climate.study_ac", "cool", {"friendly_name": "书房空调", "temperature": 25})
    hass.states.async_set("light.third_party_strip", "off", {"friendly_name": "第三方灯带"})

    omni = SmartCoreOmniManager(hass, rt)
    omni.sync_all_to_switchboard("ha")

    # Simulate running filtered HAP bridge restricting tracked entities to existing lights/switches/climates
    hap_mgr = omni.hap
    hap_mgr._running = True
    hap_mgr._server = SimpleNamespace(metrics=lambda: {'config_version': 1}, sync_from_switchboard=lambda _eids: None)
    hap_mgr._config = {
        "active": {
            "filter": {
                "include_domains": ["light", "switch", "climate"],
                "exclude_entity_globs": ["light.*_secret*"],
            }
        }
    }
    hap_mgr._bridged_eids = frozenset({
        "light.living_lamp",
        "switch.bed_invert",
        "climate.study_ac",
        "light.third_party_strip",
        "light.unihome_bo_did_bo_light",
    })
    omni.recompute_tracked_entities()
    assert omni._tracked_eids == hap_mgr._bridged_eids

    # Excluded new entity is rejected without admission
    ev_secret = Event(
        "state_changed",
        {
            "entity_id": "light. attic_secret_1".replace(" ", ""),
            "new_state": State("light.attic_secret_1", "on", {"friendly_name": "隐藏灯"}),
        },
    )
    omni._on_ha_state_changed(ev_secret)
    assert "light.attic_secret_1" not in hap_mgr._bridged_eids

    # Matching new dynamic entity is admitted in Rust (`INGEST_ADMITTED_HAP`) and pushed!
    ev_new_light = Event(
        "state_changed",
        {
            "entity_id": "light.new_balcony_spot",
            "new_state": State("light.new_balcony_spot", "on", {"friendly_name": "新阳台射灯"}),
        },
    )
    omni._on_ha_state_changed(ev_new_light)
    assert "light.new_balcony_spot" in hap_mgr._bridged_eids
    assert "light.new_balcony_spot" in (omni._tracked_eids or frozenset())
    assert omni._last_pushed["light.new_balcony_spot"][0] == "on"
    assert omni.state_engine.stats()["dynamic_admissions"] == 1

    # Entity removal cleans up Rust state engine & switchboard
    omni._on_ha_state_changed(
        Event("state_changed", {"entity_id": "light.new_balcony_spot", "new_state": None})
    )
    assert "light.new_balcony_spot" not in omni._last_pushed
    assert omni.state_engine.stats()["devices_removed"] >= 1

    # Driver prop update (`_on_unihome_prop`) updates bridge-only entity in Rust
    rt._vals[("did_bo", 2, 1)] = False
    omni._on_unihome_prop(SimpleNamespace(did="did_bo"))
    assert omni._last_pushed["light.unihome_bo_did_bo_light"][0] == "off"

    # Prime fast-path index and dispatch multi-device outbound commands through Rust `drain_prepared_lanes_py`
    svc_calls: list[tuple[str, str, dict[str, Any], str]] = []

    async def _fake_async_call(domain: str, service: str, data: dict[str, Any], blocking: bool = False, context: Any = None) -> None:
        svc_calls.append((domain, service, dict(data), getattr(context, "id", "")))

    hass.services.async_call = _fake_async_call  # type: ignore[method-assign]

    # Warm fast-path specs via first resolution, then verify pure-Rust pre-resolved fast_action on subsequent drains
    omni._resolve_ent_desc("did_lamp", "light.living_lamp")
    omni._resolve_ent_desc("did_inv", "switch.bed_invert")
    omni._resolve_ent_desc("did_ac", "climate.study_ac")

    omni.dispatch_command("light.living_lamp", "turn_on", {})
    omni.dispatch_command("switch.bed_invert", "turn_on", {})  # inverted -> writes False!
    omni.dispatch_command("climate.study_ac", "set_temperature", {"temperature": 23.5})
    omni.dispatch_command("climate.study_ac", "set_temperature", {"temperature": 24})  # coalesces 23.5 -> 24
    omni.dispatch_command("light.third_party_strip", "turn_on", {"brightness": 120})  # HA service fallback with self_ctx

    drained = await omni._drain_once()
    assert drained is True
    assert ("did_lamp", {(2, 1): True}) in writes
    assert ("did_inv", {(2, 1): False}) in writes
    assert ("did_ac", {(2, 2): 23.5}) not in writes  # coalesced stale command
    ac_writes_1 = [w for w in writes if w[0] == "did_ac"]
    assert ac_writes_1 == [("did_ac", {(2, 2): 24})] and type(ac_writes_1[0][1][(2, 2)]) is int

    omni.dispatch_command("climate.study_ac", "set_temperature", {"temperature": 23.5})
    assert await omni._drain_once() is True
    assert ("did_ac", {(2, 2): 23.5}) in writes
    assert len(svc_calls) == 1
    dom, svc, sdata, gen_ctx = svc_calls[0]
    assert (dom, svc, sdata["entity_id"], sdata["brightness"]) == ("light", "turn_on", "light.third_party_strip", 120)
    assert gen_ctx.startswith("sc_")
    assert omni.state_engine.check_self_context(gen_ctx) is True

    # Gemini allowlist blocks unexposed entity commands
    omni.gemini._config = {"exposed_entities": ["light.living_lamp"]}
    omni.recompute_tracked_entities()
    blocked = omni.dispatch_command("climate.study_ac", "turn_off", {}, origin="gemini")
    assert blocked["dispatched"] is False and blocked["blocked"] is True

    await omni.async_stop()


def test_wave3_compiled_filters_cloud_pr12_parity_and_curator_dsu() -> None:
    # 1. HAP & HAMH Rust CompiledEntityFilter glob / label / platform parity
    snaps = [
        {"entity_id": "light.living_main", "domain": "light", "labels": ["voice"], "platform": "unihome"},
        {"entity_id": "light.kitchen_debug_1", "domain": "light", "labels": ["voice"], "platform": "unihome"},
        {"entity_id": "switch.desk_lamp_2", "domain": "switch", "labels": ["desk"], "platform": "xiaomi_miot"},
        {"entity_id": "switch.router_power", "domain": "switch", "labels": ["critical"], "platform": "unihome"},
    ]
    hap_out = _filter_hap_snapshots(
        snaps,
        {
            "include_domains": ["light"],
            "include_entity_globs": ["switch.desk_lamp_[0-9]"],
            "exclude_entity_globs": ["light.*_debug_*"],
        },
    )
    assert [s["entity_id"] for s in hap_out] == ["light.living_main", "switch.desk_lamp_2"]

    hamh_pred = compile_hamh_filter({
        "mode": "include",
        "include_mode": "any",
        "domains": ["light", "switch"],
        "exclude_labels": ["critical"],
        "exclude_patterns": ["*_debug_*"],
    })
    assert [s["entity_id"] for s in snaps if hamh_pred(s)] == ["light.living_main", "switch.desk_lamp_2"]

    # 2. PR #12 Cloud BLE/Mesh WAN IP deduplication & `device_info` list fallback
    rows = device_rows(
        {
            "device_info": [
                {
                    "did": "1123996899",
                    "model": "yeelink.light.mbulb3",
                    "name": "筒灯",
                    "pid": 16,
                    "localip": "198.51.100.20",
                    "internet_ip": "198.51.100.20",
                    "isOnline": True,
                },
                {
                    "did": "blt.3.1abc",
                    "model": "miaomiaoce.sensor_ht.t2",
                    "name": "温湿度计",
                    "pid": 6,
                    "localip": "198.51.100.20",
                    "internet_ip": "198.51.100.20",
                    "isOnline": True,
                },
                {
                    "did": "99887766",
                    "model": "xiaomi.router.rd08",
                    "name": "BE6500 Pro",
                    "pid": 0,
                    "localip": "192.168.3.1",
                    "internet_ip": "198.51.100.20",
                    "isOnline": True,
                },
            ]
        },
        "home_device_list",
    )
    parsed = [parse_device(r) for r in rows]
    assert parsed[0] is not None and parsed[0].protocol == "mesh" and parsed[0].ip is None
    assert parsed[1] is not None and parsed[1].protocol == "ble" and parsed[1].ip is None
    assert parsed[2] is not None and parsed[2].protocol == "wifi" and parsed[2].ip == "192.168.3.1"
    nat = get_native_core()
    assert nat.has_cloud_wifi_evidence("198.51.100.20", "198.51.100.20", "", "", "16") is False
    assert nat.has_cloud_wifi_evidence("198.51.100.20", "198.51.100.20", "MyHomeWiFi", "", "16") is True

    # 3. Curator Union-Find cross-integration DSU
    def _rec(eid: str, plat: str, dev_id: str, mac: str, area: str, model: str, dname: str) -> EntityRecord:
        return EntityRecord(
            entity_id=eid,
            domain=eid.split(".")[0],
            platform=plat,
            name=dname,
            raw_name=dname,
            device_id=dev_id,
            via_device_id="",
            device_name=dname,
            manufacturer="Xiaomi",
            model=model,
            area_id=area,
            ha_area_name=area,
            device_class="",
            entity_category="",
            disabled_by="",
            hidden_by="",
            mac=mac,
            strong_ids=(),
            unique_id=eid,
            capabilities={},
            attributes={},
        )

    recs = {
        "climate.uh_ac": _rec("climate.uh_ac", "unihome", "d1", "AA:BB:CC:00:00:01", "living", "xiaomi.airc.r24r00", "客厅空调"),
        "climate.miot_ac": _rec("climate.miot_ac", "xiaomi_miot", "d2", "AA:BB:CC:00:00:01", "living", "xiaomi.airc.r24r00", "客厅空调"),
        "switch.wall_1": _rec("switch.wall_1", "unihome", "d3", "AA:BB:CC:00:00:02", "bed", "lumi.switch.b2naus01", "床头开关"),
        "light.wall_1_wrapped": _rec("light.wall_1_wrapped", "switch_as_x", "d4", "", "bed", "", "床头灯"),
    }
    clusters = _assign_clusters(recs, {"light.wall_1_wrapped": "switch.wall_1"})
    assert recs["climate.uh_ac"].cluster_id == recs["climate.miot_ac"].cluster_id
    assert recs["switch.wall_1"].cluster_id == recs["light.wall_1_wrapped"].cluster_id
    assert len(clusters) == 2


def test_wave3_path_stats_event_gate_urn_protocols_tariff_and_ai() -> None:
    # 1. NativePathStats vs pure-Python PathStats randomized parity
    rnd = random.Random(20261223)
    py_ps = PathStats(window=32, fast_window=8, half_life_s=20.0, outcomes_window=16, use_native_ps=False)
    rs_ps = PathStats(window=32, fast_window=8, half_life_s=20.0, outcomes_window=16, use_native_ps=True)
    assert rs_ps._native_ps is not None and py_ps._native_ps is None
    now = 100.0
    for step in range(400):
        now += rnd.uniform(0.0, 3.0)
        lat = rnd.choice([rnd.uniform(-2.0, 250.0), float("nan"), 0.0, 42.5])
        py_ps.add_latency(lat, now)
        rs_ps.add_latency(lat, now)
        ok = rnd.random() > 0.25
        py_ps.add_outcome(ok, now)
        rs_ps.add_outcome(ok, now)
        if step % 97 == 50:
            py_ps.outcomes.clear()
            rs_ps.outcomes.clear()
        if step % 180 == 179:
            py_ps.clear()
            rs_ps.clear()
        assert py_ps.samples == rs_ps.samples
        assert py_ps.p50() == rs_ps.p50()
        assert py_ps.p95() == rs_ps.p95()
        assert py_ps.p99() == rs_ps.p99()
        assert py_ps.fast_p50() == rs_ps.fast_p50()
        assert py_ps.fail_rate(now, 15.0, 3) == rs_ps.fail_rate(now, 15.0, 3)
        if py_ps.decayed_ewma() is not None:
            assert rs_ps.decayed_ewma() is not None
            assert math.isclose(py_ps.decayed_ewma(), rs_ps.decayed_ewma(), rel_tol=1e-12, abs_tol=1e-12)

    # 2. EventGate (`NativeEventGate`) replay, duplicate, cross-path window & cap
    now_clk = [100.0]
    watch = PathWatch(lambda: now_clk[0])
    watch.kind_down_seen["central_mips"] = 95.0
    gate = EventGate(watch, lambda: now_clk[0])
    assert gate.admit(SimpleNamespace(did="d1", siid=2, eiid=1, source="central_mips", ts=90.0, args=[{"v": 1}])) is False
    assert gate.dropped["replay"] == 1
    ev1 = SimpleNamespace(did="d1", siid=2, eiid=1, source="central_mips", ts=96.0, args=[{"piid": 1, "value": 7}])
    assert gate.admit(ev1) is True
    assert gate.admit(ev1) is False
    assert gate.dropped["duplicate"] == 1
    now_clk[0] += CROSS_PATH_WINDOW_S * 0.5
    ev_other = SimpleNamespace(did="d1", siid=2, eiid=1, source="cloud_mqtt", ts=96.4, args=[{"piid": 1, "value": 7}])
    assert gate.admit(ev_other) is False
    assert gate.dropped["other_path"] == 1
    for idx in range(EVENT_KEEP + 64):
        now_clk[0] += 0.01
        gate.admit(SimpleNamespace(did="d2", siid=3, eiid=1, source="central_mips", ts=now_clk[0], args=[{"seq": idx}]))
    assert len(gate._seen) <= EVENT_KEEP
    assert len(gate._recent) <= EVENT_KEEP

    # 3. MIoT URN zero-alloc parser
    u = Urn.parse("urn:miot-spec-v2:device:air-conditioner:0000A004:xiaomi-r24r00:3")
    assert (u.namespace, u.kind, u.name, u.value, u.vendor, u.version) == (
        "miot-spec-v2",
        "device",
        "air-conditioner",
        "0000A004",
        "xiaomi-r24r00",
        3,
    )
    assert Urn.parse("not-a-urn").name == "not-a-urn"

    # 4. Midea 0xAA UART & Tuya 0x55AA / 0x6699 Rust framing roundtrips
    ac_q = build_ac_query(msg_id=7)
    dt_code, ft_code, body = validate_uart_frame(ac_q, expected_device_type=DeviceType.AIR_CONDITIONER)
    assert dt_code == DeviceType.AIR_CONDITIONER and ft_code == FrameType.QUERY
    assert body[-1] == crc8_calculate(body[:-1])
    bad_midea = bytearray(ac_q)
    bad_midea[-1] ^= 0x55
    with pytest.raises(MideaProtocolError):
        validate_uart_frame(bytes(bad_midea))
    _ = build_ac_set(power_on=True, mode=ACMode.COOL, target_temperature=24.5, fan_speed=ACFanSpeed.HIGH, msg_id=9)
    _ = build_cc_fe_set([(0x0000, 1), (0x0003, 52)], msg_id=11)
    raw_c0 = bytearray(24)
    raw_c0[0] = 0xC0
    raw_c0[1] = 0x01
    raw_c0[2] = (ACMode.COOL << 5) | 0x18  # 24.5 C
    raw_c0[3] = ACFanSpeed.AUTO
    raw_c0[11] = 102  # 26.0 C indoor
    raw_c0[12] = 110  # 30.0 C outdoor
    c0_frame = build_uart_frame(DeviceType.AIR_CONDITIONER, FrameType.REPORT, bytes(raw_c0))
    ac_st = decode_ac_state(c0_frame)
    assert ac_st.power_on is True and ac_st.target_temperature == 24.5 and ac_st.indoor_temperature == 26.0

    local_key = b"0123456789abcdef"
    sess_key = b"fedcba9876543210"
    for ver, cmd_code, pref in (("3.3", CONTROL, PREFIX_55AA), ("3.4", CONTROL_NEW, PREFIX_55AA), ("3.5", CONTROL_NEW, PREFIX_6699)):
        wire = encode_command_frame(
            ver,
            seqno=42,
            cmd=cmd_code,
            payload={"dps": {"1": True, "2": 260}},
            local_key=local_key,
            session_key=sess_key,
            retcode=0,
        )
        fr, consumed = decode_command_frame(wire, version=ver, local_key=local_key, session_key=sess_key, has_retcode=True)
        assert consumed == len(wire) and fr.prefix == pref and fr.seqno == 42 and b'"2":260' in fr.payload
    bad_tuya = bytearray(pack_frame(1, 7, b"hello", prefix=PREFIX_55AA, hmac_key=local_key))
    bad_tuya[-5] ^= 0xFF
    with pytest.raises(TuyaProtocolError):
        unpack_frame(bytes(bad_tuya), hmac_key=local_key, has_retcode=False)

    # 5. SGCC tiered slice cost, period split & 2x2 least-squares calibration
    assert math.isclose(tier_cost(FUJIAN_RESIDENT_TOU, 220.0, 240.0), 10.0 * 0.4983 + 10.0 * 0.5483, rel_tol=1e-12)
    sample_row = {"date": "2026-07-15", "total_usage": 25.0, "peak_usage": 10.0, "valley_usage": 8.0, "flat_usage": 5.0, "tip_usage": 2.0}
    dc = day_cost(FUJIAN_RESIDENT_TOU, sample_row, 220.0)
    parts = day_period_costs(FUJIAN_RESIDENT_TOU, sample_row, 220.0)
    assert math.isclose(sum(parts.values()), dc, rel_tol=1e-12, abs_tol=1e-12)

    daily_by_m: dict[str, list[dict[str, Any]]] = {}
    bills: dict[str, dict[str, Any]] = {}
    true_tf = FUJIAN_RESIDENT_TOU.with_adjust({"peak": 0.06, "tip": 0.06, "valley": -0.22, "flat": 0.0}, "truth")
    for m_idx, (pk, vl) in enumerate(((120.0, 60.0), (80.0, 140.0), (160.0, 90.0), (70.0, 180.0)), start=1):
        m_key = f"2026-0{m_idx}"
        r_m = [{"date": f"{m_key}-01", "total_usage": pk + vl + 40.0, "peak_usage": pk, "valley_usage": vl, "flat_usage": 40.0}]
        daily_by_m[m_key] = r_m
        charge = sum(d["cost"] for d in estimate_month(true_tf, r_m))
        bills[m_key] = {"month": m_key, "total_usage": pk + vl + 40.0, "total_charge": charge}
    fitted = fit_peak_valley(FUJIAN_RESIDENT_TOU, daily_by_m, bills, sorted(daily_by_m))
    assert fitted is not None
    assert math.isclose(fitted.adj("peak"), 0.06, abs_tol=1e-4)
    assert math.isclose(fitted.adj("valley"), -0.22, abs_tol=1e-4)

    # 6. Local AI fast_plan & RuleEngine comparators / cycle detector
    cat = Catalog(
        devices={
            "d1": AiDevice(
                did="did_1",
                name="台灯",
                room="书房",
                kind="light",
                props=(
                    AiProp(id="light.on", siid=2, piid=1, type="bool", readable=True, writable=True),
                    AiProp(id="light.brightness", siid=2, piid=2, type="int", readable=True, writable=True, min=1, max=100),
                ),
                actions=(),
            ),
            "d2": AiDevice(
                did="did_2",
                name="空调",
                room="主卧",
                kind="air-conditioner",
                props=(
                    AiProp(id="air-conditioner.on", siid=2, piid=1, type="bool", readable=True, writable=True),
                    AiProp(id="air-conditioner.target-temperature", siid=2, piid=2, type="float", readable=True, writable=True, min=16.0, max=31.0),
                ),
                actions=(),
            ),
        }
    )
    fp1 = fast_plan("请帮我把书房台灯亮度调到百分之六十吧", cat)
    assert fp1 is not None and fp1.kind == KIND_BRIGHTNESS and fp1.value == 60
    fp2 = fast_plan("麻烦把主卧的空调调到二十五度", cat)
    assert fp2 is not None and fp2.kind == KIND_TEMPERATURE and fp2.value == 25
    fp3 = fast_plan("Please kindly turn the 台灯 off for me", cat)
    assert fp3 is not None and fp3.kind == KIND_OFF and fp3.value is False
    fp4 = fast_plan("打开书房台灯", cat)
    assert fp4 is not None and fp4.kind == KIND_ON and fp4.value is True

    assert _cmp("eq", True, 1) is False
    assert _cmp("eq", 25, 25.0) is True
    assert _cmp("gt", True, 0) is False
    assert _cmp("ge", 26.0, 26) is True
    assert in_window(23 * 60 + 45, "22:30", "06:30") is True
    assert in_window(12 * 60, "22:30", "06:30") is False
    cyc = find_cycle([
        {"id": "r_a", "actions": [{"device": "d1", "prop": "light.on"}], "triggers": [{"type": "state", "device": "d2", "prop": "ac.on"}]},
        {"id": "r_b", "actions": [{"device": "d2", "prop": "ac.on"}], "triggers": [{"type": "state", "device": "d1", "prop": "light.on"}]},
    ])
    assert cyc == ["r_a", "r_b", "r_a"]
