from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'entity' == '__init__' else _il.import_module('.entity', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EntityManagerSplitMixin2:
    __slots__ = ()

    async def _raw_descriptions(self, did: str) -> list[Any]:
        from unihome.core.customizes.store import _shipped, _use_rodata

        if not _use_rodata() and _shipped.cache_info().currsize == 0:
            exec_job = getattr(self.rt.hass, "async_add_executor_job", None)
            if callable(exec_job):
                await exec_job(_shipped)
            else:
                await asyncio.to_thread(_shipped)
        if self.rt.option("hide_non_standard", True):
            descs = list(await self.rt.hub.entities(did))
        else:
            # show vendor-namespace entities too: same rules, nothing disabled for being non-standard
            await self.rt.hub.ensure_spec(did)
            spec = self.rt.hub.spec_for(did)
            if spec is None:
                descs = []
            else:
                from unihome.core.entities import build_entities

                info = self.rt.hub.device(did)
                descs = list(build_entities(spec, info.model if info else "",
                                            getattr(self.rt.hub, "overrides", None),
                                            hide_non_standard=False))
        info = self.rt.hub.device(did)
        if info is not None:
            from unihome.core.entities import EntityDesc, Platform, PropRef, ir_remote_desc, is_ir_remote_model

            model = str(getattr(info, "model", "") or "")
            model_low = model.lower()
            proto = str(getattr(info, "protocol", "") or "").lower()
            is_gw_prefix = model_low.startswith(
                ("lumi.gateway.", "aqara.gateway.", "xiaomi.gateway.", "aqara.hub.")
            )
            is_zg = bool(
                model
                and not is_gw_prefix
                and is_zigbee_or_lumi_device(model, proto, did)
            )
            is_ble = bool(not is_gw_prefix and (proto == "ble" or did.startswith("blt.")))
            if is_zg or is_ble:
                from unihome.transports.gateway_root.converters import catalog as xg3_catalog

                if not xg3_catalog.is_loaded():
                    exec_job = getattr(self.rt.hass, "async_add_executor_job", None)
                    if callable(exec_job):
                        await exec_job(xg3_catalog.load)
                    else:
                        await asyncio.to_thread(xg3_catalog.load)
            if is_zg:
                from unihome.transports.gateway_root.converters.zigbee import entities_for as zigbee_entities_for

                zg_descs = zigbee_entities_for(model)
                if not descs and zg_descs:
                    descs = list(zg_descs)
                elif zg_descs and not any(
                    d.platform == Platform.SENSOR and getattr(d, "device_class", None) == "battery"
                    for d in descs
                ):
                    bat = next(
                        (d for d in zg_descs if d.platform == Platform.SENSOR and d.device_class == "battery"),
                        None,
                    )
                    if bat is not None:
                        descs.append(copy.copy(bat))

            if is_ble:
                from unihome.ble import catalog as ble_catalog

                ble_descs = ble_catalog.ble_entities(model) if model else []
                if not ble_descs:
                    spec = self.rt.hub.spec_for(did)
                    is_lock_spec = (
                        spec is not None
                        and getattr(getattr(spec, "urn", None), "name", None) == "lock"
                    )
                    if (model and ".lock." in model_low) or is_lock_spec:
                        default_lock_fn = getattr(ble_catalog, "default_ble_lock_entities", None)
                        if callable(default_lock_fn):
                            ble_descs = list(default_lock_fn())
                if not descs and ble_descs:
                    descs = [copy.copy(d) for d in ble_descs]
                elif ble_descs:
                    spec = self.rt.hub.spec_for(did)
                    seen_keys = {d.key for d in descs}
                    existing_dc = {
                        (d.platform, getattr(d, "device_class", None))
                        for d in descs
                        if getattr(d, "device_class", None) in _BLE_DEDUP_DCS
                    }
                    existing_props = {
                        (r.siid, r.piid)
                        for d in descs
                        for r in (getattr(d, "props", None) or {}).values()
                    }
                    for bd in ble_descs:
                        if bd.key in seen_keys:
                            continue
                        dc = getattr(bd, "device_class", None)
                        if dc in _BLE_DEDUP_DCS and (bd.platform, dc) in existing_dc:
                            continue
                        bd_refs = tuple((getattr(bd, "props", None) or {}).values())
                        if spec is not None and bd_refs:
                            spec_props = [spec.prop(r.siid, r.piid) for r in bd_refs]
                            if all(sp is not None for sp in spec_props):
                                if any((r.siid, r.piid) in existing_props for r in bd_refs):
                                    continue
                                if all(
                                    not sp.readable and not sp.notifiable and not sp.writable
                                    for sp in spec_props
                                ):
                                    continue
                        descs.append(copy.copy(bd))
                        seen_keys.add(bd.key)
                        if dc in _BLE_DEDUP_DCS:
                            existing_dc.add((bd.platform, dc))
                        for r in bd_refs:
                            existing_props.add((r.siid, r.piid))

            if is_ir_remote_model(model) and not any(d.platform == Platform.REMOTE for d in descs):
                descs.insert(0, ir_remote_desc(info.name or "IR Remote"))
            gw_check = getattr(self.rt, "has_gateway_root", None)
            has_gw = bool(callable(gw_check) and gw_check(did))
            mgl03_hit = False
            if is_gw_prefix or has_gw:
                from unihome.transports.gateway_root.converters.mgl03 import (
                    PROP_ALARM_TRIGGER,
                    is_mgl03,
                    mgl03_entities,
                )

                mgl03_hit = is_mgl03(model)
                if mgl03_hit:
                    seen_keys = {d.key for d in descs}
                    has_alarm = any(d.platform == Platform.ALARM_CONTROL_PANEL for d in descs)
                    if has_alarm:
                        for idx, d in enumerate(descs):
                            if d.platform == Platform.ALARM_CONTROL_PANEL and "trigger" not in (d.props or {}):
                                cloned = copy.copy(d)
                                cloned.props = dict(d.props or {})
                                cloned.props["trigger"] = PropRef(*PROP_ALARM_TRIGGER)
                                descs[idx] = cloned
                    claimed_props = {
                        (r.siid, r.piid) for d in descs for r in (getattr(d, "props", None) or {}).values()
                    }
                    for extra in mgl03_entities():
                        if extra.key in seen_keys:
                            continue
                        if extra.platform == Platform.ALARM_CONTROL_PANEL and has_alarm:
                            continue
                        if extra.platform == Platform.SWITCH:
                            ref = extra.props.get("on")
                            if ref is not None and (ref.siid, ref.piid) in claimed_props:
                                continue
                        descs.append(extra)
            if (mgl03_hit or has_gw) and not any(d.key == "gateway_mqtt" for d in descs):
                descs.append(EntityDesc(
                    platform=Platform.BINARY_SENSOR,
                    key="gateway_mqtt",
                    name="Gateway MQTT",
                    siid=0,
                    device_class="connectivity",
                    options={"diagnostic": "gateway_mqtt", "entity_category": "diagnostic"},
                ))
            if model:
                try:
                    from unihome.core.customizes.store import load_customizes

                    cz = load_customizes()
                    mopts = cz.model_options(model)
                    stat_key = mopts.get("stat_power_cost_key")
                    if isinstance(stat_key, str) and stat_key.strip():
                        attrs = mopts.get("sensor_attributes") or ()
                        if isinstance(attrs, str):
                            attrs = [x.strip() for x in attrs.split(",") if x.strip()]
                        skey = stat_key.split(",", 1)[0].strip()
                        stype = str(mopts.get("stat_power_cost_type") or ("stat_day" if skey == "powerCost" else "stat_day_v3"))
                        eopts = cz.entity_options(model)
                        existing_keys = {d.key for d in descs}
                        for attr_key, label in (("power_cost_today", "Today Power Cost"), ("power_cost_month", "Month Power Cost")):
                            if (not attrs or attr_key in attrs) and attr_key not in existing_keys:
                                ratio = (eopts.get(attr_key) or {}).get("value_ratio")
                                if ratio is None:
                                    ratio = 0.01 if stype == "stat_day_v3" else 0.001
                                descs.append(EntityDesc(
                                    platform=Platform.SENSOR,
                                    key=attr_key,
                                    name=label,
                                    siid=0,
                                    device_class="energy",
                                    unit="kWh",
                                    options={
                                        "state_class": "total_increasing",
                                        "cloud_stat": attr_key,
                                        "stat_key": skey,
                                        "stat_type": stype,
                                        "value_ratio": float(ratio),
                                    },
                                ))
                    if is_lumi_motion_model(model_low):
                        raw_mt = mopts.get("occupancy_timeout", mopts.get("motion_timeout"))
                        if isinstance(raw_mt, (int, float)) and not isinstance(raw_mt, bool) and raw_mt > 0:
                            mt_val = float(max(raw_mt, 90.0) if raw_mt == 60 else raw_mt)
                        else:
                            mt_val = 90.0
                    else:
                        mt_val = None
                    for idx, d in enumerate(descs):
                        if (
                            d.platform == Platform.BINARY_SENSOR
                            and getattr(d, "device_class", None) in ("motion", "occupancy")
                            and "motion_timeout" not in (getattr(d, "options", None) or {})
                        ):
                            cloned = copy.copy(d)
                            cloned.options = {**(getattr(d, "options", None) or {}), "motion_timeout": mt_val}
                            descs[idx] = cloned
                except Exception:
                    pass
        return descs
    @callback
    def register(self, platform: str, add: Callable[[list[Entity]], None], factory: EntityFactory) -> None:
        self._adders[platform] = (add, factory)
        pend = self._pending.pop(platform, None)
        if pend:
            with self._one_device():
                ents = [e for p in pend if (e := self._make(factory, *p)) is not None]
            for e in ents:
                self.objects[getattr(e, "_attr_unique_id", None) or e.unique_id] = e
            if ents:
                add(ents)
    @staticmethod
    def _make(factory: EntityFactory, rt_info: tuple[Any, Any], desc: Any, use_dev: bool) -> Entity | None:
        try:
            return factory(rt_info[0], rt_info[1], desc, use_dev)
        except Exception:
            _LOG.exception("bad entity %s", getattr(desc, "key", "?"))
            return None
    def _build_inputs(self, did: str, info: Any) -> tuple[Any, ...] | None:
        """Everything that decides which entities a build of ``did`` yields (names and other
        text do not: an entity that is already known is never touched again). None while the
        spec is not here yet (unless catalog descs were built without a spec), so a spec
        that arrives later still adds its entities."""
        rt = self.rt
        spec = rt.hub.spec_for(did)
        if spec is None and not any(
            d.key != SPEC_MISSING_KEY
            and (getattr(d, "options", None) or {}).get("diagnostic") != "link"
            for d in self.descs.get(did, ())
        ):
            return None
        raw = (rt.entry.options or {}).get("display")
        shown = ()
        if isinstance(raw, Mapping) and raw:
            prefix = f"{did}_"
            shown = tuple(sorted((str(k), repr(v)) for k, v in raw.items() if str(k).startswith(prefix)))
        link_stats = bool(rt.option("link_stats"))
        extra = getattr(info, "extra", None)
        rssi = (
            link_stats
            and isinstance(extra, Mapping)
            and isinstance(extra.get("rssi"), (int, float))
        )
        raw_splits = extra.get("split_names") if isinstance(extra, Mapping) else None
        splits_sig = tuple(sorted(_normalize_split_names(info).items())) if isinstance(raw_splits, Mapping) and raw_splits else ()
        return (spec, getattr(rt.hub, "overrides", None), info.model, rssi, bool(rt.option("hide_non_standard", True)),
                link_stats, shown, splits_sig)
    @staticmethod
    def _same_inputs(a: tuple[Any, ...], b: tuple[Any, ...]) -> bool:
        # the spec and the customizes are compared by identity: a new object is a new build
        return a[0] is b[0] and a[1] is b[1] and a[2:] == b[2:]
    def _did_registry_entries(self, ent_reg: Any, did: str) -> list[Any]:
        """Return UniHome EntityRegistry entries for ``did`` without O(E_total) scans per device."""
        entities_obj = getattr(ent_reg, "entities", None)
        deleted_obj = getattr(ent_reg, "deleted_entities", None)
        cur_len = len(entities_obj) if isinstance(entities_obj, Sized) else -1
        cur_del = len(deleted_obj) if isinstance(deleted_obj, Sized) else -1
        sig = (id(ent_reg), cur_len, cur_del)
        if sig == self._did_reg_cache_sig and cur_len >= 0 and did in self._did_reg_cache:
            return list(self._did_reg_cache[did])
        if sig != self._did_reg_cache_sig:
            self._did_reg_cache.clear()
            self._did_reg_cache_sig = sig

        prefix = f"{did}_"
        dev_reg: Any = None
        dev_entry: Any = None
        if getattr(self.rt, "hass", None) is not None:
            try:
                from homeassistant.helpers import device_registry as dr

                dev_reg = dr.async_get(self.rt.hass)
                dev_entry = _util.get_device_by_did(
                    dev_reg, did, getattr(self.rt.entry, "entry_id", None)
                )
            except Exception:
                dev_reg = None
                dev_entry = None
        if hasattr(entities_obj, "get_entries_for_device_id") and dev_entry is not None:
            try:
                from homeassistant.helpers import entity_registry as er

                res = [
                    reg_e
                    for reg_e in er.async_entries_for_device(
                        ent_reg, dev_entry.id, include_disabled_entities=True
                    )
                    if getattr(reg_e, "platform", "") == DOMAIN
                    and str(getattr(reg_e, "unique_id", "") or "").startswith(prefix)
                ]
                if cur_len >= 0:
                    self._did_reg_cache[did] = res
                return list(res)
            except Exception:
                pass

        buckets = self._reg_idx_buckets
        if (
            buckets is None
            or self._reg_idx_reg is not ent_reg
            or cur_len < 0
            or cur_len != self._reg_idx_len
            or cur_del != self._reg_idx_del_len
        ):
            buckets = {}
            for reg_e in _util.iter_entity_entries(ent_reg):
                if getattr(reg_e, "platform", "") != DOMAIN:
                    continue
                ruid = str(getattr(reg_e, "unique_id", "") or "")
                if "_" not in ruid:
                    continue
                buckets.setdefault(ruid.split("_", 1)[0], []).append(reg_e)
            self._reg_idx_reg = ent_reg
            self._reg_idx_buckets = buckets
            self._reg_idx_len = cur_len
            self._reg_idx_del_len = cur_del
        bucket = buckets.get(did.split("_", 1)[0])
        if not bucket:
            res = []
        else:
            known_dids = set(self.descs) | set(self._known_by_did) | set(self.by_device)
            if dev_reg is not None:
                for d_entry in getattr(getattr(dev_reg, "devices", None), "values", lambda: ())():
                    for ident in getattr(d_entry, "identifiers", ()) or ():
                        if isinstance(ident, tuple) and len(ident) == 2 and ident[0] == DOMAIN:
                            known_dids.add(str(ident[1]))
            other_prefixes = tuple(f"{o}_" for o in known_dids if o != did and o.startswith(prefix))
            res = []
            for reg_e in bucket:
                ruid = str(getattr(reg_e, "unique_id", "") or "")
                if not ruid.startswith(prefix):
                    continue
                reg_dev_id = getattr(reg_e, "device_id", None)
                if dev_entry is not None and reg_dev_id is not None:
                    if reg_dev_id != dev_entry.id:
                        continue
                elif reg_dev_id is not None and dev_reg is not None:
                    reg_dev = dev_reg.async_get(reg_dev_id)
                    if reg_dev is not None:
                        dev_dids = {
                            str(ident[1])
                            for ident in (getattr(reg_dev, "identifiers", ()) or ())
                            if isinstance(ident, tuple) and len(ident) == 2 and ident[0] == DOMAIN
                        }
                        if dev_dids and did not in dev_dids:
                            continue
                elif other_prefixes and ruid.startswith(other_prefixes):
                    continue
                obj = self.objects.get(ruid)
                if obj is not None and getattr(obj, "did", did) != did:
                    continue
                res.append(reg_e)
        if cur_len >= 0:
            self._did_reg_cache[did] = res
        return list(res)
    def _remove_reg_entry(self, ent_reg: Any, did: str, reg_e: Any) -> None:
        eid = reg_e.entity_id
        ent_reg.async_remove(eid)
        self._did_reg_cache.pop(did, None)
        if self._reg_idx_reg is ent_reg and self._reg_idx_buckets is not None:
            bucket = self._reg_idx_buckets.get(did.split("_", 1)[0])
            if bucket:
                self._reg_idx_buckets[did.split("_", 1)[0]] = [
                    x for x in bucket if getattr(x, "entity_id", None) != eid
                ]
            entities_obj = getattr(ent_reg, "entities", None)
            deleted_obj = getattr(ent_reg, "deleted_entities", None)
            if isinstance(entities_obj, Sized):
                self._reg_idx_len = len(entities_obj)
            if isinstance(deleted_obj, Sized):
                self._reg_idx_del_len = len(deleted_obj)
            self._did_reg_cache_sig = (id(ent_reg), self._reg_idx_len, self._reg_idx_del_len)
    async def async_add_device(self, did: str) -> int:
        lock = self._did_add_locks.get(did)
        if lock is None:
            lock = self._did_add_locks[did] = asyncio.Lock()
        async with lock:
            return await self._async_add_device_locked(did)
    async def _async_add_device_locked(self, did: str) -> int:
        info = self.rt.hub.device(did)
        if info is None or did in self.rt.excluded:
            return 0
        inputs = self._build_inputs(did, info)
        done = self._built.get(did)
        if inputs is not None and done is not None and self._same_inputs(done, inputs):
            return 0       # a second call for the same device (device event plus add_all): nothing new
        urn_shifted = (
            did.startswith("haier:")
            and inputs is not None
            and done is not None
            and getattr(done[0], "urn", None) != getattr(inputs[0], "urn", None)
        )
        if urn_shifted:
            for old_ent in self.forget(did):
                rem = getattr(old_ent, "async_remove", None)
                if callable(rem):
                    with contextlib.suppress(Exception):
                        await rem(force_remove=True)
            refreshed = getattr(self.rt, "_refreshed", None)
            if isinstance(refreshed, set):
                refreshed.discard(did)
        try:
            descs = await self._descriptions(did)
        except Exception:
            _LOG.exception("cannot build entities for %s", did)
            return 0
        if not descs and self.rt.hub.spec_for(did) is None:
            # Keep devices whose MIoT spec failed to resolve visible via a diagnostic entity.
            descs = [spec_missing_desc()]
        if self.rt.option("link_stats"):
            descs = [*descs, *link_descs(info)]
        if did in getattr(self.rt, "bridge_only", ()):
            kept_descs = [
                desc
                for desc in descs
                if effective_platform(desc) is not None and not getattr(desc, "disabled", False)
            ]
            self.descs[did] = kept_descs
            self._built[did] = self._build_inputs(did, info)
            self.by_device[did] = 0
            return 0
        did_entries: list[Any] | None = None
        if descs and self.rt.hub.spec_for(did) is not None:
            model_l = (info.model or "").lower()
            is_router = ".router." in model_l or "minet" in model_l
            if is_router:
                try:
                    from homeassistant.helpers import entity_registry as er

                    ent_reg = er.async_get(self.rt.hass)
                    router_entries = self._did_registry_entries(ent_reg, did)
                    did_entries = router_entries
                    if router_entries:
                        valid_uids = {f"{did}_{d.key}": d for d in descs}
                        removed_stale = False
                        for reg_e in router_entries:
                            ruid = str(getattr(reg_e, "unique_id", "") or "")
                            if ruid not in valid_uids:
                                self._remove_reg_entry(ent_reg, did, reg_e)
                                removed_stale = True
                        if removed_stale:
                            dis = er.RegistryEntryDisabler.INTEGRATION
                            for reg_e in router_entries:
                                ruid = str(getattr(reg_e, "unique_id", "") or "")
                                d_match = valid_uids.get(ruid)
                                if (
                                    d_match is not None
                                    and d_match.disabled
                                    and getattr(reg_e, "disabled_by", None) is None
                                ):
                                    ent_reg.async_update_entity(reg_e.entity_id, disabled_by=dis)
                except Exception:
                    _LOG.debug("router entity cleanup skipped for %s", did, exc_info=True)
            elif not any(d.key == SPEC_MISSING_KEY for d in descs):
                try:
                    from homeassistant.helpers import entity_registry as er

                    ent_reg = er.async_get(self.rt.hass)
                    did_entries = self._did_registry_entries(ent_reg, did)
                    if did_entries:
                        prefix = f"{did}_"
                        valid_pairs = {
                            (f"{prefix}{d.key}", plat)
                            for d in descs
                            if (plat := effective_platform(d)) is not None
                        }
                        claimed_props: set[tuple[int, int]] | None = None
                        claimed_actions: set[tuple[int, int]] | None = None
                        force_prune = urn_shifted or did.startswith("haier:")
                        for reg_e in did_entries:
                            ruid = str(getattr(reg_e, "unique_id", "") or "")
                            reg_domain = str(
                                getattr(reg_e, "domain", None)
                                or str(getattr(reg_e, "entity_id", "")).split(".", 1)[0]
                            )
                            if (ruid, reg_domain) in valid_pairs:
                                continue
                            if force_prune:
                                self._remove_reg_entry(ent_reg, did, reg_e)
                                continue
                            suffix = ruid[len(prefix):]
                            m = _ORPHAN_SUFFIX_RE.fullmatch(suffix)
                            if m:
                                if claimed_props is None:
                                    claimed_props = {
                                        (r.siid, r.piid)
                                        for d in descs
                                        for r in (getattr(d, "props", None) or {}).values()
                                    }
                                if (int(m.group(1)), int(m.group(2))) in claimed_props:
                                    self._remove_reg_entry(ent_reg, did, reg_e)
                                    continue
                            mb = _ORPHAN_BUTTON_RE.fullmatch(suffix)
                            if mb:
                                if claimed_actions is None:
                                    claimed_actions = {
                                        (a.siid, a.aiid)
                                        for d in descs
                                        for a in (getattr(d, "actions", None) or {}).values()
                                    }
                                if (int(mb.group(1)), int(mb.group(2))) in claimed_actions:
                                    self._remove_reg_entry(ent_reg, did, reg_e)
                except Exception:
                    _LOG.debug("superseded entity cleanup skipped for %s", did, exc_info=True)
        if did_entries is None and getattr(self.rt, "hass", None) is not None and any(
            getattr(d, "disabled", False) for d in descs
        ):
            with contextlib.suppress(Exception):
                from homeassistant.helpers import entity_registry as er

                ent_reg = er.async_get(self.rt.hass)
                did_entries = self._did_registry_entries(ent_reg, did)
        reg_by_uid: dict[str, Any] = {}
        if did_entries:
            for reg_e in did_entries:
                ruid = str(getattr(reg_e, "unique_id", "") or "")
                if ruid:
                    reg_by_uid[ruid] = reg_e
        by_platform: dict[str, list[Entity]] = {}
        primary_done = any(
            bool(getattr(d, "primary", False))
            and (getattr(d, "options", None) or {}).get("entity_category") not in ("config", "diagnostic")
            for d in self.descs.get(did, ())
        )
        added = 0
        with self._one_device():
            for desc in descs:
                platform = effective_platform(desc)
                if platform is None:
                    continue  # a platform this HA build has no module for
                uid = f"{did}_{desc.key}"
                opts = getattr(desc, "options", None) or {}
                is_aux = opts.get("entity_category") in ("config", "diagnostic")
                is_prim = bool(getattr(desc, "primary", False)) and not is_aux
                if uid in self.known:
                    primary_done = primary_done or is_prim
                    continue
                is_disabled_default = bool(getattr(desc, "disabled", False))
                reg_e = reg_by_uid.get(uid)
                if is_disabled_default:
                    self._disabled_descs_dids.add(did)
                user_enabled = reg_e is not None and getattr(reg_e, "disabled_by", None) is None
                already_disabled_in_reg = (
                    is_disabled_default
                    and reg_e is not None
                    and getattr(reg_e, "disabled_by", None) is not None
                )
                has_split = bool(opts.get("split_name"))
                use_dev = is_prim and not has_split and not primary_done
                primary_done = primary_done or is_prim
                self.known.add(uid)
                self._known_by_did.setdefault(did, set()).add(uid)
                if not is_disabled_default or user_enabled:
                    self.descs.setdefault(did, []).append(desc)
                if already_disabled_in_reg:
                    continue
                added += 1
                if platform in self._adders:
                    ent = self._make(self._adders[platform][1], (self.rt, info), desc, use_dev)
                    if ent is not None:
                        ent_uid = getattr(ent, "_attr_unique_id", uid)
                        self.objects[ent_uid] = ent
                        by_platform.setdefault(platform, []).append(ent)
                else:
                    self._pending.setdefault(platform, []).append(((self.rt, info), desc, use_dev))
        for platform, ents in by_platform.items():
            self._adders[platform][0](ents)
        self.by_device[did] = self.by_device.get(did, 0) + added
        if added:
            self._row_tpl_cache.pop(did, None)
        after = self._build_inputs(did, info)
        if after is not None and (inputs is None or self._same_inputs(inputs, after)):
            self._built[did] = after             # (inputs that moved during the build are not trusted)
        return added
