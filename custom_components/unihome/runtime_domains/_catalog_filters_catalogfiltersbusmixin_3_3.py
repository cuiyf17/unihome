from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'catalog_filters' == '__init__' else _il.import_module('.catalog_filters', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _CatalogFiltersBusMixinSplitMixin3:
    __slots__ = ()

    def _subscribe_entity(self, ent: Any) -> Callable[[], None]:
        ent_listeners = getattr(self, "_ent_listeners", None)
        if ent_listeners is None:
            ent_listeners = self._ent_listeners = {}
        did = ent.did
        ent_listeners[did] = (*ent_listeners.get(did, ()), ent)
        ent_prop_idx = getattr(self, "_ent_prop_idx", None)
        if ent_prop_idx is None:
            ent_prop_idx = self._ent_prop_idx = {}
        entry = ent_prop_idx.get(did)
        prop_map, wild = entry if entry is not None else ({}, ())
        refs = getattr(ent, "_refs", None) if type(ent)._on_push is _base.rt._BASE_ENTITY_ON_PUSH else None
        if refs is not None:
            for ref in refs:
                cur_b = prop_map.get(ref)
                prop_map[ref] = (*cur_b, ent) if cur_b else (ent,)
        else:
            wild = (*wild, ent)
        ent_prop_idx[did] = (prop_map, wild)
        return _base.rt._EntUnsub(ent_listeners, ent, ent_prop_idx)
    def _notify_props_batch(self, did: str, pairs: Iterable[Any]) -> None:
        if self._stopped or did in self.excluded:
            return
        pair_list = pairs if isinstance(pairs, (list, tuple)) else list(pairs)
        if not pair_list:
            return
        if len(pair_list) == 1 or "_notify" in getattr(self, "__dict__", {}):
            for pair in pair_list:
                self._notify(did, "prop", pair)
            return
        ent_listeners = self._ent_listeners
        ent_prop_idx = getattr(self, "_ent_prop_idx", None)
        idx_entry = ent_prop_idx.get(did) if ent_prop_idx is not None else None
        if idx_entry is not None:
            prop_map, wild = idx_entry
            if prop_map:
                seen_base: set[int] = set()
                for pair in pair_list:
                    for ent in prop_map.get(pair, ()):
                        eid = id(ent)
                        if eid not in seen_base:
                            seen_base.add(eid)
                            try:
                                ent._on_push("prop", pair)
                            except Exception:
                                _base.rt._LOG.exception("entity update failed for %s", did)
            if wild:
                for ent in wild:
                    for pair in pair_list:
                        try:
                            ent._on_push("prop", pair)
                        except Exception:
                            _base.rt._LOG.exception("entity update failed for %s", did)
        elif ent_listeners:
            ecbs = ent_listeners.get(did)
            if ecbs:
                for ent in ecbs:
                    if type(ent)._on_push is _base.rt._BASE_ENTITY_ON_PUSH:
                        refs = ent._refs
                        matched = next((p for p in pair_list if p in refs), None)
                        if matched is not None:
                            try:
                                ent._on_push("prop", matched)
                            except Exception:
                                _base.rt._LOG.exception("entity update failed for %s", did)
                    else:
                        for pair in pair_list:
                            try:
                                ent._on_push("prop", pair)
                            except Exception:
                                _base.rt._LOG.exception("entity update failed for %s", did)
        cbs = self._listeners.get(did)
        if cbs:
            for pair in pair_list:
                for cb in cbs:
                    try:
                        cb("prop", pair)
                    except Exception:
                        _base.rt._LOG.exception("entity update failed for %s", did)
        trigger_dids = getattr(self, "_trigger_dids", None)
        if (
            trigger_dids
            and did in trigger_dids
            and self.hass is not None
            and not getattr(self.hass, "is_stopping", False)
        ):
            sig = f"{DOMAIN}_push_{did}"
            for pair in pair_list:
                with contextlib.suppress(Exception):
                    _base.rt.async_dispatcher_send(self.hass, sig, "prop", pair)
        if self._panel_subs:
            state_only = getattr(self, "_dirty_state_only", None)
            if did not in self._dirty and state_only is not None:
                state_only.add(did)
            self._dirty.add(did)
            if self._flush_handle is None:
                self._flush_handle = self.hass.loop.call_later(PUSH_COALESCE_S, self._flush_panel)
    def _notify(self, did: str, kind: str, payload: Any) -> None:
        if self._stopped or did in self.excluded:
            return
        ent_listeners = self._ent_listeners
        is_prop = kind == "prop" and payload is not None
        ent_prop_idx = getattr(self, "_ent_prop_idx", None)
        idx_entry = ent_prop_idx.get(did) if (is_prop and ent_prop_idx is not None) else None
        if idx_entry is not None:
            prop_map, wild = idx_entry
            for ent in prop_map.get(payload, ()):
                try:
                    ent._on_push(kind, payload)
                except Exception:
                    _base.rt._LOG.exception("entity update failed for %s", did)
            if wild:
                for ent in wild:
                    try:
                        ent._on_push(kind, payload)
                    except Exception:
                        _base.rt._LOG.exception("entity update failed for %s", did)
        elif ent_listeners:
            ecbs = ent_listeners.get(did)
            if ecbs:
                if len(ecbs) == 1:
                    ent = ecbs[0]
                    if not (is_prop and type(ent)._on_push is _base.rt._BASE_ENTITY_ON_PUSH and payload not in ent._refs):
                        try:
                            ent._on_push(kind, payload)
                        except Exception:
                            _base.rt._LOG.exception("entity update failed for %s", did)
                elif is_prop:
                    for ent in ecbs:
                        if type(ent)._on_push is _base.rt._BASE_ENTITY_ON_PUSH and payload not in ent._refs:
                            continue
                        try:
                            ent._on_push(kind, payload)
                        except Exception:
                            _base.rt._LOG.exception("entity update failed for %s", did)
                else:
                    for ent in ecbs:
                        try:
                            ent._on_push(kind, payload)
                        except Exception:
                            _base.rt._LOG.exception("entity update failed for %s", did)
        cbs = self._listeners.get(did)
        if cbs:
            for cb in cbs:
                try:
                    cb(kind, payload)
                except Exception:
                    _base.rt._LOG.exception("entity update failed for %s", did)
        trigger_dids = getattr(self, "_trigger_dids", None)
        if (
            kind in ("event", "prop")
            and trigger_dids
            and did in trigger_dids
            and self.hass is not None
            and not getattr(self.hass, "is_stopping", False)
        ):
            with contextlib.suppress(Exception):
                _base.rt.async_dispatcher_send(self.hass, f"{DOMAIN}_push_{did}", kind, payload)
        if self._panel_subs:
            state_only = getattr(self, "_dirty_state_only", None)
            if kind in ("prop", "avail", "route", "event", "cloud_stat"):
                if did not in self._dirty and state_only is not None:
                    state_only.add(did)
            elif state_only is not None:
                state_only.discard(did)
            self._dirty.add(did)
            if self._flush_handle is None:
                self._flush_handle = self.hass.loop.call_later(PUSH_COALESCE_S, self._flush_panel)
