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

import asyncio
import contextlib
import hashlib
import inspect
import logging
import re
import secrets
import time
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping
from typing import Any

from unihome.net.engine import read_bounded_response
from unihome.net.jsonwire import dumps_bytes as _json_dumps_bytes, loads as _json_loads

from .._util import accepts_kw as _accepts_kw
from .._util import close_obj as _close_obj
from ..const import DOMAIN
from .redact import MASK, mask_middle

_LOG = logging.getLogger(__name__)


class _LazyKeyProvider:
    """Lazy ``KeyProvider`` deferring ``unihome.ble.adapter`` import until keys exist."""

    __slots__ = ("_has_candidates", "_inner", "_load_entries")

    def __init__(
        self,
        load_entries: Callable[[], list[Any]],
        has_candidates: Callable[[], bool],
    ) -> None:
        self._load_entries = load_entries
        self._has_candidates = has_candidates
        self._inner: Any = None

    def _ensure(self) -> Any:
        if self._inner is None and self._has_candidates():
            from unihome.ble.adapter import CachedKeyProvider

            self._inner = CachedKeyProvider(self._load_entries())
        return self._inner

    def replace(self, entries: Iterable[Any]) -> None:
        items = list(entries)
        if not items and self._inner is None:
            return
        if self._inner is None:
            from unihome.ble.adapter import CachedKeyProvider

            self._inner = CachedKeyProvider(items)
        else:
            self._inner.replace(items)

    def lookup(self, mac: str) -> Any:
        inner = self._ensure()
        return inner.lookup(mac) if inner is not None else None

    def __len__(self) -> int:
        inner = self._ensure()
        return len(inner) if inner is not None else 0


def _active_xiaomi_home_entries(hass: Any) -> list[Any]:
    """Return enabled ``xiaomi_home`` config entries (empty when disabled/absent)."""
    mgr = getattr(hass, "config_entries", None)
    fn = getattr(mgr, "async_entries", None) if mgr is not None else None
    if not callable(fn):
        return []
    try:
        return [e for e in fn("xiaomi_home") if getattr(e, "disabled_by", None) is None]
    except Exception:
        return []


def _active_xiaomi_home_client_ids(hass: Any) -> set[str]:
    """Return virtual_did values used by active ``xiaomi_home`` entries."""
    ids: set[str] = set()
    for entry in _active_xiaomi_home_entries(hass):
        data = getattr(entry, "data", None)
        if isinstance(data, Mapping):
            vid = str(data.get("virtual_did") or "").strip()
            if vid:
                ids.add(vid)
    return ids

SNAPSHOT_KEY = "unihome.cloud_account"
TOKEN_KEY = "unihome.cloud_token"
STORE_VERSION = 1
QR_MAX_BYTES = 256 * 1024
_STALE_SNAPSHOT = object()
QR_TIMEOUT_S = 10.0
MAX_ACTIVE_LOGINS = 16
MAX_DONE_LOGINS = 32
_MISSING = object()

_DEVICE_FIELDS = ("did", "model", "name", "ip", "token", "mac", "parent_did", "protocol", "urn")


def _row_protocol(row: Mapping[str, Any], infer_fn: Callable[..., str]) -> str:
    raw_extra = row.get("extra")
    pid = raw_extra.get("pid") if isinstance(raw_extra, Mapping) else row.get("pid")
    return infer_fn(
        did=str(row["did"]),
        urn=str(row.get("urn") or ""),
        model=str(row.get("model") or ""),
        explicit=str(row.get("protocol") or ""),
        ip=row.get("ip") or None,
        pid=pid,
    )


class LoginError(Exception):
    """Readable, secret-free login failure for the panel."""


def is_auth_error(exc: BaseException | None) -> bool:
    """True when ``exc`` (or anything in its cause chain) says the cloud session is dead.

    The router wraps transport errors, so the chain is walked. Matching is by class name as
    well, so a stack built without the cloud package still classifies correctly."""
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        for cls in type(exc).__mro__:
            if cls.__name__ in ("AuthError", "TwoFactorRequired"):
                return True
        exc = exc.__cause__ or exc.__context__
    return False


class LiveCloudApi:
    """The API object handed to cloud transports: always the account's *current* session.

    After a reauth the account holds a new session and every transport sees it through
    this object, so cloud paths resume without rebuilding the stack.

    Coroutine methods report an auth failure to the account before re-raising it."""

    __slots__ = ("_account", "_on_http_rtt", "_wrap_cache")

    def __init__(self, account: CloudAccountManager) -> None:
        object.__setattr__(self, "_account", account)
        object.__setattr__(self, "_on_http_rtt", None)
        object.__setattr__(self, "_wrap_cache", {})

    def __setattr__(self, name: str, value: Any) -> None:
        if name == "on_http_rtt":
            object.__setattr__(self, "_on_http_rtt", value)
            api = self._account.api
            if api is not None:
                with contextlib.suppress(AttributeError, TypeError):
                    api.on_http_rtt = value
            return
        object.__setattr__(self, name, value)

    def __getattr__(self, name: str) -> Any:
        if name == "on_http_rtt":
            return object.__getattribute__(self, "_on_http_rtt")
        api = self._account.api
        if api is None:
            raise AttributeError(name)
        rtt_cb = object.__getattribute__(self, "_on_http_rtt")
        if rtt_cb is not None and getattr(api, "on_http_rtt", None) is not rtt_cb:
            with contextlib.suppress(AttributeError, TypeError):
                api.on_http_rtt = rtt_cb
        cache = object.__getattribute__(self, "_wrap_cache")
        cached = cache.get(name)
        if cached is not None and cached[0] is api:
            return cached[1]
        attr = getattr(api, name)
        if not inspect.iscoroutinefunction(attr):
            return attr
        account = self._account

        async def call(*args: Any, **kwargs: Any) -> Any:
            try:
                return await attr(*args, **kwargs)
            except Exception as exc:
                if is_auth_error(exc) and account.api is api:
                    account.report_auth_error(exc)
                raise

        cache[name] = (api, call)
        return call

    async def open(self) -> None:
        api = self._account.api
        if api is None:
            return
        rtt_cb = object.__getattribute__(self, "_on_http_rtt")
        if rtt_cb is not None and getattr(api, "on_http_rtt", None) is not rtt_cb:
            with contextlib.suppress(AttributeError, TypeError):
                api.on_http_rtt = rtt_cb
        fn = getattr(api, "open", None)
        if callable(fn):
            await fn()

    async def close(self) -> None:
        api = self._account.api
        if api is None:
            return
        fn = getattr(api, "close", None)
        if callable(fn):
            await fn()

    def __repr__(self) -> str:
        return "LiveCloudApi(<session>)"


class StoreTokenStore:
    """:class:`unihome.transports.cloud.TokenStore` on top of an HA ``Store``."""

    __slots__ = ("_last", "_store")

    def __init__(self, store: Any) -> None:
        self._store = store
        self._last: dict[str, Any] | None = None

    async def load(self) -> dict[str, Any] | None:
        data = await self._store.async_load()
        if data:
            out = dict(data)
            self._last = dict(out)
            return out
        self._last = None
        return None

    async def save(self, data: dict[str, Any]) -> None:
        copy = dict(data)
        if self._last == copy:
            return
        await self._store.async_save(copy)
        self._last = dict(copy)

    async def clear(self) -> None:
        self._last = None
        remove = getattr(self._store, "async_remove", None)
        if callable(remove):
            await remove()
        else:
            await self._store.async_save({})

    def __repr__(self) -> str:
        return "StoreTokenStore(<private>)"


_VOLATILE_SNAPSHOT_KEYS = frozenset({"fetched_at", "warnings"})


def _sorted_rows_by_key(rows: Any, key_field: str) -> Any:
    if not isinstance(rows, list):
        return rows
    return sorted(
        rows,
        key=lambda r: str(r.get(key_field) or "") if isinstance(r, Mapping) else str(r),
    )


def _canon_homes_for_sig(homes: Any) -> Any:
    if not isinstance(homes, list):
        return homes
    out = []
    for h in _sorted_rows_by_key(homes, "id"):
        if isinstance(h, Mapping) and isinstance(h.get("rooms"), list):
            h_copy = dict(h)
            h_copy["rooms"] = _sorted_rows_by_key(h["rooms"], "id")
            out.append(h_copy)
        else:
            out.append(h)
    return out


def _snapshot_sig(data: Mapping[str, Any]) -> str:
    payload: dict[str, Any] = {}
    for k, v in data.items():
        if k in _VOLATILE_SNAPSHOT_KEYS:
            continue
        if k == "devices":
            payload[k] = _sorted_rows_by_key(v, "did")
        elif k == "scenes":
            payload[k] = _sorted_rows_by_key(v, "id")
        elif k == "homes":
            payload[k] = _canon_homes_for_sig(v)
        else:
            payload[k] = v
    raw_bytes = _json_dumps_bytes(payload, sort_keys=True, default=str)
    return hashlib.sha256(raw_bytes).hexdigest()[:32]


def snapshot_to_dict(snap: Any) -> dict[str, Any]:
    """AccountSnapshot -> JSON-able dict for the private store."""
    rooms: dict[str, tuple[str, str, str, str]] = {}
    for home in getattr(snap, "homes", None) or ():
        hname = str(getattr(home, "name", "") or "")
        hid = str(getattr(home, "id", "") or "")
        if hname or hid:
            for did in getattr(home, "dids", None) or ():
                rooms[did] = ("", hname, "", hid)
        for room in getattr(home, "rooms", None) or ():
            rname = str(getattr(room, "name", "") or "")
            rid = str(getattr(room, "id", "") or "")
            for did in getattr(room, "dids", None) or ():
                rooms[did] = (rname, hname, rid, hid)
    tokens = dict(getattr(snap, "miio_tokens", None) or {})
    devices = []
    for d in getattr(snap, "devices", None) or ():
        row: dict[str, Any] = {}
        for f in _DEVICE_FIELDS:
            val = getattr(d, f, None)
            if val not in (None, ""):
                row[f] = val
        if "token" not in row:
            tok = tokens.get(d.did)
            if tok:
                row["token"] = tok
        room = rooms.get(d.did)
        if room:
            if room[0]:
                row["room"] = room[0]
            if room[1]:
                row["home"] = room[1]
            if room[2]:
                row["room_id"] = room[2]
            if room[3]:
                row["home_id"] = room[3]
        fw = cloud_fw_version(extra_map := getattr(d, "extra", None))
        if fw:
            row["fw_version"] = fw
        sub_id = _parse_subclass_id(extra_map.get("subclass_id") if isinstance(extra_map, Mapping) else None)
        if sub_id is not None:
            row["subclass_id"] = sub_id
        clean_splits = _clean_split_names(
            extra_map.get("split_names") if isinstance(extra_map, Mapping) else None,
            str_keys=True,
        )
        if clean_splits:
            row["split_names"] = clean_splits
        devices.append(row)
    cert = getattr(snap, "central_cert", None)
    central = None
    if cert is not None:
        key = cert.key_pem.decode() if isinstance(cert.key_pem, bytes) else str(cert.key_pem)
        central = {"cn": cert.cn, "cert_pem": str(cert.cert_pem), "key_pem": key}
        ca_pem = str(getattr(cert, "ca_pem", "") or "")
        if ca_pem:
            central["ca_pem"] = ca_pem
        cid = str(getattr(cert, "client_id", "") or "")
        if cid:
            central["client_id"] = cid
    scenes = []
    for s in getattr(snap, "scenes", None) or ():
        sid = str(getattr(s, "id", "") or "").strip()
        sname = str(getattr(s, "name", "") or "").strip()
        if sid and sname:
            srow: dict[str, Any] = {"id": sid, "name": sname[:120]}
            home_id = str(getattr(s, "home_id", "") or "").strip()
            if home_id:
                srow["home_id"] = home_id
            icon = str(getattr(s, "icon", "") or "").strip()
            if icon:
                srow["icon"] = icon
            scenes.append(srow)
    from unihome.ble.mibeacon import is_placeholder_bindkey

    homes = [
        {
            "id": str(h.id),
            "name": str(h.name),
            **({"uid": str(h.uid)} if getattr(h, "uid", "") else {}),
            "rooms": [
                {"id": str(r.id), "name": str(r.name)}
                for r in (getattr(h, "rooms", None) or ())
                if getattr(r, "name", "")
            ],
        }
        for h in (getattr(snap, "homes", None) or ())
        if getattr(h, "id", "") or getattr(h, "name", "")
    ]
    return {
        "region": getattr(snap, "region", "cn"),
        "auth_style": getattr(snap, "auth_style", ""),
        "user_id": str(getattr(snap, "user_id", "") or ""),
        "homes": homes,
        "devices": devices,
        "scenes": scenes,
        "bindkeys": {
            str(k): str(v)
            for k, v in (getattr(snap, "ble_bindkeys", None) or {}).items()
            if v and not is_placeholder_bindkey(str(v))
        },
        "central": central,
        "warnings": [str(w)[:200] for w in getattr(snap, "warnings", None) or ()][:50],
        "fetched_at": float(getattr(snap, "fetched_at", 0) or time.time()),
    }


def cloud_fw_version(extra: Any) -> str:
    """Firmware version from a cloud device-list row (``extra.fw_version``)."""
    if not isinstance(extra, Mapping):
        return ""
    inner = extra.get("extra")
    for src in (inner if isinstance(inner, Mapping) else {}, extra):
        v = src.get("fw_version")
        if v:
            return str(v)[:64]
    return ""


_WEBHOOK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")


def _new_oauth_webhook_id() -> str:
    return str(secrets.randbits(63) | (1 << 62))


def _extract_oauth_webhook_id(auth_url: str) -> str:
    if not auth_url:
        return ""
    from urllib.parse import parse_qs, urlsplit

    qs = parse_qs(urlsplit(auth_url).query)
    redir = str((qs.get("redirect_uri") or [""])[0]).strip()
    if not redir:
        return ""
    path = urlsplit(redir).path
    prefix = "/api/webhook/"
    if not path.startswith(prefix):
        return ""
    wid = path[len(prefix):].strip("/")
    return wid if _WEBHOOK_ID_RE.match(wid) else ""


