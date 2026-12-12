"""Regression tests for native UniHome Light Group backend, HA entity & WS API."""
from __future__ import annotations

from types import SimpleNamespace

from custom_components.unihome.const import DEFAULT_OPTIONS, LIVE_KEYS
from custom_components.unihome.core.light_groups import UniHomeLightGroupEntity, normalize_light_groups
from unihome.core.types import DeviceInfo, TransportKind


class _FakeStates:
    def __init__(self) -> None:
        self._map: dict[str, SimpleNamespace] = {}

    def get(self, entity_id: str) -> SimpleNamespace | None:
        return self._map.get(entity_id)

    def async_set(self, entity_id: str, state: str, attributes: dict | None = None) -> None:
        self._map[entity_id] = SimpleNamespace(
            entity_id=entity_id,
            state=state,
            attributes=dict(attributes or {}),
        )

    def async_all(self):
        return list(self._map.values())


async def test_light_group_ws_lifecycle_and_device_rows(hass, harness, ws):
    """Create, update, inspect devices payload, and delete a light group via WS without stack reload."""
    assert "light_groups" in DEFAULT_OPTIONS
    assert "light_groups" in LIVE_KEYS
    hass.states = _FakeStates()

    harness.add(
        TransportKind.XIAOMIHUB,
        [
            DeviceInfo(
                did="l1",
                model="lemesh.light.wy0c15",
                name="书房射灯1",
                protocol="cloud_http",
                extra={"room": "书房"},
            ),
            DeviceInfo(
                did="l2",
                model="lemesh.light.wy0c15",
                name="书房射灯2",
                protocol="cloud_http",
                extra={"room": "书房"},
            ),
        ],
    )
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    reloads_before = hass.config_entries.reloads
    hass.states.async_set(
        "light.study_spot_1",
        "on",
        {"supported_color_modes": ["color_temp"], "min_color_temp_kelvin": 2700, "max_color_temp_kelvin": 6500, "brightness": 180, "color_temp_kelvin": 4000},
    )
    hass.states.async_set("switch.study_aux_light", "off", {})

    _, _, save_res = await ws(
        "unihome/light_group_save",
        name="书房灯光组",
        room="书房",
        entities=["light.study_spot_1", "switch.study_aux_light"],
        member_dids=["l1", "l2"],
        all_mode=False,
    )
    assert save_res["ok"] is True
    assert save_res["did"].startswith("group.uh_")
    gid = save_res["group"]["id"]
    assert hass.config_entries.reloads == reloads_before
    assert gid in rt.light_groups.config()

    # Needs >= 2 entities.
    conn_bad, id_bad, err_bad = await ws(
        "unihome/light_group_save",
        name="单灯无效",
        entities=["light.study_spot_1"],
    )
    assert id_bad in conn_bad.errors
    assert err_bad[0] == "invalid_format"

    # Light group appears in main devices payload with explicit group_members & entities.
    _, _, payload = await ws("unihome/devices")
    lg_row = next(d for d in payload["devices"] if d["did"] == f"group.uh_{gid}")
    assert lg_row["category"] == "light"
    assert lg_row["protocol"] == "light_group"
    assert lg_row["room"] == "书房"
    assert lg_row["group_members"] == ["l1", "l2"]
    assert lg_row["light_group_entities"] == ["light.study_spot_1", "switch.study_aux_light"]

    # Entity object created by LightGroupManager reflects mixed light+switch members.
    ent = rt.light_groups._entities[gid]
    assert isinstance(ent, UniHomeLightGroupEntity)
    assert ent.is_on is True
    assert ent.brightness == 180
    assert ent.color_temp_kelvin == 4000

    # Delete light group cleans options & removes registry rows.
    _, _, del_res = await ws("unihome/light_group_delete", group_id=f"group.uh_{gid}")
    assert gid.startswith("lg_")
    assert del_res == {"ok": True, "deleted": gid}
    assert gid not in rt.light_groups.config()
    _, _, payload_after = await ws("unihome/devices")
    assert all(d["did"] != f"group.uh_{gid}" for d in payload_after["devices"])


