from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'esphome' == '__init__' else _il.import_module('.esphome', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EspHomeHaBridgeSplitMixin1:
    __slots__ = ()

    @property
    def bridge_id(self) -> str:
        return "esphome"
    @property
    def is_bridge_running(self) -> bool:
        return self._unsub_state is not None
    def _subscribe_entry_changed(self) -> Callable[[], None] | None:
        hass = getattr(self._rt, "hass", None)
        if hass is None:
            return None
        try:
            from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED
            from homeassistant.helpers.dispatcher import async_dispatcher_connect
        except ImportError:
            return None
        try:
            return async_dispatcher_connect(
                hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._on_config_entry_changed
            )
        except Exception:
            return None
    @callback
    def _on_config_entry_changed(self, _change: Any, entry: Any) -> None:
        if getattr(entry, "domain", None) != "esphome":
            return
        eid = str(getattr(entry, "entry_id", "") or "").strip()
        if not eid:
            return
        is_disabled_or_removed = (
            getattr(entry, "disabled_by", None) is not None
            or getattr(entry, "source", None) == "ignore"
            or str(getattr(_change, "value", _change) or "").lower() in ("remove", "removed")
        )
        any_matched = False
        for node_id in self._manager.node_ids():
            spec = self._manager.get_spec(node_id)
            if spec is None:
                continue
            dinfo = _mgr_device_info(self._manager, node_id)
            spec_hex = _clean_hex_mac(spec.mac or str(dinfo.get("mac_address") or ""))
            spec_host = _util.norm_host(getattr(spec, "host", ""))
            spec_names = _entry_name_variants(
                node_id,
                getattr(spec, "name", ""),
                getattr(spec, "friendly_name", ""),
            )
            matched = (
                str(getattr(spec, "ha_entry_id", "") or "").strip() == eid
                or _official_entry_matches(entry, spec_host, spec_hex, spec_names)
            )
            if matched:
                any_matched = True
                if not getattr(spec, "ha_entry_id", ""):
                    spec.ha_entry_id = eid
                self._cleaned_dup_nodes.discard(node_id)
                if not self._owned_by_active_official_esphome(spec):
                    if hasattr(spec, "official_active"):
                        spec.official_active = False
                    if _entry_state_str(entry) in _UNLOADING_ENTRY_STATES and self._schedule_disable_handover(
                        entry, node_id
                    ):
                        continue
                    self.sync_node_entities(node_id)
                    self._maybe_start_persistent(node_id)
                else:
                    if hasattr(spec, "official_active"):
                        spec.official_active = True
                    self._cancel_disable_handover(node_id)
                    self._cleanup_stale_duplicate_entities(node_id, spec)
                    if self._manager is not None and hasattr(self._manager, "disconnect"):
                        if self.is_node_connected(node_id) or getattr(self._manager, "persistent", False):
                            self._track_bg_task(
                                _schedule_hass_task(
                                    getattr(self._rt, "hass", None),
                                    lambda nid=node_id: self._manager.disconnect(nid),
                                )
                            )
        if is_disabled_or_removed and not any_matched:
            self.reclaim_suffixed_entities()
            if _entry_state_str(entry) in _UNLOADING_ENTRY_STATES:
                self.schedule_reclaim_suffixed()
    def _cancel_disable_handover(self, node_id: str) -> None:
        task = self._handover_tasks.pop(node_id, None)
        if task is not None and not task.done():
            task.cancel()
    def _schedule_disable_handover(self, entry: Any, node_id: str) -> bool:
        hass = getattr(self._rt, "hass", None)
        existing = self._handover_tasks.get(node_id)
        if existing is not None and not existing.done():
            return True
        task = _schedule_hass_task(hass, lambda: self._async_disable_handover(entry, node_id))
        if task is None:
            return False
        self._handover_tasks[node_id] = task

        def _done(_t: Any) -> None:
            if self._handover_tasks.get(node_id) is task:
                self._handover_tasks.pop(node_id, None)

        add_done = getattr(task, "add_done_callback", None)
        if callable(add_done):
            add_done(_done)
        return True
    def _track_bg_task(self, task: Any) -> Any:
        if task is not None:
            self._bg_tasks.add(task)
            add_done = getattr(task, "add_done_callback", None)
            if callable(add_done):
                add_done(self._bg_tasks.discard)
        return task
    def _maybe_start_persistent(self, node_id: str) -> None:
        hass = getattr(self._rt, "hass", None)
        create_task = getattr(hass, "async_create_task", None) if hass is not None else None
        start_p = getattr(self._manager, "start_persistent", None)
        if (
            not self.is_node_connected(node_id)
            and getattr(self._manager, "persistent", False)
            and callable(create_task)
            and callable(start_p)
        ):
            self._track_bg_task(create_task(start_p()))
    async def _async_disable_handover(self, entry: Any, node_id: str) -> None:
        await asyncio.sleep(0)
        for _ in range(200):
            if _entry_state_str(entry) not in _UNLOADING_ENTRY_STATES:
                break
            await asyncio.sleep(0.025)
        await asyncio.sleep(0)
        spec = self._manager.get_spec(node_id)
        if spec is None or self._owned_by_active_official_esphome(spec):
            return
        self.sync_node_entities(node_id, _defer_unloading=False)
        self.reclaim_suffixed_entities()
        self._maybe_start_persistent(node_id)
    def _find_matching_official_entry(self, spec: Any, dinfo: Mapping[str, Any] | None = None) -> Any:
        hass = getattr(self._rt, "hass", None)
        if hass is None or spec is None:
            return None
        ha_entry_id = str(getattr(spec, "ha_entry_id", "") or "").strip()
        if ha_entry_id:
            ent = _get_config_entry(hass, ha_entry_id)
            if ent is not None:
                return ent
        ce = getattr(hass, "config_entries", None)
        entries_fn = getattr(ce, "async_entries", None) if ce is not None else None
        if not callable(entries_fn):
            return None
        spec_host = _util.norm_host(getattr(spec, "host", ""))
        spec_hex = _clean_hex_mac(
            (getattr(spec, "mac", "") or "") or str((dinfo or {}).get("mac_address") or "")
        )
        spec_names = _entry_name_variants(
            getattr(spec, "node_id", ""),
            getattr(spec, "name", ""),
            getattr(spec, "friendly_name", ""),
            (dinfo or {}).get("name", ""),
            (dinfo or {}).get("friendly_name", ""),
        )
        try:
            esp_entries = entries_fn("esphome") or ()
        except Exception:
            return None
        for entry in esp_entries:
            if _official_entry_matches(entry, spec_host, spec_hex, spec_names):
                return entry
        return None
    def _has_unloading_disabled_official_entry(
        self, node_id: str, spec: Any, dinfo: Mapping[str, Any] | None = None
    ) -> bool:
        entry = self._find_matching_official_entry(spec, dinfo)
        if entry is None:
            return False
        if getattr(entry, "disabled_by", None) is None and getattr(entry, "source", None) != "ignore":
            return False
        if _entry_state_str(entry) not in _UNLOADING_ENTRY_STATES:
            return False
        return self._schedule_disable_handover(entry, node_id)
    @staticmethod
    def _suffixed_esphome_entries(
        ent_reg: Any,
        domain: str | None,
        *,
        entry_id: str | None = None,
    ) -> list[tuple[Any, str, str, str]]:
        dom_prefix = f"{domain}." if domain else None
        matches: list[tuple[Any, str, str, str]] = []
        ent_items = getattr(ent_reg, "entities", None)
        if entry_id and ent_items is not None and hasattr(ent_items, "get_entries_for_config_entry_id"):
            from homeassistant.helpers import entity_registry as er

            entries_iter = er.async_entries_for_config_entry(ent_reg, entry_id)
        else:
            entries_iter = _util.iter_entity_entries(ent_reg)
        for ent_entry in entries_iter:
            if getattr(ent_entry, "platform", None) != DOMAIN:
                continue
            uid = str(getattr(ent_entry, "unique_id", "") or "")
            if not uid.startswith("esphome:"):
                continue
            eid = str(getattr(ent_entry, "entity_id", "") or "")
            if dom_prefix and not eid.startswith(dom_prefix):
                continue
            m_num = _ESP_SUFFIX_RE.match(eid)
            if not m_num:
                continue
            base_eid = m_num.group(1)
            uid_name = uid.split(":", 3)[-1] if uid.count(":") >= 3 else ""
            if not _looks_like_collision_suffix(
                eid, base_eid, m_num.group(2), uid_name, getattr(ent_entry, "original_name", None)
            ):
                continue
            matches.append((ent_entry, uid, eid, base_eid))
        return matches
    def schedule_reclaim_suffixed(self, domain: str | None = None) -> None:
        hass = getattr(self._rt, "hass", None)
        if hass is None:
            return
        self._reclaim_dirty = True
        existing = self._reclaim_task
        if existing is not None and not existing.done():
            return
        task = _schedule_hass_task(hass, self._async_reclaim_suffixed)
        if task is None:
            return
        self._reclaim_task = task

        def _done(_t: Any) -> None:
            if self._reclaim_task is task:
                self._reclaim_task = None

        add_done = getattr(task, "add_done_callback", None)
        if callable(add_done):
            add_done(_done)
    async def _async_reclaim_suffixed(self) -> None:
        await asyncio.sleep(0)
        self._reclaim_dirty = False
        pending = self._reclaim_suffixed_step()
        for _ in range(25):
            if not self._reclaim_dirty and not pending:
                break
            await asyncio.sleep(0.05)
            self._reclaim_dirty = False
            pending = self._reclaim_suffixed_step()
    @property
    def manager(self) -> EspHomeManager:
        return self._manager
    @property
    def latest_cli_version(self) -> str:
        return self._latest_cli_version
    def is_node_connected(self, node_id: str) -> bool:
        nodes = getattr(self._manager, "_nodes", None)
        if isinstance(nodes, Mapping):
            rec = nodes.get(node_id)
            if rec is None or not getattr(rec, "connected", False):
                return False
            return getattr(rec, "client", None) is not None if hasattr(rec, "client") else True
        is_conn = getattr(self._manager, "is_connected", None)
        if callable(is_conn):
            return bool(is_conn(node_id))
        try:
            snap = self._manager.snapshot_node(node_id)
            return bool(snap.get("connected"))
        except KeyError:
            return False
    def build_device_info(self, node_id: str, mac: str) -> DeviceInfo:
        cache_key = (node_id, mac.upper())
        spec = self._manager.get_spec(node_id)
        dinfo = _mgr_device_info(self._manager, node_id)
        clean_mac = (mac or (spec.mac if spec else "") or str(dinfo.get("mac_address") or "")).strip().upper()
        name = (
            str(dinfo.get("friendly_name") or "").strip()
            or (spec.friendly_name if spec else "")
            or (spec.name if spec else node_id)
        )
        mfr = str(dinfo.get("manufacturer") or "Espressif / ESPHome")
        model = str(dinfo.get("model") or (spec.project if spec else "") or "ESPHome Node")
        bt_mac = str(dinfo.get("bluetooth_mac_address") or "").strip().upper()
        sw = str(dinfo.get("esphome_version") or "").strip()
        host_url = f"http://{spec.host}" if spec is not None and spec.host and not is_fake_ip(spec.host) else ""
        area = str(dinfo["suggested_area"]) if dinfo.get("suggested_area") else ""
        meta_sig = (clean_mac, name, mfr, model, bt_mac, sw, host_url, area)
        cached = self._device_info_cache.get(cache_key)
        if isinstance(cached, tuple) and len(cached) == 2 and cached[0] == meta_sig:
            return cached[1]
        kw: dict[str, Any] = {
            "identifiers": {(DOMAIN, f"esphome:{clean_mac}" if clean_mac else f"esphome:{node_id}")},
            "name": name,
            "manufacturer": mfr,
            "model": model,
        }
        conns: set[tuple[str, str]] = set()
        if len(clean_mac) == 17 and clean_mac.count(":") == 5:
            conns.add(("mac", clean_mac.lower()))
        if len(bt_mac) == 17 and bt_mac.count(":") == 5:
            conns.add(("bluetooth", bt_mac.lower()))
        if conns:
            kw["connections"] = conns
        if sw:
            kw["sw_version"] = sw
        if host_url:
            kw["configuration_url"] = host_url
        if area:
            kw["suggested_area"] = area
        info = DeviceInfo(**kw)
        self._device_info_cache[cache_key] = (meta_sig, info)
        return info
    async def async_refresh_versions(self, force: bool = False) -> None:
        if hasattr(self._rt, "is_esphome_enabled") and not self._rt.is_esphome_enabled():
            return
        try:
            vers = await get_esphome_versions(force=force)
            self._latest_cli_version = str(vers.get("cli_version") or "")
            for ent in list(self._update_entities.values()):
                ent.notify_state()
        except Exception as err:
            _LOG.debug("ESPHome version check failed: %s", err)
    def on_entity_removed(self, ent: Entity) -> None:
        """Detach a removed or integration-disabled HA entity from bridge caches."""
        uid = str(getattr(ent, "unique_id", "") or "")
        if uid:
            self._added_uids.discard(uid)
        node_id = str(getattr(ent, "_node_id", "") or "")
        if node_id:
            if self._update_entities.get(node_id) is ent:
                self._update_entities.pop(node_id, None)
            key = getattr(ent, "_key", None)
            if isinstance(key, int) and self._entities_by_key.get((node_id, key)) is ent:
                self._entities_by_key.pop((node_id, key), None)
            node_ents = self._entities_by_node.get(node_id)
            if node_ents:
                self._entities_by_node[node_id] = [e for e in node_ents if e is not ent]
    def register_platform(self, domain: str, async_add_entities: Callable[[list[Entity]], None]) -> None:
        """Register an entity adder for *domain* and flush any already-known nodes."""
        self._adders[domain] = async_add_entities
        if not self._startup_reclaimed:
            self._startup_reclaimed = True
            self.reclaim_suffixed_entities()
        for node_id in self._manager.node_ids():
            self.sync_node_entities(node_id, only_domain=domain, _reclaim_suffix=False)
    def _owned_by_active_official_esphome(self, spec: Any) -> bool:
        """Return True if an enabled official HA ``esphome`` entry owns this node (avoid duplicate entities)."""
        rt = self._rt
        opt_fn = getattr(rt, "option", None)
        esp_opt = opt_fn("esphome") if callable(opt_fn) else None
        if isinstance(esp_opt, dict) and esp_opt.get("duplicate_active"):
            return False
        ha_entry_id = str(getattr(spec, "ha_entry_id", "") or "").strip() if spec is not None else ""
        if not ha_entry_id:
            return False
        hass = getattr(rt, "hass", None)
        entry = _get_config_entry(hass, ha_entry_id)
        if entry is None:
            return False
        return getattr(entry, "disabled_by", None) is None and getattr(entry, "source", None) != "ignore"
    def _cleanup_stale_duplicate_entities(self, node_id: str, spec: Any) -> int:
        """Remove UniHome-owned ``esphome:{MAC}:*`` entities and clear node cache for clean re-enable."""
        if node_id in self._cleaned_dup_nodes:
            return 0
        self._cleaned_dup_nodes.add(node_id)
        hass = getattr(self._rt, "hass", None)
        dinfo = _mgr_device_info(self._manager, node_id)
        mac = ((spec.mac if spec else "") or str(dinfo.get("mac_address") or "") or node_id).strip().upper()
        prefix = f"ESPHOME:{mac}:"

        old_ents = self._entities_by_node.pop(node_id, [])
        old_upd = self._update_entities.pop(node_id, None)
        for key_tup in [kt for kt in self._entities_by_key if kt[0] == node_id]:
            self._entities_by_key.pop(key_tup, None)
        mem_items = list(old_ents)
        if old_upd is not None and old_upd not in mem_items:
            mem_items.append(old_upd)
        for mem_ent in mem_items:
            uid = str(getattr(mem_ent, "unique_id", "") or "")
            if uid:
                self._added_uids.discard(uid)
            eid = str(getattr(mem_ent, "entity_id", "") or "")
            if eid:
                _remove_hass_state(hass, eid)
            if getattr(mem_ent, "hass", None) is not None and callable(getattr(mem_ent, "async_remove", None)):
                _schedule_hass_task(hass, lambda e=mem_ent: e.async_remove())
        for uid in [u for u in self._added_uids if u.upper().startswith(prefix)]:
            self._added_uids.discard(uid)

        if hass is None or not mac:
            return 0
        unihome_entry_id = str(getattr(getattr(self._rt, "entry", None), "entry_id", "") or "").strip()
        try:
            from homeassistant.helpers import device_registry as dr, entity_registry as er

            ent_reg = er.async_get(hass)
        except Exception:
            return 0

        removed = 0
        ent_items = getattr(ent_reg, "entities", None)
        if unihome_entry_id and ent_items is not None and hasattr(ent_items, "get_entries_for_config_entry_id"):
            entries_iter = er.async_entries_for_config_entry(ent_reg, unihome_entry_id)
        else:
            entries_iter = list(_util.iter_entity_entries(ent_reg))
        for ent in entries_iter:
            raw_uid = str(getattr(ent, "unique_id", "") or "")
            uid = raw_uid.upper()
            if not uid.startswith(prefix):
                continue
            if getattr(ent, "platform", None) == DOMAIN or (
                unihome_entry_id and getattr(ent, "config_entry_id", None) == unihome_entry_id
            ):
                try:
                    eid = str(getattr(ent, "entity_id", "") or "")
                    dom = str(getattr(ent, "domain", "") or eid.partition(".")[0])
                    ent_reg.async_remove(eid)
                    _remove_hass_state(hass, eid)
                    if dom and raw_uid and _ESP_SUFFIX_RE.match(eid):
                        _purge_stale_tombstone(ent_reg, dom, raw_uid)
                    removed += 1
                except Exception:
                    pass

        upd_fn = getattr(ent_reg, "async_update_entity", None)
        if callable(upd_fn):
            for ent in _collect_official_esphome_entries(hass, ent_reg, mac, spec, disabled_only=False):
                cur_eid = str(getattr(ent, "entity_id", "") or "")
                m = _ESP_BACKUP_RE.match(cur_eid)
                if not m:
                    continue
                orig_eid = m.group(1)
                if (
                    orig_eid
                    and cur_eid != orig_eid
                    and _util.get_entity_entry(ent_reg, orig_eid) is None
                    and _is_eid_available(hass, orig_eid)
                ):
                    with contextlib.suppress(Exception):
                        upd_fn(cur_eid, new_entity_id=orig_eid)

        if removed > 0:
            try:
                dev_reg = dr.async_get(hass)
                target_ident = (DOMAIN, f"esphome:{mac}")
                if callable(getattr(dev_reg, "async_get_devices", None)) or callable(
                    getattr(dev_reg, "async_get_device", None)
                ):
                    d = _util.get_device(dev_reg, identifiers={target_ident})
                    cand_devs = [d] if d is not None else []
                else:
                    cand_devs = [
                        d
                        for d in _util.iter_device_entries(dev_reg)
                        if target_ident in (getattr(d, "identifiers", None) or ())
                    ]
                for dev in cand_devs:
                    cfg_entries = set(_util.device_config_entry_ids(dev))
                    if cfg_entries and (not unihome_entry_id or cfg_entries != {unihome_entry_id}):
                        continue
                    rem_ents = er.async_entries_for_device(ent_reg, dev.id, include_disabled_entities=True)
                    if not rem_ents:
                        dev_reg.async_remove_device(dev.id)
            except Exception:
                pass
        return removed
    def cleanup_removed_node(self, node_id: str, spec: Any = None) -> int:
        """Remove UniHome-owned HA entities, states, and empty device for a deleted ESPHome node."""
        self._cleaned_dup_nodes.discard(node_id)
        old_ents = self._entities_by_node.pop(node_id, [])
        old_upd = self._update_entities.pop(node_id, None)
        for key_tup in [kt for kt in self._entities_by_key if kt[0] == node_id]:
            self._entities_by_key.pop(key_tup, None)
        mem_items = list(old_ents)
        if old_upd is not None and old_upd not in mem_items:
            mem_items.append(old_upd)

        hass = getattr(self._rt, "hass", None)
        dinfo = _mgr_device_info(self._manager, node_id)
        raw_mac = ((getattr(spec, "mac", "") if spec else "") or str(dinfo.get("mac_address") or "")).strip().upper()
        raw_nid = str(node_id or "").strip()
        key_tokens: list[str] = []
        for tok in (raw_mac, raw_nid.upper()):
            if tok and tok not in key_tokens:
                key_tokens.append(tok)
        prefixes = tuple(f"ESPHOME:{tok}:" for tok in key_tokens)

        for mem_ent in mem_items:
            uid = str(getattr(mem_ent, "unique_id", "") or "")
            if uid:
                self._added_uids.discard(uid)
            eid = str(getattr(mem_ent, "entity_id", "") or "")
            if eid:
                _remove_hass_state(hass, eid)
            if getattr(mem_ent, "hass", None) is not None and callable(getattr(mem_ent, "async_remove", None)):
                _schedule_hass_task(hass, lambda e=mem_ent: e.async_remove())
        if prefixes:
            for uid in [u for u in self._added_uids if u.upper().startswith(prefixes)]:
                self._added_uids.discard(uid)

        if hass is None or not prefixes:
            return len(mem_items)

        unihome_entry_id = str(getattr(getattr(self._rt, "entry", None), "entry_id", "") or "").strip()
        removed = 0
        try:
            from homeassistant.helpers import device_registry as dr, entity_registry as er

            ent_reg = er.async_get(hass)
            ent_items = getattr(ent_reg, "entities", None)
            if unihome_entry_id and ent_items is not None and hasattr(ent_items, "get_entries_for_config_entry_id"):
                entries_iter = list(er.async_entries_for_config_entry(ent_reg, unihome_entry_id))
            else:
                entries_iter = list(_util.iter_entity_entries(ent_reg))
            for ent in entries_iter:
                raw_uid = str(getattr(ent, "unique_id", "") or "")
                if not raw_uid.upper().startswith(prefixes):
                    continue
                if getattr(ent, "platform", None) == DOMAIN or (
                    unihome_entry_id and getattr(ent, "config_entry_id", None) == unihome_entry_id
                ):
                    eid = str(getattr(ent, "entity_id", "") or "")
                    if not eid:
                        continue
                    try:
                        ent_reg.async_remove(eid)
                        _remove_hass_state(hass, eid)
                        removed += 1
                    except Exception:
                        pass

            dev_reg = dr.async_get(hass)
            idents: set[tuple[str, str]] = {(DOMAIN, f"esphome:{tok}") for tok in key_tokens}
            if raw_nid:
                idents.add((DOMAIN, f"esphome:{raw_nid}"))
            cand_devs: list[Any] = []
            seen_dev_ids: set[str] = set()
            if callable(getattr(dev_reg, "async_get_devices", None)) or callable(
                getattr(dev_reg, "async_get_device", None)
            ):
                for ident in idents:
                    d = _util.get_device(dev_reg, identifiers={ident})
                    if d is not None and str(getattr(d, "id", "")) not in seen_dev_ids:
                        seen_dev_ids.add(str(getattr(d, "id", "")))
                        cand_devs.append(d)
            else:
                for d in _util.iter_device_entries(dev_reg):
                    if idents & set(getattr(d, "identifiers", None) or ()):
                        cand_devs.append(d)
            for dev in cand_devs:
                cfg_entries = set(_util.device_config_entry_ids(dev))
                if cfg_entries and (not unihome_entry_id or cfg_entries != {unihome_entry_id}):
                    continue
                for_dev = getattr(er, "async_entries_for_device", None)
                if callable(for_dev):
                    rem_ents = for_dev(ent_reg, dev.id, include_disabled_entities=True)
                else:
                    rem_ents = [
                        e for e in _util.iter_entity_entries(ent_reg) if getattr(e, "device_id", None) == dev.id
                    ]
                if not rem_ents:
                    dev_reg.async_remove_device(dev.id)
        except Exception:
            return len(mem_items)
        return removed or len(mem_items)
    @staticmethod
    def _reclaim_base_entity_id(
        hass: Any,
        ent_reg: Any,
        upd_fn: Callable[..., Any],
        cur_eid: str,
        base_eid: str,
        active_official_cids: set[Any],
        fallback_entry: Any = None,
        *,
        entry: Any = None,
        is_live: bool = False,
    ) -> bool:
        holder = _util.get_entity_entry(ent_reg, base_eid)
        if holder is None:
            if not _is_eid_available(hass, base_eid):
                return False
        elif _can_park_official_esphome_entity(hass, holder, active_official_cids):
            if not _release_official_esphome_entity(ent_reg, base_eid):
                return False
        else:
            return False

        cur_entry = _util.get_entity_entry(ent_reg, cur_eid) or fallback_entry
        meta_src = holder
        if meta_src is None:
            bak = _util.get_entity_entry(ent_reg, f"{base_eid}_esphome_backup")
            if bak is not None and _is_inactive_official_esphome_entity(bak, active_official_cids):
                meta_src = bak
        domain = cur_eid.partition(".")[0]
        uid = str(getattr(cur_entry, "unique_id", "") or "")
        orig_name = getattr(cur_entry, "original_name", None)
        meta_sources = (meta_src,) if meta_src is not None else ()
        ok, _ = _rebind_entity_id_clean(
            hass,
            ent_reg,
            upd_fn,
            domain,
            uid,
            cur_eid,
            base_eid,
            entry=entry,
            original_name=orig_name,
            is_live=is_live,
            meta_sources=meta_sources,
        )
        return ok
