from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'stack' == '__init__' else _il.import_module('.stack', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

_T = TypeVar("_T")
_LOG = logging.getLogger(__name__)
_NON_LAN_PROTOS = frozenset({"ble", "bt", "mesh", "zigbee", "subdevice"})
def _is_valid_miio_token(token: str | None) -> bool:
    if not token:
        return False
    tok = str(token).strip().lower()
    if len(tok) != 32 or tok in ("0" * 32, "f" * 32):
        return False
    try:
        bytes.fromhex(tok)
    except ValueError:
        return False
    return True
def _is_token_only_miio_candidate(d: DeviceInfo) -> bool:
    if not str(d.did).isdigit() or d.parent_did:
        return False
    if (d.protocol or "").strip().lower() in _NON_LAN_PROTOS:
        return False
    if not _is_valid_miio_token(d.token):
        return False
    pid = d.extra.get("pid") if isinstance(d.extra, Mapping) else None
    if pid is not None and not isinstance(pid, bool):
        pid_s = str(pid).strip()
        if pid_s:
            try:
                if int(pid_s) not in (0, 8, 12, 23):
                    return False
            except ValueError:
                pass
    return True
def _is_miio_lan_candidate(d: DeviceInfo) -> bool:
    if not d.token:
        return False
    if d.did.startswith("blt.") or d.parent_did:
        return False
    if (d.protocol or "").strip().lower() in _NON_LAN_PROTOS:
        return False
    if d.ip is None:
        return _is_token_only_miio_candidate(d)
    try:
        addr = ipaddress.ip_address(str(d.ip).strip())
    except ValueError:
        return False
    return addr.is_private and not addr.is_loopback and not addr.is_link_local and not addr.is_unspecified
def _miio_lan_candidates(raw_devs: Iterable[DeviceInfo], *, already_filtered: bool = False) -> list[DeviceInfo]:
    from unihome.core.customizes.miio2miot import is_unsupported_legacy
    from unihome.core.device_classify import is_sleepy_device_info
    from unihome.transports.miio_lan.roborock import is_roborock_miio

    cands = list(raw_devs) if already_filtered else [d for d in raw_devs if _is_miio_lan_candidate(d)]
    ip_counts = Counter(d.ip for d in cands if d.ip is not None)
    gw_ips = {
        d.ip for d in cands
        if d.ip is not None and (".router." in (d.model or "").lower() or ".gateway." in (d.model or "").lower())
    }
    out: list[DeviceInfo] = []
    for d in cands:
        model = (d.model or "").lower()
        if ".router." in model or (is_unsupported_legacy(d.model) and not is_roborock_miio(d.model)):
            continue
        if is_sleepy_device_info(d):
            continue
        if d.ip is not None and (ip_counts[d.ip] > 2 or d.ip in gw_ips) and ".gateway." not in model:
            continue
        out.append(d)
    return out
_CHILD_UNSUPPORTED_GW_PREFIXES = ("lumi.gateway.", "xiaomi.gateway.", "xiaomi.router.", "aqara.gateway.")
def _miio_lan_subdevices(raw_devs: Iterable[DeviceInfo], parent_devs: Iterable[DeviceInfo]) -> list[DeviceInfo]:
    """Sub-devices behind non-gateway/router Wi-Fi MIoT parents (e.g. VRF AC controllers)."""
    parent_dids = {
        d.did for d in parent_devs
        if not (d.model or "").strip().lower().startswith(_CHILD_UNSUPPORTED_GW_PREFIXES)
    }
    if not parent_dids:
        return []
    return [
        d for d in raw_devs
        if d.parent_did in parent_dids
        and d.did not in parent_dids
        and not d.did.startswith("blt.")
        and (d.protocol or "").strip().lower() not in ("ble", "bt", "mesh")
    ]
async def _collect_miio_lan_devices(raw_devs: Iterable[DeviceInfo]) -> tuple[list[DeviceInfo], list[DeviceInfo]]:
    raw_all = list(raw_devs)
    cands = [d for d in raw_all if _is_miio_lan_candidate(d)]
    if not cands:
        return [], []
    if any(d.model and ".router." not in d.model.lower() for d in cands):
        from unihome.core.customizes import miio2miot

        if not miio2miot._use_rodata() and miio2miot._data.cache_info().currsize == 0:
            await asyncio.to_thread(miio2miot._data)
    fresh = _miio_lan_candidates(cands, already_filtered=True)
    subs = _miio_lan_subdevices(raw_all, fresh) if fresh else []
    return fresh, subs
CENTRAL_SERVICE = "_miot-central._tcp.local."
DEFAULT_XIAOMIHUB_HOST = "127.0.0.1"
DEFAULT_XIAOMIHUB_PORT = 1883
DEFAULT_LINK_SOCKETS = ("/var/run/xiaomihub/link.sock", "/tmp/xiaomihub/link.sock")
DEFAULT_LINK_TCP_PORT = 18089
#: Documented defaults. A missing key means exactly this value.
DEFAULT_OPTIONS: dict[str, Any] = {
    "transports": {},        # {kind: {"enabled": bool|None, "priority": int, "options": {...}}}
    "miio_devices": [],      # [{"did","ip","token","model","name"}] added to what the token provider knows
    "xiaomihub": {"host": DEFAULT_XIAOMIHUB_HOST, "port": DEFAULT_XIAOMIHUB_PORT},
    "gateways": [],          # rooted gateways, [{"host": ...}], filled by the root wizard
    "platforms": {},         # {name: {"enabled", "transports": {...}}}, see unihome.platforms.builder
    "ble": {"enabled": True, "local_radio": False},   # plus BleSettings fields
    "central": {"ca_pem": "", "pins": {}},   # hub CA; else TOFU pins {host: {ca_pem, sha256}}
    "router": {},            # RouterConfig field overrides, e.g. {"attempt_timeout": 5}
    "hub": {"validate": True},
    "probe_timeout": 0.5,
    "browse_timeout": 3.0,
}
# ---- providers ---------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class ServiceRecord:
    name: str
    host: str
    port: int
    properties: Mapping[str, str] = field(default_factory=dict)
@runtime_checkable
class TokenProvider(Protocol):
    """Cached, non-blocking view of what a cloud login knows. Values are never logged."""

    def devices(self) -> Iterable[DeviceInfo]:
        """Devices with ``ip`` and ``token`` where known (miio LAN) and their rooms in ``extra``."""

    def cloud(self) -> Mapping[str, Any] | None:
        """Opaque cloud session for the cloud transports, or None when not logged in."""
@runtime_checkable
class CertProvider(Protocol):
    def central_cert(self) -> Any | None:
        """Client certificate material for the central hub, or None."""
@runtime_checkable
class ZeroconfBrowser(Protocol):
    async def browse(self, service_type: str, timeout: float = 3.0) -> list[ServiceRecord]:
        """Browse only. Implementations must never register or advertise a service."""
ProbeFn = Callable[[str, int, float], Awaitable[bool]]
async def tcp_probe(host: str, port: int, timeout: float) -> bool:
    """Plain TCP connect, no payload. Used only for loopback or an explicitly configured host."""
    return (await _engine_tcp_probe(host, port, timeout=timeout)) is not None
@dataclass(slots=True)
class Providers:
    tokens: TokenProvider | None = None
    cert: CertProvider | None = None
    bindkeys: Any | None = None          # unihome.ble.KeyProvider
    zeroconf: ZeroconfBrowser | None = None
    probe: ProbeFn | None = None         # defaults to tcp_probe
    spec_loader: Any | None = None       # unihome.core.spec.SpecLoader
    overrides: Any | None = None         # unihome.core.entities.Overrides
    socket_present: Callable[[str], bool] | None = None   # xiaomihub link socket check (tests)
    #: Aqara LAN passwords: ``{host: password}`` or ``host -> password | None`` (secret store)
    aqara_lan_passwords: Mapping[str, str] | Callable[[str], str | None] | None = None
    #: Aqara cloud API client, or a zero-argument callable returning one
    aqara_cloud_api: Any | None = None
    #: ``(key, value)`` -> None/awaitable: store a learned option (e.g. ``central_pins``)
    persist: Callable[[str, Any], Any] | None = None
    tls_fetch: Any | None = None         # central TOFU certificate fetch (tests)
    root_ca_paths: tuple[str, ...] = ()  # local files that may hold the Mijia Root CA
    haier_key: Any | None = None         # (device_id) -> (key, version) | None | key str
    haier_cloud: Any | None = None       # async () -> (HaierCloudClient, HaierCredentials) | None
    panasonic_cloud: Any | None = None   # async () -> (PanasonicChinaSession, device_tokens) | None

    @classmethod
    def from_account(cls, account: Any, **kw: Any) -> Providers:
        """Providers fed by one cloud account (:class:`unihome.account_providers.AccountProviders`
        or anything with ``devices/cloud/central_cert/key_provider``)."""
        keys = kw.pop("bindkeys", None)
        if keys is None and callable(getattr(account, "key_provider", None)):
            try:
                keys = account.key_provider()
            except ImportError:
                keys = None
        return cls(tokens=account, cert=account, bindkeys=keys, **kw)

    def aqara_lan_password(self, host: str) -> str | None:
        """Hook used by the Aqara platform's ``lan`` transport. Never logged."""
        src = self.aqara_lan_passwords
        if src is None:
            return None
        if callable(src):
            return src(host)
        return src.get(host)

    def aqara_cloud(self) -> Any | None:
        """Hook used by the Aqara platform's ``cloud`` transport."""
        api = self.aqara_cloud_api
        return api() if callable(api) else api
# ---- status ------------------------------------------------------------------

@dataclass(slots=True)
class TransportStatus:
    kind: TransportKind
    enabled: bool = False
    source: str = "none"      # "config" (explicit), "auto" (source found) or "none"
    reason: str = ""          # why it is off / what was found; never contains secrets
    error: str = ""           # construction failure, if any
    priority: int = 0
    extra_hubs: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "kind": self.kind.value, "enabled": self.enabled, "source": self.source,
            "reason": self.reason, "error": self.error, "priority": self.priority,
        }
        if self.extra_hubs:
            row["extra_hubs"] = [dict(h) for h in self.extra_hubs]
        return row
