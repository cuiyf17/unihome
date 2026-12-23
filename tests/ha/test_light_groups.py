# ruff: noqa: E402, F401, F811, F821, F822
"""Regression tests for native UniHome Light Group backend, HA entity & WS API."""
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


from types import SimpleNamespace
from typing import Any

from homeassistant.core import Context

from custom_components.unihome.const import DEFAULT_OPTIONS, LIVE_KEYS
from custom_components.unihome.core.light_groups import UniHomeLightGroupEntity, normalize_light_groups
from custom_components.unihome.light import UniHomeLight
from unihome.core.types import DeviceInfo, TransportKind
_load_split_part('_test_light_groups_part_1', globals())
_load_split_part('_test_light_groups_part_2', globals())


async def test_light_group_sync_rapid_double_toggle_during_inflight_sync(hass, monkeypatch):
    """A rapid opposite toggle of l1 during in-flight turn_on(l2) immediately reverses and re-syncs l2 OFF."""
    import asyncio
    import custom_components.unihome.core.light_groups as lg_mod

    monkeypatch.setattr(lg_mod, "_SYNC_DEBOUNCE_MESH_CLOUD_S", 0.02)
    monkeypatch.setattr(lg_mod, "_SYNC_CMD_VERIFY_S", 0.04)

    hass.states = _FakeStates()
    hass.states.async_set("light.l1", "off", {})
    hass.states.async_set("light.l2", "off", {})
    ent, _ = _mk_sync_group(hass, ["light.l1", "light.l2"])
    ent._refresh_consensus()

    in_flight_started = asyncio.Event()
    release_in_flight = asyncio.Event()
    calls: list[tuple[str, list[str]]] = []

    async def _slow_call(domain: str, service: str, data: dict, **kw):
        calls.append((service, list(data["entity_id"])))
        ctx = kw.get("context")
        if service == "turn_on" and not in_flight_started.is_set():
            in_flight_started.set()
            await release_in_flight.wait()
        for eid in data["entity_id"]:
            hass.states.async_set(eid, "on" if service == "turn_on" else "off", {})
            ent._on_member_event(
                SimpleNamespace(
                    context=ctx,
                    data={
                        "entity_id": eid,
                        "old_state": SimpleNamespace(entity_id=eid, state="off" if service == "turn_on" else "on"),
                        "new_state": SimpleNamespace(entity_id=eid, state="on" if service == "turn_on" else "off"),
                    },
                )
            )

    hass.services = SimpleNamespace(async_call=_slow_call)

    # Toggle l1 ON -> debounce launches in-flight turn_on(l2).
    hass.states.async_set("light.l1", "on", {})
    ent._on_member_event(
        SimpleNamespace(
            data={
                "entity_id": "light.l1",
                "old_state": SimpleNamespace(entity_id="light.l1", state="off"),
                "new_state": SimpleNamespace(entity_id="light.l1", state="on"),
            }
        )
    )
    await asyncio.wait_for(in_flight_started.wait(), timeout=1.0)
    assert ent._sync_sending is True
    assert ent._sync_target_on is True

    # Rapid double-toggle: user flips l1 back OFF while turn_on(l2) is still awaiting!
    hass.states.async_set("light.l1", "off", {})
    ent._on_member_event(
        SimpleNamespace(
            data={
                "entity_id": "light.l1",
                "old_state": SimpleNamespace(entity_id="light.l1", state="on"),
                "new_state": SimpleNamespace(entity_id="light.l1", state="off"),
            }
        )
    )
    assert ent._sync_target_on is False
    assert ent._sync_reschedule is True
    assert ent._sync_retries == 0

    # Release turn_on(l2); prompt 0.05s re-sync must turn l2 back OFF!
    release_in_flight.set()
    await asyncio.sleep(0.10)
    assert calls == [("turn_on", ["light.l2"]), ("turn_off", ["light.l2"])]
    assert hass.states.get("light.l2").state == "off"
    assert ent._consensus_on is False
    ent._cancel_sync_work()


