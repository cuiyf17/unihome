# ruff: noqa: E402, F401, F811, F821, F822
"""Parity tests for core entity rules, customizes R1/R2, HA platforms, and cloud power stats."""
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


import enum
from types import SimpleNamespace

import pytest
from homeassistant.components import climate as ha_climate
from homeassistant.components import cover as ha_cover
from homeassistant.components import humidifier as ha_humidifier
from homeassistant.components import light as ha_light
from homeassistant.components import lock as ha_lock
from homeassistant.components import switch as ha_switch
from homeassistant.components import vacuum as ha_vacuum
from homeassistant.components.camera import CameraEntityFeature
from homeassistant.components.climate import HVACMode
from homeassistant.components.fan import FanEntityFeature
from homeassistant.components.light import ColorMode, LightEntityFeature
from homeassistant.components.vacuum import VacuumActivity
from homeassistant.exceptions import HomeAssistantError

from custom_components.unihome.camera import UniHomeCamera
from custom_components.unihome.climate import UniHomeClimate
from custom_components.unihome.cover import UniHomeCover
from custom_components.unihome.entity import EntityManager
from custom_components.unihome.fan import UniHomeFan
from custom_components.unihome.humidifier import UniHomeHumidifier
from custom_components.unihome.light import UniHomeLight
from custom_components.unihome.lock import UniHomeLock
from custom_components.unihome.switch import UniHomeSwitch
from custom_components.unihome.vacuum import UniHomeVacuum
from tests.tha2.conftest import FakeRt, make
from unihome.core import bus as topics
from unihome.core.customizes import Report, build_entities_for_model, load_customizes
from unihome.core.customizes.apply import PROP_LIST_PLATFORM, UNSUPPORTED_PROP_LISTS
from unihome.core.customizes.names import clean_spec_label, match_props
from unihome.core.entities import EntityDesc, Platform, PropRef, build_entities
from unihome.core.hub import Hub
from unihome.core.spec import parse_spec
from unihome.core.types import DeviceInfo, TransportKind
from unihome.router import TransportRouter
_load_split_part('_test_app_parity_entities_part_1', globals())
_load_split_part('_test_app_parity_entities_part_2', globals())


def test_default_entity_category_telemetry_diagnostic_and_readonly_config_guard() -> None:
    spec = parse_spec({
        "type": f"urn:{NS}:device:light:0000A001:fake:1",
        "services": [
            _s(2, "light", [_p(1, "on", "bool")]),
            _s(
                3,
                "custom-diag",
                [
                    _p(1, "working-time", "uint32", ("read", "notify"), unit="minutes"),
                    _p(2, "on-count", "uint32", ("read", "notify")),
                    _p(3, "remote-list", "string", ("read",)),
                    _p(4, "off-delay-time", "uint16", ("read", "notify"), unit="minutes"),
                    _p(5, "delay-time", "uint16", ("read", "write", "notify"), unit="minutes", rng=[0, 60, 1]),
                ],
                ns="xiaomi-spec",
            ),
        ],
    })
    ents = _by_key(build_entities(spec, "fake.light.v1", hide_non_standard=False))
    assert ents["sensor_3_1"].options.get("entity_category") == "diagnostic"
    assert ents["sensor_3_2"].options.get("entity_category") == "diagnostic"
    assert ents["sensor_3_3"].options.get("entity_category") == "diagnostic"
    # Read-only countdown/delay sensor must NOT receive EntityCategory.CONFIG
    assert ents["sensor_3_4"].options.get("entity_category") is None
    # Writable delay-time config entity receives EntityCategory.CONFIG
    assert ents["number_3_5"].options.get("entity_category") == "config"


