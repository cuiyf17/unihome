# ruff: noqa: E402, F401, F811, F821, F822
"""Aqara G2H in-RAM RTSP activator, G2H Pro :8554, and local ONVIF/RTSP discovery."""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


import asyncio
import base64
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor, wait as wait_futures
import contextlib
import gzip
import hashlib
import json
import logging
import re
import socket
import time
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from .._util import (
    iter_device_entries,
    iter_pairs,
    norm_host as _norm_host,
    norm_mac_colon as _norm_mac_colon,
    run_blocking,
)
from ..native import try_native_core as _native_core
from .xiaomi import is_battery_p2p_model
from unihome.core.device_classify import (
    G2H_DEFAULT_MODEL,
    G2H_MODELS,
    G2H_PRO_DEFAULT_MODEL,
    G2H_PRO_MODELS,
)
from unihome.net.engine import safe_close_writer, tcp_probe
_load_split_part('_g2h_part_1', globals())
_load_split_part('_g2h_part_2', globals())
_load_split_part('_g2h_part_3', globals())


def discover_local_video_candidates(
    hass: Any,
    options: Mapping[str, Any] | None = None,
    runtime: Any = None,
    extra_candidates: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    """Discover G2H, G2H Pro, and HA ONVIF/RTSP/Tapo cameras from HA state and optional mDNS results."""
    opts = options or {}
    out: dict[str, dict[str, Any]] = {}
    sid_by_host: dict[tuple[str, str], str] = {}
    sid_by_mac: dict[tuple[str, str], str] = {}

    def _upsert(sid: str, row: Mapping[str, Any]) -> str:
        clean_row = dict(row)
        kind = str(clean_row.get("kind") or "")
        host = _norm_host(str(clean_row.get("host") or ""))
        mac = _norm_mac_colon(str(clean_row.get("mac") or ""))

        # Deduplicate across MAC-keyed, host-keyed, and unambiguous G2H 4-hex suffix sources.
        existing_sid = ""
        if mac:
            existing_sid = sid_by_mac.get((kind, mac), "")
        if not existing_sid and host:
            existing_sid = sid_by_host.get((kind, host), "")
        if not existing_sid and kind in ("g2h_ram", "aqara_rtsp"):
            cand_hex4 = extract_g2h_hex4(clean_row, mac=mac, name=str(clean_row.get("name") or ""), sid=sid)
            if cand_hex4:
                hex4_matches = [
                    k
                    for k, v in out.items()
                    if v.get("kind") == kind
                    and extract_g2h_hex4(v, sid=k) == cand_hex4
                    and (not mac or not _norm_mac_colon(str(v.get("mac") or "")))
                    and not (host and _norm_host(str(v.get("host") or "")) and host != _norm_host(str(v.get("host") or "")))
                ]
                if len(hex4_matches) == 1:
                    existing_sid = hex4_matches[0]

        target_sid = existing_sid or sid
        # Upgrade IP-keyed ID to stable MAC-keyed ID when MAC arrives later.
        if existing_sid and mac and sid.endswith(slug_source_id(mac)) and existing_sid != sid:
            old_row = out.pop(existing_sid)
            old_host = _norm_host(str(old_row.get("host") or ""))
            for val_key in ((kind, mac), (kind, host), (kind, old_host)):
                if not val_key[1]:
                    continue
                if val_key == (kind, mac):
                    if sid_by_mac.get(val_key) == existing_sid:
                        sid_by_mac[val_key] = sid
                elif sid_by_host.get(val_key) == existing_sid:
                    sid_by_host[val_key] = sid
            old_row["id"] = sid
            out[sid] = old_row
            target_sid = sid

        cur = out.get(target_sid)
        if cur is None:
            clean_row["id"] = target_sid
            out[target_sid] = clean_row
        else:
            for k, v in clean_row.items():
                if k == "id":
                    continue
                if k == "name" and v not in (None, "", False):
                    cur_name = str(cur.get("name") or "")
                    val_name = str(v)
                    if not cur_name or (
                        _RAW_G2H_NAME_RE.match(cur_name) and not _RAW_G2H_NAME_RE.match(val_name)
                    ):
                        cur[k] = v
                elif v not in (None, "", False) and not cur.get(k):
                    cur[k] = v
        if mac:
            sid_by_mac[(kind, mac)] = target_sid
        if host:
            sid_by_host[(kind, host)] = target_sid
        return target_sid

    # Seed from fresh mDNS scan results first so MAC + live host win over stale gateway caches.
    for cand in extra_candidates or ():
        if isinstance(cand, Mapping) and cand.get("id"):
            _upsert(str(cand["id"]), cand)

    dev_by_entry: dict[str, list[Any]] = {}
    area_names: dict[str, str] = {}
    gw_room_hints: dict[str, tuple[str, str]] = {}
    if hass is not None:
        with contextlib.suppress(Exception):
            from homeassistant.helpers import area_registry as ar

            areg = ar.async_get(hass)
            for aid, aobj in (getattr(areg, "areas", None) or {}).items():
                aname = str(getattr(aobj, "name", "") or "").strip()
                if aname:
                    area_names[str(aid)] = aname
        with contextlib.suppress(Exception):
            from homeassistant.helpers import device_registry as dr

            dreg = dr.async_get(hass)
            for dev in iter_device_entries(dreg):
                eids = getattr(dev, "config_entries", ()) or ()
                for eid in eids:
                    dev_by_entry.setdefault(str(eid), []).append(dev)
                dev_area = area_names.get(str(getattr(dev, "area_id", "") or ""), "")
                dev_custom = str(getattr(dev, "name_by_user", None) or "").strip()
                if (dev_area or dev_custom) and "g2h" in str(getattr(dev, "model", "") or getattr(dev, "name", "") or "").lower():
                    for eid in eids:
                        gw_room_hints.setdefault(str(eid), (dev_custom, dev_area))

    if hass is not None and getattr(hass, "config_entries", None) is not None:
        entries: list[Any] = []
        with contextlib.suppress(Exception):
            entries = list(hass.config_entries.async_entries())
        ez_creds: dict[str, tuple[str, str, str]] = {}
        for entry in entries:
            with contextlib.suppress(Exception):
                if (
                    str(getattr(entry, "domain", "") or "").lower() == "ezviz"
                    and str((getattr(entry, "data", None) or {}).get("type") or "") == "CAMERA_ACCOUNT"
                ):
                    edata = getattr(entry, "data", None) or {}
                    eopts = getattr(entry, "options", None) or {}
                    serial = str(getattr(entry, "unique_id", "") or getattr(entry, "title", "") or "").strip()
                    ff_arg = str(eopts.get("ffmpeg_arguments") or "").strip()
                    cpath = ff_arg.split()[0] if ff_arg.startswith("/") else ""
                    if serial:
                        ez_creds[serial] = (
                            str(edata.get("username") or "admin").strip() or "admin",
                            str(edata.get("password") or ""),
                            cpath,
                        )

        dev_by_ident: dict[tuple[str, str], Any] = {}
        for d_list in dev_by_entry.values():
            for dev in d_list:
                for i_dom, i_val in iter_pairs(getattr(dev, "identifiers", ())):
                    if i_dom and i_val:
                        dev_by_ident[(i_dom.lower(), i_val)] = dev

        for entry in entries:
            with contextlib.suppress(Exception):
                if getattr(entry, "source", None) == "ignore":
                    continue
                dom = str(getattr(entry, "domain", "") or "").lower()
                if dom not in (
                    "aqara_gateway", "onvif", "generic", "tapo_control",
                    "ezviz", "hikvision", "hikvisioncam", "dahua", "reolink", "amcrest",
                ):
                    continue
                is_disabled = getattr(entry, "disabled_by", None) is not None
                eid = str(getattr(entry, "entry_id", "") or "")
                edata = getattr(entry, "data", None) or {}
                eopts = getattr(entry, "options", None) or {}
                if dom == "ezviz":
                    if str(edata.get("type") or "") == "CAMERA_ACCOUNT":
                        continue
                    coord_data = getattr(getattr(entry, "runtime_data", None), "data", None)
                    if isinstance(coord_data, Mapping):
                        for serial, cam in coord_data.items():
                            with contextlib.suppress(Exception):
                                if not isinstance(cam, Mapping):
                                    continue
                                local_ip = _norm_host(str(cam.get("local_ip") or ""))
                                if not local_ip:
                                    continue
                                s_key = str(serial).strip()
                                u, pw, cpath = ez_creds.get(s_key, ("admin", "", ""))
                                dev = dev_by_ident.get(("ezviz", s_key))
                                d_mac = _norm_mac_colon(str(cam.get("mac_address") or "")) or (_mac_from_dev(dev) if dev else "")
                                d_room = area_names.get(str(getattr(dev, "area_id", "") or ""), "") if dev else ""
                                d_name = str((getattr(dev, "name_by_user", None) if dev else None) or cam.get("name") or s_key).strip()
                                d_model = str((getattr(dev, "model", None) if dev else None) or cam.get("device_sub_category") or "")
                                r_port = _safe_port(cam.get("local_rtsp_port"), 554)
                                r_path = cpath or "/Streaming/Channels/101"
                                sid = f"ezviz_{slug_source_id(d_mac or s_key or local_ip)}"
                                _upsert(sid, {
                                    "id": sid,
                                    "kind": "rtsp",
                                    "name": d_name or local_ip,
                                    "brand": "EZVIZ",
                                    "model": d_model,
                                    "host": local_ip,
                                    "port": r_port,
                                    "path": r_path,
                                    "sub_path": infer_rtsp_sub_path(r_path, "EZVIZ"),
                                    "username": u,
                                    "password": pw,
                                    "mac": d_mac,
                                    "room": d_room,
                                    "ha_entry_id": eid,
                                    "ha_disabled": is_disabled,
                                })
                        continue
                    if not (edata.get("ip_address") or edata.get("host")):
                        continue

                title = str(getattr(entry, "title", "") or dom)
                host = _norm_host(
                    str(eopts.get("host") or edata.get("host") or edata.get("ip_address") or _extract_host(edata.get("stream_source") or ""))
                )
                room = ""
                user_name = ""
                mac = _norm_mac_colon(str(edata.get("mac") or eopts.get("mac") or ""))
                model = str(eopts.get("model") or edata.get("model") or "")
                for dev in dev_by_entry.get(eid, ()):
                    if not host:
                        host = _norm_host(_extract_host(getattr(dev, "configuration_url", "") or ""))
                    if not mac:
                        mac = _mac_from_dev(dev)
                    if not model:
                        model = str(getattr(dev, "model", "") or "")
                    if not room:
                        room = area_names.get(str(getattr(dev, "area_id", "") or ""), "")
                    if not user_name and getattr(dev, "name_by_user", None):
                        user_name = str(dev.name_by_user).strip()
                    if title in ("ONVIF", "Generic", dom) and getattr(dev, "name", None):
                        title = str(dev.name_by_user or dev.name)

                if dom == "aqara_gateway":
                    hint_name, hint_room = gw_room_hints.get(eid, ("", ""))
                    if not room and hint_room:
                        room = hint_room
                    if not user_name and hint_name:
                        user_name = hint_name
                    gw_kind = (
                        "aqara_rtsp"
                        if (
                            model.lower() in _G2H_PRO_MODELS
                            or "g2hpro" in title.lower().replace("-", "").replace(" ", "")
                            or "g2h pro" in title.lower()
                        )
                        else "g2h_ram"
                    )
                    # Match aqara_gateway hints by MAC, unambiguous 4-hex suffix, or host against mDNS G2Hs.
                    matched_sid = sid_by_mac.get((gw_kind, mac), "") if mac else ""
                    sfx_m = _HEX4_SUFFIX_RE.search(title)
                    if not matched_sid and sfx_m:
                        sfx_low = sfx_m.group(1).lower()
                        sfx_matches = [
                            k
                            for k, v in out.items()
                            if v.get("kind") == gw_kind
                            and extract_g2h_hex4(v, sid=k) == sfx_low
                            and not (host and _norm_host(str(v.get("host") or "")) and host != _norm_host(str(v.get("host") or "")))
                        ]
                        if len(sfx_matches) == 1:
                            matched_sid = sfx_matches[0]
                    if not matched_sid and host:
                        matched_sid = sid_by_host.get((gw_kind, host), "")
                    if matched_sid:
                        if room and not out[matched_sid].get("room"):
                            out[matched_sid]["room"] = room
                        if user_name and _RAW_G2H_NAME_RE.match(str(out[matched_sid].get("name") or "")):
                            out[matched_sid]["name"] = user_name
                        if mac and not out[matched_sid].get("mac"):
                            prefix = "aqara_rtsp" if gw_kind == "aqara_rtsp" else "g2h"
                            _upsert(f"{prefix}_{slug_source_id(mac)}", {**out[matched_sid], "mac": mac})
                        continue
                    if is_disabled or not host:
                        continue
                    model_low = model.lower()
                    title_low = title.lower()
                    if model_low in _G2H_MODELS or ("g2h" in title_low and "pro" not in title_low):
                        sid = f"g2h_{slug_source_id(mac or host)}"
                        _upsert(sid, {
                            "id": sid,
                            "kind": "g2h_ram",
                            "name": user_name or clean_camera_name(title, kind="g2h_ram", mac=mac, model=model),
                            "brand": "Aqara",
                            "model": model or G2H_DEFAULT_MODEL,
                            "host": host,
                            "port": 554,
                            "path": "/14",
                            "sub_path": "/15",
                            "mac": mac,
                            "room": room,
                            "ha_entry_id": eid,
                            "ha_disabled": is_disabled,
                        })
                    elif model_low in _G2H_PRO_MODELS or "g2hpro" in title_low or "g2h pro" in title_low:
                        sid = f"aqara_rtsp_{slug_source_id(mac or host)}"
                        _upsert(sid, {
                            "id": sid,
                            "kind": "aqara_rtsp",
                            "name": user_name or clean_camera_name(title, kind="aqara_rtsp", mac=mac, model=model),
                            "brand": "Aqara",
                            "model": model or G2H_PRO_DEFAULT_MODEL,
                            "host": host,
                            "port": 8554,
                            "path": "/1080p",
                            "sub_path": "/720p",
                            "mac": mac,
                            "room": room,
                            "ha_entry_id": eid,
                        })
                    continue

                if not host:
                    continue
                raw_src = str(edata.get("stream_source") or "")
                parsed = None
                parsed_port: int | None = None
                if "://" in raw_src:
                    with contextlib.suppress(ValueError):
                        parsed = urlsplit(raw_src)
                        parsed_port = parsed.port
                port = _safe_port(parsed_port if parsed_port is not None else edata.get("port"), 554)
                default_p = (
                    "/Streaming/Channels/101"
                    if dom in ("ezviz", "hikvision", "hikvisioncam")
                    else ("/cam/realmonitor?channel=1&subtype=0" if dom in ("dahua", "amcrest") else "/stream1")
                )
                raw_path = getattr(parsed, "path", "") or ""
                raw_query = getattr(parsed, "query", "") or ""
                if raw_path:
                    path = raw_path if raw_path.startswith("/") else f"/{raw_path}"
                    if raw_query:
                        path = f"{path}?{raw_query}"
                elif raw_query:
                    path = f"/?{raw_query}"
                else:
                    path = default_p
                sid = f"{dom}_{slug_source_id(mac or host or eid)}"
                model_low = model.lower()
                if "tplink" in model_low or "tl-" in model_low or dom == "tapo_control":
                    brand = "TP-Link"
                elif dom == "ezviz" or "ezviz" in model_low:
                    brand = "EZVIZ"
                elif dom in ("hikvision", "hikvisioncam") or "hikvision" in model_low:
                    brand = "Hikvision"
                elif dom == "dahua":
                    brand = "Dahua"
                else:
                    brand = dom.upper()
                friendly = user_name or str(edata.get("name") or "").strip() or clean_camera_name(title, mac=mac, model=model)
                url_user = unquote(parsed.username) if (parsed is not None and parsed.username is not None) else ""
                url_pw = unquote(parsed.password) if (parsed is not None and parsed.password is not None) else ""
                _upsert(sid, {
                    "id": sid,
                    "kind": "rtsp",
                    "name": friendly or host,
                    "brand": brand,
                    "model": model or friendly,
                    "host": host,
                    "port": port,
                    "path": path,
                    "sub_path": infer_rtsp_sub_path(path, brand),
                    "username": str(edata.get("username") or url_user or ("admin" if brand in ("EZVIZ", "Hikvision", "Dahua") else "")),
                    "password": str(edata.get("password") or url_pw or ""),
                    "mac": mac,
                    "room": room,
                    "ha_entry_id": eid,
                    "ha_disabled": is_disabled,
                })

    # 2. Inspect UniHome gateways & aqara_hubs discovery options.
    for row in opts.get("gateways") or ():
        if not isinstance(row, Mapping):
            continue
        model = str(row.get("model") or "").lower()
        host = _norm_host(str(row.get("host") or ""))
        if not host or (model not in _G2H_MODELS and "g2h" not in model):
            continue
        mac = _norm_mac_colon(str(row.get("mac") or ""))
        sid = f"g2h_{slug_source_id(mac or host)}"
        _upsert(sid, {
            "id": sid,
            "kind": "g2h_ram",
            "name": clean_camera_name(str(row.get("name") or ""), kind="g2h_ram", mac=mac, model=model),
            "brand": "Aqara",
            "model": model or G2H_DEFAULT_MODEL,
            "host": host,
            "port": 554,
            "path": "/14",
            "sub_path": "/15",
            "mac": mac,
            "did": str(row.get("did") or ""),
            "telnet_user": "root",
        })

    for row in opts.get("aqara_hubs") or ():
        if not isinstance(row, Mapping):
            continue
        model = str(row.get("model") or "").lower()
        name = str(row.get("name") or "")
        host = _norm_host(str(row.get("host") or ""))
        if not host:
            continue
        mac = _norm_mac_colon(str(row.get("mac") or ""))
        is_pro = model in _G2H_PRO_MODELS or "g2hpro" in name.lower().replace("-", "").replace(" ", "") or "g3" in model
        is_g2h = not is_pro and (model in _G2H_MODELS or "g2h" in name.lower())
        if is_g2h:
            sid = f"g2h_{slug_source_id(mac or host)}"
            _upsert(sid, {
                "id": sid,
                "kind": "g2h_ram",
                "name": clean_camera_name(name, kind="g2h_ram", mac=mac, model=model),
                "brand": "Aqara",
                "model": model or G2H_DEFAULT_MODEL,
                "host": host,
                "port": 554,
                "path": "/14",
                "sub_path": "/15",
                "mac": mac,
            })
        elif is_pro:
            sid = f"aqara_rtsp_{slug_source_id(mac or host)}"
            _upsert(sid, {
                "id": sid,
                "kind": "aqara_rtsp",
                "name": clean_camera_name(name, kind="aqara_rtsp", mac=mac, model=model),
                "brand": "Aqara",
                "model": model or G2H_PRO_DEFAULT_MODEL,
                "host": host,
                "port": 8554,
                "path": "/1080p",
                "sub_path": "/720p",
                "mac": mac,
            })

    # 3. Inspect UniHome runtime hub devices for G2H / G2H Pro models if missing.
    hub = getattr(runtime, "hub", None)
    for info in (getattr(hub, "devices", None) or {}).values():
        model = str(getattr(info, "model", "") or "").lower()
        host = _norm_host(str(getattr(info, "ip", "") or ""))
        if not host:
            continue
        mac = _norm_mac_colon(str(getattr(info, "mac", "") or ""))
        did = str(getattr(info, "did", "") or "")
        if model in _G2H_MODELS:
            sid = f"g2h_{slug_source_id(mac or host)}"
            _upsert(sid, {
                "id": sid,
                "kind": "g2h_ram",
                "name": clean_camera_name(str(getattr(info, "name", "") or ""), kind="g2h_ram", mac=mac, model=model),
                "brand": "Aqara",
                "model": model,
                "host": host,
                "port": 554,
                "path": "/14",
                "sub_path": "/15",
                "mac": mac,
                "did": did,
            })
        elif model in _G2H_PRO_MODELS:
            sid = f"aqara_rtsp_{slug_source_id(mac or host)}"
            _upsert(sid, {
                "id": sid,
                "kind": "aqara_rtsp",
                "name": clean_camera_name(str(getattr(info, "name", "") or ""), kind="aqara_rtsp", mac=mac, model=model),
                "brand": "Aqara",
                "model": model,
                "host": host,
                "port": 8554,
                "path": "/1080p",
                "sub_path": "/720p",
                "mac": mac,
                "did": did,
            })

    return sorted(out.values(), key=lambda r: (str(r.get("kind") or ""), str(r.get("name") or "").lower()))
