"""Migrator for ``home-assistant-matter-hub`` (HAMH) and UDP :5540 port conflict pre-check.

Scans host LaunchAgents, environment variables, common native host directories, or a manual path
for HAMH v5 KV stores and JSON bridge configs, translating filter rules into UniHome SmartCore
filters while protecting against silent UDP :5540 double-binding conflicts.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from contextlib import suppress
import fnmatch
import getpass
import json
import os
from pathlib import Path
import plistlib
import re
import socket
import subprocess
from typing import Any

from .hap_storage import resolve_config_dir

_FLAG_STORAGE_RE = re.compile(r"""--storage-location(?:=|\s+)(?:"([^"]+)"|'([^']+)'|([^\s\\]+))""")
_FLAG_HTTP_PORT_RE = re.compile(r"""--http-port(?:=|\s+)(\d{2,5})""")
_FLAG_IFACE_RE = re.compile(r"""--mdns-network-interface(?:=|\s+)(?:"([^"]+)"|'([^']+)'|([^\s\\]+))""")
_ENV_KV_RE = re.compile(r"""^\s*([A-Z0-9_]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s#]+))""", re.M)


def _expand_shell_vars(raw: str, vars_map: Mapping[str, str]) -> str:
    out = raw
    for k, v in vars_map.items():
        out = out.replace(f"${{{k}}}", v).replace(f"${k}", v)
    return out


def _read_text_safe(path: Path, max_bytes: int = 65_536) -> str:
    try:
        if not path.is_file() or path.stat().st_size > max_bytes:
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def _parse_hamh_launch_agent(plist_path: Path) -> dict[str, Any] | None:
    try:
        raw = plist_path.read_bytes()
        doc = plistlib.loads(raw)
    except Exception:
        return None
    if not isinstance(doc, Mapping):
        return None
    label = str(doc.get("Label") or "").strip()
    args = [str(x) for x in (doc.get("ProgramArguments") or ()) if x is not None]
    workdir = str(doc.get("WorkingDirectory") or "").strip()
    env_vars = {
        str(k): str(v)
        for k, v in (doc.get("EnvironmentVariables") or {}).items()
        if isinstance(doc.get("EnvironmentVariables"), Mapping)
    }

    joined = " ".join(args)
    if args and Path(args[0]).is_file() and args[0].endswith(".sh"):
        sh_path = Path(args[0])
        sh_text = _read_text_safe(sh_path)
        if sh_text:
            base_dir = workdir or str(sh_path.parent)
            sh_vars = {"HERE": str(sh_path.parent), "PWD": base_dir, "HOME": str(Path.home())}
            for m in _ENV_KV_RE.finditer(sh_text):
                k = m.group(1)
                v = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else m.group(4) or "")
                if "$(" in v or "`" in v:
                    continue
                sh_vars[k] = _expand_shell_vars(v, sh_vars)
            joined = f"{joined}\n{_expand_shell_vars(sh_text, sh_vars)}"

    storage_loc = env_vars.get("HAMH_STORAGE_LOCATION") or ""
    m_st = _FLAG_STORAGE_RE.search(joined)
    if m_st:
        storage_loc = next((g for g in m_st.groups() if g), storage_loc)
    elif workdir and (Path(workdir) / "data").is_dir():
        storage_loc = str(Path(workdir) / "data")

    http_port = 8482
    m_hp = _FLAG_HTTP_PORT_RE.search(joined)
    if m_hp:
        with suppress(ValueError):
            http_port = int(m_hp.group(1))

    iface = ""
    m_if = _FLAG_IFACE_RE.search(joined)
    if m_if:
        cand = next((g for g in m_if.groups() if g), "")
        if cand and "$" not in cand:
            iface = cand

    strip_global_v6 = "--mdns-strip-global-ipv6" in joined
    return {
        "plist_path": str(plist_path),
        "label": label,
        "workdir": workdir,
        "storage_path": str(Path(storage_loc).expanduser()) if storage_loc else "",
        "http_port": http_port,
        "mdns_interface": iface,
        "strip_global_ipv6": strip_global_v6,
    }


