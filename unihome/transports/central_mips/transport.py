# ruff: noqa: E402, F401, F811, F821, F822
"""CENTRAL_MIPS transport: control through a Xiaomi central hub's LAN TLS MQTT broker."""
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
import random
import ssl as _ssl
import statistics
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, fields, replace
from typing import Any

from unihome.core import bus as B
from unihome.core.bus import EventBus
from unihome.core.device_classify import NON_MIOT_DID_PREFIXES, is_sleepy_device_info
from unihome.core.native import get_native_core
from unihome.core.types import (
    ActionCall,
    DeviceInfo,
    Event,
    PropKey,
    PropValue,
    TransportKind,
    is_write_ok,
)
from unihome.net.backoff import Backoff, capped_doubling, extended_delay, stable_after
from unihome.net.engine import (
    cancel_tasks,
    chunked,
    finish_cleanup,
    record_connected,
    spawn_bg_task,
    tcp_probe,
)
from unihome.transports._common import (
    is_presence_model,
    is_strict_int,
    normalize_excluded,
    should_emit_prop,
)
from unihome.transports.base import AmbiguousTransportError, NotSupported, Transport, TransportError

from . import mdns, protocol as P
from .browser import OneShotBrowser
from .certs import (
    CertProvider,
    CertSlot,
    CertsUnavailable,
    _classify_cert_blocks,
    build_ssl_context_with_pin,
    cert_common_name,
    cert_der_sha256_all,
    cert_pins_for_bundle,
    load_cert_chain_pem,
    peer_common_name,
    peer_common_name_der,
    uid_from_cn,
)
from .mqtt import MqttClient, MqttError
from .renew import cert_not_after
from .ssh_bridge import (
    CentralSshBridge,
    CentralSshConfig,
    CentralSshError,
    CentralSshProbe,
    probe_central_ssh,
)

_LOG = logging.getLogger(__name__)
_PROP_DIFF_CACHE_CLS = get_native_core().PropDiffCache

CODE_TIMEOUT = -704001   # request timed out (local code, not from the hub)
CODE_NO_RESULT = -704002  # hub reply did not mention this property

_SUB_CHUNK = 32
_CONFIRMED_ONLINE_TTL_S = 1800.0
_REFRESH_RETRY_MIN = 0.5   # s, first retry of a failed devListChange re-read
_REFRESH_RETRY_MAX = 30.0
_NON_MIOT_PREFIXES = NON_MIOT_DID_PREFIXES
_NON_MIOT_PROTOCOLS = frozenset(p.rstrip(":") for p in _NON_MIOT_PREFIXES)
_ORIG_BUILD_SSL = build_ssl_context_with_pin


def _build_ssl_context_and_pins(bundle: Any) -> tuple[_ssl.SSLContext, frozenset[str] | None]:
    """Single-pass mTLS context + acceptable peer leaf pin set for *bundle*."""
    ctx = _ssl.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = _ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = False
    pins: frozenset[str] | None = None
    ca_blocks, leaf_blocks, leaf_ders = _classify_cert_blocks(bundle.ca_pem)
    if ca_blocks and not leaf_blocks:
        ctx.verify_mode = _ssl.CERT_REQUIRED
        ctx.verify_flags |= getattr(_ssl, "VERIFY_X509_PARTIAL_CHAIN", 0)
        ctx.load_verify_locations(cadata=b"".join(ca_blocks).decode("ascii"))
    else:
        ctx.verify_mode = _ssl.CERT_NONE
        if leaf_ders:
            pins = frozenset(hashlib.sha256(der).hexdigest() for der in leaf_ders)
        else:
            pins = frozenset(cert_der_sha256_all(bundle.ca_pem)) or None
            if not pins:
                raise ValueError("no PEM certificate found")
    load_cert_chain_pem(ctx, bundle.cert_pem, bundle.key_pem, prefix="unihome-mips-")
    return ctx, pins


