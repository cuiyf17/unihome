from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'polling' == '__init__' else _il.import_module('.polling', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _PollingVrfMixinSplitMixin3:
    __slots__ = ()

    def schedule_vrf_write_confirm(
        self, did: str, values: Mapping[tuple[int, int], Any]
    ) -> None:
        """Schedule read-only local verification (3s then 8s) after a pilot VRF write."""
        if getattr(self, "_stopped", False) or not values:
            return
        if int(getattr(self, "_poll_interval", 0) or 0) <= 0:
            return
        if did in (getattr(self, "excluded", ()) or ()):
            return
        hub = getattr(self, "hub", None)
        dev_fn = getattr(hub, "device", None) if hub is not None else None
        info = dev_fn(did) if callable(dev_fn) else None
        if not _vrf_poll.is_pilot_vrf(did, info):
            return
        _, _, _, local_transports, router, *_ = self._poll_transport_context()
        local_tr, skip_reason = self._vrf_local_transport(did, local_transports, router)
        tracker = self._vrf_tracker()
        if local_tr is None:
            tracker.note_skip(skip_reason or "no_local")
            return
        self._cancel_vrf_confirm_timers(did)
        delays = _vrf_poll.FAST_VRF_CONFIRM_DELAYS_S
        if not delays:
            return
        spec_for = getattr(hub, "spec_for", None)
        spec = spec_for(did) if callable(spec_for) else None
        core_pairs: tuple[tuple[int, int], ...] = tuple(values)
        if spec is not None:
            resolved_core, _, _, _ = self._resolve_vrf_groups_cached(
                did,
                str(getattr(info, "model", "") or ""),
                spec,
                int(getattr(self, "_poll_interval", 60) or 60),
                getattr(self, "_active_refresh_keys", None),
            )
            if resolved_core:
                core_pairs = resolved_core
        token = tracker.begin_confirm(did, values, _base.rt.time.monotonic())
        try:
            loop = getattr(getattr(self, "hass", None), "loop", None) or _base.rt.asyncio.get_running_loop()
        except RuntimeError:
            tracker.cancel_confirm(did)
            return
        handles = getattr(self, "_vrf_confirm_handles", None)
        if handles is None:
            handles = self._vrf_confirm_handles = {}
        tasks = getattr(self, "_vrf_confirm_tasks", None)
        if tasks is None:
            tasks = self._vrf_confirm_tasks = {}

        def _schedule_step(step_idx: int, delay_s: float) -> None:
            if getattr(self, "_stopped", False):
                return
            late = loop.call_later(max(0.01, float(delay_s)), _fire_step, step_idx)
            handles[did] = late

        def _fire_step(step_idx: int) -> None:
            handles.pop(did, None)
            if getattr(self, "_stopped", False):
                return
            task = loop.create_task(_verify_step(step_idx))
            tasks[did] = task

            def _cleanup(done: _base.rt.asyncio.Task[Any]) -> None:
                if tasks.get(did) is done:
                    tasks.pop(did, None)

            task.add_done_callback(_cleanup)

        async def _verify_step(step_idx: int) -> None:
            if getattr(self, "_stopped", False):
                return
            if int(getattr(self, "_poll_interval", 0) or 0) <= 0 or did in (
                getattr(self, "excluded", ()) or ()
            ):
                tracker.cancel_confirm(did)
                return
            pending_keys = tracker.confirm_keys(did, token)
            if not pending_keys:
                return
            _, _, _, cur_local, cur_router, *_ = self._poll_transport_context()
            cur_tr, cur_reason = self._vrf_local_transport(did, cur_local, cur_router)
            if cur_tr is None:
                tracker.note_skip(cur_reason or "no_local")
                tracker.finish_confirm_unconfirmed(did, token)
                return
            read_pairs = tuple(dict.fromkeys((*core_pairs, *pending_keys)))[:10]
            read_started_at = _base.rt.time.monotonic()
            gen = tracker.generation(did)
            read_versions = tracker.confirm_versions(did, token)
            from unihome.core.types import PropKey

            uw_map = getattr(self.hub, "_unconfirmed_writes", None)
            saved_uw: dict[PropKey, tuple[float, Any]] = {}
            if isinstance(uw_map, dict):
                for sp in pending_keys:
                    pk = PropKey(did, sp[0], sp[1])
                    if pk in uw_map:
                        saved_uw[pk] = uw_map[pk]
            ok_values: dict[tuple[int, int], Any] = {}
            inflight = getattr(self, "_vrf_inflight", None)
            if inflight is None:
                inflight = self._vrf_inflight = set()
            inflight.add(did)
            try:
                res = await self._vrf_read_local(did, cur_tr, read_pairs)
            except Exception as err:
                _base.rt._LOG.debug("vrf write confirm read failed for %s: %s", did, type(err).__name__)
                res = []
            finally:
                inflight.discard(did)

            if (
                getattr(self, "_stopped", False)
                or did in (getattr(self, "excluded", ()) or ())
                or tracker.generation(did) != gen
            ):
                return
            if res is not None:
                ok_values = {
                    (pv.key.siid, pv.key.piid): getattr(pv, "value", None)
                    for pv in res
                    if getattr(pv, "code", -1) == 0 and getattr(pv, "key", None) is not None
                }
                if ok_values:
                    tracker.record_read(did, ok_values.keys(), _base.rt.time.monotonic())
            active, completed = tracker.reconcile_confirm(
                did, token, ok_values, read_started_at, read_versions=read_versions
            )
            if not completed and saved_uw and isinstance(uw_map, dict):
                for pk, entry_val in saved_uw.items():
                    if (pk.siid, pk.piid) in tracker.confirm_keys(did, token) and pk not in uw_map:
                        uw_map[pk] = entry_val
            if completed or not active:
                return
            cur_delays = _vrf_poll.FAST_VRF_CONFIRM_DELAYS_S
            if step_idx + 1 < len(cur_delays):
                next_wait = float(cur_delays[step_idx + 1]) - float(cur_delays[step_idx])
                _schedule_step(step_idx + 1, max(0.01, next_wait))
                return
            leftover = tracker.finish_confirm_unconfirmed(did, token)
            if leftover:
                _base.rt._LOG.debug(
                    "VRF write for %s left unconfirmed after confirm reads: %s",
                    did,
                    sorted(leftover),
                )

        _schedule_step(0, float(delays[0]))
    def _sleepy_cloud_http_available(self, did: str) -> bool:
        """Return True when an active, non-standby, non-broken cloud_http transport can reach *did*."""
        stack = getattr(self, "stack", None)
        transports = getattr(stack, "transports", None) if stack is not None else None
        if not transports:
            return False
        router = getattr(stack, "router", None)
        stats_name = getattr(router, "stats_name", None) if router is not None else None
        breakers = getattr(router, "_transport_breakers", None) if router is not None else None
        for t in transports:
            if sa.kind_str(getattr(t, "kind", "")) != "cloud_http":
                continue
            h = getattr(t, "health", None)
            if h is not None and getattr(h, "connected", True) is False:
                continue
            is_sb = getattr(t, "is_standby_for", None)
            if callable(is_sb):
                with contextlib.suppress(Exception):
                    if is_sb(did):
                        continue
            if callable(stats_name) and isinstance(breakers, Mapping):
                tbr = breakers.get(stats_name(t))
                if tbr is not None and str(getattr(getattr(tbr, "state", None), "name", "") or "") == "OPEN":
                    continue
            can_reach = getattr(t, "can_reach", None)
            if callable(can_reach):
                with contextlib.suppress(Exception):
                    if not can_reach(did):
                        continue
            return True
        return False
    def _sleepy_blt_effective_srcs(self, did: str, raw_srcs: Iterable[Any]) -> set[str]:
        """Drop offline or unverified push-only local sources so cloud_http can poll dead/offline blt.* sensors."""
        srcs = {sa.kind_str(s) for s in (raw_srcs or ())}
        if not did.startswith("blt.") or "cloud_http" not in srcs:
            return srcs
        stack = getattr(self, "stack", None)
        transports = getattr(stack, "transports", None) or ()
        if not transports:
            return srcs
        router = getattr(stack, "router", None)
        is_push_active = getattr(router, "is_push_active_for", None) if router is not None else None
        by_kind: dict[str, list[Any]] = {}
        for t in transports:
            by_kind.setdefault(sa.kind_str(t.kind), []).append(t)

        def _transport_active_for_blt(t: Any) -> bool:
            h = getattr(t, "health", None)
            if h is not None and getattr(h, "connected", True) is False:
                return False
            is_sb = getattr(t, "is_standby_for", None)
            if callable(is_sb):
                with contextlib.suppress(Exception):
                    if is_sb(did):
                        return False
            can_reach = getattr(t, "can_reach", None)
            if callable(can_reach):
                with contextlib.suppress(Exception):
                    if not can_reach(did):
                        has_p = getattr(t, "has_push", None)
                        if not (callable(has_p) and bool(has_p(did))):
                            return False
            push_only = getattr(t, "is_push_only_read", None)
            if callable(push_only):
                is_po = False
                with contextlib.suppress(Exception):
                    is_po = bool(push_only(did))
                if is_po:
                    if callable(is_push_active):
                        with contextlib.suppress(Exception):
                            if not bool(is_push_active(t, did)):
                                return False
                    has_vp = getattr(t, "has_verified_push", None)
                    if callable(has_vp):
                        with contextlib.suppress(Exception):
                            return bool(has_vp(did))
                        return False
                    has_p = getattr(t, "has_push", None)
                    if callable(has_p):
                        with contextlib.suppress(Exception):
                            return bool(has_p(did))
                        return False
            return True

        for kind in list(srcs):
            if kind in ("cloud_http", "cloud_mqtt") or kind not in by_kind:
                continue
            if not any(_transport_active_for_blt(t) for t in by_kind[kind]):
                srcs.discard(kind)
        return srcs
    def _has_active_verified_push(self, did: str, raw_srcs: Iterable[Any]) -> bool:
        """Return True when *did* already has an active verified push transport or recent push."""
        (
            _wide_push,
            per_device,
            push_only_per_device,
            _local_transports,
            router,
            _push_active,
            _wide_push_covers,
            _has_active_local_read_reach,
            _is_push_only_local,
            _has_active_mesh_reader,
            _poll_only_if_no_local,
        ) = self._poll_transport_context()
        srcs = {sa.kind_str(s) for s in (raw_srcs or ())}
        if _wide_push_covers(did, srcs):
            return True

        def _transport_push_verified(t: Any, tdid: str) -> bool:
            check = getattr(t, "has_verified_push", None)
            if callable(check):
                return bool(check(tdid))
            return bool(t.has_push(tdid))

        if any(
            _transport_push_verified(t, did) and _push_active(t, did)
            for k in srcs & per_device.keys()
            for t in per_device[k]
        ):
            return True
        if (
            bool(push_only_per_device)
            and ("cloud_http" in srcs or "cloud_mqtt" in srcs)
            and any(_transport_push_verified(t, did) and _push_active(t, did) for t in push_only_per_device)
        ):
            return True
        has_recent_push = getattr(router, "has_recent_push", None)
        fresh = has_recent_push if callable(has_recent_push) else getattr(router, "push_sources", None)
        return bool(callable(fresh) and self._pushed_recently(fresh, did))
