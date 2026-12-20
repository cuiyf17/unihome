"""Regression tests for UniHome audit slice S4b_cc_entities."""
from __future__ import annotations

import datetime as dt
import time
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.unihome import device_trigger as dt_mod
from custom_components.unihome.binary_sensor import UniHomeBinarySensor
from custom_components.unihome.device_tracker import UniHomeTracker
from custom_components.unihome.entity import EntityManager, UniHomeEntity
from custom_components.unihome.event import UniHomeEvent
from custom_components.unihome.scene import UniHomeScene
from custom_components.unihome.sensor import _LINK_STAT_COALESCE_S, UniHomeLinkStat, UniHomeSensor
from custom_components.unihome.switch import UniHomeG2hIrSwitch
from custom_components.unihome.text import MAX_LEN, UniHomeText
from unihome.core.customizes import store as customizes_store
from unihome.core.entities import EntityDesc, EventRef, Platform, PropRef
from unihome.core.types import DeviceInfo

from .conftest import DOMAIN


class _FakeRt:
    """Minimal runtime stub for unit-level entity and manager tests."""

    def __init__(self, hass: Any = None) -> None:
        self.hass = hass
        self.entry = SimpleNamespace(entry_id="e_s4b", options={})
        self.language = "en"
        self.values: dict[tuple[str, int, int], Any] = {}
        self.lists: dict[tuple[str, int, int], list[tuple[Any, str]]] = {}
        self.last_seen: dict[str, float] = {}
        self.extra_map: dict[str, dict[str, Any]] = {}
        self.avail_map: dict[str, bool] = {}
        self.specs: dict[str, Any] = {}
        self.devs: dict[str, DeviceInfo] = {}
        self.excluded: set[str] = set()
        self.hub = SimpleNamespace(
            device=lambda did: self.devs.get(did) or SimpleNamespace(did=did, model="m.1", extra=self.extra_map.get(did)),
            spec_for=lambda did: self.specs.get(did),
            ensure_spec=self._async_ensure_spec,
            overrides=None,
            entities=self._async_entities,
        )
        self.descs_map: dict[str, list[Any]] = {}
        self.manager = EntityManager(self)  # type: ignore[arg-type]

    async def _async_ensure_spec(self, did: str) -> Any:
        return self.specs.get(did)

    async def _async_entities(self, did: str) -> list[Any]:
        return list(self.descs_map.get(did, ()))

    def value(self, did: str, siid: int, piid: int) -> Any:
        return self.values.get((did, siid, piid))

    def value_list(self, did: str, siid: int, piid: int) -> list[tuple[Any, str]]:
        return list(self.lists.get((did, siid, piid), ()))

    def available(self, did: str) -> bool:
        return self.avail_map.get(did, True)

    def option(self, key: str, default: Any = None) -> Any:
        return self.entry.options.get(key, default)

    def device_info(self, info: Any) -> dict[str, Any]:
        return {"identifiers": {(DOMAIN, info.did)}, "name": getattr(info, "name", info.did)}

    def subscribe(self, _did: str, _cb: Any) -> Any:
        return lambda: None

    async def localize(self, _did: str, descs: list[Any]) -> list[Any]:
        return descs

    def apply_display(self, _did: str, descs: list[Any]) -> list[Any]:
        return descs


