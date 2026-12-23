# ruff: noqa: E402, F401, F811, F821, F822
"""Home Assistant -> Matter 1.3 device-type/cluster mapper, filter, and exporters."""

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


from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
import json
import re
from typing import Any
_load_split_part('_mapper_part_1', globals())
_load_split_part('_mapper_part_2', globals())


def _filter_rules_for_hamh(flt: BridgeFilter) -> dict[str, Any]:
    scope: list[dict[str, str]] = [{"type": "domain", "value": d} for d in flt.domains]
    scope.extend({"type": "area", "value": a} for a in flt.areas)
    scope.extend({"type": "label", "value": lbl} for lbl in flt.labels)
    exclude = [{"type": "pattern", "value": eid} for eid in flt.exclude_entities]
    if flt.mode == "exclude":
        return {"include": [], "exclude": scope + exclude}
    include = list(scope)
    include.extend({"type": "pattern", "value": eid} for eid in flt.include_entities)
    if flt.mode == "include" and not include:
        include.append({"type": "pattern", "value": "__unihome_none__"})
    scope_axes = sum(1 for x in (flt.domains, flt.areas, flt.labels) if x)
    out: dict[str, Any] = {"include": include, "exclude": exclude}
    if scope_axes > 1:
        out["includeMode"] = "all"
    return out


def export_hamh_bridge_config(
    name: str,
    port: int,
    flt: BridgeFilter | Mapping[str, Any] | None = None,
    *,
    country_code: str = "CN",
    auto_force_sync: bool = True,
) -> dict[str, Any]:
    """Build a bridge payload compatible with HAMH ``POST /api/matter/bridges``."""
    bf = flt if isinstance(flt, BridgeFilter) else BridgeFilter.from_mapping(flt)
    return {
        "name": str(name or "UniHome Google Bridge").strip() or "UniHome Google Bridge",
        "port": max(1024, min(65535, int(port or 5540))),
        "countryCode": str(country_code or "CN").strip().upper()[:2] or "CN",
        "filter": _filter_rules_for_hamh(bf),
        "featureFlags": {
            "autoForceSync": bool(auto_force_sync),
            "includeServerInfo": False,
        },
    }


def export_matterbridge_config(
    name: str,
    port: int,
    passcode: int,
    discriminator: int,
    flt: BridgeFilter | Mapping[str, Any] | None = None,
    *,
    prefix: str = "unihome",
) -> dict[str, Any]:
    """Build a Matterbridge Home Assistant plugin JSON configuration."""
    bf = flt if isinstance(flt, BridgeFilter) else BridgeFilter.from_mapping(flt)
    return {
        "name": str(name or "UniHome Bridge").strip() or "UniHome Bridge",
        "port": max(1024, min(65535, int(port or 5540))),
        "passcode": int(passcode),
        "discriminator": int(discriminator),
        "prefix": str(prefix or "unihome").strip(),
        "whiteList": list(bf.include_entities) if bf.mode == "include" else [],
        "blackList": list(bf.exclude_entities),
        "filterByDomain": list(bf.domains),
        "filterByArea": list(bf.areas),
        "filterByLabel": list(bf.labels),
        "mergeCompanionSensors": bf.merge_companion_sensors,
    }


_DEFAULT_GA_DOMAINS: tuple[str, ...] = (
    "light",
    "switch",
    "climate",
    "cover",
    "fan",
    "scene",
    "script",
    "vacuum",
)
_YAML_SPECIAL_CHARS = frozenset(":#{}[],&*?|<>=!%@`\"'\\\n\r")
_YAML_RESERVED = frozenset({"true", "false", "yes", "no", "on", "off", "null", "~"})


def _yaml_scalar(value: str) -> str:
    text = str(value).strip()
    if not text or text.lower() in _YAML_RESERVED or any(c in _YAML_SPECIAL_CHARS for c in text):
        return json.dumps(text, ensure_ascii=False)
    if text[0] in "-?:@`|>!&*#%{}[]\"'":
        return json.dumps(text, ensure_ascii=False)
    return text


