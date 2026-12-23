from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'esphome' == '__init__' else _il.import_module('.esphome', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EspBaseEntity(Entity):
    """Common device/state/suffix-reclaim base for bridged ESPHome entities."""

    _unrecorded_attributes = getattr(Entity, "_unrecorded_attributes", frozenset())

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        own = cls.__dict__.get("_unrecorded_attributes")
        if own is not None and not _EspBaseEntity._unrecorded_attributes.issubset(own):
            return
        merged: set[str] = set()
        for base in cls.__mro__:
            attrs = getattr(base, "_unrecorded_attributes", None)
            if attrs:
                merged.update(attrs)
        if merged:
            cls._unrecorded_attributes = frozenset(merged)

    __slots__ = ("_bridge", "_cached_device_info", "_mac", "_node_id", "_removed")

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, bridge: EspHomeHaBridge, node_id: str, mac: str) -> None:
        self._bridge = bridge
        self._node_id = node_id
        self._mac = mac.upper()
        self._removed: bool = False
        self._cached_device_info: DeviceInfo | None = None

    def _can_write_state(self) -> bool:
        if self._removed or self.hass is None or getattr(self, "enabled", True) is False:
            return False
        reg_entry = getattr(self, "registry_entry", None)
        if reg_entry is not None and (
            getattr(reg_entry, "disabled", False) or getattr(reg_entry, "disabled_by", None) is not None
        ):
            return False
        return True

    def add_to_platform_abort(self) -> None:
        self._removed = True
        self._bridge.on_entity_removed(self)
        sup = getattr(super(), "add_to_platform_abort", None)
        if callable(sup):
            sup()

    async def async_added_to_hass(self) -> None:
        self._removed = False
        await super().async_added_to_hass()

    async def async_will_remove_from_hass(self) -> None:
        self._removed = True
        self._bridge.on_entity_removed(self)
        await super().async_will_remove_from_hass()

    @property
    def device_info(self) -> DeviceInfo:
        if self._cached_device_info is None:
            self._cached_device_info = self._bridge.build_device_info(self._node_id, self._mac)
        return self._cached_device_info

    async def _reclaim_on_suffix(self, domain: str | None = None) -> None:
        eid = str(getattr(self, "entity_id", "") or "")
        if _ESP_SUFFIX_RE.match(eid):
            self._bridge.schedule_reclaim_suffixed(domain=domain)