# ---------------------------------------------------------------------------
# [18] UniHomeSensor restored state parsing (timestamp/uptime/date/enum/numeric)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sensor_restores_timestamp_uptime_date_enum_and_unitless_numeric(hass: Any) -> None:
    rt = _FakeRt(hass)
    info = DeviceInfo(did="d1", model="fake.sensor.v1", name="Sensor")

    async def _restore_sensor(desc: EntityDesc, raw_state: str | None) -> UniHomeSensor:
        ent = UniHomeSensor(rt, info, desc)
        ent.hass = hass
        ent.entity_id = f"sensor.{desc.key}"

        async def _fake_last_state() -> Any:
            return SimpleNamespace(state=raw_state) if raw_state is not None else None

        ent.async_get_last_state = _fake_last_state  # type: ignore[method-assign]
        await ent.async_added_to_hass()
        return ent

    # timestamp (tz-aware & naive)
    ts_desc = EntityDesc(platform=Platform.SENSOR, key="ts1", name="TS", siid=2, device_class="timestamp", props={"value": PropRef(2, 1)})
    ent_ts = await _restore_sensor(ts_desc, "2026-12-17T10:00:00+00:00")
    assert isinstance(ent_ts.native_value, dt.datetime) and ent_ts.native_value.tzinfo is not None
    ent_ts_naive = await _restore_sensor(ts_desc, "2026-12-17T10:00:00")
    assert isinstance(ent_ts_naive.native_value, dt.datetime) and ent_ts_naive.native_value.tzinfo is dt.UTC
    ent_ts_bad = await _restore_sensor(ts_desc, "not-a-timestamp")
    assert ent_ts_bad.native_value is None

    # uptime (non-numeric even if state_class option accidentally passed)
    up_desc = EntityDesc(
        platform=Platform.SENSOR,
        key="up1",
        name="Uptime",
        siid=2,
        device_class="uptime",
        props={"value": PropRef(2, 2)},
        options={"state_class": "measurement"},
    )
    ent_up = await _restore_sensor(up_desc, "2026-12-17T08:30:00Z")
    assert ent_up._attr_state_class is None
    assert isinstance(ent_up.native_value, dt.datetime) and ent_up.native_value.tzinfo is not None

    # date
    date_desc = EntityDesc(platform=Platform.SENSOR, key="d1", name="Date", siid=2, device_class="date", props={"value": PropRef(2, 3)})
    ent_date = await _restore_sensor(date_desc, "2026-12-17")
    assert ent_date.native_value == dt.date(2026, 12, 17)
    ent_date_bad = await _restore_sensor(date_desc, "bad-date")
    assert ent_date_bad.native_value is None

    # enum validated against options
    rt.lists[("d1", 2, 4)] = [(0, "Low"), (1, "High")]
    enum_desc = EntityDesc(platform=Platform.SENSOR, key="e1", name="Mode", siid=2, device_class="enum", props={"value": PropRef(2, 4)})
    ent_enum_ok = await _restore_sensor(enum_desc, "High")
    assert ent_enum_ok.native_value == "High"
    ent_enum_stale = await _restore_sensor(enum_desc, "ObsoleteMode")
    assert ent_enum_stale.native_value is None

    # numeric without state_class (via unit or unitless numeric) and plain text preserved
    unit_no_sc = EntityDesc(platform=Platform.SENSOR, key="p1", name="Power", siid=2, unit="W", props={"value": PropRef(2, 5)})
    ent_unit = await _restore_sensor(unit_no_sc, "12.5")
    assert ent_unit.native_value == 12.5
    ent_unit_bad = await _restore_sensor(unit_no_sc, "invalid")
    assert ent_unit_bad.native_value is None

    plain_desc = EntityDesc(platform=Platform.SENSOR, key="txt1", name="Note", siid=2, props={"value": PropRef(2, 6)})
    ent_plain_num = await _restore_sensor(plain_desc, "42")
    assert ent_plain_num.native_value == 42
    ent_plain_str = await _restore_sensor(plain_desc, "idle")
    assert ent_plain_str.native_value == "idle"


# ---------------------------------------------------------------------------
# [83] device_trigger does not fire when initial state is unknown (None)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_device_trigger_ignores_unknown_initial_state_transition(hass: Any) -> None:
    from homeassistant.helpers.dispatcher import async_dispatcher_send

    did = "door_1"
    dev_reg = dr.async_get(hass)
    ha_dev = dev_reg.async_get_or_create(config_entry_id="ce1", identifiers={(DOMAIN, did)}, name="Door")

    desc = EntityDesc(
        platform=Platform.BINARY_SENSOR,
        key="contact_2_1",
        name="Contact",
        siid=2,
        device_class="door",
        props={"value": PropRef(2, 1)},
    )
    rt = _FakeRt(hass)
    rt.entry.runtime_data = rt
    rt.manager.descs[did] = [desc]
    hass.config_entries.async_entries = lambda domain=None: [rt.entry] if domain in (None, DOMAIN) else []

    closed_fires: list[dict[str, Any]] = []
    opened_fires: list[dict[str, Any]] = []
    unsub_closed = await dt_mod.async_attach_trigger(
        hass,
        {"platform": "device", "domain": DOMAIN, "device_id": ha_dev.id, "type": "closed", "subtype": "contact_2_1"},
        closed_fires.append,
    )
    unsub_opened = await dt_mod.async_attach_trigger(
        hass,
        {"platform": "device", "domain": DOMAIN, "device_id": ha_dev.id, "type": "opened", "subtype": "contact_2_1"},
        opened_fires.append,
    )

    try:
        # Initial unknown (None) -> True (closed for door contact-state, inverted to False): must NOT fire closed!
        rt.values[(did, 2, 1)] = True
        async_dispatcher_send(hass, f"{DOMAIN}_push_{did}", "prop", (2, 1))
        await hass.async_block_till_done()
        assert closed_fires == []
        assert opened_fires == []

        # Real transition: False (closed) -> True (opened) fires opened
        rt.values[(did, 2, 1)] = False
        async_dispatcher_send(hass, f"{DOMAIN}_push_{did}", "prop", (2, 1))
        await hass.async_block_till_done()
        assert len(opened_fires) == 1
        assert closed_fires == []

        # Real transition: True (opened) -> False (closed) fires closed
        rt.values[(did, 2, 1)] = True
        async_dispatcher_send(hass, f"{DOMAIN}_push_{did}", "prop", (2, 1))
        await hass.async_block_till_done()
        assert len(closed_fires) == 1
    finally:
        unsub_closed()
        unsub_opened()


