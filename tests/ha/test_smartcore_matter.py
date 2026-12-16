"""Tests for SmartCore Matter 1.3 Bridge, HAMH import, and :5540 conflict detection."""
from __future__ import annotations

import json
from pathlib import Path
import socket

from tests.ha.conftest import harness, hass, light_info, plug_info, spec_loader  # noqa: F401
from unihome.core.types import TransportKind


def test_matter_qr_and_manual_code_vectors() -> None:
    from unihome.core.native import get_native_core

    nat = get_native_core()
    info = nat.matter_generate_pairing_py(8370894, 3521, 65521, 32768)
    assert info["qr_code"] == "MT:Y.K90IRV01G0IQ3R600"
    assert info["manual_code"] == "33143805101"
    assert "<svg" in info["qr_svg"]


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


async def test_smartcore_matter_hamh_import_and_conflict_guard(hass, harness, tmp_path: Path) -> None:
    ha_cfg = tmp_path / "ha"
    (ha_cfg / ".storage").mkdir(parents=True)
    mh_data = tmp_path / "matter-hub" / "data"
    app_dir = mh_data / "app"
    app_dir.mkdir(parents=True)
    (app_dir / "driver.json").write_text('{"kind":"file","type":"kv"}', encoding="utf-8")
    (app_dir / "bridges.ids").write_text('["b1"]', encoding="utf-8")
    (app_dir / "bridges.b1").write_text(
        json.dumps({
            "id": "b1",
            "name": "Living Room VRF",
            "port": 5540,
            "filter": {
                "include": [{"type": "pattern", "value": "light.*"}],
                "exclude": [],
            },
            "featureFlags": {"homeassistantAreas": True},
        }),
        encoding="utf-8",
    )

    harness.hass.config.config_dir = str(ha_cfg)
    if getattr(harness.hass, "states", None) is None:
        harness.hass.states = _FakeStates()
    harness.add(TransportKind.XIAOMIHUB, [light_info(), plug_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    # Inject a climate/light state in HA
    harness.hass.states.async_set("light.desk_lamp", "on", {"friendly_name": "台灯"})
    harness.hass.states.async_set("switch.kettle", "off", {"friendly_name": "水壶"})

    imp = await rt.smartcore.matter.async_import_hamh(storage_path=str(mh_data))
    assert imp["ok"] is True
    assert imp["imported_bridge"]["bridge_name"] == "Living Room VRF"
    assert imp["filter"]["include_patterns"] == ["light.*"]

    # Port busy simulation: bind a UDP socket on wildcard IPv4 ephemeral port
    busy_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    busy_sock.bind(("0.0.0.0", 0))
    busy_port = busy_sock.getsockname()[1]
    try:
        res_busy = await rt.smartcore.matter.async_start({"listen_port": busy_port})
        assert res_busy["ok"] is False
        assert res_busy["error"] == "port_in_use"
        assert res_busy["port_conflict"]["conflict"] is True
    finally:
        busy_sock.close()

    # Now start on ephemeral port cleanly (`listen_port=0` skips conflict block and picks free OS port)
    started = await rt.smartcore.matter.async_start({"listen_port": 0})
    assert started["ok"] is True
    assert started["running"] is True
    assert started["port"] > 0
    assert started["bridged_count"] >= 1

    # Open Multi-Admin Commissioning Window (ECM) & inspect fabrics
    ecm = await rt.smartcore.matter.async_open_commissioning_window(
        timeout_secs=180, passcode=20202021, discriminator=3841
    )
    assert ecm["ok"] is True
    assert ecm["pairing"]["window_open"] is True
    assert "<svg" in ecm["pairing"]["qr_svg"]
    assert rt.smartcore.matter.list_fabrics() == []

    # Dynamic storage path respects tmp_path (never /config)
    assert str(ha_cfg / ".storage") in rt.smartcore.matter.status()["storage_path"]
    await rt.smartcore.async_stop()
    assert rt.smartcore.matter.status()["running"] is False
