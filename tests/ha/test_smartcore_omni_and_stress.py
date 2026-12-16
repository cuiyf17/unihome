"""Tests for SmartCore OmniSwitchboard anti-echo, WS, OptionsFlow, Diagnostics & 150-dev stress."""
from __future__ import annotations

import json
from pathlib import Path
import resource
import sys

from tests.ha.conftest import (  # noqa: F401
    DOMAIN,
    harness,
    hass,
    light_info,
    plug_info,
    spec_loader,
    ws,
)
from unihome.core.types import TransportKind


class _FakeState:
    def __init__(self, entity_id: str, state: str, attributes: dict) -> None:
        self.entity_id = entity_id
        self.state = state
        self.attributes = attributes


class _FakeStates:
    def __init__(self) -> None:
        self._items: dict[str, _FakeState] = {}

    def async_set(self, entity_id: str, state: str, attributes: dict | None = None) -> None:
        self._items[entity_id] = _FakeState(entity_id, state, dict(attributes or {}))

    def async_all(self) -> list[_FakeState]:
        return list(self._items.values())

    def get(self, entity_id: str) -> _FakeState | None:
        return self._items.get(entity_id)


async def test_omni_anti_echo_stagger_ws_options_and_diagnostics(harness, ws, tmp_path: Path) -> None:
    from custom_components.unihome.config_flow import UniHomeConfigFlow
    from custom_components.unihome.diagnostics import async_get_config_entry_diagnostics

    harness.hass.config.config_dir = str(tmp_path)
    if getattr(harness.hass, "states", None) is None:
        harness.hass.states = _FakeStates()
    harness.add(TransportKind.XIAOMIHUB, [light_info(), plug_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    # 1. OmniSwitchboard anti-echo suppression across ecosystems
    harness.hass.states.async_set("light.test_lamp", "off", {"friendly_name": "测试灯"})
    rt.smartcore.sync_all_to_switchboard("ha")
    r1 = rt.smartcore.dispatch_command("light.test_lamp", "turn_on", {"brightness": 120}, origin="hap")
    assert r1["dispatched"] is True and r1["suppressed_echo"] is False
    r2 = rt.smartcore.dispatch_command("light.test_lamp", "turn_on", {"brightness": 120}, origin="ha")
    assert r2["dispatched"] is False and r2["suppressed_echo"] is True

    # 2. Save Gemini API key via WS & ensure never echoed in WS status or Diagnostics
    secret_key = "AIzaSySecretUnitTestKey999999"
    _c, _i, gem_saved = await ws(
        "unihome/smartcore_gemini_action",
        action="save",
        config={"enabled": True, "api_key": secret_key, "model": "gemini-2.5-flash"},
    )
    assert gem_saved["ok"] is True and gem_saved["key_set"] is True
    assert secret_key not in json.dumps(gem_saved)

    _c, _i, st = await ws("unihome/smartcore_status")
    assert "switchboard" in st
    assert secret_key not in json.dumps(st)

    # Non-admin denied
    _c, _i, err = await ws("unihome/smartcore_status", admin=False)
    assert err[0] == "unauthorized"

    # Diagnostics redaction check (inject simulated secrets to verify scrub)
    rt.smartcore._hap = type(
        "_StubHap",
        (),
        {
            "status": lambda self: {
                "running": True,
                "active_sessions": 2,
                "pincode": "123-45-678",
                "private_key": "deadbeef" * 8,
            },
            "async_stop": lambda self: __import__("asyncio").sleep(0),
        },
    )()
    diag = await async_get_config_entry_diagnostics(harness.hass, entry)
    diag_txt = json.dumps(diag)
    assert "smartcore" in diag
    assert "123-45-678" not in diag_txt
    assert ("deadbeef" * 8) not in diag_txt
    assert secret_key not in diag_txt

    # 3. OptionsFlow SmartCore step navigation
    flow = UniHomeConfigFlow.async_get_options_flow(entry)
    step = await flow.async_step_init({"section": "smartcore_matter"})
    assert step["type"] == "form" and step["step_id"] == "smartcore_matter"
    saved = await flow.async_step_smartcore_matter(
        {"enabled": True, "node_label": "Flow Bridge", "listen_port": 5541, "strip_global_ipv6": True}
    )
    assert saved["type"] == "create_entry"
    assert saved["data"]["smartcore"]["matter"]["listen_port"] == 5541

    await rt.smartcore.async_stop()


def test_150_device_dual_hap_matter_stress_and_memory_budget(tmp_path: Path) -> None:
    """Start HAP + Matter simultaneously with 150 devices, drive updates, and verify RSS < 15 MB & clean stop."""
    from unihome.core.native import get_native_core

    nat = get_native_core()
    sb = nat.OmniSwitchboard(1500)
    devs = [
        {
            "entity_id": f"{'climate' if i % 5 == 0 else 'light'}.stress_{i}",
            "did": f"{10000 + i}",
            "name": f"Stress Device {i}",
            "room": f"Zone {i % 8}",
            "domain": "climate" if i % 5 == 0 else "light",
            "aliases": [f"Alias {i}"],
            "state": "cool" if i % 5 == 0 else "on",
            "attributes": (
                {"temperature": 25.0, "current_temperature": 24.5, "hvac_modes": ["off", "cool"]}
                if i % 5 == 0
                else {"brightness": 190, "supported_color_modes": ["brightness"]}
            ),
            "ranges": {},
            "fast_path": True,
            "updated_at_ms": 1000,
            "revision": 0,
        }
        for i in range(150)
    ]

    rss_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    divisor = 1024 * 1024 if sys.platform == "darwin" else 1024

    hap = nat.HapBridgeServer(
        json.dumps({
            "bridge_name": "Stress HAP",
            "bind_ip": "127.0.0.1",
            "port": 0,
            "mac": "02:AA:BB:CC:DD:01",
            "pincode": "123-45-678",
            "setup_id": "STRS",
            "category": 2,
            "config_version": 1,
            "import_state": None,
        }),
        sb,
    )
    matter = nat.MatterBridgeServer(
        json.dumps({
            "listen_port": 0,
            "vendor_id": 65521,
            "product_id": 32768,
            "vendor_name": "UniHome",
            "product_name": "Stress Matter",
            "node_label": "Stress Matter",
            "location": "CN",
            "discriminator": 3840,
            "passcode": 20202021,
            "pbkdf2_iterations": 1000,
            "storage_path": str(tmp_path / "fabrics.json"),
            "unique_id": "stress-matter",
            "hardware_version": 1,
            "hardware_version_string": "1.0",
            "software_version": 1,
            "software_version_string": "1.3.0",
            "auto_open_commissioning": True,
        }),
        sb,
    )
    hap_port = hap.start()
    mat_port = matter.start()
    assert hap_port > 0 and mat_port > 0
    assert sb.is_runtime_running() is True

    try:
        devs_json = json.dumps(devs)
        hap.update_devices_json(devs_json)
        matter.set_devices_json(devs_json)
        for j in range(150):
            sb.update_state_json(json.dumps(devs[j]), "ha")
            sb.dispatch_command_json(
                json.dumps({
                    "id": 0,
                    "entity_id": devs[j]["entity_id"],
                    "did": devs[j]["did"],
                    "domain": devs[j]["domain"],
                    "service": "turn_on" if devs[j]["domain"] == "light" else "set_temperature",
                    "params": {"temperature": 24} if devs[j]["domain"] == "climate" else {},
                    "origin": "hap" if j % 2 == 0 else "matter",
                    "context_id": f"stress-{j}",
                    "fast_path": True,
                    "ts_ms": 5000 + j,
                })
            )
        _ = sb.drain_driver_commands_json(256)
        assert hap.metrics()["accessory_count"] == 151
        assert matter.metrics()["bridged_devices"] == 150
    finally:
        hap.stop()
        matter.stop()
        sb.shutdown()

    assert sb.is_runtime_running() is False
    rss_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    delta_mb = (rss_after - rss_before) / divisor
    assert delta_mb < 15.0, f"RSS growth too high: {delta_mb:.2f} MiB"
