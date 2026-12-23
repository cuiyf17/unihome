# ruff: noqa: E402, F401, F811, F821, F822
"""Multi-brand native LAN direct discovery, HA import, probing, and option management."""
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
import contextlib
import json
import math
import secrets
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any
from urllib.parse import parse_qs, urlsplit

from unihome.platforms._lan_common import ipv4_broadcast_addrs, norm_mac_colon

from .._util import norm_mac_hex, update_entry_options, valid_port
from ..core.redact import MASK
from .config import _clean_host
_load_split_part('_lan_brands_part_1', globals())
_load_split_part('_lan_brands_part_2', globals())
_load_split_part('_lan_brands_part_3', globals())


def _merge_partial_device(prev: dict[str, Any], raw_dev: Mapping[str, Any]) -> None:
    prev_host = _opt_str(prev.get("host"))
    inc_host = _opt_str(raw_dev.get("host"))
    if inc_host and (not prev_host or (_is_mdns_local_host(prev_host) and not _is_mdns_local_host(inc_host))):
        prev["host"] = inc_host
        if raw_dev.get("port"):
            prev["port"] = raw_dev["port"]
    for k, v in raw_dev.items():
        if k in ("host", "port") or v in (None, "", {}, []):
            continue
        if k == "features" and isinstance(v, Mapping):
            merged_f = dict(prev.get("features") or {}) if isinstance(prev.get("features"), Mapping) else {}
            merged_f.update(v)
            if merged_f:
                prev["features"] = merged_f
        elif k not in prev or prev[k] in (None, "") or k in SECRET_DEVICE_FIELDS | {"ha_id", "vib", "brand_name", "appliance_type"}:
            prev[k] = v


