"""Lazy-loaded System Optimizer & HAOS/Container memory/registry diagnostics.

This module is imported on demand only when the user opens the System Optimizer
tab, invokes its WebSocket commands, or calls ``unihome.optimize_memory``.
It has zero startup import cost.
"""
from __future__ import annotations

import contextlib
import ctypes
import json
import os
import re
import resource
import subprocess
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .._util import (
    ha_config_dir,
    iter_device_entries,
    iter_entity_entries,
    maybe_await,
    run_blocking,
)
from ..const import DEFAULT_OPTIONS, DOMAIN

_HEAVY_STACK_MODULES: tuple[str, ...] = (
    "habluetooth",
    "dbus_fast",
    "aioesphomeapi",
    "bleak",
    "PIL",
    "numpy",
    "mcp",
    "paho",
    "pyatv",
    "micro_vad_cpp",
    "serialx",
)

_REDUNDANT_WITH_UNIHOME: frozenset[str] = frozenset({
    "bluetooth",
    "upnp",
    "home_connect",
    "aqara_gateway",
    "xiaomi_home",
    "xiaomi_miot",
    "xiaomi_miio",
    "xiaomi_ble",
    "xiaomi_gateway3",
    "matter",
    "homekit",
    "homekit_controller",
})

_IDLE_CANDIDATES: frozenset[str] = frozenset({
    "marketplace",
    "hacs",
    "mcp_server",
    "plex",
    "mqtt",
    "edge_tts",
    "hasslife",
    "shopping_list",
    "radio_browser",
    "google_translate",
    "thread",
})

_PROTECTED_DOMAINS: frozenset[str] = frozenset({
    "apple_tv",
    "music_assistant",
    "cast",
    "assist_pipeline",
    "ollama",
    "mobile_app",
    "google_assistant",
    "met",
    "recorder",
    DOMAIN,
})

_DEFAULT_CONFIG_SUBCOMPONENTS: tuple[str, ...] = (
    "assist_pipeline",
    "automation",
    "backup",
    "config",
    "counter",
    "energy",
    "frontend",
    "hardware",
    "history",
    "homeassistant_alerts",
    "http",
    "input_boolean",
    "input_button",
    "input_datetime",
    "input_number",
    "input_select",
    "input_text",
    "logbook",
    "mobile_app",
    "my",
    "network",
    "person",
    "recorder",
    "scene",
    "schedule",
    "script",
    "sun",
    "system_health",
    "timer",
    "zone",
)

_MAX_SCAN_FILE_BYTES = 4 * 1024 * 1024
_SUBPROCESS_TIMEOUT_S = 2.0


def _detect_runtime_kind() -> str:
    """Detect whether HA runs under HAOS, a generic container, or native OS."""
    if os.environ.get("SUPERVISOR_TOKEN") or os.path.exists("/run/supervisor"):
        return "haos"
    if os.path.exists("/etc/os-release"):
        with contextlib.suppress(OSError):
            txt = Path("/etc/os-release").read_text(encoding="utf-8", errors="ignore").lower()
            if "home assistant os" in txt or "hassos" in txt:
                return "haos"
    if os.path.exists("/.dockerenv"):
        return "container"
    if os.path.exists("/proc/1/cgroup"):
        with contextlib.suppress(OSError):
            cg = Path("/proc/1/cgroup").read_text(encoding="utf-8", errors="ignore").lower()
            if any(tok in cg for tok in ("docker", "containerd", "kubepods", "lxc", "podman")):
                return "container"
    return "native"


def _detect_c_allocator() -> str:
    """Inspect the active process C allocator without mutating allocator state."""
    proc = None
    with contextlib.suppress(Exception):
        proc = ctypes.CDLL(None)
    if proc is not None:
        if getattr(proc, "mallctl", None) is not None:
            return "jemalloc"
        if getattr(proc, "malloc_trim", None) is not None:
            return "glibc"
    if sys.platform.startswith("linux"):
        with contextlib.suppress(Exception):
            libc = ctypes.CDLL("libc.so.6")
            if getattr(libc, "malloc_trim", None) is not None:
                return "glibc"
        if os.path.exists("/etc/alpine-release") or any(Path("/lib").glob("ld-musl-*")):
            return "musl"
        return "unknown"
    if sys.platform == "darwin":
        return "darwin"
    return "unknown"


