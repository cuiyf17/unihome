"""Tests for SmartCore Step 0 dynamic storage parsers & HAMH migration (no secrets)."""
from __future__ import annotations

import json
from pathlib import Path
import plistlib
import socket

from custom_components.unihome.bridges.hamh_migrator import (
    check_matter_port_conflict,
    matches_hamh_filter,
    scan_hamh_installations,
)
from custom_components.unihome.bridges.hap_storage import (
    extract_ha_assistant_metadata,
    parse_ha_homekit_storage,
    parse_homebridge_persist,
    resolve_storage_dir,
)


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_dynamic_storage_path_resolution(tmp_path: Path) -> None:
    class _Cfg:
        def __init__(self, base: Path) -> None:
            self._base = base

        def path(self, *parts: str) -> str:
            return str(self._base.joinpath(*parts))

    class _Hass:
        def __init__(self, base: Path) -> None:
            self.config = _Cfg(base)

    custom_base = tmp_path / "native_ha_home"
    assert resolve_storage_dir(_Hass(custom_base)) == (custom_base / ".storage").resolve()
    assert resolve_storage_dir(config_dir=custom_base) == (custom_base / ".storage").resolve()


def test_parse_ha_homekit_storage_and_assistant_metadata(tmp_path: Path) -> None:
    st = tmp_path / ".storage"
    eid = "01TESTHOMEKITENTRY00000001"
    _write_json(
        st / "core.config_entries",
        {
            "version": 1,
            "data": {
                "entries": [
                    {
                        "entry_id": eid,
                        "domain": "homekit",
                        "title": "HASS Bridge:21063",
                        "disabled_by": None,
                        "data": {"mode": "bridge", "port": 21063},
                        "options": {"filter": {"include_domains": ["light", "climate"]}},
                    }
                ]
            },
        },
    )
    _write_json(
        st / f"homekit.{eid}.state",
        {
            "mac": "AA:BB:CC:DD:EE:01",
            "config_version": 42,
            "accessories_hash": "deadbeef",
            "private_key": "11" * 32,
            "public_key": "22" * 32,
            "paired_clients": {"11111111-2222-3333-4444-555555555555": "33" * 32},
            "client_properties": {"11111111-2222-3333-4444-555555555555": 1},
            "client_uuid_to_bytes": {"11111111-2222-3333-4444-555555555555": "abcd"},
        },
    )
    _write_json(
        st / f"homekit.{eid}.aids",
        {
            "version": 1,
            "data": {
                "allocations": {"light.living_main": 1001, "climate.study_ac": 1002},
                "accessory_types": {"light.living_main": "light"},
            },
        },
    )
    _write_json(
        st / f"homekit.{eid}.iids",
        {
            "version": 2,
            "data": {
                "allocations": {
                    "1001": {"3E__14_": 2, "43___": 8, "43__25_": 9, "43__8_": 10},
                }
            },
        },
    )
    _write_json(
        st / "core.area_registry",
        {"version": 1, "data": {"areas": [{"id": "living", "name": "客厅"}]}},
    )
    _write_json(
        st / "core.device_registry",
        {"version": 1, "data": {"devices": [{"id": "dev1", "area_id": "living", "name": "吸顶灯"}]}},
    )
    _write_json(
        st / "core.entity_registry",
        {
            "version": 1,
            "data": {
                "entities": [
                    {
                        "entity_id": "light.living_main",
                        "device_id": "dev1",
                        "name": "主灯",
                        "aliases": ["客厅大灯", "Living Ceiling"],
                        "labels": ["lighting"],
                    }
                ]
            },
        },
    )
    _write_json(
        st / "homeassistant.exposed_entities",
        {
            "version": 1,
            "data": {
                "exposed_entities": {
                    "light.living_main": {
                        "assistants": {"cloud.google_assistant": {}, "conversation": {}}
                    }
                }
            },
        },
    )

    bridges = parse_ha_homekit_storage(config_dir=tmp_path)
    assert len(bridges) == 1
    b = bridges[0]
    assert b["mac"] == "AA:BB:CC:DD:EE:01"
    assert b["config_version"] == 42
    assert b["port"] == 21063
    assert b["paired_count"] == 1
    assert "private_key" not in b  # redacted by default

    full = parse_ha_homekit_storage(config_dir=tmp_path, include_secrets=True)[0]
    assert full["private_key"] == "11" * 32
    assert full["aid_allocations"]["light.living_main"] == 1001
    assert full["iid_allocations"]["1001"]["43__25_"] == 9

    meta = extract_ha_assistant_metadata(config_dir=tmp_path)
    assert meta["areas"] == {"living": "客厅"}
    ent = meta["entities"]["light.living_main"]
    assert ent["area_name"] == "客厅"
    assert ent["aliases"] == ["客厅大灯", "Living Ceiling"]
    assert ent["exposed_assistants"] == ["cloud.google_assistant", "conversation"]