# ---------------------------------------------------------------------------
# [96] EntityManager.forget and _did_registry_entries isolate prefix-overlapping DIDs
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_entity_manager_forget_and_registry_lookup_isolate_prefix_dids(hass: Any) -> None:
    rt = _FakeRt(hass)
    mgr = rt.manager
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)

    dev_a = dev_reg.async_get_or_create(config_entry_id="e_s4b", identifiers={(DOMAIN, "a")}, name="Dev A")
    dev_ab = dev_reg.async_get_or_create(config_entry_id="e_s4b", identifiers={(DOMAIN, "a_b")}, name="Dev AB")
    rt.devs["a"] = DeviceInfo(did="a", model="m.a", name="Dev A")
    rt.devs["a_b"] = DeviceInfo(did="a_b", model="m.ab", name="Dev AB")
    rt.descs_map["a"] = [
        EntityDesc(platform=Platform.SENSOR, key="s1", name="S1", siid=2, props={"value": PropRef(2, 1)}),
        EntityDesc(platform=Platform.SENSOR, key="s_dis", name="Dis", siid=2, disabled=True, props={"value": PropRef(2, 2)}),
    ]
    rt.descs_map["a_b"] = [
        EntityDesc(platform=Platform.SENSOR, key="s1", name="AB S1", siid=2, props={"value": PropRef(2, 1)}),
    ]

    reg_a = ent_reg.async_get_or_create("sensor", DOMAIN, "a_s1", config_entry=rt.entry, device_id=dev_a.id)
    reg_ab = ent_reg.async_get_or_create("sensor", DOMAIN, "a_b_s1", config_entry=rt.entry, device_id=dev_ab.id)
    # Also test an orphan entry without device_id whose prefix starts with "a_b_"
    reg_ab_unlinked = ent_reg.async_get_or_create("sensor", DOMAIN, "a_b_sensor_9_9", config_entry=rt.entry)

    mgr.register("sensor", lambda _ents: None, lambda r, i, d, u: UniHomeSensor(r, i, d, u))
    await mgr.async_add_device("a")
    await mgr.async_add_device("a_b")

    entries_a = mgr._did_registry_entries(ent_reg, "a")
    assert reg_a in entries_a
    assert reg_ab not in entries_a
    assert reg_ab_unlinked not in entries_a

    dropped = mgr.forget("a")
    assert len(dropped) == 2
    assert "a_b_s1" in mgr.known
    assert "a_b_s1" in mgr.objects
    assert "a_b" in mgr.descs
    assert "a_s1" not in mgr.known
    assert "a_s_dis" not in mgr.known


# ---------------------------------------------------------------------------
# [97] Incremental async_add_device preserves primary_done
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_incremental_add_device_preserves_primary_done(hass: Any) -> None:
    rt = _FakeRt(hass)
    mgr = rt.manager
    rt.devs["d1"] = DeviceInfo(did="d1", model="m.sw", name="Switch")
    d_prim1 = EntityDesc(platform=Platform.SWITCH, key="sw_2", name="Main", siid=2, primary=True, props={"on": PropRef(2, 1)})
    d_prim2 = EntityDesc(platform=Platform.SWITCH, key="sw_3", name="Aux Primary", siid=3, primary=True, props={"on": PropRef(3, 1)})
    rt.descs_map["d1"] = [d_prim1]
    mgr.register("switch", lambda _ents: None, lambda r, i, d, u: UniHomeEntity(r, i, d, u))

    assert await mgr.async_add_device("d1") == 1
    assert mgr.objects["d1_sw_2"]._attr_name is None

    # Incremental build discovers a second primary entity; must keep explicit name.
    mgr._built.pop("d1", None)
    rt.descs_map["d1"] = [d_prim1, d_prim2]
    assert await mgr.async_add_device("d1") == 1
    assert mgr.objects["d1_sw_3"]._attr_name == "Aux Primary"