def _parse_kb_line(line: str) -> float | None:
    parts = line.split()
    if len(parts) < 2:
        return None
    try:
        return float(parts[1])
    except ValueError:
        return None


def read_process_memory_info() -> dict[str, Any]:
    """Read process RSS, swap, threads, allocator info, and heavy loaded modules."""
    runtime_kind = _detect_runtime_kind()
    python_alloc = os.environ.get("PYTHONMALLOC") or "pymalloc"
    c_allocator = _detect_c_allocator()
    heavy_modules = [mod for mod in _HEAVY_STACK_MODULES if mod in sys.modules]

    rss_mb: float | None = None
    rss_anon_mb: float | None = None
    swap_mb: float | None = None
    threads: int | None = None
    mem_total_mb: float | None = None
    mem_available_mb: float | None = None

    if sys.platform.startswith("linux"):
        with contextlib.suppress(OSError):
            status = Path("/proc/self/status").read_text(encoding="utf-8", errors="ignore")
            for line in status.splitlines():
                if line.startswith("VmRSS:"):
                    kb = _parse_kb_line(line)
                    if kb is not None:
                        rss_mb = round(kb / 1024.0, 1)
                elif line.startswith("RssAnon:"):
                    kb = _parse_kb_line(line)
                    if kb is not None:
                        rss_anon_mb = round(kb / 1024.0, 1)
                elif line.startswith("VmSwap:"):
                    kb = _parse_kb_line(line)
                    if kb is not None:
                        swap_mb = round(kb / 1024.0, 1)
                elif line.startswith("Threads:"):
                    val = _parse_kb_line(line)
                    if val is not None:
                        threads = int(val)
        with contextlib.suppress(OSError):
            meminfo = Path("/proc/meminfo").read_text(encoding="utf-8", errors="ignore")
            for line in meminfo.splitlines():
                if line.startswith("MemTotal:"):
                    kb = _parse_kb_line(line)
                    if kb is not None:
                        mem_total_mb = round(kb / 1024.0, 1)
                elif line.startswith("MemAvailable:"):
                    kb = _parse_kb_line(line)
                    if kb is not None:
                        mem_available_mb = round(kb / 1024.0, 1)
    elif sys.platform == "darwin":
        with contextlib.suppress(Exception):
            proc = subprocess.run(
                ["ps", "-o", "rss=,thcount=", "-p", str(os.getpid())],
                capture_output=True,
                text=True,
                timeout=_SUBPROCESS_TIMEOUT_S,
                check=False,
            )
            if proc.returncode == 0:
                cols = proc.stdout.strip().split()
                if len(cols) >= 1:
                    rss_mb = round(float(cols[0]) / 1024.0, 1)
                if len(cols) >= 2:
                    threads = int(cols[1])

    if rss_mb is None:
        with contextlib.suppress(Exception):
            ru = resource.getrusage(resource.RUSAGE_SELF)
            divisor = 1024.0 * 1024.0 if sys.platform == "darwin" else 1024.0
            rss_mb = round(float(ru.ru_maxrss) / divisor, 1)

    return {
        "runtime_kind": runtime_kind,
        "platform": sys.platform,
        "pid": os.getpid(),
        "rss_mb": rss_mb,
        "rss_anon_mb": rss_anon_mb,
        "swap_mb": swap_mb,
        "threads": threads,
        "mem_total_mb": mem_total_mb,
        "mem_available_mb": mem_available_mb,
        "python_alloc": python_alloc,
        "c_allocator": c_allocator,
        "heavy_modules": heavy_modules,
    }


def _safe_read_text(path: Path, root_resolved: Path) -> str:
    try:
        if path.is_symlink():
            return ""
        resolved = path.resolve()
        if not resolved.is_relative_to(root_resolved):
            return ""
        st = resolved.stat()
        if not path.is_file() or st.st_size > _MAX_SCAN_FILE_BYTES:
            return ""
        return resolved.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def _safe_file_mb(path: Path) -> float | None:
    try:
        if path.is_file():
            return round(path.stat().st_size / (1024.0 * 1024.0), 2)
    except OSError:
        pass
    return None


