"""Tests for unihome.cli shared helpers, backup validation, and migrate subcommands."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from unihome.cli import main as cli
from unihome.cli._common import atomic_write_json, format_table
from unihome.cli.migrate_match import extract_device_keys
from unihome.cli.migrate_model import DeviceSnapshot, SnapshotBuckets
from unihome.cli.migrate_cmd import (
    EntitySnapshot,
    MigrationIntegrityError,
    _read_text_checked,
    build_backup_payload,
    parse_source_unique_id,
    parse_unihome_unique_id,
    save_backup_file,
    verify_backup_payload,
)


def test_format_table_and_atomic_write_json(tmp_path: Path) -> None:
    assert format_table([]) == ""
    out = format_table([("A", "BB"), ("123", "4")])
    assert out.splitlines() == ["A    BB", "123  4"]

    target = tmp_path / "data.json"
    with pytest.raises(TypeError):
        atomic_write_json(target, {"bad": object()})
    assert list(tmp_path.iterdir()) == []

    atomic_write_json(target, {"ok": True})
    assert json.loads(target.read_text(encoding="utf-8")) == {"ok": True}
    assert (target.stat().st_mode & 0o777) == 0o600


def test_backup_validation_and_read_text_checked(tmp_path: Path) -> None:
    payload = build_backup_payload(
        sources=["xiaomi_home"],
        entity_snapshots=[],
        device_snapshots=[],
        entry_snapshots=[],
    )
    verified = verify_backup_payload(payload)
    assert verified["backup_id"] == payload["backup_id"]

    tampered = dict(payload)
    tampered["tag"] = "tampered"
    with pytest.raises(MigrationIntegrityError, match="checksum mismatch"):
        verify_backup_payload(tampered)

    bad_id = dict(payload)
    bad_id["backup_id"] = "../escape"
    with pytest.raises(MigrationIntegrityError, match="Invalid backup_id"):
        verify_backup_payload(bad_id)

    # _read_text_checked rejects directory & oversized file
    d = tmp_path / "subdir"
    d.mkdir()
    assert _read_text_checked(d, tmp_path) == (None, "not_a_file")
    big = tmp_path / "big.yaml"
    big.write_text("x" * 100, encoding="utf-8")
    assert _read_text_checked(big, tmp_path, max_bytes=50) == (None, "file_too_large")


def test_unique_id_parsers_and_cli_migrate_backups(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ble = parse_source_unique_id("xiaomi_ble", "aa:bb:cc:dd:ee:ff_temperature")
    assert ble["kind"] == "attr" and ble["did_or_mac"] == "aabbccddeeff" and ble["attr"] == "temperature"

    miio = parse_source_unique_id("xiaomi_miio", "123456_temperature")
    assert miio["kind"] == "attr" and miio["did_or_mac"] == "123456" and miio["attr"] == "temperature"

    uh = parse_unihome_unique_id(EntitySnapshot(entity_id="sensor.x", unique_id="lumi.123_sensor_2_1", platform="unihome"))
    assert uh["did"] == "lumi.123" and uh["kind"] == "prop" and uh["siid"] == 2 and uh["piid"] == 1

    storage = tmp_path / ".storage"
    storage.mkdir()
    payload = build_backup_payload(
        sources=["xiaomi_home"],
        entity_snapshots=[],
        device_snapshots=[],
        entry_snapshots=[],
        tag="v019",
    )
    save_backup_file(tmp_path, payload)
    rc = cli.main(["migrate", "backups", "--ha-config", str(tmp_path)])
    assert rc == 0
    assert payload["backup_id"] in capsys.readouterr().out


def test_cli_migrate_handles_non_2_tuple_identifiers_and_connections() -> None:
    snap = DeviceSnapshot(
        id="dev1",
        identifiers=[("homekit", "entry1", "aid2"), ("bad",), ("unihome", "123456")],
        connections=[("mac", "aa:bb:cc:dd:ee:ff", "extra"), ("only_one",)],
    )
    assert snap.primary_domain() == "homekit"
    buckets = SnapshotBuckets(active_sources=frozenset({"xiaomi_home"}))
    buckets.add_device(snap)
    assert len(buckets.target_devices) == 1
    keys = extract_device_keys(snap)
    assert "123456" in keys["dids"] and "aabbccddeeff" in keys["macs"]
