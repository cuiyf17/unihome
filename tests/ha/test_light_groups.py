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