def _read_json_safe(path: Path) -> Any:
    try:
        if not path.is_file() or path.stat().st_size > 4_194_304:
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _convert_hamh_filter(raw_filter: Any) -> dict[str, Any]:
    """Translate HAMH ``filter`` (``include`` / ``exclude`` matchers) into SmartCore filter."""
    flt = raw_filter if isinstance(raw_filter, Mapping) else {}
    include_items = flt.get("include") if isinstance(flt.get("include"), list) else []
    exclude_items = flt.get("exclude") if isinstance(flt.get("exclude"), list) else []

    inc_domains: list[str] = []
    inc_areas: list[str] = []
    inc_labels: list[str] = []
    inc_entities: list[str] = []
    inc_patterns: list[str] = []
    inc_platforms: list[str] = []

    exc_domains: list[str] = []
    exc_areas: list[str] = []
    exc_labels: list[str] = []
    exc_entities: list[str] = []
    exc_patterns: list[str] = []
    exc_platforms: list[str] = []

    def _bucket(items: list[Any], doms: list[str], areas: list[str], lbls: list[str], eids: list[str], pats: list[str], plats: list[str]) -> None:
        for item in items:
            if isinstance(item, str):
                val = item.strip()
                if val:
                    pats.append(val)
                continue
            if not isinstance(item, Mapping):
                continue
            ftype = str(item.get("type") or "").strip().lower()
            fval = str(item.get("value") or "").strip()
            if not fval:
                continue
            if ftype == "domain":
                doms.append(fval.lower())
            elif ftype == "area":
                areas.append(fval.lower())
            elif ftype == "label":
                lbls.append(fval.lower())
            elif ftype == "platform":
                plats.append(fval.lower())
            elif ftype in ("entity", "entity_id"):
                eids.append(fval.lower())
            else:
                pats.append(fval.lower())

    _bucket(include_items, inc_domains, inc_areas, inc_labels, inc_entities, inc_patterns, inc_platforms)
    _bucket(exclude_items, exc_domains, exc_areas, exc_labels, exc_entities, exc_patterns, exc_platforms)

    mode = "include" if (inc_domains or inc_areas or inc_labels or inc_entities or inc_patterns or inc_platforms) else (
        "exclude" if (exc_domains or exc_areas or exc_labels or exc_entities or exc_patterns or exc_platforms) else "all"
    )
    return {
        "mode": mode,
        "domains": sorted(set(inc_domains)),
        "areas": sorted(set(inc_areas)),
        "labels": sorted(set(inc_labels)),
        "platforms": sorted(set(inc_platforms)),
        "include_entities": sorted(set(inc_entities)),
        "include_patterns": sorted(set(inc_patterns)),
        "exclude_domains": sorted(set(exc_domains)),
        "exclude_areas": sorted(set(exc_areas)),
        "exclude_labels": sorted(set(exc_labels)),
        "exclude_platforms": sorted(set(exc_platforms)),
        "exclude_entities": sorted(set(exc_entities)),
        "exclude_patterns": sorted(set(exc_patterns)),
        "raw_hamh_filter": dict(flt),
    }


def matches_hamh_filter(snapshot: Mapping[str, Any], flt: Mapping[str, Any]) -> bool:
    """Evaluate a converted HAMH filter (glob patterns, domains, areas, labels, platforms)."""
    eid = str(snapshot.get("entity_id") or "").strip().lower()
    if not eid:
        return False
    dom = str(snapshot.get("domain") or eid.partition(".")[0]).strip().lower()
    area = str(snapshot.get("area_id") or snapshot.get("area_name") or "").strip().lower()
    platform = str(snapshot.get("platform") or "").strip().lower()
    labels = {str(x).strip().lower() for x in (snapshot.get("labels") or ()) if str(x).strip()}

    def _matches(doms: Iterable[str], areas: Iterable[str], lbls: Iterable[str], plats: Iterable[str], eids: Iterable[str], pats: Iterable[str]) -> bool:
        if dom in set(doms):
            return True
        if area and area in set(areas):
            return True
        if labels and (labels & set(lbls)):
            return True
        if platform and platform in set(plats):
            return True
        if eid in set(eids):
            return True
        for pat in pats:
            if fnmatch.fnmatchcase(eid, pat.lower()):
                return True
        return False

    if _matches(
        flt.get("exclude_domains") or (),
        flt.get("exclude_areas") or (),
        flt.get("exclude_labels") or (),
        flt.get("exclude_platforms") or (),
        flt.get("exclude_entities") or (),
        flt.get("exclude_patterns") or (),
    ):
        return False

    has_inc = any(
        bool(flt.get(k))
        for k in ("domains", "areas", "labels", "platforms", "include_entities", "include_patterns")
    )
    if not has_inc:
        return True
    return _matches(
        flt.get("domains") or (),
        flt.get("areas") or (),
        flt.get("labels") or (),
        flt.get("platforms") or (),
        flt.get("include_entities") or (),
        flt.get("include_patterns") or (),
    )


