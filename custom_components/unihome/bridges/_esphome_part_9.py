from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'esphome' == '__init__' else _il.import_module('.esphome', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class UniHomeEspUpdate(_EspBaseEntity, UpdateEntity):
    """Firmware OTA update entity for an ESPHome node."""

    __slots__ = ()
    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_name = "Firmware"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, bridge: EspHomeHaBridge, node_id: str, mac: str) -> None:
        super().__init__(bridge, node_id, mac)
        self._attr_unique_id = esphome_unique_id(self._mac, "update", _UPDATE_UNIQUE_ID_KEY)
        self._attr_in_progress = False

    @property
    def supported_features(self) -> UpdateEntityFeature:
        spec = self._bridge.manager.get_spec(self._node_id)
        if spec is not None and spec.yaml_path and spec.yaml_path.lower().endswith((".yaml", ".yml")):
            return UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS
        return UpdateEntityFeature(0)

    @property
    def available(self) -> bool:
        return self._bridge.is_node_connected(self._node_id)

    @property
    def installed_version(self) -> str | None:
        dinfo = _mgr_device_info(self._bridge.manager, self._node_id)
        ver = str(dinfo.get("esphome_version") or "").strip()
        return ver or None

    @property
    def latest_version(self) -> str | None:
        cli_ver = str(self._bridge.latest_cli_version or "").strip()
        return cli_ver or self.installed_version

    def notify_state(self) -> None:
        if not self._can_write_state():
            return
        snap = (
            self.available,
            self.installed_version,
            self.latest_version,
            getattr(self, "_attr_in_progress", False),
        )
        if snap == getattr(self, "_last_snap", None):
            return
        self._last_snap = snap
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        await self._reclaim_on_suffix(domain="update")

    async def async_install(self, version: str | None, backup: bool, **kwargs: Any) -> None:
        spec = self._bridge.manager.get_spec(self._node_id)
        if spec is None or not spec.yaml_path:
            raise HomeAssistantError(f"Missing YAML config for ESPHome node {self._node_id}")
        self._attr_in_progress = True
        self.notify_state()
        try:
            res = await ota_update_node(spec.yaml_path, host=spec.host)
            if not res.get("ok"):
                raise HomeAssistantError(str(res.get("error") or "ESPHome OTA failed"))
            await self._bridge.async_refresh_versions(force=True)
        finally:
            self._attr_in_progress = False
            self.notify_state()
_ENTITY_CLASS_MAP: dict[str, type[_UniHomeEspEntity]] = {
    "sensor": UniHomeEspSensor,
    "binary_sensor": UniHomeEspBinarySensor,
    "switch": UniHomeEspSwitch,
    "number": UniHomeEspNumber,
    "button": UniHomeEspButton,
    "light": UniHomeEspLight,
    "select": UniHomeEspSelect,
    "climate": UniHomeEspClimate,
    "cover": UniHomeEspCover,
    "fan": UniHomeEspFan,
    "lock": UniHomeEspLock,
    "text": UniHomeEspText,
    "water_heater": UniHomeEspWaterHeater,
}
def _norm_esp_token(raw: str) -> str:
    return _NON_ALNUM_RE.sub("_", str(raw or "").strip().lower()).strip("_")
_clean_hex_mac = _util.norm_mac_hex
_entry_name_variants = partial(_util.name_variants, sep="_", include_compact=True)
def _entry_state_str(entry: Any) -> str:
    raw = getattr(entry, "state", None)
    val = getattr(raw, "value", raw)
    return str(val or "").strip().lower()
def _has_running_loop() -> bool:
    try:
        asyncio.get_running_loop()
        return True
    except RuntimeError:
        return False
def _schedule_hass_task(hass: Any, coro_factory: Callable[[], Any]) -> Any:
    create_task = getattr(hass, "async_create_task", None)
    if not callable(create_task) or not _has_running_loop():
        return None
    coro = coro_factory()
    try:
        return create_task(coro)
    except Exception:
        close = getattr(coro, "close", None)
        if callable(close):
            close()
        return None