async def test_light_group_entity_turn_on_off_mixed_members_and_all_mode(hass):
    """Test any_on vs all_mode state evaluation and heterogeneous member turn_on/turn_off fan-out."""
    hass.states = _FakeStates()
    calls: list[tuple[str, str, dict]] = []

    async def _fake_call(domain: str, service: str, data: dict, **_kw):
        calls.append((domain, service, dict(data)))

    hass.services = SimpleNamespace(async_call=_fake_call)
    hass.states.async_set(
        "light.cct_main",
        "on",
        {
            "supported_color_modes": ["color_temp"],
            "min_color_temp_kelvin": 3000,
            "max_color_temp_kelvin": 5000,
            "brightness": 200,
            "color_temp_kelvin": 3500,
            "supported_features": 32,
        },
    )
    hass.states.async_set(
        "light.rgb_strip",
        "off",
        {
            "supported_color_modes": ["rgb", "color_temp"],
            "min_color_temp_kelvin": 2700,
            "max_color_temp_kelvin": 6500,
            "supported_features": 4,
            "effect_list": ["Night", "Day"],
        },
    )
    hass.states.async_set("switch.relay_lamp", "off", {})

    cfg_any = normalize_light_groups({
        "study": {
            "id": "study",
            "name": "书房组合",
            "entities": ["light.cct_main", "light.rgb_strip", "switch.relay_lamp"],
            "all_mode": False,
        }
    })["study"]
    ent = UniHomeLightGroupEntity(SimpleNamespace(), "study", cfg_any)
    ent.hass = hass

    assert ent.available is True
    assert ent.is_on is True
    assert ent.min_color_temp_kelvin == 2700
    assert ent.max_color_temp_kelvin == 6500
    assert ent.effect_list == ["Night", "Day"]

    # Switch to all_mode=True -> mixed on/off becomes is_on=False.
    ent.update_group_config({**cfg_any, "all_mode": True})
    assert ent.is_on is False

    # Turn on with brightness, out-of-range kelvin for cct_main (clamped to 5000), rgb, and effect.
    await ent.async_turn_on(brightness=150, color_temp_kelvin=6000, rgb_color=(255, 100, 10), effect="Night")
    sw_calls = [c for c in calls if c[0] == "switch" and c[1] == "turn_on"]
    assert sw_calls == [("switch", "turn_on", {"entity_id": ["switch.relay_lamp"]})]
    cct_call = next(c for c in calls if c[0] == "light" and c[2].get("entity_id") == "light.cct_main")
    assert cct_call[2]["brightness"] == 150
    assert cct_call[2]["color_temp_kelvin"] == 5000
    assert "rgb_color" not in cct_call[2]
    assert "effect" not in cct_call[2]
    rgb_call = next(c for c in calls if c[0] == "light" and c[2].get("entity_id") == "light.rgb_strip")
    assert rgb_call[2]["color_temp_kelvin"] == 6000
    assert rgb_call[2]["rgb_color"] == (255, 100, 10)
    assert rgb_call[2]["effect"] == "Night"

    calls.clear()
    await ent.async_turn_off()
    assert ("light", "turn_off", {"entity_id": ["light.cct_main", "light.rgb_strip"]}) in calls
    assert ("switch", "turn_off", {"entity_id": ["switch.relay_lamp"]}) in calls


