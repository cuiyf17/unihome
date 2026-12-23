# ruff: noqa: E402, F401, F811, F821, F822
"""Central gateway certificates, BLE/Mesh key providers, incremental device sync, and scenes."""
from __future__ import annotations

from ..._split_loader import load_split_part as _load_split_part


import asyncio
import contextlib
import hashlib
from collections.abc import Awaitable, Callable, Iterable, Mapping
from typing import Any

from unihome.net.jsonwire import loads as _json_loads

from ..cloud import (
    LoginError,
    _LOG,
    _LazyKeyProvider,
    _MISSING,
    _accepts_kw,
    _build_mesh_record,
    _close_obj,
    _collect_mesh_key_entries,
    _extract_dev_row,
    _extract_ele_num,
    _extract_mesh_key_hex,
    _extract_net_app_id_strs,
    _first_non_empty,
    _has_mesh_device_binding,
    _mesh_binding_tuple,
    _mesh_int,
    _mesh_iv_index,
    _mesh_network_id,
    _norm_mesh_key_id,
    _parse_ble_mesh_keys,
    _pick_mesh_key_entry,
    _row_protocol,
    _same_mesh_key_id,
    _unwrap_mesh_mapping,
    is_auth_error,
    snapshot_to_dict,
)


_load_split_part('_keys_sync_cloudkeyssyncmixin_1_1', globals())
_load_split_part('_keys_sync_cloudkeyssyncmixin_2_2', globals())
class CloudKeysSyncMixin(_CloudKeysSyncMixinSplitMixin1, _CloudKeysSyncMixinSplitMixin2):
    """MIPS central certificate lifecycle, BLE/Mesh key extraction, incremental sync, and scenes."""