def _collect_disk_and_mem_telemetry(
    config_dir: Path | None,
    candidate_domains: tuple[str, ...],
    candidate_entity_ids: dict[str, tuple[str, ...]],
) -> dict[str, Any]:
    """Run blocking disk, YAML/Lovelace reference, and memory reads off the event loop."""
    mem = read_process_memory_info()
    out: dict[str, Any] = {
        "memory": mem,
        "entity_registry_mb": None,
        "recorder_db_mb": None,
        "hacsfiles_count": 0,
        "hacsfiles_urls": [],
        "assist_engines": [],
        "has_default_config": False,
        "has_recorder_config": False,
        "config_yaml_domains": [],
        "domain_refs": {},
        "entry_entity_refs": {},
    }
    if config_dir is None or not config_dir.is_dir():
        return out

    try:
        root_resolved = config_dir.resolve()
    except OSError:
        return out

    storage_dir = config_dir / ".storage"
    out["entity_registry_mb"] = _safe_file_mb(storage_dir / "core.entity_registry")

    db_path = config_dir / "home-assistant_v2.db"
    db_mb = _safe_file_mb(db_path)
    if db_mb is not None:
        wal_mb = _safe_file_mb(config_dir / "home-assistant_v2.db-wal") or 0.0
        out["recorder_db_mb"] = round(db_mb + wal_mb, 2)

    # Scan .storage/lovelace_resources for /hacsfiles/
    lr_text = _safe_read_text(storage_dir / "lovelace_resources", root_resolved)
    hacsfiles_urls: list[str] = []
    if lr_text:
        with contextlib.suppress(ValueError, TypeError):
            parsed = json.loads(lr_text)
            items = ((parsed.get("data") or {}).get("items") or []) if isinstance(parsed, dict) else []
            for item in items:
                if isinstance(item, Mapping):
                    url = str(item.get("url") or "")
                    if "/hacsfiles/" in url.lower():
                        hacsfiles_urls.append(url)
    out["hacsfiles_count"] = len(hacsfiles_urls)
    out["hacsfiles_urls"] = hacsfiles_urls[:10]

    # Scan .storage/assist_pipeline.pipelines for active engines
    assist_text = _safe_read_text(storage_dir / "assist_pipeline.pipelines", root_resolved)
    assist_engines: list[str] = []
    if assist_text:
        with contextlib.suppress(ValueError, TypeError):
            parsed = json.loads(assist_text)
            items = ((parsed.get("data") or {}).get("items") or []) if isinstance(parsed, dict) else []
            for item in items:
                if isinstance(item, Mapping):
                    for key in ("conversation_engine", "stt_engine", "tts_engine"):
                        val = str(item.get(key) or "").strip()
                        if val:
                            assist_engines.append(val)
    out["assist_engines"] = sorted(set(assist_engines))
    assist_joined = "\n".join(out["assist_engines"]).lower()

    # Read configuration.yaml + packages/*.yaml + automations/scripts/scenes + lovelace*
    yaml_files: list[Path] = []
    for name in ("configuration.yaml", "automations.yaml", "scripts.yaml", "scenes.yaml"):
        p = config_dir / name
        if p.is_file():
            yaml_files.append(p)
    pkg_dir = config_dir / "packages"
    if pkg_dir.is_dir() and not pkg_dir.is_symlink():
        with contextlib.suppress(OSError):
            for p in sorted(pkg_dir.rglob("*.yaml"))[:50]:
                yaml_files.append(p)
    if storage_dir.is_dir() and not storage_dir.is_symlink():
        with contextlib.suppress(OSError):
            for p in sorted(storage_dir.glob("lovelace*"))[:25]:
                yaml_files.append(p)

    texts: list[str] = []
    cfg_yaml_text = ""
    for p in yaml_files:
        txt = _safe_read_text(p, root_resolved)
        if txt:
            texts.append(txt)
            if p.name == "configuration.yaml":
                cfg_yaml_text = txt

    if cfg_yaml_text:
        out["has_default_config"] = bool(re.search(r"^\s*default_config\s*:", cfg_yaml_text, re.M))
        out["has_recorder_config"] = bool(re.search(r"^\s*recorder\s*:", cfg_yaml_text, re.M))
        top_keys = re.findall(r"^([a-z][a-z0-9_]*)\s*:", cfg_yaml_text, re.M)
        out["config_yaml_domains"] = sorted(set(top_keys))

    corpus = "\n".join(texts)
    corpus_low = corpus.lower()

    domain_refs: dict[str, int] = {}
    for dom in candidate_domains:
        dom_low = dom.lower()
        refs = 0
        if dom_low in assist_joined:
            refs += 1
        if corpus_low:
            rx = re.compile(
                rf"(?:^|\W)(?:{re.escape(dom_low)}\.|platform:\s*{re.escape(dom_low)}\b|^{re.escape(dom_low)}\s*:)",
                re.M,
            )
            refs += len(rx.findall(corpus_low))
        domain_refs[dom] = refs
    out["domain_refs"] = domain_refs

    entry_entity_refs: dict[str, int] = {}
    if corpus_low:
        for eid_key, eids in candidate_entity_ids.items():
            cnt = 0
            for ent_id in eids:
                if ent_id and ent_id.lower() in corpus_low:
                    cnt += 1
            entry_entity_refs[eid_key] = cnt
    out["entry_entity_refs"] = entry_entity_refs
    return out