def export_google_assistant_yaml(
    flt: BridgeFilter | Mapping[str, Any] | None = None,
    *,
    project_id: str = "<your-gcp-project-id>",
    endpoints: Iterable[MappedEndpoint] | None = None,
    report_state: bool = False,
    include_locks: bool = False,
) -> str:
    """Render Home Assistant ``google_assistant:`` configuration YAML snippet."""
    bf = flt if isinstance(flt, BridgeFilter) else BridgeFilter.from_mapping(flt)
    ep_list = list(endpoints) if endpoints is not None else []
    ep_by_eid = {ep.entity_id: ep for ep in ep_list}
    lock_explicit = bool(
        include_locks
        or "lock" in bf.domains
        or any(eid.startswith("lock.") for eid in bf.include_entities)
    )
    domains = list(bf.domains) if bf.domains else list(_DEFAULT_GA_DOMAINS)
    if include_locks and "lock" not in domains:
        domains.append("lock")

    lines = [
        "google_assistant:",
        f"  project_id: {_yaml_scalar(project_id or '<your-gcp-project-id>')}",
        f"  report_state: {'true' if report_state else 'false'}",
    ]
    if report_state:
        lines.append("  service_account: !include SERVICE_ACCOUNT.JSON")
    else:
        lines.extend([
            "  # Uncomment to enable proactive state reporting with a GCP service account JSON:",
            "  # service_account: !include SERVICE_ACCOUNT.JSON",
        ])
    lines.append(f"  expose_by_default: {'true' if bf.mode != 'include' else 'false'}")
    lines.append("  exposed_domains:")
    lines.extend(f"    - {_yaml_scalar(dom)}" for dom in domains)
    if lock_explicit:
        lines.append('  # secure_devices_pin: "1234"  # required by Google Assistant to unlock locks')

    def _append_entity_meta(ep: MappedEndpoint | None) -> None:
        if ep is None:
            return
        if ep.area_id:
            lines.append(f"      room: {_yaml_scalar(ep.area_id)}")
        if ep.name and ep.name != ep.entity_id:
            lines.append("      aliases:")
            lines.append(f"        - {_yaml_scalar(ep.name)}")

    exposed_eps = [
        ep
        for ep in ep_list
        if ep.domain != "lock" or lock_explicit
    ]
    if bf.include_entities or bf.exclude_entities or exposed_eps:
        lines.append("  entity_config:")
        seen_eids: set[str] = set()
        for eid in bf.exclude_entities:
            if eid in seen_eids:
                continue
            seen_eids.add(eid)
            lines.append(f"    {_yaml_scalar(eid)}:")
            lines.append("      expose: false")
        for eid in bf.include_entities:
            if eid in seen_eids:
                continue
            seen_eids.add(eid)
            lines.append(f"    {_yaml_scalar(eid)}:")
            lines.append("      expose: true")
            _append_entity_meta(ep_by_eid.get(eid))
        for ep in exposed_eps:
            if ep.entity_id not in seen_eids:
                seen_eids.add(ep.entity_id)
                lines.append(f"    {_yaml_scalar(ep.entity_id)}:")
                if bf.mode == "include":
                    lines.append("      expose: true")
                _append_entity_meta(ep)
    return "\n".join(lines) + "\n"


def build_export_config(
    target: str,
    *,
    name: str = "UniHome Google Bridge",
    port: int = 5540,
    passcode: int = 20202021,
    discriminator: int = 3840,
    flt: BridgeFilter | Mapping[str, Any] | None = None,
    project_id: str = "<your-gcp-project-id>",
    endpoints: Iterable[MappedEndpoint] | None = None,
) -> dict[str, Any]:
    """Produce formatted bridge export payload for ``hamh``, ``matterbridge``, or ``google_assistant``."""
    kind = str(target or "hamh").strip().lower()
    if kind == "matterbridge":
        cfg = export_matterbridge_config(name, port, passcode, discriminator, flt)
        return {"format": "json", "target": "matterbridge", "config": cfg}
    if kind == "google_assistant":
        yaml_text = export_google_assistant_yaml(flt, project_id=project_id, endpoints=endpoints)
        return {"format": "yaml", "target": "google_assistant", "yaml": yaml_text}
    cfg = export_hamh_bridge_config(name, port, flt)
    return {"format": "json", "target": "hamh", "config": cfg}


__all__ = [
    "DOMAIN_TO_MATTER",
    "BridgeFilter",
    "EntitySnapshot",
    "MappedEndpoint",
    "MatterClusterSpec",
    "build_export_config",
    "build_filter_preview",
    "export_google_assistant_yaml",
    "export_hamh_bridge_config",
    "export_matterbridge_config",
    "map_entities_to_endpoints",
    "map_entity_to_matter",
]
