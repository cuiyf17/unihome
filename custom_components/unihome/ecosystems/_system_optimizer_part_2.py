from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'system_optimizer' == '__init__' else _il.import_module('.system_optimizer', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _stub_manifest(domain: str) -> str:
    label = _STUB_LABELS.get(domain, domain)
    payload = {
        "domain": domain,
        "name": f"{label} (Disabled Override)",
        "codeowners": ["@elvin-li"],
        "config_flow": True,
        "dependencies": [],
        "iot_class": "local_push",
        "requirements": [],
        "version": "1.0.0",
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
def _stub_init_py(domain: str) -> str:
    return (
        f'"""Zero-dependency override stub for ``{domain}`` installed by UniHome System Optimizer."""\n'
        "from __future__ import annotations\n\n"
        "from typing import Any\n\n"
        "async def async_setup(hass: Any, config: dict[str, Any]) -> bool:\n"
        "    del hass, config\n"
        "    return True\n\n"
        "async def async_setup_entry(hass: Any, entry: Any) -> bool:\n"
        "    del hass, entry\n"
        "    return True\n\n"
        "async def async_unload_entry(hass: Any, entry: Any) -> bool:\n"
        "    del hass, entry\n"
        "    return True\n"
    )
def _stub_config_flow_py(domain: str) -> str:
    cls_name = "".join(part.capitalize() for part in domain.split("_")) + "DisabledConfigFlow"
    return (
        f'"""Config flow stub that aborts ``{domain}`` discovery so heavy deps stay unloaded."""\n'
        "from __future__ import annotations\n\n"
        "from typing import Any\n\n"
        "from homeassistant import config_entries\n\n"
        f"class {cls_name}(config_entries.ConfigFlow, domain={domain!r}):\n"
        "    VERSION = 1\n\n"
        "    async def _abort(self, _info: Any = None) -> Any:\n"
        '        return self.async_abort(reason="disabled_by_unihome")\n\n'
        "    async_step_user = _abort\n"
        "    async_step_zeroconf = _abort\n"
        "    async_step_dhcp = _abort\n"
        "    async_step_mqtt = _abort\n"
        "    async_step_hassio = _abort\n"
        "    async_step_homekit = _abort\n"
        "    async_step_reauth = _abort\n"
        "    async_step_reconfigure = _abort\n"
        "    async_step_discovery_confirm = _abort\n"
    )
def _install_override_stub(config_dir: Path | None, domain: str) -> str:
    if config_dir is None or domain not in _STUB_DOMAINS:
        return "invalid"
    cc_dir = config_dir / "custom_components"
    target = cc_dir / domain
    if target.exists():
        if not target.is_dir() or not _is_managed_stub(cc_dir, domain):
            return "conflict_custom"
    target.mkdir(parents=True, exist_ok=True)
    (target / "manifest.json").write_text(_stub_manifest(domain), encoding="utf-8")
    (target / "__init__.py").write_text(_stub_init_py(domain), encoding="utf-8")
    (target / "config_flow.py").write_text(_stub_config_flow_py(domain), encoding="utf-8")
    (target / _STUB_MARKER).write_text("unihome-managed-stub\n", encoding="utf-8")
    return "installed"
def _remove_override_stub(config_dir: Path | None, domain: str) -> str:
    if config_dir is None or domain not in _STUB_DOMAINS:
        return "skipped"
    cc_dir = config_dir / "custom_components"
    target = cc_dir / domain
    if not target.is_dir() or not _is_managed_stub(cc_dir, domain):
        return "skipped"
    shutil.rmtree(target)
    return "removed"
def _archive_custom_components_sync(
    config_dir: Path | None,
    domains: Iterable[str],
    protected_domains: set[str],
) -> list[dict[str, str]]:
    if config_dir is None or not config_dir.is_dir():
        return []
    cc_dir = config_dir / "custom_components"
    if not cc_dir.is_dir():
        return []
    try:
        cc_resolved = cc_dir.resolve()
    except OSError:
        return []
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    archive_root = config_dir / ".unihome_backups" / "archived_custom_components" / stamp
    results: list[dict[str, str]] = []
    for raw_dom in domains:
        dom = str(raw_dom or "").strip()
        if not _SAFE_DOMAIN_RE.fullmatch(dom) or dom == DOMAIN or dom in protected_domains:
            results.append({"domain": dom, "status": "refused"})
            continue
        src = cc_dir / dom
        if not src.is_dir() or src.is_symlink():
            results.append({"domain": dom, "status": "not_found"})
            continue
        try:
            src_resolved = src.resolve()
            src_resolved.relative_to(cc_resolved)
        except (OSError, ValueError):
            results.append({"domain": dom, "status": "refused"})
            continue
        archive_root.mkdir(parents=True, exist_ok=True)
        dst = archive_root / dom
        if dst.exists():
            dst = archive_root / f"{dom}_{int(os.getpid())}"
        shutil.move(str(src), str(dst))
        results.append({"domain": dom, "status": "archived", "archive_path": str(dst)})
    return results
def _dir_size_kb(path: Path) -> float:
    total = 0
    with contextlib.suppress(OSError):
        for p in path.rglob("*"):
            if p.is_file() and not p.is_symlink():
                total += p.stat().st_size
    return round(total / 1024.0, 1)
def _scan_override_stubs_and_unused_cc(
    config_dir: Path | None,
    active_domains: set[str],
    yaml_domains: set[str],
    hacsfiles_count: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cc_dir = (config_dir / "custom_components") if config_dir is not None else None
    stubs: list[dict[str, Any]] = []
    for dom in sorted(_STUB_DOMAINS):
        exists = bool(cc_dir is not None and (cc_dir / dom).exists())
        managed = bool(cc_dir is not None and _is_managed_stub(cc_dir, dom))
        stubs.append({
            "domain": dom,
            "installed": exists and managed,
            "managed_by_unihome": managed,
            "conflict_custom": exists and not managed,
        })

    unused: list[dict[str, Any]] = []
    if cc_dir is not None and cc_dir.is_dir():
        with contextlib.suppress(OSError):
            for child in sorted(cc_dir.iterdir()):
                if not child.is_dir() or child.is_symlink():
                    continue
                dom = child.name
                if not _SAFE_DOMAIN_RE.fullmatch(dom) or dom == DOMAIN:
                    continue
                if _is_managed_stub(cc_dir, dom):
                    continue
                if dom in active_domains or dom in yaml_domains:
                    continue
                if dom in ("hacs", "marketplace") and hacsfiles_count > 0:
                    continue
                name = dom
                version = ""
                mf = child / "manifest.json"
                if mf.is_file():
                    with contextlib.suppress(OSError, ValueError, TypeError):
                        parsed = json.loads(mf.read_text(encoding="utf-8"))
                        if isinstance(parsed, Mapping):
                            name = str(parsed.get("name") or dom)
                            version = str(parsed.get("version") or "")
                unused.append({
                    "domain": dom,
                    "name": name,
                    "version": version,
                    "size_kb": _dir_size_kb(child),
                })
    return stubs, unused
def _read_rust_io_hub_stats(rt: Any) -> dict[str, Any]:
    bo_count = len(getattr(rt, "bridge_only", ()) or ()) if rt is not None else 0
    stats: dict[str, Any] = {
        "active": False,
        "esphome_conns": 0,
        "hci_taps": 0,
        "mqtt_conns": 0,
        "tcp_conns": 0,
        "udp_conns": 0,
        "ws_conns": 0,
        "ble_rx_total": 0,
        "ble_dropped_filter": 0,
        "ble_dropped_dedup": 0,
        "ble_emitted": 0,
        "state_dropped_dedup": 0,
        "pings_replied": 0,
        "bridge_only_count": bo_count,
    }
    mod = sys.modules.get("unihome.net.io_hub")
    hub = getattr(mod, "_singleton", None) if mod is not None else None
    if hub is None or getattr(hub, "_closed", True):
        return stats
    metrics_fn = getattr(hub, "metrics", None)
    if not callable(metrics_fn):
        return stats
    with contextlib.suppress(Exception):
        m = metrics_fn()
        if isinstance(m, Mapping):
            stats["active"] = True
            for key in (
                "esphome_conns",
                "hci_taps",
                "mqtt_conns",
                "tcp_conns",
                "udp_conns",
                "ws_conns",
                "ble_rx_total",
                "ble_dropped_filter",
                "ble_dropped_dedup",
                "ble_emitted",
                "state_dropped_dedup",
                "pings_replied",
            ):
                stats[key] = int(m.get(key, 0) or 0)
    return stats
def _find_entry(hass: Any, entry_id: str) -> Any | None:
    cfg_entries = getattr(hass, "config_entries", None)
    if cfg_entries is None:
        return None
    getter = getattr(cfg_entries, "async_get_entry", None)
    if callable(getter):
        found = getter(entry_id)
        if found is not None:
            return found
    for entry in _entry_list(hass):
        if str(getattr(entry, "entry_id", "") or "") == entry_id:
            return entry
    return None
def _is_entry_ignored(entry: Any) -> bool:
    src = str(getattr(entry, "source", "") or "").lower()
    if src == "ignore":
        return True
    state = getattr(entry, "state", None)
    state_val = str(getattr(state, "value", state or "")).lower()
    return state_val == "ignore"
def _is_orphaned_deleted_entity(item: Any, all_entry_ids: set[str]) -> bool:
    if getattr(item, "orphaned_timestamp", None) is not None:
        return True
    ceid = getattr(item, "config_entry_id", None)
    return bool(ceid) and str(ceid) not in all_entry_ids
def _is_orphaned_deleted_device(item: Any, all_entry_ids: set[str]) -> bool:
    if getattr(item, "orphaned_timestamp", None) is not None:
        return True
    if hasattr(item, "config_entry_id"):
        ceid = getattr(item, "config_entry_id", None)
        if ceid is not None:
            return str(ceid) != "" and str(ceid) not in all_entry_ids
        return False
    cids = {str(c) for c in (getattr(item, "config_entries", ()) or ()) if c}
    if not cids:
        return False
    return not bool(cids & all_entry_ids)