@dataclass(slots=True)
class BuildContext:
    """What a transport factory gets. ``options`` is JSON-like and already holds what was detected."""
    kind: TransportKind
    bus: EventBus
    options: dict[str, Any]
    providers: Providers
    devices: list[DeviceInfo] = field(default_factory=list)
TransportFactory = Callable[[BuildContext], Any]
#: kind -> module exposing ``create_transport(kind, bus, options, providers)``
TRANSPORT_MODULES: dict[TransportKind, str] = {
    TransportKind.XIAOMIHUB: "unihome.transports.xiaomihub",
    TransportKind.GATEWAY_ROOT: "unihome.transports.gateway_root",
    TransportKind.CENTRAL_MIPS: "unihome.transports.central_mips",
    TransportKind.CLOUD_MQTT: "unihome.transports.cloud",
    TransportKind.CLOUD_HTTP: "unihome.transports.cloud",
    TransportKind.MIIO_LAN: "unihome.transports.miio_lan",
    TransportKind.ESPHOME_MESH: "unihome.transports.esphome_mesh",
}
class FactoryUnavailable(RuntimeError):
    """The transport module is not installed."""
class SourceUnavailable(FactoryUnavailable):
    """The factory found its source gone (e.g. a cloud session without the OAuth part)."""
def _preload_modules_sync(names: Iterable[str]) -> None:
    """Import modules off the event loop so HA never warns on loop-thread imports."""
    for name in names:
        with contextlib.suppress(ImportError):
            importlib.import_module(name)
