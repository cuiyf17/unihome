"""Dynamic HomeKit, Homebridge, and HA Assistant storage parsers (Native HA Host Edition).

Never hardcodes ``/config``: always resolves ``.storage`` via ``hass.config.path`` or an explicit
``config_dir``.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from contextlib import suppress
import json
from pathlib import Path
from typing import Any

_DEFAULT_HOMEBRIDGE_PERSIST = Path.home() / ".homebridge" / "persist"


def resolve_config_dir(hass: Any = None, config_dir: str | Path | None = None) -> Path:
    """Resolve Home Assistant configuration directory dynamically."""
    if config_dir is not None:
        return Path(config_dir).expanduser().resolve()
    cfg = getattr(hass, "config", None)
    path_fn = getattr(cfg, "path", None)
    if callable(path_fn):
        with suppress(Exception):
            return Path(path_fn()).expanduser().resolve()
    cfg_dir = getattr(cfg, "config_dir", None)
    if isinstance(cfg_dir, (str, Path)) and str(cfg_dir).strip():
        return Path(cfg_dir).expanduser().resolve()
    return (Path.home() / ".homeassistant").resolve()


def resolve_storage_dir(hass: Any = None, config_dir: str | Path | None = None) -> Path:
    """Resolve Home Assistant ``.storage`` directory dynamically via ``hass.config.path``."""
    if config_dir is None:
        cfg = getattr(hass, "config", None)
        path_fn = getattr(cfg, "path", None)
        if callable(path_fn):
            with suppress(Exception):
                return Path(path_fn(".storage")).expanduser().resolve()
    return resolve_config_dir(hass, config_dir) / ".storage"


def _read_json_dict(path: Path) -> dict[str, Any]:
    try:
        if not path.is_file():
            return {}
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _strip_ha_storage_wrapper(raw: Mapping[str, Any]) -> dict[str, Any]:
    data = raw.get("data")
    if isinstance(data, Mapping):
        return dict(data)
    return dict(raw)


def _normalize_mac(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if ":" in s or "-" in s:
        parts = [p for p in s.replace("-", ":").split(":") if p]
        if len(parts) == 6 and all(len(p) == 2 for p in parts):
            return ":".join(parts)
    if len(s) == 12:
        return ":".join(s[i : i + 2] for i in range(0, 12, 2))
    return s


def _normalize_paired_clients(raw: Any) -> dict[str, str]:
    if not isinstance(raw, Mapping):
        return {}
    out: dict[str, str] = {}
    for cid, key_val in raw.items():
        k = str(cid or "").strip()
        if not k:
            continue
        if isinstance(key_val, str):
            out[k] = key_val.strip()
        elif isinstance(key_val, Mapping):
            pk = str(key_val.get("publicKey") or key_val.get("public_key") or "").strip()
            if pk:
                out[k] = pk
    return out


def parse_ha_homekit_storage(
    hass: Any = None,
    *,
    config_dir: str | Path | None = None,
    include_secrets: bool = False,
) -> list[dict[str, Any]]:
    """Load HA official HomeKit bridges from ``<config_dir>/.storage/``."""
    storage_dir = resolve_storage_dir(hass, config_dir)
    entries_doc = _strip_ha_storage_wrapper(_read_json_dict(storage_dir / "core.config_entries"))
    raw_entries = entries_doc.get("entries")
    entry_meta: dict[str, dict[str, Any]] = {}
    if isinstance(raw_entries, list):
        for item in raw_entries:
            if not isinstance(item, Mapping):
                continue
            if str(item.get("domain") or "") != "homekit":
                continue
            eid = str(item.get("entry_id") or "").strip()
            if not eid or str(item.get("source") or "") == "ignore":
                continue
            entry_meta[eid] = dict(item)

    # Also discover homekit.<entry_id>.state files even if core.config_entries is absent/partial
    discovered_ids = set(entry_meta)
    if storage_dir.is_dir():
        for p in sorted(storage_dir.glob("homekit.*.state")):
            parts = p.name.split(".")
            if len(parts) == 3 and parts[0] == "homekit" and parts[2] == "state":
                discovered_ids.add(parts[1])

    bridges: list[dict[str, Any]] = []
    for entry_id in sorted(discovered_ids):
        meta = entry_meta.get(entry_id, {})
        data_map = meta.get("data") if isinstance(meta.get("data"), Mapping) else {}
        opts_map = meta.get("options") if isinstance(meta.get("options"), Mapping) else {}

        state_raw = _strip_ha_storage_wrapper(
            _read_json_dict(storage_dir / f"homekit.{entry_id}.state")
        )
        aids_raw = _strip_ha_storage_wrapper(
            _read_json_dict(storage_dir / f"homekit.{entry_id}.aids")
        )
        iids_raw = _strip_ha_storage_wrapper(
            _read_json_dict(storage_dir / f"homekit.{entry_id}.iids")
        )

        paired_clients = _normalize_paired_clients(state_raw.get("paired_clients"))
        client_props = (
            dict(state_raw["client_properties"])
            if isinstance(state_raw.get("client_properties"), Mapping)
            else {}
        )
        client_uuids = (
            dict(state_raw["client_uuid_to_bytes"])
            if isinstance(state_raw.get("client_uuid_to_bytes"), Mapping)
            else {}
        )
        aid_allocs = (
            dict(aids_raw["allocations"])
            if isinstance(aids_raw.get("allocations"), Mapping)
            else {}
        )
        aid_types = (
            dict(aids_raw["accessory_types"])
            if isinstance(aids_raw.get("accessory_types"), Mapping)
            else {}
        )
        iid_allocs = (
            dict(iids_raw["allocations"])
            if isinstance(iids_raw.get("allocations"), Mapping)
            else {}
        )

        port = data_map.get("port", 21063)
        try:
            port_i = int(port)
        except (TypeError, ValueError):
            port_i = 21063

        rec: dict[str, Any] = {
            "source": "homeassistant_homekit",
            "entry_id": entry_id,
            "title": str(meta.get("title") or data_map.get("name") or f"HomeKit {entry_id[:8]}"),
            "disabled_by": meta.get("disabled_by"),
            "mode": str(opts_map.get("mode") or data_map.get("mode") or "bridge").lower(),
            "port": port_i,
            "mac": _normalize_mac(state_raw.get("mac")),
            "config_version": int(state_raw.get("config_version") or 1),
            "accessories_hash": str(state_raw.get("accessories_hash") or ""),
            "paired_count": len(paired_clients),
            "paired_client_ids": sorted(paired_clients),
            "aid_count": len(aid_allocs),
            "iid_accessory_count": len(iid_allocs),
            "aid_allocations": aid_allocs,
            "aid_accessory_types": aid_types,
            "iid_allocations": iid_allocs,
            "filter": dict(opts_map["filter"]) if isinstance(opts_map.get("filter"), Mapping) else {},
            "has_private_key": bool(state_raw.get("private_key")),
            "storage_dir": str(storage_dir),
        }
        if include_secrets:
            rec["private_key"] = str(state_raw.get("private_key") or "")
            rec["public_key"] = str(state_raw.get("public_key") or "")
            rec["paired_clients"] = paired_clients
            rec["client_properties"] = client_props
            rec["client_uuid_to_bytes"] = client_uuids
        bridges.append(rec)
    return bridges


def parse_homebridge_persist(
    persist_dir: str | Path | None = None,
    *,
    include_secrets: bool = False,
) -> list[dict[str, Any]]:
    """Parse local Homebridge ``persist/`` (AccessoryInfo.<MAC>.json & IdentifierCache.<MAC>.json)."""
    root = Path(persist_dir).expanduser() if persist_dir else _DEFAULT_HOMEBRIDGE_PERSIST
    if not root.is_dir():
        return []
    bridges: list[dict[str, Any]] = []
    for acc_file in sorted(root.glob("AccessoryInfo.*.json")):
        suffix = acc_file.name[len("AccessoryInfo.") : -len(".json")]
        raw = _read_json_dict(acc_file)
        if not raw:
            continue
        id_cache = _read_json_dict(root / f"IdentifierCache.{suffix}.json")
        cache_map = id_cache.get("cache") if isinstance(id_cache.get("cache"), Mapping) else {}
        paired = _normalize_paired_clients(raw.get("pairedClients"))
        perms = (
            dict(raw["pairedClientsPermission"])
            if isinstance(raw.get("pairedClientsPermission"), Mapping)
            else {}
        )
        rec: dict[str, Any] = {
            "source": "homebridge",
            "entry_id": f"homebridge_{suffix.replace(':', '').lower()}",
            "title": str(raw.get("displayName") or f"Homebridge {suffix}"),
            "disabled_by": None,
            "mode": "bridge",
            "port": int(raw.get("port") or 51826),
            "mac": _normalize_mac(raw.get("username") or suffix),
            "config_version": int(raw.get("configVersion") or 1),
            "setup_id": str(raw.get("setupID") or ""),
            "paired_count": len(paired),
            "paired_client_ids": sorted(paired),
            "aid_count": len(cache_map),
            "identifier_cache": dict(cache_map),
            "persist_dir": str(root),
            "has_private_key": bool(raw.get("signSk")),
        }
        if include_secrets:
            rec["private_key"] = str(raw.get("signSk") or "")
            rec["public_key"] = str(raw.get("signPk") or "")
            rec["pincode"] = str(raw.get("pincode") or "")
            rec["paired_clients"] = paired
            rec["paired_clients_permission"] = perms
        bridges.append(rec)
    return bridges


def extract_ha_assistant_metadata(
    hass: Any = None,
    *,
    config_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Extract room names, device links, aliases, and exposed entity rules from HA."""
    storage_dir = resolve_storage_dir(hass, config_dir)

    areas: dict[str, str] = {}
    devices: dict[str, dict[str, Any]] = {}
    entities: dict[str, dict[str, Any]] = {}

    area_doc = _strip_ha_storage_wrapper(_read_json_dict(storage_dir / "core.area_registry"))
    for item in area_doc.get("areas") or ():
        if isinstance(item, Mapping):
            aid = str(item.get("id") or "").strip()
            name = str(item.get("name") or "").strip()
            if aid and name:
                areas[aid] = name

    dev_doc = _strip_ha_storage_wrapper(_read_json_dict(storage_dir / "core.device_registry"))
    for item in dev_doc.get("devices") or ():
        if isinstance(item, Mapping):
            did = str(item.get("id") or "").strip()
            if did:
                devices[did] = {
                    "area_id": str(item.get("area_id") or "").strip(),
                    "name": str(item.get("name_by_user") or item.get("name") or "").strip(),
                    "manufacturer": str(item.get("manufacturer") or "").strip(),
                    "model": str(item.get("model") or "").strip(),
                }

    ent_doc = _strip_ha_storage_wrapper(_read_json_dict(storage_dir / "core.entity_registry"))
    for item in ent_doc.get("entities") or ():
        if not isinstance(item, Mapping):
            continue
        eid = str(item.get("entity_id") or "").strip()
        if not eid:
            continue
        did = str(item.get("device_id") or "").strip()
        aid = str(item.get("area_id") or "").strip()
        if not aid and did in devices:
            aid = devices[did]["area_id"]
        raw_aliases = item.get("aliases") or ()
        aliases = [
            str(a).strip()
            for a in raw_aliases
            if isinstance(a, str) and str(a).strip()
        ] if isinstance(raw_aliases, Iterable) and not isinstance(raw_aliases, (str, bytes)) else []
        entities[eid] = {
            "entity_id": eid,
            "name": str(item.get("name") or item.get("original_name") or eid).strip(),
            "area_id": aid,
            "area_name": areas.get(aid, ""),
            "device_id": did,
            "aliases": aliases,
            "labels": [str(x).strip() for x in (item.get("labels") or ()) if str(x).strip()],
            "exposed_assistants": [],
        }

    exposed_doc = _strip_ha_storage_wrapper(
        _read_json_dict(storage_dir / "homeassistant.exposed_entities")
    )
    exposed_map = exposed_doc.get("exposed_entities")
    if isinstance(exposed_map, Mapping):
        for eid, cfg in exposed_map.items():
            if not isinstance(cfg, Mapping):
                continue
            assistants_map = cfg.get("assistants")
            if not isinstance(assistants_map, Mapping):
                continue
            enabled = [
                str(k)
                for k, v in assistants_map.items()
                if v is True or (isinstance(v, Mapping) and v.get("should_expose") is not False)
            ]
            row = entities.setdefault(
                str(eid),
                {
                    "entity_id": str(eid),
                    "name": str(eid),
                    "area_id": "",
                    "area_name": "",
                    "device_id": "",
                    "aliases": [],
                    "labels": [],
                    "exposed_assistants": [],
                },
            )
            row["exposed_assistants"] = sorted(set(enabled))

    return {
        "storage_dir": str(storage_dir),
        "areas": areas,
        "entities": entities,
        "has_google_assistant_storage": (storage_dir / "google_assistant").is_file(),
    }


__all__ = [
    "extract_ha_assistant_metadata",
    "parse_ha_homekit_storage",
    "parse_homebridge_persist",
    "resolve_config_dir",
    "resolve_storage_dir",
]