def test_indicator_light_config_category_and_enabled() -> None:
    spec = parse_spec({
        "type": f"urn:{NS}:device:outlet:0000A002:fake:1",
        "services": [
            _s(2, "outlet", [_p(1, "on", "bool")]),
            _s(
                4,
                "indicator-light",
                [
                    _p(1, "on", "bool"),
                    _p(2, "brightness", "uint8", rng=[1, 100, 1]),
                    _p(3, "status", "uint8", ("read",)),
                ],
            ),
        ],
    })
    # Primary light via service_platform override gets config category and stays enabled
    light_ents = _by_key(
        build_entities(spec, "fake.plug.v1", overrides={"fake.plug.v1": {"service_platform": {"indicator-light": "light"}}})
    )
    assert light_ents["light_4"].platform is Platform.LIGHT
    assert light_ents["light_4"].options.get("entity_category") == "config"
    assert light_ents["light_4"].disabled is False

    # Generic switch/number fallback also marks writable indicator-light props as config, not read-only ones
    plain_ents = _by_key(build_entities(spec, "fake.plug.v1", overrides={}))
    assert plain_ents["switch_4_1"].options.get("entity_category") == "config"
    assert plain_ents["switch_4_1"].disabled is False
    assert plain_ents["number_4_2"].options.get("entity_category") == "config"
    assert plain_ents["sensor_4_3"].options.get("entity_category") is None

    # Explicit option override is preserved
    custom_ents = _by_key(
        build_entities(
            spec,
            "fake.plug.v1",
            overrides={
                "fake.plug.v1": {
                    "service_platform": {"indicator-light": "light"},
                    "options": {"light_4": {"entity_category": "diagnostic"}},
                }
            },
        )
    )
    assert custom_ents["light_4"].options.get("entity_category") == "diagnostic"


def test_expanded_config_and_readonly_diagnostic_categories() -> None:
    config_names = (
        "screen-on",
        "screen-switch",
        "brightness-switch",
        "light-edit-on",
        "off-flipcover-switch",
        "beep",
        "button-tone",
        "prompt-sound",
        "child-lock",
        "led",
        "led-switch",
    )
    ro_diag_names = (
        "wdr-mode",
        "wide-dynamic-range",
        "wide-dynamic-range-mode",
        "image-distortion-correction",
        "distortion-correction",
        "night-shot",
        "detection-sensitivity",
        "has-someone-duration",
        "no-one-duration",
        "ble-switch-mode",
        "switch-sensor-mode",
        "bind-timestamp",
        "self-check-result",
        "today-feeded-num",
    )
    props = [_p(idx, name, "bool") for idx, name in enumerate(config_names, 1)]
    ro_cfg_start = len(props) + 1
    props.extend(_p(ro_cfg_start + idx, name, "bool", ("read",)) for idx, name in enumerate(config_names))
    ro_diag_start = len(props) + 1
    props.extend(_p(ro_diag_start + idx, name, "uint8", ("read",)) for idx, name in enumerate(ro_diag_names))
    rw_diag_start = len(props) + 1
    props.extend(_p(rw_diag_start + idx, name, "uint8", ("read", "write"), rng=[0, 10, 1]) for idx, name in enumerate(ro_diag_names[:4]))

    spec = parse_spec({
        "type": f"urn:{NS}:device:switch:0000A003:fake:1",
        "services": [_s(2, "switch", [_p(1, "on", "bool")]), _s(3, "custom-svc", props)],
    })
    ents = _by_key(build_entities(spec, "fake.switch.v1", overrides={}))

    for idx in range(1, len(config_names) + 1):
        assert ents[f"switch_3_{idx}"].options.get("entity_category") == "config"
    for idx in range(len(config_names)):
        assert ents[f"binary_sensor_3_{ro_cfg_start + idx}"].options.get("entity_category") is None
    for idx in range(len(ro_diag_names)):
        assert ents[f"sensor_3_{ro_diag_start + idx}"].options.get("entity_category") == "diagnostic"
    for idx in range(4):
        assert ents[f"number_3_{rw_diag_start + idx}"].options.get("entity_category") is None


