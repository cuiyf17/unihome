from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'entity' == '__init__' else _il.import_module('.entity', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EntityManagerSplitMixin1:
    __slots__ = ()

    def invalidate_reg_cache(self) -> None:
        """Clear cached EntityRegistry index and per-DID registry entry lookups."""
        self._reg_idx_reg = None
        self._reg_idx_buckets = None
        self._reg_idx_len = -1
        self._reg_idx_del_len = -1
        self._did_reg_cache.clear()
        self._did_reg_cache_sig = None
    def invalidate_did_reg_cache(self, did: str) -> None:
        """Drop cached EntityRegistry entries for *did*."""
        self._did_reg_cache.pop(did, None)
    def trim_caches(self, *, panel_active: bool = False) -> None:
        """Release transient model templates and idle panel row caches."""
        self._model_desc_cache.clear()
        self.invalidate_reg_cache()
        if not panel_active:
            self._row_tpl_cache.clear()
            self._shared_row_tpls.clear()
    @contextmanager
    def _one_device(self) -> Iterator[None]:
        """Entities made inside share one DeviceInfo per device (same content, one object)."""
        outer = self._dinfo
        if outer is None:
            self._dinfo = {}
        try:
            yield
        finally:
            if outer is None:
                self._dinfo = None
    def device_info_for(self, info: Any) -> Any:
        cache = self._dinfo
        if cache is None:
            return self.rt.device_info(info)
        got = cache.get(info.did)
        if got is None:
            got = cache[info.did] = self.rt.device_info(info)
        return got
    def forget(self, did: str) -> list[Entity]:
        """Drop everything known about ``did``; returns its live entity objects."""
        descs = self.descs.pop(did, [])
        had_disabled = did in self._disabled_descs_dids
        self._disabled_descs_dids.discard(did)
        known_uids = self._known_by_did.pop(did, None)
        self.by_device.pop(did, None)
        self._built.pop(did, None)
        self._row_tpl_cache.pop(did, None)
        self._did_reg_cache.pop(did, None)
        lock = self._did_add_locks.get(did)
        if lock is not None and not lock.locked():
            self._did_add_locks.pop(did, None)
        ents: list[Entity] = []
        drop_uids: set[str] = {f"{did}_{d.key}" for d in descs}
        if known_uids:
            drop_uids.update(known_uids)
        elif had_disabled:
            prefix = f"{did}_"
            other_dids = set(self.descs) | set(self._known_by_did) | set(self.by_device)
            other_prefixes = tuple(f"{o}_" for o in other_dids if o != did and o.startswith(prefix))
            for u in self.known:
                if not u.startswith(prefix):
                    continue
                if other_prefixes and u.startswith(other_prefixes):
                    continue
                obj = self.objects.get(u)
                if obj is not None and getattr(obj, "did", did) != did:
                    continue
                drop_uids.add(u)
        for uid in drop_uids:
            self.known.discard(uid)
            ent = self.objects.get(uid)
            if ent is not None and getattr(ent, "did", did) == did:
                self.objects.pop(uid, None)
                ents.append(ent)
        for platform, items in list(self._pending.items()):
            kept = [p for p in items if getattr(p[0][1], "did", None) != did]
            if kept:
                self._pending[platform] = kept
            else:
                self._pending.pop(platform, None)
        return ents
    def resolved_entity_state(
        self, did: str, desc: Any, platform: str, reg: Any = None
    ) -> tuple[str | None, bool]:
        """Resolve ``(entity_id, disabled)`` preferring live HA registry state over defaults."""
        uid = f"{did}_{desc.key}"
        ent = self.objects.get(uid)
        eid = getattr(ent, "entity_id", None) if ent is not None else None
        disabled = bool(getattr(desc, "disabled", False))
        if reg is not None and (
            callable(getattr(reg, "async_get_entity_id", None))
            or callable(getattr(reg, "async_get", None))
        ):
            try:
                reg_eid = eid or reg.async_get_entity_id(platform, DOMAIN, uid)
                if reg_eid:
                    eid = reg_eid
                    reg_entry = reg.async_get(reg_eid)
                    if reg_entry is not None:
                        disabled = getattr(reg_entry, "disabled_by", None) is not None
            except Exception:
                pass
        return eid, disabled
    def _all_descs_for_ui(self, did: str) -> tuple[Any, ...]:
        """Return active + lazily re-derived disabled ``EntityDesc``s for UI/admin views."""
        active = list(self.descs.get(did, ()))
        if did not in self._disabled_descs_dids:
            return tuple(active)
        derived: list[Any] = []
        info = self.rt.hub.device(did)
        spec = self.rt.hub.spec_for(did)
        model = str(getattr(info, "model", "") or "") if info is not None else ""
        is_zh = str(getattr(self.rt, "language", "") or "").lower().startswith("zh")
        hide_ns = bool(self.rt.option("hide_non_standard", True))
        overrides = getattr(self.rt.hub, "overrides", None)
        if info is not None and spec is not None and model:
            gw_check = getattr(self.rt, "has_gateway_root", None)
            has_gw = bool(callable(gw_check) and gw_check(did))
            key = (
                id(spec),
                id(overrides),
                model,
                str(getattr(info, "protocol", "") or ""),
                hide_ns,
                str(getattr(self.rt, "language", "") or ""),
                has_gw,
                did.startswith("lumi."),
                did.startswith("blt."),
            )
            hit = self._model_desc_cache.get(key)
            if hit is not None and hit[0] is spec and hit[1] is overrides:
                derived = list(hit[2])
        if not derived and spec is not None:
            with contextlib.suppress(Exception):
                from unihome.core.entities import build_entities

                raw = list(build_entities(spec, model, overrides, hide_non_standard=hide_ns))
                derived = _sanitize_desc_names(raw, is_zh=is_zh)
        if not derived and info is not None and model:
            with contextlib.suppress(Exception):
                proto = str(getattr(info, "protocol", "") or "").lower()
                if is_zigbee_or_lumi_device(model, proto, did):
                    from unihome.transports.gateway_root.converters.zigbee import entities_for as zigbee_entities_for

                    derived = _sanitize_desc_names(list(zigbee_entities_for(model)), is_zh=is_zh)
                elif proto == "ble" or did.startswith("blt."):
                    from unihome.ble import catalog as ble_catalog

                    derived = _sanitize_desc_names(list(ble_catalog.ble_entities(model)), is_zh=is_zh)
        if derived:
            if info is not None:
                derived = _apply_split_names(info, derived)
            derived = list(self.rt.apply_display(did, derived))
            if self.rt.option("link_stats") and info is not None:
                derived = [*derived, *link_descs(info)]
            active_by_key = {getattr(d, "key", None): d for d in active}
            seen: set[Any] = set()
            merged: list[Any] = []
            for d in derived:
                k = getattr(d, "key", None)
                seen.add(k)
                merged.append(active_by_key.get(k, d))
            for d in active:
                if getattr(d, "key", None) not in seen:
                    merged.append(d)
            return tuple(merged)
        return tuple(active)
    def find_desc(self, did: str, keys: str | Iterable[str]) -> Any | None:
        """Find one ``EntityDesc`` for *did* matching any key/unique_id in *keys* (including disabled descs)."""
        wanted = {keys} if isinstance(keys, str) else set(keys)
        prefix = f"{did}_"
        norm = {k[len(prefix):] if isinstance(k, str) and k.startswith(prefix) else k for k in wanted}
        wanted |= norm
        for d in self.descs.get(did, ()):
            if getattr(d, "key", None) in wanted:
                return d
        if did in self._disabled_descs_dids:
            for d in self._all_descs_for_ui(did):
                if getattr(d, "key", None) in wanted:
                    return d
        return None
    def entity_rows(self, did: str, *, _ent_reg: Any = None) -> list[dict[str, Any]]:
        """Panel rows: the core description plus HA ``entity_id`` and safe MIoT metadata."""
        reg = _ent_reg
        if reg is None:
            try:
                from homeassistant.helpers import entity_registry as er

                hass = getattr(self.rt, "hass", None)
                if hass is not None:
                    reg = er.async_get(hass)
            except Exception:
                reg = None
        use_reg = reg is not None and (
            callable(getattr(reg, "async_get_entity_id", None))
            or callable(getattr(reg, "async_get", None))
        )
        spec = None
        try:
            spec = self.rt.hub.spec_for(did)
        except Exception:
            spec = None

        descs = self._all_descs_for_ui(did)
        has_custom_vl = "value_list" in getattr(self.rt, "__dict__", {})
        cached = self._row_tpl_cache.get(did)
        if (
            not has_custom_vl
            and cached is not None
            and cached[0] == descs
            and cached[1] is spec
            and cached[2] is False
        ):
            entries = cached[3]
        else:
            shared_hit = None
            skey: tuple[tuple[int, ...], int] | None = None
            if not has_custom_vl:
                skey = (tuple(id(d) for d in descs), id(spec))
                got_shared = self._shared_row_tpls.get(skey)
                if got_shared is not None and got_shared[0] == descs and got_shared[1] is spec:
                    shared_hit = got_shared[2]
            if shared_hit is not None:
                entries = shared_hit
                self._row_tpl_cache[did] = (descs, spec, False, entries)
            else:
                built_entries: list[Any] = []
                for d in descs:
                    opts = getattr(d, "options", None) or {}
                    platform = effective_platform(d) or kind_str(d.platform)
                    is_disabled_default = bool(getattr(d, "disabled", False))
                    static_tpl: dict[str, Any] = {
                        "key": d.key,
                        "platform": platform,
                        "name": d.name,
                        "primary": bool(getattr(d, "primary", False)),
                        "device_class": d.device_class,
                        "unit": d.unit,
                    }
                    cat = opts.get("entity_category")
                    if cat:
                        static_tpl["entity_category"] = cat
                    sg = opts.get("settings_group")
                    if sg:
                        static_tpl["settings_group"] = sg
                    if opts.get("hidden_default"):
                        static_tpl["hidden"] = True

                    props = getattr(d, "props", None) or {}
                    ref = props.get("value") or props.get("on") or next(iter(props.values()), None)
                    has_value_ref = ref is not None
                    siid = 0
                    piid = 0
                    if has_value_ref:
                        siid, piid = int(ref.siid), int(ref.piid)
                        static_tpl["siid"] = siid
                        static_tpl["piid"] = piid
                        lst: list[tuple[Any, str]] = []
                        prop = None
                        if spec is not None and not has_custom_vl:
                            try:
                                prop = spec.prop(siid, piid)
                                if prop is not None and getattr(prop, "value_list", None):
                                    lst = [(i.value, i.description) for i in prop.value_list]
                            except Exception:
                                lst = []
                        else:
                            try:
                                lst = list(self.rt.value_list(did, siid, piid) or ())
                            except Exception:
                                lst = []
                        if not lst and isinstance(opts.get("values"), Mapping):
                            lst = [(k, str(v)) for k, v in opts["values"].items()]
                        if lst:
                            vlabels = opts.get("value_labels")
                            pairs = [
                                (
                                    v,
                                    str(_map_get(vlabels, v, lbl)) if isinstance(vlabels, Mapping) else str(lbl),
                                )
                                for v, lbl in lst[:50]
                                if isinstance(v, (str, int, float, bool))
                            ]
                            choices = [{"v": v, "l": text} for v, text in _disambiguate_labels(pairs)]
                            if choices:
                                static_tpl["choices"] = choices
                        if platform == "number" and spec is not None:
                            try:
                                if prop is None:
                                    prop = spec.prop(siid, piid)
                                vr = getattr(prop, "value_range", None) if prop is not None else None
                                if vr is not None:
                                    static_tpl["vrange"] = [
                                        float(vr.min),
                                        float(vr.max),
                                        float(vr.step) if getattr(vr, "step", None) else 1.0,
                                    ]
                            except Exception:
                                pass

                    actions = getattr(d, "actions", None) or {}
                    aref = actions.get("press") or next(iter(actions.values()), None)
                    if aref is not None and ("siid" not in static_tpl or platform == "button"):
                        static_tpl["siid"] = int(aref.siid)
                        static_tpl["aiid"] = int(aref.aiid)

                    built_entries.append((d, d.key, platform, is_disabled_default, has_value_ref, siid, piid, static_tpl))
                entries = tuple(built_entries)
                if not has_custom_vl and skey is not None:
                    self._shared_row_tpls[skey] = (descs, spec, entries)
                    self._row_tpl_cache[did] = (descs, spec, False, entries)

        out = []
        display_row_fn = self.rt.display_row
        value_fn = self.rt.value
        reg_arg = reg if use_reg else None
        feat_as_cfg = feature_enabled(self.rt, "feature_settings_as_config")
        for d, _uid, platform, _is_disabled_default, has_value_ref, siid, piid, static_tpl in entries:
            eid, disabled = self.resolved_entity_state(did, d, platform, reg_arg)
            row = dict(static_tpl)
            if (
                feat_as_cfg
                and not row.get("entity_category")
                and row.get("settings_group") == "feature"
                and platform not in ("sensor", "binary_sensor", "event")
            ):
                row["entity_category"] = "config"
            if "choices" in static_tpl:
                row["choices"] = list(static_tpl["choices"])
            if "vrange" in static_tpl:
                row["vrange"] = list(static_tpl["vrange"])
            row["entity_id"] = eid
            row["disabled"] = disabled
            if reg_arg is not None and eid:
                with contextlib.suppress(Exception):
                    reg_e = reg_arg.async_get(eid)
                    if reg_e is not None:
                        if getattr(reg_e, "hidden_by", None) is not None:
                            row["hidden"] = True
                        else:
                            row.pop("hidden", None)
            disp = display_row_fn(did, d)
            if disp is not None:
                row["display"] = disp
            if has_value_ref and (eid is None or disabled):
                try:
                    val = value_fn(did, siid, piid)
                except Exception:
                    val = None
                if isinstance(val, (bool, int, float)):
                    row["cur_val"] = val
            out.append(row)
        return out
    def entity_cur_vals(self, did: str, *, _ent_reg: Any = None) -> dict[str, Any]:
        """Return ``{entity_key: cur_val}`` for disabled/hidden entities using cached row templates."""
        cached = self._row_tpl_cache.get(did)
        if cached is None:
            return {}
        entries = cached[3]
        reg = _ent_reg
        if reg is None:
            try:
                from homeassistant.helpers import entity_registry as er

                reg = er.async_get(self.rt.hass)
            except Exception:
                reg = None
        use_reg = bool(reg is not None and callable(getattr(reg, "async_get_entity_id", None)))
        reg_arg = reg if use_reg else None
        value_fn = self.rt.value
        vals: dict[str, Any] = {}
        for d, uid, platform, _is_disabled_default, has_value_ref, siid, piid, _tpl in entries:
            if not has_value_ref:
                continue
            eid, disabled = self.resolved_entity_state(did, d, platform, reg_arg)
            if eid is None or disabled:
                try:
                    val = value_fn(did, siid, piid)
                except Exception:
                    val = None
                if isinstance(val, (bool, int, float)):
                    vals[uid] = val
        return vals
    async def _descriptions(self, did: str) -> list[Any]:
        info = self.rt.hub.device(did)
        spec = self.rt.hub.spec_for(did)
        if spec is None and info is not None:
            spec = await self.rt.hub.ensure_spec(did)
        model = str(getattr(info, "model", "") or "") if info is not None else ""
        is_ir = False
        if model:
            from unihome.core.entities import is_ir_remote_model

            is_ir = bool(is_ir_remote_model(model))
        rt_dict = getattr(self.rt, "__dict__", {})
        hub_dict = getattr(self.rt.hub, "__dict__", {})
        cacheable = (
            info is not None
            and spec is not None
            and bool(model)
            and not is_ir
            and "localize" not in rt_dict
            and "entities" not in hub_dict
        )
        is_zh = str(getattr(self.rt, "language", "") or "").lower().startswith("zh")
        hide_ns = bool(self.rt.option("hide_non_standard", True))
        is_router = ".router." in model.lower() or "minet" in model.lower()
        if cacheable:
            overrides = getattr(self.rt.hub, "overrides", None)
            gw_check = getattr(self.rt, "has_gateway_root", None)
            has_gw = bool(callable(gw_check) and gw_check(did))
            key = (
                id(spec),
                id(overrides),
                model,
                str(getattr(info, "protocol", "") or ""),
                hide_ns,
                str(getattr(self.rt, "language", "") or ""),
                has_gw,
                did.startswith("lumi."),
                did.startswith("blt."),
            )
            hit = self._model_desc_cache.get(key)
            if hit is not None and hit[0] is spec and hit[1] is overrides:
                descs = list(hit[2])
            else:
                inflight = self._model_desc_inflight.get(key)
                if inflight is not None:
                    res = await asyncio.shield(inflight)
                    if res is not None:
                        descs = list(res)
                    else:
                        san = _sanitize_desc_names(
                            await self.rt.localize(did, await self._raw_descriptions(did)),
                            is_zh=is_zh,
                        )
                        descs = _promote_useful_vendor_descs(san, hide_non_standard=hide_ns, is_router=is_router)
                else:
                    fut: asyncio.Future[tuple[Any, ...] | None] = asyncio.get_running_loop().create_future()
                    self._model_desc_inflight[key] = fut
                    try:
                        raw_descs = await self._raw_descriptions(did)
                        localized = _promote_useful_vendor_descs(
                            _sanitize_desc_names(await self.rt.localize(did, raw_descs), is_zh=is_zh),
                            hide_non_standard=hide_ns,
                            is_router=is_router,
                        )
                        frozen = tuple(_freeze_desc(d) for d in localized)
                        self._model_desc_cache[key] = (spec, overrides, frozen)
                        fut.set_result(frozen)
                        descs = list(frozen)
                    except BaseException:
                        if not fut.done():
                            fut.set_result(None)
                        raise
                    finally:
                        self._model_desc_inflight.pop(key, None)
        else:
            descs = _promote_useful_vendor_descs(
                _sanitize_desc_names(await self.rt.localize(did, await self._raw_descriptions(did)), is_zh=is_zh),
                hide_non_standard=hide_ns,
                is_router=is_router,
            )
        descs = _apply_split_names(info, descs)
        return self.rt.apply_display(did, descs)
