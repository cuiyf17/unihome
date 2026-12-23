# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mapper' == '__init__' else _il.import_module('.mapper', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def build_filter_preview(
    entities: Iterable[EntitySnapshot | Mapping[str, Any]],
    flt: BridgeFilter | Mapping[str, Any] | None = None,
    *,
    sample_limit: int = 80,
) -> dict[str, Any]:
    """Summarize filtered entities, mapped Matter endpoints, and domain/device-type histograms."""
    bf = flt if isinstance(flt, BridgeFilter) else BridgeFilter.from_mapping(flt)
    match = bf._matcher()
    snapshots = [
        e if isinstance(e, EntitySnapshot) else EntitySnapshot.from_mapping(e)
        for e in entities
    ]
    matched = [e for e in snapshots if match(e)]
    endpoints = map_entities_to_endpoints(matched, bf, _prematched=True)

    by_domain: dict[str, int] = {}
    by_device_type: dict[str, int] = {}
    merged_count = 0
    for ep in endpoints:
        by_domain[ep.domain] = by_domain.get(ep.domain, 0) + 1
        by_device_type[ep.device_type_name] = by_device_type.get(ep.device_type_name, 0) + 1
        merged_count += len(ep.companion_entities)

    return {
        "total_entities": len(snapshots),
        "matched_count": len(matched),
        "endpoint_count": len(endpoints),
        "merged_count": merged_count,
        "by_domain": dict(sorted(by_domain.items())),
        "by_device_type": dict(sorted(by_device_type.items())),
        "endpoints": [ep.to_dict() for ep in endpoints[: max(1, int(sample_limit))]],
        "truncated": len(endpoints) > max(1, int(sample_limit)),
    }