def test_diagnostic_events_and_primary_sensing_entities() -> None:
    event_spec = parse_spec({
        "type": f"urn:{NS}:device:sensor:0000A00A:fake:1",
        "services": [
            _s(
                2,
                "occupancy-sensor",
                [
                    _p(1, "occupancy-status", "uint8", ("read", "notify"), vlist=[(0, "No One"), (1, "Has One")]),
                    _p(2, "motion-state", "bool", ("read", "notify")),
                    _p(3, "no-one-duration", "uint16", ("read", "notify"), unit="seconds"),
                ],
                events=[
                    _e(1, "click", args=(1,)),
                    _e(2, "reset"),
                    _e(3, "device-be-reset"),
                    _e(4, "low-battery"),
                ],
            )
        ],
    })
    ents = _by_key(build_entities(event_spec, "fake.occupy.v1", overrides={}))
    assert ents["event_2_1"].options.get("entity_category") is None
    assert ents["event_2_2"].options.get("entity_category") == "diagnostic"
    assert ents["event_2_3"].options.get("entity_category") == "diagnostic"
    assert ents["event_2_4"].options.get("entity_category") == "diagnostic"

    # First sensing binary_sensor becomes primary; subsequent sensing props do not steal primary
    assert ents["binary_sensor_2_1"].primary is True
    assert ents["binary_sensor_2_2"].primary is False
    assert ents["sensor_2_3"].options.get("entity_category") == "diagnostic"

    # Also applies to sensor platform when occupancy-status has >2 enum values
    for sensing_name in (
        "occupancy-status",
        "presence-status",
        "motion-state",
        "contact-state",
        "submersion-state",
        "smoke-status",
        "gas-status",
    ):
        s_spec = parse_spec({
            "type": f"urn:{NS}:device:sensor:0000A00A:fake:1",
            "services": [
                _s(
                    2,
                    "environment",
                    [_p(1, sensing_name, "uint8", ("read", "notify"), vlist=[(0, "None"), (1, "Low"), (2, "High")])],
                )
            ],
        })
        s_ents = _by_key(build_entities(s_spec, "fake.sensor.v1", overrides={}))
        assert s_ents["sensor_2_1"].primary is True

    # If a primary entity already exists on the device, generic sensing stays non-primary
    sw_spec = parse_spec({
        "type": f"urn:{NS}:device:switch:0000A003:fake:1",
        "services": [
            _s(2, "switch", [_p(1, "on", "bool")]),
            _s(3, "motion-sensor", [_p(1, "motion-state", "bool", ("read", "notify"))]),
        ],
    })
    sw_ents = _by_key(build_entities(sw_spec, "fake.switch.v1", overrides={}))
    assert sw_ents["switch_2"].primary is True
    assert sw_ents["binary_sensor_3_1"].primary is False


def test_clean_spec_label_and_names_wiring() -> None:
    assert clean_spec_label("人体存在（极客版：0无人 1有人）") == "人体存在"
    assert clean_spec_label("指示灯(极客版)") == "指示灯"
    assert clean_spec_label("设备状态，字节[0]:bit0开关 字节[1]:亮度") == "设备状态"
    assert clean_spec_label("设备状态,字节[0]:0x01") == "设备状态"
    assert clean_spec_label("按键配置 字节[0]:0x01") == "按键配置"
    assert clean_spec_label("故障码 BIT0-过温 BIT1-过流") == "故障码"
    assert clean_spec_label("0:无故障 1-11具体故障信息") == "故障信息"
    assert clean_spec_label("无人0有人1-255") == ""
    assert clean_spec_label("存在状态 无人0有人1-255") == "存在状态"
    assert clean_spec_label("调光模式 0：立变；1：渐变") == "调光模式"
    assert clean_spec_label("0：立变；1：渐变") == "立变/渐变"
    assert clean_spec_label("开关（童锁）") == "开关（童锁）"
    assert clean_spec_label("按键(左键)") == "按键(左键)"
    assert clean_spec_label("状态(BIT0)") == "状态"
    assert clean_spec_label("状态(字节0)") == "状态"
    assert clean_spec_label("状态(0:开)") == "状态"
    assert clean_spec_label("状态(1-3)") == "状态"

    # Wired into names._desc: noisy ASCII notes are stripped while short parentheticals remain matchable
    spec = parse_spec({
        "type": f"urn:{NS}:device:switch:0000A003:fake:1",
        "services": [
            _s(
                2,
                "switch",
                [
                    _p(1, "custom-err", "uint8", ("read",), desc="Fault (0:No Fault 1:Error)"),
                    _p(2, "btn", "bool", desc="Key (Left)"),
                ],
            )
        ],
    })
    assert [p.piid for p in match_props(spec, ["fault"])] == [1]
    assert [p.piid for p in match_props(spec, ["key_left_"])] == [2]