def _get_config_entry(hass: Any, entry_id: Any) -> Any:
    if not entry_id or hass is None:
        return None
    ce = getattr(hass, "config_entries", None)
    if ce is None:
        return None
    get_fn = getattr(ce, "async_get_entry", None)
    if callable(get_fn):
        entry = get_fn(entry_id)
        if entry is not None:
            return entry
    entries_fn = getattr(ce, "async_entries", None)
    if callable(entries_fn):
        try:
            for cand in entries_fn("esphome") or ():
                if getattr(cand, "entry_id", None) == entry_id:
                    return cand
        except Exception:
            pass
    return None
def _is_official_entry_unloading(hass: Any, entry_id: Any) -> bool:
    entry = _get_config_entry(hass, entry_id)
    if entry is None:
        return False
    return _entry_state_str(entry) in _UNLOADING_ENTRY_STATES
def _is_inactive_official_esphome_entity(ent: Any, active_official_cids: set[Any]) -> bool:
    if getattr(ent, "platform", None) != "esphome":
        return False
    if getattr(ent, "disabled_by", None) is not None:
        return True
    return getattr(ent, "config_entry_id", None) not in active_official_cids
def _can_park_official_esphome_entity(hass: Any, ent: Any, active_official_cids: set[Any]) -> bool:
    if not _is_inactive_official_esphome_entity(ent, active_official_cids):
        return False
    if getattr(ent, "disabled_by", None) is None:
        if _is_official_entry_unloading(hass, getattr(ent, "config_entry_id", None)):
            return False
        eid = str(getattr(ent, "entity_id", "") or "")
        if eid and not _is_eid_available(hass, eid):
            return False
    return True
def _active_official_esphome_cids(hass: Any) -> set[Any]:
    ce = getattr(hass, "config_entries", None)
    entries_fn = getattr(ce, "async_entries", None) if ce is not None else None
    if not callable(entries_fn):
        return set()
    try:
        entries = entries_fn("esphome") or ()
    except Exception:
        return set()
    return {
        getattr(e, "entry_id", None)
        for e in entries
        if getattr(e, "entry_id", None) is not None
        and getattr(e, "disabled_by", None) is None
        and getattr(e, "source", None) != "ignore"
    }
def _is_eid_available(hass: Any, entity_id: str) -> bool:
    states = getattr(hass, "states", None)
    avail_fn = getattr(states, "async_available", None) if states is not None else None
    if callable(avail_fn):
        try:
            return bool(avail_fn(entity_id))
        except Exception:
            return True
    return True
def _looks_like_collision_suffix(eid: str, base_eid: str, suffix: str, *names: Any) -> bool:
    try:
        if int(suffix) < 2:
            return False
    except ValueError:
        return False
    base_tail = base_eid.rsplit(".", 1)[-1]
    for raw in names:
        text = str(raw or "").strip()
        if not text:
            continue
        m_tail = _TAIL_DIGITS_RE.search(text)
        if m_tail and m_tail.group(1) == suffix and not base_tail.endswith(suffix):
            return False
    return True
def _str_aliases(entry: Any) -> list[str]:
    raw = getattr(entry, "aliases", None) if entry is not None else None
    if not raw:
        return []
    items = (
        sorted(a for a in raw if isinstance(a, str))
        if isinstance(raw, (set, frozenset))
        else [a for a in raw if isinstance(a, str)]
    )
    return list(dict.fromkeys(items))
def _copy_missing_metadata(
    upd_fn: Callable[..., Any],
    target_eid: str,
    source_entry: Any,
    target_entry: Any,
    *,
    include_sets: bool = True,
) -> None:
    if source_entry is None or not target_eid:
        return
    kw: dict[str, Any] = {}
    for fld in ("name", "icon", "area_id"):
        val = getattr(source_entry, fld, None)
        cur_val = getattr(target_entry, fld, None) if target_entry is not None else None
        if val and not cur_val:
            kw[fld] = val
    if include_sets:
        src_aliases = _str_aliases(source_entry)
        if src_aliases and not _str_aliases(target_entry):
            kw["aliases"] = src_aliases
        val = getattr(source_entry, "labels", None)
        cur_val = getattr(target_entry, "labels", None) if target_entry is not None else None
        if val and not cur_val:
            kw["labels"] = set(val)
    if kw:
        try:
            upd_fn(target_eid, **kw)
        except Exception as err:
            _LOG.debug("Failed to copy metadata onto %s: %s", target_eid, err)
