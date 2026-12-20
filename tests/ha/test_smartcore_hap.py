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


async def test_smartcore_hap_bug1_aid_aliases_and_iid1_pinning(hass, harness, tmp_path: Path) -> None:
    """Bug 1: resolve_ha_aid_aliases handles <platform>.<domain>.<uid>, expose_as_light & disabled switch."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

    from custom_components.unihome.bridges.hap_storage import resolve_ha_aid_aliases

    st = tmp_path / ".storage"
    hk_eid = "01BUG1TAKEOVER000000001"
    _write_json(
        st / "core.config_entries",
        {
            "version": 1,
            "data": {
                "entries": [
                    {
                        "entry_id": hk_eid,
                        "domain": "homekit",
                        "title": "HASS Bug1",
                        "disabled_by": None,
                        "data": {"mode": "bridge", "port": 0},
                        "options": {
                            "filter": {
                                "include_entities": ["light.bedroom_ceiling", "light.guest_fan"],
                            },
                            "entity_config": {
                                "switch.unused": {"name": "Unused", "type": "outlet"},
                            },
                        },
                    }
                ]
            },
        },
    )
    _write_json(
        st / "core.entity_registry",
        {
            "version": 1,
            "data": {
                "entities": [
                    {
                        "entity_id": "light.bedroom_ceiling",
                        "platform": "unihome",
                        "unique_id": "uid_bed",
                        "disabled_by": None,
                    },
                    {
                        "entity_id": "switch.guest_fan",
                        "platform": "unihome",
                        "unique_id": "uid_fan",
                        "disabled_by": "user",
                    },
                    {
                        "entity_id": "light.guest_fan",
                        "platform": "unihome",
                        "unique_id": "uid_fan",
                        "disabled_by": None,
                    },
                ]
            },
        },
    )
    priv = Ed25519PrivateKey.generate()
    priv_hex = priv.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()).hex()
    pub_hex = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
    _write_json(
        st / f"homekit.{hk_eid}.state",
        {
            "version": 1,
            "data": {
                "mac": "02:11:22:33:44:66",
                "config_version": 3,
                "private_key": priv_hex,
                "public_key": pub_hex,
                "paired_clients": {},
                "client_properties": {},
            },
        },
    )
    raw_aids = {
        "unihome.light.uid_bed": 5,
        "unihome.switch.uid_fan": 7,
    }
    _write_json(st / f"homekit.{hk_eid}.aids", {"version": 1, "data": {"allocations": raw_aids}})
    _write_json(
        st / f"homekit.{hk_eid}.iids",
        {
            "version": 1,
            "data": {
                "allocations": {
                    "5": {"3E_": 10, "43_light": 11},
                    "7": {"43_light": 12},
                }
            },
        },
    )

    resolved = resolve_ha_aid_aliases(raw_aids, storage_dir=st)
    assert resolved["light.bedroom_ceiling"] == 5
    assert resolved["light.guest_fan"] == 7

    harness.hass.config.config_dir = str(tmp_path)
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    res = await rt.smartcore.hap.async_takeover(entry_id=hk_eid)
    assert res["ok"] is True
    assert res["resolved_entity_aids"] >= 2

    snaps = [
        {"entity_id": "light.bedroom_ceiling", "domain": "light", "name": "Bed", "did": "d1", "state": "on", "attributes": {}},
        {"entity_id": "light.guest_fan", "domain": "light", "name": "Fan", "did": "d2", "state": "off", "attributes": {}},
    ]
    rt.smartcore._push_snapshots_to_switchboard(rt.smartcore.switchboard, snaps, "ha")
    await rt.smartcore.hap.async_refresh_devices(snapshots=snaps)
    st_json = json.loads(rt.smartcore.hap._server.export_state_json())
    assert rt.smartcore.hap._server.aid_for_entity("light.bedroom_ceiling") == 5
    assert rt.smartcore.hap._server.aid_for_entity("light.guest_fan") == 7
    iids = st_json["iid_allocations"]
    assert iids["5"].get("3E_") == 10
    assert iids["7"].get("3E_") == 1

    await rt.smartcore.async_stop()


async def test_smartcore_hap_bug2_and_3_curator_sync_and_entity_config(
    hass, harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bug 2 & 3: entity_config (outlet + name) renders in HAP and Curator apply/rollback syncs live bridge."""
    from types import SimpleNamespace

    from custom_components.unihome.bridges.smartcore_hap import SmartCoreHapManager
    from custom_components.unihome.ecosystems.curator import homekit_adapter
    from custom_components.unihome.ecosystems.curator.engine import CurateOptions
    from custom_components.unihome.ecosystems.curator.store import CuratorStore

    harness.hass.config.config_dir = str(tmp_path)
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    # Inject a fake HomeKit entry alongside our live unihome entry
    hk_eid = "01BUG2CURATOR0000000001"
    orig_opts = {
        "filter": {"include_entities": ["switch.printer_plug"], "exclude_entities": []},
        "entity_config": {"switch.printer_plug": {"type": "outlet", "name": "3D Printer"}},
    }
    fake_hk_entry = SimpleNamespace(
        entry_id=hk_eid,
        domain="homekit",
        title="HASS Curator",
        source="user",
        disabled_by="user",
        data={"mode": "bridge", "port": 21064},
        options=dict(orig_opts),
    )
    orig_entries = hass.config_entries.async_entries
    orig_get = getattr(hass.config_entries, "async_get_entry", None)
    updated_opts: dict[str, dict] = {}

    def _entries(domain=None):
        if domain == "homekit":
            return [fake_hk_entry]
        return orig_entries(domain)

    def _get_entry(eid):
        if eid == hk_eid:
            return fake_hk_entry
        return orig_get(eid) if callable(orig_get) else None

    def _update_entry(ent, *, options=None, **_kw):
        if options is not None:
            ent.options = dict(options)
            updated_opts[ent.entry_id] = dict(options)

    monkeypatch.setattr(hass.config_entries, "async_entries", _entries)
    monkeypatch.setattr(hass.config_entries, "async_get_entry", _get_entry, raising=False)
    monkeypatch.setattr(hass.config_entries, "async_update_entry", _update_entry, raising=False)

    hap_mgr = rt.smartcore.hap
    snaps = [
        {"entity_id": "switch.printer_plug", "domain": "switch", "name": "Printer", "did": "d_sw", "state": "on", "attributes": {}},
        {"entity_id": "light.hall", "domain": "light", "name": "Hall", "did": "d_hl", "state": "off", "attributes": {}},
    ]
    res = await hap_mgr.async_create_bridge(
        bridge_name="Bug3 Bridge",
        port=0,
        filter_cfg={"include_entities": ["switch.printer_plug"]},
        entity_config={"switch.printer_plug": {"type": "outlet", "name": "3D Printer"}},
    )
    assert res["ok"] is True
    hap_mgr._config["active"]["takeover_entry_id"] = hk_eid

    rt.smartcore._push_snapshots_to_switchboard(rt.smartcore.switchboard, snaps, "ha")
    await hap_mgr.async_refresh_devices(snapshots=snaps)
    st1 = json.loads(hap_mgr._server.export_state_json())
    sw_aid = hap_mgr._server.aid_for_entity("switch.printer_plug")
    assert sw_aid is not None and sw_aid > 1
    assert any(k.startswith("47_") for k in st1["iid_allocations"][str(sw_aid)]), st1["iid_allocations"][str(sw_aid)]
    assert hap_mgr._server.aid_for_entity("light.hall") is None

    # Curator apply & rollback propagate directly to live SmartCore HAP
    sync_calls: list[dict] = []
    orig_apply_fn = SmartCoreHapManager.async_apply_config_update

    async def _wrapped_apply(self, **kw):
        sync_calls.append(dict(kw))
        return await orig_apply_fn(self, **kw)

    monkeypatch.setattr(SmartCoreHapManager, "async_apply_config_update", _wrapped_apply)
    monkeypatch.setattr(type(rt.smartcore), "sync_all_to_switchboard", lambda _self, _src="ha": snaps)
    monkeypatch.setattr(type(rt.smartcore), "build_entity_snapshots", lambda _self: snaps)

    store = CuratorStore(hass)
    plan = {
        "recommended_entity_ids": ["switch.printer_plug", "light.hall"],
        "current_entity_ids": ["switch.printer_plug"],
        "bridge_title": "HASS Curator",
        "mode": "bridge",
        "before_count": 1,
    }

    async def _fake_plan_internal(*_a, **_kw):
        return (plan, {}, {}, fake_hk_entry)

    monkeypatch.setattr(homekit_adapter, "_async_plan_homekit_internal", _fake_plan_internal)
    apply_res = await homekit_adapter.async_apply_homekit(
        hass, CurateOptions(), store, dry_run=False
    )
    assert apply_res["applied"] is True
    assert apply_res["smartcore_hap_synced"] is True
    assert len(sync_calls) == 1
    assert set(sync_calls[0]["filter_cfg"]["include_entities"]) == {"switch.printer_plug", "light.hall"}
    assert hap_mgr._server.aid_for_entity("light.hall") is not None

    # Type change from outlet -> switch produces service 49 on live HAP bridge
    await hap_mgr.async_apply_config_update(
        entry_id=hk_eid,
        filter_cfg={"include_entities": ["switch.printer_plug", "light.hall"]},
        entity_config={"switch.printer_plug": {"type": "switch", "name": "Printer Plain"}},
    )
    st2 = json.loads(hap_mgr._server.export_state_json())
    assert any(k.startswith("49_") for k in st2["iid_allocations"][str(sw_aid)]), st2["iid_allocations"][str(sw_aid)]

    rb_res = await homekit_adapter.async_rollback_homekit(
        hass,
        {"snapshot_id": apply_res["snapshot_id"], "entry_id": hk_eid, "previous_data": orig_opts},
    )
    assert rb_res["ok"] is True
    assert rb_res["smartcore_hap_synced"] is True
    assert hap_mgr.status()["metrics"]["accessory_count"] == 2  # Bridge + switch.printer_plug only

    await rt.smartcore.async_stop()