def _oauth_callback_html(ok: bool, error: str = "") -> str:
    import html

    title = "UniHome 授权成功" if ok else "UniHome 授权未完成"
    color = "#16a34a" if ok else "#dc2626"
    msg = (
        "已完成米家 OAuth 登录并同步设备与中枢证书，请关闭此页面返回 Home Assistant。"
        if ok
        else f"授权校验未通过（{html.escape(error or 'invalid callback')}），请返回 UniHome 重新点击「OAuth 登录」。"
    )
    return (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{title}</title></head><body style='font-family:system-ui,sans-serif;"
        "display:flex;min-height:100vh;margin:0;align-items:center;justify-content:center;background:#f8fafc'>"
        "<div style='max-width:440px;padding:28px 32px;border-radius:16px;background:#fff;"
        "box-shadow:0 8px 30px rgba(15,23,42,.08);text-align:center'>"
        f"<h2 style='margin:0 0 12px;color:{color}'>{title}</h2>"
        f"<p style='margin:0 0 20px;color:#334155;line-height:1.6'>{msg}</p>"
        "<button onclick='window.close()' style='padding:8px 20px;border-radius:8px;border:1px solid #cbd5e1;"
        "background:#f1f5f9;cursor:pointer;font-size:14px'>关闭页面</button></div></body></html>"
    )


def _default_login_manager(region: str, token_store: Any) -> Any:
    from ..migration.import_xh import DEFAULT_HA_OAUTH_CLIENT_ID, DEFAULT_HA_OAUTH_REDIRECT
    from unihome.transports.cloud import CloudEndpoints, LegacyAuth, LoginManager, OAuthClient

    endpoints = CloudEndpoints.for_region(region)
    base = DEFAULT_HA_OAUTH_REDIRECT.rstrip("/")
    return LoginManager(
        make_legacy=lambda: LegacyAuth(endpoints, token_store),
        make_oauth=lambda: OAuthClient(
            endpoints,
            token_store,
            client_id=DEFAULT_HA_OAUTH_CLIENT_ID,
            redirect_uri=f"{base}/api/webhook/{_new_oauth_webhook_id()}",
        ),
    )


async def _default_sync(
    api: Any,
    region: str,
    client_id: str = "",
    want_central_cert: bool = True,
    known_bindkeys: Mapping[str, str] | None = None,
    known_dids: Collection[str] | None = None,
    bindkey_dids: Iterable[str] | None = None,
) -> Any:
    from unihome.transports.cloud import sync_account

    kw: dict[str, Any] = {"want_central_cert": want_central_cert}
    if client_id:
        kw["device_id"] = client_id
    if known_bindkeys is not None:
        kw["known_bindkeys"] = known_bindkeys
    if known_dids is not None:
        kw["known_dids"] = known_dids
    if bindkey_dids is not None:
        kw["bindkey_dids"] = bindkey_dids
    return await sync_account(api, region=region, **kw)


def _default_restore(region: str, token_store: Any, token_data: Mapping[str, Any] | None = None) -> Any:
    """API object from a saved session token (OAuth2 or legacy). No network until the first request."""
    from unihome.transports.cloud import CloudEndpoints, LegacyApi, LegacyAuth, OAuthApi, OAuthClient

    ep = CloudEndpoints.for_region(region)
    if isinstance(token_data, Mapping) and token_data.get("kind") == "oauth":
        from ..migration.import_xh import DEFAULT_HA_OAUTH_CLIENT_ID, DEFAULT_HA_OAUTH_REDIRECT

        client = OAuthClient(
            ep,
            token_store,
            client_id=str(token_data.get("client_id") or DEFAULT_HA_OAUTH_CLIENT_ID),
            redirect_uri=str(token_data.get("redirect_uri") or DEFAULT_HA_OAUTH_REDIRECT),
            device_id=str(token_data.get("device_id") or "") or None,
        )
        return OAuthApi(client)
    return LegacyApi(LegacyAuth(ep, token_store))