async def test_light_group_cmd_inflight_suppresses_duplicate_member_sync(hass, monkeypatch):
    """While async_turn_on is mid-flight (_group_cmd_inflight=True), partial member events must not schedule sync."""
    import asyncio
    import custom_components.unihome.core.light_groups as lg_mod

    monkeypatch.setattr(lg_mod, "_SYNC_DEBOUNCE_MESH_CLOUD_S", 0.02)
    monkeypatch.setattr(lg_mod, "_SYNC_CMD_VERIFY_S", 0.05)

    hass.states = _FakeStates()
    for eid in ("light.l1", "light.l2", "light.l3"):
        hass.states.async_set(eid, "off", {})
    ent, _ = _mk_sync_group(hass, ["light.l1", "light.l2", "light.l3"])
    ent._refresh_consensus()

    cmd_started = asyncio.Event()
    cmd_release = asyncio.Event()
    calls: list[tuple[str, list[str]]] = []

    async def _group_call(domain: str, service: str, data: dict, **_kw):
        eids = data["entity_id"] if isinstance(data["entity_id"], list) else [data["entity_id"]]
        calls.append((service, list(eids)))
        cmd_started.set()
        await cmd_release.wait()
        for eid in eids:
            hass.states.async_set(eid, "on", {})

    hass.services = SimpleNamespace(async_call=_group_call)

    task = asyncio.create_task(ent.async_turn_on())
    await asyncio.wait_for(cmd_started.wait(), timeout=1.0)
    assert ent._group_cmd_inflight is True

    # l1 reports ON mid-flight while l2, l3 are still OFF -> sync timer must NOT be armed!
    hass.states.async_set("light.l1", "on", {})
    ent._on_member_event(
        SimpleNamespace(
            data={
                "entity_id": "light.l1",
                "old_state": SimpleNamespace(entity_id="light.l1", state="off"),
                "new_state": SimpleNamespace(entity_id="light.l1", state="on"),
            }
        )
    )
    assert ent._sync_handle is None
    await asyncio.sleep(0.04)
    assert len(calls) == 1  # No duplicate sync calls fired mid-flight!

    # Release group turn_on; verify timer sees all 3 ON and fires 0 extra calls.
    cmd_release.set()
    await task
    assert ent._group_cmd_inflight is False
    for eid in ("light.l1", "light.l2", "light.l3"):
        ent._on_member_event(
            SimpleNamespace(
                data={
                    "entity_id": eid,
                    "old_state": SimpleNamespace(entity_id=eid, state="off"),
                    "new_state": SimpleNamespace(entity_id=eid, state="on"),
                }
            )
        )
    await asyncio.sleep(0.07)
    assert len(calls) == 1
    assert ent._consensus_on is True
    ent._cancel_sync_work()


async def test_light_turn_on_orders_on_before_brightness_and_ct():
    """UniHomeLight.async_turn_on places 'on': True first in values before brightness and color_temp."""
    from unihome.core.entities import EntityDesc, Platform

    desc = EntityDesc(
        platform=Platform.LIGHT,
        key="light_2",
        name="Mesh Lamp",
        siid=2,
        props={
            "on": SimpleNamespace(siid=2, piid=1, unit="", value_list=()),
            "brightness": SimpleNamespace(siid=2, piid=2, unit="", value_list=()),
            "color_temp": SimpleNamespace(siid=2, piid=3, unit="kelvin", value_list=()),
        },
        options={"brightness_range": (1, 100), "color_temp_kelvin": (2700, 6500)},
    )
    written: list[dict[tuple[int, int], Any]] = []
    values_store: dict[tuple[int, int], Any] = {(2, 1): False}

    class _FakeRt:
        def __init__(self) -> None:
            self.hub = SimpleNamespace(
                prop=lambda _did, siid, piid: values_store.get((siid, piid)),
                spec_for=lambda _did: None,
            )

        @staticmethod
        def device_info(_info: Any) -> None:
            return None

        @staticmethod
        def value(_did: str, siid: int, piid: int) -> Any:
            return values_store.get((siid, piid))

        async def async_set(self, _did: str, out: dict[tuple[int, int], Any]) -> None:
            written.append(dict(out))
            values_store.update(out)

    ent = UniHomeLight(_FakeRt(), SimpleNamespace(did="mesh_1", model="yeelink.light.mesh1", name="Lamp"), desc)
    ent.async_write_ha_state = lambda *_, **__: None  # type: ignore[method-assign]

    role_calls: list[dict[str, Any]] = []
    orig_set_roles = ent.async_set_roles

    async def _spy_set_roles(vals):
        role_calls.append(dict(vals))
        await orig_set_roles(vals)

    ent.async_set_roles = _spy_set_roles  # type: ignore[method-assign]

    # Turning on from OFF with brightness + color_temp must put "on": True FIRST!
    await ent.async_turn_on(brightness=255, color_temp_kelvin=4000)
    assert len(role_calls) == 1
    assert list(role_calls[0].keys()) == ["on", "brightness", "color_temp"]
    assert role_calls[0] == {"on": True, "brightness": 100, "color_temp": 4000}
    assert list(written[0].keys()) == [(2, 1), (2, 2), (2, 3)]

    # Already ON with brightness only still preserves non-redundant behavior.
    role_calls.clear()
    await ent.async_turn_on(brightness=128)
    assert list(role_calls[0].keys()) == ["brightness"]

    # Bare turn_on() while already ON still sends {"on": True}.
    role_calls.clear()
    await ent.async_turn_on()
    assert role_calls[0] == {"on": True}