class _UniHomeEspEntity(_EspBaseEntity):
    """Base mixin shared by all bridged ESPHome HA entities."""

    __slots__ = (
        "_key",
        "_last_snap",
    )

    def __init__(
        self,
        bridge: EspHomeHaBridge,
        node_id: str,
        mac: str,
        info: Any,
        esp_kind: str,
    ) -> None:
        super().__init__(bridge, node_id, mac)
        self._key = int(info.key)
        self._last_snap: Any = None
        object_id = str(getattr(info, "object_id", "") or "").strip()
        self._attr_name = str(getattr(info, "name", "") or f"{esp_kind}_{self._key}")
        if object_id:
            self._attr_suggested_object_id = object_id
        self._attr_unique_id = esphome_unique_id(self._mac, esp_kind, self._attr_name)
        icon = str(getattr(info, "icon", "") or "").strip()
        if icon:
            self._attr_icon = icon
        self._attr_entity_category = _coerce_entity_category(getattr(info, "entity_category", None))
        self._attr_entity_registry_enabled_default = not bool(
            getattr(info, "disabled_by_default", False)
        )

    def _raw_state(self) -> Any:
        mgr = self._bridge.manager
        nodes = getattr(mgr, "_nodes", None)
        if isinstance(nodes, Mapping):
            rt = nodes.get(self._node_id)
            return rt.raw_states.get(self._key) if rt is not None else None
        raw_fn = getattr(mgr, "raw_state", None)
        if callable(raw_fn):
            return raw_fn(self._node_id, self._key)
        return mgr.raw_states(self._node_id).get(self._key)

    def _valid_state(self) -> Any:
        st = self._raw_state()
        if st is None or bool(getattr(st, "missing_state", False)):
            return None
        return getattr(st, "state", None)

    @property
    def available(self) -> bool:
        if not self._bridge.is_node_connected(self._node_id):
            return False
        st = self._raw_state()
        return not (st is not None and bool(getattr(st, "missing_state", False)))

    def notify_state(self) -> None:
        if not self._can_write_state():
            return
        snap = (self.available, self._raw_state())
        if snap == self._last_snap:
            return
        self._last_snap = snap
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        await self._reclaim_on_suffix()
_ESP_JITTER_WINDOW_S = 60.0
_ESP_JITTER_DEADBAND: dict[str, float] = {
    "temperature": 0.15,
    "humidity": 0.5,
    "carbon_dioxide": 15.0,
    "volatile_organic_compounds": 15.0,
    "volatile_organic_compounds_parts": 15.0,
}
class UniHomeEspSensor(_UniHomeEspEntity, SensorEntity):
    """Bridged ESPHome numeric or text sensor."""

    __slots__ = ("_dec", "_coalesce_handle", "_skip_throttle", "_last_emit_ts")
    _unrecorded_attributes = getattr(SensorEntity, "_unrecorded_attributes", frozenset()) | frozenset({"full_value"})

    def __init__(self, bridge: EspHomeHaBridge, node_id: str, mac: str, info: Any, esp_kind: str) -> None:
        super().__init__(bridge, node_id, mac, info, esp_kind)
        self._coalesce_handle: Any = None
        self._last_emit_ts: float = 0.0
        is_text = esp_kind == "text_sensor"
        self._skip_throttle = is_text
        self._dec: int | None = None
        self._attr_device_class = _coerce_enum(SensorDeviceClass, getattr(info, "device_class", None))
        self._attr_force_update = bool(getattr(info, "force_update", False))
        if not is_text:
            unit = str(getattr(info, "unit_of_measurement", "") or "").strip()
            self._attr_native_unit_of_measurement = unit or None
            dec = getattr(info, "accuracy_decimals", None)
            if isinstance(dec, int) and not isinstance(dec, bool) and 0 <= dec <= 6:
                self._attr_suggested_display_precision = dec
                self._dec = dec
            sc = getattr(info, "state_class", None)
            if isinstance(sc, int) and sc in _STATE_CLASS_INT_MAP:
                self._attr_state_class = _coerce_enum(SensorStateClass, _STATE_CLASS_INT_MAP[sc])
            elif sc not in (None, 0, ""):
                self._attr_state_class = _coerce_enum(SensorStateClass, str(getattr(sc, "name", sc)))

    def _cancel_coalesce(self) -> None:
        handle = self._coalesce_handle
        if handle is not None:
            self._coalesce_handle = None
            cancel = getattr(handle, "cancel", None)
            if callable(cancel):
                cancel()

    def _snapshot(self) -> tuple[Any, Any, str | None]:
        avail = self.available
        val = self.native_value
        raw = self._valid_state()
        full = raw if isinstance(raw, str) and len(raw) > 255 else None
        return (avail, val, full)

    def _jitter_deadband(self) -> float | None:
        raw_dc = getattr(self, "_attr_device_class", None)
        dc_key = str(getattr(raw_dc, "value", raw_dc) or "")
        if _ESP_NATIVE_DEADBAND is not None and dc_key:
            return _ESP_NATIVE_DEADBAND(dc_key, 0.0)
        return _ESP_JITTER_DEADBAND.get(dc_key)

    def _within_jitter_deadband(self, prev_val: Any, cur_val: Any) -> bool:
        if self._skip_throttle:
            return False
        if getattr(self, "_attr_state_class", None) != SensorStateClass.MEASUREMENT:
            return False
        last_ts = getattr(self, "_last_emit_ts", 0.0)
        if last_ts <= 0.0:
            return False
        if (
            not isinstance(prev_val, (int, float))
            or isinstance(prev_val, bool)
            or not isinstance(cur_val, (int, float))
            or isinstance(cur_val, bool)
        ):
            return False
        pv_f, cv_f = float(prev_val), float(cur_val)
        if not (math.isfinite(pv_f) and math.isfinite(cv_f)):
            return False
        raw_dc = getattr(self, "_attr_device_class", None)
        dc_key = str(getattr(raw_dc, "value", raw_dc) or "")
        elapsed = time.monotonic() - last_ts
        if _ESP_NATIVE_SUPPRESS is not None and dc_key:
            return bool(_ESP_NATIVE_SUPPRESS(dc_key, pv_f, cv_f, elapsed, _ESP_JITTER_WINDOW_S))
        db = self._jitter_deadband()
        return db is not None and elapsed < _ESP_JITTER_WINDOW_S and abs(cv_f - pv_f) < db

    def _flush_coalesced_write(self) -> None:
        self._coalesce_handle = None
        if not self._can_write_state():
            return
        snap = self._snapshot()
        prev = self._last_snap
        if not bool(getattr(self, "_attr_force_update", False)) and (
            snap == prev
            or (prev is not None and prev[0] == snap[0] and self._within_jitter_deadband(prev[1], snap[1]))
        ):
            return
        self._last_snap = snap
        self._last_emit_ts = time.monotonic()
        self.async_write_ha_state()

    def _schedule_coalesced_write(self) -> None:
        if self._coalesce_handle is not None:
            return
        delay = 15.0 if self._jitter_deadband() is not None else 5.0
        loop = getattr(self.hass, "loop", None)
        if loop is None:
            with contextlib.suppress(RuntimeError):
                loop = asyncio.get_running_loop()
        call_later = getattr(loop, "call_later", None) if loop is not None else None
        if callable(call_later):
            self._coalesce_handle = call_later(delay, self._flush_coalesced_write)
        else:
            self._flush_coalesced_write()

    def notify_state(self) -> None:
        if not self._can_write_state():
            self._cancel_coalesce()
            return
        snap = self._snapshot()
        if bool(getattr(self, "_attr_force_update", False)):
            self._cancel_coalesce()
            self._last_snap = snap
            self._last_emit_ts = time.monotonic()
            self.async_write_ha_state()
            return
        prev = self._last_snap
        if snap == prev or (
            prev is not None and prev[0] == snap[0] and self._within_jitter_deadband(prev[1], snap[1])
        ):
            self._cancel_coalesce()
            return
        if self._skip_throttle or prev is None or prev[0] != snap[0] or prev[1] is None or snap[1] is None:
            self._cancel_coalesce()
            self._last_snap = snap
            self._last_emit_ts = time.monotonic()
            self.async_write_ha_state()
            return
        self._schedule_coalesced_write()

    def add_to_platform_abort(self) -> None:
        self._cancel_coalesce()
        super().add_to_platform_abort()

    async def async_will_remove_from_hass(self) -> None:
        self._cancel_coalesce()
        await super().async_will_remove_from_hass()

    @property
    def native_value(self) -> Any:
        val = self._valid_state()
        if val is None:
            return None
        if isinstance(val, float):
            if math.isnan(val):
                return None
            if self._dec is not None:
                return round(val, self._dec)
            if abs(val) < 1e9 and not val.is_integer():
                return round(val, 4)
            return val
        if isinstance(val, str) and len(val) > 255:
            return val[:252] + "..."
        return val

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        st = self._raw_state()
        val = getattr(st, "state", None) if st is not None else None
        if isinstance(val, str) and len(val) > 255:
            return {"full_value": val}
        return None
