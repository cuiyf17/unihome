# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'pool' == '__init__' else _il.import_module('.pool', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EspHomeProxyPoolSplitMixin1:
    __slots__ = ()

    def set_adapter(self, adapter: BleAdapter) -> None:
        """Re-bind this pool to *adapter*, cleanly unsubscribing old adapter listeners first."""
        if self.adapter is adapter:
            if self._mesh_unsub is None:
                self._mesh_unsub = self.adapter.add_mesh_listener(self._on_decoded_mesh_message)
            if self._running and self._adv_unsub is None:
                self._adv_unsub = self.adapter.add_adv_listener(self._on_adapter_adv, relevant_only=True)
            return
        if self._adv_unsub is not None:
            with contextlib.suppress(Exception):
                self._adv_unsub()
            self._adv_unsub = None
        if self._mesh_unsub is not None:
            with contextlib.suppress(Exception):
                self._mesh_unsub()
            self._mesh_unsub = None
        self.adapter = adapter
        self._tracked_addr_cache_key = None
        self._mesh_unsub = self.adapter.add_mesh_listener(self._on_decoded_mesh_message)
        if self._running:
            self._adv_unsub = self.adapter.add_adv_listener(self._on_adapter_adv, relevant_only=True)
    def _refresh_tracked_cache(self) -> tuple[frozenset[int], frozenset[str]]:
        keys_obj = getattr(self.adapter, "keys", None)
        by_mac = getattr(keys_obj, "_by_mac", None)
        devs_obj = getattr(self.adapter, "_devs", None)
        st_devs = self.state.devices
        st_rev = getattr(self.state, "_rev", len(st_devs))
        cache_key = (
            id(by_mac) if isinstance(by_mac, Mapping) else 0,
            len(by_mac) if isinstance(by_mac, Mapping) else 0,
            len(devs_obj) if isinstance(devs_obj, Mapping) else 0,
            st_rev,
        )
        if cache_key == self._tracked_addr_cache_key:
            return self._tracked_addr_cache_val, self._tracked_mac_cache_val
        addrs: set[int] = set()
        macs: set[str] = set()
        if isinstance(by_mac, Mapping):
            for mac in by_mac:
                if mac:
                    macs.add(str(mac).strip().upper())
                    with contextlib.suppress(ValueError):
                        addrs.add(_mac_to_int(mac))
        if isinstance(devs_obj, Mapping):
            for mac in devs_obj:
                if mac:
                    macs.add(str(mac).strip().upper())
                    with contextlib.suppress(ValueError):
                        addrs.add(_mac_to_int(mac))
        for dev in st_devs.values():
            if dev.mac:
                macs.add(dev.mac.strip().upper())
                with contextlib.suppress(ValueError):
                    addrs.add(_mac_to_int(dev.mac))
        frozen_addrs = frozenset(addrs)
        frozen_macs = frozenset(macs)
        self._tracked_addr_cache_key = cache_key
        self._tracked_addr_cache_val = frozen_addrs
        self._tracked_mac_cache_val = frozen_macs
        return frozen_addrs, frozen_macs
    def _tracked_addr_ints(self) -> frozenset[int]:
        return self._refresh_tracked_cache()[0]
    def _tracked_macs(self) -> frozenset[str]:
        return self._refresh_tracked_cache()[1]
    def is_excluded_source(self, source_node: str | None) -> bool:
        """Return True for non-ESPHome proxy sources (e.g. local radio or SSH router taps)."""
        s = str(source_node or "").strip()
        sl = s.lower()
        return (
            not s
            or sl == "local"
            or sl == "core bluetooth"
            or s.startswith("router_ble:")
            or s in self._excluded_sources
        )
    def set_excluded_sources(self, sources: Iterable[str] | None) -> None:
        """Exclude non-ESPHome BLE source IDs (e.g. router SSH proxies) and purge stale caches."""
        ex = {str(x).strip() for x in (sources or ()) if str(x).strip()}
        self._excluded_sources = ex
        if not ex:
            return
        for ck in [k for k in self._candidates if k[0] in ex]:
            self._candidates.pop(ck, None)
        for nk in [k for k in self._nearby_proxies if k[0] in ex]:
            self._nearby_proxies.pop(nk, None)
        for bk in [k for k in self._cand_backoff if k[0] in ex]:
            self._cand_backoff.pop(bk, None)
        for k in list(ex):
            self._health.pop(k, None)
            self._health_seeds.pop(k, None)
        for pmap in self._device_proxy_rssi.values():
            for k in ex:
                pmap.pop(k, None)
    def _refresh_proxy_aliases(self) -> None:
        """Build alias map (BT MAC, WiFi MAC, name, unambiguous +2 offset) -> proxy_key."""
        auth: dict[str, set[str]] = {}
        fallback: dict[str, set[str]] = {}
        all_keys: list[str] = list(dict.fromkeys([*self._configs.keys(), *self._clients.keys()]))
        for pk in all_keys:
            a_set = auth.setdefault(pk, set())
            f_set = fallback.setdefault(pk, set())
            pk_norm = _norm_proxy_alias(pk)
            if pk_norm:
                a_set.add(pk_norm)
            cfg = self._configs.get(pk)
            if cfg is not None:
                if cfg.name:
                    nn = _norm_proxy_alias(cfg.name)
                    if nn:
                        a_set.add(nn)
                if cfg.mac:
                    nm = _norm_proxy_alias(cfg.mac)
                    if ":" in nm:
                        a_set.add(nm)
                        off = _mac_plus_offset(nm, 2)
                        if off:
                            f_set.add(off)
            cl = self._clients.get(pk)
            if cl is None:
                continue
            dinfo = getattr(cl, "device_info_obj", None)
            if dinfo is not None:
                bt_m = _norm_proxy_alias(getattr(dinfo, "bluetooth_mac_address", ""))
                if ":" in bt_m:
                    a_set.add(bt_m)
                wf_m = _norm_proxy_alias(getattr(dinfo, "mac_address", ""))
                if ":" in wf_m:
                    a_set.add(wf_m)
                    off = _mac_plus_offset(wf_m, 2)
                    if off:
                        f_set.add(off)
                dn = _norm_proxy_alias(getattr(dinfo, "name", ""))
                if dn:
                    a_set.add(dn)
            for attr in ("bluetooth_mac_address",):
                bv = _norm_proxy_alias(getattr(cl, attr, ""))
                if ":" in bv:
                    a_set.add(bv)
            for attr in ("mac_address", "mac"):
                wv = _norm_proxy_alias(getattr(cl, attr, ""))
                if ":" in wv:
                    a_set.add(wv)
                    off = _mac_plus_offset(wv, 2)
                    if off:
                        f_set.add(off)
            cl_name = _norm_proxy_alias(getattr(cl, "name", ""))
            if cl_name:
                a_set.add(cl_name)
            inner_cl = getattr(cl, "_client", None)
            inner_name = _norm_proxy_alias(getattr(inner_cl, "name", "")) if inner_cl is not None else ""
            if inner_name:
                a_set.add(inner_name)
            mgr = getattr(cl, "_mgr", None)
            if mgr is not None:
                dinfo_fn = getattr(mgr, "device_info", None)
                md = dinfo_fn(getattr(cl, "name", pk)) if callable(dinfo_fn) else None
                if isinstance(md, Mapping):
                    bt_m = _norm_proxy_alias(md.get("bluetooth_mac_address", ""))
                    if ":" in bt_m:
                        a_set.add(bt_m)
                    wf_m = _norm_proxy_alias(md.get("mac_address", ""))
                    if ":" in wf_m:
                        a_set.add(wf_m)
                        off = _mac_plus_offset(wf_m, 2)
                        if off:
                            f_set.add(off)
                    dn = _norm_proxy_alias(md.get("name", ""))
                    if dn:
                        a_set.add(dn)
                spec_fn = getattr(mgr, "get_spec", None)
                spec = spec_fn(getattr(cl, "name", pk)) if callable(spec_fn) else None
                if spec is not None:
                    sm = _norm_proxy_alias(getattr(spec, "mac", ""))
                    if ":" in sm:
                        a_set.add(sm)
                        off = _mac_plus_offset(sm, 2)
                        if off:
                            f_set.add(off)
                    sn = _norm_proxy_alias(getattr(spec, "name", ""))
                    if sn:
                        a_set.add(sn)

        auth_counts: dict[str, int] = {}
        for aset in auth.values():
            for a in aset:
                auth_counts[a] = auth_counts.get(a, 0) + 1
        fb_counts: dict[str, int] = {}
        for fset in fallback.values():
            for a in fset:
                fb_counts[a] = fb_counts.get(a, 0) + 1

        aliases: dict[str, str] = {}
        for pk, aset in auth.items():
            for a in aset:
                if auth_counts.get(a, 0) == 1:
                    aliases[a] = pk
        for pk, fset in fallback.items():
            for a in fset:
                if a not in aliases and fb_counts.get(a, 0) == 1:
                    aliases[a] = pk
        self._proxy_aliases = aliases
    def _resolve_proxy_key(self, raw_source: str) -> str:
        src = str(raw_source or "").strip()
        if not src:
            return ""
        clients = getattr(self, "_clients", None)
        configs = getattr(self, "_configs", None)
        if (clients is not None and src in clients) or (configs is not None and src in configs):
            return src
        aliases = getattr(self, "_proxy_aliases", None)
        return aliases.get(_norm_proxy_alias(src), src) if aliases else src
    def _remap_cached_proxy_sources(self) -> None:
        """Migrate cached nearby/candidate/RSSI/affinity entries learned under a proxy alias."""
        for nk, entry in list(self._nearby_proxies.items()):
            old_pk, mac = nk
            new_pk = self._resolve_proxy_key(old_pk)
            if new_pk == old_pk:
                continue
            self._nearby_proxies.pop(nk, None)
            entry.proxy_key = new_pk
            dst_k = (new_pk, mac)
            prev = self._nearby_proxies.get(dst_k)
            if prev is None or entry.last_seen >= prev.last_seen:
                self._nearby_proxies[dst_k] = entry

        for ck, cand in list(self._candidates.items()):
            old_pk, mac = ck
            new_pk = self._resolve_proxy_key(old_pk)
            if new_pk == old_pk:
                continue
            self._candidates.pop(ck, None)
            cand.proxy_key = new_pk
            dst_k = (new_pk, mac)
            prev_c = self._candidates.get(dst_k)
            if prev_c is None or cand.last_seen >= prev_c.last_seen:
                self._candidates[dst_k] = cand

        for bk, bo_val in list(self._cand_backoff.items()):
            old_pk, mac = bk
            new_pk = self._resolve_proxy_key(old_pk)
            if new_pk == old_pk:
                continue
            self._cand_backoff.pop(bk, None)
            dst_k = (new_pk, mac)
            prev_b = self._cand_backoff.get(dst_k)
            if prev_b is None or bo_val[1] > prev_b[1]:
                self._cand_backoff[dst_k] = bo_val

        for pmap in self._device_proxy_rssi.values():
            for old_pk in [k for k in pmap if self._resolve_proxy_key(k) != k]:
                new_pk = self._resolve_proxy_key(old_pk)
                sample = pmap.pop(old_pk)
                prev_s = pmap.get(new_pk)
                if prev_s is None or sample.last_seen >= prev_s.last_seen:
                    pmap[new_pk] = sample

        for aff in self._device_affinity.values():
            if aff.owner_proxy:
                aff.owner_proxy = self._resolve_proxy_key(aff.owner_proxy)
            if aff.backup_proxy:
                aff.backup_proxy = self._resolve_proxy_key(aff.backup_proxy)
    def _on_adapter_adv(self, adv: Advertisement) -> None:
        if self._in_adapter_forward or not adv.mesh_proxy:
            return
        raw_src = str(adv.source_node or "").strip()
        if self.is_excluded_source(raw_src):
            return
        pkey = self._resolve_proxy_key(raw_src) if raw_src else ""
        if pkey and self.is_excluded_source(pkey):
            return
        if pkey in self._shared_nodes and any(
            getattr(mgr, "_ble_adv_callback", None) == self.adapter.ingest_advertisement
            for mgr in self._attached_managers
        ):
            return
        self.ingest_advertisement(
            adv,
            proxy_key=pkey,
            forward_to_adapter=False,
        )
    def _on_decoded_mesh_message(self, msg: meshmod.MeshMessage, _source_node: str) -> None:
        self.correlator.resolve(msg)
    @property
    def active_session(self) -> ActiveGattSession | None:
        return self._session
    def _reconcile_sessions(self) -> None:
        """Keep ``_session`` and ``_sessions`` synchronized when ``_session`` is mutated externally."""
        if self._session is None and self._primary_key:
            self._sessions.pop(self._primary_key, None)
            self._primary_key = ""
            if self._sessions:
                self._promote_primary_session()
        elif self._session is not None:
            self._sessions.setdefault(self._session.proxy_key, self._session)
            if not self._primary_key:
                self._primary_key = self._session.proxy_key
    @property
    def active_sessions(self) -> list[ActiveGattSession]:
        """Return all active GATT Proxy sessions (primary first, deduplicated by proxy key)."""
        self._reconcile_sessions()
        if self._session is None:
            return list(self._sessions.values())
        pri_pk = self._session.proxy_key
        out: list[ActiveGattSession] = [self._session]
        for pk, sess in self._sessions.items():
            if pk != pri_pk:
                out.append(sess)
        return out
    @property
    def has_active_gatt(self) -> bool:
        for sess in self.active_sessions:
            cl = self._clients.get(sess.proxy_key)
            if cl is None or getattr(cl, "connected", False):
                return True
        return False
    @property
    def cluster_epoch(self) -> int:
        """Monotonic election epoch incremented whenever Primary changes."""
        return self._cluster_epoch
    def cluster_snapshot(self, now: float | None = None) -> dict[str, Any]:
        """Return current cluster election state for diagnostics & UI."""
        t = time.monotonic() if now is None else now
        return {
            "primary": self._cluster_primary,
            "secondary": self._cluster_secondary,
            "epoch": self._cluster_epoch,
            "reason": self._cluster_reason,
            "held_s": round(max(0.0, t - self._cluster_elected_at), 1) if self._cluster_primary else 0.0,
            "roles": dict(self._cluster_roles),
            "scores": dict(self._cluster_scores),
        }
    def elect_cluster_roles(self, now: float | None = None) -> tuple[str, str]:
        """Elect deterministic ``(primary, secondary)`` cluster roles with hysteresis & zone diversity."""
        t = time.monotonic() if now is None else now
        all_keys: list[str] = list(self._configs.keys())
        seen_keys = set(all_keys)
        for ck in self._clients:
            if ck not in seen_keys:
                all_keys.append(ck)
                seen_keys.add(ck)

        if not all_keys:
            self._cluster_primary = ""
            self._cluster_secondary = ""
            self._cluster_roles.clear()
            self._cluster_scores.clear()
            self._cluster_reason = "no_proxies"
            return ("", "")

        fp = tuple(
            (
                k,
                bool((cl := self._clients.get(k)) is not None and getattr(cl, "connected", False)),
                self._breakers[k].state if k in self._breakers else None,
                bool(getattr(cl, "supports_adv_tx", False)) if cl is not None else False,
                int(getattr(cl, "connections_free", 0) or 0) if cl is not None else 0,
                bool(getattr(cl, "subscription_conflict", False)) if cl is not None else False,
                k in self._sessions or (self._session is not None and self._session.proxy_key == k),
            )
            for k in all_keys
        )
        if (
            now is None
            and self._cluster_primary
            and self._cluster_cache_fp == fp
            and (t - self._cluster_cache_ts) < 1.0
        ):
            return (self._cluster_primary, self._cluster_secondary)

        rssi_cutoff = t - _AFFINITY_STALE_S
        covered_devices: dict[str, int] = {}
        dev_rssi_by_proxy: dict[str, dict[str, float]] = {}
        for dev_key, pmap in self._device_proxy_rssi.items():
            for pkey, sample in pmap.items():
                if sample.last_seen >= rssi_cutoff:
                    covered_devices[pkey] = covered_devices.get(pkey, 0) + 1
                    dev_rssi_by_proxy.setdefault(pkey, {})[dev_key] = float(sample.ema_rssi)

        scores: dict[str, float] = {}
        eligible: list[str] = []
        roles: dict[str, str] = {}
        for k in all_keys:
            cl = self._clients.get(k)
            br = self._breakers.get(k)
            is_open = br is not None and br.state is BreakerState.OPEN
            has_conflict = bool(getattr(cl, "subscription_conflict", False)) if cl is not None else False
            free_slots = max(0, int(getattr(cl, "connections_free", 0) or 0)) if cl is not None else 0
            can_tx = (
                free_slots > 0
                or (bool(getattr(cl, "supports_adv_tx", False)) if cl is not None else False)
                or k in self._sessions
                or (self._session is not None and self._session.proxy_key == k)
            )
            if cl is None or not getattr(cl, "connected", False) or is_open or (has_conflict and not can_tx):
                roles[k] = "standby"
                continue
            h = self._health.get(k)
            seed = self._health_seeds.get(k, {})
            if h is not None:
                sr = h.success_rate
            elif isinstance(seed.get("success_rate"), (int, float)):
                sr = float(seed["success_rate"])
            else:
                sr = 0.75
            sr_score = (sr - 0.5) * 24.0
            rtt = self._effective_rtt(k, cl)
            rtt_score = max(-15.0, 12.0 - min(float(rtt), 250.0) * 0.08) if isinstance(rtt, (int, float)) else 0.0
            ack_ms = h.ema_ack_ms if h is not None else None
            ack_score = max(-10.0, 8.0 - min(float(ack_ms), 2000.0) * 0.008) if isinstance(ack_ms, (int, float)) else 0.0
            adv_bonus = 15.0 if getattr(cl, "supports_adv_tx", False) else 0.0
            slot_bonus = min(4, free_slots) * 3.0
            cov_bonus = min(10.0, covered_devices.get(k, 0) * 1.2)
            br_penalty = -10.0 if (br is not None and br.state is BreakerState.HALF_OPEN) else 0.0
            conflict_penalty = -12.0 if has_conflict else 0.0
            total = (
                50.0 + sr_score + rtt_score + ack_score + adv_bonus + slot_bonus + cov_bonus + br_penalty + conflict_penalty
            )
            scores[k] = round(total, 1)
            eligible.append(k)

        self._cluster_scores = scores
        if not eligible:
            self._cluster_primary = ""
            self._cluster_secondary = ""
            self._cluster_roles = roles
            self._cluster_reason = "no_eligible"
            return ("", "")

        eligible.sort(key=lambda pk: (scores[pk], pk), reverse=True)
        top_pk = eligible[0]
        top_score = scores[top_pk]
        prev_pri = self._cluster_primary
        prev_sec = self._cluster_secondary

        new_pri = top_pk
        reason = "initial"
        if prev_pri and prev_pri in scores:
            cur_score = scores[prev_pri]
            held_s = t - self._cluster_elected_at
            if prev_pri == top_pk or held_s < _ELECTION_MIN_HOLD_S or top_score < (cur_score + _ELECTION_HYSTERESIS):
                new_pri = prev_pri
                reason = self._cluster_reason or "steady"
            else:
                reason = "better_score_preempt"
        elif prev_pri:
            best_cand = top_pk
            if prev_sec and prev_sec in scores and scores[prev_sec] >= (top_score - 2.0):
                best_cand = prev_sec
            new_pri = best_cand
            reason = "failover"

        if new_pri != prev_pri:
            self._cluster_epoch += 1
            self._cluster_elected_at = t
            self._cluster_reason = reason
            _LOG.info(
                "Cluster Primary elected: %s (epoch=%d, reason=%s, score=%.1f)",
                new_pri,
                self._cluster_epoch,
                reason,
                scores.get(new_pri, 0.0),
            )
        elif not self._cluster_reason:
            self._cluster_reason = reason

        pri_cfg = self._configs.get(new_pri)
        pri_room = pri_cfg.room.strip().casefold() if (pri_cfg is not None and pri_cfg.room) else str(getattr(self._clients.get(new_pri), "room", "") or "").strip().casefold()
        pri_devs = dev_rssi_by_proxy.get(new_pri, {})

        new_sec = ""
        best_sec_score = -1e9
        for k in eligible:
            if k == new_pri:
                continue
            k_cfg = self._configs.get(k)
            k_room = k_cfg.room.strip().casefold() if (k_cfg is not None and k_cfg.room) else str(getattr(self._clients.get(k), "room", "") or "").strip().casefold()
            room_bonus = 10.0 if (k_room and pri_room and k_room != pri_room) else 0.0
            disjoint = 0
            for dkey in dev_rssi_by_proxy.get(k, {}):
                if dkey not in pri_devs or pri_devs[dkey] < -75.0:
                    disjoint += 1
            zone_score = scores[k] + room_bonus + min(8.0, disjoint * 2.0)
            if zone_score > best_sec_score:
                best_sec_score = zone_score
                new_sec = k

        for k in eligible:
            if k == new_pri:
                roles[k] = "primary"
            elif k == new_sec:
                roles[k] = "secondary"
            else:
                roles[k] = "follower"

        self._cluster_primary = new_pri
        self._cluster_secondary = new_sec
        self._cluster_roles = roles
        self._cluster_cache_ts = t
        self._cluster_cache_fp = fp
        return (new_pri, new_sec)
    def _promote_primary_session(self) -> ActiveGattSession | None:
        """Promote the healthiest connected secondary session when ``_session`` is absent."""
        best: tuple[int, float, ActiveGattSession] | None = None
        for pk, s in list(self._sessions.items()):
            cl = self._clients.get(pk)
            if cl is not None and not getattr(cl, "connected", False):
                self._sessions.pop(pk, None)
                continue
            br = self._breakers.get(pk)
            br_tier = 1 if (br is None or br.healthy) else 0
            eff_rssi = s.ema_rssi if s.ema_rssi is not None else float(s.rssi)
            cand = (br_tier, eff_rssi, s)
            if best is None or cand[:2] > best[:2]:
                best = cand
        self._session = best[2] if best is not None else None
        self._primary_key = self._session.proxy_key if self._session is not None else ""
        return self._session
    def _next_proxy_gen(self, proxy_key: str) -> int:
        self._proxy_gen_seq += 1
        gen = self._proxy_gen_seq
        self._proxy_gens[proxy_key] = gen
        return gen
    def _clear_session(
        self,
        *,
        proxy_key: str | None = None,
        notify: bool = True,
        promote: bool = True,
        expected_gen: int | None = None,
        require_gen_match: bool = False,
    ) -> ActiveGattSession | None:
        self._reconcile_sessions()
        if proxy_key is None:
            popped = self._session
            if popped is None and self._sessions:
                popped = next(iter(self._sessions.values()))
            self._sessions.clear()
            self._session = None
            self._primary_key = ""
            if notify and popped is not None:
                self._notify_gatt_disconnected()
            else:
                self._gatt_wake.set()
            return popped

        cur_sess = self._sessions.get(proxy_key)
        if cur_sess is None and self._session is not None and self._session.proxy_key == proxy_key:
            cur_sess = self._session
        if expected_gen is not None:
            if require_gen_match:
                if cur_sess is None or expected_gen == 0 or cur_sess.generation != expected_gen:
                    return None
            else:
                active_gen = self._proxy_gens.get(proxy_key)
                if active_gen is not None and active_gen != expected_gen:
                    return None
                if cur_sess is not None and cur_sess.generation not in (0, expected_gen):
                    return None

        popped = self._sessions.pop(proxy_key, None)
        if self._session is not None and self._session.proxy_key == proxy_key:
            popped = popped or self._session
            self._session = None
        if self._primary_key == proxy_key:
            self._primary_key = ""
        if popped is None:
            return None
        promoted = (self._promote_primary_session() if promote else None) if self._session is None else self._session
        self._gatt_wake.set()
        if notify and promoted is None:
            self._notify_gatt_disconnected()
        return popped
    def external_gatt_active(self) -> bool:
        """Return True when an external GATT owner (e.g. HA Bleak) is active."""
        return bool(self._external_gatt_active()) if self._external_gatt_active is not None else False
    @property
    def subscription_conflicts(self) -> list[str]:
        """Return proxy keys reporting a BLE advertisement single-subscriber conflict."""
        return [k for k, cl in self._clients.items() if bool(getattr(cl, "subscription_conflict", False))]
    def _proxy_tx_lock(self, proxy_key: str) -> asyncio.Lock:
        lock = self._proxy_tx_locks.get(proxy_key)
        if lock is None:
            if len(self._proxy_tx_locks) >= _MAX_PROXY_TRACKERS:
                evict = next(
                    (
                        k
                        for k, lk in self._proxy_tx_locks.items()
                        if k not in self._clients and k not in self._configs and not lk.locked()
                    ),
                    None,
                )
                if evict is None:
                    evict = next((k for k, lk in self._proxy_tx_locks.items() if not lk.locked()), None)
                if evict is not None:
                    self._proxy_tx_locks.pop(evict, None)
            lock = asyncio.Lock()
            self._proxy_tx_locks[proxy_key] = lock
        return lock
    def _evict_tracker(self, mapping: dict[str, Any]) -> None:
        evict = next((k for k in mapping if k not in self._clients and k not in self._configs), None)
        if evict is None:
            evict = next(iter(mapping))
        mapping.pop(evict, None)
