# ruff: noqa: E402, F401, F811, F821, F822
"""Multi-node ESPHome Bluetooth Proxy pool, 0x1828 GATT roaming & 0x2A ADV-TX cascade."""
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
import collections
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
import contextlib
from dataclasses import dataclass, field
import hmac
import inspect
import json
import logging
import math
import time
from typing import Any

from unihome.ble import mesh as meshmod
from unihome.ble.ad import Advertisement
from unihome.ble.adapter import BleAdapter
from unihome.ble.mibeacon import mac_to_bytes
from unihome.core.types import TransportKind
from unihome.net.backoff import Backoff, after_session
from unihome.net.engine import finish_cleanup
from unihome.router.breaker import BreakerState, CircuitBreaker

from .api import (
    BLE_HCI_ERR_CONN_FAIL_TO_ESTABLISH,
    BLE_PROXY_FEATURE_ACTIVE_CONNECTIONS,
    BLE_PROXY_FEATURE_PASSIVE,
    BLE_PROXY_FEATURE_REMOTE_CACHING,
    EspHomeApiError,
    EspHomeProxyClient,
    GattService,
    _spawn_bg_task,
)
from .state import MeshStateStore
_load_split_part('_pool_part_6', globals())
_load_split_part('_pool_part_7', globals())


_load_split_part('_pool_esphomeproxypool_1_1', globals())
_load_split_part('_pool_esphomeproxypool_2_2', globals())
_load_split_part('_pool_esphomeproxypool_3_3', globals())
_load_split_part('_pool_esphomeproxypool_4_4', globals())
_load_split_part('_pool_esphomeproxypool_5_5', globals())
class EspHomeProxyPool(_EspHomeProxyPoolSplitMixin1, _EspHomeProxyPoolSplitMixin2, _EspHomeProxyPoolSplitMixin3, _EspHomeProxyPoolSplitMixin4, _EspHomeProxyPoolSplitMixin5):
    """Multi-proxy ``0x1828`` GATT pool, ``0x2A`` ADV-TX cascade & ``BleAdapter`` fan-out."""
    def __init__(
        self,
        adapter: BleAdapter,
        state: MeshStateStore,
        *,
        decoder: meshmod.MeshDecoder | None = None,
        correlator: meshmod.TxCorrelator | None = None,
        external_gatt_active: Callable[[], bool] | None = None,
        source: TransportKind | None = None,
        candidate_ttl_s: float = 45.0,
        roam_delta_db: int = ROAM_RSSI_DELTA_DB,
        roam_cooldown_s: float = ROAM_COOLDOWN_S,
        max_gatt_sessions: int = 2,
        client_factory: Callable[[ProxyConfig], EspHomeProxyClient] | None = None,
        on_gatt_connected: Callable[[ActiveGattSession], None] | None = None,
        on_gatt_disconnected: Callable[[], None] | None = None,
    ) -> None:
        self.adapter = adapter
        self.state = state
        self.decoder = decoder
        self.correlator = correlator or meshmod.TxCorrelator()
        self._external_gatt_active = external_gatt_active
        self._source = source if source is not None else TransportKind.ESPHOME_MESH
        self._candidate_ttl_s = float(candidate_ttl_s)
        self._roam_delta_db = int(roam_delta_db)
        self._roam_cooldown_s = float(roam_cooldown_s)
        self._max_gatt_sessions = max(1, min(4, int(max_gatt_sessions)))
        self._client_factory = client_factory
        self._on_gatt_connected = on_gatt_connected
        self._on_gatt_disconnected = on_gatt_disconnected

        self._configs: dict[str, ProxyConfig] = {}
        self._clients: dict[str, Any] = {}
        self._proxy_aliases: dict[str, str] = {}
        self._shared_nodes: set[str] = set()
        self._excluded_sources: set[str] = set()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._proxy_gen_seq: int = 0
        self._proxy_gens: dict[str, int] = {}
        self._proxy_disc_events: dict[str, asyncio.Event] = {}
        self._candidates: dict[tuple[str, str], ProxyCandidate] = {}
        self._nearby_proxies: dict[tuple[str, str], _NearbyProxy] = {}
        self._cand_backoff: dict[tuple[str, str], tuple[Backoff, float]] = {}
        self._breakers: dict[str, ProxyCircuitBreaker] = {}
        self._health: dict[str, ProxyHealth] = {}
        self._health_seeds: collections.OrderedDict[str, dict[str, float]] = collections.OrderedDict()
        self._gatt_handle_cache: collections.OrderedDict[str, tuple[int, int, int]] = collections.OrderedDict()
        self._session: ActiveGattSession | None = None
        self._sessions: dict[str, ActiveGattSession] = {}
        self._primary_key: str = ""
        self._device_proxy_rssi: collections.OrderedDict[str, dict[str, _DeviceProxyRssiSample]] = collections.OrderedDict()
        self._device_affinity: collections.OrderedDict[str, DeviceProxyAffinity] = collections.OrderedDict()
        self._last_tx_proxy: collections.OrderedDict[str, tuple[str, str]] = collections.OrderedDict()
        self._cluster_primary: str = ""
        self._cluster_secondary: str = ""
        self._cluster_roles: dict[str, str] = {}
        self._cluster_scores: dict[str, float] = {}
        self._cluster_epoch: int = 0
        self._cluster_elected_at: float = 0.0
        self._cluster_reason: str = ""
        self._cluster_cache_ts: float = 0.0
        self._cluster_cache_fp: Any = None
        self._connect_lock = asyncio.Lock()
        self._proxy_tx_locks: dict[str, asyncio.Lock] = {}
        self._gatt_wake = asyncio.Event()
        self._manager_task: asyncio.Task[None] | None = None
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._running = False
        self._mgr_unsubs: list[Callable[[], None]] = []
        self._attached_managers: list[Any] = []
        self._tracked_addr_cache_key: tuple[int, int, int, int] | None = None
        self._tracked_addr_cache_val: frozenset[int] = frozenset()
        self._tracked_mac_cache_val: frozenset[str] = frozenset()
        self._mesh_unsub: Callable[[], None] | None = None
        self._adv_unsub: Callable[[], None] | None = None
        self._in_adapter_forward = False

        self.adv_total = 0
        self.mesh_gatt_rx_total = 0
        self.mesh_tx_total = 0
        self.last_gatt_error = ""

        if self._mesh_unsub is None:
            self._mesh_unsub = self.adapter.add_mesh_listener(self._on_decoded_mesh_message)
    def add_proxy(self, row: dict[str, Any]) -> None:
        """Add or replace one standalone proxy entry and start it when running."""
        cfg = ProxyConfig(
            host=str(row.get("host") or "").strip(),
            port=int(row.get("port") or 6053),
            noise_psk=str(row.get("noise_psk") or ""),
            name=str(row.get("proxy_id") or row.get("name") or "").strip(),
            enabled=bool(row.get("enabled", True)),
            room=str(row.get("room") or row.get("area") or "").strip(),
            mac=str(row.get("mac") or "").strip().upper(),
        )
        if not cfg.host or cfg.key in self._shared_nodes:
            return
        cur = [c for k, c in self._configs.items() if k != cfg.key]
        cur.append(cfg)
        self.set_proxies(cur)
    update_proxy = add_proxy