async def test_light_group_sync_on_off_flex_switch_bounce_and_guards(hass, monkeypatch):
    """Joint on/off sync heals flex-switch bounces while ignoring offline members and capping retries."""
    import asyncio
    import custom_components.unihome.core.light_groups as lg_mod

    monkeypatch.setattr(lg_mod, "_SYNC_DEBOUNCE_S", 0.05)
    monkeypatch.setattr(lg_mod, "_SYNC_CMD_VERIFY_S", 0.05)
    monkeypatch.setattr(lg_mod, "_SYNC_COOLDOWN_S", 0.25)

    hass.states = _FakeStates()
    calls: list[tuple[str, str, dict]] = []

    async def _fake_call(domain: str, service: str, data: dict, **_kw):
        calls.append((domain, service, dict(data)))

    hass.services = SimpleNamespace(async_call=_fake_call)
    for eid in ("light.l1", "light.l2", "light.l3"):
        hass.states.async_set(eid, "off", {})

    cfg = normalize_light_groups({
        "hall": {
            "id": "hall",
            "name": "走廊灯组",
            "entities": ["light.l1", "light.l2", "light.l3"],
            "sync_on_off": True,
        }
    })["hall"]
    ent = UniHomeLightGroupEntity(SimpleNamespace(), "hall", cfg)
    ent.hass = hass
    ent.async_write_ha_state = lambda *_, **__: None  # type: ignore[method-assign]
    ent._refresh_consensus()
    assert ent._consensus_on is False

    # 1. Flex-switch bounce turns ON l1 and l2 while l3 stays OFF -> only l3 receives turn_on.
    hass.states.async_set("light.l1", "on", {})
    hass.states.async_set("light.l2", "on", {})
    ent._on_member_event(
        SimpleNamespace(data={"old_state": SimpleNamespace(state="off"), "new_state": SimpleNamespace(state="on")})
    )
    await asyncio.sleep(0.08)
    assert calls == [("light", "turn_on", {"entity_id": ["light.l3"]})]

    # l3 catches up -> consensus becomes ON, no extra retries.
    calls.clear()
    hass.states.async_set("light.l3", "on", {})
    ent._on_member_event(
        SimpleNamespace(data={"old_state": SimpleNamespace(state="off"), "new_state": SimpleNamespace(state="on")})
    )
    await asyncio.sleep(0.08)
    assert calls == []
    assert ent._consensus_on is True

    # 2. Flex-switch bounce turns OFF l1 and l2 while l3 stays ON -> only l3 receives turn_off.
    hass.states.async_set("light.l1", "off", {})
    hass.states.async_set("light.l2", "off", {})
    ent._on_member_event(
        SimpleNamespace(data={"old_state": SimpleNamespace(state="on"), "new_state": SimpleNamespace(state="off")})
    )
    await asyncio.sleep(0.08)
    assert calls == [("light", "turn_off", {"entity_id": ["light.l3"]})]
    hass.states.async_set("light.l3", "off", {})
    ent._on_member_event()
    await asyncio.sleep(0.06)

    # 3. Offline member (unavailable) + 2 available ON -> no split state, zero sync calls.
    calls.clear()
    hass.states.async_set("light.l1", "on", {})
    hass.states.async_set("light.l2", "on", {})
    hass.states.async_set("light.l3", "unavailable", {})
    ent._on_member_event()
    await asyncio.sleep(0.08)
    assert calls == []

    # 4. 2-lamp group tie-break (OFF consensus -> l1 turns ON -> syncs l2 ON; then l1 OFF -> l2 OFF).
    ent.update_group_config({**cfg, "entities": ["light.l1", "light.l2"]})
    hass.states.async_set("light.l1", "off", {})
    hass.states.async_set("light.l2", "off", {})
    ent._refresh_consensus()
    assert ent._consensus_on is False
    hass.states.async_set("light.l1", "on", {})
    ent._on_member_event(
        SimpleNamespace(data={"old_state": SimpleNamespace(state="off"), "new_state": SimpleNamespace(state="on")})
    )
    await asyncio.sleep(0.08)
    assert calls == [("light", "turn_on", {"entity_id": ["light.l2"]})]

    # 5. Broken straggler refuses to change state -> retry count caps at _MAX_SYNC_RETRIES (2).
    calls.clear()
    hass.states.async_set("light.l1", "off", {})
    hass.states.async_set("light.l2", "off", {})
    ent._refresh_consensus()
    hass.states.async_set("light.l1", "on", {})
    ent._on_member_event(
        SimpleNamespace(data={"old_state": SimpleNamespace(state="off"), "new_state": SimpleNamespace(state="on")})
    )
    await asyncio.sleep(0.25)
    assert len(calls) == lg_mod._MAX_SYNC_RETRIES
    ent._cancel_sync_timer()


