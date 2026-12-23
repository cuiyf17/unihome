# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mesh_provision' == '__init__' else _il.import_module('.mesh_provision', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _resolve_bind_keys(
    bind_res: Mapping[str, Any],
    *,
    default_net_key_index: int,
    default_app_key: bytes,
    default_app_key_index: int,
) -> tuple[bytes, int, int]:
    ak = default_app_key
    ak_idx = default_app_key_index
    nk_idx = default_net_key_index
    ak_obj = bind_res.get("appkey")
    if isinstance(ak_obj, Mapping):
        ak_hex = str(ak_obj.get("key") or "").strip()
        if len(ak_hex) == 32:
            parsed = bytes.fromhex(ak_hex)
            if len(parsed) == 16:
                ak = parsed
        if "id" in ak_obj:
            ak_idx = _parse_int_or_hex(ak_obj["id"], ak_idx) & 0x0FFF
        if "bind_id" in ak_obj:
            nk_idx = _parse_int_or_hex(ak_obj["bind_id"], nk_idx) & 0x0FFF
    if len(ak) != 16:
        raise RuntimeError("missing 16-byte Mesh app_key for bind TLV")
    return ak, ak_idx, nk_idx
