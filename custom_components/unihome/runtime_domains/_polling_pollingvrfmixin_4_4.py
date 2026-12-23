from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'polling' == '__init__' else _il.import_module('.polling', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _PollingVrfMixinSplitMixin4:
    __slots__ = ()

    async def async_poll_once(self) -> int:
        (
            wide_push,
            per_device,
            push_only_per_device,
            local_transports,
            router,
            _push_active,
            _wide_push_covers,
            _has_active_local_read_reach,
            _is_push_only_local,
            _has_active_mesh_reader,
            poll_only_if_no_local,
        ) = self._poll_transport_context()

        has_recent_push = getattr(router, "has_recent_push", None)
        fresh = has_recent_push if callable(has_recent_push) else getattr(router, "push_sources", None)
        sources_view = getattr(self.hub, "sources_view", None)
        get_sources = sources_view if callable(sources_view) else self.hub.sources
        hub_dev = getattr(self.hub, "device", None)
        poll_backoff = getattr(self, "_poll_backoff", None)
        if poll_backoff is None:
            poll_backoff = self._poll_backoff = {}
        poll_interval = int(getattr(self, "_poll_interval", 0) or 0)
        poll_fresh_s = max(float(poll_interval or 0), 30.0)
        last_seen_map = getattr(self, "last_seen", None)
        if not isinstance(last_seen_map, Mapping):
            last_seen_map = {}
        now = _base.rt.time.monotonic()
        now_wall = _base.rt.time.time()
        eligible: list[str] = []
        eligible_srcs: dict[str, set[str]] = {}
        sleepy_poll_dids: set[str] = set()
        sleepy_at = getattr(self, "_sleepy_cloud_poll_at", None)
        if sleepy_at is None:
            sleepy_at = self._sleepy_cloud_poll_at = {}
        meter_dids: list[str] = []
        meter_srcs: dict[str, set[str]] = {}
        unpushed_dids: list[str] = []
        local_mips_push_dids: list[str] = []
        vrf_pilot_dids: set[str] = set()

        def _has_local_mips_push(tdid: str, tsrcs: set[str]) -> bool:
            for t in wide_push:
                fn = getattr(t, "is_local_mips_push", None)
                if callable(fn) and _push_active(t, tdid):
                    with contextlib.suppress(Exception):
                        if fn(tdid):
                            return True
            for sk in tsrcs & per_device.keys():
                for t in per_device[sk]:
                    fn = getattr(t, "is_local_mips_push", None)
                    if callable(fn) and _push_active(t, tdid):
                        with contextlib.suppress(Exception):
                            if fn(tdid):
                                return True
            return False

        hub_spec_for = getattr(self.hub, "spec_for", None)
        devices_map = self.hub.devices
        for did in list(devices_map):
            raw_srcs = get_sources(did)
            if not raw_srcs or did in self.excluded:
                continue
            srcs = {sa.kind_str(s) for s in raw_srcs}
            info = devices_map.get(did) if isinstance(devices_map, Mapping) else (hub_dev(did) if callable(hub_dev) else None)
            if _wide_push_covers(did, srcs):
                if (
                    not _base.rt._is_sleepy_or_passive_device(self.hub, did, info)
                    and _has_local_mips_push(did, srcs)
                ):
                    backoff = poll_backoff.get(did)
                    if backoff is None or now >= backoff[1]:
                        local_mips_push_dids.append(did)
                if not (did.startswith("blt.") and srcs <= {"cloud_http", "cloud_mqtt"}):
                    continue      # transport-wide push covers every prop of the device
            if (
                poll_interval > 0
                and not poll_only_if_no_local
                and _vrf_poll.is_pilot_vrf(did, info)
                and callable(hub_spec_for)
                and hub_spec_for(did) is not None
            ):
                local_tr, skip_reason = self._vrf_local_transport(did, local_transports, router)
                if local_tr is not None:
                    vrf_pilot_dids.add(did)
                    continue
                self._vrf_tracker().note_skip(skip_reason or "no_local")
            is_sleepy = _base.rt._is_sleepy_or_passive_device(self.hub, did, info)
            sleepy_spec = (
                hub_spec_for(did)
                if is_sleepy and did.startswith("blt.") and callable(hub_spec_for)
                else None
            )
            eff_sleepy_srcs = (
                self._sleepy_blt_effective_srcs(did, srcs)
                if is_sleepy and did.startswith("blt.")
                else srcs
            )
            sleepy_pollable = is_sleepy and _base.rt._sleepy_wifi_cloud_pollable(info, eff_sleepy_srcs, sleepy_spec)
            if is_sleepy and not sleepy_pollable:
                continue
            if sleepy_pollable and not self._sleepy_cloud_http_available(did):
                continue
            backoff = poll_backoff.get(did)
            backed_off = backoff is not None and now < backoff[1]
            def _transport_push_verified(t: Any, tdid: str) -> bool:
                check = getattr(t, "has_verified_push", None)
                if callable(check):
                    return bool(check(tdid))
                return bool(t.has_push(tdid))

            fresh_skip = (
                any(
                    _transport_push_verified(t, did) and _push_active(t, did)
                    for k in srcs & per_device.keys()
                    for t in per_device[k]
                )
                or (
                    bool(push_only_per_device)
                    and ("cloud_http" in srcs or "cloud_mqtt" in srcs)
                    and any(_transport_push_verified(t, did) and _push_active(t, did) for t in push_only_per_device)
                )
                or (callable(fresh) and self._pushed_recently(fresh, did))
            )
            if sleepy_pollable:
                if fresh_skip or backed_off:
                    continue
                last_sleepy_at = sleepy_at.get(did)
                if (
                    last_sleepy_at is not None
                    and (now - float(last_sleepy_at)) < _base.rt._SLEEPY_CLOUD_POLL_INTERVAL_S
                ):
                    continue
                sleepy_poll_dids.add(did)
                eligible.append(did)
                eligible_srcs[did] = srcs
                continue
            if not fresh_skip:
                if poll_only_if_no_local and self._has_local_reach(local_transports, did):
                    if (
                        poll_interval > 0
                        and not backed_off
                        and ("cloud_http" in srcs or "cloud_mqtt" in srcs or _has_active_mesh_reader(did))
                        and _is_push_only_local(did)
                    ):
                        unpushed_dids.append(did)
                    continue
                if poll_interval > 0:
                    last_ts = float(last_seen_map.get(did, 0.0) or 0.0)
                    if last_ts > 0.0 and (now_wall - last_ts) < poll_fresh_s * 0.85:
                        fresh_skip = True
            if fresh_skip:
                if poll_interval > 0 and not backed_off:
                    meter_dids.append(did)
                    meter_srcs[did] = srcs
                    if ("cloud_http" in srcs or "cloud_mqtt" in srcs or _has_active_mesh_reader(did)) and _is_push_only_local(did):
                        unpushed_dids.append(did)
                if not backed_off and _has_local_mips_push(did, srcs):
                    local_mips_push_dids.append(did)
                continue
            if backed_off:
                continue
            eligible.append(did)
            eligible_srcs[did] = srcs

        meter_at = getattr(self, "_meter_poll_at", None)
        if meter_at is None:
            meter_at = self._meter_poll_at = {}
        meter_jobs: list[tuple[str, list[Any]]] = []
        if meter_dids:
            for did in meter_dids:
                if (now - float(meter_at.get(did, 0.0) or 0.0)) < poll_fresh_s * 0.85:
                    continue
                keys = [
                    k
                    for k in self._meter_keys(did)
                    if self._meter_stale(k, now, poll_fresh_s * 0.85)
                ]
                if keys:
                    meter_jobs.append((did, keys))

        unpushed_at = getattr(self, "_unpushed_poll_at", None)
        if unpushed_at is None:
            unpushed_at = self._unpushed_poll_at = {}
        unpushed_jobs: list[tuple[str, list[Any]]] = []
        if unpushed_dids and callable(getattr(self.hub, "spec_for", None)):
            from unihome.core.types import PropKey

            spec_for_fn = self.hub.spec_for
            active_keys_fn = getattr(self, "_active_refresh_keys", None)
            meter_key_map = {
                did: {(k.siid, k.piid) for k in mkeys}
                for did, mkeys in meter_jobs
            }
            push_key_checkers = list(
                dict.fromkeys(
                    t
                    for t in (*local_transports, *push_only_per_device, *(t for ts in per_device.values() for t in ts))
                    if callable(getattr(t, "has_pushed_key", None))
                )
            )
            for did in unpushed_dids:
                if (now - float(unpushed_at.get(did, 0.0) or 0.0)) < poll_fresh_s * 0.85:
                    continue
                spec = spec_for_fn(did)
                if spec is None:
                    continue
                already_meter = meter_key_map.get(did, ())
                rkeys = [
                    PropKey(did, p.siid, p.piid)
                    for p in spec.iter_props()
                    if p.readable and (p.siid, p.piid) not in already_meter
                ]
                if callable(active_keys_fn) and rkeys:
                    filtered = active_keys_fn(did, rkeys)
                    if filtered is not None:
                        rkeys = filtered
                if not rkeys:
                    continue
                active_checkers = [
                    t
                    for t in push_key_checkers
                    if _push_active(t, did)
                    and (not callable(getattr(t, "can_reach", None)) or t.can_reach(did))
                ]
                if not active_checkers:
                    continue
                info = devices_map.get(did) if isinstance(devices_map, Mapping) else (hub_dev(did) if callable(hub_dev) else None)
                model_low = str(getattr(info, "model", "") or "").strip().lower() if info is not None else ""
                is_mains_occ = model_low in _base.rt._MAINS_OCCUPANCY_MODELS

                def _checker_has_key(
                    t: Any,
                    k: Any,
                    _did: str = did,
                    _spec: Any = spec,
                    _is_mains_occ: bool = is_mains_occ,
                ) -> bool:
                    max_age_s: float | None = None
                    if sa.kind_str(t.kind) == "esphome_mesh":
                        prop_obj = _spec.prop(k.siid, k.piid) if hasattr(_spec, "prop") else None
                        pname = str(getattr(getattr(prop_obj, "urn", None), "name", "") or getattr(prop_obj, "name", "") or "").lower()
                        if pname in _base.rt._OCCUPANCY_PROP_NAMES or (_is_mains_occ and (k.siid, k.piid) == (2, 1)):
                            max_age_s = 300.0
                    if max_age_s is not None:
                        try:
                            return bool(t.has_pushed_key(_did, k.siid, k.piid, max_age_s=max_age_s))
                        except TypeError:
                            pass
                    return bool(t.has_pushed_key(_did, k.siid, k.piid))

                missing_keys = [
                    k
                    for k in rkeys
                    if not any(_checker_has_key(t, k) for t in active_checkers)
                ]
                if missing_keys:
                    unpushed_jobs.append((did, missing_keys))

        catchup_at = getattr(self, "_catchup_poll_at", None)
        if catchup_at is None:
            catchup_at = self._catchup_poll_at = {}
        catchup_jobs: list[tuple[str, list[Any]]] = []
        select_catchup = getattr(self.hub, "select_catchup_keys", None)
        if (
            local_mips_push_dids
            and callable(select_catchup)
            and callable(getattr(self.hub, "spec_for", None))
            and callable(getattr(self.hub, "get_props", None))
        ):
            from unihome.core.types import PropKey

            spec_for_cu = self.hub.spec_for
            active_keys_cu = getattr(self, "_active_refresh_keys", None)
            meter_key_cu = {
                did: {(k.siid, k.piid) for k in mkeys}
                for did, mkeys in meter_jobs
            }
            unpushed_key_cu = {
                did: {(k.siid, k.piid) for k in ukeys}
                for did, ukeys in unpushed_jobs
            }
            stale_ttl_s = max(poll_fresh_s * 6.0, 600.0)
            for did in local_mips_push_dids:
                spec = spec_for_cu(did)
                if spec is None:
                    continue
                already = set(meter_key_cu.get(did, ())) | set(unpushed_key_cu.get(did, ()))
                rkeys = [
                    PropKey(did, p.siid, p.piid)
                    for p in spec.iter_props()
                    if p.readable and (p.siid, p.piid) not in already
                ]
                if callable(active_keys_cu) and rkeys:
                    filtered = active_keys_cu(did, rkeys)
                    if filtered is not None:
                        rkeys = filtered
                if not rkeys:
                    continue
                need_keys, reason = select_catchup(
                    did,
                    rkeys,
                    stale_after_s=stale_ttl_s,
                    write_confirm_grace_s=3.0,
                    now=now,
                )
                if not need_keys:
                    continue
                if reason == "stale" and (now - float(catchup_at.get(did, 0.0) or 0.0)) < poll_fresh_s * 0.85:
                    continue
                catchup_jobs.append((did, need_keys))

        vrf_targets = (
            self._vrf_collect_targets(
                local_transports,
                router,
                only_dids=vrf_pilot_dids,
                poll_only_if_no_local=poll_only_if_no_local,
                stamp_heavy=False,
            )
            if vrf_pilot_dids
            else []
        )
        if not eligible and not meter_jobs and not unpushed_jobs and not catchup_jobs and not vrf_targets:
            return 0

        def _is_cloud_routed(did: str, srcs: set[str]) -> bool:
            if not ("cloud_http" in srcs or "cloud_mqtt" in srcs):
                return False
            cands_fn = getattr(router, "candidates", None)
            if callable(cands_fn):
                with contextlib.suppress(Exception):
                    cands = cands_fn(did, "read")
                    if cands:
                        return sa.kind_str(cands[0].kind) in ("cloud_http", "cloud_mqtt")
            return not self._has_local_reach(local_transports, did)

        can_batch_cloud = callable(getattr(self.hub, "get_props", None))
        spec_for_fn = getattr(self.hub, "spec_for", None)
        active_keys_fn = getattr(self, "_active_refresh_keys", None)
        cloud_eligible_dids: list[str] = []
        non_batched_eligible: list[str] = []
        cloud_meter_dids: list[str] = []
        cloud_unpushed_dids: list[str] = []
        non_batched_meter_jobs: list[tuple[str, list[Any]]] = []
        all_cloud_keys: list[Any] = []

        if can_batch_cloud:
            from unihome.core.types import PropKey

            for did in eligible:
                srcs = eligible_srcs.get(did, set())
                spec = spec_for_fn(did) if callable(spec_for_fn) else None
                if spec is not None and (did in sleepy_poll_dids or _is_cloud_routed(did, srcs)):
                    rkeys = [PropKey(did, p.siid, p.piid) for p in spec.iter_props() if p.readable]
                    if callable(active_keys_fn):
                        filtered = active_keys_fn(did, rkeys)
                        if filtered is not None:
                            rkeys = filtered
                    if rkeys:
                        if did in sleepy_poll_dids:
                            sleepy_at[did] = now
                        cloud_eligible_dids.append(did)
                        all_cloud_keys.extend(rkeys)
                else:
                    if did in sleepy_poll_dids:
                        sleepy_at[did] = now
                    non_batched_eligible.append(did)

            for did, keys in meter_jobs:
                srcs = meter_srcs.get(did, set())
                if _is_cloud_routed(did, srcs):
                    meter_at[did] = now
                    cloud_meter_dids.append(did)
                    all_cloud_keys.extend(keys)
                else:
                    non_batched_meter_jobs.append((did, keys))

            for did, keys in unpushed_jobs:
                unpushed_at[did] = now
                cloud_unpushed_dids.append(did)
                all_cloud_keys.extend(keys)
        else:
            for did in eligible:
                if did in sleepy_poll_dids:
                    sleepy_at[did] = now
            non_batched_eligible = eligible
            non_batched_meter_jobs = meter_jobs

        sem = _base.rt.asyncio.Semaphore(4)

        def _back_off(did: str) -> None:
            prev = poll_backoff.get(did)
            fails = (prev[0] if prev is not None else 0) + 1
            base = max(15.0, float(poll_interval or 60))
            delay = min(1800.0, base * (2 ** min(fails - 1, 5)))
            poll_backoff[did] = (fails, _base.rt.time.monotonic() + delay)

        def _notify_read(did: str, pvs: Iterable[Any]) -> None:
            pairs = list(dict.fromkeys(
                (pv.key.siid, pv.key.piid)
                for pv in pvs
                if getattr(pv, "code", -1) == 0 and getattr(pv, "key", None) is not None
            ))
            if not pairs:
                return
            try:
                self._notify_props_batch(did, pairs)
            except Exception:
                _base.rt._LOG.debug("poll notify for %s failed", did)

        async def _run_poll_op(fn_call: Any, label: str, ok_ret: int, did: str) -> int:
            async with sem:
                try:
                    res = await fn_call()
                except Exception as e:
                    _base.rt._LOG.debug("%s of %s failed: %s", label, did, type(e).__name__)
                    _back_off(did)
                    return 0
                if res and not any(getattr(pv, "code", -1) == 0 for pv in res):
                    _back_off(did)
                    return 0
                poll_backoff.pop(did, None)
                _notify_read(did, res or ())
                return ok_ret

        async def _run_cloud_batch() -> int:
            dedup_keys = list(dict.fromkeys(all_cloud_keys))
            if not dedup_keys:
                return 0
            try:
                res = await self.hub.get_props(dedup_keys)
            except Exception as e:
                _base.rt._LOG.debug("batched cloud poll failed: %s", type(e).__name__)
                for did in cloud_eligible_dids:
                    _back_off(did)
                for did in cloud_meter_dids:
                    _back_off(did)
                for did in cloud_unpushed_dids:
                    _back_off(did)
                return 0
            by_did: dict[str, list[Any]] = {}
            for pv in res or ():
                k = getattr(pv, "key", None)
                if k is not None:
                    by_did.setdefault(k.did, []).append(pv)
            ok_count = 0
            eligible_set = set(cloud_eligible_dids)
            for did in cloud_eligible_dids:
                pvs = by_did.get(did, ())
                if pvs and not any(getattr(pv, "code", -1) == 0 for pv in pvs):
                    _back_off(did)
                    continue
                poll_backoff.pop(did, None)
                _notify_read(did, pvs)
                ok_count += 1
            for did in cloud_meter_dids:
                if did in eligible_set:
                    continue
                pvs = by_did.get(did, ())
                if pvs and not any(getattr(pv, "code", -1) == 0 for pv in pvs):
                    _back_off(did)
                    continue
                poll_backoff.pop(did, None)
                _notify_read(did, pvs)
            seen_dids = eligible_set | set(cloud_meter_dids)
            for did in cloud_unpushed_dids:
                if did in seen_dids:
                    continue
                seen_dids.add(did)
                pvs = by_did.get(did, ())
                if pvs and not any(getattr(pv, "code", -1) == 0 for pv in pvs):
                    _back_off(did)
                    continue
                poll_backoff.pop(did, None)
                _notify_read(did, pvs)
            return ok_count

        def _poll_one(did: str) -> Any:
            return _run_poll_op(lambda: self.hub.refresh(did), "poll", 1, did)

        def _meter_one(did: str, keys: list[Any]) -> Any:
            meter_at[did] = _base.rt.time.monotonic()
            return _run_poll_op(lambda: self.hub.get_props(keys), "meter read", 0, did)

        def _catchup_one(did: str, keys: list[Any]) -> Any:
            catchup_at[did] = _base.rt.time.monotonic()

            async def _do_catchup() -> Any:
                res = await self.hub.get_props(keys)
                if res and any(getattr(pv, "code", -1) == 0 for pv in res):
                    clear_rec = getattr(self.hub, "clear_recovery_needed", None)
                    if callable(clear_rec):
                        clear_rec(did)
                return res

            return _run_poll_op(_do_catchup, "catch-up read", 0, did)

        ops = [
            *(_poll_one(did) for did in non_batched_eligible),
            *(_meter_one(did, keys) for did, keys in non_batched_meter_jobs),
            *(_catchup_one(did, keys) for did, keys in catchup_jobs),
        ]
        if all_cloud_keys:
            ops.append(_run_cloud_batch())
        if vrf_targets:
            ops.append(self._run_vrf_targets(vrf_targets))
        if not ops:
            return 0
        results = await _base.rt.asyncio.gather(*ops)
        return sum(results)
    def _meter_stale(self, key: Any, now: float, max_age: float) -> bool:
        """True when ``key`` has no cached value newer than ``max_age`` seconds."""
        cached = getattr(getattr(self, "hub", None), "cached", None)
        cur = cached(key) if callable(cached) else None
        ts = getattr(cur, "ts", None)
        return not isinstance(ts, (int, float)) or (now - float(ts)) >= max_age
    def _meter_keys(self, did: str) -> list[Any]:
        """Readable cumulative-energy props (MIoT ``power-consumption``) of ``did``."""
        spec_for = getattr(getattr(self, "hub", None), "spec_for", None)
        spec = spec_for(did) if callable(spec_for) else None
        if spec is None:
            return []
        from unihome.core.types import PropKey

        return [
            PropKey(did, p.siid, p.piid)
            for p in spec.iter_props()
            if p.readable and getattr(p.urn, "name", "") == "power-consumption"
        ]
    @staticmethod
    def _has_local_reach(local_transports: list[Any], did: str) -> bool:
        for t in local_transports:
            can_reach = getattr(t, "can_reach", None)
            if callable(can_reach):
                try:
                    if can_reach(did):
                        return True
                except Exception:
                    continue
            h = getattr(t, "health", None)
            if h is not None and getattr(h, "connected", True) is False:
                continue
            is_sb = getattr(t, "is_standby_for", None)
            if callable(is_sb):
                with contextlib.suppress(Exception):
                    if is_sb(did):
                        continue
            has_p = getattr(t, "has_push", None)
            if callable(has_p):
                with contextlib.suppress(Exception):
                    if has_p(did):
                        return True
        return False
    @staticmethod
    def _pushed_recently(fresh: Any, did: str) -> bool:
        try:
            return bool(fresh(did))
        except Exception:
            return False