async def test_light_group_four_plane_preserves_capabilities_across_config_update_and_failover():
    """Config updates while a member is offline keep surviving learned caps and drop removed members cleanly."""
    from homeassistant.components.light import ColorMode

    state_map = {
        "light.rgb": SimpleNamespace(
            entity_id="light.rgb",
            state="on",
            attributes={
                "friendly_name": "客厅灯带",
                "supported_color_modes": ["rgb", "color_temp"],
                "min_color_temp_kelvin": 2000,
                "max_color_temp_kelvin": 6500,
                "effect_list": ["Strobe", "Relax"],
                "supported_features": 32,
            },
        ),
        "light.cct": SimpleNamespace(
            entity_id="light.cct",
            state="on",
            attributes={
                "friendly_name": "主灯",
                "supported_color_modes": ["color_temp"],
                "min_color_temp_kelvin": 2700,
                "max_color_temp_kelvin": 5700,
                "supported_features": 32,
            },
        ),
    }

    async def _async_call(domain, service, data, **_kw):
        calls.append((domain, service, dict(data)))

    calls: list[tuple[str, str, dict[str, Any]]] = []
    hass = SimpleNamespace(
        states=SimpleNamespace(get=lambda eid: state_map.get(eid)),
        services=SimpleNamespace(async_call=_async_call),
        loop=None,
    )
    ent = UniHomeLightGroupEntity(
        SimpleNamespace(),
        "g_caps",
        {
            "id": "g_caps",
            "name": "客厅灯组",
            "room": "客厅",
            "entities": ["light.rgb", "light.cct"],
            "member_dids": ["d_rgb", "d_cct"],
            "sync_on_off": False,
        },
    )
    ent.hass = hass  # type: ignore[assignment]
    ent.async_write_ha_state = lambda *_, **__: None  # type: ignore[method-assign]

    assert ColorMode.RGB in ent.supported_color_modes
    assert ColorMode.COLOR_TEMP in ent.supported_color_modes
    assert ent.min_color_temp_kelvin == 2000
    assert ent.max_color_temp_kelvin == 6500
    assert ent.effect_list == ["Strobe", "Relax"]

    # Both go unavailable with empty attributes (e.g. primary/backup gateway switch), and group config updates
    state_map["light.rgb"] = SimpleNamespace(entity_id="light.rgb", state="unavailable", attributes={})
    state_map["light.cct"] = SimpleNamespace(entity_id="light.cct", state="unavailable", attributes={})
    ent.update_group_config(
        {
            "id": "g_caps",
            "name": "客厅主灯组",
            "room": "客厅",
            "entities": ["light.rgb", "light.cct", "switch.aux"],
            "member_dids": ["d_rgb", "d_cct", "d_aux"],
            "sync_on_off": True,
        }
    )

    assert ColorMode.RGB in ent.supported_color_modes
    assert ColorMode.COLOR_TEMP in ent.supported_color_modes
    assert ent.min_color_temp_kelvin == 2000
    assert ent.max_color_temp_kelvin == 6500
    assert ent.effect_list == ["Strobe", "Relax"]

    rec_rgb = ent._members.member("light.rgb")
    assert rec_rgb is not None
    assert rec_rgb.identity.did == "d_rgb"
    assert rec_rgb.identity.name == "客厅灯带"
    assert rec_rgb.availability.available is False
    assert rec_rgb.control.sync_participant is True

    # Turn-on while live attrs are still sparse uses learned per-member capabilities without dropping RGB/Effect
    await ent.async_turn_on(rgb_color=(10, 20, 30), effect="Strobe")
    light_calls = [c for c in calls if c[0] == "light"]
    assert len(light_calls) >= 1
    assert any(c[2].get("rgb_color") == (10, 20, 30) and c[2].get("effect") == "Strobe" for c in light_calls)

    # Removing light.rgb drops RGB and Strobe cleanly while surviving offline light.cct retains COLOR_TEMP & bounds
    ent.update_group_config(
        {
            "id": "g_caps",
            "name": "客厅主灯组",
            "room": "客厅",
            "entities": ["light.cct", "switch.aux"],
            "member_dids": ["d_cct", "d_aux"],
            "sync_on_off": True,
        }
    )
    assert ent.supported_color_modes == {ColorMode.COLOR_TEMP}
    assert ent.min_color_temp_kelvin == 2700
    assert ent.max_color_temp_kelvin == 5700
    assert ent.effect_list is None