# ---------------------------------------------------------------------------
# [107] UniHomeLinkStat availability during coalesce + immediate write cache update
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_link_stat_coalesce_preserves_avail_changes_and_updates_immediate_cache(hass: Any) -> None:
    rt = _FakeRt(hass)
    rt.extra_map["d1"] = {"rssi": -60}
    desc = EntityDesc(key="link_rssi", name="RSSI", platform=Platform.SENSOR, siid=0, options={"stat": "rssi"})
    ent = UniHomeLinkStat(rt, DeviceInfo(did="d1", model="m"), desc, False)
    ent.hass = hass

    writes: list[tuple[bool, Any]] = []
    orig_write = ent.async_write_ha_state

    def _cap() -> None:
        writes.append((ent.available, ent.native_value))
        orig_write()

    ent.async_write_ha_state = _cap  # type: ignore[method-assign]

    # Initial push sets baseline
    ent._on_push("device", None)
    assert writes == [(True, -60)]

    # Start 60s coalesce timer on >= 3 dBm RSSI delta
    rt.extra_map["d1"] = {"rssi": -66}
    ent._on_push("device", None)
    assert ent._coalesce_handle is not None

    # Availability flip during coalesce window MUST cancel timer and write immediately
    rt.avail_map["d1"] = False
    ent._on_push("avail", None)
    assert ent._coalesce_handle is None
    assert writes[-1] == (False, -66)

    # Restore availability -> immediate write
    rt.avail_map["d1"] = True
    ent._on_push("avail", None)
    assert writes[-1] == (True, -66)

    # Simulate >60s elapsed -> _schedule_coalesced_write takes immediate branch; cache must update
    ent._last_write_ts = ent._last_write_ts - (_LINK_STAT_COALESCE_S + 1.0)
    rt.extra_map["d1"] = {"rssi": -72}
    ent._on_push("device", None)
    assert ent._coalesce_handle is None
    assert writes[-1] == (True, -72)
    assert ent._last_val == -72

    # Same value pushed again -> no timer scheduled
    ent._on_push("device", None)
    assert ent._coalesce_handle is None


# ---------------------------------------------------------------------------
# [169] Do not override @final async_write_ha_state; use _async_write_ha_state
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_no_override_final_async_write_ha_state_and_callback_hook_runs(hass: Any) -> None:
    assert "async_write_ha_state" not in UniHomeEntity.__dict__
    assert "async_write_ha_state" not in UniHomeSensor.__dict__
    assert "_async_write_ha_state" in UniHomeEntity.__dict__
    assert "_async_write_ha_state" in UniHomeSensor.__dict__

    rt = _FakeRt(hass)
    rt.values[("d1", 2, 1)] = 21.0
    desc = EntityDesc(
        platform=Platform.SENSOR,
        key="temp",
        name="Temp",
        siid=2,
        device_class="temperature",
        unit="°C",
        props={"value": PropRef(2, 1)},
        options={"state_class": "measurement"},
    )
    ent = UniHomeSensor(rt, DeviceInfo(did="d1", model="m"), desc)
    ent.hass = hass
    await ent.async_added_to_hass()

    # Schedule a coalesce handle, then simulate HA async_update_ha_state -> _async_write_ha_state()
    ent._last_write_ts = time.monotonic()
    rt.values[("d1", 2, 1)] = 22.0
    ent._schedule_coalesced_write(60.0)
    assert ent._coalesce_handle is not None
    ent._async_write_ha_state()
    assert ent._coalesce_handle is None
    assert ent._last_emitted == (True, 22.0)


# ---------------------------------------------------------------------------
# [170] UniHomeEvent sets _attr_device_class
# ---------------------------------------------------------------------------