def test_parse_homebridge_persist(tmp_path: Path) -> None:
    persist = tmp_path / "persist"
    _write_json(
        persist / "AccessoryInfo.AABBCCDDEE02.json",
        {
            "displayName": "Test Homebridge",
            "username": "AA:BB:CC:DD:EE:02",
            "pincode": "031-45-154",
            "signSk": "aa" * 32,
            "signPk": "bb" * 32,
            "pairedClients": {"ctrl-1": "cc" * 32},
            "pairedClientsPermission": {"ctrl-1": 1},
            "configVersion": 7,
            "setupID": "X9Y2",
        },
    )
    _write_json(persist / "IdentifierCache.AABBCCDDEE02.json", {"cache": {"k1": 2}})
    hbs = parse_homebridge_persist(persist, include_secrets=True)
    assert len(hbs) == 1
    assert hbs[0]["mac"] == "AA:BB:CC:DD:EE:02"
    assert hbs[0]["paired_count"] == 1
    assert hbs[0]["identifier_cache"] == {"k1": 2}


def test_hamh_launchd_scan_kv_import_and_port_conflict(tmp_path: Path) -> None:
    mh_dir = tmp_path / "matter-hub"
    data_dir = mh_dir / "data"
    app_dir = data_dir / "app"
    app_dir.mkdir(parents=True)
    (app_dir / "driver.json").write_text('{"kind":"file","type":"kv"}', encoding="utf-8")
    (app_dir / "bridges.ids").write_text('["bridge_abc"]', encoding="utf-8")
    _write_json(
        app_dir / "bridges.bridge_abc",
        {
            "id": "bridge_abc",
            "name": "Zhonghong AC",
            "port": 5540,
            "filter": {
                "include": [{"type": "pattern", "value": "climate.zhong_hong_hvac_1_*"}],
                "exclude": [{"type": "entity_id", "value": "climate.zhong_hong_hvac_1_99"}],
            },
            "featureFlags": {"homeassistantAreas": True},
            "commissioning": {
                "passcode": 8370894,
                "discriminator": 3521,
                "manualPairingCode": "33143805101",
                "qrPairingCode": "MT:Y.K90IRV01G0IQ3R600",
            },
            "deviceCount": 6,
        },
    )
    _write_json(
        app_dir / "entity-identities.data",
        {
            "version": 1,
            "identities": {
                "bridge_abc": {
                    "zh1": {
                        "endpointId": "climate_zhong_hong_hvac_1_1",
                        "lastEntityId": "climate.zhong_hong_hvac_1_1",
                    }
                }
            },
        },
    )

    sh_path = mh_dir / "start.sh"
    sh_path.write_text(
        '#!/bin/bash\nHERE="$(cd "$(dirname "$0")" && pwd)"\n'
        'exec bin start --storage-location="$HERE/data" --http-port=18482 --mdns-network-interface=en10 --mdns-strip-global-ipv6\n',
        encoding="utf-8",
    )
    agents_dir = tmp_path / "LaunchAgents"
    agents_dir.mkdir()
    (agents_dir / "com.test.matter-hub.plist").write_bytes(
        plistlib.dumps(
            {
                "Label": "com.test.matter-hub",
                "ProgramArguments": [str(sh_path)],
                "WorkingDirectory": str(mh_dir),
            }
        )
    )

    installs = scan_hamh_installations(
        config_dir=tmp_path / "ha_cfg",
        launch_agents_dir=agents_dir,
        include_home_defaults=False,
    )
    assert len(installs) == 1
    inst = installs[0]
    assert inst["launchd_label"] == "com.test.matter-hub"
    assert inst["http_port"] == 18482
    assert inst["strip_global_ipv6"] is True
    assert inst["mdns_interface"] == "en10"
    assert len(inst["bridges"]) == 1
    b = inst["bridges"][0]
    assert b["name"] == "Zhonghong AC"
    assert b["anchored_entities"] == ["climate.zhong_hong_hvac_1_1"]
    assert matches_hamh_filter({"entity_id": "climate.zhong_hong_hvac_1_2"}, b["filter"])
    assert not matches_hamh_filter({"entity_id": "climate.zhong_hong_hvac_1_99"}, b["filter"])
    assert not matches_hamh_filter({"entity_id": "light.kitchen"}, b["filter"])

    # Simulate an active UDP socket occupying an ephemeral port -> conflict detected with stop_command
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    busy_port = sock.getsockname()[1]
    try:
        sock2 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock2.bind(("0.0.0.0", 0))
        wildcard_port = sock2.getsockname()[1]
        try:
            res = check_matter_port_conflict(
                port=wildcard_port, http_port=18482, installations=installs
            )
            assert res["conflict"] is True
            assert res["ipv4_busy"] is True
            assert res["launchd_label"] == "com.test.matter-hub"
            assert "launchctl bootout gui/" in res["stop_command"]
        finally:
            sock2.close()
    finally:
        sock.close()
    assert busy_port > 0


