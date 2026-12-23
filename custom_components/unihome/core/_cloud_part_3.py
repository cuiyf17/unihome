from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'cloud' == '__init__' else _il.import_module('.cloud', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _collect_mesh_key_entries(
    raw: Any,
    list_keys: tuple[str, ...],
    *,
    primary_obj: Any = None,
    id_fields: tuple[str, ...],
    bind_field: str = "",
) -> list[tuple[str, str, str, int | None]]:
    out: list[tuple[str, str, str, int | None]] = []
    seen: set[tuple[str, str]] = set()

    def _add(obj: Any, *, fallback_id: str = "") -> None:
        if not isinstance(obj, Mapping):
            khex = _extract_mesh_key_hex(obj)
            if khex and (fallback_id, khex) not in seen:
                seen.add((fallback_id, khex))
                out.append((fallback_id, khex, "", None))
            return
        khex = _extract_mesh_key_hex(obj)
        if not khex:
            return
        kid = _norm_mesh_key_id(_first_non_empty(obj, *id_fields)) or fallback_id
        bind_val = _norm_mesh_key_id(obj.get(bind_field)) if bind_field else ""
        iv_val = _mesh_iv_index(obj.get("iv_index"))
        sig = (kid, khex)
        if sig not in seen:
            seen.add(sig)
            out.append((kid, khex, bind_val, iv_val))

    if primary_obj is not None:
        _add(primary_obj, fallback_id="0")
    if isinstance(raw, list):
        for idx, item in enumerate(raw):
            _add(item, fallback_id=f"#{idx}")
    elif isinstance(raw, Mapping):
        matched_list = False
        for lk in list_keys:
            cand = raw.get(lk)
            if isinstance(cand, list):
                matched_list = True
                for idx, item in enumerate(cand):
                    _add(item, fallback_id=f"#{idx}")
        if not matched_list and primary_obj is None:
            _add(raw)
    return out
