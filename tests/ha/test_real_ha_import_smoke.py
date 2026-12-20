"""Real Home Assistant full-module import smoke test and R2 HA 2026.12 parity contract tests."""
from __future__ import annotations

from collections.abc import MutableMapping
from datetime import UTC, date, datetime, timedelta
import importlib
import os
from pathlib import Path
import pkgutil
import sys
from typing import Any

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_STUBS_ROOT = (Path(__file__).resolve().parent / "stubs").resolve()


def _is_stub_ha() -> bool:
    try:
        import homeassistant
    except ImportError:
        return True
    ha_file = getattr(homeassistant, "__file__", None) or ""
    if not ha_file:
        return True
    try:
        return Path(ha_file).resolve().is_relative_to(_STUBS_ROOT)
    except ValueError:
        return str(_STUBS_ROOT) in str(Path(ha_file).resolve())


def run_import_smoke(*, require_real_ha: bool = False) -> tuple[list[str], list[tuple[str, str]]]:
    """Import every ``custom_components.unihome.*`` module and check ``@final`` overrides."""
    if str(_REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(_REPO_ROOT))

    if require_real_ha and _is_stub_ha():
        raise RuntimeError("Real Home Assistant package is required (stub or missing homeassistant)")

    import custom_components.unihome as pkg
    from homeassistant.components.event import EventEntity
    from homeassistant.helpers.entity import Entity

    imported: list[str] = []
    errors: list[tuple[str, str]] = []
    for mod_info in pkgutil.walk_packages(pkg.__path__, prefix="custom_components.unihome."):
        try:
            importlib.import_module(mod_info.name)
            imported.append(mod_info.name)
        except Exception as exc:  # pragma: no cover - surfaced by assertions below
            errors.append((mod_info.name, f"{type(exc).__name__}: {exc}"))

    final_overrides: list[str] = []
    for mod_name in imported:
        mod = sys.modules[mod_name]
        for attr_name, obj in list(vars(mod).items()):
            if not isinstance(obj, type) or obj.__module__ != mod_name:
                continue
            if issubclass(obj, Entity):
                if "async_write_ha_state" in obj.__dict__:
                    final_overrides.append(f"{mod_name}.{attr_name}.async_write_ha_state")
                if "async_remove" in obj.__dict__:
                    final_overrides.append(f"{mod_name}.{attr_name}.async_remove")
            if issubclass(obj, EventEntity) and "_trigger_event" in obj.__dict__:
                final_overrides.append(f"{mod_name}.{attr_name}._trigger_event")

    if errors:
        raise AssertionError(f"Failed importing custom_components.unihome modules: {errors}")
    if final_overrides:
        raise AssertionError(f"Entity subclasses override @final HA methods: {final_overrides}")
    return imported, final_overrides


def test_real_ha_full_module_import_smoke() -> None:
    """Import every custom_components.unihome.* module under real HA (skip on offline stubs unless opted in)."""
    if _is_stub_ha() and os.environ.get("UNIHOME_REAL_HA_SMOKE") != "1":
        pytest.skip("Offline HA stubs active; run with real HA or UNIHOME_REAL_HA_SMOKE=1")
    imported, _ = run_import_smoke(require_real_ha=False)
    assert len(imported) >= 100
    assert "custom_components.unihome.core.mesh_self_heal" in imported


def test_no_entity_subclass_overrides_final_methods() -> None:
    """Verify under all environments that no Entity subclass overrides @final HA methods."""
    imported, _ = run_import_smoke(require_real_ha=False)
    assert len(imported) >= 100


