# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'pool' == '__init__' else _il.import_module('.pool', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

_LOG = logging.getLogger(__name__)
GATT_PROXY_SERVICE_UUID = "00001828-0000-1000-8000-00805f9b34fb"
GATT_PROXY_DATA_IN_UUID = "00002add-0000-1000-8000-00805f9b34fb"
GATT_PROXY_DATA_OUT_UUID = "00002ade-0000-1000-8000-00805f9b34fb"
CAND_BACKOFF_MIN_S = 5.0
CAND_BACKOFF_MAX_S = 120.0
ROAM_RSSI_DELTA_DB = 6
ROAM_COOLDOWN_S = 30.0
_MAX_CANDIDATES = 256
_MAX_BACKOFF_ENTRIES = 256
_MAX_PROXY_TRACKERS = 256
_MAX_GATT_HANDLE_CACHE = 64
_MAX_HEALTH_SEEDS = 64
_GATT_SAR_PACE_S = 0.012
_RSSI_EWMA_ALPHA = 0.35
_MAX_CONCURRENT_ADV_PROXIES = 2
_STALE_GATT_RETRY_DELAY_S = 0.35
_AFFINITY_HYSTERESIS_DB = 6.0
_AFFINITY_COOLDOWN_S = 30.0
_AFFINITY_STALE_S = 180.0
_DEVICE_RSSI_TTL_S = 180.0
_MAX_AFFINITY_ENTRIES = 256
_MAX_DEVICE_RSSI_DEVICES = 256
_ROAM_IDLE_TX_S = 10.0
_ADV_CO_TX_GRACE_S = 0.0
_CO_TX_STAGGER_S = 0.025
_MAX_PROXIES_PER_DEV = 32
_SECONDARY_GATT_MIN_FREE_SLOTS = 2
_ELECTION_HYSTERESIS = 12.0
_ELECTION_MIN_HOLD_S = 60.0
_LOAD_BALANCE_SOFT_CAP = 4
_LOAD_BALANCE_PENALTY_DB = 0.6
_LOAD_BALANCE_MAX_PENALTY_DB = 4.0
_STALE_BLE_CONNECT_ERR_CODES = frozenset(
    {
        BLE_HCI_ERR_CONN_FAIL_TO_ESTABLISH,
        0x0B,
        0x0D,
        0x0E,
        0x0F,
        0x16,
        0x22,
        0x2A,
    }
)
def _finite_float(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        fval = float(val)
        if math.isfinite(fval):
            return fval
    return None
def _put_lru(mapping: collections.OrderedDict[Any, Any], key: Any, val: Any, limit: int) -> None:
    if key in mapping:
        mapping.move_to_end(key)
    mapping[key] = val
    while len(mapping) > limit:
        mapping.popitem(last=False)
def proxy_seeds_within_epsilon(
    cur: Mapping[str, Mapping[str, float]] | None,
    prev: Mapping[str, Mapping[str, float]] | None,
    *,
    rtt_abs_tol_ms: float = 0.5,
    rtt_rel_tol: float = 0.10,
    rssi_tol_db: float = 1.0,
    sr_tol: float = 0.02,
) -> bool:
    """Return True when two ``export_health_seeds()`` snapshots differ only within negligible jitter."""
    if prev is None:
        return not cur
    if cur is None:
        return not prev
    if len(cur) != len(prev) or cur.keys() != prev.keys():
        return False
    for pk, cur_vals in cur.items():
        prev_vals = prev.get(pk)
        if not isinstance(prev_vals, Mapping) or len(cur_vals) != len(prev_vals) or cur_vals.keys() != prev_vals.keys():
            return False
        for metric, raw_cur in cur_vals.items():
            raw_prev = prev_vals.get(metric)
            if not isinstance(raw_cur, (int, float)) or not isinstance(raw_prev, (int, float)):
                return False
            c_val = float(raw_cur)
            p_val = float(raw_prev)
            if metric == "rtt_ms":
                if abs(c_val - p_val) > max(rtt_abs_tol_ms, abs(p_val) * rtt_rel_tol):
                    return False
            elif metric == "ema_rssi":
                if abs(c_val - p_val) > rssi_tol_db:
                    return False
            elif metric == "success_rate":
                if abs(c_val - p_val) > sr_tol:
                    return False
            elif abs(c_val - p_val) > 1e-6:
                return False
    return True
def _prune_stale_entries(mapping: dict[tuple[str, str], Any], cutoff: float, *, cap_to: int = 0) -> None:
    stale = [k for k, v in mapping.items() if v.last_seen < cutoff]
    for k in stale:
        mapping.pop(k, None)
    while cap_to and len(mapping) > cap_to:
        mapping.pop(next(iter(mapping)))
def _find_cccd_handle(ch: Any) -> int:
    """Resolve the 0x2902 CCCD handle from ``cccd_handle`` or GATT descriptors."""
    direct = int(getattr(ch, "cccd_handle", 0) or 0)
    if direct > 0:
        return direct
    for desc in getattr(ch, "descriptors", None) or ():
        uuid = str(getattr(desc, "uuid", "") or "").strip().lower()
        if uuid.startswith("00002902-") or uuid in ("2902", "0x2902"):
            handle = int(getattr(desc, "handle", 0) or 0)
            if handle > 0:
                return handle
    return 0
def _is_stale_gatt_connect_error(exc: Exception, client: Any) -> bool:
    """Return True when a BLE connect failure indicates HCI ``0x3E`` or a stale/refused session."""
    code = int(getattr(exc, "error_code", 0) or getattr(client, "last_ble_error", 0) or 0)
    if code in _STALE_BLE_CONNECT_ERR_CODES or (code & 0xFF) == BLE_HCI_ERR_CONN_FAIL_TO_ESTABLISH:
        return True
    msg = str(exc).lower()
    return any(
        tok in msg
        for tok in ("0x3e", "err=62", "already connected", "already exists", "connection refused", "refused")
    )
class ConnectionBackoff(Backoff):
    """Exponential reconnect backoff with spread jitter and short-session storm guard."""

    __slots__ = ("settle_s", "stable_s")

    def __init__(
        self,
        min_s: float = 1.5,
        max_s: float = 30.0,
        *,
        factor: float = 1.8,
        spread: float = 0.2,
        stable_s: float = 15.0,
        settle_s: float = 1.0,
    ) -> None:
        super().__init__(
            float(min_s),
            max(float(min_s), float(max_s)),
            factor=float(factor),
            jitter="spread" if spread > 0.0 else "none",
            spread=float(spread),
        )
        self.stable_s = float(stable_s)
        self.settle_s = float(settle_s)

    def after_session(self, lasted: float) -> float:
        """Reset backoff only after a stable session; flapping sessions keep escalating."""
        return after_session(self, lasted, stable_s=self.stable_s, settle_s=self.settle_s)
class ProxyCircuitBreaker(CircuitBreaker):
    """Per-proxy circuit breaker (``closed -> open -> half_open``) with exponential cooldown."""

    __slots__ = ()

    def __init__(
        self,
        failures: int = 3,
        cooldown: float = 10.0,
        max_cooldown: float = 120.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(
            failures,
            float(cooldown),
            float(max_cooldown),
            clock,
            jitter=0.0,
        )
class ProxyHealth:
    """Per-proxy EWMA RSSI, ACK latency, Laplace-smoothed success rate & bearer TX counters."""

    __slots__ = (
        "adv_tx_err",
        "adv_tx_ok",
        "ema_ack_ms",
        "ema_rssi",
        "failures",
        "gatt_tx_err",
        "gatt_tx_ok",
        "last_ok",
        "successes",
    )

    def __init__(self) -> None:
        self.ema_rssi: float | None = None
        self.ema_ack_ms: float | None = None
        self.successes: float = 0.0
        self.failures: float = 0.0
        self.last_ok: float = 0.0
        self.gatt_tx_ok: int = 0
        self.gatt_tx_err: int = 0
        self.adv_tx_ok: int = 0
        self.adv_tx_err: int = 0

    def observe_rssi(self, rssi: int) -> None:
        val = float(rssi)
        if self.ema_rssi is None:
            self.ema_rssi = val
        else:
            self.ema_rssi = (1.0 - _RSSI_EWMA_ALPHA) * self.ema_rssi + _RSSI_EWMA_ALPHA * val

    def record_ack_latency(self, latency_ms: float) -> None:
        if not math.isfinite(latency_ms):
            return
        val = max(1.0, min(10000.0, float(latency_ms)))
        if self.ema_ack_ms is None:
            self.ema_ack_ms = val
        else:
            self.ema_ack_ms = (1.0 - _RSSI_EWMA_ALPHA) * self.ema_ack_ms + _RSSI_EWMA_ALPHA * val

    def record_outcome(self, ok: bool) -> None:
        if ok:
            self.successes += 1.0
            self.last_ok = time.monotonic()
        else:
            self.failures += 1.0
        if (self.successes + self.failures) >= 40.0:
            self.successes *= 0.5
            self.failures *= 0.5

    def record_gatt_tx(self, ok: bool) -> None:
        if ok:
            self.gatt_tx_ok += 1
        else:
            self.gatt_tx_err += 1
        self.record_outcome(ok)

    def record_adv_tx(self, ok: bool) -> None:
        if ok:
            self.adv_tx_ok += 1
        else:
            self.adv_tx_err += 1
        self.record_outcome(ok)

    @property
    def success_rate(self) -> float:
        return (self.successes + 1.5) / (self.successes + self.failures + 2.0)
def _mac_to_int(mac: str) -> int:
    return int.from_bytes(mac_to_bytes(mac), "big")
async def _write_gatt_chunks_paced(
    client: Any,
    addr_int: int,
    handle_in: int,
    chunks: list[bytes],
    *,
    timeout: float | None = None,
) -> None:
    """Write SAR chunks to ``0x2ADD`` with 12 ms inter-chunk pacing between SAR continuation chunks."""
    for idx, chunk in enumerate(chunks):
        if idx > 0 and chunks[idx - 1] and (chunks[idx - 1][0] >> 6) in (1, 2):
            await asyncio.sleep(_GATT_SAR_PACE_S)
        coro = client.ble_write_gatt(addr_int, handle_in, chunk, response=False)
        if timeout is not None:
            await asyncio.wait_for(coro, timeout=timeout)
        else:
            await coro
def _norm_proxy_alias(raw: Any) -> str:
    txt = str(raw or "").strip()
    if not txt:
        return ""
    hex_only = txt.replace(":", "").replace("-", "").replace(".", "")
    if len(hex_only) == 12:
        try:
            int(hex_only, 16)
            return ":".join(hex_only[i:i + 2].upper() for i in range(0, 12, 2))
        except ValueError:
            pass
    return txt.casefold()
def _mac_plus_offset(mac: str, delta: int) -> str:
    norm = _norm_proxy_alias(mac)
    parts = norm.split(":")
    if len(parts) != 6:
        return ""
    try:
        raw = [int(p, 16) for p in parts]
    except ValueError:
        return ""
    raw[5] = (raw[5] + delta) & 0xFF
    return ":".join(f"{b:02X}" for b in raw)
@dataclass(slots=True)
class ProxyConfig:
    """Configuration for a standalone ESPHome Bluetooth Proxy connection."""

    host: str
    port: int = 6053
    noise_psk: str = ""
    name: str = ""
    enabled: bool = True
    room: str = ""
    mac: str = ""

    @property
    def key(self) -> str:
        return self.name.strip() or f"{self.host}:{self.port}"

    def conn_sig(self) -> tuple[str, int, str, bool]:
        return (self.host, self.port, self.noise_psk, self.enabled)
@dataclass(slots=True)
class ProxyCandidate:
    """One RSSI-ranked ``0x1828`` Mesh GATT Proxy candidate seen through a proxy."""

    proxy_key: str
    ble_mac: str
    address_type: int
    rssi: int
    last_seen: float
    matched_addr: int | None = None
    ema_rssi: float | None = None
@dataclass(slots=True)
class _NearbyProxy:
    """Any ``0x1828`` Mesh GATT Proxy advertisement seen through a proxy."""

    proxy_key: str
    ble_mac: str
    address_type: int
    rssi: int
    last_seen: float
    service_data: bytes
    cached_nid: bytes = b""
    cached_topo_key: tuple[int, int] = (-1, -1)
    cached_matched: bool = False
    cached_matched_addr: int | None = None
@dataclass(slots=True)
class _DeviceProxyRssiSample:
    """Smoothed per-device RSSI measurement observed through one proxy."""

    ema_rssi: float
    last_seen: float
@dataclass(slots=True)
class DeviceProxyAffinity:
    """Hysteresis-stabilized primary/backup proxy assignment for one Mesh device."""

    owner_proxy: str
    backup_proxy: str = ""
    owner_rssi: float = -100.0
    assigned_at: float = 0.0
    preferred_bearer: str = ""
    ema_ack_ms: float | None = None
    last_ack_at: float = 0.0
@dataclass(slots=True)
class ActiveGattSession:
    """Active ``0x1828`` Mesh GATT Proxy connection."""

    proxy_key: str
    ble_mac: str
    ble_addr_int: int
    mtu: int
    handle_data_in: int
    handle_data_out: int
    connected_at: float
    rssi: int = -75
    last_tx_at: float = 0.0
    sar: meshmod.ProxyAssembler = field(default_factory=meshmod.ProxyAssembler)
    ema_rssi: float | None = None
    generation: int = 0
