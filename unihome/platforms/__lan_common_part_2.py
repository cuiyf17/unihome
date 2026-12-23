# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if '_lan_common' == '__init__' else _il.import_module('._lan_common', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

RW: list[str] = ["read", "write", "notify"]
RO: list[str] = ["read", "notify"]
CODE_TIMEOUT = -2
CODE_NO_DATA = -4001
MDNS_ADDR = "224.0.0.251"
MDNS_PORT = 5353
_INSECURE_SSL_CTX: ssl.SSLContext | None = None
_T = TypeVar("_T")
def cached_insecure_ssl_context() -> ssl.SSLContext:
    """Return a module-cached client SSLContext with cert and hostname checks disabled."""
    global _INSECURE_SSL_CTX
    if _INSECURE_SSL_CTX is None:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        _INSECURE_SSL_CTX = ctx
    return _INSECURE_SSL_CTX
def register_platform_spec(
    loader: Any,
    urn: str,
    spec_doc: Mapping[str, Any] | Callable[[], Mapping[str, Any]],
    model: str,
) -> None:
    """Register *spec_doc* with *loader* once (no I/O) and prime empty translations."""
    if loader is None:
        return
    trans = getattr(loader, "_trans", None)
    if isinstance(trans, dict):
        trans.setdefault(urn, {})
    cached = getattr(loader, "cached", None)
    if callable(cached) and cached(urn) is not None:
        return
    doc = spec_doc() if callable(spec_doc) else spec_doc
    add = getattr(loader, "add", None)
    if callable(add):
        add(dict(doc), model=model)
def make_lan_http_session(*, timeout: float = 5.0) -> Any:
    """Create an ``aiohttp.ClientSession`` with ``ThreadedResolver`` so ``.local`` mDNS works under ``aiodns``."""
    import aiohttp

    return aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(
            resolver=aiohttp.ThreadedResolver(),
            limit=16,
        ),
        connector_owner=True,
        timeout=aiohttp.ClientTimeout(total=max(0.5, float(timeout))),
    )
class LanHttpSessionMixin:
    """Shared lazy ``aiohttp.ClientSession`` lifecycle for single-host LAN HTTP clients."""

    __slots__ = ()
    _session: Any
    _owns_session: bool
    cfg: Any

    def _get_session(self) -> Any:
        if self._session is None or self._session.closed:
            self._session = make_lan_http_session(timeout=self.cfg.timeout)
            self._owns_session = True
        return self._session

    async def close(self) -> None:
        if self._owns_session and self._session is not None and not self._session.closed:
            await self._session.close()
        if self._owns_session:
            self._session = None
def coerce_bool(value: Any, *, strict: bool = False) -> bool:
    """Coerce wire/UI value to ``bool`` (optionally raising ``ValueError``)."""
    if isinstance(value, bool):
        return value
    parsed = safe_bool(value)
    if parsed is not None:
        return parsed
    if strict:
        raise ValueError(f"invalid boolean value: {value!r}")
    return False if isinstance(value, str) else bool(value)
def opt_int(
    raw: Any,
    default: int | None = None,
    *,
    allow_bool: bool = True,
    round_float: bool = True,
) -> int | None:
    """Parse optional int from JSON wire value."""
    if isinstance(raw, bool):
        return int(raw) if allow_bool else default
    if raw is None or raw == "":
        return default
    try:
        if round_float:
            fval = float(raw)
            if not math.isfinite(fval):
                return default
            return round(fval)
        return int(raw)
    except (TypeError, ValueError, OverflowError):
        return default
def cached_spec_doc(
    ns: dict[str, Any], key: str, builder: Callable[[], dict[str, Any]], *, alias: str = ""
) -> dict[str, Any]:
    """Lazily build and cache a spec dict in module globals *ns*."""
    doc = ns.get(key)
    if doc is None:
        doc = builder()
        ns[key] = doc
        if alias:
            ns[alias] = doc
    return doc