def _norm_esp_name(raw: str) -> str:
    return _SPACE_SEP_RE.sub("_", str(raw or "").strip().lower()).strip("_")
def _official_esphome_tail_variants(unique_id: str, esp_kind: str) -> set[str]:
    uid = str(unique_id or "").strip()
    if not uid:
        return set()
    kind_low = str(esp_kind or "").strip().lower()
    tails: list[str] = []
    parts = uid.split("/")
    if len(parts) >= 4 and parts[2].strip().lower() == kind_low:
        tails.append("/".join(parts[3:]))
    marker = f"-{kind_low}-"
    low = uid.lower()
    idx = low.find(marker)
    if idx >= 0:
        tails.append(_LEGACY_SUBDEV_TAIL_RE.sub("", uid[idx + len(marker) :]))
    else:
        idx2 = low.find(kind_low)
        if idx2 > 0:
            tails.append(_LEGACY_SUBDEV_TAIL_RE.sub("", uid[idx2 + len(kind_low) :]))
    if not tails:
        return set()
    out: set[str] = set()
    for raw_tail in tails:
        for fn in (_norm_esp_name, _norm_esp_token):
            if tok := fn(raw_tail):
                out.add(tok)
    return out
def _official_entry_matches(
    entry: Any,
    spec_host: str,
    hex_mac: str,
    spec_names: set[str],
) -> bool:
    """Return True when an official HA ``esphome`` entry matches by host, MAC, or name variants."""
    edata = getattr(entry, "data", None) or {}
    ehost = _util.norm_host(edata.get("host") if isinstance(edata, Mapping) else "")
    euid_hex = _clean_hex_mac(str(getattr(entry, "unique_id", "") or ""))
    ename_variants = _entry_name_variants(
        edata.get("device_name") if isinstance(edata, Mapping) else "",
        getattr(entry, "title", ""),
    )
    return (
        bool(spec_host and ehost and ehost == spec_host)
        or bool(hex_mac and euid_hex and euid_hex == hex_mac)
        or bool(spec_names and ename_variants and (spec_names & ename_variants))
    )
def _next_esphome_backup_id(ent_reg: Any, eid: str) -> str:
    domain, _, obj = eid.partition(".")
    base = f"{domain}.{obj}_esphome_backup"
    if _util.get_entity_entry(ent_reg, base) is None:
        return base
    for n in range(2, 1000):
        cand = f"{base}_{n}"
        if _util.get_entity_entry(ent_reg, cand) is None:
            return cand
    return f"{base}_{id(eid)}"
def _remove_hass_state(hass: Any, entity_id: str) -> None:
    if not entity_id or hass is None:
        return
    states = getattr(hass, "states", None)
    rm_fn = getattr(states, "async_remove", None) if states is not None else None
    if callable(rm_fn):
        with contextlib.suppress(Exception):
            rm_fn(entity_id)
def _release_official_esphome_entity(ent_reg: Any, old_eid: str, *, log_ctx: str = "") -> bool:
    """Release an inactive official ESPHome entity ID via ``async_remove`` tombstone.

    Removing the disabled registry entry preserves its ``entity_id``, metadata, and
    disabler in HA Core's ``deleted_entities`` so re-enabling the official entry restores
    the exact ID with zero Recorder history migration conflicts.
    """
    rm_fn = getattr(ent_reg, "async_remove", None)
    if callable(rm_fn):
        try:
            rm_fn(old_eid)
            return True
        except Exception as err:
            _LOG.warning("Failed to release official ESPHome entity %s%s: %s", old_eid, log_ctx, err)
            return False
    upd_fn = getattr(ent_reg, "async_update_entity", None)
    if not callable(upd_fn):
        return False
    parked_id = _next_esphome_backup_id(ent_reg, old_eid)
    try:
        upd_fn(old_eid, new_entity_id=parked_id)
        return True
    except Exception as err:
        _LOG.warning("Failed to park official ESPHome entity %s -> %s: %s", old_eid, parked_id, err)
        return False
