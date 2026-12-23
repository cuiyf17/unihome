# ruff: noqa: E402, F401, F811, F821, F822
"""Proximity room resolution for newly added roomless BLE and BLE Mesh devices."""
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


import contextlib
import math
import re
import time
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

from unihome.core.native import NativeKernelUnavailableError, get_native_core

from .. import _util
from ..const import DOMAIN

try:
    _prc = get_native_core()
    _NATIVE_NORM_PROXY_KEY = getattr(_prc, "proximity_normalize_proxy_key", None)
    _NATIVE_NORM_ROOM_KEY = getattr(_prc, "proximity_normalize_room_key", None)
except NativeKernelUnavailableError:
    _NATIVE_NORM_PROXY_KEY = None
    _NATIVE_NORM_ROOM_KEY = None
_load_split_part('_proximity_room_part_1', globals())
_load_split_part('_proximity_room_part_2', globals())


def _esphome_node_aliases(rt: Any, node_id: str) -> tuple[set[str], list[str]]:
    """Return normalized proxy-key aliases and candidate MACs for ESPHome *node_id*."""
    aliases: set[str] = set()
    macs: list[str] = []
    if nk := _norm_proxy_key(node_id):
        aliases.add(nk)
    esp = _util.attached_sub(rt, "_esphome", "esphome")
    if esp is None:
        return aliases, macs
    rt_node = (getattr(esp, "_nodes", None) or {}).get(node_id)
    spec = getattr(rt_node, "spec", None)
    dinfo = dict(getattr(rt_node, "device_info", None) or {})
    if not dinfo and callable(getattr(esp, "device_info", None)):
        with contextlib.suppress(Exception):
            dinfo = dict(esp.device_info(node_id) or {})
    for fld in (
        getattr(spec, "node_id", None),
        getattr(spec, "name", None),
        dinfo.get("name"),
    ):
        if fk := _norm_proxy_key(fld):
            aliases.add(fk)
    for raw_m in (
        dinfo.get("bluetooth_mac_address"),
        dinfo.get("mac_address"),
        dinfo.get("mac"),
        getattr(spec, "mac", None),
    ):
        if nm := _util.norm_mac_colon(str(raw_m or "")):
            aliases.add(nm)
            if nm not in macs:
                macs.append(nm)
    return aliases, macs