def _select_cert_client_id(
    bundle: Any,
    cfg_cid: str | None,
    cur_cid: str | None,
    *,
    cn: str | None = None,
) -> str:
    bundle_cid = str(getattr(bundle, "client_id", "") or "").strip() if bundle is not None else ""
    candidates = [c for c in (bundle_cid, str(cfg_cid or "").strip(), str(cur_cid or "").strip()) if c]
    if bundle is not None:
        if cn is None:
            cn = cert_common_name(bundle.cert_pem)
        parts = cn.split(".")
        if len(parts) >= 4 and parts[0] == "mips" and len(parts[2]) == 40:
            cn_hash = parts[2].lower()
            for cand in candidates:
                if hashlib.sha1(cand.encode("utf-8")).hexdigest() == cn_hash:
                    return cand
    return (
        str(cfg_cid or "").strip()
        or bundle_cid
        or str(cur_cid or "").strip()
        or _fallback_client_id()
    )


@dataclass(slots=True)
class CentralMipsConfig:
    """Every field has a default; an empty dict is a working config.

    `host`/`port` pin the hub (else mDNS browse picks it each connect);
    `client_id` overrides the id that comes with the cert bundle.
    """
    enabled: bool = True
    host: str | None = None
    port: int | None = None
    client_id: str | None = None
    home_mid_hex: str | None = None
    group_id: str | None = None       # cloud home group_id; picks this home's hub
    expected_uid: str | None = None
    # Hub protocol fact (docs/central-protocol.md): timing as the hub path uses it
    request_timeout: float = P.REQUEST_TIMEOUT
    connect_timeout: float = 5.0
    keepalive: int = P.KEEPALIVE
    reconnect_min: float = P.RECONNECT_MIN
    reconnect_max: float = P.RECONNECT_MAX
    discover_timeout: float = 2.0
    rediscover_interval: float = 30.0
    cert_check_interval: float = 300.0  # while connected: pick up a renewed cert this often
    ssh_upgrade_interval: float = 60.0  # background SSH fast-link upgrade probe while on mTLS
    devlist_timeout: float | None = None
    ssh: dict[str, Any] | None = None   # optional CentralSshConfig dict for SSH fast-link
    hubs: list[dict[str, Any]] = field(default_factory=list)
    _hubs_seeded: bool = False

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> CentralMipsConfig:
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (d or {}).items() if k in names and v is not None})