def _instance_key(kind: TransportKind, topts: Mapping[str, Any]) -> str:
    if kind is TransportKind.GATEWAY_ROOT:
        return str(topts.get("gateway_did") or topts.get("host") or "")
    if kind is TransportKind.CENTRAL_MIPS:
        host = str(topts.get("host") or "").strip()
        port = topts.get("port")
        if host:
            return f"{host}:{port or ''}"
        hubs = topts.get("hubs")
        if isinstance(hubs, list) and hubs and isinstance(hubs[0], Mapping):
            return f"{hubs[0].get('host') or ''}:{hubs[0].get('port') or ''}"
        ssh = topts.get("ssh")
        if isinstance(ssh, Mapping):
            return f"ssh:{ssh.get('host') or ''}:{ssh.get('port') or ''}"
    return kind.value
def _import(modname: str) -> Any:
    try:
        return importlib.import_module(modname)
    except ImportError as exc:
        raise FactoryUnavailable(f"{modname} not available ({exc})") from None
def default_factory(ctx: BuildContext) -> Any:
    """Build one transport through its package's ``create_transport(kind, bus, options, providers)``.

    A package that cannot be imported, or lacks ``create_transport``, raises
    :class:`FactoryUnavailable`. ``LookupError`` from a factory (its source vanished, e.g. the
    cloud session has no OAuth part) is reported the same way."""
    modname = TRANSPORT_MODULES.get(ctx.kind)
    if modname is None:
        raise FactoryUnavailable(f"no transport module for {ctx.kind.value}")
    create = getattr(_import(modname), "create_transport", None)
    if not callable(create):
        raise FactoryUnavailable(f"{modname}.create_transport not available")
    options = dict(ctx.options)
    if ctx.kind is TransportKind.MIIO_LAN:
        options["devices"] = list(ctx.devices)
    try:
        return create(ctx.kind, ctx.bus, options, ctx.providers)
    except LookupError as exc:
        raise SourceUnavailable(str(exc)) from None
