"""YAML advanced options and opt-in feature flags."""
from __future__ import annotations

from types import SimpleNamespace

from homeassistant.const import EntityCategory

from custom_components.unihome import const as C
from custom_components.unihome.entity import UniHomeEntity
from custom_components.unihome.runtime import UniHomeRuntime
from tests.tha2.conftest import FakeRt, INFO
from unihome.core.entities import EntityDesc, Platform, PropRef

CONFIG = {
    "ai": {
        "catalog_max_devices": "200",
        "catalog_max_chars": 1000000,
        "catalog_max_chars_per_device": 12000,
        "catalog_max_props_per_device": 128,
        "catalog_sensors_first": True,
        "bogus": 1,
    },
    "features": {
        "primary_labels": True,
        "fridge_card": True,
        "ai_direct_label": True,
        "feature_settings_as_config": True,
        "not_a_feature": True,
    },
    "unknown": {"x": 1},
}
NORMALIZED = {
    "ai": {
        "catalog_max_devices": 200,
        "catalog_max_chars": 1000000,
        "catalog_max_chars_per_device": 12000,
        "catalog_max_props_per_device": 128,
        "catalog_sensors_first": True,
    },
    "features": {
        "primary_labels": True,
        "fridge_card": True,
        "ai_direct_label": True,
        "feature_settings_as_config": True,
    },
}


def test_normalize_yaml_options_filters_known_keys_and_coerces():
    assert C.normalize_yaml_options(CONFIG) == NORMALIZED
    assert C.normalize_yaml_options({"ai": {"catalog_max_devices": 0}}) == {}
    assert C.normalize_yaml_options({"features": {"primary_labels": "true"}}) == {}
    assert C.normalize_yaml_options(None) == {}


def test_yaml_advanced_defaults_and_overlay():
    assert C.DEFAULT_OPTIONS["ai"]["catalog_max_devices"] == 60
    assert C.DEFAULT_OPTIONS["ai"]["catalog_max_chars"] == 24000
    assert C.DEFAULT_OPTIONS["ai"]["catalog_max_props_per_device"] == 16
    assert C.DEFAULT_OPTIONS["features"]["primary_labels"] is False
    out = C.merged_options({"ai": {"catalog_max_devices": 100}}, NORMALIZED)
    assert out["ai"]["catalog_max_devices"] == 200
    assert out["ai"]["catalog_max_chars"] == 1000000
    assert out["ai"]["catalog_max_chars_per_device"] == 12000
    assert out["ai"]["catalog_max_props_per_device"] == 128
    assert out["ai"]["catalog_sensors_first"] is True
    assert out["features"]["primary_labels"] is True
    assert out["features"]["fridge_card"] is True


def test_feature_helpers_accept_mapping_runtime_and_entry():
    assert C.feature_enabled({"features": {"primary_labels": True}}, "primary_labels") is True
    assert C.feature_enabled({"features": {"primary_labels": False}}, "primary_labels") is False
    assert C.feature_enabled({}, "primary_labels") is False
    runtime = SimpleNamespace(
        option=lambda key, default=None: {"features": {"fridge_card": True}}.get(key, default)
    )
    assert C.feature_enabled(runtime, "fridge_card") is True
    entry_only = SimpleNamespace(
        entry=SimpleNamespace(options={"features": {"ai_direct_label": True}})
    )
    assert C.feature_enabled(entry_only, "ai_direct_label") is True


def test_yaml_options_from_hass_data():
    hass = SimpleNamespace(data={C.DOMAIN: {C.YAML_OPTIONS_KEY: NORMALIZED}})
    assert C.yaml_options(hass) == NORMALIZED


async def test_async_setup_stores_normalized_yaml_options(hass):
    import custom_components.unihome as integ

    await integ.async_setup(hass, {C.DOMAIN: CONFIG})
    assert hass.data[C.DOMAIN][C.YAML_OPTIONS_KEY] == NORMALIZED


def test_runtime_options_include_yaml_overlay():
    fake = SimpleNamespace(
        entry=SimpleNamespace(options={"ai": {"catalog_max_devices": 100}}),
        _opt_merged=None,
        _opt_raw=None,
        _opt_src=None,
        _yaml_options={"ai": {"catalog_max_chars": 500000}},
    )
    out = UniHomeRuntime.options.fget(fake)
    assert out["ai"]["catalog_max_devices"] == 100
    assert out["ai"]["catalog_max_chars"] == 500000
    assert out["features"]["primary_labels"] is False