def test_hamh_filtering_secrets_ipv6_probe_and_ha2026_exposed(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify HAMH secret stripping, area/label/platform/includeMode=all, IPv6-disabled probe & HA 2026.9+ exposure."""
    import errno

    from custom_components.unihome.bridges import hamh_migrator

    # 1. Secrets stripped by default in scan_hamh_installations, preserved with include_secrets=True
    mh_dir = tmp_path / "mh"
    app_dir = mh_dir / "app"
    app_dir.mkdir(parents=True)
    (app_dir / "driver.json").write_text('{"kind":"file","type":"kv"}', encoding="utf-8")
    (app_dir / "bridges.ids").write_text('["b1"]', encoding="utf-8")
    _write_json(
        app_dir / "bridges.b1",
        {
            "id": "b1",
            "name": "Bridge",
            "port": 5540,
            "filter": {
                "includeMode": "all",
                "include": [
                    {"type": "domain", "value": "light"},
                    {"type": "area", "value": "客厅"},
                    {"type": "label", "value": "core"},
                    {"type": "platform", "value": "unihome"},
                ],
                "exclude": [],
            },
            "commissioning": {
                "passcode": 20202021,
                "discriminator": 3840,
                "manualPairingCode": "34970112332",
                "qrPairingCode": "MT:Y.K9042C00KA0648G00",
            },
        },
    )
    no_sec = scan_hamh_installations(
        config_dir=tmp_path / "ha",
        extra_paths=[mh_dir],
        launch_agents_dir=tmp_path / "no_agents",
        include_home_defaults=False,
    )
    br0 = no_sec[0]["bridges"][0]
    assert "passcode" not in br0
    assert "manual_pairing_code" not in br0
    assert "qr_pairing_code" not in br0
    assert br0["has_passcode"] is True

    with_sec = scan_hamh_installations(
        config_dir=tmp_path / "ha",
        extra_paths=[mh_dir],
        launch_agents_dir=tmp_path / "no_agents",
        include_home_defaults=False,
        include_secrets=True,
    )
    assert with_sec[0]["bridges"][0]["passcode"] == 20202021

    # 2. Filter matching on room/area_id/area_name, label, platform & includeMode=all
    flt = br0["filter"]
    assert matches_hamh_filter(
        {"entity_id": "light.a", "room": "客厅", "labels": ["core"], "platform": "unihome"},
        flt,
    )
    assert not matches_hamh_filter(
        {"entity_id": "light.b", "room": "卧室", "labels": ["core"], "platform": "unihome"},
        flt,
    )

    # 3. IPv6 disabled (EAFNOSUPPORT / EADDRNOTAVAIL) must NOT falsely report busy
    class _StubSock:
        def __init__(self, family, *_a):
            if family == socket.AF_INET6:
                raise OSError(errno.EAFNOSUPPORT, "Address family not supported")

        def setsockopt(self, *_a):
            pass

        def bind(self, *_a):
            pass

        def close(self):
            pass

    monkeypatch.setattr(hamh_migrator.socket, "socket", _StubSock)
    assert hamh_migrator._probe_udp_busy(socket.AF_INET6, "::", 5540) is False

    # 4. HA 2026.9+ core.entity_registry options exposure
    st = tmp_path / "ha2" / ".storage"
    _write_json(
        st / "core.entity_registry",
        {
            "version": 1,
            "data": {
                "entities": [
                    {
                        "entity_id": "light.er_exposed",
                        "options": {
                            "conversation": {"should_expose": True},
                            "cloud.google_assistant": {"should_expose": True},
                        },
                    }
                ]
            },
        },
    )
    meta = extract_ha_assistant_metadata(config_dir=tmp_path / "ha2")
    assert meta["entities"]["light.er_exposed"]["exposed_assistants"] == [
        "cloud.google_assistant",
        "conversation",
    ]