async def test_light_mode_labels_use_translation_fallback() -> None:
    from unihome.core.spec_i18n import localize

    spec = parse_spec({
        "type": f"urn:{NS}:device:light:0000A001:test:1",
        "services": [
            _s(
                2,
                "light",
                [
                    _p(1, "on", "bool"),
                    _p(
                        2,
                        "mode",
                        "uint8",
                        vlist=[(0, "Reading"), (1, "Night Light"), (2, "Wake Up"), (3, "CustomGlow")],
                    ),
                ],
            )
        ],
    })
    descs = build_entities(spec, "fake.light.v1")
    # Spec translation overrides fallback for index 0; built-in zh-Hans fills indices 1 and 2; unknown stays raw.
    localized = localize(
        spec,
        descs,
        {"v:2:2:0": "护眼阅读"},
        lang="zh-Hans",
    )
    by = _by_key(localized)
    assert by["light_2"].options["role_value_labels"]["mode"] == {
        0: "护眼阅读",
        1: "夜灯",
        2: "唤醒",
    }

    # zh-Hant fallback uses Traditional Chinese when spec translation is absent.
    localized_hant = localize(spec, descs, {}, lang="zh-Hant")
    by_hant = _by_key(localized_hant)
    assert by_hant["light_2"].options["role_value_labels"]["mode"] == {
        0: "閱讀",
        1: "夜燈",
        2: "喚醒",
    }

    rt = FakeRt()
    rt.hub = SimpleNamespace(spec_for=lambda _did: spec)
    rt.lists[(2, 2)] = [(0, "Reading"), (1, "Night Light"), (2, "Wake Up"), (3, "CustomGlow")]
    li = UniHomeLight(rt, SimpleNamespace(did="l_mode", model="fake.light.v1", name="Light"), by["light_2"])

    assert li.effect_list == ["护眼阅读", "夜灯", "唤醒", "CustomGlow"]
    rt.values[(2, 2)] = 1
    assert li.effect == "夜灯"
    rt.values[(2, 2)] = 3
    assert li.effect == "CustomGlow"

    # async_turn_on(effect=...) accepts both localized display labels and raw English spec descriptions.
    await li.async_turn_on(effect="唤醒")
    assert rt.last[(2, 2)] == 2
    await li.async_turn_on(effect="Reading")
    assert rt.last[(2, 2)] == 0
    await li.async_turn_on(effect="Night Light")
    assert rt.last[(2, 2)] == 1


def test_feature_settings_as_config_and_primary_label_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    from homeassistant.const import EntityCategory

    from custom_components.unihome.core.primary_label import PRIMARY_LABEL, apply_primary_label
    from custom_components.unihome.entity import UniHomeEntity

    desc = EntityDesc(
        Platform.SWITCH,
        "switch_3_1",
        "Auto Feature",
        3,
        props={"on": PropRef(3, 1)},
        options={"settings_group": "feature"},
    )
    rt_off = FakeRt()
    rt_off.option = lambda _k, default=None: {} if _k == "features" else default
    ent_off = UniHomeEntity(rt_off, SimpleNamespace(did="d1", model="m", name="N"), desc)
    assert getattr(ent_off, "_attr_entity_category", None) is None

    rt_on = FakeRt()
    rt_on.option = lambda _k, default=None: {"feature_settings_as_config": True} if _k == "features" else default
    ent_on = UniHomeEntity(rt_on, SimpleNamespace(did="d1", model="m", name="N"), desc)
    assert ent_on._attr_entity_category == EntityCategory.CONFIG

    # apply_primary_label tags registry entry and safely no-ops without registries
    assert apply_primary_label(None, "light.demo") is False

    updated: dict[str, set[str]] = {}
    fake_entry = SimpleNamespace(labels={"existing"})

    class _FakeER:
        def async_get(self, eid):
            return fake_entry if eid == "light.demo" else None

        def async_update_entity(self, eid, *, labels):
            updated[eid] = set(labels)
            fake_entry.labels = set(labels)

    class _FakeLR:
        def __init__(self):
            self.labels = {}

        def async_get_label(self, lid):
            return self.labels.get(lid)

        def async_create(self, name, **_kw):
            obj = SimpleNamespace(label_id=PRIMARY_LABEL, name=name)
            self.labels[PRIMARY_LABEL] = obj
            return obj

    fake_lr = _FakeLR()
    import homeassistant.helpers.entity_registry as er_mod
    import homeassistant.helpers.label_registry as lr_mod

    monkeypatch.setattr(er_mod, "async_get", lambda _h: _FakeER())
    monkeypatch.setattr(lr_mod, "async_get", lambda _h: fake_lr)
    hass_stub = SimpleNamespace(data={})
    assert apply_primary_label(hass_stub, "light.demo") is True
    assert updated["light.demo"] == {"existing", PRIMARY_LABEL}
    assert apply_primary_label(hass_stub, "light.demo") is False
