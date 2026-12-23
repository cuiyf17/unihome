from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'cloud' == '__init__' else _il.import_module('.cloud', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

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
LEGACY_BACKUP_TOKEN_KEY = "unihome.cloud_legacy_token"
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