def cached_light_spec_doc(
    ns: dict[str, Any],
    key: str,
    *,
    urn: str,
    vendor_tag: str,
    description: str,
    ct_range: tuple[int, int, int] | None,
    has_brightness: bool = True,
    has_rgb: bool = True,
    alias: str = "",
) -> dict[str, Any]:
    """Lazily build and cache a ``light_spec_doc`` in module globals *ns*."""
    return cached_spec_doc(
        ns,
        key,
        lambda: light_spec_doc(
            urn=urn,
            vendor_tag=vendor_tag,
            description=description,
            has_brightness=has_brightness,
            ct_range=ct_range,
            has_rgb=has_rgb,
        ),
        alias=alias,
    )
def make_lazy_spec_getattr(
    mod_name: str, ns: dict[str, Any], builders: Mapping[str, Callable[[], dict[str, Any]]]
) -> Callable[[str], Any]:
    """Build module ``__getattr__`` for lazily-generated ``SPEC_DOC*`` dicts."""
    def _getattr(name: str) -> Any:
        fn = builders.get(name)
        if fn is not None:
            return cached_spec_doc(ns, name, fn)
        raise AttributeError(f"module {mod_name!r} has no attribute {name!r}")

    return _getattr
def format_http_base_url(host: str, port: int, *, tls: bool = False) -> str:
    """Format an IPv4/IPv6/hostname HTTP(S) base URL."""
    clean = host.strip().strip("[]")
    if ":" in clean:
        clean = f"[{clean}]"
    scheme = "https" if tls else "http"
    return f"{scheme}://{clean}:{int(port)}"
def props_map_to_values(
    did: str,
    mapping: Mapping[tuple[int, int], Any],
    *,
    source: TransportKind | None = None,
) -> list[PropValue]:
    """Convert a ``{(siid, piid): value}`` mapping to a ``list[PropValue]``."""
    return [
        PropValue(PropKey(did, siid, piid), val, source=source)
        for (siid, piid), val in mapping.items()
    ]
def coerce_port(val: Any, default: int) -> int:
    """Coerce *val* into ``1..65535`` (ignoring booleans), else return *default*."""
    if isinstance(val, bool) or val in (None, ""):
        return default
    try:
        p = int(val)
    except (TypeError, ValueError):
        return default
    return p if 1 <= p <= 65535 else default
def coerce_strict_port(raw_port: Any, default_port: int, name: str) -> int:
    """Validate optional explicit port in ``1..65535`` (raising ``ValueError``), else ``default_port``."""
    if raw_port not in (None, "") and not isinstance(raw_port, bool):
        p_check = int(raw_port)
        if not 1 <= p_check <= 65535:
            raise ValueError(f"{name} port out of range: {p_check}")
    return coerce_port(raw_port, default_port)
class SimpleLanPlatformMixin:
    """Shared static accessors for LAN Platform subclasses."""

    version = "1"
    _specs: tuple[Any, ...] = ()
    _discovery: tuple[Any, ...] = ()
    _catalog: Any = None
    _converters: Mapping[str, Any] = {}

    def _make_lan(self, bus: EventBus, opts: Mapping[str, Any], providers: Any) -> Transport:
        raise NotImplementedError

    def _setup_lan(
        self,
        converters: Mapping[str, Any],
        *,
        transport_desc: str,
        discovery: tuple[Any, ...],
        models: Iterable[Any],
        requires: tuple[str, ...] = ("host",),
        push: bool = True,
    ) -> None:
        from unihome.platforms.base import DeviceCatalog, TransportSpec

        self._converters = dict(converters)
        self._specs = (
            TransportSpec(
                "lan",
                TransportKind.MIIO_LAN,
                self._make_lan,
                local=True,
                push=push,
                requires=requires,
                description=transport_desc,
            ),
        )
        self._discovery = discovery
        self._catalog = DeviceCatalog(tuple(models))

    def _setup_single_lan(
        self,
        converter: Any,
        *,
        transport_desc: str,
        discovery: tuple[Any, ...],
        model: str,
        model_name: str,
        vendor: str,
        family: str,
        protocol: str,
        requires: tuple[str, ...] = ("host",),
        push: bool = True,
        verified: bool = True,
    ) -> None:
        from unihome.platforms.base import DeviceModel

        self._setup_lan(
            {converter.name: converter},
            transport_desc=transport_desc,
            discovery=discovery,
            requires=requires,
            push=push,
            models=(
                DeviceModel(
                    model=model,
                    name=model_name,
                    vendor=vendor,
                    role="device",
                    family=family,
                    protocol=protocol,
                    transports=("lan",),
                    converter=converter.name,
                    verified=verified,
                ),
            ),
        )

    def transports(self) -> tuple[Any, ...]:
        return self._specs

    def discovery(self) -> tuple[Any, ...]:
        return self._discovery

    def catalog(self) -> Any:
        return self._catalog

    def converters(self) -> dict[str, Any]:
        return dict(self._converters)