def resolve_esphome_proxy_room(
    rt: Any,
    node_id: str,
    *,
    dev_reg: Any = None,
    area_reg: Any = None,
    max_age_s: float = 600.0,
) -> tuple[str, str, str] | None:
    """Infer ``(room_name, home_name, reason)`` for a roomless ESPHome node via BLE proximity."""
    hass = getattr(rt, "hass", None)
    if (dev_reg is None or area_reg is None) and hass is not None:
        with contextlib.suppress(Exception):
            from homeassistant.helpers import area_registry as ar, device_registry as dr

            dev_reg = dev_reg or dr.async_get(hass)
            area_reg = area_reg or ar.async_get(hass)

    alias_keys, node_macs = _esphome_node_aliases(rt, node_id)
    adapters = _iter_adapters(rt)
    cutoff = time.monotonic() - max_age_s
    cands_by_mac = _index_pool_candidates(getattr(rt, "mesh_pool", None), cutoff)
    rble = _util.attached_sub(rt, "_router_ble", "router_ble")
    rble_ids = (
        rble.proxy_ids()
        if rble is not None and callable(getattr(rble, "proxy_ids", None))
        else set()
    )
    best_fwd: tuple[float, str, str] | None = None
    for nmac in node_macs:
        pscores = _collect_proxy_rssi(
            rt,
            nmac,
            f"esphome:{nmac}",
            max_age_s=max_age_s,
            adapters=adapters,
            cands_by_mac=cands_by_mac,
            cutoff=cutoff,
        )
        for pkey, prssi in pscores.items():
            if not pkey or pkey == "local" or _norm_proxy_key(pkey) in alias_keys:
                continue
            proom = _esphome_proxy_room(rt, pkey, dev_reg, area_reg)
            if proom and (best_fwd is None or prssi > best_fwd[0]):
                best_fwd = (prssi, proom, f"fwd@{pkey} ({prssi:.0f} dBm)")

    votes: dict[str, float] = {}
    best_rssi_by_room: dict[str, float] = {}
    peer_count: dict[str, int] = {}
    hub = getattr(rt, "hub", None)
    devices = (getattr(hub, "devices", None) or {}).values()
    for peer in devices:
        pdid = str(getattr(peer, "did", "") or "")
        if not pdid or not is_ble_or_mesh_device(peer):
            continue
        proom = _device_room_by_did(rt, dev_reg, area_reg, pdid, peer)
        if not proom:
            continue
        pmac = str(getattr(peer, "mac", "") or "")
        pscores = _collect_proxy_rssi(
            rt,
            pmac,
            pdid,
            max_age_s=max_age_s,
            adapters=adapters,
            cands_by_mac=cands_by_mac,
            cutoff=cutoff,
        )
        if not pscores:
            continue
        my_rssi = max(
            (v for k, v in pscores.items() if _norm_proxy_key(k) in alias_keys),
            default=None,
        )
        if my_rssi is None or my_rssi < _PROXY_MIN_VOTE_RSSI:
            continue
        other_esp = [
            v
            for k, v in pscores.items()
            if _norm_proxy_key(k) not in alias_keys
            and k != "local"
            and k not in rble_ids
            and not str(k).startswith("router_ble:")
        ]
        weight = 10.0 ** ((my_rssi + 90.0) / 15.0)
        if not other_esp or my_rssi >= max(other_esp) - 1.5:
            weight *= 2.5
        elif max(other_esp) - my_rssi >= 8.0:
            weight *= 0.2
        votes[proom] = votes.get(proom, 0.0) + weight
        peer_count[proom] = peer_count.get(proom, 0) + 1
        if proom not in best_rssi_by_room or my_rssi > best_rssi_by_room[proom]:
            best_rssi_by_room[proom] = my_rssi

    chosen_room = ""
    chosen_why = ""
    if votes:
        ranked = sorted(votes.items(), key=lambda kv: kv[1], reverse=True)
        top_room, top_score = ranked[0]
        second_score = ranked[1][1] if len(ranked) > 1 else 0.0
        top_best = best_rssi_by_room[top_room]
        if (
            top_best >= -72.0
            or (len(ranked) == 1 and top_best >= -84.0)
            or (second_score > 0.0 and top_score >= second_score * 1.2 and top_best >= -82.0)
        ):
            chosen_room = top_room
            chosen_why = f"ble_peers:{peer_count[top_room]} (best {top_best:.0f} dBm)"

    if best_fwd is not None and (not chosen_room or best_fwd[0] >= best_rssi_by_room.get(chosen_room, -999.0) + 6.0):
        chosen_room, chosen_why = best_fwd[1], best_fwd[2]

    if not chosen_room:
        return None
    xm_room, xm_home = canonicalize_xiaomi_room(chosen_room, getattr(rt, "account", None), hass)
    if not xm_room:
        return (chosen_room, "", chosen_why)
    return (xm_room, xm_home, chosen_why)


def predict_nearest_room_for_mac(rt: Any, mac: str, *, is_mesh: bool = False) -> tuple[str, str, str] | None:
    """Predict ``(room_name, home_name, reason)`` for a newly spotted BLE/Mesh MAC."""
    norm = _util.norm_mac_colon(mac)
    if not norm:
        return None
    stub = SimpleNamespace(
        did=f"cand_{norm}",
        model="",
        name="",
        mac=norm,
        protocol="ble_mesh" if is_mesh else "ble",
        urn="",
        parent_did=None,
        extra={},
    )
    return resolve_nearest_ble_mesh_room(rt, stub)