def _purge_stale_tombstone(ent_reg: Any, domain: str, uid: str, *, keep_eid: str = "") -> Any:
    """Drop a stale ``deleted_entities`` tombstone for ``(domain, DOMAIN, uid)``."""
    deleted = getattr(ent_reg, "deleted_entities", None)
    key = (domain, DOMAIN, uid)
    if not isinstance(deleted, dict) or key not in deleted:
        return None
    del_eid = str(getattr(deleted[key], "entity_id", "") or "")
    if (keep_eid and del_eid != keep_eid) or (not keep_eid and _ESP_SUFFIX_RE.match(del_eid)):
        return deleted.pop(key, None)
    return None
def _get_or_create_kwargs(
    get_or_create: Callable[..., Any],
    target_eid: str,
    *,
    entry: Any = None,
    original_name: Any = None,
    snapshot: Any = None,
) -> dict[str, Any]:
    """Build compatible keyword arguments for ``EntityRegistry.async_get_or_create``."""
    reg_kw: dict[str, Any] = {}
    if _util.accepts_kw(get_or_create, "suggested_object_id"):
        reg_kw["suggested_object_id"] = target_eid.split(".", 1)[1]
    if original_name is not None and _util.accepts_kw(get_or_create, "original_name"):
        reg_kw["original_name"] = original_name
    if entry is not None and _util.accepts_kw(get_or_create, "config_entry"):
        reg_kw["config_entry"] = entry
    if snapshot is not None:
        for attr_name in (
            "device_id",
            "original_icon",
            "original_device_class",
            "entity_category",
            "disabled_by",
            "hidden_by",
            "supported_features",
            "capabilities",
        ):
            val = getattr(snapshot, attr_name, None)
            if val is not None and _util.accepts_kw(get_or_create, attr_name):
                reg_kw[attr_name] = dict(val) if attr_name == "capabilities" and isinstance(val, Mapping) else val
    return reg_kw
def _snapshot_entry_metadata(entry_obj: Any) -> Any:
    """Capture user-editable metadata fields from a registry entry before removal."""
    if entry_obj is None:
        return None
    raw_opts = getattr(entry_obj, "options", None) or {}
    raw_cats = getattr(entry_obj, "categories", None) or {}
    raw_caps = getattr(entry_obj, "capabilities", None) or {}
    return SimpleNamespace(
        name=getattr(entry_obj, "name", None),
        icon=getattr(entry_obj, "icon", None),
        area_id=getattr(entry_obj, "area_id", None),
        aliases=_str_aliases(entry_obj),
        labels=set(getattr(entry_obj, "labels", None) or ()),
        original_name=getattr(entry_obj, "original_name", None),
        config_entry_id=getattr(entry_obj, "config_entry_id", None),
        device_id=getattr(entry_obj, "device_id", None),
        original_icon=getattr(entry_obj, "original_icon", None),
        original_device_class=getattr(entry_obj, "original_device_class", None),
        entity_category=getattr(entry_obj, "entity_category", None),
        hidden_by=getattr(entry_obj, "hidden_by", None),
        disabled_by=getattr(entry_obj, "disabled_by", None),
        supported_features=getattr(entry_obj, "supported_features", None),
        capabilities=dict(raw_caps) if isinstance(raw_caps, Mapping) else {},
        options={str(k): dict(v) for k, v in raw_opts.items() if isinstance(v, Mapping)},
        categories=dict(raw_cats) if isinstance(raw_cats, Mapping) else {},
    )
def _restore_rebound_entry_state(
    ent_reg: Any,
    upd_fn: Callable[..., Any] | None,
    target_eid: str,
    old_snap: Any,
    cur_entry: Any,
) -> Any:
    """Restore ``hidden_by``, ``disabled_by``, ``categories``, and ``options`` lost on recreate."""
    if old_snap is None or not target_eid:
        return cur_entry
    if callable(upd_fn):
        kw: dict[str, Any] = {}
        for fld in ("hidden_by", "disabled_by"):
            val = getattr(old_snap, fld, None)
            if val is not None and getattr(cur_entry, fld, None) is None:
                kw[fld] = val
        cats = getattr(old_snap, "categories", None) or {}
        if cats and not getattr(cur_entry, "categories", None):
            kw["categories"] = dict(cats)
        if kw:
            try:
                upd_fn(target_eid, **kw)
            except Exception as err:
                _LOG.debug("Failed to restore registry state onto %s: %s", target_eid, err)
                for single_k, single_v in kw.items():
                    with contextlib.suppress(Exception):
                        upd_fn(target_eid, **{single_k: single_v})
            cur_entry = _util.get_entity_entry(ent_reg, target_eid) or cur_entry
    upd_opts = getattr(ent_reg, "async_update_entity_options", None)
    if callable(upd_opts):
        cur_opts = getattr(cur_entry, "options", None) or {}
        for opt_dom, opt_val in (getattr(old_snap, "options", None) or {}).items():
            if isinstance(opt_val, Mapping) and opt_dom not in cur_opts:
                with contextlib.suppress(Exception):
                    upd_opts(target_eid, opt_dom, dict(opt_val))
        cur_entry = _util.get_entity_entry(ent_reg, target_eid) or cur_entry
    return cur_entry
