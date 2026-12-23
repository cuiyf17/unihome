from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'supervisor' == '__init__' else _il.import_module('.supervisor', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

# ---------------------------------------------------------------------- reads

class ReadScheduler:
    """Extra reads: after a path reconnects and for devices that went silent."""

    def __init__(self, rt: Any, clock: Callable[[], float] = _default_clock) -> None:
        self.rt = rt
        self.clock = clock
        self.last_read: dict[str, float] = {}
        self._last_push: dict[str, float] = {}
        self._gaps: dict[str, collections.deque[float]] = {}
        self._pending: set[str] = set()
        self._pending_boot: set[str] = set()
        self.boot_read: dict[str, float] = {}      # last successful initial read
        self._handle: asyncio.TimerHandle | None = None
        self._stagger_handles: set[asyncio.TimerHandle] = set()
        self._deadlines: dict[str, tuple[float, int]] = {}  # did -> (due_at, priority: 0=urgent, 1=staggered)
        self._armed_due: float | None = None
        self._urgent_q: collections.deque[str] = collections.deque()
        self._stagger_q: collections.deque[str] = collections.deque()
        self._queued_ready: set[str] = set()
        self._ready_gen: dict[str, int] = {}
        self._did_gen: dict[str, int] = {}
        self._workers: set[asyncio.Task[None]] = set()
        self._cancelling_workers: set[asyncio.Task[None]] = set()
        self._stopped = False
        self._next_silence = clock() + SILENCE_CHECK_S
        self.reads = 0
        self.skipped = 0
        self._sem = asyncio.Semaphore(READ_CONCURRENCY)

    def _bump_gen(self, did: str) -> None:
        if did not in self._did_gen and len(self._did_gen) >= _MAX_TRACKED_DIDS:
            self._did_gen.pop(next(iter(self._did_gen)), None)
        self._did_gen[did] = self._did_gen.get(did, 0) + 1

    def _remove_from_ready(self, did: str) -> None:
        self._queued_ready.discard(did)
        self._ready_gen.pop(did, None)
        for q in (self._urgent_q, self._stagger_q):
            while True:
                try:
                    q.remove(did)
                except ValueError:
                    break

    def forget(self, did: str) -> None:
        """Drop per-DID read and push-gap state when a device is excluded or removed."""
        self.last_read.pop(did, None)
        self._last_push.pop(did, None)
        self._gaps.pop(did, None)
        self._pending.discard(did)
        self._pending_boot.discard(did)
        self._deadlines.pop(did, None)
        self.boot_read.pop(did, None)
        self._remove_from_ready(did)
        self._bump_gen(did)
        if not self._deadlines and self._handle is not None:
            self._handle.cancel()
            self._handle = None
            self._armed_due = None

    # -- input

    def note_push(self, did: str) -> None:
        now = self.clock()
        last = self._last_push.get(did)
        if last is not None and now - last < REPORT_MERGE_S:
            self._last_push[did] = now
            return
        if last is not None:
            self._gaps.setdefault(did, collections.deque(maxlen=GAP_SAMPLES)).append(now - last)
        elif len(self._last_push) >= _MAX_TRACKED_DIDS:
            oldest = next(iter(self._last_push))
            self._last_push.pop(oldest, None)
            self._gaps.pop(oldest, None)
        self._last_push[did] = now

    def usual_gap(self, did: str) -> float | None:
        gaps = self._gaps.get(did)
        if not gaps or len(gaps) < MIN_GAP_SAMPLES:
            return None
        return statistics.median(gaps)

    def silence_limit(self, did: str) -> float:
        gap = self.usual_gap(did)
        if gap is None:
            return SILENCE_NO_HISTORY_S
        return max(SILENCE_MIN_S, SILENCE_FACTOR * gap)

    # -- scheduling

    def _eligible(self, did: str, *, boot: bool = False, now: float | None = None,
                  count_skip: bool = True, _sleepy_checked: bool = False) -> bool:
        clk = self.clock() if now is None else now
        if boot:
            seen = self.boot_read.get(did)
            if seen is not None and clk - seen < READ_MIN_GAP_S:
                return False
        info = self.rt.hub.device(did)
        if info is None or did in self.rt.excluded:
            return False
        spec = self.rt.hub.spec_for(did)
        if spec is None:
            return False
        if not _sleepy_checked and is_sleepy_or_passive_device(info, spec):
            return False
        if info.online is False and not did.startswith("proxy."):
            return False
        if not self.due(did):
            if count_skip:
                self.skipped += 1
            return False
        return True

    def _reconcile_direct_mutations(self, now: float) -> None:
        """Sync direct external test mutations on ``_pending`` / ``_pending_boot`` into ``_deadlines``."""
        active = self._pending | self._pending_boot
        for did in list(self._deadlines):
            if did not in active:
                self._deadlines.pop(did, None)
        for did in active:
            if did not in self._deadlines:
                self._deadlines[did] = (now, 0)

    def _arm_timer(self, now: float) -> None:
        loop = getattr(getattr(self.rt, "hass", None), "loop", None)
        if loop is None:
            return
        if not self._deadlines:
            if self._handle is not None:
                self._handle.cancel()
                self._handle = None
            self._armed_due = None
            return
        earliest = min(meta[0] for meta in self._deadlines.values())
        if self._handle is not None and self._armed_due is not None and self._armed_due <= earliest + 1e-6:
            return
        if self._handle is not None:
            self._handle.cancel()
        self._armed_due = earliest
        self._handle = loop.call_later(max(0.0, earliest - now), self._fire)

    def request(self, dids: Iterable[str], delay: float = RECONNECT_READ_DELAY_S, *,
                boot: bool = False) -> None:
        """Queue one read per device. ``boot``: a path's first connect, which a recent
        initial read already covers."""
        if self._stopped:
            return
        now = self.clock()
        self._reconcile_direct_mutations(now)
        due_at = now + max(0.0, float(delay))
        target = self._pending_boot if boot else self._pending
        for did in dids:
            target.add(did)
            prev = self._deadlines.get(did)
            self._deadlines[did] = (min(prev[0], due_at) if prev is not None else due_at, 0)
        self._arm_timer(now)

    def request_many(self, dids: Iterable[str], delay: float = RECONNECT_READ_DELAY_S, *,
                     boot: bool = False, _sleepy_checked: bool = False) -> None:
        """Schedule staggered per-device reads at ``delay + idx * 0.05`` seconds with a single timer."""
        if self._stopped:
            return
        loop = getattr(getattr(self.rt, "hass", None), "loop", None)
        if loop is None:
            self.request(dids, delay=delay, boot=boot)
            return
        now = self.clock()
        self._reconcile_direct_mutations(now)
        base = now + max(0.0, float(delay))
        target = self._pending_boot if boot else self._pending
        seen: set[str] = set()
        idx = 0
        for did in dids:
            if did in seen:
                continue
            seen.add(did)
            if not self._eligible(did, boot=boot, now=now, count_skip=True, _sleepy_checked=_sleepy_checked):
                continue
            when_at = base + idx * 0.05
            idx += 1
            target.add(did)
            prev = self._deadlines.get(did)
            if prev is not None:
                self._deadlines[did] = (min(prev[0], when_at), min(prev[1], 1))
            else:
                self._deadlines[did] = (when_at, 1)
        if self._deadlines:
            self._arm_timer(now)

    def _enqueue_due(self, items: list[tuple[str, int]]) -> None:
        for did, prio in items:
            if did in self._queued_ready:
                self._ready_gen[did] = self._did_gen.get(did, 0)
                if prio == 0:
                    with contextlib.suppress(ValueError):
                        self._stagger_q.remove(did)
                        self._urgent_q.append(did)
                continue
            self._queued_ready.add(did)
            self._ready_gen[did] = self._did_gen.get(did, 0)
            (self._urgent_q if prio == 0 else self._stagger_q).append(did)

    def _ensure_workers(self) -> None:
        for t in list(self._workers):
            if t.done():
                self._workers.discard(t)
        ready_n = len(self._urgent_q) + len(self._stagger_q)
        want = min(READ_CONCURRENCY, ready_n) - len(self._workers)
        for _ in range(max(0, want)):
            t = self.rt._spawn(self._worker_loop())
            if isinstance(t, asyncio.Task):
                self._workers.add(t)
                t.add_done_callback(self._workers.discard)

    async def _worker_loop(self, *, ignore_stopped: bool = False) -> None:
        while (ignore_stopped or not self._stopped) and (self._urgent_q or self._stagger_q):
            did = self._urgent_q.popleft() if self._urgent_q else self._stagger_q.popleft()
            self._queued_ready.discard(did)
            gen = self._ready_gen.pop(did, self._did_gen.get(did, 0))
            if (
                self._did_gen.get(did, 0) != gen
                or did in (getattr(self.rt, "excluded", ()) or ())
            ):
                continue
            await self._read(did, gen=gen, ignore_stopped=ignore_stopped)

    def _fire(self) -> None:
        self._handle = None
        self._armed_due = None
        if self._stopped:
            return
        due = self._take_due(force_all=False)
        if self._deadlines:
            self._arm_timer(self.clock())
        if due:
            self._enqueue_due(due)
            self._ensure_workers()

    def has_only_cloud_state(self, did: str) -> bool:
        """Return True when every cached OK value for *did* came from ``cloud_http``."""
        hub = getattr(self.rt, "hub", None)
        state = getattr(hub, "_state", None)
        if not isinstance(state, Mapping):
            return False
        dmap = getattr(hub, "_did_values", None)
        if isinstance(dmap, Mapping):
            pairs = dmap.get(did)
            if not pairs:
                return False
            seen = False
            state_get = state.get
            for siid, piid in pairs:
                pv = state_get((did, siid, piid))
                if pv is None or getattr(pv, "code", 0) != 0:
                    continue
                seen = True
                src = getattr(pv, "source", "")
                if src != "cloud_http" and (type(src) is str or kind_str(src) != "cloud_http"):
                    return False
            return seen
        seen = False
        for k, pv in state.items():
            if getattr(k, "did", None) != did or getattr(pv, "code", 0) != 0:
                continue
            seen = True
            src = getattr(pv, "source", "")
            if src != "cloud_http" and (type(src) is str or kind_str(src) != "cloud_http"):
                return False
        return seen

    def mark_read(self, did: str) -> None:
        self.boot_read[did] = self.clock()

    def due(self, did: str) -> bool:
        last = self.last_read.get(did)
        return last is None or self.clock() - last >= READ_MIN_GAP_S

    async def flush(self) -> int:
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None
        self._armed_due = None
        due = self._take_due(force_all=True)
        if due:
            self._enqueue_due(due)
        total_ready = len(self._urgent_q) + len(self._stagger_q)
        if total_ready:
            slots = min(READ_CONCURRENCY, total_ready)
            await asyncio.gather(*(self._worker_loop(ignore_stopped=True) for _ in range(slots)))
        if self._workers:
            await asyncio.gather(*tuple(self._workers), return_exceptions=True)
        return len(due)

    def _take_due(self, *, force_all: bool = False) -> list[tuple[str, int]]:
        """Extract due entries ordered by priority (urgent first), then deadline."""
        now = self.clock()
        self._reconcile_direct_mutations(now)
        if not self._deadlines:
            return []
        due_items = [
            (meta[1], meta[0], did)
            for did, meta in self._deadlines.items()
            if force_all or meta[0] <= now + 1e-6
        ]
        if not due_items:
            return []
        due_items.sort()
        todo: list[tuple[str, int]] = []
        for prio, _due_at, did in due_items:
            self._deadlines.pop(did, None)
            is_boot = (did in self._pending_boot) and (did not in self._pending)
            self._pending.discard(did)
            self._pending_boot.discard(did)
            if not self._eligible(did, boot=is_boot, now=now, count_skip=True):
                continue
            self.last_read[did] = now
            todo.append((did, prio))
        return todo

    async def _read(
        self, did: str, *, gen: int | None = None, ignore_stopped: bool = False
    ) -> None:
        async with self._sem:
            if (
                (not ignore_stopped and self._stopped)
                or (gen is not None and self._did_gen.get(did, 0) != gen)
                or did in (getattr(self.rt, "excluded", ()) or ())
            ):
                return
            self.reads += 1
            try:
                await self.rt.hub.refresh(did)
            except Exception as e:
                _LOG.debug("re-read of %s failed: %s", did, type(e).__name__)
            self.rt._notify(did, "prop", None)

    def check_silence(self, push_dids: Iterable[str]) -> list[str]:
        """Devices on a push path quiet for longer than their limit; queued for one read."""
        now = self.clock()
        if now < self._next_silence:
            return []
        self._next_silence = now + SILENCE_CHECK_S
        push_list = list(push_dids)
        push_set = set(push_list)
        hub = getattr(self.rt, "hub", None)
        hub_devs = getattr(hub, "devices", None)
        excluded = getattr(self.rt, "excluded", ()) or ()
        if isinstance(hub_devs, Mapping) and hub_devs:
            stale = [
                d
                for d in (set(self._last_push) | set(self._gaps) | set(self.last_read) | set(self.boot_read))
                if d not in push_set and (d not in hub_devs or d in excluded)
            ]
            for d in stale:
                self.forget(d)
        dev_fn = getattr(hub, "device", None)
        spec_fn = getattr(hub, "spec_for", None)
        quiet = []
        for did in push_list:
            info = dev_fn(did) if callable(dev_fn) else None
            spec = spec_fn(did) if callable(spec_fn) else None
            if info is not None and is_sleepy_or_passive_device(info, spec):
                continue
            heard = max(self._last_push.get(did, -1.0), self.last_read.get(did, -1.0),
                        self.boot_read.get(did, -1.0))
            if heard < 0:
                continue          # never heard and never read: the initial read covers it
            if now - heard >= self.silence_limit(did):
                quiet.append(did)
        if quiet:
            self.request(quiet, delay=0.0)
        return quiet

    def cancel(self) -> None:
        self._stopped = True
        self._pending.clear()
        self._pending_boot.clear()
        self._deadlines.clear()
        self._urgent_q.clear()
        self._stagger_q.clear()
        self._queued_ready.clear()
        self._ready_gen.clear()
        for did in list(self._did_gen):
            self._did_gen[did] += 1
        self._queued_ready.clear()
        self._armed_due = None
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None
        for h in self._stagger_handles:
            h.cancel()
        self._stagger_handles.clear()
        for w in tuple(self._workers):
            if isinstance(w, asyncio.Task) and not w.done():
                self._cancelling_workers.add(w)
                w.add_done_callback(self._cancelling_workers.discard)
            cancel = getattr(w, "cancel", None)
            if callable(cancel):
                cancel()
        self._workers.clear()

    async def async_stop(self, timeout: float = 2.0) -> None:
        """Cancel pending reads and await active/cancelling worker tasks up to *timeout* seconds."""
        self.cancel()
        pending = [w for w in tuple(self._cancelling_workers) if not w.done()]
        if not pending:
            return
        done, still_pending = await asyncio.wait(pending, timeout=max(0.0, float(timeout)))
        for t in done:
            with contextlib.suppress(Exception, asyncio.CancelledError):
                t.result()
        if still_pending:
            _LOG.debug("%d ReadScheduler worker(s) did not finish within %.2fs", len(still_pending), timeout)
# ---------------------------------------------------------------------- events

def source_timestamp(ev: Any) -> Any:
    """A timestamp the device or hub put into the event, if any."""
    for a in getattr(ev, "args", None) or ():
        if isinstance(a, dict):
            for k in SOURCE_TS_KEYS:
                v = a.get(k)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    return v
    return None
def _freeze_val(v: Any) -> Any:
    if v is None or isinstance(v, (bool, int, float, str, bytes)):
        return v
    if isinstance(v, dict):
        try:
            return tuple(sorted((k, _freeze_val(val)) for k, val in v.items()))
        except TypeError:
            return tuple((str(k), _freeze_val(val)) for k, val in v.items())
    if isinstance(v, (list, tuple)):
        return tuple(_freeze_val(x) for x in v)
    if isinstance(v, set):
        return frozenset(_freeze_val(x) for x in v)
    return repr(v)
def _args_sig(ev: Any) -> Any:
    args = getattr(ev, "args", None)
    if not args:
        return ()
    try:
        return tuple(sorted(_freeze_val(a) for a in args))
    except TypeError:
        return tuple(_freeze_val(a) for a in args)
_NATIVE_EVENT_GATE_CLS: Any = False
def _get_native_event_gate_cls() -> Any:
    global _NATIVE_EVENT_GATE_CLS
    if _NATIVE_EVENT_GATE_CLS is False:
        try:
            from ..native import get_native_core

            _NATIVE_EVENT_GATE_CLS = getattr(get_native_core(), "NativeEventGate", None)
        except Exception:
            _NATIVE_EVENT_GATE_CLS = None
        if not callable(_NATIVE_EVENT_GATE_CLS):
            _NATIVE_EVENT_GATE_CLS = None
    return _NATIVE_EVENT_GATE_CLS
class _NativeGateCapView:
    """Zero-RAM bounded size proxy exposing Rust `NativeEventGate` ring occupancy to soak diagnostics."""

    __slots__ = ("_len_fn", "_clear_fn")

    def __init__(self, len_fn: Callable[[], int], clear_fn: Callable[[], None]) -> None:
        self._len_fn = len_fn
        self._clear_fn = clear_fn

    def __len__(self) -> int:
        return int(self._len_fn())

    def __bool__(self) -> bool:
        return int(self._len_fn()) > 0

    def clear(self) -> None:
        self._clear_fn()
class EventGate:
    """Decides whether a bus event is new via Rust `NativeEventGate`, dropping replays and cross-path duplicates."""

    def __init__(self, watch: PathWatch, clock: Callable[[], float] = _default_clock) -> None:
        self.watch = watch
        self.clock = clock
        self.dropped = collections.Counter()
        gate_cls = _get_native_event_gate_cls()
        self._native_gate = (
            gate_cls(EVENT_KEEP, EVENT_TTL_S, CROSS_PATH_WINDOW_S)
            if gate_cls is not None
            else None
        )
        if self._native_gate is not None:
            self._seen: Any = _NativeGateCapView(self._native_gate.seen_len, self._native_gate.clear)
            self._recent: Any = _NativeGateCapView(self._native_gate.recent_len, self._native_gate.clear)
        else:
            self._seen = collections.OrderedDict()
            self._recent = collections.OrderedDict()

    def admit(self, ev: Any) -> bool:
        now = float(self.clock())
        src = kind_str(ev.source) if getattr(ev, "source", None) is not None else ""
        raw_ts = getattr(ev, "ts", None)
        ts_num = float(raw_ts) if isinstance(raw_ts, (int, float)) and not isinstance(raw_ts, bool) else None
        bound = self.watch.replay_bound(src) if src else None
        sts = source_timestamp(ev)
        ng = self._native_gate
        if ng is not None:
            ident_tail = repr(sts) if sts is not None else f"{src}:{raw_ts!r}"
            ident_key = f"{ev.did}|{ev.siid}|{ev.eiid}|{ident_tail}"
            sig_key = f"{ev.did}|{ev.siid}|{ev.eiid}|{_args_sig(ev)!r}"
            verdict = ng.admit(now, src, ident_key, sig_key, ts_num, float(bound) if bound is not None else None)
            if verdict == 0:
                return True
            if verdict == 1:
                self.dropped["replay"] += 1
            elif verdict == 2:
                self.dropped["duplicate"] += 1
            else:
                self.dropped["other_path"] += 1
            return False

        if bound is not None and ts_num is not None and ts_num < bound:
            self.dropped["replay"] += 1
            return False
        ident = (ev.did, ev.siid, ev.eiid, sts if sts is not None else (src, raw_ts))
        if ident in self._seen:
            self.dropped["duplicate"] += 1
            return False
        sig = (ev.did, ev.siid, ev.eiid, _args_sig(ev))
        prev = self._recent.get(sig)
        if prev is not None and prev[0] != src and now - prev[1] < CROSS_PATH_WINDOW_S:
            self.dropped["other_path"] += 1
            return False
        self._recent[sig] = (src, now)
        self._recent.move_to_end(sig)
        self._seen[ident] = now
        self._trim(now)
        return True

    def _trim(self, now: float) -> None:
        if self._native_gate is not None:
            return
        while self._seen and (len(self._seen) > EVENT_KEEP
                              or now - next(iter(self._seen.values())) > EVENT_TTL_S):
            self._seen.popitem(last=False)
        cut = now - CROSS_PATH_WINDOW_S
        while self._recent and (len(self._recent) > EVENT_KEEP
                                or next(iter(self._recent.values()))[1] < cut):
            self._recent.popitem(last=False)
# ---------------------------------------------------------------------- repair issues

class IssueTracker:
    """HA repair issues that delete themselves when the cause clears."""

    def __init__(self, hass: Any, domain: str) -> None:
        self.hass = hass
        self.domain = domain
        self.active: dict[str, dict[str, str]] = {}
        self._cleared: set[str] = set()

    def raise_issue(self, issue_id: str, placeholders: dict[str, str] | None = None,
                    severity: str = "error") -> None:
        ph = dict(placeholders or {})
        self._cleared.discard(issue_id)
        if self.active.get(issue_id) == ph:
            return
        from homeassistant.helpers import issue_registry as ir

        self.active[issue_id] = ph
        ir.async_create_issue(
            self.hass, self.domain, issue_id, is_fixable=False, is_persistent=False,
            severity=getattr(ir.IssueSeverity, severity.upper(), ir.IssueSeverity.ERROR),
            translation_key=issue_id, translation_placeholders=ph or None)

    def clear(self, issue_id: str) -> None:
        was_active = self.active.pop(issue_id, None) is not None
        if not was_active and issue_id in self._cleared:
            return
        self._cleared.add(issue_id)
        from homeassistant.helpers import issue_registry as ir

        ir.async_delete_issue(self.hass, self.domain, issue_id)

    def clear_all(self) -> None:
        for issue_id in list(self.active):
            self.clear(issue_id)