def _parse_hamh_storage_dir(storage_dir: Path, launchd_meta: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    if not storage_dir.is_dir():
        return None

    app_dir = storage_dir / "app"
    bridges: list[dict[str, Any]] = []
    identities = _read_json_safe(app_dir / "entity-identities.data")
    ident_map = (
        identities.get("identities")
        if isinstance(identities, Mapping) and isinstance(identities.get("identities"), Mapping)
        else {}
    )
    pid_raw = _read_text_safe(app_dir / "matter.pid", max_bytes=256).strip()
    pid_int: int | None = None
    if pid_raw:
        first_tok = pid_raw.split()[0]
        if first_tok.isdigit():
            pid_int = int(first_tok)

    def _normalize_bridge_doc(doc: Mapping[str, Any], source_file: Path) -> dict[str, Any] | None:
        bid = str(doc.get("id") or "").strip()
        if not bid and "name" not in doc:
            return None
        bid = bid or source_file.stem
        comm = doc.get("commissioning") if isinstance(doc.get("commissioning"), Mapping) else {}
        basic = doc.get("basicInformation") if isinstance(doc.get("basicInformation"), Mapping) else {}
        flt = _convert_hamh_filter(doc.get("filter"))
        ff = doc.get("featureFlags") if isinstance(doc.get("featureFlags"), Mapping) else {}
        bridge_idents = ident_map.get(bid) if isinstance(ident_map.get(bid), Mapping) else {}
        anchors = [
            str(v.get("lastEntityId") or v.get("anchorEntityId") or "")
            for v in bridge_idents.values()
            if isinstance(v, Mapping) and (v.get("lastEntityId") or v.get("anchorEntityId"))
        ]
        try:
            port_i = int(doc.get("port") or 5540)
        except (TypeError, ValueError):
            port_i = 5540
        return {
            "id": bid,
            "name": str(doc.get("name") or f"Matter Hub {bid[:8]}"),
            "port": port_i,
            "status": str(doc.get("status") or "unknown"),
            "device_count": int(doc.get("deviceCount") or len(anchors)),
            "filter": flt,
            "feature_flags": dict(ff),
            "basic_information": dict(basic),
            "passcode": comm.get("passcode"),
            "discriminator": comm.get("discriminator"),
            "manual_pairing_code": str(comm.get("manualPairingCode") or ""),
            "qr_pairing_code": str(comm.get("qrPairingCode") or ""),
            "is_commissioned": bool(comm.get("isCommissioned", False)),
            "fabric_count": len(comm.get("fabrics") or []) if isinstance(comm.get("fabrics"), list) else 0,
            "anchored_entities": sorted(set(a for a in anchors if a)),
            "source_file": str(source_file),
        }

    # Layout A: @riddix/hamh v5 KV storage under app/bridges.ids & app/bridges.<id>
    ids_doc = _read_json_safe(app_dir / "bridges.ids")
    seen_files: set[Path] = set()
    if isinstance(ids_doc, list):
        for raw_id in ids_doc:
            bid = str(raw_id or "").strip()
            if not bid:
                continue
            bf = app_dir / f"bridges.{bid}"
            seen_files.add(bf)
            doc = _read_json_safe(bf)
            if isinstance(doc, Mapping):
                norm = _normalize_bridge_doc(doc, bf)
                if norm:
                    bridges.append(norm)

    if app_dir.is_dir():
        for bf in sorted(app_dir.glob("bridges.*")):
            if bf in seen_files or bf.name in ("bridges.ids", "bridges.version"):
                continue
            doc = _read_json_safe(bf)
            if isinstance(doc, Mapping):
                norm = _normalize_bridge_doc(doc, bf)
                if norm and all(b["id"] != norm["id"] for b in bridges):
                    bridges.append(norm)

    # Layout B: Flat JSON bridge configs directly inside storage_dir/*.json
    if not bridges:
        for jf in sorted(storage_dir.glob("*.json")):
            doc = _read_json_safe(jf)
            if isinstance(doc, Mapping) and ("filter" in doc or "bridges" in doc):
                if isinstance(doc.get("bridges"), list):
                    for item in doc["bridges"]:
                        if isinstance(item, Mapping):
                            norm = _normalize_bridge_doc(item, jf)
                            if norm:
                                bridges.append(norm)
                else:
                    norm = _normalize_bridge_doc(doc, jf)
                    if norm:
                        bridges.append(norm)

    if not bridges and not (app_dir / "driver.json").is_file() and not pid_int:
        return None

    meta = dict(launchd_meta or {})
    return {
        "storage_path": str(storage_dir),
        "pid": pid_int,
        "http_port": int(meta.get("http_port") or 8482),
        "launchd_label": str(meta.get("label") or ""),
        "plist_path": str(meta.get("plist_path") or ""),
        "mdns_interface": str(meta.get("mdns_interface") or ""),
        "strip_global_ipv6": bool(meta.get("strip_global_ipv6", False)),
        "bridges": bridges,
    }


def scan_hamh_installations(
    config_dir: str | Path | None = None,
    *,
    extra_paths: Iterable[str | Path] = (),
    launch_agents_dir: str | Path | None = None,
    include_home_defaults: bool = True,
) -> list[dict[str, Any]]:
    """Scan LaunchAgents, env vars, standard paths, and manual paths for HAMH configs."""
    cfg_dir = resolve_config_dir(config_dir=config_dir)
    agents_dir = (
        Path(launch_agents_dir).expanduser()
        if launch_agents_dir is not None
        else Path.home() / "Library" / "LaunchAgents"
    )

    candidate_meta: dict[Path, dict[str, Any]] = {}
    if agents_dir.is_dir():
        for plist in sorted(agents_dir.glob("*matter*.plist")):
            parsed = _parse_hamh_launch_agent(plist)
            if parsed and parsed.get("storage_path"):
                p = Path(parsed["storage_path"]).expanduser().resolve()
                candidate_meta[p] = parsed

    ordered_candidates: list[Path] = list(candidate_meta)
    for env_key in ("HAMH_STORAGE_LOCATION", "MATTER_HUB_STORAGE"):
        val = str(os.environ.get(env_key) or "").strip()
        if val:
            ordered_candidates.append(Path(val).expanduser().resolve())
    for raw in extra_paths:
        s = str(raw or "").strip()
        if s:
            ordered_candidates.append(Path(s).expanduser().resolve())
    if include_home_defaults:
        ordered_candidates.extend([
            (Path.home() / ".home-assistant-matter-hub").resolve(),
            (cfg_dir.parent / "matter-hub" / "data").resolve(),
            (Path.home() / "Services" / "homeassistant" / "matter-hub" / "data").resolve(),
        ])

    seen: set[Path] = set()
    installs: list[dict[str, Any]] = []
    for cand in ordered_candidates:
        if cand in seen:
            continue
        seen.add(cand)
        parsed_dir = _parse_hamh_storage_dir(cand, candidate_meta.get(cand))
        if parsed_dir is not None:
            installs.append(parsed_dir)
    return installs


def _probe_udp_busy(family: int, bind_host: str, port: int) -> bool:
    sock: socket.socket | None = None
    try:
        sock = socket.socket(family, socket.SOCK_DGRAM)
        if family == socket.AF_INET6 and hasattr(socket, "IPV6_V6ONLY"):
            with suppress(OSError):
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        sock.bind((bind_host, int(port)))
        return False
    except OSError:
        return True
    finally:
        if sock is not None:
            with suppress(OSError):
                sock.close()


def _probe_tcp_listening(port: int) -> bool:
    if port <= 0:
        return False
    for host in ("127.0.0.1", "::1"):
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        sock: socket.socket | None = None
        try:
            sock = socket.socket(family, socket.SOCK_STREAM)
            sock.settimeout(0.25)
            if sock.connect_ex((host, int(port))) == 0:
                return True
        except OSError:
            pass
        finally:
            if sock is not None:
                with suppress(OSError):
                    sock.close()
    return False


def _probe_pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def check_matter_port_conflict(
    port: int = 5540,
    http_port: int = 8482,
    *,
    installations: Iterable[Mapping[str, Any]] | None = None,
    probe_sockets: bool = True,
) -> dict[str, Any]:
    """Detect whether UDP ``port`` (5540) or legacy HAMH HTTP ``http_port`` (8482) is active."""
    inst_list = list(installations) if installations is not None else []
    detected_http = int(http_port)
    launchd_label = ""
    pid: int | None = None
    for inst in inst_list:
        if not launchd_label and inst.get("launchd_label"):
            launchd_label = str(inst["launchd_label"])
        if not pid and isinstance(inst.get("pid"), int) and _probe_pid_alive(inst["pid"]):
            pid = inst["pid"]
        if inst.get("http_port"):
            detected_http = int(inst["http_port"])

    ipv4_busy = _probe_udp_busy(socket.AF_INET, "0.0.0.0", port) if probe_sockets else False
    ipv6_busy = _probe_udp_busy(socket.AF_INET6, "::", port) if probe_sockets else False
    http_alive = _probe_tcp_listening(detected_http) if probe_sockets else False

    process_name = ""
    if probe_sockets and (ipv4_busy or ipv6_busy) and pid is None:
        with suppress(Exception):
            out = subprocess.run(
                ["lsof", "-nP", f"-iUDP:{int(port)}"],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            for line in out.stdout.splitlines()[1:]:
                cols = line.split()
                if len(cols) >= 2 and cols[1].isdigit():
                    process_name = cols[0]
                    pid = int(cols[1])
                    break

    if pid and not process_name:
        process_name = "home-assistant-matter-hub"

    uid_str = str(os.getuid()) if hasattr(os, "getuid") else "$(id -u)"
    user_name = getpass.getuser() or "user"
    stop_cmd = ""
    if launchd_label:
        stop_cmd = f"launchctl bootout gui/{uid_str}/{launchd_label}"
    elif pid:
        stop_cmd = f"kill {pid}"

    conflict = bool(ipv4_busy or ipv6_busy)
    msg = ""
    if conflict or http_alive:
        holder = f"{process_name or 'process'} (PID {pid})" if pid else (process_name or "another Matter Hub process")
        if conflict:
            msg = (
                f"Matter UDP :{port} is currently held by {holder}"
                + (f" and HTTP :{detected_http} is active" if http_alive else "")
                + (f". Stop it first with: {stop_cmd}" if stop_cmd else ".")
            )
        else:
            msg = (
                f"Legacy Matter Hub HTTP :{detected_http} ({holder}) is alive; stop it before sharing Matter endpoints."
            )
    else:
        msg = f"UDP :{port} is free and ready for SmartCore Matter."

    return {
        "conflict": conflict,
        "port": int(port),
        "ipv4_busy": ipv4_busy,
        "ipv6_busy": ipv6_busy,
        "http_port": detected_http,
        "http_port_alive": http_alive,
        "pid": pid,
        "process_name": process_name,
        "launchd_label": launchd_label,
        "user": user_name,
        "stop_command": stop_cmd,
        "message": msg,
    }


__all__ = [
    "check_matter_port_conflict",
    "matches_hamh_filter",
    "scan_hamh_installations",
]