def _build_guides(
    *,
    mem: Mapping[str, Any],
    disk: Mapping[str, Any],
    active_domains: set[str],
    esphome_mdns_warning: bool,
) -> list[dict[str, Any]]:
    """Build copyable, environment-tailored optimization snippets."""
    runtime_kind = str(mem.get("runtime_kind") or "native")
    python_alloc = str(mem.get("python_alloc") or "pymalloc")
    c_alloc = str(mem.get("c_allocator") or "unknown")
    platform = str(mem.get("platform") or sys.platform)

    kept_defaults = [c for c in _DEFAULT_CONFIG_SUBCOMPONENTS if c in active_domains or c in (
        "automation", "config", "frontend", "history", "http", "logbook", "person",
        "recorder", "scene", "script", "sun", "system_health", "zone",
    )]
    slim_lines = ["homeassistant:", "  # Replaced default_config: to skip unused Bluetooth/UPnP/Cloud stacks"]
    for comp in kept_defaults:
        slim_lines.append(f"{comp}:")
    slim_yaml = "\n".join(slim_lines)

    recorder_yaml = (
        "recorder:\n"
        "  commit_interval: 30\n"
        "  purge_keep_days: 7\n"
        "  auto_purge: true\n"
        "  exclude:\n"
        "    domains:\n"
        "      - camera\n"
        "      - media_player\n"
        "    entity_globs:\n"
        "      - sensor.*_uptime\n"
        "      - sensor.*_signal_strength"
    )

    guides: list[dict[str, Any]] = [
        {
            "id": "slim_default_config",
            "title": "Slim configuration.yaml (Replace default_config)",
            "title_zh": "精简 configuration.yaml（替换 default_config）",
            "description": (
                "Replaces default_config: while keeping your active core integrations "
                "(avoids loading unused bluetooth/upnp/cloud stacks)."
            ),
            "description_zh": (
                "用显式核心模块替换 default_config:，保留当前已用集成并跳过未用的蓝牙/UPnP/云服务模块。"
            ),
            "applicable": runtime_kind in ("haos", "container") or bool(disk.get("has_default_config")),
            "snippet": slim_yaml,
        },
        {
            "id": "recorder_wear_guard",
            "title": "Recorder SD / eMMC Wear Guard",
            "title_zh": "Recorder 数据库与存储保护",
            "description": (
                "Reduces SQLite write amplification and keeps DB growth bounded."
                + (f" Current DB: {disk['recorder_db_mb']} MB." if disk.get("recorder_db_mb") is not None else "")
            ),
            "description_zh": (
                "延长提交间隔并排除高频状态实体，降低 SD/eMMC 写入损耗。"
                + (f" 当前数据库体积：{disk['recorder_db_mb']} MB。" if disk.get("recorder_db_mb") is not None else "")
            ),
            "applicable": True,
            "snippet": recorder_yaml,
        },
    ]

    if esphome_mdns_warning:
        guides.append({
            "id": "esphome_mdns_disable",
            "title": "Disable Built-in ESPHome mDNS Discovery",
            "title_zh": "关闭内置 ESPHome mDNS 发现（释放 aioesphomeapi）",
            "description": (
                "Ignored ESPHome entries still keep aioesphomeapi loaded when mDNS discovery is active. "
                "Add this to configuration.yaml if UniHome handles your ESPHome proxies."
            ),
            "description_zh": (
                "即使已忽略 ESPHome 发现条目，内置 mDNS 仍会加载 aioesphomeapi。"
                "若已改用 UniHome 管理 ESPHome 网关，建议在 configuration.yaml 中关闭 mDNS 发现。"
            ),
            "applicable": True,
            "snippet": "esphome:\n  mdns:\n    disabled: true",
        })

    if runtime_kind == "native" and python_alloc == "pymalloc":
        if platform == "darwin":
            native_snip = (
                "<!-- ~/Library/LaunchAgents/org.homeassistant.plist -->\n"
                "<key>EnvironmentVariables</key>\n"
                "<dict>\n"
                "  <key>PYTHONMALLOC</key>\n"
                "  <string>malloc</string>\n"
                "</dict>"
            )
        else:
            native_snip = (
                "# /etc/systemd/system/home-assistant.service.d/override.conf\n"
                "[Service]\n"
                "Environment=PYTHONMALLOC=malloc"
            )
        guides.append({
            "id": "native_pythonmalloc",
            "title": f"Native PYTHONMALLOC=malloc (currently {python_alloc} / {c_alloc})",
            "title_zh": f"原生部署建议 PYTHONMALLOC=malloc（当前 {python_alloc} / {c_alloc}）",
            "description": (
                "Routing Python small allocations directly to the OS allocator improves RSS return "
                "after cache trims on native macOS/Linux installs."
            ),
            "description_zh": (
                "将 Python 小块内存直通系统分配器，可在释放缓存后更快将空闲页归还操作系统。"
            ),
            "applicable": True,
            "snippet": native_snip,
        })

    return guides