def _restore_accepts_token_data(fn: Any) -> bool:
    try:
        params = list(inspect.signature(fn).parameters.values())
    except (TypeError, ValueError):
        return False
    has_var = any(p.kind is p.VAR_POSITIONAL for p in params)
    pos = [p for p in params if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    return has_var or len(pos) >= 3


def _call_restore(
    fn: Any,
    region: str,
    token_store: Any,
    token_data: Mapping[str, Any] | None,
    *,
    accepts_3: bool | None = None,
) -> Any:
    wants_3 = _restore_accepts_token_data(fn) if accepts_3 is None else accepts_3
    if wants_3:
        return fn(region, token_store, token_data)
    return fn(region, token_store)


class _CloudSyncCoordinator:
    """Entry-scoped session epoch, snapshot version, and incremental singleflight coordinator."""

    __slots__ = ("commit_lock", "inflight_inc", "session_epoch", "snapshot_version")

    def __init__(self) -> None:
        self.session_epoch: int = 0
        self.snapshot_version: int = 0
        self.commit_lock = asyncio.Lock()
        self.inflight_inc: dict[tuple[Any, ...], asyncio.Task[dict[str, Any]]] = {}


def _resolve_cloud_coordinator(hass: Any, entry_id: str) -> _CloudSyncCoordinator:
    eid = str(entry_id or "").strip()
    if eid and hass is not None and isinstance(getattr(hass, "data", None), dict):
        coords = hass.data.setdefault(DOMAIN, {}).setdefault("_cloud_coords", {})
        if isinstance(coords, dict):
            coord = coords.get(eid)
            if isinstance(coord, _CloudSyncCoordinator):
                return coord
            coord = _CloudSyncCoordinator()
            coords[eid] = coord
            return coord
    return _CloudSyncCoordinator()


class CloudAccountManager:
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

    # ---------------------------------------------------------------- persistence

    def _invalidate_session(self, *, bump_version: bool = True) -> int:
        self._coord.session_epoch += 1
        if bump_version:
            self._coord.snapshot_version += 1
        self._coord.inflight_inc.clear()
        return self._coord.session_epoch

    def _cancel_pending_save(self) -> None:
        self._delay_save_armed = False
        task = self._coalesced_save_task
        if task is not None and not task.done():
            task.cancel()
        self._coalesced_save_task = None

    def _materialize_delayed_save(self) -> dict[str, Any]:
        self._delay_save_armed = False
        self._dirty_snapshot = False
        if self._logged_out_marker:
            return {"logged_out": True}
        # Do not mark _saved_sig as confirmed persisted here: HA Store calls data_func
        # before disk I/O and swallows WriteError internally.
        return self.data

    async def _run_coalesced_save(self) -> None:
        try:
            await asyncio.sleep(0)
            if self._closed or self._logged_out_marker:
                return
            store = getattr(self, "_snap_store", None)
            if store is None:
                return
            sig = _snapshot_sig(self.data)
            if self._confirmed_sig is not None and sig == self._confirmed_sig:
                self._saved_sig = sig
                self._dirty_snapshot = False
                return
            save_gen = self._dirty_gen
            await store.async_save(self.data)
            if not self._logged_out_marker and self._dirty_gen == save_gen:
                self._saved_sig = sig
                self._confirmed_sig = sig
                self._dirty_snapshot = False
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._dirty_snapshot = True
            _LOG.warning("deferred cloud snapshot save failed: %s", type(exc).__name__)
        finally:
            if self._coalesced_save_task is asyncio.current_task():
                self._coalesced_save_task = None

    async def async_flush_snapshot(self) -> None:
        """Flush any deferred room-override snapshot save immediately."""
        if self._logged_out_marker or self._closed:
            return
        if (
            self._confirmed_sig is not None
            and _snapshot_sig(self.data) == self._confirmed_sig
        ):
            self._cancel_pending_save()
            self._saved_sig = self._confirmed_sig
            self._dirty_snapshot = False
            return
        was_delay_armed = self._delay_save_armed
        was_dirty = self._dirty_snapshot
        if not (
            self._coalesced_save_task is not None
            or was_delay_armed
            or was_dirty
        ):
            return
        await self._async_save_snapshot(force=was_delay_armed and self._confirmed_sig is None)

    async def _async_save_snapshot(self, *, force: bool = False, delay_s: float = 0.0) -> None:
        store = getattr(self, "_snap_store", None)
        if store is None or self._logged_out_marker:
            return
        if delay_s > 0.0:
            if self._delay_save_armed and not force:
                return
            if not force and self._confirmed_sig is not None:
                if _snapshot_sig(self.data) == self._confirmed_sig:
                    self._saved_sig = self._confirmed_sig
                    self._dirty_snapshot = False
                    return
            self._saved_sig = None
            self._dirty_snapshot = True
            self._dirty_gen += 1
            delay_fn = getattr(store, "async_delay_save", None)
            if callable(delay_fn):
                try:
                    self._delay_save_armed = True
                    delay_fn(self._materialize_delayed_save, delay_s)
                    return
                except Exception as exc:
                    self._delay_save_armed = False
                    _LOG.warning("cloud snapshot delay_save arm failed: %s", type(exc).__name__)
            task = self._coalesced_save_task
            if task is None or task.done():
                with contextlib.suppress(RuntimeError):
                    self._coalesced_save_task = asyncio.create_task(self._run_coalesced_save())
                    return
            else:
                return
        self._cancel_pending_save()
        sig = _snapshot_sig(self.data)
        if not force and self._confirmed_sig is not None and sig == self._confirmed_sig:
            self._saved_sig = sig
            self._dirty_snapshot = False
            return
        self._dirty_gen += 1
        save_gen = self._dirty_gen
        try:
            await store.async_save(self.data)
        except Exception:
            self._dirty_snapshot = True
            raise
        if self._dirty_gen == save_gen:
            self._saved_sig = sig
            self._confirmed_sig = sig
            self._dirty_snapshot = False

    async def async_load(self, *, auto_import: bool = True, allow_session: bool = True) -> None:
        self._closed = False
        self._allow_session = bool(allow_session)
        if not allow_session:
            self._invalidate_session()
        raw = dict(await self._snap_store.async_load() or {})
        logged_out = bool(raw.get("logged_out"))
        self._devices_cache = None
        self._dev_index_cache = None
        self._cert_exp_cache = None
        if logged_out and not raw.get("devices") and not raw.get("user_id") and not raw.get("auth_style"):
            self.data = {}
            self._saved_sig = None
            self._confirmed_sig = None
            self._dirty_snapshot = False
            self._logged_out_marker = True
        else:
            self.data = raw
            sig = _snapshot_sig(self.data) if raw else None
            self._saved_sig = sig
            self._confirmed_sig = sig
            self._dirty_snapshot = False
            self._logged_out_marker = False
        if not allow_session:
            old, self.api = self.api, None
            if old is not None:
                await _close_obj(old)
            self._refresh_keys()
            self._cert_renewed()
            return
        tok = await self.token_store.load()
        if self.data and self.api is None and self._restore is not None and tok:
            try:
                acc3 = self._restore_accepts_3 if self._restore is self._init_restore else None
                self.api = _call_restore(
                    self._restore,
                    self.data.get("region", "cn"),
                    self.token_store,
                    tok,
                    accepts_3=acc3,
                )
            except Exception as exc:
                _LOG.warning("cloud session could not be restored: %s", type(exc).__name__)
        if auto_import and not logged_out and not self.data and self.api is None and self.hass is not None:
            await self.async_import_xiaomi_home()
        if self.data and self.hass is not None:
            await self._dedupe_active_xiaomi_home_identity()
        self._refresh_keys()
        self._cert_renewed()

    async def _dedupe_active_xiaomi_home_identity(self) -> None:
        """Rotate client_id & cert if they collide with an active ``xiaomi_home`` integration."""
        if not self._allow_session:
            return
        active_ids = _active_xiaomi_home_client_ids(self.hass)
        if not active_ids:
            return
        cur_central = self.data.get("central") if isinstance(self.data.get("central"), dict) else None
        cur_central_cid = str((cur_central or {}).get("client_id") or "")
        if self.client_id not in active_ids and cur_central_cid not in active_ids:
            return
        from unihome.transports.cloud.account import new_client_id

        _LOG.warning(
            "Rotating UniHome central client_id to avoid MQTT kick-off conflict with active xiaomi_home"
        )
        new_cid = new_client_id()
        while new_cid in active_ids:
            new_cid = new_client_id()
        self.client_id = new_cid
        old_ca = str((cur_central or {}).get("ca_pem") or "")
        self.data["central"] = None
        self._cert_exp_cache = None
        if self.api is not None:
            try:
                if await self._issue_central("xiaomi_home_coexist_dedupe", _persist=False):
                    c = self.data.get("central")
                    if isinstance(c, dict) and not c.get("ca_pem") and old_ca:
                        c["ca_pem"] = old_ca
            except Exception as exc:
                _LOG.warning("central cert rotation after xiaomi_home dedupe failed: %s", type(exc).__name__)
        await self._async_save_snapshot()

    async def async_import_xiaomi_home(
        self,
        *,
        sync: bool = True,
        user_id: str = "",
        region: str = "",
    ) -> bool:
        """Import OAuth credentials & central cert from an existing HA ``xiaomi_home`` install."""
        if self._restore is None:
            return False
        from ..migration.import_xh import async_import_from_ha

        try:
            if user_id or region:
                imported = await async_import_from_ha(self.hass, user_id=user_id, region=region)
            else:
                imported = await async_import_from_ha(self.hass)
        except Exception as exc:
            _LOG.warning("xiaomi_home credential detection failed: %s", type(exc).__name__)
            return False
        if imported is None:
            return False
        tok = imported.token_record()
        acc3 = self._restore_accepts_3 if self._restore is self._init_restore else None
        wants_3 = _restore_accepts_token_data(self._restore) if acc3 is None else acc3
        prev_tok = None
        tok_saved = False
        if not wants_3:
            prev_tok = await self.token_store.load()
            await self.token_store.save(tok)
            tok_saved = True
        try:
            api = _call_restore(self._restore, imported.region, self.token_store, tok, accepts_3=acc3)
        except Exception as exc:
            if tok_saved:
                with contextlib.suppress(Exception):
                    if prev_tok is not None:
                        await self.token_store.save(prev_tok)
                    else:
                        await self.token_store.clear()
            _LOG.warning("imported xiaomi_home session could not be restored: %s", type(exc).__name__)
            return False
        if wants_3:
            prev_tok = await self.token_store.load()
            await self.token_store.save(tok)
            tok_saved = True

        old_client_id = self.client_id
        xh_active = bool(_active_xiaomi_home_entries(self.hass))
        imported_ca = str(imported.central_ca_pem or "")
        if xh_active:
            # Active xiaomi_home keeps its own MQTT virtual_did; mint a separate client_id for UniHome.
            if not self.client_id or self.client_id == imported.central_client_id:
                from unihome.transports.cloud.account import new_client_id

                self.client_id = new_client_id()
            central_rec = None
        else:
            if imported.central_client_id:
                self.client_id = imported.central_client_id
            central_rec = imported.central_record() if imported.central_client_id else None

        target_data: dict[str, Any] = {
            "region": imported.region,
            "auth_style": "oauth",
            "user_id": imported.user_id,
            "devices": [],
            "scenes": [],
            "bindkeys": {},
            "central": central_rec,
            "warnings": [],
            "fetched_at": time.time(),
        }
        if sync:
            from unihome.transports.cloud.account import cert_needs_renewal

            keep_existing = bool(central_rec and not cert_needs_renewal(central_rec.get("cert_pem")))
            try:
                snap = await self._run_sync(api, imported.region, want_central_cert=not keep_existing)
            except Exception as exc:
                _LOG.warning("initial cloud sync after xiaomi_home import failed: %s", type(exc).__name__)
            else:
                merged = snapshot_to_dict(snap)
                if not merged.get("user_id"):
                    merged["user_id"] = imported.user_id
                cur_c = merged.get("central")
                if central_rec is not None:
                    if not cur_c or keep_existing:
                        merged["central"] = central_rec
                    elif not cur_c.get("ca_pem") and central_rec.get("ca_pem"):
                        cur_c["ca_pem"] = central_rec["ca_pem"]
                elif isinstance(cur_c, dict) and not cur_c.get("ca_pem") and imported_ca:
                    cur_c["ca_pem"] = imported_ca
                target_data = merged
        if self._closed:
            self.client_id = old_client_id
            await _close_obj(api)
            if tok_saved:
                with contextlib.suppress(Exception):
                    if prev_tok is not None:
                        await self.token_store.save(prev_tok)
                    else:
                        await self.token_store.clear()
            return False
        await self._commit_snapshot(target_data, new_api=api, allow_session=True)
        _LOG.info("imported Xiaomi cloud credentials from existing HA xiaomi_home (%d device(s))",
                  len(self.data.get("devices") or ()))
        return True

    async def _commit_snapshot(
        self,
        data: dict[str, Any],
        *,
        new_api: Any = _MISSING,
        allow_session: bool | None = None,
        expected_epoch: int | None = None,
        expected_api: Any = _MISSING,
        expected_version: int | None = None,
    ) -> Any:
        old = None
        async with self._coord.commit_lock:
            if expected_epoch is not None and (
                self._closed
                or self._logged_out_marker
                or self._coord.session_epoch != expected_epoch
                or (expected_api is not _MISSING and self.api is not expected_api)
                or not self._allow_session
            ):
                raise LoginError("cloud session changed during sync")
            if expected_version is not None and self._coord.snapshot_version != expected_version:
                return _STALE_SNAPSHOT
            if self._closed:
                return None
            self._cancel_pending_save()
            self._logged_out_marker = False
            old_uid = str((self.data or {}).get("user_id") or "")
            new_uid = str((data or {}).get("user_id") or "")
            account_switched = bool(old_uid and new_uid and old_uid != new_uid)
            api_replaced = new_api is not _MISSING and new_api is not self.api
            self._coord.snapshot_version += 1
            if api_replaced or account_switched:
                self._coord.session_epoch += 1
            self._coord.inflight_inc.clear()
            if allow_session is not None:
                self._allow_session = allow_session
            self.data = data
            self._devices_cache = None
            self._dev_index_cache = None
            self._cert_exp_cache = None
            if new_api is not _MISSING:
                old, self.api = self.api, new_api
            await self._async_save_snapshot()
            self._refresh_keys()
            self._cert_renewed()
            self._auth_restored()
        if old is not None and old is not new_api:
            await _close_obj(old)
        return old

    def report_auth_error(self, exc: BaseException) -> None:
        """Record a rejected cloud session and notify the auth-error listener."""
        if self.auth_failed:
            return
        self.auth_failed = True
        _LOG.warning("cloud session rejected (%s); a new QR login is needed", type(exc).__name__)
        cb = self.on_auth_error
        if cb is not None:
            try:
                cb(exc)
            except Exception:
                _LOG.exception("auth error listener failed")

    def _auth_restored(self) -> None:
        was = self.auth_failed
        self.auth_failed = False
        cb = self.on_auth_ok
        if was and cb is not None:
            try:
                cb()
            except Exception:
                _LOG.exception("auth ok listener failed")

    async def async_mark_logged_out(self) -> None:
        """Persist explicit opt-out / logout so startup skips xiaomi_home auto-import."""
        self._cancel_pending_save()
        self._dirty_snapshot = False
        self._logged_out_marker = True
        self._saved_sig = None
        self._confirmed_sig = None
        await self._snap_store.async_save({"logged_out": True})

    async def async_logout(self) -> None:
        async with self._coord.commit_lock:
            self._invalidate_session()
            self._cancel_pending_save()
            self._logged_out_marker = True
            old = self.api
            self.data, self.api = {}, None
            self._devices_cache = None
            self._dev_index_cache = None
            self._cert_exp_cache = None
            self.auth_failed = False
            self._done.clear()
            self._syncing.clear()
            renewer, self._renewer = self._renewer, None
            await self.async_mark_logged_out()
            await self.token_store.clear()
            self._refresh_keys()
            self._cert_renewed()
        if renewer is not None:
            await renewer.stop()
        await _close_obj(old)

    @property
    def logged_in(self) -> bool:
        return bool(self.data)

    def summary(self) -> dict[str, Any]:
        """Secret-free account summary for the panel / diagnostics."""
        d = self.data
        devs = d.get("devices") or ()
        with_token = 0
        rooms_set: set[str] = set()
        for x in devs:
            if x.get("token"):
                with_token += 1
            room = x.get("room")
            if room:
                rooms_set.add(room)
        return {
            "logged_in": self.logged_in,
            "region": d.get("region"),
            "auth_style": d.get("auth_style"),
            "devices": len(devs),
            "scenes": len(d.get("scenes") or ()),
            "with_token": with_token,
            "bindkeys": len(d.get("bindkeys") or ()),
            "central_cert": bool(d.get("central")),
            "central_cert_expires": self.central_cert_expires(),
            "rooms": sorted(rooms_set),
            "warnings": list(d.get("warnings") or ()),
            "fetched_at": d.get("fetched_at"),
            "user": mask_user(d.get("user_id")),
            "needs_reauth": self.auth_failed,
        }

    # ------------------------------------------------------------------ providers

    def devices(self) -> Iterable[Any]:
        data = self.data
        raw_devs = data.get("devices") or ()
        cache = self._devices_cache
        if (
            cache is not None
            and cache[0] is data
            and cache[1] is raw_devs
            and cache[2] == len(raw_devs)
        ):
            return cache[3]

        from unihome.core.types import DeviceInfo
        from unihome.transports.cloud.api import fold_split_devices, infer_device_protocol

        out = []
        for row in raw_devs:
            if not row.get("did"):
                continue
            extra: dict[str, Any] = {}
            if row.get("room"):
                extra["room"] = row["room"]
            if row.get("room_id"):
                extra["room_id"] = str(row["room_id"])
            if row.get("home"):
                extra["home"] = row["home"]
            if row.get("home_id"):
                extra["home_id"] = str(row["home_id"])
            if row.get("fw_version"):
                extra["cloud_fw_version"] = str(row["fw_version"])
            if (sub_id := _parse_subclass_id(row.get("subclass_id"))) is not None:
                extra["subclass_id"] = sub_id
            splits = _clean_split_names(row.get("split_names"), str_keys=False)
            if splits:
                extra["split_names"] = splits
            did_s = str(row["did"])
            urn_s = str(row.get("urn") or "")
            model_s = str(row.get("model") or "")
            ip_val = row.get("ip") or None
            protocol = _row_protocol(row, infer_device_protocol)
            out.append(DeviceInfo(
                did=did_s, model=model_s, name=str(row.get("name") or ""),
                urn=urn_s, token=row.get("token") or None, ip=ip_val,
                mac=row.get("mac") or None, parent_did=row.get("parent_did") or None,
                protocol=protocol, extra=extra))
        folded = tuple(fold_split_devices(out))
        self._devices_cache = (data, raw_devs, len(raw_devs), folded)
        return folded

    def known_rooms(self) -> list[tuple[str, str]]:
        """Return deduplicated ``(room_name, home_name)`` pairs from Xiaomi homes and devices."""
        seen: set[tuple[str, str]] = set()
        out: list[tuple[str, str]] = []
        for h in self.data.get("homes") or ():
            if not isinstance(h, Mapping):
                continue
            hname = str(h.get("name") or "").strip()
            for r in h.get("rooms") or ():
                rname = str(r.get("name") or "").strip() if isinstance(r, Mapping) else ""
                if rname and (rname, hname) not in seen:
                    seen.add((rname, hname))
                    out.append((rname, hname))
        for d in self.data.get("devices") or ():
            if not isinstance(d, Mapping):
                continue
            rname = str(d.get("room") or "").strip()
            hname = str(d.get("home") or "").strip()
            if rname and (rname, hname) not in seen:
                seen.add((rname, hname))
                out.append((rname, hname))
        return out

    def _device_row_by_did(self) -> dict[str, dict[str, Any]]:
        raw_devs = self.data.get("devices") or ()
        cache = self._dev_index_cache
        if cache is not None and cache[0] is raw_devs and cache[1] == len(raw_devs):
            return cache[2]
        index = {
            str(r["did"]): r
            for r in raw_devs
            if isinstance(r, dict) and r.get("did")
        }
        self._dev_index_cache = (raw_devs, len(raw_devs), index)
        return index

    def _apply_room_override_item(
        self,
        did: str,
        room: str,
        home: str = "",
        *,
        dev_index: Mapping[str, dict[str, Any]] | None = None,
    ) -> tuple[bool, bool]:
        d_str = str(did or "").strip()
        r_str = str(room or "").strip()
        h_str = str(home or "").strip()
        if not d_str or not r_str:
            return False, False
        overrides = self.data.setdefault("room_overrides", {})
        if not isinstance(overrides, dict):
            overrides = {}
            self.data["room_overrides"] = overrides
        cur_ovr = overrides.get(d_str)
        existing_home = str(cur_ovr.get("home") or "").strip() if isinstance(cur_ovr, Mapping) else ""
        eff_home = h_str or existing_home
        changed = (
            not isinstance(cur_ovr, Mapping)
            or cur_ovr.get("room") != r_str
            or cur_ovr.get("home") != eff_home
        )
        if changed:
            overrides[d_str] = {"room": r_str, "home": eff_home}
        row_changed = False
        idx = dev_index if dev_index is not None else self._device_row_by_did()
        row = idx.get(d_str)
        if isinstance(row, dict) and not row.get("room"):
            row["room"] = r_str
            if eff_home and not row.get("home"):
                row["home"] = eff_home
            changed = True
            row_changed = True
        return changed, row_changed

    async def async_record_device_room(self, did: str, room: str, home: str = "") -> None:
        """Persist an inferred room locally for ``did`` while yielding to explicit cloud rooms."""
        async with self._coord.commit_lock:
            if self._logged_out_marker or self._closed:
                return
            changed, row_changed = self._apply_room_override_item(did, room, home)
            if changed:
                self._coord.snapshot_version += 1
            if row_changed:
                self._devices_cache = None
            if changed and getattr(self, "_snap_store", None) is not None:
                with contextlib.suppress(Exception):
                    await self._async_save_snapshot(delay_s=5.0)

    async def async_record_device_rooms(
        self,
        entries: Iterable[tuple[str, str] | tuple[str, str, str]] | Mapping[str, Any],
    ) -> int:
        """Batch-persist inferred rooms locally with a single index scan and coalesced save."""
        async with self._coord.commit_lock:
            if self._logged_out_marker or self._closed:
                return 0
            if isinstance(entries, Mapping):
                raw_items: Iterable[Any] = (
                    (did, val[0], val[1]) if isinstance(val, (tuple, list)) and len(val) >= 2 else (did, val, "")
                    for did, val in entries.items()
                )
            else:
                raw_items = entries
            dev_index = self._device_row_by_did()
            changed_count = 0
            any_row_changed = False
            for item in raw_items:
                if not isinstance(item, (tuple, list)) or len(item) < 2:
                    continue
                did_v = item[0]
                room_v = item[1]
                home_v = item[2] if len(item) >= 3 else ""
                changed, row_changed = self._apply_room_override_item(
                    str(did_v or ""),
                    str(room_v or ""),
                    str(home_v or ""),
                    dev_index=dev_index,
                )
                if changed:
                    changed_count += 1
                if row_changed:
                    any_row_changed = True
            if changed_count:
                self._coord.snapshot_version += 1
            if any_row_changed:
                self._devices_cache = None
            if changed_count and getattr(self, "_snap_store", None) is not None:
                with contextlib.suppress(Exception):
                    await self._async_save_snapshot(delay_s=5.0)
            return changed_count

    async def async_restore_cloud_device_metadata(
        self,
        did: str,
        *,
        name: str = "",
        subclass_id: int | None = None,
    ) -> dict[str, Any]:
        """Restore Mi Home cloud device name and/or ``subclass_id`` via LegacyApi."""
        did_s = str(did or "").strip()
        want_name = str(name or "").strip()
        want_sub = _parse_subclass_id(subclass_id)
        if not did_s or (not want_name and want_sub is None):
            return {"ok": False, "renamed": False, "subclass_restored": False, "reason": "nothing_to_restore"}

        leg_own = False
        api_obj: Any = None
        if getattr(self.api, "style", "") == "legacy" and callable(getattr(self.api, "_call", None)):
            api_obj = self.api
        else:
            api_obj = await self._open_sibling_legacy_api()
            leg_own = api_obj is not None

        if api_obj is None or not callable(getattr(api_obj, "_call", None)):
            return {"ok": False, "renamed": False, "subclass_restored": False, "reason": "legacy_session_required"}

        renamed = False
        subclass_restored = False
        try:
            if want_name:
                for path, body in (
                    ("/v2/device/rename", {"did": did_s, "newName": want_name}),
                    ("/device/rename", {"did": did_s, "newName": want_name}),
                ):
                    with contextlib.suppress(Exception):
                        res = await api_obj._call(path, body)
                        if (
                            isinstance(res, Mapping)
                            and res.get("code") in (0, None)
                            and res.get("result") is not False
                        ):
                            renamed = True
                            break

            if want_sub is not None:
                with contextlib.suppress(Exception):
                    res = await api_obj._call(
                        "/v2/device/set_sub_class",
                        {"did": did_s, "type": "update", "class_id": want_sub},
                    )
                    if (
                        isinstance(res, Mapping)
                        and res.get("code") in (0, None)
                        and res.get("result") is not False
                    ):
                        subclass_restored = True
        finally:
            if leg_own:
                await _close_obj(api_obj)

        if renamed or subclass_restored:
            async with self._coord.commit_lock:
                if not self._closed and not self._logged_out_marker:
                    changed = False
                    row = self._device_row_by_did().get(did_s)
                    if isinstance(row, dict):
                        if renamed and row.get("name") != want_name:
                            row["name"] = want_name
                            changed = True
                        if subclass_restored and want_sub is not None and row.get("subclass_id") != want_sub:
                            row["subclass_id"] = want_sub
                            changed = True
                    if changed:
                        self._coord.snapshot_version += 1
                        self._devices_cache = None
                        if getattr(self, "_snap_store", None) is not None:
                            with contextlib.suppress(Exception):
                                await self._async_save_snapshot(delay_s=2.0)

        return {"ok": renamed or subclass_restored, "renamed": renamed, "subclass_restored": subclass_restored}

    async def async_restore_cloud_device_room(
        self,
        did: str,
        *,
        home_id: str = "",
        room_id: str = "",
        home_name: str = "",
        room_name: str = "",
    ) -> dict[str, Any]:
        """Move ``did`` back to its cloud room via ``POST /homeroom/bind_device_to_room`` and verify via read-back."""
        did_s = str(did or "").strip()
        want_hid = str(home_id or "").strip()
        want_rid = str(room_id or "").strip()
        want_hname = str(home_name or "").strip()
        want_rname = str(room_name or "").strip()
        if not did_s or (not want_rid and not want_rname):
            return {"ok": False, "moved": False, "skipped": False, "reason": "nothing_to_restore"}

        leg_own = False
        api_obj: Any = None
        if getattr(self.api, "style", "") == "legacy" and callable(getattr(self.api, "_call", None)):
            api_obj = self.api
        else:
            api_obj = await self._open_sibling_legacy_api()
            leg_own = api_obj is not None

        if api_obj is None or not callable(getattr(api_obj, "_call", None)):
            return {"ok": False, "moved": False, "skipped": False, "reason": "legacy_session_required"}
        get_homes_fn = getattr(api_obj, "get_homes", None)
        if not callable(get_homes_fn):
            if leg_own:
                await _close_obj(api_obj)
            return {"ok": False, "moved": False, "skipped": False, "reason": "get_homes_unsupported"}

        def _room_memberships(homes_rows: Any) -> list[tuple[str, str]]:
            out: list[tuple[str, str]] = []
            for hm in homes_rows or ():
                if not isinstance(hm, Mapping):
                    continue
                hid = str(hm.get("id") or "").strip()
                for rm in hm.get("roomlist") or ():
                    if not isinstance(rm, Mapping):
                        continue
                    rid = str(rm.get("id") or "").strip()
                    rdids = {str(x).strip() for x in (rm.get("dids") or ())}
                    if did_s in rdids:
                        out.append((hid, rid))
            return out

        try:
            homes_rows = await get_homes_fn()
            current_homes: list[Mapping[str, Any]] = []
            for hm in homes_rows or ():
                if not isinstance(hm, Mapping):
                    continue
                hdids = {str(x).strip() for x in (hm.get("dids") or ())}
                in_room = any(
                    isinstance(rm, Mapping) and did_s in {str(x).strip() for x in (rm.get("dids") or ())}
                    for rm in (hm.get("roomlist") or ())
                )
                if did_s in hdids or in_room:
                    current_homes.append(hm)
            if len(current_homes) != 1:
                return {
                    "ok": False,
                    "moved": False,
                    "skipped": False,
                    "reason": "device_home_ambiguous_or_missing",
                }
            cur_home = current_homes[0]
            cur_hid = str(cur_home.get("id") or "").strip()
            cur_hname = str(cur_home.get("name") or "").strip()
            if want_hid and cur_hid != want_hid:
                return {"ok": False, "moved": False, "skipped": False, "reason": "cross_home_mismatch"}
            if not want_hid and want_hname and cur_hname != want_hname:
                return {"ok": False, "moved": False, "skipped": False, "reason": "cross_home_mismatch"}
            if cur_home.get("shareflag"):
                return {"ok": False, "moved": False, "skipped": False, "reason": "shared_home_not_owner"}
            raw_owner = cur_home.get("uid")
            if isinstance(raw_owner, bool) or raw_owner in (None, ""):
                return {"ok": False, "moved": False, "skipped": False, "reason": "home_owner_missing"}
            try:
                home_owner = int(str(raw_owner).strip())
            except ValueError:
                return {"ok": False, "moved": False, "skipped": False, "reason": "home_owner_missing"}
            if home_owner <= 0:
                return {"ok": False, "moved": False, "skipped": False, "reason": "home_owner_missing"}
            acct_uid = str(self.data.get("user_id") or "").strip()
            if not acct_uid and callable(getattr(api_obj, "account_uid", None)):
                with contextlib.suppress(Exception):
                    acct_uid = str(api_obj.account_uid() or "").strip()
            if not acct_uid:
                return {"ok": False, "moved": False, "skipped": False, "reason": "account_uid_unverifiable"}
            if acct_uid != str(home_owner):
                return {"ok": False, "moved": False, "skipped": False, "reason": "shared_home_not_owner"}

            roomlist = [r for r in (cur_home.get("roomlist") or ()) if isinstance(r, Mapping)]
            if want_rid:
                matched_rooms = [r for r in roomlist if str(r.get("id") or "").strip() == want_rid]
            else:
                matched_rooms = [r for r in roomlist if str(r.get("name") or "").strip() == want_rname]
            if len(matched_rooms) != 1:
                return {
                    "ok": False,
                    "moved": False,
                    "skipped": False,
                    "reason": "target_room_ambiguous_or_missing",
                }
            target_room = matched_rooms[0]
            target_rid = str(target_room.get("id") or "").strip()
            target_rname = str(target_room.get("name") or "").strip() or want_rname
            if not target_rid:
                return {
                    "ok": False,
                    "moved": False,
                    "skipped": False,
                    "reason": "target_room_ambiguous_or_missing",
                }

            current_rooms = _room_memberships(homes_rows)
            already_in_room = current_rooms == [(cur_hid, target_rid)]
            if not already_in_room:
                bind_res = await api_obj._call(
                    "/homeroom/bind_device_to_room",
                    {"id": target_rid, "did": did_s, "home_owner": home_owner},
                )
                if not isinstance(bind_res, Mapping) or bind_res.get("code") != 0:
                    return {
                        "ok": False,
                        "moved": False,
                        "skipped": False,
                        "reason": "bind_device_to_room_failed",
                        "code": bind_res.get("code") if isinstance(bind_res, Mapping) else None,
                    }

                verify_homes = await get_homes_fn()
                verified_rooms = _room_memberships(verify_homes)
                if verified_rooms != [(cur_hid, target_rid)]:
                    return {
                        "ok": False,
                        "moved": False,
                        "skipped": False,
                        "verified": False,
                        "reason": "readback_mismatch",
                    }
        finally:
            if leg_own:
                await _close_obj(api_obj)

        async with self._coord.commit_lock:
            if not self._closed and not self._logged_out_marker:
                changed = False
                row = self._device_row_by_did().get(did_s)
                if isinstance(row, dict):
                    if target_rname and row.get("room") != target_rname:
                        row["room"] = target_rname
                        changed = True
                    if row.get("room_id") != target_rid:
                        row["room_id"] = target_rid
                        changed = True
                    if cur_hname and row.get("home") != cur_hname:
                        row["home"] = cur_hname
                        changed = True
                    if row.get("home_id") != cur_hid:
                        row["home_id"] = cur_hid
                        changed = True
                if changed:
                    self._coord.snapshot_version += 1
                    self._devices_cache = None
                    if getattr(self, "_snap_store", None) is not None:
                        with contextlib.suppress(Exception):
                            await self._async_save_snapshot(delay_s=2.0)
        if already_in_room:
            return {
                "ok": True,
                "moved": False,
                "skipped": True,
                "verified": True,
                "home_id": cur_hid,
                "room_id": target_rid,
                "room_name": target_rname,
                "reason": "already_in_target_room",
            }
        return {
            "ok": True,
            "moved": True,
            "skipped": False,
            "verified": True,
            "home_id": cur_hid,
            "room_id": target_rid,
            "room_name": target_rname,
        }

    def cloud(self) -> Mapping[str, Any] | None:
        if self.api is None:
            return None
        oauth = getattr(self.api, "auth", None) if getattr(self.api, "style", "") == "oauth" else None
        seed = self.client_id
        if not seed:
            seed = getattr(self, "_mqtt_seed", "")
            if not seed:
                seed = secrets.token_hex(16)
                self._mqtt_seed = seed
        mqtt_uuid = hashlib.sha256(f"unihome-cloud-mqtt:{seed}".encode()).hexdigest()[:32]
        return {
            "api": self._live,
            "oauth": oauth,
            "mqtt_client_uuid": mqtt_uuid,
            "on_auth_error": self.report_auth_error,
            "region": self.data.get("region", "cn"),
        }

    def central_cert(self) -> Any | None:
        c = self.data.get("central") or {}
        if not c.get("cert_pem") or not c.get("key_pem"):
            return None      # CA can come from options, local file, or TOFU pin via PinningCertProvider
        from unihome.transports.central_mips import CertBundle

        # the MQTT client id is the install id the CN was built from (never the CN)
        return CertBundle(ca_pem=str(c.get("ca_pem") or "").encode(), cert_pem=c["cert_pem"].encode(),
                          key_pem=c["key_pem"].encode(),
                          client_id=str(c.get("client_id") or self.client_id or ""))

    # -------------------------------------------------------- central cert renewal

    def central_cert_expires(self) -> float | None:
        pem = (self.data.get("central") or {}).get("cert_pem")
        cache = self._cert_exp_cache
        if cache is not None and cache[0] == pem:
            return cache[1]
        from unihome.transports.central_mips.renew import cert_not_after

        exp = cert_not_after(pem)
        self._cert_exp_cache = (pem, exp)
        return exp

    def _central_pem(self) -> str | None:
        c = self.data.get("central") or {}
        if not c.get("cert_pem"):
            return None
        if self.client_id:
            if not c.get("client_id") or c["client_id"] != self.client_id:
                return "-"   # issued for another or unknown install id: unreadable on purpose -> renew now
            cn = str(c.get("cn") or "")
            parts = cn.split(".")
            if len(parts) >= 4 and parts[0] == "mips" and len(parts[2]) == 40:
                expected = hashlib.sha1(self.client_id.encode("utf-8")).hexdigest()
                if parts[2].lower() != expected:
                    return "-"
        return c["cert_pem"]

    async def _issue_central(self, reason: str, *, _persist: bool = True) -> bool:
        from unihome.transports.cloud.account import issue_central_cert

        if self.api is None or not self.client_id:
            return False
        if getattr(self.api, "style", "oauth") != "oauth":
            return False
        uid = str(self.data.get("user_id") or "")
        if not uid:
            fn = getattr(self.api, "account_uid", None)
            uid = str(fn() if callable(fn) else "")
        if not uid:
            return False
        cert = await issue_central_cert(self.api, uid, self.client_id)
        if cert is None:
            return False
        old = self.data.get("central") or {}
        key = cert.key_pem.decode() if isinstance(cert.key_pem, bytes) else str(cert.key_pem)
        self.data["central"] = {"cn": cert.cn, "cert_pem": str(cert.cert_pem), "key_pem": key,
                                "ca_pem": str(old.get("ca_pem") or ""), "client_id": self.client_id}
        self._cert_exp_cache = None
        if _persist:
            await self._async_save_snapshot()
        return True

    def _cert_renewed(self) -> None:
        for cb in list(self.cert_listeners):
            try:
                cb()
            except Exception:
                _LOG.exception("central cert listener failed")

    def start_cert_renewal(self) -> None:
        """Renew the central cert < 3 days before expiry, or when the hub refuses it."""
        if not self._allow_session:
            return
        from unihome.transports.central_mips.renew import CertRenewer

        if self._renewer is None:
            self._renewer = CertRenewer(current=self._central_pem, issue=self._issue_central,
                                        on_renewed=self._cert_renewed)
        self._renewer.start()

    def report_auth_failure(self) -> bool:
        if self._renewer is None:
            return False
        return self._renewer.report_auth_failure()

    def key_entries(self) -> list[Any]:
        from unihome.ble.adapter import BleKeyInfo
        from unihome.ble.mibeacon import is_placeholder_bindkey
        from unihome.transports.cloud.api import is_ghost_cloud_did

        entries: dict[str, Any] = {}
        keys = self.data.get("bindkeys") or {}
        for row in self.data.get("devices") or ():
            did = str(row.get("did") or "")
            if not did or is_ghost_cloud_did(did):
                continue
            mac, key = row.get("mac"), keys.get(did)
            if not mac:
                continue
            if key and is_placeholder_bindkey(str(key)):
                key = ""
            try:
                mac_u = mac.upper()
                entries[mac_u] = BleKeyInfo.from_hex(mac, key or "", did=did,
                                                      model=row.get("model") or "",
                                                      name=row.get("name") or "")
            except ValueError:
                _LOG.debug("skipping malformed bindkey for one device")
        for mac, key in (self._manual_bindkeys() or {}).items():
            if is_placeholder_bindkey(key):
                continue
            try:
                mac_u = mac.upper()
                prev = entries.get(mac_u)
                kw = {"did": prev.did, "model": prev.model, "name": prev.name} if prev else {}
                entries[mac_u] = BleKeyInfo.from_hex(mac, key, **kw)
            except ValueError:
                _LOG.debug("skipping malformed manual bindkey")
        return list(entries.values())

    def _has_key_candidates(self) -> bool:
        if self.data.get("devices") or self.data.get("bindkeys"):
            return True
        return bool(self._manual_bindkeys())

    def _refresh_keys(self) -> None:
        if self._keys is not None:
            if not self._has_key_candidates() and getattr(self._keys, "_inner", _MISSING) is None:
                return
            self._keys.replace(self.key_entries())

    def key_provider(self) -> Any:
        if self._keys is None:
            self._keys = _LazyKeyProvider(self.key_entries, self._has_key_candidates)
            if self._has_key_candidates():
                self._keys._ensure()
        return self._keys

    # ---------------------------------------------------------------------- login

    def methods(self, region: str = "cn") -> list[str]:
        """Login methods the configured login manager offers (``qr`` always). Cached per region."""
        cache = self.__dict__.setdefault("_methods", {})
        key = (region, self._login_factory)
        if key in cache:
            return list(cache[key])
        try:
            mgr = self._login_factory(region, self.token_store)
            got = getattr(mgr, "methods", None)
            got = got() if callable(got) else got
        except Exception:
            got = None
        out = ["qr"]
        for m in got or ():
            if m in ("qr", "oauth") and m not in out:
                out.append(m)
        cache[key] = tuple(out)
        return out

    def bindkey_source(self, did: str) -> str | None:
        """``"cloud"`` / ``"mesh_cloud"`` when the account sync brought a BLE/Mesh key for ``did``. Never the key."""
        if (self.data.get("bindkeys") or {}).get(did):
            return "cloud"
        raw_mesh = self.data.get("ble_mesh_keys")
        if isinstance(raw_mesh, Mapping):
            entry = raw_mesh.get(did)
            if isinstance(entry, Mapping) and (
                entry.get("net_key") or entry.get("app_key") or entry.get("dev_key") or entry.get("pri_address")
            ):
                return "mesh_cloud"
        return None

    def tokens(self) -> dict[str, str]:
        """did -> miio token from the account sync (for the masked get_token service)."""
        from unihome.transports.cloud.api import is_ghost_cloud_did

        return {
            str(r["did"]): r["token"]
            for r in self.data.get("devices") or ()
            if r.get("did") and not is_ghost_cloud_did(str(r["did"])) and r.get("token")
        }

    def bindkeys(self) -> dict[str, str]:
        """did -> BLE bindkey from the account sync (for the masked get_bindkey service)."""
        from unihome.ble.mibeacon import is_placeholder_bindkey

        return {
            str(k): str(v)
            for k, v in (self.data.get("bindkeys") or {}).items()
            if v and not is_placeholder_bindkey(str(v))
        }

    def ble_mesh_keys(self) -> dict[str, dict[str, Any]]:
        """Return stored cloud BLE Mesh key material (``did -> {net_key, app_key, dev_key, ...}``)."""
        raw = self.data.get("ble_mesh_keys")
        if not isinstance(raw, Mapping):
            return {}
        out: dict[str, dict[str, Any]] = {}
        for k, v in raw.items():
            if not isinstance(v, Mapping):
                continue
            rec = dict(v)
            for kf in ("net_key", "app_key", "dev_key"):
                if isinstance(rec.get(kf), Mapping):
                    khex = _extract_mesh_key_hex(rec[kf])
                    if khex:
                        rec[kf] = khex
                    else:
                        rec.pop(kf, None)
            if rec.get("net_key") and not rec.get("network_id"):
                nid = _mesh_network_id(rec["net_key"])
                if nid:
                    rec["network_id"] = nid
            if rec:
                out[str(k)] = rec
        return out

    async def async_sync_ble_mesh_keys(
        self,
        dids: Iterable[str] | None = None,
        *,
        _persist: bool = True,
        _target_data: dict[str, Any] | None = None,
        _api: Any = None,
    ) -> dict[str, Any]:
        """Sync BLE Mesh control keys from Xiaomi Cloud ``/v2/blemesh/*`` when available."""
        api_obj = self.api if _api is None else _api
        data_obj = self.data if _target_data is None else _target_data
        if api_obj is None:
            return {"ok": False, "reason": "not_logged_in", "count": 0, "dids": []}
        from unihome.ble.mibeacon import is_placeholder_bindkey as _is_ph_bk
        from unihome.transports.cloud.api import infer_device_protocol

        dev_by_did: dict[str, Mapping[str, Any]] = {
            str(r["did"]): r
            for r in (data_obj.get("devices") or ())
            if isinstance(r, Mapping) and r.get("did")
        }

        proto_by_did: dict[str, str] = {}

        def _row_proto(did: str, r: Mapping[str, Any]) -> str:
            proto = proto_by_did.get(did)
            if proto is None:
                proto = _row_protocol(r, infer_device_protocol)
                proto_by_did[did] = proto
            return proto

        wanted_dids: set[str] | None = None
        if dids is not None:
            norm_dids = [d for d in (str(x).strip() for x in dids) if d]
            wanted_dids = set(norm_dids)
            target_dids = [
                d
                for d in norm_dids
                if d not in dev_by_did or _row_proto(d, dev_by_did[d]) in ("mesh", "ble_mesh")
            ]
        else:
            target_dids = [
                did for did, r in dev_by_did.items() if _row_proto(did, r) in ("mesh", "ble_mesh")
            ]

        existing_bks = data_obj.get("bindkeys") or {}
        missing_ble = [
            did
            for did, r in dev_by_did.items()
            if (wanted_dids is None or did in wanted_dids)
            and (not existing_bks.get(did) or _is_ph_bk(str(existing_bks.get(did))))
            and _row_proto(did, r) == "ble"
        ]

        api_style = str(getattr(api_obj, "style", "") or "").lower()
        ctl_info_fn = getattr(api_obj, "blemesh_ctl_info", None)
        query_dev_fn = getattr(api_obj, "blemesh_query_dev", None)

        if not target_dids and not (wanted_dids is not None and missing_ble) and (
            dids is not None or (dev_by_did and not callable(ctl_info_fn) and api_style != "oauth")
        ):
            return {"ok": True, "count": 0, "dids": []}

        parsed: dict[str, dict[str, Any]] = {}
        extra_bindkeys: dict[str, str] = {}
        primary_err: Exception | None = None
        try:
            if (target_dids or dids is None) and callable(ctl_info_fn) and (callable(query_dev_fn) or not target_dids):
                parsed = await self._sync_ble_mesh_keys_v2(
                    target_dids,
                    dev_by_did,
                    ctl_info_fn=ctl_info_fn,
                    query_dev_fn=query_dev_fn,
                )

            if target_dids and not parsed:
                raw_body: Any = None
                custom_fn = getattr(api_obj, "ble_mesh_keys", None)
                if callable(custom_fn):
                    raw_body = await custom_fn(target_dids)
                elif callable(getattr(api_obj, "_call", None)):
                    payload: dict[str, Any] = {"dids": target_dids} if target_dids else {}
                    raw_body = await api_obj._call("/v2/blemesh/get_dev_mesh_ctl_info", payload)
                if raw_body is not None:
                    parsed = _parse_ble_mesh_keys(raw_body)
        except Exception as exc:
            primary_err = exc

        if missing_ble and callable(direct_bk_fn := getattr(api_obj, "ble_bindkey", None)):
            sem_bk_direct = asyncio.Semaphore(4)

            async def _get_direct_bk(d: str) -> tuple[str, str | None]:
                async with sem_bk_direct:
                    try:
                        return d, await direct_bk_fn(d)
                    except Exception:
                        return d, None

            for d, bk_val in await asyncio.gather(*(_get_direct_bk(d) for d in missing_ble)):
                if isinstance(bk_val, str) and bk_val and not _is_ph_bk(bk_val):
                    extra_bindkeys[d] = bk_val

        need_mesh_fallback = not parsed and (bool(target_dids) or dids is None)
        if need_mesh_fallback or (missing_ble and len(extra_bindkeys) < len(missing_ble)):
            leg_api = await self._open_sibling_legacy_api()
            if leg_api is not None:
                try:
                    l_ctl = getattr(leg_api, "blemesh_ctl_info", None)
                    l_qdev = getattr(leg_api, "blemesh_query_dev", None)
                    if need_mesh_fallback and callable(l_ctl) and (callable(l_qdev) or not target_dids):
                        parsed = await self._sync_ble_mesh_keys_v2(
                            target_dids,
                            dev_by_did,
                            ctl_info_fn=l_ctl,
                            query_dev_fn=l_qdev,
                            api_obj=leg_api,
                        )
                    l_bk_fn = getattr(leg_api, "ble_bindkey", None)
                    rem_ble = [d for d in missing_ble if d not in extra_bindkeys]
                    if rem_ble and callable(l_bk_fn):
                        sem_bk = asyncio.Semaphore(4)

                        async def _get_bk(d: str) -> tuple[str, str | None]:
                            async with sem_bk:
                                try:
                                    return d, await l_bk_fn(d)
                                except Exception:
                                    return d, None

                        for d, bk_val in await asyncio.gather(*(_get_bk(d) for d in rem_ble)):
                            if isinstance(bk_val, str) and bk_val and not _is_ph_bk(bk_val):
                                extra_bindkeys[d] = bk_val
                    if parsed or extra_bindkeys:
                        primary_err = None
                except Exception as exc:
                    if primary_err is None:
                        primary_err = exc
                finally:
                    await _close_obj(leg_api)
            elif (
                primary_err is None
                and target_dids
                and not extra_bindkeys
                and not (callable(ctl_info_fn) and callable(query_dev_fn))
                and not callable(getattr(api_obj, "ble_mesh_keys", None))
                and not callable(getattr(api_obj, "_call", None))
            ):
                return {"ok": False, "reason": "unsupported_api", "count": 0, "dids": []}

        if not parsed and not extra_bindkeys:
            if api_style == "oauth":
                _LOG.debug("cloud blemesh key sync unavailable on OAuth session without QR/legacy fallback")
                return {"ok": False, "reason": "oauth_requires_qr", "count": 0, "dids": []}
            if primary_err is not None:
                if is_auth_error(primary_err):
                    self.report_auth_error(primary_err)
                _LOG.debug("cloud blemesh key sync skipped: %s", type(primary_err).__name__)
                return {"ok": False, "reason": type(primary_err).__name__, "count": 0, "dids": []}

        if parsed or extra_bindkeys:
            from unihome.ble.mibeacon import is_placeholder_bindkey

            def _apply_mesh_keys(target: dict[str, Any]) -> bool:
                changed = False
                bindkeys = target.get("bindkeys")
                if not isinstance(bindkeys, dict):
                    bindkeys = target["bindkeys"] = {}
                for did, bk in extra_bindkeys.items():
                    if not is_placeholder_bindkey(bk) and bindkeys.get(did) != bk:
                        bindkeys[did] = bk
                        changed = True
                for did, rec in parsed.items():
                    bk = rec.get("beaconkey")
                    if isinstance(bk, str) and bk and not is_placeholder_bindkey(bk):
                        if bindkeys.get(did) != bk:
                            bindkeys[did] = bk
                            changed = True
                raw_existing = target.get("ble_mesh_keys")
                existing: dict[str, dict[str, Any]] = (
                    {str(k): dict(v) for k, v in raw_existing.items() if isinstance(v, Mapping)}
                    if isinstance(raw_existing, Mapping)
                    else {}
                )
                for did, rec in parsed.items():
                    prev = existing.get(did)
                    if _has_mesh_device_binding(prev) and not _has_mesh_device_binding(rec):
                        continue
                    if prev != rec:
                        existing[did] = rec
                        changed = True
                if changed:
                    target["ble_mesh_keys"] = existing
                return changed

            if _target_data is None and data_obj is self.data:
                async with self._coord.commit_lock:
                    if not self._closed and not self._logged_out_marker and isinstance(self.data, dict):
                        if _apply_mesh_keys(self.data):
                            self._coord.snapshot_version += 1
                            if _persist:
                                await self._async_save_snapshot()
                            self._refresh_keys()
            else:
                if _apply_mesh_keys(data_obj) and _persist and data_obj is self.data:
                    await self._async_save_snapshot()
                    self._refresh_keys()
        out_dids = sorted(d for d in (set(parsed) | set(extra_bindkeys)) if not d.startswith("__"))
        return {"ok": True, "count": len(out_dids), "dids": out_dids}

    @staticmethod
    def _compute_removed_dids(old_dids: set[str], new_dids: set[str]) -> list[str]:
        """Return DIDs removed from the Xiaomi Cloud snapshot with an empty-response guard."""
        if not old_dids:
            return []
        if len(old_dids) >= 2 and not new_dids:
            return []
        return sorted(old_dids - new_dids)

    def consume_removed_dids(self) -> list[str]:
        """Return and clear pending removed DIDs detected during the latest full cloud sync."""
        out = list(getattr(self, "_pending_removed_dids", ()) or ())
        self._pending_removed_dids = []
        return out

    async def async_refresh_devices_incremental(
        self,
        *,
        refresh_mesh_dids: Iterable[str] = (),
        refresh_ble_dids: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        """Pull new cloud devices, rooms, BLE bindkeys, and BLE Mesh keys without renewing certs."""
        if self._closed or self.api is None or not self._allow_session:
            return {"ok": False, "reason": "not_logged_in", "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": []}
        mesh_scope = tuple(sorted({str(d).strip() for d in refresh_mesh_dids if str(d).strip()}))
        ble_scope = (
            None
            if refresh_ble_dids is None
            else tuple(sorted({str(d).strip() for d in refresh_ble_dids if str(d).strip()}))
        )
        start_epoch = self._coord.session_epoch
        scope_key = (start_epoch, id(self.api), mesh_scope, ble_scope)
        existing = self._coord.inflight_inc.get(scope_key)
        if existing is not None and not existing.done():
            try:
                res = await asyncio.shield(existing)
            except asyncio.CancelledError:
                if existing.cancelled() and (self._closed or self._coord.session_epoch != start_epoch):
                    return {"ok": False, "reason": "session_invalidated", "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": []}
                raise
            return {
                **res,
                "added_dids": list(res.get("added_dids") or ()),
                "removed_dids": list(res.get("removed_dids") or ()),
                "updated_key_dids": list(res.get("updated_key_dids") or ()),
            }
        task = asyncio.create_task(self._run_incremental_refresh_once(mesh_scope, ble_scope))
        self._coord.inflight_inc[scope_key] = task

        def _cleanup_inflight(done_task: asyncio.Task[dict[str, Any]]) -> None:
            if self._coord.inflight_inc.get(scope_key) is done_task:
                self._coord.inflight_inc.pop(scope_key, None)
            if not done_task.cancelled():
                done_task.exception()

        task.add_done_callback(_cleanup_inflight)
        try:
            res = await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.cancelled() and (self._closed or self._coord.session_epoch != start_epoch):
                return {"ok": False, "reason": "session_invalidated", "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": []}
            raise
        return {
            **res,
            "added_dids": list(res.get("added_dids") or ()),
            "removed_dids": list(res.get("removed_dids") or ()),
            "updated_key_dids": list(res.get("updated_key_dids") or ()),
        }

    async def _run_incremental_refresh_once(
        self,
        mesh_scope: tuple[str, ...],
        ble_scope: tuple[str, ...] | None,
    ) -> dict[str, Any]:
        start_epoch = self._coord.session_epoch
        start_ver = self._coord.snapshot_version
        start_api = self.api
        base_data = self.data
        if self._closed or start_api is None or not self._allow_session:
            return {"ok": False, "reason": "not_logged_in", "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": [], "updated_rooms": {}}
        old_tokens = {
            str(r["did"]): str(r.get("token") or "")
            for r in (base_data.get("devices") or ())
            if isinstance(r, Mapping) and r.get("did")
        }
        old_rooms = {
            str(r["did"]): str(r.get("room") or "").strip()
            for r in (base_data.get("devices") or ())
            if isinstance(r, Mapping) and r.get("did")
        }
        old_dids = set(old_tokens)
        old_bks = dict(base_data.get("bindkeys") or {})
        old_mesh = self.ble_mesh_keys()
        target_bk_dids = ble_scope if ble_scope is not None else (mesh_scope or None)
        try:
            sync_kw: dict[str, Any] = {"want_central_cert": False}
            if _accepts_kw(self._run_sync, "known_bindkeys"):
                sync_kw["known_bindkeys"] = old_bks
            if _accepts_kw(self._run_sync, "known_dids"):
                sync_kw["known_dids"] = old_dids
            if _accepts_kw(self._run_sync, "bindkey_dids"):
                sync_kw["bindkey_dids"] = target_bk_dids
            snap = await self._run_sync(
                start_api,
                str(base_data.get("region") or "cn"),
                **sync_kw,
            )
        except Exception as exc:
            if (
                not self._closed
                and self._coord.session_epoch == start_epoch
                and self.api is start_api
                and is_auth_error(exc)
            ):
                self.report_auth_error(exc)
            _LOG.debug("incremental cloud device refresh failed: %s", type(exc).__name__)
            return {"ok": False, "reason": type(exc).__name__, "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": [], "updated_rooms": {}}

        if self._closed or self._coord.session_epoch != start_epoch or self.api is None or self.api is not start_api or not self._allow_session:
            return {"ok": False, "reason": "session_invalidated", "stale": True, "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": [], "updated_rooms": {}}
        if self._coord.snapshot_version != start_ver:
            return {"ok": False, "reason": "stale_version", "stale": True, "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": [], "updated_rooms": {}}

        merged = snapshot_to_dict(snap)
        old_uid = str(base_data.get("user_id") or "")
        new_uid = str(merged.get("user_id") or "")
        if not old_uid or not new_uid or old_uid == new_uid:
            self._merge_same_user(merged, base_data)
        new_dids = {
            str(r["did"])
            for r in (merged.get("devices") or ())
            if isinstance(r, Mapping) and r.get("did")
        }
        removed_dids = self._compute_removed_dids(old_dids, new_dids)
        updated_rooms: dict[str, dict[str, str]] = {}
        for r in merged.get("devices") or ():
            if not isinstance(r, Mapping) or not r.get("did"):
                continue
            rdid = str(r["did"])
            new_room = str(r.get("room") or "").strip()
            old_room = old_rooms.get(rdid, "")
            if new_room and new_room != old_room:
                updated_rooms[rdid] = {
                    "old_room": old_room,
                    "room": new_room,
                    "home": str(r.get("home") or "").strip(),
                }
        added_dids = [
            str(r["did"])
            for r in (merged.get("devices") or ())
            if isinstance(r, Mapping) and r.get("did") and str(r["did"]) not in old_dids
        ]
        new_bk_count = sum(
            1 for k, v in (merged.get("bindkeys") or {}).items() if v and old_bks.get(k) != v
        )
        sync_mesh_dids = sorted({*added_dids, *mesh_scope})
        mesh_keys_added = 0
        if sync_mesh_dids or not (merged.get("ble_mesh_keys") or {}):
            mesh_kw: dict[str, Any] = {"_persist": False}
            if _accepts_kw(self.async_sync_ble_mesh_keys, "_target_data"):
                mesh_kw["_target_data"] = merged
                if _accepts_kw(self.async_sync_ble_mesh_keys, "_api"):
                    mesh_kw["_api"] = start_api
                mres = await self.async_sync_ble_mesh_keys(sync_mesh_dids or None, **mesh_kw)
            else:
                # Backward-compatible path when a test monkeypatches async_sync_ble_mesh_keys.
                self.data = merged
                mres = await self.async_sync_ble_mesh_keys(sync_mesh_dids or None, **mesh_kw)
                if self.data is merged:
                    self.data = base_data
            mesh_keys_added = int(mres.get("count") or 0) if isinstance(mres, Mapping) else 0

        merged_mesh = merged.get("ble_mesh_keys") if isinstance(merged.get("ble_mesh_keys"), Mapping) else {}
        updated_key_dids: set[str] = {
            str(r["did"])
            for r in (merged.get("devices") or ())
            if isinstance(r, Mapping)
            and r.get("did")
            and str(r.get("token") or "")
            and old_tokens.get(str(r["did"])) != str(r.get("token") or "")
        }
        updated_key_dids.update(
            str(k)
            for k, v in (merged.get("bindkeys") or {}).items()
            if v and old_bks.get(k) != v
        )
        updated_key_dids.update(
            str(k)
            for k, v in merged_mesh.items()
            if isinstance(v, Mapping)
            and _mesh_binding_tuple(old_mesh.get(k)) != _mesh_binding_tuple(v)
            and _has_mesh_device_binding(v)
        )

        async with self._coord.commit_lock:
            if (
                self._closed
                or self._logged_out_marker
                or self._coord.session_epoch != start_epoch
                or self.api is None
                or self.api is not start_api
                or not self._allow_session
            ):
                return {"ok": False, "reason": "session_invalidated", "stale": True, "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": [], "updated_rooms": {}}
            if self._coord.snapshot_version != start_ver:
                return {"ok": False, "reason": "stale_version", "stale": True, "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": [], "updated_rooms": {}}
            self._cancel_pending_save()
            self._coord.snapshot_version += 1
            self.data = merged
            self._devices_cache = None
            self._dev_index_cache = None
            self._cert_exp_cache = None
            await self._async_save_snapshot()
            self._refresh_keys()
        return {
            "ok": True,
            "added_dids": added_dids,
            "removed_dids": removed_dids,
            "updated_keys": new_bk_count + mesh_keys_added,
            "updated_key_dids": sorted(updated_key_dids),
            "updated_rooms": updated_rooms,
            "total_devices": len(self.data.get("devices") or ()),
        }

    async def _open_sibling_legacy_api(self) -> Any | None:
        """Return a temporary LegacyApi from ``unihome.video_xiaomi_token`` if matching user_id."""
        import pathlib

        tok_path: pathlib.Path | None = None
        if self.hass is not None:
            with contextlib.suppress(Exception):
                tok_path = pathlib.Path(self.hass.config.path(".storage", "unihome.video_xiaomi_token"))
        if tok_path is None:
            snap_path = getattr(getattr(self, "_snap_store", None), "path", None)
            if snap_path:
                tok_path = pathlib.Path(str(snap_path)).parent / "unihome.video_xiaomi_token"
        if tok_path is None:
            return None

        def _read_tok(p: pathlib.Path) -> str | None:
            return p.read_text(encoding="utf-8") if p.is_file() else None

        try:
            raw_txt = await asyncio.to_thread(_read_tok, tok_path)
            if not raw_txt:
                return None
            raw_obj = _json_loads(raw_txt)
        except Exception:
            return None
        tok = raw_obj.get("data") if isinstance(raw_obj, Mapping) else None
        if not isinstance(tok, Mapping) or tok.get("kind") != "legacy":
            return None
        cur_uid = str(self.data.get("user_id") or "").strip()
        tok_uid = str(tok.get("user_id") or tok.get("c_user_id") or "").strip()
        if cur_uid and tok_uid and tok_uid != cur_uid:
            return None
        try:
            from unihome.transports.cloud import CloudEndpoints, LegacyApi, LegacyAuth, MemoryTokenStore

            region = str(self.data.get("region") or "cn")
            return LegacyApi(LegacyAuth(CloudEndpoints.for_region(region), MemoryTokenStore(dict(tok))))
        except Exception:
            return None

    async def _sync_ble_mesh_keys_v2(
        self,
        target_dids: list[str],
        dev_by_did: Mapping[str, Mapping[str, Any]],
        *,
        ctl_info_fn: Callable[..., Awaitable[Any]],
        query_dev_fn: Callable[..., Awaitable[Any]] | None,
        api_obj: Any = None,
    ) -> dict[str, dict[str, Any]]:
        """Resolve family keys, per-device mesh keys, and model element counts via ``/v2/blemesh/*``."""
        from collections import Counter

        ctl_raw: Any = None
        try:
            ctl_raw = await ctl_info_fn()
        except Exception as exc:
            if is_auth_error(exc):
                raise
            _LOG.debug("blemesh_ctl_info failed: %s", type(exc).__name__)

        ctl_map = _unwrap_mesh_mapping(ctl_raw)
        pn_obj = ctl_map.get("primary_netkey")
        ca_obj = ctl_map.get("ctl_appkey")
        net_entries = _collect_mesh_key_entries(
            ctl_map,
            ("net_keys", "netkey_list", "list", "keys", "ctl_netkey"),
            primary_obj=pn_obj,
            id_fields=("id", "netkey_id", "net_id", "net_index"),
        )
        app_entries = _collect_mesh_key_entries(
            ctl_map,
            ("app_keys", "appkey_list", "list", "keys", "ctl_appkey"),
            primary_obj=ca_obj,
            id_fields=("id", "appkey_id", "app_id", "app_index"),
            bind_field="bind_id",
        )
        family_net_key = (
            _extract_mesh_key_hex(pn_obj)
            or _extract_mesh_key_hex(_first_non_empty(ctl_map, "net_key", "netkey"))
            or (net_entries[0][1] if net_entries else None)
        )
        family_app_key = (
            _extract_mesh_key_hex(ca_obj)
            or _extract_mesh_key_hex(_first_non_empty(ctl_map, "app_key", "appkey"))
            or (app_entries[0][1] if app_entries else None)
        )
        family_iv_index = _mesh_iv_index(ctl_map.get("iv_index"))
        if family_iv_index is None and isinstance(pn_obj, Mapping):
            family_iv_index = _mesh_iv_index(pn_obj.get("iv_index"))
        if family_iv_index is None:
            family_iv_index = next((iv for _, _, _, iv in net_entries if iv is not None), None)
        ctl_net_id = _norm_mesh_key_id(
            (_first_non_empty(pn_obj, "id", "netkey_id", "net_id", "net_index") if isinstance(pn_obj, Mapping) else None)
            or _first_non_empty(ctl_map, "netkey_id", "net_id", "net_index")
            or (net_entries[0][0] if net_entries else "")
        )
        if not ctl_net_id and family_net_key:
            ctl_net_id = "0"
        ctl_app_id = _norm_mesh_key_id(
            (_first_non_empty(ca_obj, "id", "appkey_id", "app_id", "app_index") if isinstance(ca_obj, Mapping) else None)
            or _first_non_empty(ctl_map, "appkey_id", "app_id", "app_index")
            or (app_entries[0][0] if app_entries else "")
        )
        if not ctl_app_id and family_app_key:
            ctl_app_id = "0"

        sem = asyncio.Semaphore(4)

        async def _fetch_dev(did: str) -> tuple[str, Mapping[str, Any] | None]:
            if not callable(query_dev_fn):
                return did, None
            async with sem:
                try:
                    res = await query_dev_fn(did)
                except Exception as exc:
                    if is_auth_error(exc):
                        raise
                    _LOG.debug("blemesh_query_dev failed for %s: %s", did, type(exc).__name__)
                    return did, None
                return did, _extract_dev_row(res, did)

        dev_rows: dict[str, Mapping[str, Any]] = {}
        if target_dids and callable(query_dev_fn):
            dev_results = await asyncio.gather(*(_fetch_dev(d) for d in target_dids))
            dev_rows = {did: row for did, row in dev_results if isinstance(row, Mapping)}

        if not dev_rows and not family_net_key and not family_app_key:
            return {}

        # Vote (net_id, app_id) across owned devices (falling back to all devices if none distinguished).
        owned_rows = [
            (did, row)
            for did, row in dev_rows.items()
            if not (drow := dev_by_did.get(did) or {}).get("owner") and not drow.get("is_share")
        ] or list(dev_rows.items())
        votes: Counter[tuple[str, str]] = Counter()
        for _did, row in owned_rows:
            for pair in _extract_net_app_id_strs(row):
                votes[pair] += 1
        voted_net_id = ""
        voted_app_id = ""
        if votes:
            voted_net_id, voted_app_id = votes.most_common(1)[0][0]

        api_ref = api_obj if api_obj is not None else self.api
        netkey_get_fn = getattr(api_ref, "blemesh_ctl_netkey_get", None)
        need_net_pick = (not family_net_key) or (bool(voted_net_id) and not _same_mesh_key_id(voted_net_id, ctl_net_id))
        if need_net_pick:
            chosen_n = _pick_mesh_key_entry(net_entries, voted_net_id) if net_entries else None
            if (chosen_n is None or (voted_net_id and not _same_mesh_key_id(chosen_n[0], voted_net_id))) and callable(netkey_get_fn):
                try:
                    nk_res = await netkey_get_fn()
                except Exception as exc:
                    if is_auth_error(exc):
                        raise
                    _LOG.debug("blemesh_ctl_netkey_get failed: %s", type(exc).__name__)
                else:
                    fetched_n = _collect_mesh_key_entries(
                        nk_res,
                        ("netkey_list", "net_keys", "list", "keys", "ctl_netkey"),
                        id_fields=("netkey_id", "net_id", "id", "index"),
                    )
                    if fetched_n:
                        net_entries = [*net_entries, *fetched_n]
                        chosen_n = _pick_mesh_key_entry(net_entries, voted_net_id)
            if chosen_n is not None:
                if chosen_n[1]:
                    family_net_key = chosen_n[1]
                if chosen_n[0]:
                    ctl_net_id = chosen_n[0]
                if family_iv_index is None and chosen_n[3] is not None:
                    family_iv_index = chosen_n[3]

        appkey_get_fn = getattr(api_ref, "blemesh_ctl_appkey_get", None)
        need_app_pick = (not family_app_key) or (bool(voted_app_id) and not _same_mesh_key_id(voted_app_id, ctl_app_id))
        if need_app_pick:
            chosen_a = _pick_mesh_key_entry(
                app_entries,
                voted_app_id,
                fallback_bind_id=voted_net_id or ctl_net_id,
            ) if app_entries else None
            if (
                chosen_a is None
                or (voted_app_id and not _same_mesh_key_id(chosen_a[0], voted_app_id))
            ) and callable(appkey_get_fn):
                try:
                    ak_res = await appkey_get_fn()
                except Exception as exc:
                    if is_auth_error(exc):
                        raise
                    _LOG.debug("blemesh_ctl_appkey_get failed: %s", type(exc).__name__)
                else:
                    fetched_a = _collect_mesh_key_entries(
                        ak_res,
                        ("appkey_list", "app_keys", "list", "keys", "ctl_appkey"),
                        id_fields=("appkey_id", "app_id", "id", "index"),
                        bind_field="bind_id",
                    )
                    if fetched_a:
                        app_entries = [*app_entries, *fetched_a]
                        chosen_a = _pick_mesh_key_entry(
                            app_entries,
                            voted_app_id,
                            fallback_bind_id=voted_net_id or ctl_net_id,
                        )
            if chosen_a is not None and chosen_a[1]:
                family_app_key = chosen_a[1]

        ele_by_pdid: dict[int, int] = {}
        query_model_fn = getattr(api_ref, "blemesh_query_model", None)
        pdids = sorted({
            p
            for row in dev_rows.values()
            if (p := _mesh_int(row.get("pdid"))) is not None and p > 0
        })
        if callable(query_model_fn) and pdids:
            async def _fetch_model(pdid: int) -> tuple[int, int | None]:
                async with sem:
                    try:
                        m_res = await query_model_fn(pdid)
                    except Exception as exc:
                        if is_auth_error(exc):
                            raise
                        _LOG.debug("blemesh_query_model(%s) failed: %s", pdid, type(exc).__name__)
                        return pdid, None
                    return pdid, _extract_ele_num(m_res)

            ele_by_pdid = {
                pdid: ele_num
                for pdid, ele_num in await asyncio.gather(*(_fetch_model(p) for p in pdids))
                if ele_num is not None
            }

        from unihome.ble.mibeacon import is_placeholder_bindkey as _is_ph_bk

        parsed: dict[str, dict[str, Any]] = {}
        for did in target_dids:
            row = dev_rows.get(did)
            if row is None and not (family_net_key or family_app_key):
                continue
            rec = _build_mesh_record(
                row,
                default_net_key=family_net_key,
                default_app_key=family_app_key,
                default_iv_index=family_iv_index,
                ele_by_pdid=ele_by_pdid,
                is_placeholder_bk=_is_ph_bk,
                coerce_ints=True,
            )
            if rec:
                parsed[did] = rec
        if not parsed and family_net_key and family_app_key:
            fam_rec = _build_mesh_record(
                None,
                default_net_key=family_net_key,
                default_app_key=family_app_key,
                default_iv_index=family_iv_index,
                is_placeholder_bk=_is_ph_bk,
                coerce_ints=True,
            )
            if fam_rec:
                parsed["__family__"] = fam_rec
        return parsed

    def scenes(self) -> list[dict[str, str]]:
        """Manual Mi Home scenes stored from the last account sync."""
        out: list[dict[str, str]] = []
        for row in self.data.get("scenes") or ():
            if not isinstance(row, Mapping):
                continue
            sid = str(row.get("id") or "").strip()
            name = str(row.get("name") or "").strip()
            if sid and name:
                out.append({
                    "id": sid,
                    "name": name,
                    "home_id": str(row.get("home_id") or "").strip(),
                    "icon": str(row.get("icon") or "").strip(),
                })
        return out

    async def async_run_scene(self, scene_id: str, *, home_id: str = "") -> dict[str, Any]:
        """Trigger a manual Mi Home scene through the logged-in cloud API."""
        if self.api is None:
            raise LoginError("not logged in to the Xiaomi cloud")
        fn = getattr(self.api, "run_scene", None)
        if not callable(fn):
            raise LoginError("this cloud login does not support Mi Home scenes")
        try:
            res = await fn(scene_id, home_id=home_id)
        except Exception as exc:
            if is_auth_error(exc):
                self.report_auth_error(exc)
            raise LoginError(f"scene run failed: {type(exc).__name__}") from exc
        return res if isinstance(res, dict) else {"result": res}

    def _unregister_oauth_webhook(self, flow_id: str) -> None:
        wid = self._oauth_webhooks.pop(flow_id, "")
        if not wid or self.hass is None:
            return
        try:
            from homeassistant.components.webhook import async_unregister

            async_unregister(self.hass, wid)
        except Exception:
            pass

    def _register_oauth_webhook(self, flow_id: str, auth_url: str) -> None:
        wid = _extract_oauth_webhook_id(auth_url)
        if not wid or self.hass is None:
            return
        try:
            from aiohttp import web
            from homeassistant.components.webhook import async_register, async_unregister
        except Exception:
            return

        async def _handle(_hass: Any, _wid: str, request: Any) -> Any:
            q = getattr(request, "query", None) or {}
            code = str(q.get("code") or "").strip()
            st_param = str(q.get("state") or "").strip()
            if not code or not st_param:
                return web.Response(
                    text=_oauth_callback_html(False, "missing code or state"),
                    content_type="text/html",
                    charset="utf-8",
                )
            res = await self.async_oauth_submit(flow_id, code, state=st_param)
            ok = res.get("state") == "done"
            if ok and callable(self.on_oauth_webhook_done):
                try:
                    self.on_oauth_webhook_done()
                except Exception:
                    _LOG.debug("oauth webhook post-login hook failed", exc_info=True)
            return web.Response(
                text=_oauth_callback_html(ok, str(res.get("error") or "")),
                content_type="text/html",
                charset="utf-8",
            )

        try:
            async_unregister(self.hass, wid)
            async_register(
                self.hass,
                DOMAIN,
                "UniHome Xiaomi OAuth2 callback",
                wid,
                _handle,
                allowed_methods=("GET",),
            )
            self._oauth_webhooks[flow_id] = wid
        except Exception:
            _LOG.debug("could not register OAuth callback webhook", exc_info=True)

    @staticmethod
    def _merge_same_user(merged: dict[str, Any], old_data: Mapping[str, Any]) -> None:
        raw_central = old_data.get("central")
        old_central = dict(raw_central) if isinstance(raw_central, Mapping) else {}
        if old_central:
            if (
                isinstance(merged.get("central"), dict)
                and not merged["central"].get("ca_pem")
                and old_central.get("ca_pem")
            ):
                merged["central"]["ca_pem"] = old_central["ca_pem"]
            elif not merged.get("central") and old_central.get("cert_pem") and old_central.get("key_pem"):
                merged["central"] = old_central
        old_bindkeys = old_data.get("bindkeys")
        if isinstance(old_bindkeys, Mapping) and old_bindkeys:
            merged["bindkeys"] = {**old_bindkeys, **(merged.get("bindkeys") or {})}
        old_mesh_keys = old_data.get("ble_mesh_keys")
        if not merged.get("ble_mesh_keys") and isinstance(old_mesh_keys, Mapping) and old_mesh_keys:
            merged["ble_mesh_keys"] = {
                str(k): dict(v) for k, v in old_mesh_keys.items() if isinstance(v, Mapping)
            }
        if not merged.get("scenes") and isinstance(old_data.get("scenes"), list) and old_data["scenes"]:
            merged["scenes"] = list(old_data["scenes"])
        raw_overrides = old_data.get("room_overrides")
        overrides: dict[str, dict[str, str]] = (
            {
                str(k): {"room": str(v.get("room") or ""), "home": str(v.get("home") or "")}
                for k, v in raw_overrides.items()
                if isinstance(v, Mapping) and v.get("room")
            }
            if isinstance(raw_overrides, Mapping)
            else {}
        )
        old_devs = {
            str(r["did"]): r
            for r in (old_data.get("devices") or ())
            if isinstance(r, Mapping) and r.get("did")
        }
        if old_devs or overrides:
            for row in merged.get("devices") or ():
                if not isinstance(row, dict):
                    continue
                rdid = str(row.get("did") or "")
                prev = old_devs.get(rdid)
                if prev:
                    for field in ("ip", "mac", "token"):
                        if not row.get(field) and prev.get(field):
                            row[field] = prev[field]
                if row.get("room"):
                    overrides.pop(rdid, None)
                elif rdid in overrides:
                    row["room"] = overrides[rdid]["room"]
                    if not row.get("home") and overrides[rdid]["home"]:
                        row["home"] = overrides[rdid]["home"]
        if overrides and merged.get("devices"):
            present_dids = {
                str(r.get("did") or "")
                for r in merged["devices"]
                if isinstance(r, Mapping) and r.get("did")
            }
            if present_dids:
                overrides = {k: v for k, v in overrides.items() if k in present_dids}
        if overrides:
            merged["room_overrides"] = overrides

    async def _gc_logins(self) -> None:
        for fid, (mgr, _region) in list(self._logins.items()):
            gc = getattr(mgr, "_gc", None)
            if callable(gc):
                try:
                    await gc()
                except Exception:
                    continue
            flows = getattr(mgr, "_flows", None)
            if not isinstance(flows, Mapping):
                continue
            flow_obj = flows.get(fid)
            if flow_obj is None or getattr(flow_obj, "state", None) == "expired":
                self._unregister_oauth_webhook(fid)
                self._logins.pop(fid, None)
                await _close_obj(mgr)

    async def _drop_login(self, flow_id: str) -> None:
        self._unregister_oauth_webhook(flow_id)
        entry = self._logins.pop(flow_id, None)
        if entry is not None:
            await _close_obj(entry[0])

    async def async_login_cancel(self, flow_id: str) -> None:
        self._unregister_oauth_webhook(flow_id)
        entry = self._logins.pop(flow_id, None)
        if entry is not None:
            mgr, _ = entry
            cancel = getattr(mgr, "cancel", None)
            if callable(cancel):
                with contextlib.suppress(Exception):
                    await cancel(flow_id)
            await _close_obj(mgr)

    async def async_login_start(self, region: str, method: str = "qr") -> dict[str, Any]:
        if method not in self.methods(region):
            raise LoginError(f"{method} login is not available")
        await self._gc_logins()
        mgr = self._login_factory(region, self.token_store)
        try:
            start = await mgr.start(method)
        except Exception as exc:
            await _close_obj(mgr)
            raise LoginError(f"{method} login could not start: {type(exc).__name__}") from exc
        if start.flow_id in self._logins:
            await self._drop_login(start.flow_id)
        while len(self._logins) >= MAX_ACTIVE_LOGINS:
            await self._drop_login(next(iter(self._logins)))
        self._logins[start.flow_id] = (mgr, region)
        if method == "oauth":
            self._register_oauth_webhook(start.flow_id, getattr(start, "url", "") or "")
        qr_url = getattr(start, "qr_image_url", "") or ""
        qr = qr_url
        if qr_url and self._fetch_qr is not None:
            try:
                qr = await self._fetch_qr(qr_url) or qr_url
            except Exception:
                qr = qr_url
        return {"flow_id": start.flow_id, "method": method, "url": start.url,
                "qr_image_url": qr if method == "qr" else "",
                "expires_in": getattr(start, "expires_in", 0)}

    async def _finalize_login(
        self,
        flow_id: str,
        method: str,
        mgr: Any,
        region: str,
        *,
        mint_client_id: bool = False,
    ) -> dict[str, Any]:
        fut: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._syncing[flow_id] = (method, fut)
        self._unregister_oauth_webhook(flow_id)
        self._logins.pop(flow_id, None)
        res: dict[str, Any] = {"flow_id": flow_id, "method": method, "state": "error", "error": "account sync failed"}
        try:
            api = mgr.take_api(flow_id)
            await _close_obj(mgr)
            if mint_client_id and not self.client_id:
                from unihome.transports.cloud.account import new_client_id

                self.client_id = new_client_id()
            raw_central = self.data.get("central")
            old_central = dict(raw_central) if isinstance(raw_central, Mapping) else {}
            old_uid = str(self.data.get("user_id") or "")
            old_dids = {
                str(r["did"])
                for r in (self.data.get("devices") or ())
                if isinstance(r, Mapping) and r.get("did")
            }
            try:
                snap = await self._run_sync(api, region)
            except Exception as exc:
                await _close_obj(api)
                _LOG.warning("%s account sync failed: %s", method, type(exc).__name__)
                res = {
                    "flow_id": flow_id,
                    "method": method,
                    "state": "error",
                    "error": f"account sync failed: {type(exc).__name__}",
                }
                return res
            merged = snapshot_to_dict(snap)
            new_uid = str(merged.get("user_id") or "")
            same_user = not old_uid or not new_uid or old_uid == new_uid
            removed_dids: list[str] = []
            if same_user:
                self._merge_same_user(merged, self.data)
                new_dids = {
                    str(r["did"])
                    for r in (merged.get("devices") or ())
                    if isinstance(r, Mapping) and r.get("did")
                }
                removed_dids = self._compute_removed_dids(old_dids, new_dids)
                if (
                    old_central.get("client_id")
                    and not self.client_id
                    and merged.get("central") == old_central
                ):
                    self.client_id = str(old_central["client_id"])
            if (
                getattr(api, "style", "") == "legacy"
                or (not merged.get("ble_mesh_keys") and callable(getattr(api, "blemesh_ctl_info", None)))
            ):
                try:
                    await asyncio.wait_for(
                        self.async_sync_ble_mesh_keys(_persist=False, _target_data=merged, _api=api),
                        timeout=30.0,
                    )
                except Exception as err:
                    _LOG.debug("post-login ble_mesh_keys sync skipped: %s", err)
            await self._commit_snapshot(merged, new_api=api, allow_session=True)
            if removed_dids:
                self._pending_removed_dids = removed_dids
            res = {"flow_id": flow_id, "method": method, "state": "done", "error": ""}
            while len(self._done) >= MAX_DONE_LOGINS:
                self._done.pop(next(iter(self._done)))
            self._done[flow_id] = res
            _LOG.info(
                "%s login done: %d device(s), central_cert=%s",
                method,
                len(self.data["devices"]),
                bool(self.data.get("central")),
            )
            return res
        finally:
            self._syncing.pop(flow_id, None)
            if not fut.done():
                fut.set_result(res)

    async def async_login_poll(self, flow_id: str) -> dict[str, Any]:
        """``{flow_id, method, state, error}`` with state ``pending|done|error|expired``."""
        if flow_id in self._done:
            return self._done[flow_id]
        if flow_id in self._syncing:
            return {"flow_id": flow_id, "method": self._syncing[flow_id][0], "state": "pending", "error": ""}
        await self._gc_logins()
        entry = self._logins.get(flow_id)
        if entry is None:
            return {"flow_id": flow_id, "method": "", "state": "expired", "error": "unknown or expired login"}
        mgr, region = entry
        st = await mgr.poll(flow_id)
        if flow_id in self._done:
            return self._done[flow_id]
        method = str(getattr(st, "method", "") or "qr")
        if flow_id in self._syncing:
            return {"flow_id": flow_id, "method": method, "state": "pending", "error": ""}
        if st.state == "pending":
            return {"flow_id": flow_id, "method": method, "state": "pending", "error": ""}
        if st.state != "done":
            self._unregister_oauth_webhook(flow_id)
            self._logins.pop(flow_id, None)
            await _close_obj(mgr)
            state = st.state if st.state in ("expired", "error") else "error"
            return {"flow_id": flow_id, "method": method, "state": state, "error": str(st.error or st.state)[:200]}
        if flow_id not in self._logins:
            return {"flow_id": flow_id, "method": "", "state": "expired", "error": "unknown or expired login"}
        return await self._finalize_login(flow_id, method, mgr, region)

    @staticmethod
    def _parse_oauth_input(code_or_url: str, state: str = "") -> tuple[str, str]:
        raw = str(code_or_url or "").strip().strip("'\"")
        parsed_state = str(state or "").strip()
        if "http://" in raw or "https://" in raw:
            m = re.search(r"https?://[^\s'\"<>]+", raw)
            if m:
                raw = m.group(0)
        if "code=" in raw:
            from urllib.parse import parse_qs, urlsplit

            parts = urlsplit(raw)
            q_str = parts.query
            if "code=" not in q_str and "code=" in parts.fragment:
                q_str = parts.fragment.split("?", 1)[-1]
            if not q_str:
                q_str = raw.lstrip("?")
            qs = parse_qs(q_str)
            code = str((qs.get("code") or [""])[0]).strip()
            if not parsed_state:
                parsed_state = str((qs.get("state") or [""])[0]).strip()
            return code, parsed_state
        if "://" in raw:
            return "", parsed_state
        return raw, parsed_state

    async def async_oauth_submit(self, flow_id: str, code_or_url: str, *, state: str = "") -> dict[str, Any]:
        """Complete an OAuth2 login flow from a pasted callback URL or raw ``code``."""
        if flow_id in self._done:
            return self._done[flow_id]
        if flow_id in self._syncing:
            return await asyncio.shield(self._syncing[flow_id][1])
        await self._gc_logins()
        entry = self._logins.get(flow_id)
        if entry is None:
            return {"flow_id": flow_id, "method": "oauth", "state": "expired", "error": "unknown or expired login"}
        mgr, region = entry
        code, st_val = self._parse_oauth_input(code_or_url, state)
        if not code:
            return {
                "flow_id": flow_id,
                "method": "oauth",
                "state": "error",
                "error": "authorization code missing (paste the redirected URL containing ?code=...)",
            }
        flow_obj = getattr(mgr, "_flows", {}).get(flow_id)
        expected = str(getattr(flow_obj, "oauth_state", "") or "")
        if not st_val:
            st_val = expected
        if expected and not secrets.compare_digest(st_val or "", expected):
            return {
                "flow_id": flow_id,
                "method": "oauth",
                "state": "error",
                "error": "OAuth state mismatch",
            }
        try:
            st = await mgr.submit_oauth_code(flow_id, code, st_val)
        except Exception as exc:
            _LOG.warning("OAuth code submit failed: %s", type(exc).__name__)
            return {"flow_id": flow_id, "method": "oauth", "state": "error", "error": str(exc)[:200]}
        if flow_id in self._done:
            return self._done[flow_id]
        if flow_id in self._syncing:
            return await asyncio.shield(self._syncing[flow_id][1])
        if st.state != "done":
            if st.state == "expired":
                self._unregister_oauth_webhook(flow_id)
                self._logins.pop(flow_id, None)
                await _close_obj(mgr)
            return {"flow_id": flow_id, "method": "oauth", "state": st.state, "error": str(st.error or st.state)[:200]}
        if flow_id not in self._logins:
            return {"flow_id": flow_id, "method": "oauth", "state": "expired", "error": "unknown or expired login"}
        return await self._finalize_login(flow_id, "oauth", mgr, region, mint_client_id=True)

    async def async_renew(self) -> dict[str, Any]:
        """Fetch devices, rooms, tokens and keys again with the saved session."""
        if self._closed or self.api is None or not self._allow_session:
            raise LoginError("not logged in to the Xiaomi cloud")
        start_epoch = self._coord.session_epoch
        start_ver = self._coord.snapshot_version
        start_api = self.api
        region = self.data.get("region", "cn")
        old_uid = str(self.data.get("user_id") or "")
        old_dids = {
            str(r["did"])
            for r in (self.data.get("devices") or ())
            if isinstance(r, Mapping) and r.get("did")
        }
        try:
            snap = await self._run_sync(start_api, region)
        except Exception as exc:
            if (
                not self._closed
                and self._coord.session_epoch == start_epoch
                and self.api is start_api
                and is_auth_error(exc)
            ):
                self.report_auth_error(exc)
            raise LoginError(f"account sync failed: {type(exc).__name__}") from exc
        if (
            self._closed
            or self._coord.session_epoch != start_epoch
            or self.api is None
            or self.api is not start_api
            or not self._allow_session
        ):
            raise LoginError("cloud session changed during sync")
        if self._coord.snapshot_version != start_ver:
            return self.summary()
        merged = snapshot_to_dict(snap)
        new_uid = str(merged.get("user_id") or "")
        same_user = not old_uid or not new_uid or old_uid == new_uid
        removed_dids: list[str] = []
        if same_user:
            self._merge_same_user(merged, self.data)
            new_dids = {
                str(r["did"])
                for r in (merged.get("devices") or ())
                if isinstance(r, Mapping) and r.get("did")
            }
            removed_dids = self._compute_removed_dids(old_dids, new_dids)
        await self._commit_snapshot(
            merged,
            expected_epoch=start_epoch,
            expected_api=start_api,
            expected_version=start_ver,
        )
        if removed_dids:
            self._pending_removed_dids = removed_dids
        return self.summary()

    async def _run_sync(
        self,
        api: Any,
        region: str,
        *,
        want_central_cert: bool = True,
        known_bindkeys: Mapping[str, str] | None = None,
        known_dids: Collection[str] | None = None,
        bindkey_dids: Iterable[str] | None = None,
    ) -> Any:
        kw: dict[str, Any] = {}
        if self._sync is self._init_sync:
            wants_cid = self._sync_accepts_client_id
            wants_cert_kw = self._sync_accepts_want_cert
            wants_bk_known = self._sync_accepts_known_bks
            wants_dids_known = self._sync_accepts_known_dids
            wants_bk_dids = self._sync_accepts_bk_dids
        else:
            wants_cid = _accepts_kw(self._sync, "client_id")
            wants_cert_kw = _accepts_kw(self._sync, "want_central_cert")
            wants_bk_known = _accepts_kw(self._sync, "known_bindkeys")
            wants_dids_known = _accepts_kw(self._sync, "known_dids")
            wants_bk_dids = _accepts_kw(self._sync, "bindkey_dids")
        if self.client_id and wants_cid:
            kw["client_id"] = self.client_id
        if not want_central_cert and wants_cert_kw:
            kw["want_central_cert"] = False
        if known_bindkeys is not None and wants_bk_known:
            kw["known_bindkeys"] = known_bindkeys
        if known_dids is not None and wants_dids_known:
            kw["known_dids"] = known_dids
        if bindkey_dids is not None and wants_bk_dids:
            kw["bindkey_dids"] = bindkey_dids
        return await self._sync(api, region, **kw)

    async def async_close(self) -> None:
        if self._delay_save_armed or self._coalesced_save_task is not None or self._dirty_snapshot:
            try:
                await self.async_flush_snapshot()
            except Exception as exc:
                _LOG.warning("cloud snapshot flush on close failed: %s", type(exc).__name__)
        self._closed = True
        inflight = list(self._coord.inflight_inc.values())
        self._invalidate_session()
        self._cancel_pending_save()
        if self._renewer is not None:
            await self._renewer.stop()
            self._renewer = None
        for fid in list(self._oauth_webhooks):
            self._unregister_oauth_webhook(fid)
        for mgr, _ in list(self._logins.values()):
            await _close_obj(mgr)
        self._logins.clear()
        for t in inflight:
            if not t.done():
                t.cancel()
        if inflight:
            await asyncio.gather(*inflight, return_exceptions=True)
        self._syncing.clear()
        self.cert_listeners.clear()
        self.on_oauth_webhook_done = None
        await _close_obj(self.api)


_HEX8_RE = re.compile(r"^[0-9a-fA-F]{8}$")
_HEX32_RE = re.compile(r"^[0-9a-fA-F]{32}$")


def _extract_mesh_key_hex(val: Any, _depth: int = 0) -> str | None:
    if isinstance(val, str):
        s = val.strip().lower()
        return s if _HEX32_RE.fullmatch(s) else None
    if isinstance(val, (bytes, bytearray)):
        b = bytes(val)
        return b.hex() if len(b) == 16 else None
    if isinstance(val, Mapping) and _depth < 2:
        for k in ("key", "net_key", "primary_netkey", "netkey", "app_key", "ctl_appkey", "appkey", "dev_key", "device_key", "value"):
            if k in val:
                got = _extract_mesh_key_hex(val.get(k), _depth + 1)
                if got:
                    return got
    return None


def _norm_mesh_key_id(raw: Any) -> str:
    if raw is None or isinstance(raw, bool):
        return ""
    return str(raw).strip().lower()


def _same_mesh_key_id(a: Any, b: Any) -> bool:
    na = _norm_mesh_key_id(a)
    nb = _norm_mesh_key_id(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    try:
        ia = int(na, 16) if na.startswith("0x") else (int(na, 10) if na.isdigit() else int(na, 16))
        ib = int(nb, 16) if nb.startswith("0x") else (int(nb, 10) if nb.isdigit() else int(nb, 16))
        return ia == ib
    except ValueError:
        return False


def _mesh_iv_index(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return max(0, min(0xFFFFFFFF, raw))
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return None
        try:
            val = int(s, 16) if (s.lower().startswith("0x") or _HEX8_RE.fullmatch(s)) else int(s, 10)
        except ValueError:
            return None
        return max(0, min(0xFFFFFFFF, val))
    return None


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