async def test_light_group_hide_members_registry_and_exposure(hass, harness, ws, monkeypatch):
    """hide_members hides group members + single-lamp sibling entities without touching USER hides or ungrouped switch gangs."""
    import sys
    from types import ModuleType
    from homeassistant.helpers import device_registry as dr, entity_registry as er

    exposed_store: dict[str, dict[str, bool]] = {}
    hass.data["homeassistant.exposed_entities"] = exposed_store
    ee_mod = ModuleType("homeassistant.components.homeassistant.exposed_entities")
    ee_mod.async_should_expose = lambda _h, a, eid: exposed_store.get(a, {}).get(eid, False)  # type: ignore[attr-defined]
    ee_mod.async_expose_entity = lambda _h, a, eid, val: exposed_store.setdefault(a, {}).__setitem__(eid, bool(val))  # type: ignore[attr-defined]
    ha_pkg = sys.modules.get("homeassistant.components.homeassistant")
    if ha_pkg is None:
        ha_pkg = ModuleType("homeassistant.components.homeassistant")
        monkeypatch.setitem(sys.modules, "homeassistant.components.homeassistant", ha_pkg)
    monkeypatch.setitem(sys.modules, "homeassistant.components.homeassistant.exposed_entities", ee_mod)
    monkeypatch.setattr(ha_pkg, "exposed_entities", ee_mod, raising=False)

    hass.states = _FakeStates()
    harness.add(
        TransportKind.XIAOMIHUB,
        [
            DeviceInfo(did="l1", model="lemesh.light.wy0c15", name="射灯1", protocol="cloud_http", extra={"room": "次卧"}),
            DeviceInfo(did="l2", model="lemesh.light.wy0c15", name="射灯2", protocol="cloud_http", extra={"room": "次卧"}),
            DeviceInfo(did="sw_multi", model="lumi.switch.b2lc04", name="双键开关", protocol="cloud_http", extra={"room": "次卧"}),
        ],
    )
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()

    dreg = dr.async_get(hass)
    ereg = er.async_get(hass)
    dev_l1 = dreg.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("unihome", "l1")}, name="射灯1")
    dev_l2 = dreg.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("unihome", "l2")}, name="射灯2")
    dev_sw = dreg.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("unihome", "sw_multi")}, name="双键开关")

    e_l1 = ereg.async_get_or_create("light", "unihome", "l1_2_1", suggested_object_id="spot_1", device_id=dev_l1.id, config_entry=entry)
    e_l1_aux = ereg.async_get_or_create("switch", "unihome", "l1_3_1", suggested_object_id="spot_1_flex", device_id=dev_l1.id, config_entry=entry, entity_category="config")
    e_l2 = ereg.async_get_or_create("light", "unihome", "l2_2_1", suggested_object_id="spot_2", device_id=dev_l2.id, config_entry=entry)
    e_sw1 = ereg.async_get_or_create("switch", "unihome", "sw_2_1", suggested_object_id="sw_g1", device_id=dev_sw.id, config_entry=entry)
    e_sw2 = ereg.async_get_or_create("switch", "unihome", "sw_3_1", suggested_object_id="sw_g2", device_id=dev_sw.id, config_entry=entry)
    e_user = ereg.async_get_or_create("light", "unihome", "user_2_1", suggested_object_id="user_hidden", device_id=dev_l2.id, hidden_by=er.RegistryEntryHider.USER, config_entry=entry)

    # Multi-gang switch has sw_g2 ungrouped, so dev_l2 must NOT treat e_user as controlled unless all control entities are grouped.
    # For l1, all control entities (light.spot_1) are in group -> e_l1_aux (sibling config entity) gets hidden too!
    for eid in (e_l1.entity_id, e_l2.entity_id, e_sw1.entity_id):
        exposed_store.setdefault("conversation", {})[eid] = True
        hass.states.async_set(eid, "off", {})
    hass.states.async_set(e_sw2.entity_id, "off", {})

    _, _, save_res = await ws(
        "unihome/light_group_save",
        name="次卧灯组",
        room="次卧",
        entities=[e_l1.entity_id, e_l2.entity_id, e_sw1.entity_id],
        member_dids=["l1", "l2", "sw_multi"],
        sync_on_off=True,
        hide_members=True,
    )
    assert save_res["ok"] is True
    assert ereg.async_get(e_l1.entity_id).hidden_by == er.RegistryEntryHider.INTEGRATION
    assert ereg.async_get(e_l1.entity_id).disabled_by is None
    assert ereg.async_get(e_l1_aux.entity_id).hidden_by == er.RegistryEntryHider.INTEGRATION
    assert ereg.async_get(e_sw1.entity_id).hidden_by == er.RegistryEntryHider.INTEGRATION
    assert ereg.async_get(e_sw2.entity_id).hidden_by is None  # ungrouped switch gang stays visible
    assert ereg.async_get(e_user.entity_id).hidden_by == er.RegistryEntryHider.USER
    assert exposed_store["conversation"][e_l1.entity_id] is False

    _, _, payload = await ws("unihome/devices")
    lg_row = next(d for d in payload["devices"] if d["did"] == save_res["did"])
    assert lg_row["light_group_sync_on_off"] is True
    assert lg_row["light_group_hide_members"] is True

    # Disable hide_members -> INTEGRATION hides are restored while USER hide remains untouched.
    _, _, upd_res = await ws(
        "unihome/light_group_save",
        group_id=save_res["group"]["id"],
        name="次卧灯组",
        room="次卧",
        entities=[e_l1.entity_id, e_l2.entity_id, e_sw1.entity_id],
        member_dids=["l1", "l2", "sw_multi"],
        sync_on_off=True,
        hide_members=False,
    )
    assert upd_res["ok"] is True
    assert ereg.async_get(e_l1.entity_id).hidden_by is None
    assert ereg.async_get(e_l1_aux.entity_id).hidden_by is None
    assert ereg.async_get(e_sw1.entity_id).hidden_by is None
    assert ereg.async_get(e_user.entity_id).hidden_by == er.RegistryEntryHider.USER
