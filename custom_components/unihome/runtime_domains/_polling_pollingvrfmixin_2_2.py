from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'polling' == '__init__' else _il.import_module('.polling', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _PollingVrfMixinSplitMixin2:
    __slots__ = ()

    async def async_poll_fast_occupancy_once(self) -> int:
        plan = self._fast_occupancy_plan()
        if not plan:
            return 0
        fast_bo = getattr(self, "_fast_occ_backoff", None)
        if fast_bo is None:
            fast_bo = self._fast_occ_backoff = {}

        def _back_off(did: str) -> None:
            prev = fast_bo.get(did)
            fails = (prev[0] if prev is not None else 0) + 1
            delay = min(300.0, 10.0 * (2 ** min(fails - 1, 5)))
            fast_bo[did] = (fails, _base.rt.time.monotonic() + delay)

        def _notify_ok(did: str, pvs: Iterable[Any]) -> bool:
            pairs = list(dict.fromkeys(
                (pv.key.siid, pv.key.piid)
                for pv in pvs
                if getattr(pv, "code", -1) == 0 and getattr(pv, "key", None) is not None
            ))
            if not pairs:
                return False
            fast_bo.pop(did, None)
            try:
                self._notify_props_batch(did, pairs)
            except Exception:
                _base.rt._LOG.debug("fast occupancy notify for %s failed", did)
            return True

        all_keys = list(dict.fromkeys(k for _did, keys in plan for k in keys))
        if not all_keys:
            return 0
        get_props = getattr(self.hub, "get_props", None)
        if callable(get_props):
            try:
                res = await get_props(all_keys)
            except Exception as e:
                _base.rt._LOG.debug("fast occupancy poll failed: %s", type(e).__name__)
                for did, _keys in plan:
                    _back_off(did)
                return 0
            by_did: dict[str, list[Any]] = {}
            for pv in res or ():
                k = getattr(pv, "key", None)
                if k is not None:
                    by_did.setdefault(k.did, []).append(pv)
            ok_count = 0
            for did, _keys in plan:
                if _notify_ok(did, by_did.get(did, ())):
                    ok_count += 1
                else:
                    _back_off(did)
            return ok_count

        refresh = getattr(self.hub, "refresh", None)
        if not callable(refresh):
            return 0
        ok_count = 0
        for did, _keys in plan:
            try:
                res = await refresh(did)
            except Exception:
                _back_off(did)
                continue
            if res and _notify_ok(did, res):
                ok_count += 1
            else:
                _back_off(did)
        return ok_count
    def _vrf_tracker(self) -> _vrf_poll.VrfPilotTracker:
        tracker = getattr(self, "_vrf_pilot", None)
        if tracker is None:
            tracker = self._vrf_pilot = _vrf_poll.VrfPilotTracker()
        return tracker
    def vrf_pilot_diagnostics(self) -> dict[str, Any] | None:
        tracker = getattr(self, "_vrf_pilot", None)
        if tracker is None:
            return None
        return tracker.snapshot(_base.rt.time.monotonic())
    def _vrf_local_transport(
        self, did: str, local_transports: list[Any], router: Any
    ) -> tuple[Any | None, str | None]:
        if int(getattr(self, "_poll_interval", 0) or 0) <= 0:
            return (None, "poll_disabled")
        if did in (getattr(self, "excluded", ()) or ()):
            return (None, "excluded")
        rt_pins = getattr(self, "pins", None)
        r_pins = getattr(router, "_pins", None) if router is not None else None
        pin_name = (
            (r_pins.get(did) if isinstance(r_pins, Mapping) else None)
            or (rt_pins.get(did) if isinstance(rt_pins, Mapping) else None)
        )
        pin_base: str | None = None
        if pin_name:
            pin_base = sa.kind_str(pin_name).split("#", 1)[0]
            if pin_base not in _base.rt.LOCAL_KINDS:
                return (None, "pinned_non_local")
        stats_name = getattr(router, "stats_name", None) if router is not None else None
        t_breakers = getattr(router, "_transport_breakers", None) if router is not None else None
        d_breakers = getattr(router, "_breakers", None) if router is not None else None
        first_reason: str | None = None
        for t in local_transports:
            tkind = sa.kind_str(getattr(t, "kind", ""))
            tname = None
            if callable(stats_name):
                with contextlib.suppress(Exception):
                    tname = stats_name(t)
            if pin_name:
                if "#" in str(pin_name):
                    if tname != pin_name:
                        continue
                elif tkind != pin_base:
                    continue
            h = getattr(t, "health", None)
            if h is not None and getattr(h, "connected", True) is False:
                first_reason = first_reason or "local_disconnected"
                continue
            is_sb = getattr(t, "is_standby_for", None)
            if callable(is_sb):
                with contextlib.suppress(Exception):
                    if is_sb(did):
                        first_reason = first_reason or "local_standby"
                        continue
            push_only = getattr(t, "is_push_only_read", None)
            if callable(push_only):
                with contextlib.suppress(Exception):
                    if push_only(did):
                        first_reason = first_reason or "local_push_only"
                        continue
            if tname and isinstance(t_breakers, Mapping):
                tbr = t_breakers.get(tname)
                if tbr is not None and str(getattr(getattr(tbr, "state", None), "name", "") or "") == "OPEN":
                    first_reason = first_reason or "breaker_open"
                    continue
            if tname and isinstance(d_breakers, Mapping):
                dbr = d_breakers.get((tname, did))
                if dbr is not None and str(getattr(getattr(dbr, "state", None), "name", "") or "") == "OPEN":
                    first_reason = first_reason or "breaker_open"
                    continue
            can_reach = getattr(t, "can_reach", None)
            if callable(can_reach):
                try:
                    if not can_reach(did):
                        first_reason = first_reason or "local_unreachable"
                        continue
                except Exception:
                    first_reason = first_reason or "local_unreachable"
                    continue
            return (t, None)
        return (None, first_reason or "no_local")
    def _vrf_collect_targets(
        self,
        local_transports: list[Any],
        router: Any,
        *,
        only_dids: set[str] | None = None,
        poll_only_if_no_local: bool | None = None,
        stamp_heavy: bool = True,
    ) -> list[
        tuple[
            str,
            Any,
            Any,
            tuple[tuple[int, int], ...],
            float,
            tuple[tuple[int, int], ...],
            float,
        ]
    ]:
        if getattr(self, "_stopped", False):
            return []
        poll_interval = int(getattr(self, "_poll_interval", 0) or 0)
        if poll_interval <= 0:
            return []
        hub = getattr(self, "hub", None)
        stack = getattr(self, "stack", None)
        if hub is None or stack is None:
            return []
        devices_map = getattr(hub, "devices", None)
        if not isinstance(devices_map, Mapping) or not devices_map:
            return []
        get_sources = getattr(hub, "sources_view", None)
        if not callable(get_sources):
            get_sources = getattr(hub, "sources", None)
        spec_for = getattr(hub, "spec_for", None)
        if not callable(get_sources) or not callable(spec_for):
            return []
        if poll_only_if_no_local is None:
            poll_only_if_no_local = bool(self._poll_transport_context()[-1])
        excluded = getattr(self, "excluded", ()) or ()
        active_keys_fn = getattr(self, "_active_refresh_keys", None)
        if (
            not stamp_heavy
            and active_keys_fn is not None
            and getattr(active_keys_fn, "__func__", None) is _base.rt.UniHomeRuntime._active_refresh_keys
        ):
            raw_active_keys_fn = active_keys_fn

            def _peek_active_keys(d: str, ks: list[Any]) -> list[Any]:
                return raw_active_keys_fn(d, ks, stamp_heavy=False)

            active_keys_fn = _peek_active_keys
        tracker = self._vrf_tracker()
        targets: list[
            tuple[
                str,
                Any,
                Any,
                tuple[tuple[int, int], ...],
                float,
                tuple[tuple[int, int], ...],
                float,
            ]
        ] = []
        groups_by_parent: dict[str, list[str]] = {}
        core_iv = _vrf_poll.FAST_VRF_CORE_INTERVAL_S
        for did, info in list(devices_map.items()):
            if only_dids is not None and did not in only_dids:
                continue
            if did in excluded or not _vrf_poll.is_pilot_vrf(did, info):
                continue
            if not get_sources(did):
                continue
            spec = spec_for(did)
            if spec is None:
                continue
            local_tr, skip_reason = self._vrf_local_transport(did, local_transports, router)
            if local_tr is None:
                tracker.note_skip(skip_reason or "no_local")
                continue
            if poll_only_if_no_local:
                tracker.note_skip("poll_only_if_no_local")
                continue
            model = str(getattr(info, "model", "") or "")
            core_pairs, core_interval, slow_pairs, slow_interval = self._resolve_vrf_groups_cached(
                did, model, spec, poll_interval, active_keys_fn
            )
            if not core_pairs and not slow_pairs:
                continue
            core_iv = core_interval
            parent_did = _vrf_poll.parent_did_of(did, info)
            groups_by_parent.setdefault(parent_did, []).append(did)
            targets.append(
                (did, info, local_tr, core_pairs, core_interval, slow_pairs, slow_interval)
            )
        if targets:
            tracker.ensure_stagger(groups_by_parent, core_iv, _base.rt.time.monotonic())
        return targets
    def _has_fast_vrf_targets(self) -> bool:
        if getattr(self, "_stopped", False) or int(getattr(self, "_poll_interval", 0) or 0) <= 0:
            return False
        hub = getattr(self, "hub", None)
        stack = getattr(self, "stack", None)
        if hub is None or stack is None:
            return False
        devices_map = getattr(hub, "devices", None)
        if not isinstance(devices_map, Mapping) or not devices_map:
            return False
        excluded = getattr(self, "excluded", ()) or ()
        if not any(
            did not in excluded and _vrf_poll.is_pilot_vrf(did, info)
            for did, info in list(devices_map.items())
        ):
            return False
        _, _, _, local_transports, router, *_, poll_only_if_no_local = self._poll_transport_context()
        if poll_only_if_no_local:
            return False
        return bool(
            self._vrf_collect_targets(
                local_transports, router, poll_only_if_no_local=False, stamp_heavy=False
            )
        )
    def _next_fast_vrf_delay(self) -> float:
        tracker = getattr(self, "_vrf_pilot", None)
        if tracker is None:
            return _vrf_poll.FAST_VRF_CORE_INTERVAL_S
        _, _, _, local_transports, router, *_, poll_only_if_no_local = self._poll_transport_context()
        if poll_only_if_no_local:
            return _vrf_poll.FAST_VRF_CORE_INTERVAL_S
        targets = self._vrf_collect_targets(
            local_transports, router, poll_only_if_no_local=False, stamp_heavy=False
        )
        if not targets:
            return _vrf_poll.FAST_VRF_CORE_INTERVAL_S
        return tracker.next_delay(
            [
                (did, core_pairs, core_interval, slow_pairs, slow_interval)
                for did, _info, _tr, core_pairs, core_interval, slow_pairs, slow_interval in targets
            ],
            _base.rt.time.monotonic(),
        )
    @staticmethod
    def _current_asyncio_task() -> Any | None:
        cur_fn = getattr(sys.modules.get("asyncio"), "current_task", None)
        if not callable(cur_fn):
            return None
        with contextlib.suppress(RuntimeError):
            return cur_fn()
        return None
    def _cancel_vrf_read_tasks(self, did: str | None = None) -> None:
        read_tasks = getattr(self, "_vrf_read_tasks", None)
        if not read_tasks:
            return
        cur = self._current_asyncio_task()
        if did is None:
            for tset in list(read_tasks.values()):
                for t in list(tset):
                    if t is not cur and not t.done():
                        t.cancel()
            read_tasks.clear()
            return
        tset = read_tasks.pop(did, None)
        if tset:
            for t in list(tset):
                if t is not cur and not t.done():
                    t.cancel()
    def _drop_vrf_device(self, did: str) -> None:
        self._invalidate_vrf_group_cache(did)
        self._cancel_vrf_confirm_timers(did)
        self._cancel_vrf_read_tasks(did)
        inflight = getattr(self, "_vrf_inflight", None)
        if inflight is not None:
            inflight.discard(did)
        tracker = getattr(self, "_vrf_pilot", None)
        if tracker is not None:
            tracker.forget(did)
    async def _vrf_read_local(
        self, did: str, local_tr: Any, pairs: tuple[tuple[int, int], ...]
    ) -> list[Any] | None:
        from unihome.core.types import PropKey

        if getattr(self, "_stopped", False) or did in (getattr(self, "excluded", ()) or ()):
            return []
        keys = [PropKey(did, s, p) for s, p in pairs]
        if not keys:
            return []
        hub = self.hub
        is_real_hub = callable(getattr(hub, "_store", None)) and "get_props" not in getattr(
            hub, "__dict__", {}
        )
        if is_real_hub and not callable(getattr(local_tr, "get_props", None)):
            return []
        tracker = self._vrf_tracker()
        gen = tracker.generation(did)
        use_direct = is_real_hub
        reader = local_tr.get_props if use_direct else hub.get_props
        cached_fn = getattr(hub, "cached", None)
        out: list[Any] | None = None
        changed_pairs: list[tuple[int, int]] = []
        read_tasks = getattr(self, "_vrf_read_tasks", None)
        if read_tasks is None:
            read_tasks = self._vrf_read_tasks = {}
        cur_task = self._current_asyncio_task()
        bucket = read_tasks.setdefault(did, set()) if cur_task is not None else None
        if bucket is not None and cur_task is not None:
            bucket.add(cur_task)

        def _is_stale() -> bool:
            return (
                bool(getattr(self, "_stopped", False))
                or did in (getattr(self, "excluded", ()) or ())
                or tracker.generation(did) != gen
            )

        try:
            for idx in range(0, len(keys), 10):
                if _is_stale():
                    return []
                chunk = keys[idx : idx + 10]
                real_read_t0 = sys.modules["time"].monotonic()
                res = await reader(chunk)
                if _is_stale():
                    return []
                if res is None:
                    continue
                if out is None:
                    out = []
                for pv in res:
                    out.append(pv)
                    k = getattr(pv, "key", None)
                    if use_direct:
                        prev = cached_fn(k) if (k is not None and callable(cached_fn)) else None
                        stored = hub._store(pv, kind="read", read_t0=real_read_t0)
                        if k is not None and getattr(pv, "code", -1) == 0 and stored:
                            cur = cached_fn(k) if callable(cached_fn) else pv
                            cur_val = getattr(cur, "value", getattr(pv, "value", None))
                            _missing_pv = object()
                            if (
                                prev is None
                                or getattr(prev, "code", -1) != 0
                                or getattr(prev, "value", _missing_pv) != cur_val
                            ):
                                changed_pairs.append((k.siid, k.piid))
                    elif k is not None and getattr(pv, "code", -1) == 0:
                        changed_pairs.append((k.siid, k.piid))
        finally:
            if cur_task is not None:
                cur_bucket = read_tasks.get(did)
                if cur_bucket is not None:
                    cur_bucket.discard(cur_task)
                    if not cur_bucket:
                        read_tasks.pop(did, None)
        if _is_stale():
            return []
        if changed_pairs:
            with contextlib.suppress(Exception):
                self._notify_props_batch(did, list(dict.fromkeys(changed_pairs)))
        return out
    async def _run_vrf_targets(
        self,
        targets: list[
            tuple[
                str,
                Any,
                Any,
                tuple[tuple[int, int], ...],
                float,
                tuple[tuple[int, int], ...],
                float,
            ]
        ],
    ) -> int:
        if not targets or getattr(self, "_stopped", False):
            return 0
        tracker = self._vrf_tracker()
        inflight = getattr(self, "_vrf_inflight", None)
        if inflight is None:
            inflight = self._vrf_inflight = set()
        now = _base.rt.time.monotonic()
        by_parent: dict[
            str,
            list[
                tuple[
                    str,
                    Any,
                    tuple[tuple[int, int], ...],
                    float,
                    dict[tuple[int, int], float],
                    str,
                ]
            ],
        ] = {}
        for did, info, local_tr, core_pairs, core_interval, slow_pairs, slow_interval in targets:
            if did in inflight:
                tracker.note_skip("in_flight")
                continue
            pairs, kind = tracker.plan_due(
                did, core_pairs, core_interval, slow_pairs, slow_interval, now
            )
            if not pairs or kind is None:
                continue
            from unihome.core.types import PropKey as _VrfPropKey

            self._active_refresh_keys(did, [_VrfPropKey(did, s, p) for s, p in pairs], stamp_heavy=True)
            base_intervals = {
                **{p: slow_interval for p in slow_pairs},
                **{p: core_interval for p in core_pairs},
            }
            parent = _vrf_poll.parent_did_of(did, info)
            by_parent.setdefault(parent, []).append(
                (did, local_tr, pairs, core_interval, base_intervals, kind)
            )
        if not by_parent:
            return 0

        sem = _base.rt.asyncio.Semaphore(4)

        async def _run_one(
            did: str,
            local_tr: Any,
            pairs: tuple[tuple[int, int], ...],
            core_interval: float,
            base_intervals: dict[tuple[int, int], float],
            kind: str,
        ) -> int:
            if getattr(self, "_stopped", False) or did in (getattr(self, "excluded", ()) or ()):
                return 0
            real_asyncio = sys.modules["asyncio"]
            gen = tracker.generation(did)
            inflight.add(did)
            read_task = real_asyncio.create_task(self._vrf_read_local(did, local_tr, pairs))
            try:
                tracker.record_read_attempt(kind)
                async with real_asyncio.timeout(15.0):
                    res = await read_task
            except real_asyncio.CancelledError:
                if not read_task.done():
                    read_task.cancel()
                    with contextlib.suppress(BaseException):
                        await read_task
                cur = self._current_asyncio_task()
                if not getattr(self, "_stopped", False) and (
                    cur is None or not cur.cancelling()
                ):
                    return 0
                raise
            except Exception as err:
                _base.rt._LOG.debug("vrf %s poll failed for %s: %s", kind, did, type(err).__name__)
                if (
                    not getattr(self, "_stopped", False)
                    and did not in (getattr(self, "excluded", ()) or ())
                    and tracker.generation(did) == gen
                ):
                    tracker.record_failure(did, core_interval, _base.rt.time.monotonic())
                return 0
            finally:
                inflight.discard(did)

            if (
                getattr(self, "_stopped", False)
                or did in (getattr(self, "excluded", ()) or ())
                or tracker.generation(did) != gen
            ):
                return 0

            now_done = _base.rt.time.monotonic()
            if res is None:
                tracker.record_read(did, pairs, now_done)
                return 1
            ok_values: dict[tuple[int, int], Any] = {}
            err_by_pair: dict[tuple[int, int], int | None] = {}
            for pv in res:
                k = getattr(pv, "key", None)
                if k is None:
                    continue
                pair = (k.siid, k.piid)
                code = getattr(pv, "code", -1)
                if code == 0:
                    ok_values[pair] = getattr(pv, "value", None)
                else:
                    err_by_pair[pair] = code if isinstance(code, int) else None
            if not ok_values:
                tracker.record_failure(did, core_interval, now_done)
                unsupported = {p: c for p, c in err_by_pair.items() if c == -4004}
                if unsupported:
                    tracker.record_prop_failures(did, unsupported, base_intervals, now_done)
                return 0
            tracker.record_read(did, ok_values.keys(), now_done)
            tracker.clear_unconfirmed_matching(did, ok_values)
            failed = {p: err_by_pair.get(p) for p in pairs if p not in ok_values}
            if failed:
                tracker.record_prop_failures(did, failed, base_intervals, now_done)
            return 1

        async def _run_parent(
            jobs: list[
                tuple[str, Any, tuple[tuple[int, int], ...], float, dict[tuple[int, int], float], str]
            ]
        ) -> int:
            ok = 0
            async with sem:
                for did, local_tr, pairs, core_interval, base_intervals, kind in jobs:
                    ok += await _run_one(did, local_tr, pairs, core_interval, base_intervals, kind)
            return ok

        counts = await _base.rt.asyncio.gather(*(_run_parent(jobs) for jobs in by_parent.values()))
        return sum(counts)
    async def async_poll_fast_vrf_once(self) -> int:
        if getattr(self, "_stopped", False):
            return 0
        _, _, _, local_transports, router, *_, poll_only_if_no_local = self._poll_transport_context()
        if poll_only_if_no_local:
            return 0
        targets = self._vrf_collect_targets(
            local_transports, router, poll_only_if_no_local=False, stamp_heavy=False
        )
        if not targets:
            return 0
        return await self._run_vrf_targets(targets)
    def _cancel_vrf_confirm_timers(self, did: str | None = None) -> None:
        handles = getattr(self, "_vrf_confirm_handles", None)
        tasks = getattr(self, "_vrf_confirm_tasks", None)
        if did is None:
            if handles:
                for h in list(handles.values()):
                    h.cancel()
                handles.clear()
            if tasks:
                cur = self._current_asyncio_task()
                for t in list(tasks.values()):
                    if t is not cur and not t.done():
                        t.cancel()
                tasks.clear()
            return
        if handles:
            h = handles.pop(did, None)
            if h is not None:
                h.cancel()
        if tasks:
            t = tasks.pop(did, None)
            cur = self._current_asyncio_task()
            if t is not None and t is not cur and not t.done():
                t.cancel()