def test_feature_settings_as_config_is_opt_in():
    rt = FakeRt()
    desc = EntityDesc(
        platform=Platform.SWITCH,
        key="switch_2",
        name="Feature mode",
        siid=2,
        props={"value": PropRef(2, 1)},
        options={"settings_group": "feature"},
    )
    rt.option = lambda key, default=None: default
    assert getattr(UniHomeEntity(rt, INFO, desc), "_attr_entity_category", None) is None
    rt.option = lambda key, default=None: {
        "features": {"feature_settings_as_config": True}
    }.get(key, default)
    ent = UniHomeEntity(rt, INFO, desc)
    assert ent._attr_entity_category == EntityCategory.CONFIG


def test_primary_labels_are_opt_in(monkeypatch):
    from custom_components.unihome import primary_label

    calls: list[str] = []
    monkeypatch.setattr(primary_label, "ensure_primary_label", lambda hass, eid: calls.append(eid))
    rt = FakeRt()
    desc = EntityDesc(
        platform=Platform.SWITCH,
        key="switch_2",
        name="Main light",
        siid=2,
        props={"on": PropRef(2, 1)},
        primary=True,
    )
    ent = UniHomeEntity(rt, INFO, desc)
    ent.hass = object()
    ent.entity_id = "switch.main_light"
    rt.option = lambda key, default=None: default
    ent._maybe_tag_primary()
    assert calls == []
    rt.option = lambda key, default=None: {"features": {"primary_labels": True}}.get(key, default)
    ent._maybe_tag_primary()
    assert calls == ["switch.main_light"]


def test_primary_label_helper_creates_and_attaches_label(monkeypatch):
    from custom_components.unihome import primary_label
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers import label_registry as lr

    class Labels:
        def __init__(self) -> None:
            self.created: list[tuple[str, dict]] = []

        def async_get_label(self, _label_id: str) -> None:
            return None

        def async_create(self, name: str, **kw) -> None:
            self.created.append((name, kw))

    class Entries:
        def __init__(self) -> None:
            self.entry = SimpleNamespace(labels=set())
            self.updated: list[tuple[str, set[str]]] = []

        def async_get(self, _entity_id: str):
            return self.entry

        def async_update_entity(self, entity_id: str, *, labels=None):
            self.updated.append((entity_id, set(labels or ())))

    labels = Labels()
    entries = Entries()
    monkeypatch.setattr(lr, "async_get", lambda _hass: labels)
    monkeypatch.setattr(er, "async_get", lambda _hass: entries)
    primary_label.ensure_primary_label(SimpleNamespace(), "switch.main_light")
    assert labels.created[0][0] == primary_label.PRIMARY_LABEL_NAME
    assert entries.updated[-1] == ("switch.main_light", {primary_label.PRIMARY_LABEL_ID})


def test_ai_direct_risk_bypass_is_opt_in(monkeypatch):
    from custom_components.unihome.ai import control

    fake = SimpleNamespace(
        rt=SimpleNamespace(
            option=lambda key, default=None: {
                "features": {"ai_direct_label": False}
            }.get(key, default)
        ),
        hass=object(),
    )
    monkeypatch.setattr(control, "_ai_direct_on", lambda hass, did: True)
    assert control.AiManager._ai_direct_risk_bypass(fake, "d1") is False
    fake.rt.option = lambda key, default=None: {
        "features": {"ai_direct_label": True}
    }.get(key, default)
    assert control.AiManager._ai_direct_risk_bypass(fake, "d1") is True


def test_ai_direct_label_lookup():
    from custom_components.unihome.ai.control import _ai_direct_on
    from homeassistant.helpers import device_registry as dr

    hass = SimpleNamespace(data={})
    registry = dr.async_get(hass)
    registry.devices["dev1"] = SimpleNamespace(
        identifiers={("unihome", "did-1")}, labels={"ai_direct"}
    )
    assert _ai_direct_on(hass, "did-1") is True
    assert _ai_direct_on(hass, "did-2") is False