@dataclass(slots=True)
class StackParts:
    """Replaceable collaborators, so tests and other hosts can inject fakes."""
    factories: dict[TransportKind, TransportFactory] = field(default_factory=dict)
    router_factory: Callable[..., Any] | None = None     # (transports, bus, router_options, priorities) -> router
    hub_factory: Callable[..., Any] | None = None        # (bus, router, providers, hub_options) -> hub
    ble_factory: Callable[..., Any] | None = None        # (bus, providers, ble_options) -> adapter
    ble_source_factory: Callable[..., Any] | None = None  # (adapter) -> source with async start/stop
    platform_registry: Any | None = None                   # unihome.platforms.PlatformRegistry
# ---- options -----------------------------------------------------------------

class StackOptionsError(ValueError):
    pass
def normalize_options(options: Mapping[str, Any] | None) -> tuple[dict[str, Any], list[str]]:
    """Fill defaults, validate types. Returns (options, warnings). Unknown keys only warn."""
    src = dict(options or {})
    warnings: list[str] = []
    out: dict[str, Any] = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                           for k, v in DEFAULT_OPTIONS.items()}
    for key, val in src.items():
        if key not in DEFAULT_OPTIONS:
            warnings.append(f"unknown option {key!r} ignored")
            continue
        default = DEFAULT_OPTIONS[key]
        if isinstance(default, dict):
            if not isinstance(val, Mapping):
                raise StackOptionsError(f"{key} must be a mapping")
            out[key] = {**default, **val}
        elif isinstance(default, list):
            if not isinstance(val, list):
                raise StackOptionsError(f"{key} must be a list")
            out[key] = list(val)
        else:
            if isinstance(val, bool) or not isinstance(val, (int, float)) or val <= 0:
                raise StackOptionsError(f"{key} must be a positive number")
            out[key] = float(val)
    tr: dict[TransportKind, dict[str, Any]] = {}
    for name, body in out["transports"].items():
        try:
            kind = TransportKind(str(name))
        except ValueError:
            raise StackOptionsError(f"unknown transport {name!r}") from None
        if not isinstance(body, Mapping):
            raise StackOptionsError(f"transports.{name} must be a mapping")
        enabled = body.get("enabled")
        if enabled is not None and not isinstance(enabled, bool):
            raise StackOptionsError(f"transports.{name}.enabled must be true, false or null")
        prio = body.get("priority", DEFAULT_PRIORITY[kind])
        if isinstance(prio, bool) or not isinstance(prio, int):
            raise StackOptionsError(f"transports.{name}.priority must be an integer")
        topts = body.get("options") or {}
        if not isinstance(topts, Mapping):
            raise StackOptionsError(f"transports.{name}.options must be a mapping")
        tr[kind] = {"enabled": enabled, "priority": prio, "options": dict(topts)}
    out["transports"] = tr
    return out, warnings
