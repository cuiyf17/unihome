# ruff: noqa: E402, F401, F811, F821, F822
"""One cloud login (QR) -> device list, rooms, miio tokens, BLE bindkeys, central cert.

:class:`CloudAccountManager` is the HA side of the cloud lane. It drives the panel's QR login
(``unihome/cloud_login_start`` / ``unihome/cloud_login_poll``), runs the account sync once the
user confirms in the Mi Home app, and keeps the result in a private HA ``Store``. It then acts
as the stack's providers:

* ``devices()`` / ``cloud()``  -> :class:`unihome.stack.TokenProvider`
* ``central_cert()``           -> :class:`unihome.stack.CertProvider`
* ``key_provider()``           -> :class:`unihome.ble.KeyProvider`

Nothing here logs a token, a key or a certificate. The user never types a secret.
"""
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
import contextlib
import hashlib
import inspect
import logging
import re
import secrets
import sys as _sys
import time
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping
from typing import Any

from unihome.net.engine import read_bounded_response
from unihome.net.jsonwire import dumps_bytes as _json_dumps_bytes, loads as _json_loads  # noqa: F401

from .._util import accepts_kw as _accepts_kw
from .._util import close_obj as _close_obj
from ..const import DOMAIN
from .redact import MASK, mask_middle
_load_split_part('_cloud_part_2', globals())
_load_split_part('_cloud_part_3', globals())


def _pick_mesh_key_entry(
    entries: list[tuple[str, str, str, int | None]],
    wanted_id: str,
    *,
    fallback_bind_id: str = "",
) -> tuple[str, str, str, int | None] | None:
    if not entries:
        return None
    if wanted_id:
        for entry in entries:
            if _same_mesh_key_id(entry[0], wanted_id):
                return entry
    if fallback_bind_id:
        for entry in entries:
            if entry[2] and _same_mesh_key_id(entry[2], fallback_bind_id):
                return entry
    return entries[0]


def _extract_net_app_id_strs(row: Mapping[str, Any]) -> list[tuple[str, str]]:
    net_id = _norm_mesh_key_id(_first_non_empty(row, "netkey_id", "net_id", "net_index"))
    app_id = _norm_mesh_key_id(_first_non_empty(row, "appkey_id", "app_id", "app_index"))
    pairs: list[tuple[str, str]] = []
    app_list = row.get("appkey_id_list")
    if isinstance(app_list, list):
        for item in app_list:
            if isinstance(item, Mapping):
                a = _norm_mesh_key_id(_first_non_empty(item, "appkey_id", "app_id", "id", "index"))
                n = _norm_mesh_key_id(_first_non_empty(item, "netkey_id", "net_id", "net_index"))
                if (n or net_id) or (a or app_id):
                    pairs.append((n or net_id, a or app_id))
            else:
                a = _norm_mesh_key_id(item)
                if a or net_id:
                    pairs.append((net_id, a))
    if not pairs and (net_id or app_id):
        pairs.append((net_id, app_id))
    return pairs


def _first_non_empty(row: Mapping[str, Any], *keys: str) -> Any:
    for k in keys:
        v = row.get(k)
        if v not in (None, ""):
            return v
    return None


