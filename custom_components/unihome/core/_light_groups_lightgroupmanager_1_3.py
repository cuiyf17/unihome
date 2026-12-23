from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'light_groups' == '__init__' else _il.import_module('.light_groups', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _LightGroupManagerSplitMixin1:
    __slots__ = ()

    def config(self) -> dict[str, dict[str, Any]]:
        return normalize_light_groups(self.runtime.option("light_groups"))
    def attach_light_platform(self, async_add_entities: Callable[[list[Any]], None]) -> None:
        self._light_adder = async_add_entities
        self.sync_entities()
    def apply_options(self) -> None:
        self._last_reg_sync_sig = None
        self.sync_entities()
        self._sync_registries()
        self._last_applied_config = self.config()
    def apply_options_if_needed(self) -> None:
        """Apply light-group options only when config has changed since last application."""
        if self._last_applied_config == self.config():
            return
        self.apply_options()
    def _cancel_hidden_store_retry(self) -> None:
        handle, self._hidden_store_retry_handle = self._hidden_store_retry_handle, None
        if handle is not None:
            with contextlib.suppress(Exception):
                handle.cancel()
    async def async_stop(self) -> None:
        self._stopped = True
        self._cancel_hidden_store_retry()
        self._hidden_store_retry_attempts = 0
        for ent in self._entities.values():
            ent.mark_disabled()
        self._entities.clear()
        self._light_adder = None
        self._last_reg_sync_sig = None
        self._last_applied_config = None
        self._managed_hidden_eids.clear()
        htask, self._hidden_store_task = self._hidden_store_task, None
        if htask is not None and not htask.done():
            htask.cancel()
            with contextlib.suppress(Exception, asyncio.CancelledError):
                await htask
    def sync_entities(self) -> None:
        if self._light_adder is None:
            return
        want = self.config()
        to_add: list[UniHomeLightGroupEntity] = []
        for gid, row in want.items():
            ent = self._entities.get(gid)
            if ent is None:
                ent = UniHomeLightGroupEntity(self.runtime, gid, row)
                self._entities[gid] = ent
                to_add.append(ent)
            else:
                ent.update_group_config(row)
        for gid in [k for k in self._entities if k not in want]:
            ent = self._entities.pop(gid)
            ent.mark_disabled()
            rem = getattr(ent, "async_remove", None)
            if callable(rem) and getattr(ent, "hass", None) is not None and self.hass is not None:
                spawn = getattr(self.hass, "async_create_task", None)
                if callable(spawn):
                    with contextlib.suppress(Exception):
                        spawn(rem(force_remove=True))
        if to_add:
            self._light_adder(to_add)
        self._sync_registries()
        self._last_applied_config = want
    def _expand_group_hidden_entities(
        self,
        direct_eids: set[str],
        *,
        dreg: Any,
        ereg: Any,
        er_mod: Any,
    ) -> set[str]:
        """Expand member entity IDs to include dedicated single-lamp device sibling entities."""
        expanded = set(direct_eids)
        seen_devs: set[str] = set()
        entries_for_dev = getattr(er_mod, "async_entries_for_device", None)
        for eid in list(direct_eids):
            reg_e = ereg.async_get(eid) if hasattr(ereg, "async_get") else None
            dev_id = getattr(reg_e, "device_id", None) if reg_e is not None else None
            if not dev_id or dev_id in seen_devs:
                continue
            seen_devs.add(dev_id)
            dev = dreg.async_get(dev_id) if hasattr(dreg, "async_get") else None
            if dev is None:
                continue
            idents = getattr(dev, "identifiers", ()) or ()
            is_unihome_dev = any(
                isinstance(pair, (tuple, list))
                and len(pair) >= 2
                and pair[0] == DOMAIN
                and not str(pair[1]).startswith("group.uh_")
                for pair in idents
            )
            if not is_unihome_dev or not callable(entries_for_dev):
                continue
            dev_model = str(getattr(dev, "model", "") or "").lower()
            if any(k in dev_model for k in (".bhf_light.", "bath-heater", "bath_heater")):
                continue
            dev_ents = list(entries_for_dev(ereg, dev_id, include_disabled_entities=True))
            ctrl_eids = [
                str(getattr(e, "entity_id", "") or "")
                for e in dev_ents
                if getattr(e, "disabled_by", None) is None
                and getattr(e, "entity_category", None) is None
                and str(getattr(e, "entity_id", "") or "").split(".", 1)[0]
                in (
                    "light",
                    "switch",
                    "climate",
                    "fan",
                    "cover",
                    "humidifier",
                    "water_heater",
                    "vacuum",
                    "lock",
                    "media_player",
                    "valve",
                    "alarm_control_panel",
                )
            ]
            if ctrl_eids and all(ce in direct_eids for ce in ctrl_eids):
                for e in dev_ents:
                    seid = str(getattr(e, "entity_id", "") or "")
                    if seid:
                        expanded.add(seid)
        return expanded
    def _sync_member_hiding(
        self,
        want: Mapping[str, Mapping[str, Any]],
        *,
        dreg: Any,
        ereg: Any,
        er_mod: Any,
        active_lg_eids: set[str],
    ) -> None:
        hider_cls = getattr(er_mod, "RegistryEntryHider", None)
        int_hider = getattr(hider_cls, "INTEGRATION", "integration") if hider_cls is not None else "integration"
        resolve_fn = getattr(er_mod, "async_resolve_entity_id", None)
        direct_wanted: set[str] = set()
        for gid, row in want.items():
            if not row.get("hide_members"):
                continue
            own_eid = str(getattr(self._entities.get(gid), "entity_id", "") or "")
            if not own_eid and hasattr(ereg, "async_get_entity_id"):
                own_eid = str(ereg.async_get_entity_id("light", DOMAIN, f"unihome_lg_{gid}") or "")
            for raw_eid in row.get("entities") or ():
                eid = str(raw_eid or "").strip().lower()
                if not eid:
                    continue
                if callable(resolve_fn):
                    with contextlib.suppress(Exception):
                        resolved = resolve_fn(ereg, eid)
                        if resolved:
                            eid = str(resolved).strip().lower()
                if own_eid and eid == own_eid.lower():
                    continue
                direct_wanted.add(eid)
        wanted_hidden = self._expand_group_hidden_entities(direct_wanted, dreg=dreg, ereg=ereg, er_mod=er_mod)
        entry_id = str(getattr(self.entry, "entry_id", None) or "_default")
        hass_data = getattr(self.hass, "data", None)
        cache_hidden: set[str] = set()
        if isinstance(hass_data, dict):
            hidden_by_entry = hass_data.get(f"{DOMAIN}._lg_hidden")
            if isinstance(hidden_by_entry, Mapping) and isinstance(hidden_by_entry.get(entry_id), (set, list, tuple)):
                cache_hidden = {str(e).strip().lower() for e in hidden_by_entry[entry_id] if e}
        prev_eids = set(self._managed_hidden_eids) | cache_hidden
        if self._last_applied_config:
            prev_direct: set[str] = set()
            for row in self._last_applied_config.values():
                if row.get("hide_members"):
                    for raw_eid in row.get("entities") or ():
                        if raw_eid:
                            prev_direct.add(str(raw_eid).strip().lower())
            if prev_direct:
                prev_eids |= self._expand_group_hidden_entities(prev_direct, dreg=dreg, ereg=ereg, er_mod=er_mod)

        upd_ent = getattr(ereg, "async_update_entity", None)
        if not callable(upd_ent):
            return

        exposed_data = getattr(self.hass, "data", {})
        ee_mod: Any = None
        if isinstance(exposed_data, Mapping) and "homeassistant.exposed_entities" in exposed_data:
            with contextlib.suppress(Exception):
                from homeassistant.components.homeassistant import exposed_entities as ee_mod

        before_managed = set(self._managed_hidden_eids)
        for eid in wanted_hidden:
            reg_e = ereg.async_get(eid) if hasattr(ereg, "async_get") else None
            if reg_e is None:
                continue
            cur_hidden = getattr(reg_e, "hidden_by", None)
            if cur_hidden is None:
                upd_ent(eid, hidden_by=int_hider)
                cur_hidden = int_hider
            if cur_hidden == int_hider or str(cur_hidden) == str(int_hider):
                self._managed_hidden_eids.add(eid)
            if ee_mod is not None:
                for assistant in _EXPOSE_ASSISTANTS:
                    with contextlib.suppress(Exception):
                        if ee_mod.async_should_expose(self.hass, assistant, eid):
                            ee_mod.async_expose_entity(self.hass, assistant, eid, False)

        for eid in (prev_eids - wanted_hidden) | (active_lg_eids - wanted_hidden):
            reg_e = ereg.async_get(eid) if hasattr(ereg, "async_get") else None
            if reg_e is not None:
                cur_hidden = getattr(reg_e, "hidden_by", None)
                if cur_hidden == int_hider or str(cur_hidden) == str(int_hider):
                    upd_ent(eid, hidden_by=None)
            self._managed_hidden_eids.discard(eid)
        if isinstance(hass_data, dict):
            hass_data.setdefault(f"{DOMAIN}._lg_hidden", {})[entry_id] = set(self._managed_hidden_eids)
        self._schedule_hidden_store_sync(
            entry_id=entry_id,
            wanted_hidden=wanted_hidden,
            changed=(self._managed_hidden_eids != before_managed or bool(cache_hidden - wanted_hidden)),
        )
    def _get_hidden_store(self, entry_id: str) -> Any:
        if self._hidden_store is not None:
            return self._hidden_store
        if self.hass is None:
            return None
        try:
            from homeassistant.helpers.storage import Store

            try:
                self._hidden_store = Store(self.hass, 1, f"{DOMAIN}.{entry_id}.lg_hidden", private=True)
            except TypeError:
                self._hidden_store = Store(self.hass, 1, f"{DOMAIN}.{entry_id}.lg_hidden")
        except Exception:
            return None
        return self._hidden_store
    def _schedule_hidden_store_retry(self, *, entry_id: str, delay_s: float) -> None:
        self._cancel_hidden_store_retry()
        if self.hass is None or getattr(self.runtime, "_stopped", False) or getattr(self, "_stopped", False):
            return
        loop = getattr(self.hass, "loop", None)
        if loop is None:
            with contextlib.suppress(RuntimeError):
                loop = asyncio.get_running_loop()
        if loop is None or not callable(getattr(loop, "call_later", None)):
            return

        def _retry() -> None:
            self._hidden_store_retry_handle = None
            if self.hass is None or getattr(self.runtime, "_stopped", False) or getattr(self, "_stopped", False):
                return
            self._schedule_hidden_store_sync(
                entry_id=entry_id,
                wanted_hidden=self._latest_wanted_hidden,
                changed=False,
                _from_retry=True,
            )

        with contextlib.suppress(Exception):
            self._hidden_store_retry_handle = loop.call_later(delay_s, _retry)
    def _schedule_hidden_store_sync(
        self, *, entry_id: str, wanted_hidden: set[str], changed: bool, _from_retry: bool = False
    ) -> None:
        if self.hass is None or getattr(self.runtime, "_stopped", False) or getattr(self, "_stopped", False):
            self._cancel_hidden_store_retry()
            return
        self._latest_wanted_hidden = set(wanted_hidden)
        if changed:
            self._hidden_store_dirty = True
            self._hidden_store_retry_attempts = 0
            self._cancel_hidden_store_retry()
        if self._hidden_store_loaded and not changed and not self._hidden_store_dirty:
            return
        if not changed and not _from_retry and (
            self._hidden_store_retry_handle is not None or self._hidden_store_retry_attempts >= 5
        ):
            return
        spawn = getattr(self.hass, "async_create_task", None)
        if not callable(spawn):
            return
        if self._hidden_store_task is not None and not self._hidden_store_task.done():
            return

        async def _sync_store() -> None:
            lock = getattr(self, "_hidden_store_lock", None)
            if lock is None:
                lock = self._hidden_store_lock = asyncio.Lock()
            save_failed = False
            try:
                async with lock:
                    st = self._get_hidden_store(entry_id)
                    if st is None:
                        save_failed = True
                        return
                    if not self._hidden_store_loaded:
                        raw = None
                        with contextlib.suppress(Exception):
                            raw = await st.async_load()
                        self._hidden_store_loaded = True
                        if isinstance(raw, Mapping) and isinstance(raw.get("hidden"), (list, tuple)):
                            persisted = {str(e).strip().lower() for e in raw["hidden"] if e}
                            orphan = persisted - self._latest_wanted_hidden
                            if orphan and not getattr(self.runtime, "_stopped", False) and not getattr(self, "_stopped", False):
                                with contextlib.suppress(Exception):
                                    from homeassistant.helpers import entity_registry as er

                                    ereg = er.async_get(self.hass)
                                    hider_cls = getattr(er, "RegistryEntryHider", None)
                                    int_hider = (
                                        getattr(hider_cls, "INTEGRATION", "integration")
                                        if hider_cls is not None
                                        else "integration"
                                    )
                                    upd_ent = getattr(ereg, "async_update_entity", None)
                                    if callable(upd_ent):
                                        for eid in orphan:
                                            reg_e = ereg.async_get(eid) if hasattr(ereg, "async_get") else None
                                            cur_hidden = getattr(reg_e, "hidden_by", None) if reg_e is not None else None
                                            if cur_hidden == int_hider or str(cur_hidden) == str(int_hider):
                                                upd_ent(eid, hidden_by=None)
                        self._hidden_store_dirty = True
                    while (
                        self._hidden_store_dirty
                        and not getattr(self.runtime, "_stopped", False)
                        and not getattr(self, "_stopped", False)
                    ):
                        self._hidden_store_dirty = False
                        cur_list = sorted(self._managed_hidden_eids)
                        try:
                            await st.async_save({"hidden": cur_list})
                        except Exception:
                            self._hidden_store_dirty = True
                            save_failed = True
                            break
                        self._hidden_store_retry_attempts = 0
                        self._cancel_hidden_store_retry()
            finally:
                self._hidden_store_task = None
                stopped = bool(getattr(self.runtime, "_stopped", False) or getattr(self, "_stopped", False))
                if stopped:
                    self._cancel_hidden_store_retry()
                elif self._hidden_store_dirty:
                    if save_failed:
                        attempt = self._hidden_store_retry_attempts + 1
                        if attempt <= 5:
                            self._hidden_store_retry_attempts = attempt
                            self._schedule_hidden_store_retry(
                                entry_id=entry_id,
                                delay_s=min(60.0, 2.0 ** attempt),
                            )
                    elif callable(getattr(self.hass, "async_create_task", None)):
                        with contextlib.suppress(Exception):
                            t2 = self.hass.async_create_task(_sync_store())
                            if isinstance(t2, asyncio.Task):
                                self._hidden_store_task = t2

        with contextlib.suppress(Exception):
            t = spawn(_sync_store())
            if isinstance(t, asyncio.Task):
                self._hidden_store_task = t
    def _sync_registries(self) -> None:
        if self.hass is None or getattr(self.runtime, "_stopped", False):
            return
        want = self.config()
        entry_id = getattr(self.entry, "entry_id", None)
        sig = (
            entry_id,
            tuple(
                (
                    gid,
                    row["name"],
                    row["room"],
                    tuple(row["entities"]),
                    bool(row.get("sync_on_off", False)),
                    bool(row.get("hide_members", False)),
                )
                for gid, row in sorted(want.items())
            ),
        )
        if sig == self._last_reg_sync_sig:
            return
        try:
            from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

            dreg = dr.async_get(self.hass)
            ereg = er.async_get(self.hass)
            areg = ar.async_get(self.hass)
            valid_uids = {f"unihome_lg_{gid}" for gid in want}
            valid_dev_idents = {f"group.uh_{gid}" for gid in want}

            ent_for_entry = getattr(er, "async_entries_for_config_entry", None)
            ent_entries = (
                list(ent_for_entry(ereg, entry_id))
                if callable(ent_for_entry) and entry_id
                else list(iter_entity_entries(ereg))
            )
            active_lg_eids: set[str] = set()
            for reg_e in ent_entries:
                if getattr(reg_e, "platform", "") != DOMAIN:
                    continue
                if entry_id and getattr(reg_e, "config_entry_id", None) != entry_id:
                    continue
                uid = str(getattr(reg_e, "unique_id", "") or "")
                if uid.startswith("unihome_lg_"):
                    if uid not in valid_uids:
                        ereg.async_remove(reg_e.entity_id)
                    elif getattr(reg_e, "entity_id", None):
                        active_lg_eids.add(str(reg_e.entity_id).lower())

            dev_for_entry = getattr(dr, "async_entries_for_config_entry", None)
            dev_entries = (
                list(dev_for_entry(dreg, entry_id))
                if callable(dev_for_entry) and entry_id
                else list(iter_device_entries(dreg))
            )
            rm_dev = getattr(dreg, "async_remove_device", None)
            for dev in dev_entries:
                for ns, ident in iter_pairs(getattr(dev, "identifiers", ())):
                    if ns == DOMAIN and ident.startswith("group.uh_"):
                        if ident not in valid_dev_idents and callable(rm_dev):
                            rm_dev(dev.id)
                        break

            upd_dev = getattr(dreg, "async_update_device", None)
            area_map = {
                str(getattr(aobj, "name", "") or "").strip(): str(aid)
                for aid, aobj in (getattr(areg, "areas", None) or {}).items()
                if str(getattr(aobj, "name", "") or "").strip()
            }
            for gid, row in want.items():
                dev = get_device_by_did(dreg, f"group.uh_{gid}", entry_id)
                if dev is not None and callable(upd_dev):
                    kwargs: dict[str, Any] = {}
                    want_name = str(row.get("name") or gid)
                    if getattr(dev, "name", None) != want_name:
                        kwargs["name"] = want_name
                    want_area = area_map.get(str(row.get("room") or "").strip())
                    if want_area and getattr(dev, "area_id", None) != want_area:
                        kwargs["area_id"] = want_area
                    if kwargs:
                        upd_dev(dev.id, **kwargs)
            self._sync_member_hiding(
                want,
                dreg=dreg,
                ereg=ereg,
                er_mod=er,
                active_lg_eids=active_lg_eids,
            )
            self._last_reg_sync_sig = sig
        except Exception:
            self._last_reg_sync_sig = None
            _LOG.debug("light group registry sync deferred", exc_info=True)
    def resolve_members_meta_map(
        self,
        entities: Sequence[str],
        *,
        explicit_dids: Sequence[str] = (),
        explicit_did_map: Mapping[str, str] | None = None,
    ) -> tuple[list[str], dict[str, str], str, str]:
        """Resolve explicit ``entity_id -> did`` bindings plus inferred ``(room, home)``."""
        norm_entities = _norm_entity_list(entities)
        want_eids = set(norm_entities)
        raw_explicit_dids = [str(x or "").strip()[:128] for x in explicit_dids]
        explicit_map = _norm_member_did_map(explicit_did_map, norm_entities)
        rooms: set[str] = set()
        homes: set[str] = set()

        eid_to_did: dict[str, str] = {}
        eid_area_room: dict[str, str] = {}
        dreg = areg = None
        rt_mgr = getattr(self.runtime, "manager", None)
        for did, ent in (getattr(rt_mgr, "entities", None) or {}).items():
            eid = str(getattr(ent, "entity_id", "") or "").strip().lower()
            if eid and eid in want_eids:
                eid_to_did[eid] = str(did)
        for ent in (getattr(rt_mgr, "objects", None) or {}).values():
            eid = str(getattr(ent, "entity_id", "") or "").strip().lower()
            edid = str(getattr(ent, "did", "") or "").strip()
            if eid and edid and eid in want_eids:
                eid_to_did[eid] = edid
        if self.hass is not None:
            with contextlib.suppress(Exception):
                from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

                ereg = er.async_get(self.hass)
                dreg = dr.async_get(self.hass)
                areg = ar.async_get(self.hass)
                area_map = {
                    str(aid): str(getattr(aobj, "name", "") or "").strip()
                    for aid, aobj in (getattr(areg, "areas", None) or {}).items()
                    if str(getattr(aobj, "name", "") or "").strip()
                }
                for eid in want_eids:
                    reg_e = ereg.async_get(eid)
                    if reg_e is None:
                        continue
                    dev = dreg.async_get(reg_e.device_id) if getattr(reg_e, "device_id", None) else None
                    aid = str(getattr(reg_e, "area_id", None) or getattr(dev, "area_id", None) or "")
                    if aid and aid in area_map:
                        eid_area_room[eid] = area_map[aid]
                    if eid in eid_to_did or dev is None:
                        continue
                    for ns, ident in iter_pairs(getattr(dev, "identifiers", ())):
                        if ns == DOMAIN and ident:
                            eid_to_did[eid] = ident
                            break
                    else:
                        eid_to_did[eid] = f"ha_{dev.id}"

        hub_devs = getattr(getattr(self.runtime, "hub", None), "devices", None) or {}
        room_of_fn = None
        with contextlib.suppress(Exception):
            from ..runtime import room_of as room_of_fn
        reg_name_room_fn = getattr(self.runtime, "_reg_name_and_room", None)
        batch_home_fn = getattr(self.runtime, "resolve_devices_home_batch", None)
        home_fn = getattr(self.runtime, "resolve_device_home_for_did", None)

        use_positional = len(raw_explicit_dids) == len(norm_entities)
        did_map: dict[str, str] = {}
        dids: list[str] = []
        seen_dids: set[str] = set()
        member_queries: list[tuple[str, str | None]] = []
        for idx, eid in enumerate(norm_entities):
            mdid = eid_to_did.get(eid, "")
            if not mdid and eid in explicit_map:
                mdid = explicit_map[eid]
            if not mdid and use_positional:
                mdid = raw_explicit_dids[idx]
            if mdid:
                did_map[eid] = mdid
                if mdid not in seen_dids:
                    seen_dids.add(mdid)
                    dids.append(mdid)
            rm_val = eid_area_room.get(eid, "")
            if not rm_val and mdid and mdid in hub_devs:
                info = hub_devs[mdid]
                if callable(reg_name_room_fn):
                    with contextlib.suppress(Exception):
                        rm_val = str(
                            reg_name_room_fn(mdid, info, _dev_reg=dreg, _area_reg=areg)[1] or ""
                        ).strip()
                if not rm_val and callable(room_of_fn):
                    rm_val = str(room_of_fn(info) or "").strip()
            if rm_val:
                rooms.add(rm_val)
            member_queries.append((mdid, rm_val or None))

        if callable(batch_home_fn):
            for hm_val in batch_home_fn(member_queries):
                hm_s = str(hm_val or "").strip()
                if hm_s:
                    homes.add(hm_s)
        elif callable(home_fn):
            for mdid, rm_opt in member_queries:
                if mdid or rm_opt:
                    hm_val = str(home_fn(mdid, room=rm_opt) or "").strip()
                    if hm_val:
                        homes.add(hm_val)

        inferred_room = next(iter(rooms)) if len(rooms) == 1 else ""
        inferred_home = next(iter(homes)) if len(homes) == 1 else ""
        return dids, did_map, inferred_room, inferred_home
    def resolve_members_meta(
        self,
        entities: Sequence[str],
        *,
        explicit_dids: Sequence[str] = (),
        explicit_did_map: Mapping[str, str] | None = None,
    ) -> tuple[list[str], str, str]:
        """Resolve member DIDs plus unambiguous inferred ``(room, home)`` from member entities."""
        dids, _did_map, inferred_room, inferred_home = self.resolve_members_meta_map(
            entities, explicit_dids=explicit_dids, explicit_did_map=explicit_did_map
        )
        return dids, inferred_room, inferred_home
