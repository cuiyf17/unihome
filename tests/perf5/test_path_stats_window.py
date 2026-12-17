"""perf5: PathStats keeps its sample windows in a plain-list ``Window``; every answer equals the
deque based class it replaced (a frozen copy lives in ref_metrics.py)."""
from __future__ import annotations

import math
import sys
from collections import deque

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tests.perf5 import ref_metrics as ref
from unihome.router import metrics as new
from unihome.router.metrics import Window

_value = st.one_of(
    st.floats(min_value=-5.0, max_value=500.0, allow_nan=False, allow_infinity=False),
    st.sampled_from([0.0, 1.0, 1.0, 2.5, math.nan, math.inf, -math.inf]),
)
_op = st.one_of(
    st.tuples(st.just("lat"), _value),
    st.tuples(
        st.just("out"),
        st.booleans(),
        st.floats(min_value=0, max_value=100, allow_nan=False),
    ),
    st.tuples(
        st.just("rate"),
        st.floats(min_value=0, max_value=120, allow_nan=False),
        st.floats(min_value=0.1, max_value=60, allow_nan=False),
        st.integers(1, 5),
    ),
    st.just(("pct",)),
    st.just(("snap",)),
    st.just(("clear",)),
    st.just(("popleft",)),
    st.tuples(st.just("appendleft"), _value),
    st.tuples(st.just("bump"), st.sampled_from(["ok", "error", "timeout"])),
)


def _state(ps):
    return (list(ps.lat_ms), list(ps.outcomes), ps.samples, ps.last_fail, ps.last_ok, ps.ok, ps.error, ps.timeout,
            ps._sorted)


def _same(a, b):
    """Equal including NaN (a NaN never reaches a window: add_latency drops non-finite values)."""
    return a == b


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(st.integers(0, 8), st.integers(1, 5), st.lists(_op, max_size=60))
def test_every_answer_equals_the_deque_version(window, ow, ops):
    a = ref.PathStats(window=window, outcomes_window=ow)
    b = new.PathStats(window=window, outcomes_window=ow)
    for op in ops:
        k = op[0]
        for ps in (a, b):
            try:
                if k == "lat":
                    ps.add_latency(op[1])
                elif k == "out":
                    ps.add_outcome(op[1], op[2])
                elif k == "clear":
                    ps.clear()
                elif k == "popleft":
                    ps.lat_ms.popleft()
                elif k == "appendleft":
                    ps.lat_ms.appendleft(op[1])
                elif k == "bump":
                    setattr(ps, op[1], getattr(ps, op[1]) + 1)
            except IndexError:
                pass
        if k == "pct":
            assert (a.p50(), a.p95(), a.p99()) == (b.p50(), b.p95(), b.p99())
        elif k == "snap":
            assert a.snapshot() == b.snapshot()
        elif k == "rate":
            assert a.fail_rate(op[1], op[2], op[3]) == b.fail_rate(op[1], op[2], op[3])
        assert _same(_state(a), _state(b))
        assert len(b.lat_ms) <= max(0, window) and len(b.outcomes) <= ow
    assert a.snapshot() == b.snapshot()
    assert (a.p50(), a.p95(), a.p99()) == (b.p50(), b.p95(), b.p99())


@given(st.integers(0, 6), st.lists(st.tuples(st.sampled_from(["a", "l", "pl", "r"]), st.integers(0, 20)), max_size=60))
def test_window_is_a_bounded_deque(n, ops):
    d, w = deque(maxlen=n), Window(n)
    for k, v in ops:
        try:
            if k == "a":
                d.append(v), w.append(v)
            elif k == "l":
                d.appendleft(v), w.appendleft(v)
            elif k == "pl":
                assert d.popleft() == w.popleft()
            else:
                d.clear(), w.clear()
        except IndexError:
            assert not d and not w
        assert list(d) == list(w) and len(d) == len(w) and w.maxlen == d.maxlen
        assert (w[0] if w else None) == (d[0] if d else None)


def test_a_device_pair_of_windows_is_much_smaller():
    d = deque(maxlen=512)
    w = Window(512)
    d.append(1.0)
    w.append(1.0)
    assert sys.getsizeof(w) * 4 < sys.getsizeof(d)