def dedup_stored_brand_devices(
    brand: str,
    devices: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Collapse duplicate device entries for *brand* while preferring concrete LAN IPs."""
    if len(devices) <= 1:
        return [dict(d) for d in devices if isinstance(d, Mapping)]
    deduped: list[dict[str, Any]] = []
    for raw_dev in devices:
        if not isinstance(raw_dev, Mapping):
            continue
        prev = next((d for d in deduped if _same_brand_device(brand, d, raw_dev)), None)
        if prev is None:
            deduped.append(dict(raw_dev))
            continue
        try:
            merged = _build_stored_device(brand, raw_dev, prev)
        except ValueError:
            _merge_partial_device(prev, raw_dev)
        else:
            prev.update(merged)
    return deduped


def sanitize_stored_lan_brands(hass: Any, entry: Any) -> bool:
    """Collapse duplicate LAN brand records and prune HA-owned Midea entries in entry.options."""
    opts = getattr(entry, "options", None)
    if not isinstance(opts, Mapping):
        return False
    ha_midea_hosts, ha_midea_macs = _ha_owned_midea_identities(hass)
    updates: dict[str, Any] = {}
    for brand in LAN_BRANDS:
        bcfg = opts.get(brand)
        if not isinstance(bcfg, Mapping):
            continue
        raw_devs = bcfg.get("devices")
        if not isinstance(raw_devs, list) or not raw_devs:
            continue
        devs = [dict(d) for d in raw_devs if isinstance(d, Mapping)]
        if brand == "midea" and (ha_midea_hosts or ha_midea_macs):
            kept = [d for d in devs if not _is_ha_owned_midea(d, ha_midea_hosts, ha_midea_macs)]
        else:
            kept = devs
        deduped = dedup_stored_brand_devices(brand, kept)
        if len(deduped) != len(raw_devs) or deduped != devs:
            updates[brand] = {**bcfg, "devices": deduped}
    if updates:
        update_entry_options(hass, entry, **updates)
        return True
    return False


def _upsert_brand_device(
    opts: dict[str, Any],
    brand: str,
    cfg: Mapping[str, Any],
) -> tuple[bool, dict[str, Any]]:
    cur = dict(opts.get(brand) or {}) if isinstance(opts.get(brand), Mapping) else {}
    devs = [dict(d) for d in (cur.get("devices") or ()) if isinstance(d, Mapping)]
    existing = _find_existing_device(devs, brand, cfg)
    rec = _build_stored_device(brand, cfg, existing)
    added = existing is None
    if existing is not None:
        existing.update(rec)
    else:
        devs.append(rec)
    devs = dedup_stored_brand_devices(brand, devs)
    next_brand = {"enabled": True, "devices": devs}
    if isinstance(cur.get("cloud_devices"), list) and cur.get("cloud_devices"):
        next_brand["cloud_devices"] = list(cur["cloud_devices"])
    opts[brand] = next_brand
    return added, rec


async def _attach_hc_lan_hosts(
    records: list[dict[str, Any]],
    *,
    fallback_host: str = "",
    discover_fn: Callable[[], Any] | None = None,
) -> list[dict[str, Any]]:
    """Enrich Home Connect profile records with live LAN IP/port from ``_homeconnect._tcp`` mDNS."""
    from unihome.platforms.homeconnect import async_discover_homeconnect

    discovered = await (discover_fn() if discover_fn is not None else async_discover_homeconnect(timeout=1.5))
    by_id = {_opt_str(d.ha_id): d for d in discovered or () if getattr(d, "ha_id", "")}
    by_mac = {norm_mac_colon(_opt_str(d.mac)): d for d in discovered or () if getattr(d, "mac", "")}
    for rec in records:
        hid = _opt_str(rec.get("ha_id"))
        mac = norm_mac_colon(_opt_str(rec.get("mac")))
        match = (hid and by_id.get(hid)) or (mac and by_mac.get(mac))
        if match is not None:
            rec["host"] = match.host
            rec["port"] = int(match.port or (443 if rec.get("tls", True) else 80))
            if match.mac and not rec.get("mac"):
                rec["mac"] = match.mac
        elif fallback_host and len(records) == 1:
            rec["host"] = fallback_host
    return records


def _default_hc_region(hass: Any) -> str:
    entries_fn = getattr(getattr(hass, "config_entries", None), "async_entries", None)
    if callable(entries_fn):
        for ent in entries_fn("home_connect") or ():
            tok = ((getattr(ent, "data", None) or {}).get("token") or {}).get("access_token") or ""
            parts = str(tok).split(".")
            if len(parts) >= 2:
                with contextlib.suppress(Exception):
                    seg = parts[1] + ("=" * (-len(parts[1]) % 4))
                    claims = json.loads(base64.urlsafe_b64decode(seg.encode("ascii")).decode("utf-8"))
                    reg = str(claims.get("region") or "").upper()
                    if reg in ("CN", "EU", "NA"):
                        return reg
    lang = str(getattr(getattr(hass, "config", None), "language", "") or "").lower()
    return "CN" if lang.startswith("zh") else "EU"


async def _finish_hc_import(
    hass: Any,
    entry: Any,
    runtime: Any,
    opts: dict[str, Any],
    raw_cfg: Mapping[str, Any],
    profiles: list[dict[str, Any]],
) -> dict[str, Any]:
    await _attach_hc_lan_hosts(profiles, fallback_host=_opt_str(raw_cfg.get("host")))
    saved_items = [_strip_device_secrets(_upsert_brand_device(opts, "homeconnect", prof)[1]) for prof in profiles]
    if entry is not None and "homeconnect" in opts:
        update_entry_options(hass, entry, homeconnect=opts.get("homeconnect") or {})
    return {
        "ok": True,
        "imported": len(saved_items),
        "devices": saved_items,
        "lan_brands": build_lan_brands_summary(hass, opts, runtime),
    }


async def async_handle_lan_brands_action(
    hass: Any,
    entry: Any,
    runtime: Any,
    action: str,
    msg: Mapping[str, Any],
) -> dict[str, Any]:
    """Handle ``unihome/ecosystem_action`` commands with ``protocol="lan_brands"``."""
    raw_cfg = dict(msg.get("config") or {}) if isinstance(msg.get("config"), Mapping) else {}
    opts = dict(getattr(entry, "options", None) or {})
    if not opts and runtime is not None and isinstance(getattr(runtime, "options", None), Mapping):
        opts = dict(runtime.options)
    brand = _opt_str(msg.get("brand") or raw_cfg.get("brand")).lower()

    if action == "hc_oauth_start":
        from unihome.platforms.homeconnect import start_oauth_pkce

        region = _opt_str(raw_cfg.get("region")) or _default_hc_region(hass)
        flow = start_oauth_pkce(region)
        if runtime is not None:
            runtime._hc_oauth_flow = {
                "code_verifier": flow["code_verifier"],
                "region": flow["region"],
                "state": flow["state"],
                "ts": time.monotonic(),
            }
        return {
            "ok": True,
            "region": flow["region"],
            "authorize_url": flow["authorize_url"],
            "url": flow["authorize_url"],
            "state": flow["state"],
        }

    if action == "hc_oauth_submit":
        from unihome.platforms.homeconnect import async_fetch_cloud_profiles

        flow = getattr(runtime, "_hc_oauth_flow", None) if runtime is not None else None
        if isinstance(flow, Mapping) and flow.get("ts") is not None:
            if time.monotonic() - float(flow["ts"]) > 600.0:
                if runtime is not None:
                    runtime._hc_oauth_flow = None
                raise ValueError("OAuth login session expired, please restart OAuth login")
        verifier = _opt_str(raw_cfg.get("code_verifier") or (flow or {}).get("code_verifier"))
        region = _opt_str(raw_cfg.get("region") or (flow or {}).get("region") or _default_hc_region(hass))
        code_or_url = _opt_str(raw_cfg.get("code_or_url") or raw_cfg.get("code") or raw_cfg.get("url"))
        if not verifier or not code_or_url:
            raise ValueError("Please start OAuth login first and paste the redirected code/URL")
        expected_state = _opt_str((flow or {}).get("state") if isinstance(flow, Mapping) else "")
        if expected_state:
            url_state = ""
            if "://" in code_or_url or code_or_url.startswith("?"):
                url_state = _opt_str((parse_qs(urlsplit(code_or_url).query).get("state") or [""])[0])
            cfg_state = _opt_str(raw_cfg.get("state"))
            if url_state and cfg_state and not secrets.compare_digest(url_state, cfg_state):
                raise ValueError("OAuth state mismatch; please restart OAuth login")
            provided_state = url_state or cfg_state
            if not provided_state or not secrets.compare_digest(provided_state, expected_state):
                raise ValueError("OAuth state mismatch; please restart OAuth login")
        profiles = await async_fetch_cloud_profiles(code_or_url, verifier, region=region)
        if runtime is not None:
            runtime._hc_oauth_flow = None
        return await _finish_hc_import(hass, entry, runtime, opts, raw_cfg, profiles)

    if action == "hc_import_profile":
        from unihome.platforms.homeconnect import parse_profile_upload

        raw_payload = _opt_str(raw_cfg.get("content_b64") or raw_cfg.get("content"))
        filename = _opt_str(raw_cfg.get("filename"))
        if not raw_payload:
            raise ValueError("Profile file content is required")
        if raw_payload.startswith(("{", "[")):
            raw_bytes = raw_payload.encode("utf-8")
            if not filename:
                filename = "profile.json"
        else:
            b64_clean = raw_payload.split(",", 1)[1] if raw_payload.startswith("data:") and "," in raw_payload else raw_payload
            try:
                raw_bytes = base64.b64decode("".join(b64_clean.split()).encode("ascii"), validate=True)
            except Exception as exc:
                raise ValueError(f"Invalid base64 profile payload: {exc}") from exc
        profiles = parse_profile_upload(raw_bytes, filename=filename)
        return await _finish_hc_import(hass, entry, runtime, opts, raw_cfg, profiles)

    if action == "hue_pair":
        from unihome.platforms.hue import async_pair_hue_bridge

        host = _clean_host(raw_cfg.get("host"), "host", allow_empty=False)
        port = _valid_port(raw_cfg.get("port"), DEFAULT_PORTS["hue"])
        pair_res = await async_pair_hue_bridge(
            host,
            port=port,
            devicetype=_opt_str(raw_cfg.get("devicetype")) or "unihome#ha",
            use_ssl=raw_cfg.get("use_ssl"),
        )
        if not pair_res.get("paired"):
            return {
                "ok": False,
                "paired": False,
                "host": host,
                "port": port,
                "error": str(pair_res.get("error") or "pairing failed"),
            }
        rec_in = {
            "host": host,
            "port": port,
            "key": pair_res["key"],
            "use_ssl": bool(pair_res.get("use_ssl", port == 443)),
            "bridge_id": _opt_str(raw_cfg.get("bridge_id") or pair_res.get("bridge_id")),
            "name": _opt_str(raw_cfg.get("name")) or f"Philips Hue ({host})",
        }
        _, saved_rec = _upsert_brand_device(opts, "hue", rec_in)
        if entry is not None:
            update_entry_options(hass, entry, hue=opts["hue"])
        return {
            "ok": True,
            "paired": True,
            "device": _strip_device_secrets(saved_rec),
            "lan_brands": build_lan_brands_summary(hass, opts, runtime),
        }

    if action == "panasonic_cloud_login":
        from .panasonic_cloud import panasonic_manager

        res = await panasonic_manager(hass, entry).async_login(
            _opt_str(raw_cfg.get("username") or raw_cfg.get("user")),
            str(raw_cfg.get("password") or raw_cfg.get("pass") or ""),
        )
        cur_opts = dict(getattr(entry, "options", None) or opts)
        res["lan_brands"] = build_lan_brands_summary(hass, cur_opts, runtime)
        return res

    if action == "panasonic_cloud_sync":
        from .panasonic_cloud import panasonic_manager

        res = await panasonic_manager(hass, entry).async_sync()
        cur_opts = dict(getattr(entry, "options", None) or opts)
        res["lan_brands"] = build_lan_brands_summary(hass, cur_opts, runtime)
        return res

    if action == "panasonic_cloud_logout":
        from .panasonic_cloud import panasonic_manager

        res = await panasonic_manager(hass, entry).async_logout()
        cur_opts = dict(getattr(entry, "options", None) or opts)
        res["lan_brands"] = build_lan_brands_summary(hass, cur_opts, runtime)
        return res

    if action == "panasonic_cloud_status":
        from .panasonic_cloud import panasonic_manager

        return {"ok": True, "panasonic_account": await panasonic_manager(hass, entry).async_status()}

    if action == "status":
        return {"ok": True, "lan_brands": build_lan_brands_summary(hass, opts, runtime)}

    if action == "scan":
        req_brands = raw_cfg.get("brands")
        if req_brands is not None and (
            isinstance(req_brands, (str, bytes)) or not isinstance(req_brands, Sequence)
        ):
            raise ValueError("brands must be a list of brand identifiers")
        timeout = _scan_timeout(raw_cfg.get("timeout"))
        scan = await async_scan_lan_brands(hass, opts, brands=req_brands, timeout=timeout)
        if runtime is not None:
            runtime._lan_scan_cache = list(scan["discovered"])[:_MAX_SCAN_CACHE]
        return {
            "ok": True,
            "scan": scan,
            "lan_brands": build_lan_brands_summary(hass, opts, runtime),
        }

    if action == "probe":
        if brand not in ALL_ECOSYSTEM_BRANDS:
            raise ValueError(f"unsupported brand {brand!r}")
        cur_brand = opts.get(brand) if isinstance(opts.get(brand), Mapping) else {}
        cur_devs = [d for d in (cur_brand.get("devices") or ()) if isinstance(d, Mapping)]
        stored = _find_existing_device(cur_devs, brand, raw_cfg)
        probe = await _probe_single_brand_device(brand, raw_cfg, stored)
        return {
            "ok": bool(probe.get("reachable", True)),
            "brand": brand,
            "probe": probe,
        }

    if action in ("save", "create", "update"):
        if brand not in LAN_BRANDS:
            raise ValueError(f"unsupported brand {brand!r}")
        prev_bcfg = opts.get(brand)
        _upsert_brand_device(opts, brand, raw_cfg)
        if entry is not None and opts[brand] != prev_bcfg:
            update_entry_options(hass, entry, **{brand: opts[brand]})
        return {"ok": True, "lan_brands": build_lan_brands_summary(hass, opts, runtime)}

    if action == "delete":
        if brand not in LAN_BRANDS:
            raise ValueError(f"unsupported brand {brand!r}")
        cur = dict(opts.get(brand) or {}) if isinstance(opts.get(brand), Mapping) else {}
        devs = [dict(d) for d in (cur.get("devices") or ()) if isinstance(d, Mapping)]
        target_key = _device_match_key(brand, raw_cfg)
        target_host = _opt_str(raw_cfg.get("host") or raw_cfg.get("delete_host")).lower()
        target_did = _opt_str(raw_cfg.get("device_id")).lower()
        kept: list[dict[str, Any]] = []
        for dev in devs:
            dkey = _device_match_key(brand, dev)
            dhost = _opt_str(dev.get("host")).lower()
            ddid = _opt_str(dev.get("device_id")).lower()
            matched = (
                dkey == target_key
                or (bool(target_did) and ddid == target_did)
                or (bool(target_host) and dhost == target_host and (not target_did or not ddid))
            )
            if not matched:
                kept.append(dev)
        if len(kept) != len(devs):
            cloud_devs = list(cur.get("cloud_devices") or ()) if isinstance(cur.get("cloud_devices"), list) else []
            new_bcfg: dict[str, Any] = {
                "enabled": bool(kept or cloud_devs) and bool(cur.get("enabled", True)),
                "devices": kept,
            }
            if cloud_devs:
                new_bcfg["cloud_devices"] = cloud_devs
            if new_bcfg != cur:
                opts[brand] = new_bcfg
                if entry is not None:
                    update_entry_options(hass, entry, **{brand: new_bcfg})
        return {"ok": True, "lan_brands": build_lan_brands_summary(hass, opts, runtime)}

    if action == "toggle":
        if brand not in LAN_BRANDS:
            raise ValueError(f"unsupported brand {brand!r}")
        cur = dict(opts.get(brand) or {}) if isinstance(opts.get(brand), Mapping) else {}
        devs = [dict(d) for d in (cur.get("devices") or ()) if isinstance(d, Mapping)]
        cloud_devs = list(cur.get("cloud_devices") or ()) if isinstance(cur.get("cloud_devices"), list) else []
        enabled_val = msg.get("enabled") if "enabled" in msg and msg["enabled"] is not None else raw_cfg.get("enabled", True)
        new_bcfg = {"enabled": bool(enabled_val), "devices": devs}
        if cloud_devs:
            new_bcfg["cloud_devices"] = cloud_devs
        if new_bcfg != cur and (cur or devs or cloud_devs or new_bcfg["enabled"]):
            opts[brand] = new_bcfg
            if entry is not None:
                update_entry_options(hass, entry, **{brand: new_bcfg})
        return {"ok": True, "lan_brands": build_lan_brands_summary(hass, opts, runtime)}

    if action == "connect_ready":
        scan = await async_scan_lan_brands(hass, opts, brands=LAN_BRANDS, timeout=_scan_timeout(raw_cfg.get("timeout")))
        if runtime is not None:
            runtime._lan_scan_cache = list(scan["discovered"])[:_MAX_SCAN_CACHE]
        changed_brands: set[str] = set()
        added = 0
        for item in scan["discovered"]:
            b = str(item.get("brand") or "")
            if b not in LAN_BRANDS or not item.get("ready_zero_key") or item.get("configured"):
                continue
            prev_bcfg = opts.get(b)
            was_added, _ = _upsert_brand_device(opts, b, item)
            if was_added:
                added += 1
            if opts[b] != prev_bcfg:
                changed_brands.add(b)
        if entry is not None and changed_brands:
            update_entry_options(hass, entry, **{b: opts[b] for b in changed_brands})
        summary = build_lan_brands_summary(hass, opts, runtime)
        if runtime is not None:
            runtime._lan_scan_cache = list(summary["discovered"])[:_MAX_SCAN_CACHE]
            scan["discovered"] = list(summary["discovered"])
        else:
            scan["discovered"] = _annotate_discovered_rows(
                scan["discovered"], opts, scan.get("ha_hints") or ()
            )
        return {
            "ok": True,
            "added": added,
            "scan": scan,
            "lan_brands": summary,
        }

    if action == "import_ha":
        raw_hints = _extract_ha_brand_raw(hass)
        imported = 0
        changed_brands: set[str] = set()
        for hint in raw_hints:
            b = str(hint.get("brand") or "")
            if b not in (*LAN_BRANDS, "haier"):
                continue
            if b == "tuya" and not hint.get("local_key"):
                continue
            if b == "haier":
                cur_h = dict(opts.get("haier") or {}) if isinstance(opts.get("haier"), Mapping) else {}
                h_devs = [dict(d) for d in (cur_h.get("devices") or ()) if isinstance(d, Mapping)]
                ex = _find_existing_device(h_devs, "haier", hint)
                h_changed = False
                if ex is None:
                    h_devs.append({
                        "host": _opt_str(hint.get("host")),
                        "port": _valid_port(hint.get("port"), 56800),
                        "mac": _opt_str(hint.get("mac")),
                        "key": _opt_str(hint.get("key")),
                        "model": _opt_str(hint.get("model")) or "LHPA200-1.0HU1",
                        "name": _opt_str(hint.get("name")),
                        "enabled": True,
                    })
                    imported += 1
                    h_changed = True
                elif not ex.get("key") and hint.get("key"):
                    ex["key"] = _opt_str(hint.get("key"))
                    imported += 1
                    h_changed = True
                if h_changed:
                    new_h = {"enabled": True, "devices": h_devs}
                    if new_h != cur_h:
                        opts["haier"] = new_h
                        changed_brands.add("haier")
                continue
            try:
                prev_bcfg = opts.get(b)
                was_added, _ = _upsert_brand_device(opts, b, hint)
                if was_added:
                    imported += 1
                if opts[b] != prev_bcfg:
                    changed_brands.add(b)
            except ValueError:
                continue
        if entry is not None and changed_brands:
            update_entry_options(hass, entry, **{b: opts[b] for b in changed_brands})
        return {
            "ok": True,
            "imported": imported,
            "lan_brands": build_lan_brands_summary(hass, opts, runtime),
        }

    raise ValueError(f"unsupported action {action!r} for lan_brands")