def _mesh_int(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return None
        try:
            return int(s, 16) if s.lower().startswith("0x") else int(s)
        except ValueError:
            return None
    return None


def _mesh_unicast_addr(raw: Any) -> Any:
    if raw in (None, "") or isinstance(raw, bool):
        return None
    from unihome.ble.mesh import parse_mesh_address

    parsed = parse_mesh_address(raw)
    return parsed if parsed > 0 else raw


def _mesh_network_id(net_key: Any) -> str | None:
    if not isinstance(net_key, str):
        return None
    s = net_key.strip()
    if not s:
        return None
    try:
        raw = bytes.fromhex(s)
    except ValueError:
        return None
    if len(raw) != 16:
        return None
    from unihome.ble.mesh import k3

    return k3(raw).hex()


def _unwrap_mesh_mapping(res: Any) -> Mapping[str, Any]:
    if isinstance(res, Mapping):
        inner = res.get("ctl_info")
        if isinstance(inner, Mapping):
            return inner
        if isinstance(inner, list) and inner and isinstance(inner[0], Mapping):
            return inner[0]
        return res
    if isinstance(res, list) and res and isinstance(res[0], Mapping):
        return res[0]
    return {}


def _extract_dev_row(res: Any, did: str) -> Mapping[str, Any] | None:
    if isinstance(res, Mapping):
        for list_key in ("list", "devs", "devices"):
            cand = res.get(list_key)
            if isinstance(cand, list):
                return _extract_dev_row(cand, did)
        dev_info = res.get("dev_info")
        if isinstance(dev_info, Mapping):
            return dev_info
        return res
    if isinstance(res, list):
        rows = [r for r in res if isinstance(r, Mapping)]
        for r in rows:
            if str(r.get("did") or r.get("dev_id") or "") == did:
                return r
        return rows[0] if rows else None
    return None


def _extract_ele_num(res: Any) -> int | None:
    row: Mapping[str, Any] | None = None
    if isinstance(res, Mapping):
        for list_key in ("list", "models", "info"):
            cand = res.get(list_key)
            if isinstance(cand, list) and cand and isinstance(cand[0], Mapping):
                row = cand[0]
                break
            if isinstance(cand, Mapping):
                row = cand
                break
        if row is None:
            row = res
    elif isinstance(res, list) and res and isinstance(res[0], Mapping):
        row = res[0]
    if row is None:
        return None
    n = _mesh_int(_first_non_empty(row, "ele_num", "element_num"))
    if n is not None and n > 0:
        return n
    elems = row.get("elements")
    if isinstance(elems, int) and not isinstance(elems, bool) and elems > 0:
        return elems
    if isinstance(elems, list) and len(elems) > 0:
        return len(elems)
    return None


def _has_mesh_device_binding(rec: Any) -> bool:
    return isinstance(rec, Mapping) and bool(
        rec.get("dev_key") or rec.get("unicast_addr") or rec.get("pri_address")
    )


def _mesh_binding_tuple(rec: Any) -> tuple[Any, ...]:
    if not isinstance(rec, Mapping):
        return ()
    dev_key = _extract_mesh_key_hex(rec.get("dev_key")) or rec.get("dev_key")
    net_key = _extract_mesh_key_hex(rec.get("net_key")) or rec.get("net_key")
    app_key = _extract_mesh_key_hex(rec.get("app_key")) or rec.get("app_key")
    return (dev_key, rec.get("unicast_addr"), rec.get("pri_address"), net_key, app_key)


def _parse_ble_mesh_keys(body: Any) -> dict[str, dict[str, Any]]:
    """Extract secret-free-indexed BLE Mesh key records from a ``/v2/blemesh/*`` payload."""
    res = body.get("result") if isinstance(body, Mapping) and "result" in body else body
    rows: list[Mapping[str, Any]] = []
    top_net_key: Any = None
    top_app_key: Any = None
    top_iv_index: Any = None
    if isinstance(res, list):
        rows = [r for r in res if isinstance(r, Mapping)]
    elif isinstance(res, Mapping):
        top_net_key = _first_non_empty(res, "net_key", "primary_netkey", "netkey")
        top_app_key = _first_non_empty(res, "app_key", "ctl_appkey", "appkey")
        top_iv_index = res.get("iv_index")
        for list_key in ("ctl_info", "list", "devices", "mesh_keys", "keys"):
            cand = res.get(list_key)
            if isinstance(cand, list):
                rows = [r for r in cand if isinstance(r, Mapping)]
                break
        if not rows and all(isinstance(v, Mapping) for v in res.values()):
            for did_k, v in res.items():
                rows.append({"did": did_k, **v})
    from unihome.ble.mibeacon import is_placeholder_bindkey as _is_ph_bk

    parsed: dict[str, dict[str, Any]] = {}
    for row in rows:
        did = str(row.get("did") or row.get("dev_id") or "").strip()
        if not did:
            continue
        rec = _build_mesh_record(
            row,
            default_net_key=top_net_key,
            default_app_key=top_app_key,
            default_iv_index=top_iv_index,
            is_placeholder_bk=_is_ph_bk,
            coerce_ints=False,
        )
        if rec:
            parsed[did] = rec
    return parsed


def _parse_subclass_id(raw: Any) -> int | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        return raw if raw >= 0 else None
    if isinstance(raw, str):
        s = raw.strip()
        if s.isdigit():
            return int(s)
    return None


def _clean_split_names(raw: Any, *, str_keys: bool) -> dict[Any, str]:
    if not isinstance(raw, Mapping) or not raw:
        return {}
    return {
        (str(int(k)) if str_keys else int(k)): v.strip()
        for k, v in raw.items()
        if isinstance(k, (int, str)) and str(k).isdigit() and isinstance(v, str) and v.strip()
    }


def _build_mesh_record(
    row: Mapping[str, Any] | None,
    *,
    default_net_key: Any,
    default_app_key: Any,
    default_iv_index: Any,
    is_placeholder_bk: Callable[[str], bool],
    ele_by_pdid: Mapping[int, int] | None = None,
    coerce_ints: bool = True,
) -> dict[str, Any]:
    rec: dict[str, Any] = {}
    raw_net = _first_non_empty(row, "net_key", "primary_netkey", "netkey") if row else None
    raw_app = _first_non_empty(row, "app_key", "ctl_appkey", "appkey") if row else None
    net_key = (
        _extract_mesh_key_hex(raw_net)
        or (raw_net if isinstance(raw_net, str) and not isinstance(raw_net, Mapping) else None)
        or _extract_mesh_key_hex(default_net_key)
        or (default_net_key if not isinstance(default_net_key, Mapping) else None)
    )
    app_key = (
        _extract_mesh_key_hex(raw_app)
        or (raw_app if isinstance(raw_app, str) and not isinstance(raw_app, Mapping) else None)
        or _extract_mesh_key_hex(default_app_key)
        or (default_app_key if not isinstance(default_app_key, Mapping) else None)
    )
    if coerce_ints:
        iv_index = _mesh_iv_index(row.get("iv_index")) if row else None
        if iv_index is None:
            iv_index = _mesh_iv_index(default_iv_index)
    else:
        iv_index = row.get("iv_index") if row is not None else None
        if iv_index in (None, ""):
            iv_index = default_iv_index
    if net_key not in (None, ""):
        rec["net_key"] = net_key
        nid = _mesh_network_id(net_key)
        if nid:
            rec["network_id"] = nid
    if app_key not in (None, ""):
        rec["app_key"] = app_key
    if iv_index not in (None, ""):
        rec["iv_index"] = iv_index
    if row is None:
        return rec
    raw_dev = _first_non_empty(row, "dev_key", "device_key")
    dev_key = _extract_mesh_key_hex(raw_dev) or (raw_dev if not isinstance(raw_dev, Mapping) else None)
    if dev_key not in (None, ""):
        rec["dev_key"] = dev_key
    bk = _first_non_empty(row, "beaconkey") if coerce_ints else row.get("beaconkey")
    if bk not in (None, "") and not is_placeholder_bk(str(bk)):
        rec["beaconkey"] = bk
    addr_keys = (
        ("pri_address", "unicast_address", "uni_address", "unicast_addr", "mesh_addr", "address", "addr")
        if coerce_ints
        else ("unicast_addr", "pri_address", "unicast_address", "uni_address", "address", "addr")
    )
    raw_addr = _first_non_empty(row, *addr_keys)
    if raw_addr not in (None, ""):
        addr_val = _mesh_unicast_addr(raw_addr)
        if addr_val is not None or not coerce_ints:
            rec["unicast_addr"] = addr_val
            rec["pri_address"] = addr_val
    if row.get("mesh_addr") not in (None, ""):
        rec["mesh_addr"] = row["mesh_addr"]
    if coerce_ints:
        pdid = _mesh_int(row.get("pdid"))
        raw_ele = _mesh_int(_first_non_empty(row, "ele_num", "element_num"))
        if pdid is not None and pdid > 0:
            rec["pdid"] = pdid
            ele_num = raw_ele or (ele_by_pdid.get(pdid) if ele_by_pdid else None)
        else:
            ele_num = raw_ele
        if ele_num is not None and ele_num > 0:
            rec["ele_num"] = ele_num
        mac = _first_non_empty(row, "mac")
        if mac:
            rec["mac"] = str(mac)
    else:
        for fld in ("pdid", "mac", "ele_num"):
            if row.get(fld) not in (None, ""):
                rec[fld] = row[fld]
    return rec


def mask_user(user_id: Any) -> str:
    """Account id for display: first and last two characters only."""
    u = str(user_id or "")
    if not u:
        return ""
    return mask_middle(u, 2, 2) if len(u) > 4 else u[0] + MASK


_QR_ALLOWED_HOSTS: tuple[str, ...] = (
    "account.xiaomi.com",
    "id.mi.com",
    "api.io.mi.com",
    "fds.api.xiaomi.com",
    "mi-img.com",
    "mifile.cn",
)


def _is_allowed_qr_host(host: str) -> bool:
    h = host.strip().rstrip(".").lower()
    return bool(h) and any(h == suffix or h.endswith(f".{suffix}") for suffix in _QR_ALLOWED_HOSTS)


def make_qr_fetcher(session: Any, *, timeout: float = QR_TIMEOUT_S) -> Callable[[str], Awaitable[str | None]]:
    """Fetch the account server's QR PNG and inline it as a data URL for the panel."""

    async def fetch(url: str) -> str | None:
        import base64
        from urllib.parse import urljoin, urlsplit

        cur_url = str(url or "").strip()
        parts = urlsplit(cur_url)
        if parts.scheme != "https" or not parts.netloc or not _is_allowed_qr_host(parts.hostname or ""):
            return None
        hdrs = {"User-Agent": "Mozilla/5.0 (compatible; UniHome)"}
        async with asyncio.timeout(timeout):
            for _ in range(3):
                async with session.get(cur_url, headers=hdrs, allow_redirects=False) as r:
                    if r.status in (301, 302, 303, 307, 308):
                        r_hdrs = getattr(r, "headers", None) or {}
                        loc = str(r_hdrs.get("Location") or r_hdrs.get("location") or "").strip()
                        if not loc:
                            return None
                        next_url = urljoin(cur_url, loc)
                        next_parts = urlsplit(next_url)
                        if (
                            next_parts.scheme != "https"
                            or not next_parts.netloc
                            or not _is_allowed_qr_host(next_parts.hostname or "")
                        ):
                            return None
                        cur_url = next_url
                        continue
                    if r.status != 200:
                        return None
                    body = await read_bounded_response(r, QR_MAX_BYTES)
                    if not body or len(body) > QR_MAX_BYTES:
                        return None
                    r_hdrs = getattr(r, "headers", None) or {}
                    ctype = (r_hdrs.get("Content-Type") or "image/png").split(";")[0].strip()
                    if not ctype.startswith("image/"):
                        return None
                    return f"data:{ctype};base64,{base64.b64encode(body).decode()}"
            return None

    return fetch


from .cloud_domains import (  # noqa: E402
    CloudAuthOAuthMixin,
    CloudKeysSyncMixin,
    CloudRoomMetadataMixin,
    bind_cloud_module,
)


_load_split_part('_cloud_cloudaccountmanager_1_1', globals())
class CloudAccountManager(_CloudAccountManagerSplitMixin1, CloudRoomMetadataMixin,
    CloudKeysSyncMixin,
    CloudAuthOAuthMixin,):
    def __init__(
        self,
        hass: Any,
        *,
        entry_id: str = "",
        store_factory: Callable[[str], Any] | None = None,
        login_factory: Callable[[str, Any], Any] = _default_login_manager,
        sync: Callable[[Any, str], Awaitable[Any]] = _default_sync,
        restore: Callable[[str, Any], Any] | None = _default_restore,
        fetch_qr: Callable[[str], Awaitable[str | None]] | None = None,
        manual_bindkeys: Callable[[], Mapping[str, str]] | None = None,
        client_id: str = "",
    ) -> None:
        self.hass = hass
        self.entry_id = str(entry_id or "")
        self._coord = _resolve_cloud_coordinator(hass, self.entry_id)
        #: persistent install id (entry options ``central_client_id``): the hub MQTT client
        #: id and the input of the central cert CN. Never regenerated per run.
        self.client_id = str(client_id or "")
        self._renewer: Any = None
        self.cert_listeners: list[Callable[[], Any]] = []
        if store_factory is None:
            from homeassistant.helpers.storage import Store

            def store_factory(key: str) -> Any:
                return Store(hass, STORE_VERSION, key, private=True)

        self._snap_store = store_factory(SNAPSHOT_KEY)
        self.token_store = StoreTokenStore(store_factory(TOKEN_KEY))
        self._legacy_token_store = StoreTokenStore(store_factory(LEGACY_BACKUP_TOKEN_KEY))
        self._login_factory = login_factory
        self._sync = sync
        self._init_sync = sync
        self._sync_accepts_client_id = _accepts_kw(sync, "client_id")
        self._sync_accepts_want_cert = _accepts_kw(sync, "want_central_cert")
        self._sync_accepts_known_bks = _accepts_kw(sync, "known_bindkeys")
        self._sync_accepts_known_dids = _accepts_kw(sync, "known_dids")
        self._sync_accepts_bk_dids = _accepts_kw(sync, "bindkey_dids")
        self._restore = restore
        self._init_restore = restore
        self._restore_accepts_3 = _restore_accepts_token_data(restore) if restore is not None else False
        self._fetch_qr = fetch_qr
        self._manual_bindkeys = manual_bindkeys or dict
        self.data: dict[str, Any] = {}
        self._saved_sig: str | None = None
        self._confirmed_sig: str | None = None
        self._dirty_gen: int = 0
        self._devices_cache: tuple[Any, Any, int, tuple[Any, ...]] | None = None
        self._dev_index_cache: tuple[Any, int, dict[str, dict[str, Any]]] | None = None
        self._cert_exp_cache: tuple[Any, float | None] | None = None
        self._delay_save_armed = False
        self._dirty_snapshot = False
        self._coalesced_save_task: asyncio.Task[None] | None = None
        self._logged_out_marker = False
        self._closed = False
        self.api: Any = None
        self._keys: Any = None
        self._allow_session: bool = True
        self._logins: dict[str, tuple[Any, str]] = {}    # flow id -> (manager, region)
        self._oauth_webhooks: dict[str, str] = {}        # flow id -> webhook id
        self._syncing: dict[str, tuple[str, asyncio.Future[dict[str, Any]]]] = {}
        self._done: dict[str, dict[str, Any]] = {}
        self._pending_removed_dids: list[str] = []
        self.on_oauth_webhook_done: Callable[[], Any] | None = None
        # set by the runtime: called once per failure streak when the session is rejected
        self.on_auth_error: Callable[[BaseException], None] | None = None
        self.on_auth_ok: Callable[[], None] | None = None
        self.auth_failed = False
        self._live = LiveCloudApi(self)


bind_cloud_module(
    _sys.modules[__name__],
    CloudRoomMetadataMixin,
    CloudKeysSyncMixin,
    CloudAuthOAuthMixin,
)
