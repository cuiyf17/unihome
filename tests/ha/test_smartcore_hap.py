"""Tests for SmartCore HAP R2 bridge, zero-re-pair HA takeover, and rollback."""
from __future__ import annotations

import json
from pathlib import Path
import time

import pytest

from tests.ha.conftest import harness, hass, light_info, plug_info  # noqa: F401
from unihome.core.types import TransportKind


def _write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), encoding="utf-8")


async def test_smartcore_hap_takeover_and_rollback(hass, harness, tmp_path: Path) -> None:
    st = tmp_path / ".storage"
    hk_eid = "01LEGACYHOMEKIT00000001"
    _write_json(
        st / "core.config_entries",
        {
            "version": 1,
            "data": {
                "entries": [
                    {
                        "entry_id": hk_eid,
                        "domain": "homekit",
                        "title": "HASS Bridge:0",
                        "disabled_by": None,
                        "data": {"mode": "bridge", "port": 0},
                        "options": {
                            "filter": {
                                "include_entities": ["light.d1", "light.bedroom"],
                            }
                        },
                    }
                ]
            },
        },
    )
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

    br_sk = Ed25519PrivateKey.generate()
    cl_sk = Ed25519PrivateKey.generate()
    br_sk_hex = br_sk.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()).hex()
    br_pk_hex = br_sk.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
    cl_pk_hex = cl_sk.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
    _write_json(
        st / f"homekit.{hk_eid}.state",
        {
            "mac": "AA:BB:CC:DD:EE:10",
            "config_version": 88,
            "private_key": br_sk_hex,
            "public_key": br_pk_hex,
            "paired_clients": {"11111111-2222-3333-4444-555555555555": cl_pk_hex},
            "client_properties": {"11111111-2222-3333-4444-555555555555": {"permissions": 1}},
        },
    )
    _write_json(
        st / f"homekit.{hk_eid}.aids",
        {"version": 1, "data": {"allocations": {"light.d1": 1001, "switch.d2": 1002}}},
    )
    _write_json(
        st / f"homekit.{hk_eid}.iids",
        {"version": 2, "data": {"allocations": {"1001": {"43___": 8, "43__25_": 9}}}},
    )

    harness.hass.config.config_dir = str(tmp_path)
    disabled_calls: list[tuple[str, object]] = []

    async def _fake_disable(eid: str, disabler: object) -> None:
        disabled_calls.append((eid, disabler))

    harness.hass.config_entries.async_set_disabled_by = _fake_disable
    harness.add(TransportKind.XIAOMIHUB, [light_info(), plug_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    res = await rt.smartcore.hap.async_takeover(
        entry_id=hk_eid, source="homeassistant_homekit", port_override=0
    )
    assert res["ok"] is True
    assert res["imported_paired_clients"] == 1
    assert res["imported_aids"] == 2
    assert res["port"] > 0
    assert res["setup_uri"].startswith("X-HM://")
    assert "<svg" in res["setup_qr_svg"]
    assert disabled_calls and disabled_calls[0][0] == hk_eid
    assert (st / "unihome_hap_backups" / hk_eid / f"homekit.{hk_eid}.state").is_file()

    # Check aid preserved in Rust HAP registry & camera snapshot setter
    assert rt.smartcore.hap._server.aid_for_entity("light.d1") == 1001
    rt.smartcore.hap.update_camera_snapshot("camera.front", b"\xff\xd8\xff\xd9")

    # Rollback stops Rust HAP and re-enables legacy HA homekit entry
    rb = await rt.smartcore.hap.async_rollback(entry_id=hk_eid)
    assert rb["ok"] is True and rb["running"] is False
    assert disabled_calls[-1] == (hk_eid, None)

    # Rollback for missing backup returns ok=False
    rb_missing = await rt.smartcore.hap.async_rollback(entry_id="nonexistent_eid")
    assert rb_missing["ok"] is False

    await rt.smartcore.async_stop()
    assert not rt.smartcore.is_runtime_running()


def test_hap_150_accessories_update_and_qr_fast() -> None:
    from unihome.core.native import get_native_core

    nat = get_native_core()
    sb = nat.OmniSwitchboard(1500)
    srv = nat.HapBridgeServer(
        json.dumps({
            "bridge_name": "Perf HAP",
            "bind_ip": "127.0.0.1",
            "port": 0,
            "mac": "02:11:22:33:44:55",
            "pincode": "123-45-678",
            "setup_id": "PERF",
            "category": 2,
            "config_version": 1,
            "import_state": None,
        }),
        sb,
    )
    devs = [
        {
            "entity_id": f"light.bench_{i}",
            "did": f"{i}",
            "name": f"Light {i}",
            "room": f"Room {i % 10}",
            "domain": "light",
            "aliases": [],
            "state": "on",
            "attributes": {"brightness": 180, "supported_color_modes": ["brightness"]},
            "ranges": None,
            "fast_path": True,
            "updated_at_ms": 1000,
            "revision": 1,
        }
        for i in range(150)
    ]
    t0 = time.perf_counter()
    srv.update_devices_json(json.dumps(devs))
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    port = srv.start()
    try:
        assert port > 0
        m = srv.metrics()
        assert m["accessory_count"] == 151  # 1 bridge + 150 devices
        assert elapsed_ms < 200.0
        # Zero drift AID lookup
        aid0 = srv.aid_for_entity("light.bench_0")
        assert aid0 is not None and aid0 >= 2
        # Unbridged OmniSwitchboard delta must not leak into explicit HAP roster
        sb.update_state_json(
            json.dumps(
                {
                    "entity_id": "light.unbridged_leak_check",
                    "did": "leak1",
                    "name": "Leak",
                    "room": "Hall",
                    "domain": "light",
                    "aliases": [],
                    "state": "on",
                    "attributes": {},
                    "ranges": None,
                    "fast_path": False,
                    "updated_at_ms": 2000,
                    "revision": 2,
                }
            ),
            "ha",
        )
        time.sleep(0.05)
        assert srv.metrics()["accessory_count"] == 151
        assert srv.aid_for_entity("light.unbridged_leak_check") is None
    finally:
        srv.stop()
        sb.shutdown()


def test_hap_bridge_server_native_state_persist_and_dirty_methods(tmp_path: Path) -> None:
    """[6] HapBridgeServer exposes persist path, dirty flags, and pairing/mDNS generations."""
    import os
    import sys

    from unihome.core.native import get_native_core

    nat = get_native_core()
    sb = nat.OmniSwitchboard(1500)
    srv = nat.HapBridgeServer(
        json.dumps({
            "bridge_name": "Persist Test",
            "bind_ip": "127.0.0.1",
            "port": 0,
            "mac": "02:AA:BB:CC:DD:01",
            "pincode": "234-56-789",
            "setup_id": "PRST",
            "category": 2,
            "config_version": 1,
            "import_state": None,
        }),
        sb,
    )
    try:
        assert srv.is_paired() is False
        assert srv.pairing_generation() == 0
        assert srv.mdns_generation() == 0
        # Fresh bridge generated a signing key -> take_state_dirty starts True then clears
        assert srv.take_state_dirty() is True
        assert srv.take_state_dirty() is False
        assert srv.take_mdns_dirty() is False

        persist_file = tmp_path / ".storage" / "hap_persist.json"
        srv.set_state_persist_path(str(persist_file))
        assert persist_file.is_file()
        if sys.platform != "win32":
            assert (os.stat(persist_file).st_mode & 0o777) == 0o600
        persisted = json.loads(persist_file.read_text(encoding="utf-8"))
        assert persisted["mac"] == "02:AA:BB:CC:DD:01"
        assert persisted["private_key_hex"]

        # Initial device sync establishes topology baseline; subsequent topology change bumps config_version
        dev1 = {
            "entity_id": "light.persist_1",
            "did": "p1",
            "name": "Persist Light",
            "room": "Living",
            "domain": "light",
            "aliases": [],
            "state": "on",
            "attributes": {"brightness": 128, "supported_color_modes": ["brightness"]},
            "ranges": None,
            "fast_path": True,
            "updated_at_ms": 1000,
            "revision": 1,
        }
        dev2 = {**dev1, "entity_id": "light.persist_2", "did": "p2", "name": "Persist Light 2"}
        srv.update_devices_json(json.dumps([dev1]))
        srv.update_devices_json(json.dumps([dev1, dev2]))
        assert srv.mdns_generation() >= 1
        assert srv.take_state_dirty() is True
        assert srv.take_mdns_dirty() is True
        assert srv.take_mdns_dirty() is False
    finally:
        srv.stop()
        sb.shutdown()


async def test_smartcore_hap_manager_persists_dirty_state_and_readvertises_mdns_sf(
    hass,
    harness,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """[6] SmartCoreHapManager configures 0o600 persist path via hass.config.path and updates mDNS sf on pairing/unpairing."""
    import os
    import sys

    from custom_components.unihome.bridges.smartcore_hap import SmartCoreHapManager

    harness.hass.config.config_dir = str(tmp_path)
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    # Safe fallback when hass is None or /nonexistent-ha-config -> no .storage write attempted
    mgr_none = SmartCoreHapManager(None, rt.smartcore)
    assert mgr_none._resolve_state_persist_path({}) is None
    hass.config.config_dir = "/nonexistent-ha-config"
    assert SmartCoreHapManager(hass, rt.smartcore)._resolve_state_persist_path({}) is None
    hass.config.config_dir = str(tmp_path)

    hap_mgr = rt.smartcore.hap
    adv_calls: list[tuple[int, dict[str, str]]] = []

    async def _fake_adv(_self, srv, port: int) -> None:
        rec = json.loads(srv.mdns_record_json(port))
        adv_calls.append((port, {str(k): str(v) for k, v in rec.get("txt") or ()}))

    monkeypatch.setattr(SmartCoreHapManager, "_async_advertise_mdns", _fake_adv)

    res = await hap_mgr.async_create_bridge(bridge_name="Dirty Poll Bridge", port=0)
    assert res["ok"] is True
    persist_path = hap_mgr._state_persist_path
    assert persist_path is not None
    assert persist_path.parent == tmp_path / ".storage"
    assert persist_path.is_file()
    if sys.platform != "win32":
        assert (os.stat(persist_path).st_mode & 0o777) == 0o600
    assert len(adv_calls) == 1
    assert adv_calls[0][1]["sf"] == "1"

    # Simulate pairing / unpairing dirty flags via a thin delegating proxy around the Rust server
    real_srv = hap_mgr._server
    paired_state = [False]
    state_dirty = [True]
    mdns_dirty = [True]
    pgen = [1]

    class _SrvProxy:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name: str):
            return getattr(self._inner, name)

        def is_paired(self) -> bool:
            return paired_state[0]

        def pairing_generation(self) -> int:
            return pgen[0]

        def take_state_dirty(self) -> bool:
            val = state_dirty[0]
            state_dirty[0] = False
            return val

        def take_mdns_dirty(self) -> bool:
            val = mdns_dirty[0]
            mdns_dirty[0] = False
            return val

        def mdns_record_json(self, port: int) -> str:
            return json.dumps({
                "instance_name": "Dirty Poll Bridge",
                "host_name": "smartcore-test",
                "port": port,
                "txt": [["sf", "0" if paired_state[0] else "1"], ["c#", "1"]],
            })

    hap_mgr._server = _SrvProxy(real_srv)
    try:
        paired_state[0] = True
        poll1 = await hap_mgr.async_poll_state_changes()
        assert poll1 == {"state_dirty": True, "mdns_dirty": True, "persisted": True, "mdns_updated": True}
        assert adv_calls[-1][1]["sf"] == "0"

        # Unpairing inside refresh tick also re-advertises sf=1
        paired_state[0] = False
        pgen[0] = 2
        state_dirty[0] = True
        mdns_dirty[0] = True
        await hap_mgr.async_refresh_devices(snapshots=[])
        assert adv_calls[-1][1]["sf"] == "1"
    finally:
        hap_mgr._server = real_srv

    await rt.smartcore.async_stop()
