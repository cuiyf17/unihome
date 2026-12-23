# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'rules' == '__init__' else _il.import_module('.rules', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class RuleEngine:
    """Runs enabled rules locally. Feed it prop changes (:meth:`on_prop`) and ticks."""

    __slots__ = (
        "_catalog",
        "_last",
        "_read",
        "_running",
        "_spawn",
        "_stats",
        "_tasks",
        "_watch",
        "_wrote",
        "clock",
        "echo_s",
        "executor",
        "fight_s",
        "has_timed_triggers",
        "now_local",
        "rules",
    )

    def __init__(
        self,
        executor: Executor,
        catalog: Callable[[], Catalog],
        *,
        read: Callable[[str, int, int], Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
        now_local: Callable[[], dt.datetime] = dt.datetime.now,
        spawn: Callable[[Any], Any] | None = None,
        echo_s: float = ECHO_S,
        fight_s: float = FIGHT_S,
    ) -> None:
        self.executor = executor
        self._catalog = catalog
        self._read = read or (lambda _d, _s, _p: None)
        self.clock = clock
        self.now_local = now_local
        self._spawn = spawn
        self.echo_s = echo_s
        self.fight_s = fight_s
        self.rules: dict[str, dict[str, Any]] = {}
        self._stats: dict[str, _RuleStats] = {}
        self._watch: dict[tuple[str, int, int], list[_CompiledWatch]] = {}
        self._last: dict[tuple[str, int, int], Any] = {}
        self._wrote: dict[tuple[str, int, int], tuple[float, str, Any]] = {}
        self._tasks: set[asyncio.Task] = set()
        self._running: set[str] = set()
        self.has_timed_triggers: bool = False

    # ----------------------------------------------------------- rules

    def set_rules(self, rules: list[dict[str, Any]]) -> None:
        self.rules = {r["id"]: r for r in rules[:MAX_RULES]}
        self._stats = {rid: self._stats.get(rid) or _RuleStats() for rid in self.rules}
        self._index()

    def reindex(self) -> None:
        """Rebuild state-trigger watch table from current rules and catalog."""
        self._index()

    def watches(self, did: str, siid: int, piid: int) -> bool:
        return (did, siid, piid) in self._watch

    def _index(self) -> None:
        self._watch.clear()
        self.has_timed_triggers = False
        enabled_rules = [r for r in self.rules.values() if r.get("status") == "enabled"]
        has_state = False
        for r in enabled_rules:
            for t in r.get("triggers") or ():
                tt = t.get("type")
                if tt == "state":
                    has_state = True
                elif tt in ("time", "interval"):
                    self.has_timed_triggers = True
        if not has_state:
            self._last.clear()
            return
        cat = self._catalog()
        for r in enabled_rules:
            rid = r["id"]
            for t in r.get("triggers") or ():
                if t.get("type") != "state":
                    continue
                key = self._key(cat, t)
                if key is None:
                    continue
                op = t["op"]
                want = None if op == "changed" else self._spec_value(cat, t)
                self._watch.setdefault(key, []).append(_CompiledWatch(rid, t["prop"], op, want))
                if key not in self._last:
                    self._last[key] = self._read(*key)
        for key in [k for k in self._last if k not in self._watch]:
            del self._last[key]
        self._prune_wrote(self.clock())

    def _prune_wrote(self, now: float) -> None:
        if not self._wrote:
            return
        ttl = max(self.echo_s, self.fight_s)
        for key in [k for k, w in self._wrote.items() if now - w[0] >= ttl]:
            del self._wrote[key]

    @staticmethod
    def _key(cat: Catalog, ref: dict[str, Any]) -> tuple[str, int, int] | None:
        hit = cat.resolve(ref.get("device"))
        p = hit[1].prop(ref.get("prop")) if hit else None
        return (hit[1].did, p.siid, p.piid) if p else None

    def stats(self, rid: str) -> dict[str, Any]:
        s = self._stats.get(rid)
        if s is None:
            return {"runs_last_hour": 0, "last_run": None, "skipped": ""}
        return {"runs_last_hour": len(s.runs), "last_run": s.last_run, "skipped": s.skipped}

    # --------------------------------------------------------- triggers

    def on_prop(self, did: str, siid: int, piid: int, value: Any) -> None:
        key = (did, siid, piid)
        watchers = self._watch.get(key)
        if watchers is None:
            return
        old = self._last.get(key)
        self._last[key] = value
        wrote = self._wrote.get(key)
        if wrote is not None and self.clock() - wrote[0] < self.echo_s:
            return                        # our own write coming back: never a trigger
        for w in watchers:
            if w.op == "changed":
                triggered = old is not None and old != value
            else:
                triggered = (
                    old is not None
                    and _cmp(w.op, value, w.want)
                    and not _cmp(w.op, old, w.want)
                )
            if triggered:
                self._start(w.rid, f"{w.prop} changed")

    def _spec_value(self, cat: Catalog, ref: dict[str, Any]) -> Any:
        hit = cat.resolve(ref.get("device"))
        p = hit[1].prop(ref.get("prop")) if hit else None
        v = ref.get("value")
        if p is not None and p.type == "enum":
            for val, label in p.enum:
                if label == v:
                    return val
        return v

    def tick(self) -> None:
        """Time and interval triggers; call about every 30 s."""
        if not self.has_timed_triggers:
            return
        now = self.clock()
        local = self.now_local()
        today = local.date().isoformat()
        now_min = local.hour * 60 + local.minute
        for rid, r in self.rules.items():
            if r.get("status") != "enabled":
                continue
            st = self._stats[rid]
            for i, t in enumerate(r.get("triggers") or ()):
                if t.get("type") == "time":
                    at = _minutes(t["at"])
                    late = (now_min - at) * 60 + local.second
                    if (local.weekday() in t.get("days", range(7)) and 0 <= late < CATCH_UP_S
                            and st.fired_on.get(i) != today):
                        st.fired_on[i] = today
                        self._start(rid, f"time {t['at']}")
                elif t.get("type") == "interval":
                    last = st.fired_on.get(i)
                    if last is None:
                        st.fired_on[i] = now
                    elif now - last >= t["minutes"] * 60:
                        st.fired_on[i] = now
                        self._start(rid, f"every {t['minutes']} min")

    # -------------------------------------------------------------- run

    def _start(self, rid: str, why: str) -> None:
        coro = self.fire(rid, why)
        if self._spawn is not None:
            self._spawn(coro)
            return
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def drain(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    def cancel(self) -> None:
        for t in list(self._tasks):
            t.cancel()

    def _conditions_ok(self, cat: Catalog, r: dict[str, Any]) -> bool:
        conds = r.get("conditions") or ()
        if not conds:
            return True
        now_min: int | None = None
        for c in conds:
            if c["type"] == "time":
                if now_min is None:
                    local = self.now_local()
                    now_min = local.hour * 60 + local.minute
                if not in_window(now_min, c["after"], c["before"]):
                    return False
                continue
            key = self._key(cat, c)
            if key is None or not _cmp(c["op"], self._read(*key), self._spec_value(cat, c)):
                return False
        return True

    async def fire(self, rid: str, why: str = "") -> dict[str, Any]:
        r = self.rules.get(rid)
        if r is None or r.get("status") != "enabled":
            return {"ran": False, "why": "not enabled"}
        if rid in self._running:
            return {"ran": False, "why": "already running"}
        st = self._stats[rid]
        now = self.clock()
        self._prune_wrote(now)
        runs = st.runs
        while runs and now - runs[0] >= 3600:
            runs.popleft()
        if st.last_run is not None and now - st.last_run < r.get("cooldown_s",
                                                                   DEFAULT_COOLDOWN):
            st.skipped = "cooldown"
            return {"ran": False, "why": "cooldown"}
        if len(runs) >= r.get("max_per_hour", DEFAULT_PER_HOUR):
            st.skipped = "max runs per hour"
            return {"ran": False, "why": "max runs per hour"}
        cat = self._catalog()
        skip = ""
        if not self._conditions_ok(cat, r):
            skip = "conditions not met"
        steps = []
        if not skip:
            for a in r.get("actions") or ():
                try:
                    step = check_step(a, cat)
                except StepError as e:
                    skip = clean_text(f"action no longer valid: {e}", 120)
                    break
                if step.needs_confirm:
                    skip = "rules cannot control risky devices"
                    break
                steps.append(step)
        if not skip:
            skip = self._fight(rid, steps, now)
        if skip:
            st.skipped = skip
            return {"ran": False, "why": skip}
        self._running.add(rid)
        try:
            st.last_run = now
            runs.append(now)
            st.skipped = ""
            pending: dict[tuple[str, int, int], tuple[Any, tuple[float, str, Any]]] = {}
            for s in steps:
                if s.kind == "set":
                    k = (s.did, s.siid, s.iid)
                    prev = pending[k][0] if k in pending else self._wrote.get(k)
                    marker = (self.clock(), rid, s.value)
                    self._wrote[k] = marker
                    pending[k] = (prev, marker)
            res = None
            try:
                res = await self.executor.run(
                    steps, source=f"rule:{rid}",
                    reason=clean_text(f"{r.get('name', '')}: {why}", 120),
                )
            finally:
                done_keys = {
                    (d.get("did"), d.get("kind"), d.get("target"))
                    for d in (getattr(res, "done", None) or ())
                    if isinstance(d, Mapping)
                }
                for s in steps:
                    if s.kind != "set":
                        continue
                    k = (s.did, s.siid, s.iid)
                    if (s.did, s.kind, s.target) in done_keys:
                        self._wrote[k] = (self.clock(), rid, s.value)
                    elif k in pending:
                        prev, marker = pending.pop(k)
                        if self._wrote.get(k) == marker:
                            if prev is None:
                                self._wrote.pop(k, None)
                            else:
                                self._wrote[k] = prev
        finally:
            self._running.discard(rid)
        if res is None:
            return {"ran": False, "why": "execution failed"}
        return {"ran": True, **res.to_dict()}

    def _fight(self, rid: str, steps: list, now: float) -> str:
        for s in steps:
            if s.kind != "set":
                continue
            w = self._wrote.get((s.did, s.siid, s.iid))
            if w is not None and w[1] != rid and w[2] != s.value and now - w[0] < self.fight_s:
                return f"conflict with rule {w[1]}"
        return ""
