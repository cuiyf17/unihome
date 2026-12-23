from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'system_optimizer' == '__init__' else _il.import_module('.system_optimizer', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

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
_STUB_DOMAINS: frozenset[str] = frozenset({"esphome", "homekit_controller"})
_STUB_MARKER = ".unihome_stub"
_SAFE_DOMAIN_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_STUB_LABELS: dict[str, str] = {
    "esphome": "ESPHome",
    "homekit_controller": "HomeKit Device",
}
_SAFE_IDLE_AUTO_EXCLUDE: frozenset[str] = frozenset({"mcp_server", "hacs", "marketplace"})
_XIAOMI_MIGRATE_DOMAINS: tuple[str, ...] = (
    "xiaomi_home",
    "xiaomi_miot",
    "xiaomi_miio",
    "xiaomi_ble",
    "aqara_gateway",
    "xiaomi_gateway3",
)
_VOICE_DOMAINS: frozenset[str] = frozenset({
    "assist_pipeline",
    "conversation",
    "ollama",
    "macos_hear",
    "macos_say",
})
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
                ["ps", "-o", "rss=", "-p", str(os.getpid())],
                capture_output=True,
                text=True,
                timeout=_SUBPROCESS_TIMEOUT_S,
                check=False,
            )
            if proc.returncode == 0:
                cols = proc.stdout.strip().split()
                if cols:
                    rss_mb = round(float(cols[0]) / 1024.0, 1)
        with contextlib.suppress(Exception):
            proc_m = subprocess.run(
                ["ps", "-M", "-p", str(os.getpid())],
                capture_output=True,
                text=True,
                timeout=_SUBPROCESS_TIMEOUT_S,
                check=False,
            )
            if proc_m.returncode == 0:
                lines = [ln for ln in proc_m.stdout.splitlines() if ln.strip()]
                if len(lines) > 1:
                    threads = len(lines) - 1
        if threads is None:
            threads = threading.active_count()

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
    yaml_domains = set(disk.get("config_yaml_domains") or ())
    if not (disk.get("assist_engines") or ()) and not (yaml_domains & {"assist_pipeline", "conversation"}):
        kept_defaults = [c for c in kept_defaults if c != "assist_pipeline"]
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
            "title_zh": "停用内置 ESPHome mDNS 发现（释放 aioesphomeapi）",
            "description": (
                "Ignored ESPHome entries still load aioesphomeapi and dbus_fast when mDNS discovery is active. "
                "If UniHome manages all your ESPHome devices, install an empty custom_components/esphome override stub "
                "or disable mDNS inside each ESPHome device firmware YAML."
            ),
            "description_zh": (
                "即使已忽略 ESPHome 发现条目，内置 mDNS 仍会加载 aioesphomeapi 与 dbus_fast。"
                "若所有 ESPHome 设备已统一交由 UniHome 管理，建议放置空的 custom_components/esphome 覆盖桩，"
                "或在各 ESPHome 设备固件 YAML 中关闭 mDNS 广播。"
            ),
            "applicable": True,
            "snippet": "# Inside each ESPHome device firmware YAML (not HA configuration.yaml):\nmdns:\n  disabled: true",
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

    if active_domains & _VOICE_DOMAINS:
        guides.append({
            "id": "voice_pipeline_slim",
            "title": "Slim Assist / Voice Pipeline (~27 MB)",
            "title_zh": "精简 Assist / 语音对话管线（可再省 ~27 MB）",
            "description": (
                "assist_pipeline / conversation / hassil preload micro_vad_cpp, speex_noise_cpp, "
                "and intent catalogs (numpy is pulled separately by camera/img_util via turbojpeg). "
                "On HA 2026.12+, bootstrap.DEFAULT_INTEGRATIONS (BASE_PLATFORMS) and helpers/service.py "
                "_base_components() eagerly load assist_satellite, conversation, and ai_task, so removing "
                "configuration.yaml entries alone will not unload the ~21+ MB voice stack."
            ),
            "description_zh": (
                "assist_pipeline / conversation / hassil 会常驻加载 VAD 与意图词库（若启用摄像头，numpy 另由 camera/img_util 经 turbojpeg 引入）。"
                "注意 HA 2026.12+ 的 bootstrap.DEFAULT_INTEGRATIONS (BASE_PLATFORMS) 与 helpers/service.py 的 "
                "_base_components() 会无条件预加载语音平台，仅从 configuration.yaml 移除条目无法真正卸载这 ~21+ MB 语音栈。"
            ),
            "applicable": True,
            "snippet": "# In configuration.yaml (replace default_config: and omit assist_pipeline:/conversation:)\n# HA 2026.12+: also exclude assist_satellite, conversation, ai_task, stt, tts, wake_word\n# from BASE_PLATFORMS in homeassistant/bootstrap.py and lazy-load helpers/service.py _base_components(), then restart HA.",
        })

    if "mcp_server" in active_domains or "mcp" in sys.modules:
        guides.append({
            "id": "mcp_sidecar",
            "title": "Offload mcp_server to Lightweight Sidecar (~26 MB)",
            "title_zh": "用轻量反代替代内置 mcp_server（可再省 ~26 MB）",
            "description": (
                "HA built-in mcp_server imports the full Python mcp SDK, pydantic, and jsonschema. "
                "Moving MCP behind a tiny sidecar proxy allows disabling mcp_server in HA."
            ),
            "description_zh": (
                "内置 mcp_server 会引入完整 mcp Python SDK、pydantic 与 jsonschema（约 26-29 MB）。"
                "建议用独立轻量 MCP sidecar 代理到 HA HTTP API 后停用内置 mcp_server。"
            ),
            "applicable": True,
            "snippet": "# Route /api/mcp and /mcp_server/* to your lightweight MCP sidecar in reverse proxy,\n# then disable the built-in mcp_server integration entry and restart HA.",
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
def _is_managed_stub(cc_dir: Path, domain: str) -> bool:
    dom_dir = cc_dir / domain
    if not dom_dir.is_dir():
        return False
    if (dom_dir / _STUB_MARKER).is_file():
        return True
    mf_path = dom_dir / "manifest.json"
    if not mf_path.is_file():
        return False
    with contextlib.suppress(OSError, ValueError, TypeError):
        data = json.loads(mf_path.read_text(encoding="utf-8"))
        if isinstance(data, Mapping):
            name = str(data.get("name") or "")
            reqs = data.get("requirements")
            deps = data.get("dependencies")
            return "(Disabled Override)" in name and reqs == [] and deps == []
    return False