async def test_r2_stub_contracts_align_with_ha_2026_12(hass: Any) -> None:
    """Verify R2[6-10, 41-44] HA 2026.12 contracts in the active environment."""
    from homeassistant.components import camera, conversation, event, sensor, stt, vacuum, websocket_api
    from homeassistant.components.camera.webrtc import DATA_WEBRTC_PROVIDERS, CameraWebRTCProvider
    from homeassistant.config_entries import ConfigEntryDisabler, ConfigFlow, OptionsFlow
    from homeassistant.core import SupportsResponse
    from homeassistant.exceptions import ServiceValidationError
    from homeassistant.helpers import (
        device_registry as dr,
        entity as entity_mod,
        entity_registry as er,
        restore_state,
        update_coordinator,
    )
    import voluptuous as vol

    # R2[6]: camera.webrtc & CameraWebRTCProvider ABC
    assert hasattr(camera, "async_register_webrtc_provider")
    assert DATA_WEBRTC_PROVIDERS == "camera_webrtc_providers"
    assert CameraWebRTCProvider.__abstractmethods__ >= {
        "domain",
        "async_is_supported",
        "async_handle_async_webrtc_offer",
        "async_on_webrtc_candidate",
    }

    # R2[7]: SensorEntity.state validation & RestoreEntity history injection
    class _TsSensor(sensor.SensorEntity):
        entity_id = "sensor.ts"
        _attr_device_class = sensor.SensorDeviceClass.TIMESTAMP

    ts = _TsSensor()
    ts._attr_native_value = "2026-12-17T00:00:00+00:00"
    with pytest.raises(ValueError):
        _ = ts.state
    ts._attr_native_value = datetime(2026, 12, 17, 0, 0, 0, tzinfo=UTC)
    assert ts.state == "2026-12-17T00:00:00+00:00"

    class _DateSensor(sensor.SensorEntity):
        entity_id = "sensor.dt"
        _attr_device_class = sensor.SensorDeviceClass.DATE

    ds = _DateSensor()
    ds._attr_native_value = "2026-12-17"
    with pytest.raises(ValueError):
        _ = ds.state
    ds._attr_native_value = date(2026, 12, 17)
    assert ds.state == "2026-12-17"

    class _EnumSensor(sensor.SensorEntity):
        entity_id = "sensor.en"
        _attr_device_class = sensor.SensorDeviceClass.ENUM
        _attr_options = ["ok", "err"]

    es = _EnumSensor()
    es._attr_native_value = "bad"
    with pytest.raises(ValueError):
        _ = es.state
    es._attr_native_value = "ok"
    assert es.state == "ok"

    class _NumSensor(sensor.SensorEntity):
        entity_id = "sensor.num"
        _attr_state_class = sensor.SensorStateClass.MEASUREMENT

    ns = _NumSensor()
    ns._attr_native_value = "bad_str"
    with pytest.raises(ValueError):
        _ = ns.state
    ns._attr_native_value = 42.5
    assert ns.state == 42.5

    class _Restorable(restore_state.RestoreEntity):
        pass

    re = _Restorable()
    re.hass = hass
    re.entity_id = "sensor.restored_x"
    restore_state.async_get(hass).async_set_stored_state("sensor.restored_x", "2026-12-17T00:00:00+00:00")
    last = await re.async_get_last_state()
    assert last is not None and last.state == "2026-12-17T00:00:00+00:00"

    # R2[8]: DeviceRegistry DeletedDeviceRegistryItems & read-only DeviceEntry.config_entries
    dreg = dr.async_get(hass)
    assert isinstance(dreg._deleted_devices, MutableMapping)
    assert not isinstance(dreg._deleted_devices, dict)
    assert dreg.deleted_devices is dreg._deleted_devices
    dev = dreg.async_get_or_create(identifiers={("unihome", "d_r2_8")}, config_entry_id="ce_1")
    with pytest.raises(AttributeError):
        dev.config_entries = set()  # type: ignore[misc]

    # R2[9]: EntityRegistry COMPUTED_NAME & list aliases validation
    ereg = er.async_get(hass)
    ent = ereg.async_get_or_create("light", "unihome", "u_r2_9")
    assert isinstance(ent.aliases, list)
    assert ent.aliases == [er.COMPUTED_NAME]
    with pytest.raises(TypeError):
        ereg.async_update_entity(ent.entity_id, aliases={"bad_set"})  # type: ignore[arg-type]

    # R2[10]: update_coordinator update_interval setter does NOT unschedule
    coord = update_coordinator.DataUpdateCoordinator(
        hass, None, name="c_test", update_interval=timedelta(seconds=30)
    )
    coord._schedule_refresh()
    assert coord._unsub_refresh is not None
    coord.update_interval = None
    assert coord._unsub_refresh is not None
    coord._unschedule_refresh()
    assert coord._unsub_refresh is None

    # R2[41]: ConversationInput, SpeechToTextEntity ABC, VacuumEntityFeature
    with pytest.raises(TypeError):
        conversation.ConversationInput(text="hi", language="zh", conversation_id="c1")  # type: ignore[call-arg]
    assert stt.SpeechToTextEntity.__abstractmethods__ >= {
        "supported_languages",
        "supported_formats",
        "supported_codecs",
        "supported_bit_rates",
        "supported_sample_rates",
        "supported_channels",
    }
    assert not hasattr(vacuum.VacuumEntityFeature, "BATTERY")

    # R2[42]: ConfigEntryDisabler, OptionsFlow.config_entry, ConfigFlow.async_remove
    assert [m.name for m in ConfigEntryDisabler] == ["USER"]
    of = OptionsFlow()
    with pytest.raises(ValueError):
        _ = of.config_entry
    assert not callable(getattr(ConfigFlow.async_remove, "__await__", None))

    # R2[43]: ServiceRegistry schema validation + return_response + websocket_api 4-arg
    async def _svc(call: Any) -> dict[str, Any]:
        return {"x": call.data["x"], "opt": call.data["opt"]}

    hass.services.async_register(
        "test_dom",
        "echo",
        _svc,
        schema=vol.Schema({vol.Required("x"): int, vol.Optional("opt", default="d"): str}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    assert await hass.services.async_call("test_dom", "echo", {"x": 5}) is None
    assert await hass.services.async_call("test_dom", "echo", {"x": 5}, return_response=True) == {
        "x": 5,
        "opt": "d",
    }
    with pytest.raises(vol.Invalid):
        await hass.services.async_call("test_dom", "echo", {"x": "bad"}, return_response=True)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call("test_dom", "echo", {"x": 5}, blocking=False, return_response=True)

    websocket_api.async_register_command(
        hass, "test_dom/cmd", lambda *_a: None, vol.Schema({vol.Required("type"): "test_dom/cmd"})
    )
    assert "test_dom/cmd" in hass.data["_ws"]

    # R2[44]: Entity @final, no __getattr__, async_update_ha_state -> _async_write_ha_state, EventDeviceClass
    assert getattr(entity_mod.Entity.async_write_ha_state, "__final__", False) is True
    assert getattr(entity_mod.Entity.async_remove, "__final__", False) is True
    assert getattr(event.EventEntity._trigger_event, "__final__", False) is True
    assert not hasattr(entity_mod.Entity, "__getattr__")
    assert event.EventDeviceClass.DOORBELL == "doorbell"

    class _TrackedEnt(entity_mod.Entity):
        entity_id = "sensor.tracked"
        hook_calls = 0

        def _async_write_ha_state(self) -> None:
            self.hook_calls += 1
            super()._async_write_ha_state()

    te = _TrackedEnt()
    te.hass = hass
    await te.async_update_ha_state()
    assert te.hook_calls == 1
    with pytest.raises(AttributeError):
        _ = te.nonexistent_typo_attr  # type: ignore[attr-defined]


if __name__ == "__main__":
    os.environ.setdefault(
        "UNIHOME_NATIVE_DIR",
        str(_REPO_ROOT / "custom_components" / "unihome" / "_native"),
    )
    imported_mods, _ = run_import_smoke(require_real_ha=True)
    import homeassistant.const as ha_const

    print(
        f"OK: imported {len(imported_mods)} custom_components.unihome modules "
        f"against Home Assistant {getattr(ha_const, '__version__', 'unknown')} with 0 @final overrides"
    )