def _entry_list(hass: Any) -> list[Any]:
    cfg_entries = getattr(hass, "config_entries", None)
    if cfg_entries is None:
        return []
    fn = getattr(cfg_entries, "async_entries", None)
    if callable(fn):
        return list(fn())
    return []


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
    return ceid not in all_entry_ids


def _is_orphaned_deleted_device(item: Any, all_entry_ids: set[str]) -> bool:
    if getattr(item, "orphaned_timestamp", None) is not None:
        return True
    cids = set(getattr(item, "config_entries", ()) or ())
    return not bool(cids & all_entry_ids)


async def async_scan_ha_system(hass: Any, rt: Any) -> dict[str, Any]:
    """Scan Home Assistant memory, registries, integrations, and config bloat."""
    entries = _entry_list(hass)
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)

    all_entry_ids: set[str] = {
        str(getattr(e, "entry_id", "") or "")
        for e in entries
        if getattr(e, "entry_id", None)
    }

    entry_active_entities: dict[str, int] = {}
    entry_total_entities: dict[str, int] = {}
    entry_entity_ids: dict[str, list[str]] = {}
    for ent in iter_entity_entries(ent_reg):
        ceid = str(getattr(ent, "config_entry_id", "") or "")
        if not ceid:
            continue
        entry_total_entities[ceid] = entry_total_entities.get(ceid, 0) + 1
        if getattr(ent, "disabled_by", None) is None:
            entry_active_entities[ceid] = entry_active_entities.get(ceid, 0) + 1
        eid = str(getattr(ent, "entity_id", "") or "")
        if eid:
            entry_entity_ids.setdefault(ceid, []).append(eid)

    entry_devices: dict[str, int] = {}
    for dev in iter_device_entries(dev_reg):
        for ceid in getattr(dev, "config_entries", ()) or ():
            ceid_s = str(ceid or "")
            if ceid_s:
                entry_devices[ceid_s] = entry_devices.get(ceid_s, 0) + 1

    deleted_entities = getattr(ent_reg, "deleted_entities", None) or {}
    deleted_entities_total = len(deleted_entities)
    del_ent_iter: Iterable[Any] = (
        deleted_entities.values() if isinstance(deleted_entities, Mapping) else deleted_entities
    )
    deleted_entities_orphan = sum(
        1 for item in del_ent_iter if _is_orphaned_deleted_entity(item, all_entry_ids)
    )

    deleted_devices = (
        getattr(dev_reg, "_deleted_devices", None)
        or getattr(dev_reg, "deleted_devices", None)
        or {}
    )
    deleted_devices_total = len(deleted_devices)
    del_dev_iter: Iterable[Any] = (
        deleted_devices.values() if isinstance(deleted_devices, Mapping) else deleted_devices
    )
    deleted_devices_orphan = sum(
        1 for item in del_dev_iter if _is_orphaned_deleted_device(item, all_entry_ids)
    )

    candidate_domains = tuple(sorted({
        *(str(getattr(e, "domain", "") or "") for e in entries if getattr(e, "domain", None)),
        *_REDUNDANT_WITH_UNIHOME,
        *_IDLE_CANDIDATES,
    }))
    candidate_entity_ids: dict[str, tuple[str, ...]] = {
        eid: tuple(entry_entity_ids.get(eid, ()))
        for eid in all_entry_ids
    }

    config_dir = ha_config_dir(hass)
    disk = await run_blocking(
        hass,
        _collect_disk_and_mem_telemetry,
        config_dir,
        candidate_domains,
        candidate_entity_ids,
    )
    mem = disk["memory"]
    hacsfiles_count = int(disk.get("hacsfiles_count") or 0)
    domain_refs: dict[str, int] = disk.get("domain_refs") or {}
    entry_entity_refs: dict[str, int] = disk.get("entry_entity_refs") or {}
    assist_joined = "\n".join(disk.get("assist_engines") or ()).lower()

    redundant_entries: list[dict[str, Any]] = []
    idle_entries: list[dict[str, Any]] = []
    protected_entries: list[dict[str, Any]] = []
    disabled_entries: list[dict[str, Any]] = []
    ignored_esphome_count = 0
    active_domains: set[str] = set(disk.get("config_yaml_domains") or ())

    for entry in entries:
        entry_id = str(getattr(entry, "entry_id", "") or "")
        domain = str(getattr(entry, "domain", "") or "")
        title = str(getattr(entry, "title", "") or domain)
        disabled_by = getattr(entry, "disabled_by", None)
        ignored = _is_entry_ignored(entry)
        entity_count = entry_active_entities.get(entry_id, 0)
        total_entity_count = entry_total_entities.get(entry_id, 0)
        device_count = entry_devices.get(entry_id, 0)

        if domain == "esphome" and (ignored or disabled_by is not None):
            ignored_esphome_count += 1

        if ignored:
            continue

        if disabled_by is not None:
            dis_str = str(getattr(disabled_by, "value", disabled_by)).lower()
            if domain != DOMAIN and dis_str == "user":
                disabled_entries.append({
                    "entry_id": entry_id,
                    "domain": domain,
                    "title": title,
                    "disabled_by": dis_str,
                    "entity_count": total_entity_count,
                })
            continue

        active_domains.add(domain)
        refs = int(domain_refs.get(domain, 0)) + int(entry_entity_refs.get(entry_id, 0))
        in_assist = bool(domain and domain.lower() in assist_joined)
        has_refs = refs > 0 or in_assist

        if domain in _PROTECTED_DOMAINS:
            reason = (
                "UniHome core integration"
                if domain == DOMAIN
                else ("Used by active Assist pipeline" if in_assist else "Protected core / media / voice integration")
            )
            protected_entries.append({
                "entry_id": entry_id,
                "domain": domain,
                "title": title,
                "entity_count": entity_count,
                "has_refs": has_refs,
                "reason": reason,
            })
            continue

        if domain in _REDUNDANT_WITH_UNIHOME:
            safe = entity_count == 0 and not has_refs
            reason = (
                "Superseded by UniHome (0 active entities, 0 YAML/Lovelace refs)"
                if safe
                else "Has active entities or YAML/Lovelace refs — migrate or clean up first"
            )
            redundant_entries.append({
                "entry_id": entry_id,
                "domain": domain,
                "title": title,
                "entity_count": entity_count,
                "device_count": device_count,
                "has_refs": has_refs,
                "safe": safe,
                "reason": reason,
            })
            continue

        if domain in _IDLE_CANDIDATES:
            used_by_hacs = domain in ("hacs", "marketplace") and hacsfiles_count > 0
            if used_by_hacs or has_refs or entity_count > 0:
                if used_by_hacs:
                    reason = f"Referenced by {hacsfiles_count} Lovelace /hacsfiles/ resource(s)"
                elif in_assist:
                    reason = "Used in active Assist pipeline"
                elif has_refs:
                    reason = "Referenced in YAML / Lovelace config"
                else:
                    reason = f"Has {entity_count} active entity/entities"
                protected_entries.append({
                    "entry_id": entry_id,
                    "domain": domain,
                    "title": title,
                    "entity_count": entity_count,
                    "has_refs": has_refs or used_by_hacs,
                    "reason": reason,
                })
            else:
                idle_entries.append({
                    "entry_id": entry_id,
                    "domain": domain,
                    "title": title,
                    "entity_count": entity_count,
                    "has_refs": False,
                    "safe": True,
                    "reason": "0 active entities, 0 YAML/Lovelace/Assist refs",
                })
            continue

        if entity_count > 0 or has_refs:
            protected_entries.append({
                "entry_id": entry_id,
                "domain": domain,
                "title": title,
                "entity_count": entity_count,
                "has_refs": has_refs,
                "reason": f"{entity_count} active entity/entities" if entity_count > 0 else "Referenced in YAML/Lovelace",
            })

    esphome_mdns_warning = bool(ignored_esphome_count > 0 and "aioesphomeapi" in sys.modules)
    guides = _build_guides(
        mem=mem,
        disk=disk,
        active_domains=active_domains,
        esphome_mdns_warning=esphome_mdns_warning,
    )

    opt_fn = getattr(rt, "option", None)
    raw_cfg = opt_fn("system_optimizer") if callable(opt_fn) else None
    default_cfg = DEFAULT_OPTIONS["system_optimizer"]
    cfg = dict(default_cfg)
    if isinstance(raw_cfg, Mapping):
        cfg["auto_trim_enabled"] = bool(raw_cfg.get("auto_trim_enabled", cfg["auto_trim_enabled"]))
        with contextlib.suppress(TypeError, ValueError):
            cfg["trim_interval_hours"] = max(1, min(168, int(raw_cfg.get("trim_interval_hours", cfg["trim_interval_hours"]))))

    return {
        "memory": mem,
        "storage": {
            "entity_registry_mb": disk.get("entity_registry_mb"),
            "recorder_db_mb": disk.get("recorder_db_mb"),
            "hacsfiles_count": hacsfiles_count,
            "assist_engines": disk.get("assist_engines") or [],
            "deleted_entities_total": deleted_entities_total,
            "deleted_entities_orphan": deleted_entities_orphan,
            "deleted_devices_total": deleted_devices_total,
            "deleted_devices_orphan": deleted_devices_orphan,
        },
        "esphome_mdns_warning": esphome_mdns_warning,
        "esphome_mdns_detail": {
            "ignored_esphome_count": ignored_esphome_count,
            "aioesphomeapi_loaded": "aioesphomeapi" in sys.modules,
        },
        "redundant_entries": redundant_entries,
        "idle_entries": idle_entries,
        "protected_entries": protected_entries,
        "disabled_entries": disabled_entries,
        "guides": guides,
        "auto_trim": cfg,
    }