def expand_exports(groups: Mapping[str, Sequence[str]]) -> dict[str, tuple[str, str]]:
    """Expand ``{'.submod': ('SymA', ...)}`` into a lazy-export lookup dict."""
    return {sym: (mod, sym) for mod, syms in groups.items() for sym in syms}
def make_prefixed_did(prefix: str, ident: str) -> str:
    """Return ``<prefix><id>`` without duplicating *prefix*."""
    pfx = prefix if prefix.endswith(":") else f"{prefix}:"
    clean = str(ident or "").strip()
    return clean if clean.startswith(pfx) else f"{pfx}{clean}"
def make_mac_or_raw_did(
    prefix: str,
    identifier: str | bytes | bytearray,
    *,
    lower_mac: bool = False,
) -> str:
    """Build canonical ``<prefix><MAC>`` (if 12 hex chars) or ``<prefix><raw>`` identifier."""
    pfx = prefix if prefix.endswith(":") else f"{prefix}:"
    if isinstance(identifier, (bytes, bytearray)):
        compact = norm_mac_compact(identifier)
        return f"{pfx}{compact.lower() if lower_mac else compact}"
    raw = str(identifier or "").strip()
    if raw.startswith(pfx):
        raw = raw[len(pfx) :].strip()
    if "." in raw or (":" in raw and len(norm_mac_compact(raw)) != 12):
        return f"{pfx}{raw}"
    compact = norm_mac_compact(raw)
    if len(compact) == 12 and all(ch in "0123456789ABCDEF" for ch in compact):
        return f"{pfx}{compact.lower() if lower_mac else compact}"
    return f"{pfx}{raw}"
class BaseLanConverter:
    """Shared ``decode`` helper for converters implementing ``decode_map``."""

    __slots__ = ()

    name = ""
    _did_prefix = ""
    _fallback_did_keys: tuple[str, ...] = ("mac",)
    _decode_payload: Callable[[Mapping[str, Any]], dict[tuple[int, int], Any]] | None = None

    def decode_map(
        self,
        payload: Any,
        *,
        device: DeviceInfo | None = None,
    ) -> dict[tuple[int, int], Any]:
        del device
        if self._decode_payload is None or not isinstance(payload, Mapping):
            return {}
        return self._decode_payload(payload)

    def _fallback_did(self, payload: Any) -> str:
        raw = (
            next((payload.get(k) for k in self._fallback_did_keys if payload.get(k)), "unknown")
            if isinstance(payload, Mapping)
            else "unknown"
        )
        return make_prefixed_did(self._did_prefix, str(raw or "unknown"))

    def decode(
        self,
        payload: Any,
        *,
        device: DeviceInfo | None = None,
    ) -> tuple[list[PropValue], list[Event]]:
        props = self.decode_map(payload, device=device)
        if not props:
            return [], []
        did = device.did if device is not None else self._fallback_did(payload)
        return props_map_to_values(did, props, source=TransportKind.MIIO_LAN), []
def normalize_lan_device_entry(
    raw: Mapping[str, Any],
    *,
    default_port: int,
    passthrough_keys: Iterable[str] = (),
    strip_str_keys: Iterable[str] = (),
    host_keys: Iterable[str] = ("host", "ip"),
    require_key: str | None = None,
) -> dict[str, Any] | None:
    """Shared config-entry device normalizer for ``entry_platform_options``."""
    if raw.get("enabled") is False:
        return None
    host = ""
    for hk in host_keys:
        v = str(raw.get(hk) or "").strip()
        if v:
            host = v
            break
    if not host:
        return None
    if require_key is not None and not str(raw.get(require_key) or "").strip():
        return None
    entry: dict[str, Any] = {
        "host": host,
        "port": coerce_port(raw.get("port"), default_port),
    }
    for k in passthrough_keys:
        if k in raw and raw[k] not in (None, ""):
            entry[k] = raw[k]
    for k in strip_str_keys:
        if k in raw and raw[k] not in (None, ""):
            sv = str(raw[k]).strip()
            if sv:
                entry[k] = sv
    return entry
