"""Per-property local polling & post-write confirmation tracker for pilot VRF models."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
import math
from typing import Any

from unihome.core.customizes.hints import device_hints
from unihome.core.types import PropKey

FAST_VRF_MODELS = frozenset({"090615.aircondition.ktp"})
FAST_VRF_CORE_INTERVAL_S = 11.0
FAST_VRF_CORE_MAX_KEYS = 4
FAST_VRF_SLOW_MIN_INTERVAL_S = 51.0
FAST_VRF_BACKOFF_MAX_S = 300.0
FAST_VRF_UNSUPPORTED_COOLDOWN_S = 300.0
FAST_VRF_UNSUPPORTED_MAX_S = 3600.0
_PROP_ERR_UNSUPPORTED = -4004
FAST_VRF_CONFIRM_DELAYS_S = (3.0, 8.0)
MAX_VRF_DIDS = 256
_MAX_GEN_DIDS = MAX_VRF_DIDS * 4
_MAX_PROP_ENTRIES = MAX_VRF_DIDS * 16


def is_pilot_vrf(did: str, info: Any) -> bool:
    """Return True for proxy child devices whose model is in the VRF polling pilot."""
    if not did.startswith("proxy.") or info is None:
        return False
    model = str(getattr(info, "model", "") or "").strip().lower()
    return model in FAST_VRF_MODELS


def parent_did_of(did: str, info: Any = None) -> str:
    """Return the parent gateway DID for a ``proxy.<parent>.<child>`` DID."""
    parent_did = getattr(info, "parent_did", None) if info is not None else None
    if isinstance(parent_did, str) and parent_did:
        return parent_did
    if did.startswith("proxy.") and did.count(".") >= 2:
        return did.split(".", 2)[1]
    return did


def values_match(actual: Any, expected: Any) -> bool:
    """Compare read/pushed property value against an expected written value."""
    if isinstance(actual, bool) or isinstance(expected, bool):
        return isinstance(actual, bool) and isinstance(expected, bool) and actual is expected
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return math.isclose(float(actual), float(expected), rel_tol=1e-6, abs_tol=1e-3)
    return actual == expected


def resolve_groups(
    did: str,
    model: str,
    spec: Any,
    poll_interval: int,
    active_keys_fn: Callable[[str, list[PropKey]], list[PropKey] | None] | None = None,
) -> tuple[tuple[tuple[int, int], ...], float, tuple[tuple[int, int], ...], float]:
    """Return *(core_pairs, core_interval, slow_pairs, slow_interval)* for a pilot VRF device."""
    slow_default = max(FAST_VRF_SLOW_MIN_INTERVAL_S, float(poll_interval or 60))
    if spec is None:
        return ((), FAST_VRF_CORE_INTERVAL_S, (), slow_default)

    hints = device_hints(spec, model)
    if hints.unreadable:
        return ((), FAST_VRF_CORE_INTERVAL_S, (), slow_default)

    excluded = getattr(hints, "exclude_props", frozenset()) or frozenset()
    readable = {
        (int(p.siid), int(p.piid))
        for p in spec.iter_props()
        if getattr(p, "readable", False) and (int(p.siid), int(p.piid)) not in excluded
    }
    if callable(active_keys_fn) and readable:
        raw_keys = [PropKey(did, s, p) for s, p in sorted(readable)]
        filtered = active_keys_fn(did, raw_keys)
        if filtered is not None:
            readable = {(int(k.siid), int(k.piid)) for k in filtered}
    if not readable:
        return ((), FAST_VRF_CORE_INTERVAL_S, (), slow_default)

    plan = hints.poll_plan(spec)
    core_list: list[tuple[int, int]] = []
    if plan:
        for pair in plan[0].props:
            sp = (int(pair[0]), int(pair[1]))
            if sp in readable and sp not in core_list:
                core_list.append(sp)
        core_interval = max(
            FAST_VRF_CORE_INTERVAL_S,
            float(plan[0].interval or FAST_VRF_CORE_INTERVAL_S),
        )
    else:
        core_interval = FAST_VRF_CORE_INTERVAL_S

    # Always keep (2,1) power and (2,2) mode together when both are readable so HA never
    # observes an active mode while power is stale.
    if (2, 1) in readable and (2, 2) in readable:
        priority = [p for p in ((2, 1), (2, 2)) if p in readable]
        rest = [p for p in core_list if p not in priority]
        core_list = (priority + rest)[:FAST_VRF_CORE_MAX_KEYS]
    elif not core_list:
        core_list = sorted(readable)[:FAST_VRF_CORE_MAX_KEYS]
    else:
        core_list = core_list[:FAST_VRF_CORE_MAX_KEYS]

    core_pairs = tuple(core_list)
    slow_pairs = tuple(sorted(readable - set(core_pairs)))
    slow_hint = (
        float(plan[1].interval)
        if len(plan) > 1 and plan[1].interval
        else FAST_VRF_SLOW_MIN_INTERVAL_S
    )
    slow_interval = max(slow_default, slow_hint)
    return (core_pairs, core_interval, slow_pairs, slow_interval)


class VrfPilotTracker:
    """Bounded in-memory per-property freshness, stagger, backoff, and write-confirm state."""

    __slots__ = (
        "_backoff",
        "_did_gen",
        "_pending_confirm",
        "_phase_ready_at",
        "_prop_backoff",
        "_props",
        "_seq",
        "_skips",
        "_stats",
        "_unconfirmed",
    )

    def __init__(self) -> None:
        self._props: dict[tuple[str, int, int], list[float]] = {}
        self._backoff: dict[str, tuple[int, float]] = {}
        self._prop_backoff: dict[tuple[str, int, int], tuple[int, float, int | None]] = {}
        self._did_gen: dict[str, int] = {}
        self._phase_ready_at: dict[str, float] = {}
        self._pending_confirm: dict[str, dict[str, Any]] = {}
        self._unconfirmed: dict[str, dict[tuple[int, int], Any]] = {}
        self._seq: int = 0
        self._stats: dict[str, int] = {
            "core_reads": 0,
            "slow_reads": 0,
            "merged_reads": 0,
            "read_ok": 0,
            "read_fail": 0,
            "confirm_scheduled": 0,
            "confirm_matched_push": 0,
            "confirm_matched_read": 0,
            "confirm_unconfirmed": 0,
            "confirm_cancelled": 0,
        }
        self._skips: dict[str, int] = {}

    def clear(self) -> None:
        self._props.clear()
        self._backoff.clear()
        self._prop_backoff.clear()
        self._phase_ready_at.clear()
        self._pending_confirm.clear()
        self._unconfirmed.clear()
        self._skips.clear()
        for did in list(self._did_gen):
            self._did_gen[did] += 1

    def generation(self, did: str) -> int:
        """Return the current lifecycle generation counter for *did*."""
        return self._did_gen.get(did, 0)

    def forget(self, did: str) -> None:
        """Drop all tracked VRF state for *did* and advance its generation counter."""
        for k in [k for k in self._props if k[0] == did]:
            self._props.pop(k, None)
        for k in [k for k in self._prop_backoff if k[0] == did]:
            self._prop_backoff.pop(k, None)
        self._backoff.pop(did, None)
        self._phase_ready_at.pop(did, None)
        self._pending_confirm.pop(did, None)
        self._unconfirmed.pop(did, None)
        if did not in self._did_gen and len(self._did_gen) >= _MAX_GEN_DIDS:
            self._did_gen.pop(next(iter(self._did_gen)), None)
        self._did_gen[did] = self._did_gen.get(did, 0) + 1

    def note_skip(self, reason: str) -> None:
        self._skips[reason] = self._skips.get(reason, 0) + 1

    def _fresh_at(self, did: str, pair: tuple[int, int]) -> float:
        entry = self._props.get((did, pair[0], pair[1]))
        if entry is None:
            return -1.0
        return max(entry[0], entry[1])

    def _prune_inactive(self, active_dids: set[str]) -> None:
        for stale in [d for d in self._phase_ready_at if d not in active_dids]:
            self._phase_ready_at.pop(stale, None)
        if len(self._props) > _MAX_PROP_ENTRIES:
            for k in [k for k in self._props if k[0] not in active_dids]:
                self._props.pop(k, None)
        if len(self._prop_backoff) > _MAX_PROP_ENTRIES:
            for k in [k for k in self._prop_backoff if k[0] not in active_dids]:
                self._prop_backoff.pop(k, None)
        if len(self._backoff) > MAX_VRF_DIDS:
            for d in [d for d in self._backoff if d not in active_dids]:
                self._backoff.pop(d, None)
        if len(self._unconfirmed) > MAX_VRF_DIDS:
            for d in [d for d in self._unconfirmed if d not in active_dids]:
                self._unconfirmed.pop(d, None)

    def _prop_retry_at(self, did: str, pair: tuple[int, int]) -> float:
        bo = self._prop_backoff.get((did, pair[0], pair[1]))
        return bo[1] if bo is not None else 0.0

    def ensure_stagger(
        self, groups_by_parent: Mapping[str, list[str]], core_interval: float, now: float
    ) -> None:
        active = {did for dids in groups_by_parent.values() for did in dids}
        self._prune_inactive(active)
        for dids in groups_by_parent.values():
            ordered = sorted(dict.fromkeys(dids))
            count = len(ordered)
            for idx, did in enumerate(ordered):
                if did not in self._phase_ready_at and len(self._phase_ready_at) < MAX_VRF_DIDS:
                    offset = (idx / count) * core_interval if count > 1 else 0.0
                    self._phase_ready_at[did] = now + offset

    def _is_due(self, did: str, pair: tuple[int, int], interval: float, now: float) -> bool:
        if now < self._prop_retry_at(did, pair):
            return False
        fresh = self._fresh_at(did, pair)
        return fresh < 0.0 or (now - fresh) >= interval

    def plan_due(
        self,
        did: str,
        core_pairs: tuple[tuple[int, int], ...],
        core_interval: float,
        slow_pairs: tuple[tuple[int, int], ...],
        slow_interval: float,
        now: float,
    ) -> tuple[tuple[tuple[int, int], ...], str | None]:
        bo = self._backoff.get(did)
        if bo is not None and now < bo[1]:
            self.note_skip("backoff")
            return ((), None)
        ready_at = self._phase_ready_at.get(did)
        if ready_at is not None and now < ready_at:
            self.note_skip("stagger")
            return ((), None)
        ready_core = tuple(p for p in core_pairs if now >= self._prop_retry_at(did, p))
        ready_slow = tuple(p for p in slow_pairs if now >= self._prop_retry_at(did, p))
        core_due = bool(ready_core) and any(
            self._is_due(did, pair, core_interval, now) for pair in ready_core
        )
        slow_due = bool(ready_slow) and any(
            self._is_due(did, pair, slow_interval, now) for pair in ready_slow
        )
        if core_due and slow_due:
            return (ready_core + ready_slow, "merged")
        if core_due:
            return (ready_core, "core")
        if slow_due:
            return (ready_slow, "slow")
        if (core_pairs or slow_pairs) and not ready_core and not ready_slow:
            self.note_skip("prop_backoff")
        else:
            self.note_skip("not_due")
        return ((), None)

    def next_delay(
        self,
        targets: Iterable[
            tuple[str, tuple[tuple[int, int], ...], float, tuple[tuple[int, int], ...], float]
        ],
        now: float,
    ) -> float:
        soonest = FAST_VRF_CORE_INTERVAL_S
        for did, core_pairs, core_interval, slow_pairs, slow_interval in targets:
            bo = self._backoff.get(did)
            if bo is not None and bo[1] > now:
                soonest = min(soonest, bo[1] - now)
                continue
            ready_at = self._phase_ready_at.get(did)
            if ready_at is not None and ready_at > now:
                soonest = min(soonest, ready_at - now)
                continue
            for pairs, interval in ((core_pairs, core_interval), (slow_pairs, slow_interval)):
                for pair in pairs:
                    retry_at = self._prop_retry_at(did, pair)
                    if retry_at > now:
                        soonest = min(soonest, retry_at - now)
                        continue
                    fresh = self._fresh_at(did, pair)
                    if fresh < 0.0:
                        return 0.5
                    wait = interval - max(0.0, now - fresh)
                    if wait <= 0.0:
                        return 0.5
                    soonest = min(soonest, wait)
        return max(0.5, min(FAST_VRF_CORE_INTERVAL_S, soonest))

    def record_read_attempt(self, kind: str) -> None:
        key = f"{kind}_reads"
        if key in self._stats:
            self._stats[key] += 1

    def record_read(self, did: str, ok_pairs: Iterable[tuple[int, int]], now: float) -> None:
        self._backoff.pop(did, None)
        for siid, piid in ok_pairs:
            self._prop_backoff.pop((did, siid, piid), None)
            entry = self._props.get((did, siid, piid))
            if entry is None:
                if len(self._props) < _MAX_PROP_ENTRIES:
                    self._props[(did, siid, piid)] = [now, -1.0]
            else:
                entry[0] = now
        self._stats["read_ok"] += 1

    def record_prop_failures(
        self,
        did: str,
        failed: Mapping[tuple[int, int], int | None],
        base_intervals: Mapping[tuple[int, int], float] | float,
        now: float,
    ) -> None:
        """Apply bounded per-property cooldowns for failed, missing, or -4004 keys."""
        for (siid, piid), code in failed.items():
            key = (did, siid, piid)
            prev = self._prop_backoff.get(key)
            fails = (prev[0] if prev is not None else 0) + 1
            if code == _PROP_ERR_UNSUPPORTED:
                delay = min(
                    FAST_VRF_UNSUPPORTED_MAX_S,
                    FAST_VRF_UNSUPPORTED_COOLDOWN_S * (2 ** min(fails - 1, 4)),
                )
            else:
                base = (
                    float(base_intervals.get((siid, piid), FAST_VRF_CORE_INTERVAL_S))
                    if isinstance(base_intervals, Mapping)
                    else float(base_intervals)
                )
                delay = min(
                    FAST_VRF_BACKOFF_MAX_S,
                    max(FAST_VRF_CORE_INTERVAL_S, base) * (2 ** min(fails - 1, 5)),
                )
            if key not in self._prop_backoff and len(self._prop_backoff) >= _MAX_PROP_ENTRIES:
                self._prop_backoff.pop(next(iter(self._prop_backoff)), None)
            self._prop_backoff[key] = (fails, now + delay, code)

    def record_failure(self, did: str, core_interval: float, now: float) -> None:
        prev = self._backoff.get(did)
        fails = (prev[0] if prev is not None else 0) + 1
        delay = min(FAST_VRF_BACKOFF_MAX_S, core_interval * (2 ** min(fails - 1, 5)))
        self._backoff[did] = (fails, now + delay)
        self._stats["read_fail"] += 1

    def record_push(
        self,
        did: str,
        pair: tuple[int, int],
        value: Any,
        now: float,
        *,
        core_pairs: tuple[tuple[int, int], ...] = (),
    ) -> bool:
        key = (did, pair[0], pair[1])
        self._prop_backoff.pop(key, None)
        entry = self._props.get(key)
        if entry is None:
            if len(self._props) < _MAX_PROP_ENTRIES:
                self._props[key] = [-1.0, now]
        else:
            entry[1] = now
        if pair in core_pairs:
            self._backoff.pop(did, None)
        unconf = self._unconfirmed.get(did)
        if unconf is not None and pair in unconf and values_match(value, unconf[pair]):
            unconf.pop(pair, None)
            if not unconf:
                self._unconfirmed.pop(did, None)
        pending = self._pending_confirm.get(did)
        if pending is None:
            return False
        expected = pending["expected"]
        meta = expected.get(pair)
        if meta is not None and now >= meta[1] and values_match(value, meta[0]):
            expected.pop(pair, None)
            if not expected:
                self._pending_confirm.pop(did, None)
                self._stats["confirm_matched_push"] += 1
                return True
        return False

    def clear_unconfirmed_matching(self, did: str, ok_values: Mapping[tuple[int, int], Any]) -> None:
        unconf = self._unconfirmed.get(did)
        if not unconf:
            return
        for pair, val in ok_values.items():
            if pair in unconf and values_match(val, unconf[pair]):
                unconf.pop(pair, None)
        if not unconf:
            self._unconfirmed.pop(did, None)

    def begin_confirm(
        self, did: str, values: Mapping[tuple[int, int], Any], now: float
    ) -> int:
        prev = self._pending_confirm.get(did)
        if prev is not None:
            self._stats["confirm_cancelled"] += 1
            expected: dict[tuple[int, int], tuple[Any, float, int]] = dict(prev["expected"])
        else:
            expected = {}
        self._seq += 1
        token = self._seq
        for pair, val in values.items():
            expected[pair] = (val, now, token)
        self._pending_confirm[did] = {
            "token": token,
            "expected": expected,
        }
        unconf = self._unconfirmed.get(did)
        if unconf is not None:
            for pair in values:
                unconf.pop(pair, None)
            if not unconf:
                self._unconfirmed.pop(did, None)
        self._stats["confirm_scheduled"] += 1
        return token

    def confirm_keys(self, did: str, token: int) -> tuple[tuple[int, int], ...]:
        pending = self._pending_confirm.get(did)
        if pending is None or pending["token"] != token:
            return ()
        return tuple(pending["expected"].keys())

    def confirm_versions(self, did: str, token: int) -> dict[tuple[int, int], int]:
        """Return per-key write sequence tokens for the active confirmation batch."""
        pending = self._pending_confirm.get(did)
        if pending is None or pending["token"] != token:
            return {}
        return {pair: meta[2] for pair, meta in pending["expected"].items()}

    def reconcile_confirm(
        self,
        did: str,
        token: int,
        ok_values: Mapping[tuple[int, int], Any],
        read_started_at: float,
        read_versions: Mapping[tuple[int, int], int] | None = None,
    ) -> tuple[bool, bool]:
        """Return *(active, completed)* after comparing readback values against pending writes."""
        pending = self._pending_confirm.get(did)
        if pending is None or pending["token"] != token:
            return (False, False)
        expected = pending["expected"]
        for pair, val in ok_values.items():
            meta = expected.get(pair)
            if meta is None:
                continue
            exp_val, written_at, key_seq = meta
            if read_started_at < written_at:
                continue
            if read_versions is not None and read_versions.get(pair) != key_seq:
                continue
            if values_match(val, exp_val):
                expected.pop(pair, None)
        if not expected:
            self._pending_confirm.pop(did, None)
            self._stats["confirm_matched_read"] += 1
            return (False, True)
        return (True, False)

    def finish_confirm_unconfirmed(
        self, did: str, token: int
    ) -> dict[tuple[int, int], Any] | None:
        pending = self._pending_confirm.get(did)
        if pending is None or pending["token"] != token:
            return None
        self._pending_confirm.pop(did, None)
        leftover = {pair: meta[0] for pair, meta in pending["expected"].items()}
        if not leftover:
            return None
        if did in self._unconfirmed or len(self._unconfirmed) < MAX_VRF_DIDS:
            self._unconfirmed.setdefault(did, {}).update(leftover)
        self._stats["confirm_unconfirmed"] += 1
        return leftover

    def cancel_confirm(self, did: str, *, count_cancel: bool = True) -> None:
        if self._pending_confirm.pop(did, None) is not None and count_cancel:
            self._stats["confirm_cancelled"] += 1

    def snapshot(self, now: float) -> dict[str, Any]:
        """Return bounded, redacted read-only diagnostics without touching disk."""
        tracked_dids = sorted({k[0] for k in self._props} | set(self._phase_ready_at))[:64]
        props_summary: dict[str, dict[str, dict[str, float | None]]] = {}
        for (did, siid, piid), (read_at, push_at) in sorted(self._props.items()):
            if did not in tracked_dids[:32]:
                continue
            d_props = props_summary.setdefault(did, {})
            d_props[f"{siid}.{piid}"] = {
                "read_age_s": round(max(0.0, now - read_at), 1) if read_at >= 0.0 else None,
                "push_age_s": round(max(0.0, now - push_at), 1) if push_at >= 0.0 else None,
            }
        backoff_dids = {
            did: {
                "fails": fails,
                "remaining_s": round(max(0.0, until - now), 1),
            }
            for did, (fails, until) in sorted(self._backoff.items())[:32]
            if until > now
        }
        return {
            "models": sorted(FAST_VRF_MODELS),
            "core_interval_s": FAST_VRF_CORE_INTERVAL_S,
            "stats": dict(self._stats),
            "skips": dict(self._skips),
            "tracked_dids": tracked_dids,
            "pending_confirm_dids": sorted(self._pending_confirm)[:32],
            "unconfirmed": {
                did: [f"{s}.{p}" for s, p in sorted(vals)]
                for did, vals in sorted(self._unconfirmed.items())[:32]
            },
            "backoff_dids": backoff_dids,
            "prop_backoff_count": len(self._prop_backoff),
            "props": props_summary,
        }