async def async_apply_ha_optimization(
    hass: Any,
    rt: Any,
    payload: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute requested safe memory trim, orphan registry purge, or entry toggles."""
    data = payload or {}
    out: dict[str, Any] = {"ok": True}

    if bool(data.get("trim_memory", False)):
        before = await run_blocking(hass, read_process_memory_info)
        trim_fn = getattr(rt, "async_trim_memory", None)
        if callable(trim_fn):
            allocator_info = await trim_fn()
        else:
            from ..runtime import _gc_and_trim_os_allocator, _trim_all_caches

            _trim_all_caches(getattr(getattr(rt, "stack", None), "spec_loader", None))
            allocator_info = await run_blocking(hass, _gc_and_trim_os_allocator)
        after = await run_blocking(hass, read_process_memory_info)
        before_rss = before.get("rss_mb")
        after_rss = after.get("rss_mb")
        freed_mb = (
            round(max(0.0, float(before_rss) - float(after_rss)), 2)
            if isinstance(before_rss, (int, float)) and isinstance(after_rss, (int, float))
            else 0.0
        )
        out["trim_memory"] = {
            "rss_before_mb": before_rss,
            "rss_after_mb": after_rss,
            "freed_mb": freed_mb,
            "allocator_info": allocator_info,
        }

    if bool(data.get("purge_deleted_registry", False)):
        ent_reg = er.async_get(hass)
        dev_reg = dr.async_get(hass)
        all_entry_ids: set[str] = {
            str(getattr(e, "entry_id", "") or "")
            for e in _entry_list(hass)
            if getattr(e, "entry_id", None)
        }

        purged_entities = 0
        deleted_entities = getattr(ent_reg, "deleted_entities", None)
        if isinstance(deleted_entities, dict):
            ent_keys = [
                k for k, item in list(deleted_entities.items())
                if _is_orphaned_deleted_entity(item, all_entry_ids)
            ]
            for k in ent_keys:
                if deleted_entities.pop(k, None) is not None:
                    purged_entities += 1
            if purged_entities > 0:
                sched = getattr(ent_reg, "async_schedule_save", None)
                if callable(sched):
                    sched()

        purged_devices = 0
        deleted_devices = getattr(dev_reg, "_deleted_devices", None)
        if isinstance(deleted_devices, dict):
            dev_keys = [
                k for k, item in list(deleted_devices.items())
                if _is_orphaned_deleted_device(item, all_entry_ids)
            ]
            for k in dev_keys:
                if deleted_devices.pop(k, None) is not None:
                    purged_devices += 1
            if purged_devices > 0:
                sched = getattr(dev_reg, "async_schedule_save", None)
                if callable(sched):
                    sched()

        out["purge_deleted_registry"] = {
            "purged_entities": purged_entities,
            "purged_devices": purged_devices,
        }

    disabled_ids: list[str] = []
    enabled_ids: list[str] = []
    skipped_entries: list[dict[str, str]] = []

    req_disable = [str(x).strip() for x in (data.get("disable_entry_ids") or ()) if str(x).strip()]
    req_enable = [str(x).strip() for x in (data.get("enable_entry_ids") or ()) if str(x).strip()]

    set_disabled = getattr(getattr(hass, "config_entries", None), "async_set_disabled_by", None)
    if (req_disable or req_enable) and callable(set_disabled):
        for eid in req_disable:
            entry = _find_entry(hass, eid)
            if entry is None:
                skipped_entries.append({"entry_id": eid, "reason": "not_found"})
                continue
            if getattr(entry, "domain", None) == DOMAIN:
                skipped_entries.append({"entry_id": eid, "reason": "cannot_disable_unihome"})
                continue
            await maybe_await(set_disabled(eid, ConfigEntryDisabler.USER))
            disabled_ids.append(eid)

        for eid in req_enable:
            entry = _find_entry(hass, eid)
            if entry is None:
                skipped_entries.append({"entry_id": eid, "reason": "not_found"})
                continue
            await maybe_await(set_disabled(eid, None))
            enabled_ids.append(eid)

    if req_disable or req_enable:
        out["disabled_entry_ids"] = disabled_ids
        out["enabled_entry_ids"] = enabled_ids
        out["skipped_entries"] = skipped_entries

    return out