def _device_from_dict(d: Mapping[str, Any]) -> DeviceInfo:
    if not d.get("did") or not d.get("ip") or not d.get("token"):
        raise StackOptionsError("each miio_devices entry needs did, ip and token")
    return DeviceInfo(did=str(d["did"]), model=str(d.get("model", "")), name=str(d.get("name", "")),
                      ip=str(d["ip"]), token=str(d["token"]), protocol="wifi",
                      extra={k: v for k, v in d.items() if k not in ("did", "ip", "token", "model", "name")})
# ---- stack -------------------------------------------------------------------

def _is_loopback_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
def _should_drop_18883(host: str, h18883_name: str, other_ports: set[int]) -> bool:
    """Drop a 18883 hub entry when another port on the same host is preferred."""
    if 8883 in other_ports:
        return True
    non_18883 = [p for p in other_ports if p != 18883]
    if not non_18883:
        return False
    if not _is_loopback_host(host):
        return True
    return h18883_name in (host, f"{host}:18883", "")
def _dedup_endpoints(entries: Iterable[tuple[_T, str, int | None, str]]) -> list[_T]:
    """Deduplicate ``(item, host, port, name)`` endpoints, preferring non-18883 ports per host."""
    items: list[tuple[_T, str, int | None, str]] = []
    seen_hp: set[tuple[str, int | None]] = set()
    ports_by_host: dict[str, set[int]] = {}
    for item, host, port, name in entries:
        if not host:
            continue
        key = (host, port)
        if key in seen_hp:
            continue
        seen_hp.add(key)
        items.append((item, host, port, name))
        if port is not None:
            ports_by_host.setdefault(host, set()).add(port)
    return [
        item
        for item, host, port, name in items
        if not (
            port == 18883
            and _should_drop_18883(host, name, ports_by_host.get(host, set()))
        )
    ]
