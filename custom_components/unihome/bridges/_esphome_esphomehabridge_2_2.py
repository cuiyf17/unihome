from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'esphome' == '__init__' else _il.import_module('.esphome', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EspHomeHaBridgeSplitMixin2:
    __slots__ = ()

    def _reclaim_suffixed_impl(
        self, domain: str | None = None, *, check_pending: bool = False
    ) -> tuple[int, bool]:
        hass = getattr(self._rt, "hass", None)
        if hass is None:
            return 0, False
        try:
            from homeassistant.helpers import entity_registry as er

            ent_reg = er.async_get(hass)
        except Exception:
            return 0, False
        upd_fn = getattr(ent_reg, "async_update_entity", None)
        if not callable(upd_fn):
            return 0, False

        entry_id = str(getattr(getattr(self._rt, "entry", None), "entry_id", "") or "").strip() or None
        suffixed = self._suffixed_esphome_entries(ent_reg, domain, entry_id=entry_id)
        if not suffixed:
            return 0, False
        mem_by_uid: dict[str, list[Any]] = {}
        for node_ents in self._entities_by_node.values():
            for mem_ent in node_ents:
                m_uid = getattr(mem_ent, "unique_id", None)
                if m_uid:
                    mem_by_uid.setdefault(m_uid, []).append(mem_ent)

        active_official_cids = _active_official_esphome_cids(hass)
        entry = getattr(self._rt, "entry", None)
        reclaimed = 0
        pending = False

        for ent_entry, uid, eid, base_eid in suffixed:
            mems = mem_by_uid.get(uid, ())
            is_live = any(getattr(m, "hass", None) is not None for m in mems)
            if not self._reclaim_base_entity_id(
                hass,
                ent_reg,
                upd_fn,
                eid,
                base_eid,
                active_official_cids,
                ent_entry,
                entry=entry,
                is_live=is_live,
            ):
                if check_pending:
                    holder = _util.get_entity_entry(ent_reg, base_eid)
                    if (holder is None and _is_eid_available(hass, base_eid)) or (
                        holder is not None and _is_inactive_official_esphome_entity(holder, active_official_cids)
                    ):
                        pending = True
                continue
            for mem_ent in mems:
                if getattr(mem_ent, "hass", None) is None:
                    mem_ent.entity_id = base_eid
            reclaimed += 1
        return reclaimed, pending
    def _reclaim_suffixed_step(self, domain: str | None = None) -> bool:
        """Reclaim available suffixed entities and return whether any remain pending."""
        return self._reclaim_suffixed_impl(domain=domain, check_pending=True)[1]
    def reclaim_suffixed_entities(self, domain: str | None = None) -> int:
        """Reclaim numeric collision suffixes (e.g. ``*_2``) for UniHome ESPHome entities."""
        return self._reclaim_suffixed_impl(domain=domain, check_pending=False)[0]
    @staticmethod
    def adopt_official_esphome_area(
        hass: Any,
        mac: str,
        spec: Any = None,
        dinfo: Mapping[str, Any] | None = None,
        *,
        dev_reg: Any = None,
        entry_id: str | None = None,
    ) -> str:
        """Copy ``area_id`` from an unambiguous official ESPHome DeviceEntry onto UniHome's."""
        clean_mac = str(mac or (getattr(spec, "mac", "") if spec is not None else "") or "").strip().upper()
        if hass is None or not clean_mac:
            return ""
        try:
            from homeassistant.helpers import device_registry as dr

            dreg = dev_reg or dr.async_get(hass)
        except Exception:
            return ""
        if not (
            callable(getattr(dreg, "async_get_devices", None))
            or callable(getattr(dreg, "async_get_device", None))
        ):
            return ""
        unihome_dev = _util.get_device(dreg, identifiers={(DOMAIN, f"esphome:{clean_mac}")}, config_entry_id=entry_id)
        if unihome_dev is None or getattr(unihome_dev, "area_id", None):
            return ""
        if entry_id:
            dev_entries = set(_util.device_config_entry_ids(unihome_dev))
            if dev_entries and str(entry_id) not in dev_entries:
                return ""
        mac_set = {_util.norm_mac_colon(m) for m in (clean_mac, (dinfo or {}).get("bluetooth_mac_address") or "") if m}
        mac_set.discard("")
        if not mac_set:
            return ""
        flat_set = {_clean_hex_mac(m) for m in mac_set}

        def _is_official_esphome(cand: Any) -> bool:
            if cand is None or getattr(cand, "id", None) == unihome_dev.id:
                return False
            return any(
                dom.lower() == "esphome"
                for dom, _iv in _util.iter_pairs(getattr(cand, "identifiers", ()) or ())
            )

        matched_areas: set[str] = set()
        for m in mac_set:
            hex_m = _clean_hex_mac(m)
            for ident in (("esphome", hex_m), ("esphome", m.lower()), ("esphome", m.upper())):
                cand = _util.get_device(dreg, identifiers={ident})
                if _is_official_esphome(cand) and (aid := getattr(cand, "area_id", None)):
                    matched_areas.add(str(aid))
            for ckind in ("mac", "bluetooth"):
                with contextlib.suppress(TypeError):
                    cand = _util.get_device(dreg, connections={(ckind, m.lower())})
                    if _is_official_esphome(cand) and (aid := getattr(cand, "area_id", None)):
                        matched_areas.add(str(aid))
        if not matched_areas:
            for cand in _util.iter_device_entries(dreg):
                if not _is_official_esphome(cand):
                    continue
                aid = getattr(cand, "area_id", None)
                if not aid:
                    continue
                c_conns = set(getattr(cand, "connections", ()) or ())
                if not c_conns and isinstance(getattr(cand, "attrs", None), Mapping):
                    c_conns = set(cand.attrs.get("connections") or ())
                if any(
                    str(ck) in ("mac", "bluetooth") and _util.norm_mac_colon(str(cv)) in mac_set
                    for ck, cv in _util.iter_pairs(c_conns)
                ) or any(
                    dom.lower() == "esphome" and _clean_hex_mac(str(iv)) in flat_set
                    for dom, iv in _util.iter_pairs(getattr(cand, "identifiers", ()))
                ):
                    matched_areas.add(str(aid))
        if len(matched_areas) == 1 and callable(getattr(dreg, "async_update_device", None)):
            official_area_id = next(iter(matched_areas))
            dreg.async_update_device(unihome_dev.id, area_id=official_area_id)
            return official_area_id
        return ""
    def _adopt_disabled_official_esphome_entities(
        self,
        node_id: str,
        mac: str,
        spec: Any,
        pending: list[tuple[str, str, Any, Entity | None]],
        dinfo: Mapping[str, Any] | None = None,
    ) -> int:
        """Park disabled official ``esphome`` entity IDs and inherit them onto UniHome entities."""
        hass = getattr(self._rt, "hass", None)
        if hass is None or not pending:
            return 0
        try:
            from homeassistant.helpers import entity_registry as er

            ent_reg = er.async_get(hass)
        except Exception:
            return 0
        get_or_create = getattr(ent_reg, "async_get_or_create", None)
        upd_fn = getattr(ent_reg, "async_update_entity", None)
        get_eid = getattr(ent_reg, "async_get_entity_id", None)
        if not (callable(get_or_create) and callable(upd_fn)):
            return 0
        extra_names = (
            (dinfo or {}).get("name", ""),
            (dinfo or {}).get("friendly_name", ""),
        )
        disabled = _collect_official_esphome_entries(
            hass, ent_reg, mac, spec, disabled_only=True, extra_names=extra_names
        )
        active_official_cids = _active_official_esphome_cids(hass)

        kinds_by_dom: dict[str, set[str]] = {}
        for dom_p, kind_p, _info_p, _ent_p in pending:
            kinds_by_dom.setdefault(dom_p, set()).add(kind_p)

        by_target_eid: dict[str, Any] = {}
        by_uid: dict[tuple[str, str], Any] = {}
        by_tail: dict[tuple[str, str, str], list[Any]] = {}
        by_name: dict[tuple[str, str], list[Any]] = {}
        disabled_obj_by_dom: dict[str, list[tuple[Any, str]]] = {}
        for old in disabled:
            raw_old_eid = str(getattr(old, "entity_id", "") or "")
            dom, _, _obj = raw_old_eid.partition(".")
            if not dom or dom not in kinds_by_dom:
                continue
            m_bak = _ESP_BACKUP_RE.match(raw_old_eid)
            t_eid = m_bak.group(1) if m_bak else raw_old_eid
            if t_eid not in by_target_eid or not m_bak:
                by_target_eid[t_eid] = old
            disabled_obj_by_dom.setdefault(dom, []).append((old, t_eid.split(".", 1)[1]))
            uid = str(getattr(old, "unique_id", "") or "")
            if uid:
                by_uid[(dom, uid.lower())] = old
                for kind_guess in kinds_by_dom[dom]:
                    for tail in _official_esphome_tail_variants(uid, kind_guess):
                        by_tail.setdefault((dom, kind_guess, tail), []).append(old)
            oname = _norm_esp_name(str(getattr(old, "original_name", "") or ""))
            if oname:
                by_name.setdefault((dom, oname), []).append(old)

        hex_mac = _clean_hex_mac(mac)
        colon_mac = ":".join(hex_mac[i : i + 2] for i in range(0, 12, 2)) if len(hex_mac) == 12 else ""
        mac_variants_low = list(
            dict.fromkeys(
                m.lower()
                for m in (hex_mac, colon_mac, str(mac or "").strip().lower())
                if m
            )
        )
        node_slugs = list(
            dict.fromkeys(
                s
                for s in (
                    _norm_esp_token(str((dinfo or {}).get("friendly_name") or "")),
                    _norm_esp_token(str((dinfo or {}).get("name") or "")),
                    _norm_esp_token(str(getattr(spec, "friendly_name", "") or "")),
                    _norm_esp_token(str(getattr(spec, "name", "") or "")),
                    _norm_esp_token(str(node_id or "")),
                )
                if s
            )
        )
        claimed: set[str] = set()
        adopted = 0
        entry = getattr(self._rt, "entry", None)

        for domain, esp_kind, info, ent in pending:
            info_name = str(getattr(info, "name", "") or "")
            info_obj = str(getattr(info, "object_id", "") or "")
            info_key = int(getattr(info, "key", 0) or 0)
            sub_dev_id = getattr(info, "device_id", 0) or 0
            uid = (
                getattr(ent, "unique_id", None)
                if ent is not None
                else esphome_unique_id(mac, esp_kind, info_name or f"{esp_kind}_{info_key}")
            )
            if not uid:
                continue
            existing_eid = get_eid(domain, DOMAIN, uid) if callable(get_eid) else None
            m_num = _ESP_SUFFIX_RE.match(str(existing_eid)) if existing_eid else None
            obj_tok = _norm_esp_token(info_obj)
            name_tok = _norm_esp_name(info_name)
            name_ascii = _norm_esp_token(info_name)

            cand: Any = None
            if m_num is not None:
                hit = by_target_eid.get(m_num.group(1))
                if hit is not None and hit.entity_id not in claimed:
                    cand = hit
            if cand is None:
                kind_low = esp_kind.lower()
                name_low = info_name.lower()
                obj_low = info_obj.lower()
                for m_fmt in mac_variants_low:
                    for cand_uid in (
                        f"{m_fmt}/{sub_dev_id}/{kind_low}/{name_low}" if name_low else "",
                        f"{m_fmt}/{sub_dev_id}/{kind_low}/{obj_low}" if obj_low else "",
                        f"{m_fmt}-{kind_low}-{name_low}" if name_low else "",
                        f"{m_fmt}-{kind_low}-{obj_low}" if obj_low else "",
                        f"{m_fmt}-{info_key}" if info_key else "",
                    ):
                        if cand_uid:
                            hit = by_uid.get((domain, cand_uid))
                            if hit is not None and hit.entity_id not in claimed:
                                cand = hit
                                break
                    if cand is not None:
                        break
            if cand is None:
                tail_keys = [k for k in (name_tok, obj_tok, name_ascii) if k]
                for tk in tail_keys:
                    for old in by_tail.get((domain, esp_kind, tk), ()):
                        if old.entity_id not in claimed:
                            cand = old
                            break
                    if cand is not None:
                        break
            if cand is None:
                direct_toks = [k for k in dict.fromkeys((obj_tok, name_ascii)) if k]
                for tok in direct_toks:
                    for ns in node_slugs:
                        hit = by_target_eid.get(f"{domain}.{ns}_{tok}")
                        if hit is not None and hit.entity_id not in claimed:
                            cand = hit
                            break
                    if cand is not None:
                        break
                    hit = by_target_eid.get(f"{domain}.{tok}")
                    if hit is not None and hit.entity_id not in claimed:
                        cand = hit
                        break
            if cand is None and obj_tok:
                cands = [
                    old
                    for old, t_obj in disabled_obj_by_dom.get(domain, ())
                    if old.entity_id not in claimed
                    and (t_obj == obj_tok or any(t_obj == f"{ns}_{obj_tok}" for ns in node_slugs))
                ]
                if len(cands) == 1:
                    cand = cands[0]
            if cand is None and name_tok:
                cands = [old for old in by_name.get((domain, name_tok), ()) if old.entity_id not in claimed]
                if len(cands) == 1:
                    cand = cands[0]

            if cand is not None:
                raw_old_eid = str(cand.entity_id)
                m_bak = _ESP_BACKUP_RE.match(raw_old_eid)
                already_parked = m_bak is not None
                target_eid = m_bak.group(1) if m_bak else raw_old_eid
                if existing_eid == target_eid:
                    claimed.add(raw_old_eid)
                    continue
                if already_parked:
                    occupant = _util.get_entity_entry(ent_reg, target_eid)
                    if occupant is not None and str(getattr(occupant, "entity_id", "")) != str(existing_eid or ""):
                        if _can_park_official_esphome_entity(hass, occupant, active_official_cids):
                            occ_eid = str(occupant.entity_id)
                            if not _release_official_esphome_entity(ent_reg, occ_eid):
                                continue
                        else:
                            continue
                else:
                    if not _can_park_official_esphome_entity(hass, cand, active_official_cids):
                        continue
                    if not _release_official_esphome_entity(ent_reg, raw_old_eid):
                        continue
                claimed.add(raw_old_eid)

                orig_name = getattr(ent, "name", None) if ent is not None else info_name
                is_live = ent is not None and getattr(ent, "hass", None) is not None
                if existing_eid is not None:
                    cur_eid = str(existing_eid)
                    existing_entry = _util.get_entity_entry(ent_reg, cur_eid)
                else:
                    _purge_stale_tombstone(ent_reg, domain, uid, keep_eid=target_eid)
                    reg_kw = _get_or_create_kwargs(
                        get_or_create, target_eid, entry=entry, original_name=orig_name
                    )
                    created = get_or_create(domain, DOMAIN, uid, **reg_kw)
                    cur_eid = str(getattr(created, "entity_id", "") or "")
                    existing_entry = created

                if cur_eid and cur_eid != target_eid:
                    ok, existing_entry = _rebind_entity_id_clean(
                        hass,
                        ent_reg,
                        upd_fn,
                        domain,
                        uid,
                        cur_eid,
                        target_eid,
                        entry=entry,
                        original_name=orig_name,
                        is_live=is_live,
                        meta_sources=(cand,),
                    )
                    if not ok:
                        continue
                elif cur_eid:
                    _copy_missing_metadata(upd_fn, cur_eid, cand, existing_entry, include_sets=True)
                if ent is not None and getattr(ent, "hass", None) is None:
                    ent.entity_id = target_eid
                adopted += 1
            elif m_num is not None:
                base_eid = m_num.group(1)
                if not _looks_like_collision_suffix(
                    str(existing_eid), base_eid, m_num.group(2), info_name, info_obj
                ):
                    continue
                cur_eid = str(existing_eid)
                existing_entry = _util.get_entity_entry(ent_reg, cur_eid)
                is_live = ent is not None and getattr(ent, "hass", None) is not None
                if not self._reclaim_base_entity_id(
                    hass,
                    ent_reg,
                    upd_fn,
                    cur_eid,
                    base_eid,
                    active_official_cids,
                    existing_entry,
                    entry=entry,
                    is_live=is_live,
                ):
                    continue
                if ent is not None and getattr(ent, "hass", None) is None:
                    ent.entity_id = base_eid
                adopted += 1
            elif existing_eid is None:
                _purge_stale_tombstone(ent_reg, domain, uid)
        return adopted
    def sync_node_entities(
        self,
        node_id: str,
        *,
        only_domain: str | None = None,
        _defer_unloading: bool = True,
        _reclaim_suffix: bool = True,
    ) -> int:
        """Create and register any newly discovered HA entities for *node_id*."""
        spec = self._manager.get_spec(node_id)
        if self._owned_by_active_official_esphome(spec):
            self._cleanup_stale_duplicate_entities(node_id, spec)
            return 0
        dinfo = _mgr_device_info(self._manager, node_id)
        if _defer_unloading and self._has_unloading_disabled_official_entry(node_id, spec, dinfo):
            return 0
        mac = (
            (spec.mac if spec else "")
            or str(dinfo.get("mac_address") or "")
            or node_id
        ).strip().upper()

        to_add: dict[str, list[Entity]] = {}
        pending_adopt: list[tuple[str, str, Any, Entity | None]] = []

        nodes_map = getattr(self._manager, "_nodes", None)
        if isinstance(nodes_map, Mapping):
            has_mac = bool((spec.mac if spec else "") or dinfo.get("mac_address")) if node_id in nodes_map else True
        else:
            try:
                snap = self._manager.snapshot_node(node_id)
                has_mac = bool(snap.get("mac")) if "mac" in snap else True
            except (KeyError, AttributeError):
                has_mac = True

        raw_infos = self._manager.raw_infos(node_id)
        parsed_infos: list[tuple[int, Any, str, str, str]] = []
        upd_uid = esphome_unique_id(mac, "update", _UPDATE_UNIQUE_ID_KEY)
        present_uids: set[str] = {upd_uid} if has_mac else set()
        disabled_default_uids: set[str] = set()
        for key, info in raw_infos.items():
            mapping = esphome_kind_for_info(info)
            if mapping is None:
                continue
            domain, esp_kind = mapping
            int_key = int(key)
            name = str(getattr(info, "name", "") or f"{esp_kind}_{key}")
            uid = esphome_unique_id(mac, esp_kind, name)
            present_uids.add(uid)
            if bool(getattr(info, "disabled_by_default", False)):
                disabled_default_uids.add(uid)
            parsed_infos.append((int_key, info, domain, esp_kind, uid))

        active_uids: set[str] | None = (
            set(present_uids) if (raw_infos and only_domain is None and has_mac) else None
        )

        hass = getattr(getattr(self, "_rt", None), "hass", None)
        entry_id = str(getattr(getattr(getattr(self, "_rt", None), "entry", None), "entry_id", "") or "").strip()
        ent_reg = None
        ce_entries: list[Any] = []
        disabled_in_reg_uids: set[str] = set()
        mac_prefix = f"esphome:{mac}:"
        if raw_infos and hass is not None and entry_id:
            with contextlib.suppress(Exception):
                from homeassistant.helpers import entity_registry as er

                ent_reg = er.async_get(hass)
                ce_entries = _util.entries_for_config_entry(ent_reg, entry_id)
                for reg_entry in ce_entries:
                    ruid = str(getattr(reg_entry, "unique_id", "") or "")
                    if not ruid.startswith(mac_prefix) or ruid not in present_uids:
                        continue
                    if getattr(reg_entry, "hidden_by", None) == er.RegistryEntryHider.INTEGRATION:
                        ent_reg.async_update_entity(reg_entry.entity_id, hidden_by=None)
                    reg_dis = getattr(reg_entry, "disabled_by", None)
                    if (
                        reg_dis == er.RegistryEntryDisabler.INTEGRATION
                        and ruid not in disabled_default_uids
                    ):
                        ent_reg.async_update_entity(reg_entry.entity_id, disabled_by=None)
                        self._added_uids.discard(ruid)
                        for live_ent in list(self._entities_by_node.get(node_id, ())):
                            if str(getattr(live_ent, "unique_id", "") or "") == ruid and (
                                getattr(live_ent, "hass", None) is None or getattr(live_ent, "_removed", False)
                            ):
                                self.on_entity_removed(live_ent)
                    elif reg_dis is not None:
                        disabled_in_reg_uids.add(ruid)

        upd_info = SimpleNamespace(name="Firmware", object_id="firmware", device_id=0, key=0)
        if has_mac and only_domain in (None, "update") and "update" in self._adders:
            existing_upd = self._update_entities.get(node_id)
            if existing_upd is not None and getattr(existing_upd, "_removed", False):
                self.on_entity_removed(existing_upd)
                existing_upd = None
            if existing_upd is None:
                if upd_uid not in disabled_in_reg_uids and upd_uid not in self._added_uids:
                    upd = UniHomeEspUpdate(self, node_id, mac)
                    self._added_uids.add(upd.unique_id)
                    self._update_entities[node_id] = upd
                    self._entities_by_node.setdefault(node_id, []).append(upd)
                    to_add.setdefault("update", []).append(upd)
                    pending_adopt.append(("update", "update", upd_info, upd))
            else:
                pending_adopt.append(("update", "update", upd_info, existing_upd))

        for int_key, info, domain, esp_kind, uid in parsed_infos:
            if only_domain is not None and domain != only_domain:
                continue
            existing_ent = self._entities_by_key.get((node_id, int_key))
            if existing_ent is not None and getattr(existing_ent, "_removed", False):
                self.on_entity_removed(existing_ent)
                existing_ent = None
            if existing_ent is None and uid in disabled_in_reg_uids:
                continue
            pending_adopt.append((domain, esp_kind, info, existing_ent))
            if existing_ent is not None:
                continue
            if domain not in self._adders:
                continue
            cls = _ENTITY_CLASS_MAP.get(domain)
            if cls is None:
                continue
            if uid in self._added_uids:
                continue
            ent = cls(self, node_id, mac, info, esp_kind)
            self._added_uids.add(uid)
            self._entities_by_key[(node_id, int_key)] = ent
            self._entities_by_node.setdefault(node_id, []).append(ent)
            to_add.setdefault(domain, []).append(ent)
            pending_adopt[-1] = (domain, esp_kind, info, ent)

        needs_reclaim = bool(to_add) or any(
            ent is None
            or not (eid := str(getattr(ent, "entity_id", "") or ""))
            or (
                (m_suf := _ESP_SUFFIX_RE.match(eid)) is not None
                and _looks_like_collision_suffix(
                    eid,
                    m_suf.group(1),
                    m_suf.group(2),
                    getattr(info, "name", None),
                    getattr(info, "object_id", None),
                )
            )
            for _dom, _kind, info, ent in pending_adopt
        )
        if pending_adopt and needs_reclaim:
            self._adopt_disabled_official_esphome_entities(node_id, mac, spec, pending_adopt, dinfo=dinfo)
        if _reclaim_suffix and needs_reclaim:
            self.reclaim_suffixed_entities(domain=only_domain)

        added_total = 0
        for domain, ents in to_add.items():
            adder = self._adders.get(domain)
            if adder is not None and ents:
                adder(ents)
                added_total += len(ents)
        if added_total > 0:
            self.schedule_reclaim_suffixed(domain=only_domain)
        if hass is not None and has_mac:
            with contextlib.suppress(Exception):
                self.adopt_official_esphome_area(
                    hass, mac, spec=spec, dinfo=dinfo, entry_id=getattr(self._rt.entry, "entry_id", None)
                )
        if active_uids is not None and ent_reg is not None:
            with contextlib.suppress(Exception):
                from homeassistant.helpers import entity_registry as er

                latest_ce_entries = _util.entries_for_config_entry(ent_reg, entry_id)
                for reg_entry in latest_ce_entries:
                    ruid = str(getattr(reg_entry, "unique_id", "") or "")
                    if not ruid.startswith(mac_prefix):
                        continue
                    disabled_by = getattr(reg_entry, "disabled_by", None)
                    if ruid not in active_uids and disabled_by is None:
                        try:
                            ent_reg.async_update_entity(
                                reg_entry.entity_id,
                                disabled_by=er.RegistryEntryDisabler.INTEGRATION,
                            )
                        except Exception as err:
                            _LOG.debug("Failed to disable stale ESPHome entity %s: %s", reg_entry.entity_id, err)
                            continue
                        for live_ent in list(self._entities_by_node.get(node_id, ())):
                            if str(getattr(live_ent, "unique_id", "") or "") == ruid:
                                if hasattr(live_ent, "_removed"):
                                    live_ent._removed = True
                                self.on_entity_removed(live_ent)
                    elif (
                        ruid in active_uids
                        and ruid not in disabled_default_uids
                        and disabled_by == er.RegistryEntryDisabler.INTEGRATION
                    ):
                        try:
                            ent_reg.async_update_entity(reg_entry.entity_id, disabled_by=None)
                        except Exception as err:
                            _LOG.debug("Failed to re-enable ESPHome entity %s: %s", reg_entry.entity_id, err)
        return added_total
    def _on_state_frame(self, node_id: str, key: int, _state: Any) -> None:
        ent = self._entities_by_key.get((node_id, int(key)))
        if ent is not None:
            ent.notify_state()