def test_unihome_event_sets_device_class() -> None:
    rt = _FakeRt()
    info = DeviceInfo(did="ev1", model="m.ev")
    d_doorbell = EntityDesc(
        platform=Platform.EVENT,
        key="ev_ring",
        name="Doorbell",
        siid=2,
        device_class="doorbell",
        events={"event": EventRef(2, 1)},
    )
    ev = UniHomeEvent(rt, info, d_doorbell)
    assert str(ev._attr_device_class) == "doorbell"

    d_bad = EntityDesc(
        platform=Platform.EVENT,
        key="ev_bad",
        name="Bad",
        siid=2,
        device_class="unknown_dc",
        events={"event": EventRef(2, 2)},
    )
    ev_bad = UniHomeEvent(rt, info, d_bad)
    assert getattr(ev_bad, "_attr_device_class", None) is None


# ---------------------------------------------------------------------------
# [171] Event-loop non-blocking customizes preload in EntityManager & BinarySensor
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_no_event_loop_blocking_load_customizes(
    hass: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(customizes_store, "_use_rodata", lambda: False)
    customizes_store.clear_shipped_cache()
    assert customizes_store._shipped.cache_info().currsize == 0

    # 1. BinarySensor __init__ on running event loop must not call load_customizes() when cache is cold
    rt = _FakeRt(hass)
    info = DeviceInfo(did="m1", model="lumi.sensor_motion.v2", name="Motion")
    rt.devs["m1"] = info
    desc = EntityDesc(
        platform=Platform.BINARY_SENSOR,
        key="motion_2_1",
        name="Motion",
        siid=2,
        device_class="motion",
        props={"value": PropRef(2, 1)},
    )
    calls = 0
    orig_load = customizes_store.load_customizes

    def _spy_load(*a: Any, **kw: Any) -> Any:
        nonlocal calls
        calls += 1
        return orig_load(*a, **kw)

    monkeypatch.setattr(customizes_store, "load_customizes", _spy_load)
    bs = UniHomeBinarySensor(rt, info, desc)
    assert calls == 0
    assert bs._motion_timeout == 90.0

    # async_added_to_hass preloads _shipped off-loop via executor/to_thread before resolving
    bs.hass = hass
    await bs.async_added_to_hass()
    assert customizes_store._shipped.cache_info().currsize == 1

    # 2. EntityManager._raw_descriptions preloads _shipped even when hub.overrides is not None
    customizes_store.clear_shipped_cache()
    rt.hub.overrides = customizes_store.Customizes()
    exec_calls: list[Any] = []

    async def _fake_exec(fn: Any, *args: Any) -> Any:
        exec_calls.append(fn)
        return fn(*args)

    hass.async_add_executor_job = _fake_exec
    rt.devs["m1"] = info
    rt.descs_map["m1"] = [desc]
    await rt.manager._raw_descriptions("m1")
    assert customizes_store._shipped in exec_calls
    customizes_store.clear_shipped_cache()


# ---------------------------------------------------------------------------
# [208] Scene, G2H IR Switch slots, Tracker unrecorded union, Text 255-char clamp
# ---------------------------------------------------------------------------


def test_p3_entity_consistency_fixes() -> None:
    # UniHomeScene: has_entity_name + dynamic extra_state_attributes
    rt = _FakeRt()
    sc = UniHomeScene(rt, {"id": "sc_1", "name": "Evening", "home_id": "h_old"})
    assert sc.has_entity_name is True
    assert sc.extra_state_attributes == {"scene_id": "sc_1", "home_id": "h_old"}
    sc.home_id = "h_new"
    assert sc.extra_state_attributes == {"scene_id": "sc_1", "home_id": "h_new"}

    # UniHomeG2hIrSwitch.__slots__ includes _sync_task
    assert "_sync_task" in UniHomeG2hIrSwitch.__slots__
    sw = UniHomeG2hIrSwitch(rt, "cam1", {"enabled": True, "host": "192.0.2.1"})
    assert sw._sync_task is None

    # UniHomeTracker._unrecorded_attributes is union with UniHomeEntity
    assert UniHomeEntity._unrecorded_attributes <= UniHomeTracker._unrecorded_attributes
    assert "address" in UniHomeTracker._unrecorded_attributes

    # UniHomeText.native_value clamps to MAX_LEN (255)
    txt_desc = EntityDesc(platform=Platform.TEXT, key="note", name="Note", siid=2, props={"value": PropRef(2, 1)})
    txt = UniHomeText(rt, DeviceInfo(did="t1", model="m"), txt_desc)
    rt.values[("t1", 2, 1)] = "x" * 300
    assert txt.native_value == "x" * MAX_LEN
    assert len(txt.native_value) == 255
    rt.values[("t1", 2, 1)] = None
    assert txt.native_value is None
