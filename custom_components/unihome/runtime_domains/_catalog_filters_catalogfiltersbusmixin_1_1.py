# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get("__load_split_active__"):
    from . import catalog_filters as _pm
    globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith("__")})


class _CatalogFiltersBusMixinSplitMixin1:
    __slots__ = ()

    @property
    def language(self) -> str:
        """Language for entity names: HA's own language (Settings > System > General)."""
        lang = getattr(getattr(self.hass, "config", None), "language", None)
        return str(lang or "en")
    async def localize(self, did: str, descs: list[Any]) -> list[Any]:
        """Entity names in the user's language; English (the spec text) when a key is missing."""
        lang = self.language
        if not descs or lang.lower().startswith("en"):
            return descs
        loader = getattr(self.hub, "specs", None)
        spec = self.hub.spec_for(did)
        if spec is not None and hasattr(loader, "translations"):
            try:
                tr = await loader.translations(spec.type, lang)
            except Exception as e:
                _base.rt._LOG.debug("no translations for %s: %s", did, type(e).__name__)
                tr = {}
            from unihome.core.spec_i18n import localize

            descs = localize(spec, descs, tr or {}, lang=lang)
        if lang.lower().startswith("zh"):
            out: list[Any] = []
            for d in descs:
                if d.name in _base.rt._ZH_EXTRA:
                    nd = copy.copy(d)
                    nd.name = _base.rt._ZH_EXTRA[d.name]
                    out.append(nd)
                else:
                    out.append(d)
            return out
        return descs
    def has_gateway_root(self, did: str) -> bool:
        """True when a rooted ``gateway_root`` transport manages ``did``."""
        return self._find_gateway_root(did) is not None
    def _find_gateway_root(self, did: str) -> Any:
        for _name, t in self._router_transports():
            if sa.kind_str(getattr(t, "kind", "")) != "gateway_root":
                continue
            cfg = getattr(t, "config", None)
            bridge = getattr(t, "bridge", None)
            if getattr(cfg, "gateway_did", None) == did:
                return t
            devs = getattr(bridge, "devices", None) or {}
            if did in devs:
                dev = devs[did]
                m = str(getattr(dev, "model", "") or "").lower()
                if m.startswith("lumi.gateway.") or not getattr(dev, "parent_did", None):
                    return t
        return None
    def gateway_mqtt_state(self, did: str) -> tuple[bool | None, dict[str, Any]]:
        """Return ``(connected, attrs)`` for the rooted gateway MQTT bridge of ``did``."""
        t = self._find_gateway_root(did)
        if t is None:
            return None, {}
        cfg = getattr(t, "config", None)
        bridge = getattr(t, "bridge", None)
        health = getattr(t, "health", None)
        connected = bool(getattr(bridge, "connected", False))
        attrs: dict[str, Any] = {
            "host": getattr(cfg, "host", None),
            "port": getattr(cfg, "port", None),
            "state": getattr(health, "state", "connected" if connected else "idle"),
            "devices": len(getattr(bridge, "devices", None) or {}),
            "reconnects": getattr(bridge, "reconnects", 0),
        }
        return connected, {k: v for k, v in attrs.items() if v is not None}
    def register_cloud_stat(self, did: str, stat_key: str, stat_type: str, ratio: float) -> None:
        specs = getattr(self, "_cloud_stat_specs", None)
        if specs is None:
            specs = self._cloud_stat_specs = {}
        first = did not in specs
        specs[did] = (stat_key, stat_type, float(ratio))
        if first and not getattr(self, "_stopped", False) and getattr(self, "hass", None) is not None:
            loop = getattr(self.hass, "loop", None)
            if loop is not None:
                handle = getattr(self, "_cloud_stat_handle", None)
                next_at = float(getattr(self, "_cloud_stat_next_at", 0.0) or 0.0)
                now_mono = _base.rt.time.monotonic()
                if handle is None or (next_at - now_mono) > 5.0:
                    if handle is not None:
                        handle.cancel()
                    self._cloud_stat_next_at = now_mono + 2.0
                    self._cloud_stat_handle = loop.call_later(2.0, self._schedule_cloud_stats)
    def _schedule_cloud_stats(self) -> None:
        self._cloud_stat_handle = None
        self._cloud_stat_next_at = 0.0
        if getattr(self, "_stopped", False):
            return
        specs = getattr(self, "_cloud_stat_specs", None) or {}
        if not specs:
            return
        self._spawn(self.async_refresh_cloud_stats())
        loop = getattr(self.hass, "loop", None)
        if loop is not None:
            self._cloud_stat_next_at = _base.rt.time.monotonic() + 900.0
            self._cloud_stat_handle = loop.call_later(900.0, self._schedule_cloud_stats)
    def _cloud_http_api(self) -> Any:
        for _name, t in self._router_transports():
            if sa.kind_str(getattr(t, "kind", "")) == "cloud_http":
                api = getattr(t, "api", None)
                if api is not None and callable(getattr(api, "get_statistics", None)):
                    return api
        return None
    def cloud_stat_value(self, did: str, attr: str) -> float | None:
        stats = (getattr(self, "_cloud_stats", None) or {}).get(did)
        if not stats:
            return None
        val = stats.get(attr)
        return float(val) if isinstance(val, (int, float)) and not isinstance(val, bool) else None
    async def async_refresh_cloud_stats(self, dids: Iterable[str] | None = None) -> int:
        """Poll Mi Cloud ``/v2/user/statistics`` for models exposing today/month energy stats."""
        api = self._cloud_http_api()
        specs = dict(getattr(self, "_cloud_stat_specs", None) or {})
        if api is None or not specs:
            return 0
        import datetime as _dt
        import json as _json

        now_dt = _dt.datetime.now().astimezone()
        month_start = now_dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        today_ymd = now_dt.date()
        t_start = int(month_start.timestamp())
        t_end = int(now_dt.timestamp())

        def _parse_val(raw: Any) -> float | None:
            v = raw
            if isinstance(v, str):
                s = v.strip()
                if s.startswith("["):
                    try:
                        v = _json.loads(s)
                    except ValueError:
                        v = s
            if isinstance(v, (list, tuple)) and v:
                v = v[0]
            try:
                num = float(v)
                return num if math.isfinite(num) else None
            except (TypeError, ValueError):
                return None

        stats_store = getattr(self, "_cloud_stats", None)
        if stats_store is None:
            stats_store = self._cloud_stats = {}
        stat_dates = getattr(self, "_cloud_stat_dates", None)
        if stat_dates is None:
            stat_dates = self._cloud_stat_dates = {}
        cur_ymd = (today_ymd.year, today_ymd.month, today_ymd.day)
        updated = 0
        for did in list(dids or specs):
            spec_tup = specs.get(did)
            if spec_tup is None:
                continue
            stat_key, stat_type, ratio = spec_tup
            rows: list[dict[str, Any]] = []
            got_ok = False
            for dtype in (stat_type, "stat_day" if stat_type != "stat_day" else "stat_day_v3"):
                try:
                    res = await api.get_statistics(did, stat_key, data_type=dtype, time_start=t_start, time_end=t_end, limit=31)
                    got_ok = True
                    rows = list(res) if res else []
                except Exception as err:
                    _base.rt._LOG.debug("cloud statistics fetch failed for %s (%s): %s", did, dtype, err)
                    rows = []
                if rows:
                    break
            if not got_ok:
                prev_ymd = stat_dates.get(did)
                cur = stats_store.get(did)
                if cur is not None and prev_ymd is not None and prev_ymd != cur_ymd:
                    changed = False
                    if cur.get("power_cost_today", 0.0) != 0.0:
                        cur["power_cost_today"] = 0.0
                        changed = True
                    if prev_ymd[:2] != cur_ymd[:2] and cur.get("power_cost_month", 0.0) != 0.0:
                        cur["power_cost_month"] = 0.0
                        changed = True
                    stat_dates[did] = cur_ymd
                    if changed:
                        self._notify(did, "cloud_stat", None)
                continue
            if not rows:
                cur = stats_store.setdefault(did, {})
                cur["power_cost_month"] = 0.0
                cur["power_cost_today"] = 0.0
                stat_dates[did] = cur_ymd
                updated += 1
                self._notify(did, "cloud_stat", None)
                continue
            today_val = 0.0
            month_sum = 0.0
            seen_today = False
            for row in rows:
                val = _parse_val(row.get("value"))
                ts = row.get("time")
                if val is None:
                    continue
                ts_num: float | None = None
                if isinstance(ts, (int, float)) and not isinstance(ts, bool):
                    ts_num = float(ts)
                elif isinstance(ts, str):
                    with contextlib.suppress(ValueError):
                        ts_num = float(ts.strip())
                if ts_num is not None and math.isfinite(ts_num):
                    dt_row = _dt.datetime.fromtimestamp(ts_num, tz=now_dt.tzinfo).date()
                    if dt_row.year == today_ymd.year and dt_row.month == today_ymd.month:
                        month_sum += val * ratio
                    if dt_row == today_ymd:
                        today_val = val * ratio
                        seen_today = True
                else:
                    month_sum += val * ratio
            cur = stats_store.setdefault(did, {})
            cur["power_cost_month"] = round(month_sum, 3)
            cur["power_cost_today"] = round(today_val, 3) if seen_today else 0.0
            stat_dates[did] = cur_ymd
            updated += 1
            self._notify(did, "cloud_stat", None)
        return updated
    # ---- Display options
    # Binary sensor text/bool mode, cover dead zone and reverse, set per entity and applied live.

    def display(self, unique_id: str, platform: str) -> dict[str, Any]:
        raw = (self.entry.options or {}).get("display")
        body = raw.get(unique_id) if isinstance(raw, Mapping) else None
        if not isinstance(body, Mapping) or not body:
            body = None
        return disp.effective(platform, body)
    def display_row(self, did: str, desc: Any) -> dict[str, Any] | None:
        platform = sa.kind_str(desc.platform)
        if platform not in disp.DEFAULTS and platform not in disp.OPTIONAL_DEFAULTS:
            return None
        opts = desc.options
        is_btext = bool(opts.get("binary_text")) if opts else False
        key = desc.key.removesuffix(disp.TEXT_SUFFIX) if is_btext else desc.key
        if is_btext and any(d.key == key for d in self.manager.descs.get(did, ())):
            return None                       # "both": the binary row carries the options
        if "display" not in self.__dict__:
            raw = (self.entry.options or {}).get("display")
            base = disp.DEFAULTS.get(platform) or disp.OPTIONAL_DEFAULTS[platform]
            if not isinstance(raw, Mapping) or not raw:
                return dict(base)
            body = raw.get(f"{did}_{key}")
            if not isinstance(body, Mapping) or not body:
                return dict(base)
            return disp.effective(platform, body)
        return self.display(f"{did}_{key}", platform)
    def apply_display(self, did: str, descs: list[Any]) -> list[Any]:
        """Add binary-text twins and apply per-switch ``expose_as_light`` / ``invert`` display options."""
        if "display" not in self.__dict__:
            raw = (self.entry.options or {}).get("display")
            if not isinstance(raw, Mapping) or not raw:
                return descs
        out: list[Any] = []
        for d in descs:
            plat = sa.kind_str(d.platform)
            if plat == "switch":
                cfg = self.display(f"{did}_{d.key}", "switch")
                exp = bool(cfg.get("expose_as_light"))
                inv = bool(cfg.get("invert"))
                if exp or inv:
                    nd = copy.copy(d)
                    nd.options = {**(d.options or {}), "expose_as_light": exp, "invert": inv}
                    out.append(nd)
                else:
                    out.append(d)
                continue
            if plat != "binary_sensor":
                out.append(d)
                continue
            mode = self.display(f"{did}_{d.key}", "binary_sensor")["binary"]
            if mode in ("bool", "both"):
                out.append(d)
            if mode in ("text", "both"):
                twin = copy.copy(d)
                twin.key = d.key + disp.TEXT_SUFFIX
                twin.primary = False
                twin.options = {**(d.options or {}), "binary_text": True}
                out.append(twin)
        return out
    async def async_apply_display(self, old_options: Mapping[str, Any] | None) -> int:
        old = disp.stored(old_options)
        new = disp.stored(self.entry.options)
        changed = {u for u in set(old) | set(new) if old.get(u) != new.get(u)}
        if not changed:
            return 0
        objects = getattr(self.manager, "objects", None) or {}
        descs_map = getattr(self.manager, "descs", None) or {}
        rebuild: set[str] = set()
        repaint: set[str] = set()
        for uid in changed:
            ent = objects.get(uid)
            did = getattr(ent, "did", None) if ent is not None else None
            if not did:
                head = uid.split("_", 1)[0]
                if head in descs_map and uid.startswith(f"{head}_"):
                    did = head
                else:
                    did = next((d for d in descs_map if uid.startswith(f"{d}_")), None)
            if not did:
                continue
            old_u = old.get(uid) or {}
            new_u = new.get(uid) or {}
            if (
                old_u.get("binary") != new_u.get("binary")
                or bool(old_u.get("expose_as_light")) != bool(new_u.get("expose_as_light"))
            ):
                rebuild.add(did)
            else:
                repaint.add(did)
        for did in sorted(rebuild):
            await self._rebuild_entities(did)
        for did in sorted(repaint - rebuild):
            self._notify(did, "display", None)
        return len(rebuild | repaint)
    def _build_device_delta_items(
        self, dids: Sequence[str], state_only: set[str] | frozenset[str] = frozenset()
    ) -> list[dict[str, Any]]:
        hub_dev = self.hub.device
        live_map = {d: True for d in dids if hub_dev(d) is not None and d not in self.excluded}
        live = list(live_map)
        routes = self._routes_batch(live) if live else {}
        transports = self._router_transports() if live else []
        need_full = [d for d in live if d not in state_only]
        manual_keys = {k.upper() for k in (self.option("ble_bindkeys") or {})} if need_full else set()
        dev_reg, area_reg = self._reg_lookups() if need_full else (None, None)
        ent_reg = self._ent_reg_lookup() if live else None
        home_overrides = self._home_overrides() if need_full else None
        room_homes = self._home_lookup_maps(overrides=home_overrides) if len(need_full) > 1 else None
        items: list[dict[str, Any]] = []
        for did in dids:
            if did not in live_map:
                items.append({"did": did, "removed": True})
            elif did in state_only:
                items.append(
                    self.device_state_payload(
                        did,
                        _route=routes.get(did),
                        _transports=transports,
                        _ent_reg=ent_reg,
                    )
                )
            else:
                items.append(
                    self.device_payload(
                        did,
                        _route=routes.get(did),
                        _transports=transports,
                        _manual_keys=manual_keys,
                        _dev_reg=dev_reg,
                        _area_reg=area_reg,
                        _ent_reg=ent_reg,
                        _home_overrides=home_overrides,
                        _room_homes=room_homes,
                    )
                )
        return items
    def _push_devices_delta_or_full(self, affected_dids: Iterable[str]) -> None:
        ordered = sorted(dict.fromkeys(affected_dids))
        if not ordered:
            return
        if len(ordered) <= 64:
            items = self._build_device_delta_items(ordered)
            base_rev, rev = self.bump_devices_rev()
            self.panel_push("devices_delta", {"items": items, "base_rev": base_rev, "rev": rev})
        else:
            self.panel_push("devices", self.devices_payload())
    # ---- Refresh spec

    async def async_refresh_spec(self, dids: list[str] | None = None) -> dict[str, Any]:
        """Re-fetch the spec (and its translations) for some or all devices, then rebuild their
        entities. Keys are spec iids, so unique ids stay the same; entities whose element left
        the spec are removed from the entity registry."""
        loader = getattr(self.hub, "specs", None)
        try:
            await sa.async_reload_spec_patches(loader)       # reload edited patch & miio2miot files on refresh
        except Exception as e:
            _base.rt._LOG.warning("spec patches could not be reloaded: %s", type(e).__name__)
        for tr in getattr(getattr(self, "stack", None), "transports", None) or ():
            refresh_hints = getattr(tr, "async_refresh_model_hints", None)
            if callable(refresh_hints):
                with contextlib.suppress(Exception):
                    await refresh_hints()
        targets = [d for d in (dids or list(self.hub.devices)) if self.hub.device(d) is not None
                   and d not in self.excluded]
        mgr = getattr(self, "manager", None)
        trim_mgr = getattr(mgr, "trim_caches", None)
        if callable(trim_mgr):
            trim_mgr(panel_active=False)
        done_urns: dict[str, Any] = {}
        failed: list[str] = []
        affected: list[str] = []
        rebuilt = 0
        entities = 0
        for did in targets:
            info = self.hub.device(did)
            urn = info.urn or getattr(self.hub.spec_for(did), "type", "")
            try:
                if urn not in done_urns:
                    if urn and hasattr(loader, "refresh"):
                        done_urns[urn] = await loader.refresh(urn)
                    elif urn and hasattr(loader, "forget"):
                        await loader.forget(urn)
                        done_urns[urn] = await loader.get(urn)
                    else:
                        done_urns[urn] = None
                spec = done_urns[urn]
            except Exception as e:
                _base.rt._LOG.warning("spec refresh failed for one device: %s", type(e).__name__)
                failed.append(did)
                continue
            if spec is not None:
                self.hub.set_spec(did, spec)
            entities += await self._rebuild_entities(did)
            rebuilt += 1
            affected.append(did)
        if affected and self._has_panel_subs():
            self._push_devices_delta_or_full(affected)
        return {"devices": rebuilt, "entities": entities, "failed": failed, "specs": len(done_urns)}
    async def async_apply_customizes(self, rules: dict[str, Any]) -> int:
        """Apply user per-model customizes rules live and rebuild matching devices."""
        import fnmatch

        from unihome.core.customizes.store import get_user_customizes, set_user_customizes

        old_rules = get_user_customizes() or {}
        affected_models = {str(k).partition(":")[0] for k in old_rules} | {str(k).partition(":")[0] for k in rules}
        set_user_customizes(rules)
        self._invalidate_vrf_group_cache()
        for tr in getattr(getattr(self, "stack", None), "transports", None) or ():
            refresh_hints = getattr(tr, "async_refresh_model_hints", None)
            if callable(refresh_hints):
                with contextlib.suppress(Exception):
                    await refresh_hints()
        mgr = getattr(self, "manager", None)
        trim_mgr = getattr(mgr, "trim_caches", None)
        if callable(trim_mgr):
            trim_mgr(panel_active=False)
        rebuilt = 0
        affected: list[str] = []
        if affected_models:
            for did in list(self.hub.devices):
                if did in self.excluded:
                    continue
                info = self.hub.device(did)
                model = getattr(info, "model", "") or ""
                if info is not None and (
                    model in affected_models
                    or any(
                        any(ch in m for ch in "*?[") and fnmatch.fnmatchcase(model, m)
                        for m in affected_models
                    )
                ):
                    await self._rebuild_entities(did)
                    rebuilt += 1
                    affected.append(did)
        if affected and self._has_panel_subs():
            self._push_devices_delta_or_full(affected)
        return rebuilt
    async def _rebuild_entities(self, did: str) -> int:
        self._invalidate_vrf_group_cache(did)
        locks = getattr(self.manager, "_did_add_locks", None)
        locked_add = getattr(self.manager, "_async_add_device_locked", None)
        if isinstance(locks, dict) and callable(locked_add):
            lock = locks.get(did)
            if lock is None:
                lock = locks[did] = _base.rt.asyncio.Lock()
            async with lock:
                return await self._rebuild_entities_inner(did, add_fn=locked_add)
        return await self._rebuild_entities_inner(did, add_fn=self.manager.async_add_device)
    async def _rebuild_entities_inner(self, did: str, *, add_fn: Callable[[str], Any]) -> int:
        old = {d.key: effective_platform(d) for d in self.manager.descs.get(did, ())}
        for ent in self.manager.forget(did):
            remove = getattr(ent, "async_remove", None)
            if callable(remove):
                try:
                    await remove(force_remove=True)
                except Exception:
                    _base.rt._LOG.debug("entity removal during spec refresh failed")
        n = await add_fn(did)
        new = {d.key: effective_platform(d) for d in self.manager.descs.get(did, ())}
        gone = {k: p for k, p in old.items() if p and (k not in new or new[k] != p)}
        if gone:
            self._forget_registry(did, gone)
        return n
    def _forget_registry(self, did: str, keys: dict[str, str]) -> None:
        try:
            from homeassistant.helpers import entity_registry as er
        except ImportError:
            return
        reg = er.async_get(self.hass)
        for key, platform in keys.items():
            eid = reg.async_get_entity_id(platform, DOMAIN, f"{did}_{key}")
            if eid:
                reg.async_remove(eid)
    # ------------------------------------------------------------ import filters

    def load_filters(self, sync: bool = True) -> dict[str, Any]:
        """Read ``filters`` from the entry options and recompute the excluded set."""
        self.filters = flt.stored(self.entry.options)
        self._compiled_filters_src = self.filters
        self._compiled_filters = _base.rt._compile_filter_obj(self.filters)
        self.excluded = set(self.hub.devices) - flt.included(self.hub.devices.values(), self.filters)
        bo: set[str] = set()
        raw_f = self.entry.options.get("filters")
        for src in (
            raw_f.get("bridge_only") if isinstance(raw_f, Mapping) else None,
            self.entry.options.get("bridge_only"),
        ):
            if isinstance(src, (list, tuple, set, frozenset)):
                for item in src:
                    if isinstance(item, (str, int)) and not isinstance(item, bool):
                        s = str(item).strip()
                        if s and s not in self.excluded:
                            bo.add(s)
        self.bridge_only = bo
        if getattr(self, "bridge_only_eids", None):
            for stale_did in list(self.bridge_only_eids):
                if stale_did not in bo:
                    self.bridge_only_eids.pop(stale_did, None)
        if sync:
            self._sync_exclusions_soon()
        return self.filters
    def _sync_exclusions_soon(self) -> None:
        try:
            _base.rt.asyncio.get_running_loop()
        except RuntimeError:
            return
        self._spawn(self._async_sync_transport_exclusions())
    async def _async_sync_transport_exclusions(self) -> None:
        excluded = set(self.excluded)
        for _name, t in self._router_transports():
            fn = getattr(t, "set_excluded", None)
            if callable(fn):
                try:
                    await sa.maybe_await(fn(excluded))
                except Exception:
                    _base.rt._LOG.debug("transport %s set_excluded failed", _name)
    def _judge(self, did: str) -> bool:
        """True when the filters drop ``did`` (keeps :attr:`excluded` in step)."""
        info = self.hub.device(did)
        if info is None:
            return False
        cf = getattr(self, "_compiled_filters", None)
        if cf is None or getattr(self, "_compiled_filters_src", None) is not self.filters:
            self._compiled_filters_src = self.filters
            cf = self._compiled_filters = _base.rt._compile_filter_obj(self.filters)
        matches_fn = getattr(cf, "matches", None)
        if callable(matches_fn):
            passed = bool(matches_fn(info))
        elif callable(cf):
            passed = bool(cf(info))
        else:
            passed = did in flt.included([info], self.filters)
        out = not passed
        if out:
            self.excluded.add(did)
        else:
            self.excluded.discard(did)
        return out
    async def async_apply_filters(self) -> dict[str, int]:
        """Apply changed filters live: drop newly excluded devices, add newly included ones."""
        before = set(self.excluded)
        before_bo = set(getattr(self, "bridge_only", ()))
        self.load_filters(sync=False)
        await self._async_sync_transport_exclusions()
        newly_excluded = sorted(self.excluded - before)
        dropped = 0
        for did in newly_excluded:
            dropped += await self.async_drop_device(did)
        newly_included = [
            did for did in sorted(before - self.excluded) if self.hub.device(did) is not None
        ]
        added = 0
        for did in newly_included:
            await self.async_add_device(did)
            added += 1
        entering_bo = sorted((self.bridge_only - before_bo) - self.excluded)
        leaving_bo = sorted((before_bo - self.bridge_only) - self.excluded)
        for did in entering_bo:
            if self.hub.device(did) is not None:
                had_objs = any(
                    getattr(e, "did", None) == did for e in (getattr(self.manager, "objects", None) or {}).values()
                )
                await self._rebuild_entities(did)
                if had_objs:
                    dropped += 1
        for did in leaving_bo:
            if self.hub.device(did) is not None:
                await self._rebuild_entities(did)
                added += 1
        bo_changed = before_bo != self.bridge_only
        if bo_changed and self.attached_smartcore is not None:
            refresh_sc = getattr(self.attached_smartcore, "async_refresh_snapshots", None)
            if callable(refresh_sc):
                await refresh_sc()
        if self._has_panel_subs() and (dropped or added or before != self.excluded or bo_changed):
            affected = list(dict.fromkeys([*newly_excluded, *newly_included, *entering_bo, *leaving_bo]))
            if affected:
                self._push_devices_delta_or_full(affected)
            else:
                self.panel_push("devices", self.devices_payload())
            rows = self.transport_rows()
            self.panel_push("status", {
                "counts": self.counts(),
                "transports": rows,
                "hubs": self.hubs_payload(rows),
                "excluded": len(self.excluded),
            })
        return {"dropped": dropped, "added": added, "excluded": len(self.excluded)}
