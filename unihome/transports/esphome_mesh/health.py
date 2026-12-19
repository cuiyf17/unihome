"""Power-aware three-state BLE Mesh health monitor and rate-limited probe scheduler."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum

from unihome.transports._common import is_sleepy_mesh_model

_LOG = logging.getLogger(__name__)

_MAINS_CATEGORIES = frozenset({
    "light",
    "curtain",
    "cover",
    "relay",
    "plug",
    "outlet",
    "climate",
    "gateway",
    "fan",
    "heater",
})
_MAINS_MODEL_TOKENS = (
    "light",
    "bulb",
    "lamp",
    "ceiling",
    "curtain",
    "plug",
    "outlet",
    "relay",
    "aircondition",
    "thermostat",
    "mesh_gateway",
)
_BATTERY_CATEGORY_TOKENS = frozenset({
    "sensor",
    "remote",
    "button",
    "knob",
    "wireless_switch",
    "lock",
})
_NON_WIRED_SWITCH_TOKENS = (
    "wireless_switch",
    "remote",
    "button",
    "knob",
)


class PowerSource(StrEnum):
    MAINS = "mains"
    BATTERY = "battery"
    UNKNOWN = "unknown"


class HealthState(StrEnum):
    ONLINE = "online"
    SUSPECT = "suspect"
    OFFLINE = "offline"


@dataclass(frozen=True, slots=True)
class HealthMonitorConfig:
    """Tunable parameters for power-aware BLE Mesh offline detection."""

    min_silence_timeout_s: float = 15.0
    fallback_silence_timeout_s: float = 60.0
    ema_alpha: float = 0.25
    ema_min_interval_s: float = 5.0
    ema_max_interval_s: float = 90.0
    silence_multiplier: float = 3.0
    direct_jitter_max_s: float = 5.0
    fallback_jitter_max_s: float = 15.0
    probe_timeout_s: float = 2.5
    probe_max_retries: int = 2
    offline_backoff_s: float = 180.0
    battery_timeout_s: float = 24.0 * 3600.0
    max_inflight_probes: int = 1
    probe_min_interval_s: float = 0.5
    startup_grace_min_s: float = 30.0
    startup_grace_jitter_s: float = 20.0
    avalanche_suspect_threshold: int = 5
    tick_interval_s: float = 1.0


def classify_power_source(
    model: str | None,
    category: str | None = None,
    *,
    has_battery_service: bool = False,
    has_ac_service: bool = False,
    override: PowerSource | None = None,
) -> PowerSource:
    """Classify a Mesh node into ``Mains``, ``Battery``, or fallback ``Mains``."""
    if override is not None:
        return override
    if is_sleepy_mesh_model(model, category):
        return PowerSource.BATTERY
    cat = (category or "").strip().lower()
    m = (model or "").strip().lower()
    if cat in _BATTERY_CATEGORY_TOKENS:
        return PowerSource.BATTERY
    if cat in _MAINS_CATEGORIES:
        return PowerSource.MAINS
    if any(tok in m for tok in _MAINS_MODEL_TOKENS):
        return PowerSource.MAINS
    if cat == "switch" and not any(tok in m for tok in _NON_WIRED_SWITCH_TOKENS):
        return PowerSource.MAINS
    if has_battery_service and not has_ac_service:
        return PowerSource.BATTERY
    return PowerSource.MAINS


@dataclass(slots=True)
class DeviceHealthRecord:
    """Per-device state tracked by :class:`MeshHealthTracker`."""

    did: str
    power_source: PowerSource
    state: HealthState
    last_seen: float
    ema_interval: float | None = None
    retry_count: int = 0
    suspect_since: float | None = None
    offline_since: float | None = None
    next_probe_at: float = 0.0
    grace_until: float = 0.0
    jitter_s: float = 0.0
    has_periodic_traffic: bool = False


class MeshHealthTracker:
    """Three-state (``Online -> Suspect -> Offline``) tracker with adaptive EMA silence detection."""

    def __init__(
        self,
        config: HealthMonitorConfig | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        rng: Callable[[], float] = random.random,
    ) -> None:
        self.config = config or HealthMonitorConfig()
        self._clock = clock
        self._rng = rng
        self._records: dict[str, DeviceHealthRecord] = {}

    def register(
        self,
        did: str,
        power_source: PowerSource,
        *,
        now: float | None = None,
        initial_online: bool = True,
    ) -> DeviceHealthRecord:
        ts = self._clock() if now is None else float(now)
        cfg = self.config
        grace = ts + max(0.0, cfg.startup_grace_min_s) + max(0.0, cfg.startup_grace_jitter_s) * self._rng()
        jitter = (
            max(0.0, cfg.direct_jitter_max_s) * self._rng()
            if power_source is not PowerSource.BATTERY
            else 0.0
        )
        rec = DeviceHealthRecord(
            did=did,
            power_source=power_source,
            state=HealthState.ONLINE if initial_online else HealthState.OFFLINE,
            last_seen=ts,
            grace_until=grace,
            jitter_s=jitter,
            offline_since=None if initial_online else ts,
            next_probe_at=0.0 if initial_online else (ts + max(0.0, cfg.offline_backoff_s)),
        )
        self._records[did] = rec
        return rec

    def unregister(self, did: str) -> None:
        self._records.pop(did, None)

    def get(self, did: str) -> DeviceHealthRecord | None:
        return self._records.get(did)

    def state_of(self, did: str) -> HealthState | None:
        rec = self._records.get(did)
        return rec.state if rec is not None else None

    def clear(self) -> None:
        self._records.clear()

    def record_seen(self, did: str, *, now: float | None = None) -> bool:
        """Record passive or probe-ACK traffic.

        Returns ``True`` ONLY on an ``Offline -> Online`` transition so callers emit
        ``AVAILABILITY(True)`` immediately without flapping during ``Suspect -> Online``.
        """
        rec = self._records.get(did)
        if rec is None:
            return False
        ts = self._clock() if now is None else float(now)
        cfg = self.config
        dt = ts - rec.last_seen
        if dt >= 1.0:
            clamped = min(cfg.ema_max_interval_s, max(cfg.ema_min_interval_s, dt))
            if rec.ema_interval is None:
                rec.ema_interval = clamped
            else:
                updated = cfg.ema_alpha * clamped + (1.0 - cfg.ema_alpha) * rec.ema_interval
                rec.ema_interval = min(cfg.ema_max_interval_s, max(cfg.ema_min_interval_s, updated))
            rec.has_periodic_traffic = True
        rec.last_seen = ts
        rec.retry_count = 0
        rec.suspect_since = None
        rec.offline_since = None
        rec.next_probe_at = 0.0
        prev = rec.state
        rec.state = HealthState.ONLINE
        return prev is HealthState.OFFLINE

    def mark_suspect_immediately(self, did: str, *, now: float | None = None) -> bool:
        """Immediately transition a ``Mains`` device to ``Suspect`` on control timeout."""
        rec = self._records.get(did)
        if rec is None or rec.power_source is PowerSource.BATTERY:
            return False
        ts = self._clock() if now is None else float(now)
        if rec.state is HealthState.ONLINE:
            rec.state = HealthState.SUSPECT
            rec.suspect_since = ts
            rec.retry_count = 0
            rec.next_probe_at = ts
            return True
        if rec.state is HealthState.SUSPECT:
            rec.next_probe_at = min(rec.next_probe_at, ts)
            return True
        return False

    def mark_offline_external(self, did: str, *, now: float | None = None) -> None:
        """Align tracker state when an external path marks a device offline."""
        rec = self._records.get(did)
        if rec is None:
            return
        ts = self._clock() if now is None else float(now)
        rec.state = HealthState.OFFLINE
        rec.suspect_since = None
        rec.offline_since = ts
        rec.next_probe_at = ts + max(0.0, self.config.offline_backoff_s)

    def silence_timeout_for(self, rec: DeviceHealthRecord) -> float:
        cfg = self.config
        if rec.has_periodic_traffic and rec.ema_interval is not None:
            return max(cfg.min_silence_timeout_s, rec.ema_interval * cfg.silence_multiplier) + rec.jitter_s
        scale = cfg.fallback_jitter_max_s / max(cfg.direct_jitter_max_s, 1e-6)
        return cfg.fallback_silence_timeout_s + (rec.jitter_s * scale)

    def evaluate_due(self, *, now: float | None = None) -> tuple[list[str], list[str]]:
        """Evaluate all records and return ``(due_probes, newly_offline)``.

        ``Suspect`` devices are always ordered before slow ``Offline`` recovery polls.
        ``Battery`` devices are never added to ``due_probes``.
        """
        ts = self._clock() if now is None else float(now)
        cfg = self.config
        suspect_due: list[str] = []
        offline_due: list[str] = []
        newly_offline: list[str] = []
        for rec in self._records.values():
            if rec.power_source is PowerSource.BATTERY:
                if rec.state is HealthState.ONLINE and (ts - rec.last_seen) > cfg.battery_timeout_s:
                    rec.state = HealthState.OFFLINE
                    rec.offline_since = ts
                    newly_offline.append(rec.did)
                continue
            if rec.state is HealthState.ONLINE:
                if ts >= rec.grace_until and (ts - rec.last_seen) > self.silence_timeout_for(rec):
                    rec.state = HealthState.SUSPECT
                    rec.suspect_since = ts
                    rec.retry_count = 0
                    rec.next_probe_at = ts
                    suspect_due.append(rec.did)
            elif rec.state is HealthState.SUSPECT:
                if ts >= rec.next_probe_at:
                    suspect_due.append(rec.did)
            elif rec.state is HealthState.OFFLINE:
                if cfg.offline_backoff_s > 0 and ts >= rec.next_probe_at:
                    offline_due.append(rec.did)
        return suspect_due + offline_due, newly_offline

    def record_probe_result(
        self,
        did: str,
        *,
        responded: bool,
        now: float | None = None,
    ) -> bool | None:
        """Apply the outcome of an active probe.

        Returns ``True`` for ``Offline -> Online``, ``False`` for ``Suspect -> Offline``,
        and ``None`` when no external availability change should be emitted.
        """
        rec = self._records.get(did)
        if rec is None:
            return None
        ts = self._clock() if now is None else float(now)
        cfg = self.config
        if responded:
            woke = self.record_seen(did, now=ts)
            return True if woke else None
        if rec.state is HealthState.SUSPECT:
            rec.retry_count += 1
            if rec.retry_count >= max(1, cfg.probe_max_retries):
                rec.state = HealthState.OFFLINE
                rec.suspect_since = None
                rec.offline_since = ts
                rec.next_probe_at = ts + max(0.0, cfg.offline_backoff_s)
                return False
            rec.next_probe_at = ts
            return None
        if rec.state is HealthState.OFFLINE:
            rec.next_probe_at = ts + max(0.0, cfg.offline_backoff_s)
        return None

    def suspect_count(self) -> int:
        return sum(1 for rec in self._records.values() if rec.state is HealthState.SUSPECT)

    def avalanche_detected(self) -> bool:
        return self.suspect_count() > self.config.avalanche_suspect_threshold


class MeshProbeScheduler:
    """Gateway-scoped single-flight, rate-limited probe scheduler with control preemption."""

    def __init__(
        self,
        tracker: MeshHealthTracker,
        probe_fn: Callable[[str, float], Awaitable[bool]],
        *,
        on_offline: Callable[[str], None] | None = None,
        on_online: Callable[[str], None] | None = None,
        is_control_busy: Callable[[], bool] | None = None,
        is_gateway_connected: Callable[[], bool] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.tracker = tracker
        self._probe_fn = probe_fn
        self._on_offline = on_offline
        self._on_online = on_online
        self._is_control_busy = is_control_busy
        self._is_gateway_connected = is_gateway_connected
        self._clock = clock
        self._sleep = sleep_fn
        self._task: asyncio.Task[None] | None = None
        self._wake_event = asyncio.Event()
        self._stopped = False
        self._last_probe_ts: float | None = None
        self._inflight = 0
        self.max_observed_inflight = 0
        self.probes_sent = 0

    def start(self) -> None:
        self._stopped = False
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="unihome_mesh_health_scheduler")

    async def stop(self) -> None:
        self._stopped = True
        self._wake_event.set()
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    def wake(self) -> None:
        self._wake_event.set()

    async def run_once(self) -> bool:
        """Run one scheduling cycle. Returns ``True`` if a probe was dispatched."""
        now = self._clock()
        due_probes, newly_offline = self.tracker.evaluate_due(now=now)
        for did in newly_offline:
            if self._on_offline is not None:
                self._on_offline(did)
        if not due_probes:
            return False
        if self._is_control_busy is not None and self._is_control_busy():
            return False
        if self.tracker.avalanche_detected() and (
            self._is_gateway_connected is not None and not self._is_gateway_connected()
        ):
            _LOG.debug(
                "esphome_mesh health avalanche guard: %d suspect devices while gateway disconnected",
                self.tracker.suspect_count(),
            )
            return False
        cfg = self.tracker.config
        if self._last_probe_ts is not None:
            elapsed = now - self._last_probe_ts
            wait_s = cfg.probe_min_interval_s - elapsed
            if wait_s > 0:
                await self._sleep(wait_s)
                if self._stopped:
                    return False
                if self._is_control_busy is not None and self._is_control_busy():
                    return False
        did = due_probes[0]
        rec = self.tracker.get(did)
        if rec is None or rec.power_source is PowerSource.BATTERY or rec.state is HealthState.ONLINE:
            return False
        self._last_probe_ts = self._clock()
        self._inflight += 1
        if self._inflight > self.max_observed_inflight:
            self.max_observed_inflight = self._inflight
        self.probes_sent += 1
        try:
            responded = bool(await self._probe_fn(did, cfg.probe_timeout_s))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _LOG.debug("esphome_mesh health probe failed for %s: %s", did, exc)
            responded = False
        finally:
            self._inflight -= 1
        transition = self.tracker.record_probe_result(did, responded=responded, now=self._clock())
        if transition is False and self._on_offline is not None:
            self._on_offline(did)
        elif transition is True and self._on_online is not None:
            self._on_online(did)
        return True

    async def _run(self) -> None:
        cfg = self.tracker.config
        while not self._stopped:
            dispatched = await self.run_once()
            if self._stopped:
                return
            if dispatched:
                continue
            delay = 0.1 if (self._is_control_busy is not None and self._is_control_busy()) else max(0.05, cfg.tick_interval_s)
            self._wake_event.clear()
            try:
                await asyncio.wait_for(self._wake_event.wait(), timeout=delay)
            except TimeoutError:
                pass
            except asyncio.CancelledError:
                return


__all__ = [
    "DeviceHealthRecord",
    "HealthMonitorConfig",
    "HealthState",
    "MeshHealthTracker",
    "MeshProbeScheduler",
    "PowerSource",
    "classify_power_source",
]