_load_split_part('_transport_centralmipstransport_1_1', globals())
_load_split_part('_transport_centralmipstransport_2_2', globals())
_load_split_part('_transport_centralmipstransport_3_3', globals())
class CentralMipsTransport(_CentralMipsTransportSplitMixin1, _CentralMipsTransportSplitMixin2, _CentralMipsTransportSplitMixin3, Transport):
    kind = TransportKind.CENTRAL_MIPS
    # One key per get_props call in a full refresh: the hub reads a device one key per round
    # trip (serialised per device), so batching a whole device only adds up round trips under
    # one attempt timeout and causes slow Mesh/BLE devices to time out.
    read_batch = 1
    def __init__(
        self,
        bus: EventBus,
        config: CentralMipsConfig | dict[str, Any] | None = None,
        *,
        cert_provider: CertProvider | None = None,
        browser: mdns.Browser | None = None,
        ssh_bridge_factory: Callable[[CentralSshConfig], CentralSshBridge] | None = None,
        seed_devices: Callable[[], Iterable[DeviceInfo]] | None = None,
    ) -> None:
        super().__init__(bus)
        cfg = config if isinstance(config, CentralMipsConfig) else CentralMipsConfig.from_dict(config)
        self.config = cfg
        # default provider is an empty slot the cloud account sync fills later
        self.cert_provider: CertProvider = cert_provider if cert_provider is not None else CertSlot()
        self._browser: mdns.Browser = browser if browser is not None else OneShotBrowser()
        self._ssh_bridge_factory = ssh_bridge_factory
        self._seed_devices = seed_devices
        self._ssh_bridge: CentralSshBridge | None = None
        self._starting_bridge: CentralSshBridge | None = None
        self._ssh_warned: bool = False
        self.channel: str | None = None
        self._host, self._port = cfg.host, cfg.port
        self._home_mid = bytes.fromhex(cfg.home_mid_hex) if cfg.home_mid_hex else None
        self._expected_uid = cfg.expected_uid
        self.client_id = cfg.client_id or ""
        self.request_timeout = cfg.request_timeout
        self.connect_timeout = cfg.connect_timeout
        self.keepalive = cfg.keepalive
        self._rmin, self._rmax = cfg.reconnect_min, cfg.reconnect_max
        self._discover_timeout = cfg.discover_timeout
        self._rediscover = cfg.rediscover_interval
        self._no_hub_backoff = Backoff(self._rediscover, max(self._rediscover, 600.0), jitter="spread")
        self._topic_cid: str | None = None
        self._reply_topic: str = ""
        self._devlist_topics: tuple[str, str] = ("", "")
        self._update_topic_cache()
        self._cert_gen: int | None = None
        self._ssl_cache: tuple[Any, Any, Any, Any, str, str, float | None] | None = None
        self._upgraded_ssh_probe: CentralSshProbe | None = None
        self._drop_task: asyncio.Task | None = None
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        # idle | waiting_certs | cert_rejected | no_hub | connecting | connected | disabled
        self.state = "idle"
        self._cert_pem: bytes | None = None
        self.cert_expires_at: float | None = None
        self._cert_poke = asyncio.Event()

        self._mqtt: MqttClient | None = None
        self._supervisor: asyncio.Task | None = None
        self._lost: asyncio.Event = asyncio.Event()
        self._stopping = False
        self._req_id = random.randint(0, P.U32_MAX - 1)
        self._did_locks: dict[str, asyncio.Lock] = {}
        self._pending: dict[int, asyncio.Future] = {}
        self._inflight = asyncio.Semaphore(16)
        self._read_inflight = asyncio.Semaphore(3)
        self._last_op_rtt_ms: dict[str, float] = {}
        self._rtt_seed = False
        self._rtt_spike_pending: bool = False
        self._deferred_devices: tuple[dict[str, DeviceInfo], dict[str, DeviceInfo]] | None = None
        self._devices: dict[str, DeviceInfo] = {}
        self._confirmed_online_dids: dict[str, float] = {}
        self._subscribed: set[str] = set()
        self._pushed_keys: dict[str, dict[tuple[int, int], float]] = {}
        self._prop_diff = _PROP_DIFF_CACHE_CLS(32768)
        self._unsub_prop: Callable[[], None] | None = self.bus.subscribe(B.PROP, self._on_bus_prop)
        self._excluded: set[str] = set()
        self._devlist_known = False
        self._refresh_task: asyncio.Task | None = None
        self._changed: set[str] = set()
        self._devlist_timeouts: int = 0
        self._ever_connected: bool = False
        self._initial_setup: bool = False
        self._local_bus: bool = False
        self._consec_fails: int = 0
        self.idle_hub: bool = False
        self.endpoint: tuple[str, int] | None = None
        self._last_good_endpoint: tuple[str, int] | None = None
        self._last_failed_endpoint: tuple[str, int] | None = None
        self._hubs_seeded: bool = bool(cfg._hubs_seeded)
        self._hub_pool: list[tuple[str, int]] = []
        for h in cfg.hubs:
            if isinstance(h, dict) and h.get("host"):
                ep = (str(h["host"]), int(h.get("port") or mdns.DEFAULT_PORT))
                if ep not in self._hub_pool:
                    self._hub_pool.append(ep)
        if self._host and (self._host, self._port or mdns.DEFAULT_PORT) not in self._hub_pool and self._hubs_seeded:
            self._hub_pool.insert(0, (self._host, self._port or mdns.DEFAULT_PORT))
        self._connected_at: float = 0.0
        if self._host:
            self.health.instance_id = f"{self._host}:{self._port or 18883}"
        elif cfg.ssh and cfg.ssh.get("host"):
            self.health.instance_id = f"ssh:{cfg.ssh['host']}"
        elif cfg.group_id:
            self.health.instance_id = str(cfg.group_id)
        elif self.client_id:
            self.health.instance_id = self.client_id
        else:
            self.health.instance_id = f"central_mips:{id(self):x}"


