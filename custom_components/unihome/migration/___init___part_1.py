from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if '__init__' == '__init__' else _il.import_module('.__init__', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EntityIdPresence:
    """Membership adapter over ``ent_reg`` without mapping calls on ``ent_reg.entities``."""

    def __init__(self, ent_reg: Any) -> None:
        self._ent_reg = ent_reg

    def __contains__(self, entity_id: object) -> bool:
        return isinstance(entity_id, str) and get_entity_entry(self._ent_reg, entity_id) is not None
_MIGRATE_EXPORTS = frozenset({
    "SUPPORTED_SOURCES",
    "TARGET_DOMAIN",
    "ConfigEntrySnapshot",
    "DeviceSnapshot",
    "EntitySnapshot",
    "MigrationError",
    "MigrationIntegrityError",
    "MigrationStalePlanError",
    "SnapshotBuckets",
    "_collect_affected_snapshots",
    "assemble_migration_plan",
    "assert_plan_entries_current",
    "build_apply_result",
    "build_backup_payload",
    "build_dry_run_result",
    "build_restore_result",
    "build_snapshot_identities",
    "classify_match_action",
    "classify_matches",
    "delete_backup_file",
    "export_backup_file",
    "import_backup_file",
    "is_parked_backup_entity_id",
    "list_backup_files",
    "load_backup_file",
    "locate_match",
    "next_parked_entity_id",
    "occupied_conflict",
    "restore_order",
    "save_backup_file",
    "validate_match_record",
    "validate_plan_sources",
})
def _mc() -> Any:
    ensure_core_importable()
    from unihome.cli import migrate_cmd

    return migrate_cmd
def _m(name: str) -> Any:
    g = globals()
    if name in g:
        return g[name]
    return __getattr__(name)
def __getattr__(name: str) -> Any:
    if name in _MIGRATE_EXPORTS:
        val = getattr(_mc(), name)
        globals()[name] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
_LOG = logging.getLogger(__name__)
