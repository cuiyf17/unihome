"""Tests for SmartCore Matter 1.3 Bridge, HAMH import, and :5540 conflict detection."""
from __future__ import annotations

import sys

import json
from pathlib import Path
import socket
from typing import Any

import pytest

from tests.ha.conftest import harness, hass, light_info, plug_info  # noqa: F401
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


async def test_smartcore_matter_discriminator_zero_and_curator_adapter(
    hass, harness, tmp_path: Path
) -> None:
    """Verify discriminator=0 is not coerced to 3840 and curator matter_adapter apply/rollback work."""
    from custom_components.unihome.ecosystems.curator.engine import CurateOptions
    from custom_components.unihome.ecosystems.curator.matter_adapter import (
        async_apply_matter,
        async_rollback_matter,
    )
    from custom_components.unihome.ecosystems.curator.store import CuratorStore

    harness.hass.config.config_dir = str(tmp_path)
    if getattr(harness.hass, "states", None) is None:
        harness.hass.states = _FakeStates()
    harness.hass.states.async_set("light.hall", "on", {"friendly_name": "Hall Light"})
    harness.add(TransportKind.XIAOMIHUB, [light_info(), plug_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    started = await rt.smartcore.matter.async_start({"listen_port": 0, "discriminator": 0})
    assert started["ok"] is True
    assert started["pairing"]["discriminator"] == 0
    ecm = await rt.smartcore.matter.async_open_commissioning_window(
        timeout_secs=60, passcode=20202021, discriminator=0
    )
    assert ecm["ok"] is True
    assert ecm["pairing"]["discriminator"] == 0
    assert rt.smartcore.matter.status(include_qr=False)["pairing"].get("qr_svg") is None

    await rt.smartcore.matter.async_user_stop()
    assert rt.smartcore.matter.status()["enabled"] is False
    assert rt.smartcore.matter.status()["pairing"]["discriminator"] == 0

    # Curator matter_adapter apply & rollback must use _config / async_save_config cleanly
    store = CuratorStore(harness.hass)
    opts = CurateOptions(target="matter_bridge")
    applied = await async_apply_matter(harness.hass, opts, store, entry=entry, dry_run=False)
    assert applied["applied"] is True
    snaps = await store.async_list_snapshots("matter_bridge")
    assert len(snaps) == 1
    full_snap = await store.async_get_snapshot(applied["snapshot_id"])
    assert full_snap is not None
    rb = await async_rollback_matter(harness.hass, full_snap, entry=entry)
    assert rb["ok"] is True
    await rt.smartcore.async_stop()


async def test_smartcore_matter_mdns_13_txt_and_subtypes(hass, harness, tmp_path: Path, monkeypatch) -> None:
    """Verify Matter 1.3 TXT fields (DT=14, PH=33, SII, SAI) and commissionable subtype records."""
    import sys
    from types import ModuleType

    harness.hass.config.config_dir = str(tmp_path)
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data
    mgr = rt.smartcore.matter
    await mgr._async_load_store()

    registered: list[Any] = []
    unregistered: list[Any] = []

    class _FakeServiceInfo:
        def __init__(self, stype: str, name: str, *, port: int, properties: dict, server: str, parsed_addresses: list) -> None:
            self.type = stype
            self.name = name
            self.port = port
            self.properties = properties
            self.server = server
            self.parsed_addresses = parsed_addresses

    class _FakeAzc:
        async def async_register_service(self, info: Any) -> None:
            registered.append(info)

        async def async_unregister_service(self, info: Any) -> None:
            unregistered.append(info)

    fake_zc = ModuleType("homeassistant.components.zeroconf")
    fake_zc.AsyncServiceInfo = _FakeServiceInfo  # type: ignore[attr-defined]

    async def _get_azc(_hass: Any) -> _FakeAzc:
        return _FakeAzc()

    fake_zc.async_get_async_zeroconf = _get_azc  # type: ignore[attr-defined]
    fake_zc.async_get_async_instance = _get_azc  # type: ignore[attr-defined]
    fake_net = ModuleType("homeassistant.components.network")

    async def _get_addrs(_hass: Any) -> list[str]:
        return ["192.168.1.10", "fe80::1", "2409:8a00::1"]

    fake_net.async_get_announce_addresses = _get_addrs  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "homeassistant.components.zeroconf", fake_zc)
    monkeypatch.setitem(sys.modules, "homeassistant.components.network", fake_net)

    await mgr._async_advertise_mdns(5540, {"discriminator": 3521, "window_open": True})
    assert [r.type for r in registered] == ["_matterc._udp.local."]
    assert registered[0].name == "FFF180000DC1._matterc._udp.local."
    txt = registered[0].properties
    assert txt["DT"] == "14"
    assert txt["PH"] == "33"
    assert txt["D"] == "3521"
    assert txt["CM"] == "1"
    assert txt["SII"] == "500"
    assert txt["SAI"] == "300"
    assert registered[0].parsed_addresses == ["192.168.1.10", "fe80::1"]

    await mgr._async_unregister_mdns()
    assert len(unregistered) == 1
    await rt.smartcore.async_stop()


async def test_smartcore_matter_check_port_ignores_own_running_socket(hass, harness, tmp_path: Path) -> None:
    """Running SmartCore Matter must report owned_by_smartcore=True and conflict=False on its own port."""
    harness.hass.config.config_dir = str(tmp_path)
    if getattr(harness.hass, "states", None) is None:
        harness.hass.states = _FakeStates()
    harness.hass.states.async_set("light.hall", "on", {"friendly_name": "Hall"})
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    started = await rt.smartcore.matter.async_start({"listen_port": 0})
    assert started["ok"] is True
    bound_port = int(started["port"])
    probe = await rt.smartcore.matter.async_check_port(port=bound_port)
    assert probe["conflict"] is False
    assert probe.get("owned_by_smartcore") is True
    assert probe["port"] == bound_port

    # Explicit filter with 0 matches still locks explicit_device_set so OmniSwitchboard deltas do not leak
    await rt.smartcore.matter.async_update_filter({"domains": ["cover"]})
    assert rt.smartcore.matter.status()["metrics"]["bridged_devices"] == 0
    rt.smartcore.switchboard.update_state_json(
        json.dumps(
            {
                "entity_id": "light.unbridged_delta",
                "did": "u1",
                "name": "Unbridged",
                "room": "Hall",
                "domain": "light",
                "aliases": [],
                "state": "on",
                "attributes": {},
                "ranges": {},
                "fast_path": False,
                "updated_at_ms": 1,
                "revision": 1,
            }
        ),
        "ha",
    )
    import asyncio as _asyncio

    await _asyncio.sleep(0.05)
    assert rt.smartcore.matter.status()["metrics"]["bridged_devices"] == 0

    # New entity added to HA matching filter refreshes cleanly via async_refresh_devices
    harness.hass.states.async_set("cover.curtain_1", "closed", {"friendly_name": "Curtain"})
    assert await rt.smartcore.matter.async_refresh_devices() == 1
    assert rt.smartcore.matter.status()["metrics"]["bridged_devices"] == 1
    await rt.smartcore.async_stop()


async def test_smartcore_matter_operational_mdns_lifecycle_and_hex_node_id(
    hass, harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Operational <CFID>-<NodeID>._matter._tcp.local. mDNS stays alive when commissioning closes."""
    from types import ModuleType

    harness.hass.config.config_dir = str(tmp_path)
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data
    mgr = rt.smartcore.matter

    registered: list[Any] = []
    unregistered: list[Any] = []

    class _FakeAzc:
        async def async_register_service(self, info: Any) -> None:
            registered.append(info)

        async def async_unregister_service(self, info: Any) -> None:
            unregistered.append(info)

    class _FakeServiceInfo:
        def __init__(
            self,
            stype: str,
            name: str,
            *,
            port: int,
            properties: dict[str, str],
            server: str,
            parsed_addresses: list[str],
        ) -> None:
            self.type = stype
            self.name = name
            self.port = port
            self.properties = properties
            self.server = server
            self.parsed_addresses = parsed_addresses

    fake_zc = ModuleType("homeassistant.components.zeroconf")
    fake_zc.AsyncServiceInfo = _FakeServiceInfo  # type: ignore[attr-defined]

    async def _get_azc(_h: Any) -> _FakeAzc:
        return _FakeAzc()

    fake_zc.async_get_async_zeroconf = _get_azc  # type: ignore[attr-defined]
    fake_zc.async_get_async_instance = _get_azc  # type: ignore[attr-defined]
    fake_net = ModuleType("homeassistant.components.network")

    async def _get_addrs(_h: Any) -> list[str]:
        return ["10.0.0.15", "fe80::2"]

    fake_net.async_get_announce_addresses = _get_addrs  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "homeassistant.components.zeroconf", fake_zc)
    monkeypatch.setitem(sys.modules, "homeassistant.components.network", fake_net)

    # Exact format returned by Rust MatterBridgeServer.list_fabrics() ("0x000000000000002A")
    fabrics = [
        {
            "fabric_index": 1,
            "fabric_id": "0x0000000000000001",
            "node_id": "0x000000000000002A",
            "vendor_id": 0xFFF1,
            "label": "Apple Home",
            "compressed_fabric_id": "87E1B004E235A130",
        }
    ]
    await mgr._async_advertise_mdns(
        5540,
        {"discriminator": 3840, "window_open": True},
        fabrics=fabrics,
    )
    by_type = {r.type: r for r in registered}
    assert set(by_type) == {"_matterc._udp.local.", "_matter._tcp.local."}
    op_svc = by_type["_matter._tcp.local."]
    assert op_svc.name == "87E1B004E235A130-000000000000002A._matter._tcp.local."
    assert op_svc.properties == {"SII": "500", "SAI": "300", "T": "0"}

    # Closing commissioning window unregisters _matterc._udp.local. ONLY; _matter._tcp.local. stays live!
    await mgr._async_unregister_commissionable_mdns()
    assert [r.type for r in unregistered] == ["_matterc._udp.local."]
    assert len(mgr._op_mdns_by_key) == 1
    assert len(mgr._mdns_handles) == 1

    # Removing the fabric unregisters _matter._tcp.local.
    await mgr._async_sync_operational_mdns(5540, fabrics=[])
    assert [r.type for r in unregistered] == ["_matterc._udp.local.", "_matter._tcp.local."]
    assert len(mgr._op_mdns_by_key) == 0
    await rt.smartcore.async_stop()
