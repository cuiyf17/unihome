"""Shared asyncio wrapper around ``unihome_core.SmartCoreIoHub``."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from unihome.core.native import get_native_core

_LOG = logging.getLogger(__name__)

_DRAIN_BATCH_SIZE = 256
_MAX_DRAIN_BATCHES = 4

TrackedProvider = Callable[[], Iterable[str | int] | None]


def _is_unfiltered_empty_provider(provider: TrackedProvider) -> bool:
    """Detect ``RouterBleProxyClient._resolve_tracked_macs()`` empty-tuple return when unfiltered."""
    owner = getattr(provider, "__self__", None)
    if owner is None or not hasattr(owner, "_tracked_macs"):
        return False
    if getattr(provider, "__name__", "") != "_resolve_tracked_macs":
        return False
    src = getattr(owner, "_tracked_macs", None)
    if src is None:
        return True
    if callable(src):
        try:
            return src() is None
        except Exception:
            return True
    return False


def _mac_to_int(val: str | int) -> int | None:
    """Convert an integer or colon/dash-separated 48-bit MAC string into a positive int."""
    if isinstance(val, int) and not isinstance(val, bool):
        return val if 0 < val <= 0xFFFFFFFFFFFF else None
    if not isinstance(val, str):
        return None
    cleaned = val.strip().replace(":", "").replace("-", "").replace(" ", "")
    if len(cleaned) != 12:
        return None
    try:
        parsed = int(cleaned, 16)
    except ValueError:
        return None
    return parsed if parsed > 0 else None


@dataclass(slots=True)
class _ConnEntry:
    conn_fut: asyncio.Future[int] | None
    on_frame: Callable[[int, bytes], Any]
    on_ble_adv: Callable[[int, int, int, bytes], Any]
    on_disconnected: Callable[[str], Any]
    connected: bool = False


@dataclass(slots=True)
class _TapEntry:
    on_adv: Callable[[tuple[Any, ...]], Any]
    on_hb: Callable[[], Any] | None
    on_closed: Callable[[str], Any]


class AsyncIoHub:
    """Per-event-loop coordinator for Tokio-hosted ESPHome and router HCI BLE taps."""

    def __init__(self, loop: asyncio.AbstractEventLoop, switchboard: Any = None) -> None:
        core = get_native_core()
        hub_cls = getattr(core, "SmartCoreIoHub", None)
        if hub_cls is None:
            raise RuntimeError("unihome_core.SmartCoreIoHub is unavailable")
        self._loop = loop
        self._native = hub_cls(switchboard, 1500, 15)
        self._wakeup_fd: int | None = self._native.wakeup_fd()
        self._closed = False
        self._next_id = 1
        self._conns: dict[int, _ConnEntry] = {}
        self._taps: dict[int, _TapEntry] = {}
        self._tracked_providers: dict[tuple[str, int], TrackedProvider] = {}
        self._last_tracked_macs: frozenset[int] | None = None
        self._last_allow_untracked: bool | None = None
        self._last_allow_discovery_ads: bool | None = False
        if _allow_discovery_ads:
            self.set_allow_discovery_ads(True)
        if self._wakeup_fd is not None and self._wakeup_fd >= 0:
            loop.add_reader(self._wakeup_fd, self._on_wakeup)

    def _alloc_id(self) -> int:
        ident = self._next_id
        self._next_id += 1
        return ident

    def _dispatch_event(self, ev: tuple[Any, ...]) -> None:
        kind = ev[0]
        if kind == "connected":
            cid = int(ev[1])
            entry = self._conns.get(cid)
            if entry is None:
                return
            entry.connected = True
            fut = entry.conn_fut
            entry.conn_fut = None
            if fut is not None and not fut.done():
                fut.set_result(cid)
            return

        if kind == "frame":
            cid, msg_type, payload = int(ev[1]), int(ev[2]), ev[3]
            entry = self._conns.get(cid)
            if entry is not None:
                entry.on_frame(msg_type, payload)
            return

        if kind == "ble_adv":
            cid, mac_int, rssi, addr_type, raw_ad = (
                int(ev[1]),
                int(ev[2]),
                int(ev[3]),
                int(ev[4]),
                ev[5],
            )
            entry = self._conns.get(cid)
            if entry is not None:
                entry.on_ble_adv(mac_int, rssi, addr_type, raw_ad)
            return

        if kind == "hci_adv":
            tap_id, adv_tuple = int(ev[1]), ev[2]
            tap = self._taps.get(tap_id)
            if tap is not None:
                tap.on_adv(adv_tuple)
            return

        if kind == "hci_hb":
            tap_id = int(ev[1])
            tap = self._taps.get(tap_id)
            if tap is not None and tap.on_hb is not None:
                tap.on_hb()
            return

        if kind == "disconnected":
            cid, reason = int(ev[1]), str(ev[2] or "disconnected")
            entry = self._conns.pop(cid, None)
            self._tracked_providers.pop(("conn", cid), None)
            self.refresh_tracked_macs()
            if entry is None:
                return
            fut = entry.conn_fut
            entry.conn_fut = None
            if fut is not None and not fut.done():
                fut.set_exception(OSError(reason))
            else:
                entry.on_disconnected(reason)
            return

        if kind == "tap_closed":
            tap_id, reason = int(ev[1]), str(ev[2] or "eof")
            tap = self._taps.pop(tap_id, None)
            self._tracked_providers.pop(("tap", tap_id), None)
            self.refresh_tracked_macs()
            if tap is not None:
                tap.on_closed(reason)

    def _on_wakeup(self) -> None:
        if self._closed:
            return
        with contextlib.suppress(Exception):
            self._native.drain_wakeup()
        for batch in range(_MAX_DRAIN_BATCHES):
            events = self._native.drain_events(_DRAIN_BATCH_SIZE)
            if not events:
                break
            for ev in events:
                try:
                    self._dispatch_event(ev)
                except Exception:
                    _LOG.debug("io_hub event dispatch error", exc_info=True)
                if self._closed:
                    return
            if len(events) < _DRAIN_BATCH_SIZE:
                break
            if batch == _MAX_DRAIN_BATCHES - 1 and not self._loop.is_closed():
                self._loop.call_soon(self._on_wakeup)

    async def open_esphome(
        self,
        host: str,
        port: int,
        *,
        noise_psk: str | None = None,
        connect_timeout: float = 10.0,
        on_frame: Callable[[int, bytes], Any],
        on_ble_adv: Callable[[int, int, int, bytes], Any],
        on_disconnected: Callable[[str], Any],
        tracked_provider: TrackedProvider | None = None,
    ) -> int:
        if self._closed:
            raise RuntimeError("io_hub closed")
        cid = self._alloc_id()
        conn_fut: asyncio.Future[int] = self._loop.create_future()
        self._conns[cid] = _ConnEntry(
            conn_fut=conn_fut,
            on_frame=on_frame,
            on_ble_adv=on_ble_adv,
            on_disconnected=on_disconnected,
        )
        if tracked_provider is not None:
            self._tracked_providers[("conn", cid)] = tracked_provider
        self.refresh_tracked_macs()
        timeout_ms = int(max(0.5, float(connect_timeout)) * 1000.0)
        psk = noise_psk.strip() if isinstance(noise_psk, str) and noise_psk.strip() else None
        try:
            self._native.open_esphome(cid, str(host), int(port), psk, timeout_ms)
            return await asyncio.wait_for(conn_fut, timeout=float(connect_timeout) + 1.0)
        except BaseException:
            self.close_esphome(cid)
            raise

    def send_esphome(self, conn_id: int, msg_type: int, payload: bytes) -> None:
        if self._closed:
            raise RuntimeError("io_hub closed")
        self._native.send_esphome(int(conn_id), int(msg_type), payload)

    def close_esphome(self, conn_id: int) -> None:
        cid = int(conn_id)
        entry = self._conns.pop(cid, None)
        had_provider = self._tracked_providers.pop(("conn", cid), None) is not None
        if entry is None and not had_provider:
            return
        if entry is not None:
            fut = entry.conn_fut
            entry.conn_fut = None
            if fut is not None and not fut.done():
                fut.set_exception(OSError("connection closed"))
        if self._closed:
            return
        with contextlib.suppress(Exception):
            self._native.close_esphome(cid)
        self.refresh_tracked_macs()

    def attach_hci_tap_fd(
        self,
        raw_fd: int,
        initial_bytes: bytes | None,
        heartbeat_timeout_ms: int,
        *,
        on_adv: Callable[[tuple[Any, ...]], Any],
        on_hb: Callable[[], Any] | None = None,
        on_closed: Callable[[str], Any],
        tracked_provider: TrackedProvider | None = None,
    ) -> int:
        fd_int = int(raw_fd)
        if self._closed:
            if fd_int >= 0:
                with contextlib.suppress(OSError):
                    os.close(fd_int)
            raise RuntimeError("io_hub closed")
        tap_id = self._alloc_id()
        added = False
        try:
            if fd_int < 0:
                raise ValueError(f"invalid raw_fd {fd_int}")
            init = bytes(initial_bytes) if initial_bytes else None
            hb_ms = int(heartbeat_timeout_ms)
            if hb_ms < 0:
                raise ValueError(f"invalid heartbeat_timeout_ms {hb_ms}")
            os.set_blocking(fd_int, False)
            self._taps[tap_id] = _TapEntry(on_adv=on_adv, on_hb=on_hb, on_closed=on_closed)
            if tracked_provider is not None:
                self._tracked_providers[("tap", tap_id)] = tracked_provider
            added = True
            self.refresh_tracked_macs()
            # Rust duplicates the fd via F_DUPFD_CLOEXEC; Python always closes its own fd_int.
            self._native.attach_hci_tap_fd(tap_id, fd_int, init, hb_ms)
        except BaseException:
            if added:
                self._taps.pop(tap_id, None)
                self._tracked_providers.pop(("tap", tap_id), None)
                self.refresh_tracked_macs()
            raise
        finally:
            if fd_int >= 0:
                with contextlib.suppress(OSError):
                    os.close(fd_int)
        return tap_id

    def close_hci_tap(self, tap_id: int) -> None:
        tid = int(tap_id)
        tap = self._taps.pop(tid, None)
        had_provider = self._tracked_providers.pop(("tap", tid), None) is not None
        if tap is None and not had_provider:
            return
        if self._closed:
            return
        with contextlib.suppress(Exception):
            self._native.close_hci_tap(tid)
        self.refresh_tracked_macs()

    def open_hci_tap_tcp(
        self,
        host: str,
        port: int,
        auth_token: str | None = None,
        heartbeat_timeout_ms: int = 90_000,
        *,
        on_adv: Callable[[tuple[Any, ...]], Any],
        on_hb: Callable[[], Any] | None = None,
        on_closed: Callable[[str], Any],
        tracked_provider: TrackedProvider | None = None,
    ) -> int:
        if self._closed:
            raise RuntimeError("io_hub closed")
        native_open = getattr(self._native, "open_hci_tap_tcp", None)
        if not callable(native_open):
            raise NotImplementedError("open_hci_tap_tcp unavailable in native library")
        tap_id = self._alloc_id()
        tok = auth_token.strip() if isinstance(auth_token, str) and auth_token.strip() else None
        hb_ms = int(heartbeat_timeout_ms)
        if hb_ms < 0:
            raise ValueError(f"invalid heartbeat_timeout_ms {hb_ms}")
        self._taps[tap_id] = _TapEntry(on_adv=on_adv, on_hb=on_hb, on_closed=on_closed)
        if tracked_provider is not None:
            self._tracked_providers[("tap", tap_id)] = tracked_provider
        self.refresh_tracked_macs()
        try:
            native_open(tap_id, str(host), int(port), tok, hb_ms)
        except BaseException:
            self._taps.pop(tap_id, None)
            self._tracked_providers.pop(("tap", tap_id), None)
            self.refresh_tracked_macs()
            raise
        return tap_id

    def send_hci_tap(self, tap_id: int, data: bytes) -> None:
        if self._closed:
            raise RuntimeError("io_hub closed")
        send_fn = getattr(self._native, "send_hci_tap", None)
        if callable(send_fn):
            send_fn(int(tap_id), data)

    def esphome_rtt_ms(self, conn_id: int) -> float | None:
        if self._closed:
            return None
        fn = getattr(self._native, "esphome_rtt_ms", None)
        return fn(int(conn_id)) if callable(fn) else None

    def rssi_snapshot(self, max_age_ms: int = 180_000) -> list[tuple[Any, ...]]:
        if self._closed:
            return []
        fn = getattr(self._native, "rssi_snapshot", None)
        return list(fn(int(max_age_ms))) if callable(fn) else []

    def ingest_external_ble(self, source_id: int, mac_u64: int, rssi: int, raw_ad: bytes) -> bool:
        if self._closed:
            return False
        fn = getattr(self._native, "ingest_external_ble", None)
        if not callable(fn):
            return False
        return bool(fn(int(source_id), int(mac_u64), int(rssi), raw_ad))

    def refresh_tracked_macs(self) -> None:
        if self._closed:
            return
        total_sources = len(self._conns) + len(self._taps)
        has_unfiltered = total_sources > len(self._tracked_providers)
        merged: set[int] = set()
        for provider in tuple(self._tracked_providers.values()):
            try:
                items = provider()
            except Exception:
                continue
            if items is None:
                has_unfiltered = True
                continue
            if not items:
                if isinstance(items, tuple) and _is_unfiltered_empty_provider(provider):
                    has_unfiltered = True
                continue
            for item in items:
                mac_int = _mac_to_int(item)
                if mac_int is not None:
                    merged.add(mac_int)
        if has_unfiltered != self._last_allow_untracked:
            self._last_allow_untracked = has_unfiltered
            with contextlib.suppress(Exception):
                self._native.set_allow_untracked(has_unfiltered)
        frozen = frozenset(merged)
        if frozen == self._last_tracked_macs:
            return
        self._last_tracked_macs = frozen
        with contextlib.suppress(Exception):
            self._native.set_tracked_macs(merged)

    def set_allow_discovery_ads(self, allow: bool) -> None:
        """Allow or drop untracked BLE discovery ads (BTHome, MiBeacon, SwitchBot)."""
        if self._closed:
            return
        flag = bool(allow)
        if flag == getattr(self, "_last_allow_discovery_ads", None):
            return
        self._last_allow_discovery_ads = flag
        with contextlib.suppress(Exception):
            self._native.set_allow_discovery_ads(flag)

    def metrics(self) -> dict[str, int]:
        if self._closed:
            return {}
        return dict(self._native.metrics())

    def close(self, *, shutdown_native: bool = True) -> None:
        if self._closed:
            return
        self._closed = True
        if self._wakeup_fd is not None and self._wakeup_fd >= 0 and not self._loop.is_closed():
            with contextlib.suppress(Exception):
                self._loop.remove_reader(self._wakeup_fd)
        self._wakeup_fd = None
        for entry in list(self._conns.values()):
            fut = entry.conn_fut
            entry.conn_fut = None
            if fut is not None and not fut.done():
                fut.set_exception(OSError("io_hub closed"))
        self._conns.clear()
        self._taps.clear()
        self._tracked_providers.clear()
        self._last_tracked_macs = None
        self._last_allow_untracked = None
        self._last_allow_discovery_ads = None
        if shutdown_native:
            with contextlib.suppress(Exception):
                self._native.shutdown()


_bound_switchboard: Any = None
_singleton: AsyncIoHub | None = None
_allow_discovery_ads: bool = False


def set_allow_discovery_ads(allow: bool) -> None:
    """Configure whether untracked BLE discovery ads pass ``SmartCoreIoHub`` filtering."""
    global _allow_discovery_ads
    _allow_discovery_ads = bool(allow)
    cur = _singleton
    if cur is not None and not cur._closed:
        cur.set_allow_discovery_ads(_allow_discovery_ads)


def bind_switchboard(switchboard: Any | None) -> None:
    """Bind a shared ``OmniSwitchboard`` so new ``AsyncIoHub`` instances share its Tokio runtime."""
    global _bound_switchboard
    _bound_switchboard = switchboard


def unbind_switchboard(switchboard: Any) -> None:
    """Clear the bound switchboard reference if it still points to ``switchboard``."""
    global _bound_switchboard
    if _bound_switchboard is switchboard:
        _bound_switchboard = None


def get_io_hub() -> AsyncIoHub | None:
    """Return the active per-loop ``AsyncIoHub`` singleton, or ``None`` if unavailable/disabled."""
    global _singleton
    flag = str(os.environ.get("UNIHOME_DISABLE_IO_HUB", "") or "").strip().lower()
    if flag in ("1", "true", "yes", "on"):
        return None
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None
    if loop.is_closed():
        return None
    cur = _singleton
    if cur is not None:
        if not cur._closed and cur._loop is loop and not cur._loop.is_closed():
            return cur
        cur.close()
        _singleton = None
    try:
        _singleton = AsyncIoHub(loop, _bound_switchboard)
    except Exception:
        _LOG.debug("SmartCoreIoHub initialization failed; falling back to Python asyncio", exc_info=True)
        return None
    return _singleton


async def async_close_io_hub(*, switchboard: Any = None) -> None:
    """Shut down and discard the singleton ``AsyncIoHub`` cleanly."""
    global _singleton, _allow_discovery_ads
    _allow_discovery_ads = False
    if switchboard is not None:
        unbind_switchboard(switchboard)
    hub, _singleton = _singleton, None
    if hub is None or hub._closed:
        return
    # Remove wakeup reader on the event loop thread before shutting down Rust threads.
    hub.close(shutdown_native=False)
    await asyncio.to_thread(hub._native.shutdown)