async def test_smartcore_hap_bug4_and_bug5_sub_bridge_and_persist_restart(
    hass, harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bug 4 & 5: creating a bridge preserves primary, returns sub port; persist_path beats stale import_state."""
    from custom_components.unihome.bridges.smartcore_hap import SmartCoreHapManager

    harness.hass.config.config_dir = str(tmp_path)
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data
    hap_mgr = rt.smartcore.hap

    async def _fake_adv(_self, _srv, _port: int, *, bridge_id: str = "") -> None:
        return None

    monkeypatch.setattr(SmartCoreHapManager, "_async_advertise_mdns", _fake_adv)

    p1 = await hap_mgr.async_create_bridge(bridge_name="Primary Bridge", port=0)
    assert p1["ok"] is True
    primary_port = p1["port"]
    assert hap_mgr.status()["primary_running"] is True

    # Creating a second bridge creates a non-destructive sub-bridge & returns sub's port
    p2 = await hap_mgr.async_create_bridge(bridge_name="Extra Sub", port=0, room="Study")
    assert p2["ok"] is True
    assert p2["bridge_id"].startswith("sub_")
    assert p2["port"] != primary_port
    st = hap_mgr.status()
    assert st["primary_running"] is True
    assert len(st["bridges"]) == 1 and st["bridges"][0]["running"] is True

    # Bug 5: simulate newer paired_clients persisted on disk vs empty paired_clients in stale import_state
    persist_file = hap_mgr._state_persist_path
    assert persist_file is not None and persist_file.is_file()
    await hap_mgr.async_stop()
    persisted = json.loads(persist_file.read_text(encoding="utf-8"))
    persisted["paired_clients"] = {"11111111-2222-3333-4444-555555555555": "11" * 32}
    persisted["client_properties"] = {"11111111-2222-3333-4444-555555555555": 1}
    persist_file.write_text(json.dumps(persisted), encoding="utf-8")
    hap_mgr._config["active"]["import_state"] = {
        "mac": persisted["mac"],
        "config_version": 1,
        "private_key_hex": persisted["private_key_hex"],
        "public_key_hex": persisted["public_key_hex"],
        "paired_clients": {},
        "client_properties": {},
        "setup_id": persisted["setup_id"],
        "pincode": persisted["pincode"],
        "aid_allocations": {},
        "iid_allocations": {},
    }
    res2 = await hap_mgr.async_ensure_started(snapshots=[])
    assert res2["ok"] is True
    assert hap_mgr.status()["metrics"]["paired_clients_count"] == 1

    # Remove sub-bridge cleanly
    rm = await hap_mgr.async_remove_bridge(p2["bridge_id"])
    assert rm["ok"] is True
    assert len(hap_mgr.status()["bridges"]) == 0

    await rt.smartcore.async_stop()


async def test_smartcore_hap_opt_in_room_bridges(
    hass, harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Opt-in per-room bridges split cleanly, preserve ports on sync, and toggle back to primary without data loss."""
    from custom_components.unihome.bridges.smartcore_hap import SmartCoreHapManager

    harness.hass.config.config_dir = str(tmp_path)
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data
    hap_mgr = rt.smartcore.hap

    async def _fake_adv(_self, _srv, _port: int, *, bridge_id: str = "") -> None:
        return None

    monkeypatch.setattr(SmartCoreHapManager, "_async_advertise_mdns", _fake_adv)

    await hap_mgr.async_create_bridge(bridge_name="Single Primary", port=0)
    assert hap_mgr.status()["room_bridges_enabled"] is False
    assert hap_mgr.status()["primary_running"] is True

    snaps = [
        {"entity_id": "light.lr_1", "domain": "light", "name": "LR 1", "room": "客厅", "did": "d1", "state": "on", "attributes": {}},
        {"entity_id": "light.lr_2", "domain": "light", "name": "LR 2", "room": "客厅", "did": "d2", "state": "off", "attributes": {}},
        {"entity_id": "light.mb_1", "domain": "light", "name": "MB 1", "room": "主卧", "did": "d3", "state": "off", "attributes": {}},
    ]
    en1 = await hap_mgr.async_set_room_bridges(enabled=True, snapshots=snaps)
    assert en1["ok"] is True
    assert en1["room_bridges_enabled"] is True
    assert en1["primary_running"] is False  # paused to avoid duplicate HomeKit accessories
    by_room1 = {b["room"]: b for b in en1["bridges"]}
    assert set(by_room1) == {"客厅", "主卧"}
    assert by_room1["客厅"]["entity_count"] == 2
    assert by_room1["主卧"]["entity_count"] == 1
    assert by_room1["客厅"]["running"] and by_room1["主卧"]["running"]

    # Repeated sync keeps exact same port and MAC per room bridge
    en2 = await hap_mgr.async_set_room_bridges(enabled=True, snapshots=snaps)
    by_room2 = {b["room"]: b for b in en2["bridges"]}
    for rm in ("客厅", "主卧"):
        assert by_room2[rm]["port"] == by_room1[rm]["port"]
        assert by_room2[rm]["mac"] == by_room1[rm]["mac"]

    # Disable restores single primary and stops room sub-bridges without deleting saved config
    dis = await hap_mgr.async_set_room_bridges(enabled=False, snapshots=snaps)
    assert dis["ok"] is True
    assert dis["room_bridges_enabled"] is False
    assert dis["primary_running"] is True
    assert all(not b["running"] for b in dis["bridges"])

    # Re-enable reuses exact same MAC & port
    en3 = await hap_mgr.async_set_room_bridges(enabled=True, snapshots=snaps)
    by_room3 = {b["room"]: b for b in en3["bridges"]}
    for rm in ("客厅", "主卧"):
        assert by_room3[rm]["port"] == by_room1[rm]["port"]
        assert by_room3[rm]["mac"] == by_room1[rm]["mac"]

    await rt.smartcore.async_stop()