def resolve_lazy_export(
    pkg_name: str,
    pkg_globals: dict[str, Any],
    name: str,
    exports: Mapping[str, tuple[str, str]],
    platform_cls_getter: Callable[[], type[Any]],
    import_sub: Callable[[str], Any],
) -> Any:
    """Resolve package lazy attribute via static relative import callback (no ``importlib``)."""
    if name == "platform":
        val = platform_cls_getter()()
        pkg_globals["platform"] = val
        return val
    target = exports.get(name)
    if target is None:
        raise AttributeError(f"module {pkg_name!r} has no attribute {name!r}")
    mod = import_sub(target[0])
    val = getattr(mod, target[1])
    pkg_globals[name] = val
    return val
_PKCS7_PADS = tuple(bytes([i]) * i for i in range(17))
def pkcs7_pad(data: bytes, block_size: int = 16) -> bytes:
    pad = block_size - (len(data) % block_size)
    if block_size == 16:
        return data + _PKCS7_PADS[pad]
    return data + bytes([pad]) * pad
def pkcs7_unpad(data: bytes, block_size: int = 16) -> bytes:
    if not data or len(data) % block_size != 0:
        raise ValueError("invalid padded block length")
    pad = data[-1]
    if pad < 1 or pad > block_size:
        raise ValueError("invalid PKCS#7 padding")
    if block_size == 16:
        if not data.endswith(_PKCS7_PADS[pad]):
            raise ValueError("invalid PKCS#7 padding bytes")
    elif data[-pad:] != bytes([pad]) * pad:
        raise ValueError("invalid PKCS#7 padding bytes")
    return data[:-pad]
def pack_rgb24(rgb: tuple[int, int, int]) -> int:
    r, g, b = rgb
    return ((int(r) & 0xFF) << 16) | ((int(g) & 0xFF) << 8) | (int(b) & 0xFF)
def unpack_rgb24(val: int) -> tuple[int, int, int]:
    iv = int(val)
    return ((iv >> 16) & 0xFF, (iv >> 8) & 0xFF, iv & 0xFF)
def spec_prop(
    iid: int,
    name: str,
    code: str,
    fmt: str,
    access: list[str],
    vendor_tag: str,
    **extra: Any,
) -> dict[str, Any]:
    """Build one MIoT-shaped property descriptor dict."""
    doc: dict[str, Any] = {
        "iid": iid,
        "type": f"urn:miot-spec-v2:property:{name}:{code}:{vendor_tag}:1",
        "description": extra.pop("description", name),
        "format": fmt,
        "access": access,
    }
    doc.update(extra)
    return doc
def extract_spec_loader(providers: Any) -> Any:
    """Return ``spec_loader`` from a provider object or mapping, or ``None``."""
    if providers is None:
        return None
    loader = getattr(providers, "spec_loader", None)
    if loader is None and isinstance(providers, Mapping):
        loader = providers.get("spec_loader")
    return loader
def normalize_lan_platform_options(
    options: Mapping[str, Any],
    key: str,
    normalize_entry: Callable[[Mapping[str, Any]], dict[str, Any] | None],
) -> dict[str, Any] | None:
    """Convert ``options[key]`` into ``platforms[key]`` options or ``None`` if disabled/empty."""
    raw = options.get(key)
    if not isinstance(raw, Mapping) or raw.get("enabled") is False:
        return None
    devices = raw.get("devices")
    if isinstance(devices, list):
        entries = [
            norm
            for item in devices
            if isinstance(item, Mapping) and (norm := normalize_entry(item)) is not None
        ]
    else:
        norm = normalize_entry(raw)
        entries = [norm] if norm is not None else []
    return {"enabled": True, "transports": {"lan": entries}} if entries else None
def parse_prefixed_did(prefix: str, did: str) -> str | None:
    """Return stripped identifier when *did* starts with *prefix* (e.g. ``'tplink:'``)."""
    pfx = prefix if prefix.endswith(":") else f"{prefix}:"
    if not did or not did.startswith(pfx):
        return None
    ident = did[len(pfx) :].strip()
    return ident or None