_FALLBACK_ID: str | None = None


def _fallback_client_id() -> str:
    """Numeric per-process id, used only when neither config nor cert supplies one."""
    global _FALLBACK_ID
    if _FALLBACK_ID is None:
        _FALLBACK_ID = str(random.SystemRandom().randint(10**11, 10**12 - 1))
    return _FALLBACK_ID


def _flag_enabled(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return v.strip().lower() not in ("false", "0", "no")
    return bool(v)


def _unwrap_get_item(res: dict[str, Any], k: PropKey) -> dict[str, Any]:
    if "value" in res or "result" not in res:
        return res
    inner = res["result"]
    if isinstance(inner, dict):
        return inner
    if isinstance(inner, list):
        dicts = [x for x in inner if isinstance(x, dict)]
        for item in dicts:
            if (
                item.get("siid") == k.siid
                and item.get("piid") == k.piid
                and (item.get("did") in (None, "", k.did) or str(item.get("did")) == k.did)
            ):
                return item
        if len(dicts) == 1:
            return dicts[0]
    return res


def _int_code(v: Any) -> int | None:
    return v if is_strict_int(v) else None


def _set_code(res: Any, did: str) -> int:
    """Code of a single set_properties rpc reply."""
    if isinstance(res, dict):
        items = res.get("result")
        if isinstance(items, list):
            matched: dict[str, Any] | None = None
            dicts = [it for it in items if isinstance(it, dict)]
            for it in dicts:
                item_did = it.get("did")
                if item_did not in (None, "") and str(item_did) == did:
                    matched = it
                    break
            if matched is None and len(dicts) == 1 and dicts[0].get("did") in (None, ""):
                matched = dicts[0]
            if matched is not None:
                code = _int_code(matched.get("code"))
                if code is not None:
                    return 0 if is_write_ok(code) else code
            if items in (["ok"], [0]):
                return 0
        elif isinstance(items, dict):
            code = _int_code(items.get("code"))
            if code is not None:
                return 0 if is_write_ok(code) else code
        elif items == "ok" or (is_strict_int(items) and items == 0):
            return 0
        if isinstance(res.get("error"), dict):
            code = _int_code(res["error"].get("code"))
            return code if code is not None and code != 0 else CODE_NO_RESULT
        top_code = _int_code(res.get("code"))
        if top_code is not None:
            return 0 if is_write_ok(top_code) else top_code
    return CODE_NO_RESULT


def _parse_devlist(result: Any) -> list[DeviceInfo]:
    raw = result.get("devList", result) if isinstance(result, dict) else result
    items: list[tuple[str, dict]] = []
    if isinstance(raw, dict):
        items = [(str(k), v) for k, v in raw.items() if isinstance(v, dict)]
    elif isinstance(raw, list):
        items = [(str(v.get("did", "")), v) for v in raw if isinstance(v, dict)]
    out = []
    for did, v in items:
        if not did:
            continue
        raw_urn = v.get("urn") if v.get("urn") is not None else v.get("spec_type")
        # Hub protocol fact (docs/central-protocol.md): an entry without name/urn/model is not usable
        if raw_urn is None or v.get("name") is None or v.get("model") is None:
            continue
        online = v.get("online")
        extra = {k: v[k] for k in ("specV2Access", "pushAvailable", "fw_version") if k in v}
        out.append(DeviceInfo(
            did=did,
            model=str(v.get("model", "")),
            name=str(v.get("name", "")),
            urn=str(raw_urn),
            parent_did=str(v["parent_did"]) if v.get("parent_did") else None,
            protocol=str(v.get("protocol", "")),
            online=bool(online) if online is not None else None,
            extra=extra,
        ))
    return out


__all__ = ["CODE_NO_RESULT", "CODE_TIMEOUT", "CentralMipsConfig", "CentralMipsTransport"]
