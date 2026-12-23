# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_migration' == '__init__' else _il.import_module('.test_migration', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def test_offline_cli_scan_backup_apply_restore(tmp_path, capsys):
    ha_dir = tmp_path / "ha_config"
    _build_offline_ha_config(ha_dir)

    # 1. scan
    assert cli.main(["migrate", "scan", "--ha-config", str(ha_dir), "--json"]) == 0
    scan_out = json.loads(capsys.readouterr().out)
    assert scan_out["counts"]["matched_entities"] == 1
    assert scan_out["matches"][0]["source_entity_id"] == "light.study_lamp"
    assert scan_out["references"][0]["status"] == "preserved"

    # 2. dry-run apply does not modify .storage
    assert cli.main(["migrate", "apply", "--ha-config", str(ha_dir), "--dry-run", "--json"]) == 0
    dry_out = json.loads(capsys.readouterr().out)
    assert dry_out["dry_run"] is True
    assert len(dry_out["entity_handovers"]) == 1

    # 3. real apply with --disable-sources
    assert cli.main([
        "migrate", "apply", "--ha-config", str(ha_dir), "--disable-sources", "--tag", "cli_cutover", "--json"
    ]) == 0
    apply_out = json.loads(capsys.readouterr().out)
    assert apply_out["applied"] is True
    bid = apply_out["backup_id"]

    ent_doc = json.loads((ha_dir / ".storage" / "core.entity_registry").read_text(encoding="utf-8"))
    by_uid = {e["unique_id"]: e for e in ent_doc["data"]["entities"]}
    assert by_uid["1001_light_2"]["entity_id"] == "light.study_lamp"
    assert by_uid["1001_light_2"]["name"] == "My Study Lamp"
    assert by_uid["1001_light_2"]["options"] == {"recorder": {"include": True}}
    assert by_uid["xiaomi_home.light_1001_s_2"]["entity_id"] == "light.study_lamp_migrated_backup"
    assert by_uid["xiaomi_home.light_1001_s_2"]["disabled_by"] == "user"

    cfg_doc = json.loads((ha_dir / ".storage" / "core.config_entries").read_text(encoding="utf-8"))
    assert cfg_doc["data"]["entries"][0]["disabled_by"] == "user"

    # 4. backups list
    assert cli.main(["migrate", "backups", "--ha-config", str(ha_dir), "--json"]) == 0
    bkps = json.loads(capsys.readouterr().out)
    assert len(bkps) == 1 and bkps[0]["backup_id"] == bid and bkps[0]["valid"] is True

    # 5. backup --out export
    exported = tmp_path / "cli_export.json"
    assert cli.main(["migrate", "backup", "--ha-config", str(ha_dir), "--out", str(exported)]) == 0
    capsys.readouterr()
    assert exported.is_file()

    # 6. restore
    assert cli.main(["migrate", "restore", "--ha-config", str(ha_dir), "--backup", bid, "--json"]) == 0
    res_out = json.loads(capsys.readouterr().out)
    assert res_out["restored"] is True

    ent_after = json.loads((ha_dir / ".storage" / "core.entity_registry").read_text(encoding="utf-8"))
    by_uid_after = {e["unique_id"]: e for e in ent_after["data"]["entities"]}
    assert by_uid_after["xiaomi_home.light_1001_s_2"]["entity_id"] == "light.study_lamp"
    assert by_uid_after["xiaomi_home.light_1001_s_2"]["disabled_by"] is None
    assert by_uid_after["1001_light_2"]["entity_id"] == "light.1001_light_2"
    assert by_uid_after["1001_light_2"]["options"] == {}

    cfg_after = json.loads((ha_dir / ".storage" / "core.config_entries").read_text(encoding="utf-8"))
    assert cfg_after["data"]["entries"][0]["disabled_by"] is None

    # 7. corrupted backup fails restore with exit code 1
    tamper_file = ha_dir / ".storage" / "unihome_migration" / f"{bid}.json"
    bad = json.loads(tamper_file.read_text(encoding="utf-8"))
    bad["tag"] = "corrupted"
    tamper_file.write_text(json.dumps(bad), encoding="utf-8")
    assert cli.main(["migrate", "restore", "--ha-config", str(ha_dir), "--backup", bid]) == 1
    assert "integrity check failed" in capsys.readouterr().err