def _rebind_entity_id_clean(
    hass: Any,
    ent_reg: Any,
    upd_fn: Callable[..., Any] | None,
    domain: str,
    uid: str,
    cur_eid: str,
    target_eid: str,
    *,
    entry: Any = None,
    original_name: Any = None,
    is_live: bool = False,
    meta_sources: tuple[Any, ...] = (),
) -> tuple[bool, Any]:
    """Bind ``cur_eid`` to ``target_eid`` without Recorder rename errors when not live."""
    if not cur_eid or not target_eid:
        return False, None
    if cur_eid == target_eid:
        cur_entry = _util.get_entity_entry(ent_reg, cur_eid)
        if callable(upd_fn):
            for src in meta_sources:
                _copy_missing_metadata(upd_fn, cur_eid, src, cur_entry, include_sets=True)
                cur_entry = _util.get_entity_entry(ent_reg, cur_eid) or cur_entry
        return True, cur_entry

    rm_fn = getattr(ent_reg, "async_remove", None)
    get_or_create = getattr(ent_reg, "async_get_or_create", None)
    old_snap: Any = None
    if not is_live and uid and callable(rm_fn) and callable(get_or_create):
        old_snap = _snapshot_entry_metadata(_util.get_entity_entry(ent_reg, cur_eid))
        eff_orig_name = (
            original_name
            if original_name is not None
            else (getattr(old_snap, "original_name", None) if old_snap is not None else None)
        )
        eff_entry = entry
        if eff_entry is None and old_snap is not None and getattr(old_snap, "config_entry_id", None):
            eff_entry = _get_config_entry(hass, old_snap.config_entry_id)
        try:
            rm_fn(cur_eid)
            _remove_hass_state(hass, cur_eid)
            _purge_stale_tombstone(ent_reg, domain, uid, keep_eid=target_eid)
            reg_kw = _get_or_create_kwargs(
                get_or_create, target_eid, entry=eff_entry, original_name=eff_orig_name, snapshot=old_snap
            )
            created = get_or_create(domain, DOMAIN, uid, **reg_kw)
            created_eid = str(getattr(created, "entity_id", "") or "")
            if created_eid == target_eid:
                if callable(upd_fn):
                    all_sources = (*meta_sources, old_snap) if old_snap is not None else meta_sources
                    for src in all_sources:
                        _copy_missing_metadata(upd_fn, target_eid, src, created, include_sets=True)
                        created = _util.get_entity_entry(ent_reg, target_eid) or created
                created = _restore_rebound_entry_state(ent_reg, upd_fn, target_eid, old_snap, created)
                return True, created
            if created_eid:
                cur_eid = created_eid
        except Exception as err:
            _LOG.debug("Clean rebind %s -> %s fell back to update: %s", cur_eid, target_eid, err)

    if not callable(upd_fn):
        return False, None
    try:
        upd_fn(cur_eid, new_entity_id=target_eid)
    except Exception as err:
        _LOG.warning("Failed to rebind UniHome entity %s -> %s: %s", cur_eid, target_eid, err)
        return False, None
    cur_entry = _util.get_entity_entry(ent_reg, target_eid)
    all_sources = (*meta_sources, old_snap) if old_snap is not None else meta_sources
    for src in all_sources:
        _copy_missing_metadata(upd_fn, target_eid, src, cur_entry, include_sets=True)
        cur_entry = _util.get_entity_entry(ent_reg, target_eid) or cur_entry
    cur_entry = _restore_rebound_entry_state(ent_reg, upd_fn, target_eid, old_snap, cur_entry)
    return True, cur_entry