class UniHomeEspBinarySensor(_UniHomeEspEntity, BinarySensorEntity):
    """Bridged ESPHome binary sensor."""

    __slots__ = ()
    is_on = _esp_bool_prop(valid=True)

    def __init__(self, bridge: EspHomeHaBridge, node_id: str, mac: str, info: Any, esp_kind: str) -> None:
        super().__init__(bridge, node_id, mac, info, esp_kind)
        self._attr_device_class = _coerce_enum(BinarySensorDeviceClass, getattr(info, "device_class", None))
class UniHomeEspSwitch(_UniHomeEspEntity, SwitchEntity):
    """Bridged ESPHome switch."""

    __slots__ = ()
    is_on = _esp_bool_prop(valid=True)

    def __init__(self, bridge: EspHomeHaBridge, node_id: str, mac: str, info: Any, esp_kind: str) -> None:
        super().__init__(bridge, node_id, mac, info, esp_kind)
        self._attr_device_class = _coerce_enum(SwitchDeviceClass, getattr(info, "device_class", None))
        obj_id = str(getattr(info, "object_id", "") or "").strip()
        is_aux = bool(_AUX_SWITCH_RE.search(f"{obj_id} {self._attr_name}"))
        if self._attr_entity_category is None and is_aux:
            self._attr_entity_category = EntityCategory.CONFIG
        elif self._attr_device_class is None and self._attr_entity_category is None:
            dinfo = _mgr_device_info(bridge.manager, node_id)
            dev_txt = " ".join(
                str(dinfo.get(k) or "")
                for k in ("name", "friendly_name", "model", "project_name")
            )
            if _PLUG_HINT_RE.search(f"{dev_txt} {node_id} {obj_id} {self._attr_name}"):
                self._attr_device_class = SwitchDeviceClass.OUTLET
        self._attr_assumed_state = bool(getattr(info, "assumed_state", False))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._bridge.manager.send_switch(self._node_id, self._key, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._bridge.manager.send_switch(self._node_id, self._key, False)
class UniHomeEspNumber(_UniHomeEspEntity, NumberEntity):
    """Bridged ESPHome number entity."""

    __slots__ = ()

    def __init__(self, bridge: EspHomeHaBridge, node_id: str, mac: str, info: Any, esp_kind: str) -> None:
        super().__init__(bridge, node_id, mac, info, esp_kind)
        self._attr_native_min_value = float(getattr(info, "min_value", 0.0) or 0.0)
        max_v = getattr(info, "max_value", 100.0)
        self._attr_native_max_value = float(100.0 if max_v is None else max_v)
        step = float(getattr(info, "step", 1.0) or 1.0)
        self._attr_native_step = step if step > 0 else 1.0
        unit = str(getattr(info, "unit_of_measurement", "") or "").strip()
        self._attr_native_unit_of_measurement = unit or None
        self._attr_device_class = _coerce_enum(NumberDeviceClass, getattr(info, "device_class", None))
        raw_mode = getattr(info, "mode", 0)
        if isinstance(raw_mode, int):
            self._attr_mode = _NUMBER_MODE_INT_MAP.get(raw_mode, NumberMode.AUTO)
        else:
            self._attr_mode = _coerce_enum(NumberMode, str(getattr(raw_mode, "name", raw_mode))) or NumberMode.AUTO

    @property
    def native_value(self) -> float | None:
        val = self._valid_state()
        if val is None:
            return None
        fval = float(val)
        return None if math.isnan(fval) else fval

    async def async_set_native_value(self, value: float) -> None:
        await self._bridge.manager.send_number(self._node_id, self._key, float(value))
class UniHomeEspButton(_UniHomeEspEntity, ButtonEntity):
    """Bridged ESPHome button entity."""

    __slots__ = ()

    def __init__(self, bridge: EspHomeHaBridge, node_id: str, mac: str, info: Any, esp_kind: str) -> None:
        super().__init__(bridge, node_id, mac, info, esp_kind)
        self._attr_device_class = _coerce_enum(ButtonDeviceClass, getattr(info, "device_class", None))

    @property
    def available(self) -> bool:
        return self._bridge.is_node_connected(self._node_id)

    async def async_press(self) -> None:
        await self._bridge.manager.send_button(self._node_id, self._key)
class UniHomeEspSelect(_UniHomeEspEntity, SelectEntity):
    """Bridged ESPHome select entity."""

    __slots__ = ()

    def __init__(self, bridge: EspHomeHaBridge, node_id: str, mac: str, info: Any, esp_kind: str) -> None:
        super().__init__(bridge, node_id, mac, info, esp_kind)
        self._attr_options = [str(o) for o in (getattr(info, "options", None) or [])]

    @property
    def current_option(self) -> str | None:
        val = self._valid_state()
        return None if val is None else str(val)

    async def async_select_option(self, option: str) -> None:
        await self._bridge.manager.send_select(self._node_id, self._key, option)
class UniHomeEspLight(_UniHomeEspEntity, LightEntity):
    """Bridged ESPHome light entity."""

    __slots__ = ()

    def __init__(self, bridge: EspHomeHaBridge, node_id: str, mac: str, info: Any, esp_kind: str) -> None:
        super().__init__(bridge, node_id, mac, info, esp_kind)
        obj_id = str(getattr(info, "object_id", "") or "").strip()
        if self._attr_entity_category is None and _AUX_LIGHT_RE.search(f"{obj_id} {self._attr_name}"):
            self._attr_entity_category = EntityCategory.CONFIG
        modes = self._map_color_modes(getattr(info, "supported_color_modes", None) or [])
        self._attr_supported_color_modes = modes
        effects = [str(e) for e in (getattr(info, "effects", None) or []) if str(e)]
        self._attr_effect_list = effects or None
        if effects:
            self._attr_supported_features = LightEntityFeature.EFFECT
        min_k = _mireds_to_kelvin(getattr(info, "max_mireds", None))
        max_k = _mireds_to_kelvin(getattr(info, "min_mireds", None))
        if min_k:
            self._attr_min_color_temp_kelvin = min_k
        if max_k:
            self._attr_max_color_temp_kelvin = max_k

    @classmethod
    def _map_color_modes(cls, raw_modes: list[Any]) -> set[ColorMode]:
        out: set[ColorMode] = set()
        for m in raw_modes:
            cm = cls._map_color_mode_single(m)
            if cm is not None:
                out.add(cm)
        if len(out) > 1:
            out.discard(ColorMode.ONOFF)
            out.discard(ColorMode.BRIGHTNESS)
        if not out:
            out.add(ColorMode.ONOFF)
        return out

    @staticmethod
    def _map_color_mode_single(m: Any) -> ColorMode | None:
        val = int(m) if isinstance(m, int) else -1
        name = str(getattr(m, "name", m) or "").upper()
        if val in (35, 39, 47, 51) or "RGB" in name:
            return ColorMode.RGB
        if val in (11, 19) or "COLOR_TEMP" in name:
            return ColorMode.COLOR_TEMP
        if val == 7 or name == "WHITE":
            return ColorMode.WHITE
        if val in (2, 3) or "BRIGHTNESS" in name:
            return ColorMode.BRIGHTNESS
        if val == 1 or "ON_OFF" in name or "ONOFF" in name:
            return ColorMode.ONOFF
        return None

    is_on = _esp_bool_prop()

    @property
    def color_mode(self) -> ColorMode:
        st = self._raw_state()
        raw_cm = getattr(st, "color_mode", None) if st is not None else None
        if raw_cm is not None:
            cm = self._map_color_mode_single(raw_cm)
            if cm is not None and cm in self._attr_supported_color_modes:
                return cm
        return next(iter(self._attr_supported_color_modes), ColorMode.ONOFF)

    @property
    def brightness(self) -> int | None:
        if self._attr_supported_color_modes == {ColorMode.ONOFF}:
            return None
        st = self._raw_state()
        b = getattr(st, "brightness", None) if st is not None else None
        if b is None or (isinstance(b, float) and math.isnan(b)):
            return None
        return max(0, min(255, round(float(b) * 255.0)))

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        st = self._raw_state()
        if st is None:
            return None
        r = getattr(st, "red", None)
        g = getattr(st, "green", None)
        b = getattr(st, "blue", None)
        if r is None or g is None or b is None:
            return None
        return (
            max(0, min(255, round(float(r) * 255.0))),
            max(0, min(255, round(float(g) * 255.0))),
            max(0, min(255, round(float(b) * 255.0))),
        )

    @property
    def color_temp_kelvin(self) -> int | None:
        st = self._raw_state()
        ct = getattr(st, "color_temperature", None) if st is not None else None
        return _mireds_to_kelvin(ct)

    @property
    def effect(self) -> str | None:
        st = self._raw_state()
        eff = getattr(st, "effect", None) if st is not None else None
        return str(eff) if eff else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        cmd: dict[str, Any] = {"state": True}
        if ATTR_BRIGHTNESS in kwargs:
            cmd["brightness"] = max(0.0, min(1.0, float(kwargs[ATTR_BRIGHTNESS]) / 255.0))
        if ATTR_RGB_COLOR in kwargs:
            r, g, b = kwargs[ATTR_RGB_COLOR]
            cmd["rgb"] = (float(r) / 255.0, float(g) / 255.0, float(b) / 255.0)
        if ATTR_COLOR_TEMP_KELVIN in kwargs:
            mireds = _kelvin_to_mireds(kwargs[ATTR_COLOR_TEMP_KELVIN])
            if mireds is not None:
                cmd["color_temperature"] = mireds
        if ATTR_EFFECT in kwargs:
            cmd["effect"] = str(kwargs[ATTR_EFFECT])
        await self._bridge.manager.send_light(self._node_id, self._key, **cmd)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._bridge.manager.send_light(self._node_id, self._key, state=False)
