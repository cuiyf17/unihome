"""Retry delays shared by every reconnect loop.

``Backoff`` doubles from ``min_s`` up to ``max_s``. Three jitter styles cover the
loops in this code base:

* ``"none"``  - plain doubling (daemon MQTT, central hub, rooted gateway)
* ``"spread"`` - multiply by ``uniform(1 - spread, 1 + spread)`` (xiaomihub)
* ``"equal"`` - half the capped delay plus a random half (cloud MQTT)
"""
from __future__ import annotations

import random
from collections.abc import Callable

from unihome.core.native import get_native_core

_NATIVE = get_native_core()
_NATIVE_CAPPED = getattr(_NATIVE, "backoff_capped_doubling", None)
_NATIVE_EXTENDED = getattr(_NATIVE, "backoff_extended_delay", None)
_NATIVE_STABLE = getattr(_NATIVE, "backoff_stable_after", None)

JITTER_STYLES = ("none", "spread", "equal")


def capped_doubling(min_s: float, max_s: float, attempt: int, factor: float = 2.0) -> float:
    """``min_s * factor**attempt`` capped at ``max_s`` (attempt 0 gives ``min_s``)."""
    if _NATIVE_CAPPED is not None:
        return float(_NATIVE_CAPPED(float(min_s), float(max_s), int(attempt), float(factor)))
    return min(max_s, min_s * (factor ** min(max(attempt, 0), 30)))


def extended_delay(
    backoff: Backoff,
    fails: int,
    *,
    escalate_min_max: float = 10.0,
    threshold: int = 5,
    max_scale: float = 5.0,
    abs_cap: float = 300.0,
    max_exp: int = 3,
) -> float:
    """Current backoff delay, escalating beyond ``max_s`` after sustained failures."""
    wait = backoff.current()
    if _NATIVE_EXTENDED is not None:
        return float(
            _NATIVE_EXTENDED(
                float(wait),
                float(backoff.max_s),
                int(fails),
                float(escalate_min_max),
                int(threshold),
                float(max_scale),
                float(abs_cap),
                int(max_exp),
            )
        )
    if backoff.max_s >= escalate_min_max and fails >= threshold:
        cap = min(abs_cap, backoff.max_s * max_scale)
        wait = min(cap, max(wait, backoff.max_s * (2 ** min(max_exp, fails - threshold))))
    return wait


def stable_after(max_s: float) -> float:
    """How long a session must last to count as stable: ``max_s``, kept within 0.2 .. 15 s."""
    if _NATIVE_STABLE is not None:
        return float(_NATIVE_STABLE(float(max_s)))
    return min(15.0, max(0.2, max_s))


def after_session(backoff: Backoff, lasted: float, *, stable_s: float, settle_s: float) -> float:
    """Delay before reconnecting once a session ended after ``lasted`` seconds."""
    if lasted >= stable_s:
        backoff.reset()
        return settle_s
    return backoff.next()


class Backoff:
    __slots__ = ("attempt", "factor", "jitter", "max_s", "min_s", "rng", "spread")

    def __init__(self, min_s: float, max_s: float, *, factor: float = 2.0, jitter: str = "none",
                 spread: float = 0.2, rng: Callable[[], float] = random.random) -> None:
        if jitter not in JITTER_STYLES:
            raise ValueError(f"jitter must be one of {JITTER_STYLES}")
        self.min_s, self.max_s, self.factor = min_s, max_s, factor
        self.jitter, self.spread, self.rng = jitter, spread, rng
        self.attempt = 0

    def delay(self, attempt: int) -> float:
        """Delay before retry number ``attempt`` (0 based), jitter applied."""
        base = capped_doubling(self.min_s, self.max_s, attempt, self.factor)
        if self.jitter == "equal":
            return base / 2 + self.rng() * base / 2
        if self.jitter == "spread":
            return base * (1 - self.spread + 2 * self.spread * self.rng())
        return base

    def current(self) -> float:
        """Delay for the current attempt (jitter drawn anew on every call)."""
        return self.delay(self.attempt)

    def failed(self) -> None:
        """Count one more failed attempt: the next delay doubles."""
        self.attempt += 1

    def next(self) -> float:
        """Delay for the current attempt, then count the attempt."""
        d = self.current()
        self.failed()
        return d

    def reset(self) -> None:
        self.attempt = 0