def _dedup_central_hubs(hubs: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate central hubs, preferring mDNS ports (e.g. 8883) over manual 18883 per host."""
    entries: list[tuple[dict[str, Any], str, int | None, str]] = []
    for raw in hubs:
        if not isinstance(raw, Mapping):
            continue
        host = str(raw.get("host") or "").strip()
        if not host:
            continue
        h = dict(raw)
        h["host"] = host
        raw_port = h.get("port")
        port = int(raw_port) if raw_port is not None else None
        entries.append((h, host, port, str(h.get("name") or "")))
    return _dedup_endpoints(entries)
def _dedup_service_records(records: Iterable[ServiceRecord]) -> list[ServiceRecord]:
    return _dedup_endpoints(
        (r, str(r.host or "").strip(), int(r.port), str(r.name or ""))
        for r in records
    )
def _iter_spec_props_with_siid(spec: Any):
    """Yield `(siid, prop)` pairs from any supported Spec shape."""
    iter_props = getattr(spec, "iter_props", None)
    if callable(iter_props):
        for prop in iter_props():
            siid = getattr(prop, "siid", None)
            if siid is not None:
                yield int(siid), prop
        return
    iter_properties = getattr(spec, "iter_properties", None)
    if callable(iter_properties):
        for siid, prop in iter_properties():
            yield int(siid), prop
        return
    raw_svcs = getattr(spec, "services", None)
    svcs = raw_svcs.values() if isinstance(raw_svcs, Mapping) else (raw_svcs or ())
    for svc in svcs:
        siid = getattr(svc, "siid", None)
        if siid is None:
            siid = getattr(svc, "iid", None)
        if siid is None:
            continue
        raw_props = getattr(svc, "properties", None)
        props = raw_props.values() if isinstance(raw_props, Mapping) else (raw_props or ())
        for prop in props:
            yield int(siid), prop
def _format_map_from_spec(spec: Any) -> dict[tuple[int, int], str]:
    formats: dict[tuple[int, int], str] = {}
    for siid, prop in _iter_spec_props_with_siid(spec):
        piid = getattr(prop, "piid", None)
        if piid is None:
            piid = getattr(prop, "iid", None)
        fmt = getattr(prop, "format", None)
        if piid is not None and fmt:
            formats[(siid, int(piid))] = str(fmt)
    return formats
def _range_map_from_spec(spec: Any) -> dict[tuple[int, int], tuple[float, float]]:
    ranges: dict[tuple[int, int], tuple[float, float]] = {}
    for siid, prop in _iter_spec_props_with_siid(spec):
        piid = getattr(prop, "piid", None)
        if piid is None:
            piid = getattr(prop, "iid", None)
        vr = getattr(prop, "value_range", None)
        if piid is None or vr is None:
            continue
        if isinstance(vr, (tuple, list)) and len(vr) >= 2:
            lo, hi = float(vr[0]), float(vr[1])
        else:
            lo_raw = getattr(vr, "min", None)
            hi_raw = getattr(vr, "max", None)
            if lo_raw is None or hi_raw is None:
                continue
            lo, hi = float(lo_raw), float(hi_raw)
        if hi > lo:
            ranges[(siid, int(piid))] = (lo, hi)
    return ranges
def _apply_spec_to_mesh_device(
    state: Any,
    mdev: Any,
    mnode_map: Any,
    formats: dict[tuple[int, int], str],
    ranges: dict[tuple[int, int], tuple[float, float]],
) -> None:
    """Propagate spec formats and ranges onto Mesh state and heal stale `uint8` 824E rules."""
    if formats:
        mdev.formats.update(formats)
    mdev_ranges = getattr(mdev, "prop_ranges", None)
    if ranges and isinstance(mdev_ranges, dict):
        mdev_ranges.update(ranges)
    if isinstance(mnode_map, dict) and mdev.pri_address in mnode_map:
        mnode = mnode_map[mdev.pri_address]
        if formats:
            mnode.formats.update(formats)
        mnode_ranges = getattr(mnode, "prop_ranges", None)
        if ranges and isinstance(mnode_ranges, dict):
            mnode_ranges.update(ranges)
    r_bri = mdev.learned_rules.get((2, 2))
    if r_bri is not None and r_bri.notify.upper() == "824E" and r_bri.fmt == "uint8":
        from unihome.ble.mesh import sig_lightness_uses_raw_u16

        if sig_lightness_uses_raw_u16(mdev.formats, mdev_ranges, (2, 2)):
            from unihome.transports.esphome_mesh.state import MeshRule

            state.record_learned_rule(
                mdev.did,
                MeshRule(siid=2, piid=2, fmt="uint16", index=r_bri.index, notify=r_bri.notify),
            )
