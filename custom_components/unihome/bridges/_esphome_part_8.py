from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'esphome' == '__init__' else _il.import_module('.esphome', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class UniHomeEspCover(_UniHomeEspEntity, CoverEntity):
    """Bridged ESPHome cover entity."""

    __slots__ = ()

    def __init__(self, bridge: EspHomeHaBridge, node_id: str, mac: str, info: Any, esp_kind: str) -> None:
        super().__init__(bridge, node_id, mac, info, esp_kind)
        self._attr_device_class = _coerce_enum(CoverDeviceClass, getattr(info, "device_class", None))
        self._attr_assumed_state = bool(getattr(info, "assumed_state", False))
        feat = CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE
        if getattr(info, "supports_position", False):
            feat |= CoverEntityFeature.SET_POSITION
        if getattr(info, "supports_stop", True):
            feat |= CoverEntityFeature.STOP
        if getattr(info, "supports_tilt", False):
            feat |= CoverEntityFeature.SET_TILT_POSITION
        self._attr_supported_features = feat

    current_cover_position = _esp_pct_prop("position")
    current_cover_tilt_position = _esp_pct_prop("tilt")
    is_opening = _esp_int_eq_prop(1, "current_operation")
    is_closing = _esp_int_eq_prop(2, "current_operation")

    @property
    def is_closed(self) -> bool | None:
        pos = self.current_cover_position
        return None if pos is None else pos == 0

    async def async_open_cover(self, **kwargs: Any) -> None:
        await self._bridge.manager.send_cover(self._node_id, self._key, position=1.0)

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self._bridge.manager.send_cover(self._node_id, self._key, position=0.0)

    async def async_stop_cover(self, **kwargs: Any) -> None:
        await self._bridge.manager.send_cover(self._node_id, self._key, stop=True)

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        pos = _finite_float(kwargs.get(ATTR_POSITION))
        if pos is not None:
            await self._bridge.manager.send_cover(
                self._node_id, self._key, position=max(0.0, min(1.0, pos / 100.0))
            )

    async def async_set_cover_tilt_position(self, **kwargs: Any) -> None:
        tilt = _finite_float(kwargs.get(ATTR_TILT_POSITION))
        if tilt is not None:
            await self._bridge.manager.send_cover(
                self._node_id, self._key, tilt=max(0.0, min(1.0, tilt / 100.0))
            )
class UniHomeEspFan(_UniHomeEspEntity, FanEntity):
    """Bridged ESPHome fan entity."""

    __slots__ = ()

    def __init__(self, bridge: EspHomeHaBridge, node_id: str, mac: str, info: Any, esp_kind: str) -> None:
        super().__init__(bridge, node_id, mac, info, esp_kind)
        sc = int(getattr(info, "supported_speed_count", 0) or 0)
        self._attr_speed_count = max(1, sc) if sc > 0 else 100
        presets = [str(p) for p in (getattr(info, "supported_preset_modes", None) or ()) if str(p)]
        self._attr_preset_modes = presets or None
        feat = FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF
        if getattr(info, "supports_speed", False):
            feat |= FanEntityFeature.SET_SPEED
        if getattr(info, "supports_oscillation", False):
            feat |= FanEntityFeature.OSCILLATE
        if getattr(info, "supports_direction", False):
            feat |= FanEntityFeature.DIRECTION
        if presets:
            feat |= FanEntityFeature.PRESET_MODE
        self._attr_supported_features = feat

    is_on = _esp_bool_prop()
    oscillating = _esp_bool_prop("oscillating")

    @property
    def percentage(self) -> int | None:
        st = self._raw_state()
        if st is None:
            return None
        if not bool(getattr(st, "state", False)):
            return 0
        lvl = _esp_int(getattr(st, "speed_level", None))
        if lvl is None:
            return None
        return max(0, min(100, round(lvl * 100.0 / float(self._attr_speed_count))))

    @property
    def current_direction(self) -> str | None:
        st = self._raw_state()
        if st is None:
            return None
        d = _esp_int(getattr(st, "direction", None))
        return "reverse" if d == 1 else ("forward" if d == 0 else None)

    @property
    def preset_mode(self) -> str | None:
        st = self._raw_state()
        p = str(getattr(st, "preset_mode", "") or "").strip() if st is not None else ""
        return p or None

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        cmd: dict[str, Any] = {"state": True}
        if percentage is not None:
            if percentage <= 0:
                await self.async_turn_off()
                return
            cmd["speed_level"] = max(1, min(self._attr_speed_count, round(percentage * self._attr_speed_count / 100.0)))
        if preset_mode is not None:
            cmd["preset_mode"] = str(preset_mode)
        await self._bridge.manager.send_fan(self._node_id, self._key, **cmd)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._bridge.manager.send_fan(self._node_id, self._key, state=False)

    async def async_set_percentage(self, percentage: int) -> None:
        await self.async_turn_on(percentage=percentage)

    async def async_oscillate(self, oscillating: bool) -> None:
        await self._bridge.manager.send_fan(self._node_id, self._key, oscillating=bool(oscillating))

    async def async_set_direction(self, direction: str) -> None:
        code = 1 if str(direction).lower() == "reverse" else 0
        await self._bridge.manager.send_fan(
            self._node_id, self._key, direction=_esp_model_enum("FanDirection", code)
        )

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        await self._bridge.manager.send_fan(self._node_id, self._key, preset_mode=str(preset_mode))
class UniHomeEspLock(_UniHomeEspEntity, LockEntity):
    """Bridged ESPHome lock entity."""

    __slots__ = ()

    def __init__(self, bridge: EspHomeHaBridge, node_id: str, mac: str, info: Any, esp_kind: str) -> None:
        super().__init__(bridge, node_id, mac, info, esp_kind)
        self._attr_assumed_state = bool(getattr(info, "assumed_state", False))
        cf = str(getattr(info, "code_format", "") or "").strip()
        if cf:
            self._attr_code_format = cf
        if getattr(info, "supports_open", False):
            self._attr_supported_features = LockEntityFeature.OPEN

    is_jammed = _esp_int_eq_prop(3)
    is_locking = _esp_int_eq_prop(4)
    is_unlocking = _esp_int_eq_prop(5)

    @property
    def is_locked(self) -> bool | None:
        st = self._raw_state()
        code = _esp_int(getattr(st, "state", None)) if st is not None else None
        return True if code == 1 else (False if code == 2 else None)

    async def async_lock(self, **kwargs: Any) -> None:
        await self._bridge.manager.send_lock(
            self._node_id, self._key, _esp_model_enum("LockCommand", 1), code=kwargs.get("code")
        )

    async def async_unlock(self, **kwargs: Any) -> None:
        await self._bridge.manager.send_lock(
            self._node_id, self._key, _esp_model_enum("LockCommand", 0), code=kwargs.get("code")
        )

    async def async_open(self, **kwargs: Any) -> None:
        await self._bridge.manager.send_lock(
            self._node_id, self._key, _esp_model_enum("LockCommand", 2), code=kwargs.get("code")
        )
class UniHomeEspText(_UniHomeEspEntity, TextEntity):
    """Bridged ESPHome text entity."""

    __slots__ = ()

    def __init__(self, bridge: EspHomeHaBridge, node_id: str, mac: str, info: Any, esp_kind: str) -> None:
        super().__init__(bridge, node_id, mac, info, esp_kind)
        self._attr_native_min = max(0, int(getattr(info, "min_length", 0) or 0))
        max_len = int(getattr(info, "max_length", 255) or 255)
        self._attr_native_max = max(max(1, self._attr_native_min), min(255, max_len))
        pat = str(getattr(info, "pattern", "") or "").strip()
        if pat:
            self._attr_pattern = pat
        raw_mode = getattr(info, "mode", 0)
        self._attr_mode = TextMode.PASSWORD if _esp_int(raw_mode) == 1 else TextMode.TEXT

    @property
    def native_value(self) -> str | None:
        val = self._valid_state()
        return None if val is None else str(val)

    async def async_set_value(self, value: str) -> None:
        await self._bridge.manager.send_text(
            self._node_id, self._key, str(value)[: self._attr_native_max]
        )
class UniHomeEspWaterHeater(_UniHomeEspEntity, WaterHeaterEntity):
    """Bridged ESPHome water_heater entity."""

    __slots__ = ()
    native_current_temperature = _esp_float_prop("current_temperature")
    native_target_temperature = _esp_float_prop("target_temperature")

    def __init__(self, bridge: EspHomeHaBridge, node_id: str, mac: str, info: Any, esp_kind: str) -> None:
        super().__init__(bridge, node_id, mac, info, esp_kind)
        set_temperature_unit(self, WaterHeaterEntity, UnitOfTemperature.CELSIUS)
        _apply_esp_temp_range(
            self,
            info,
            min_attr="min_temperature",
            max_attr="max_temperature",
            step_attr="target_temperature_step",
        )
        modes = _map_esp_modes(getattr(info, "supported_modes", None), _WH_MODE_INT_TO_STR)
        self._attr_operation_list = list(dict.fromkeys(m for m in modes if m)) or [STATE_OFF, "eco"]
        self._attr_supported_features = (
            WaterHeaterEntityFeature.TARGET_TEMPERATURE
            | WaterHeaterEntityFeature.OPERATION_MODE
            | WaterHeaterEntityFeature.ON_OFF
        )

    @property
    def current_operation(self) -> str | None:
        st = self._raw_state()
        if st is None:
            return None
        code = _esp_int(getattr(st, "mode", None))
        return _WH_MODE_INT_TO_STR.get(code) if code is not None else None

    async def async_set_temperature(self, **kwargs: Any) -> None:
        cmd: dict[str, Any] = {}
        if ATTR_TEMPERATURE in kwargs and kwargs[ATTR_TEMPERATURE] is not None:
            cmd["target_temperature"] = float(kwargs[ATTR_TEMPERATURE])
        if kwargs.get("operation_mode") is not None:
            cmd["mode"] = _WH_MODE_STR_TO_INT.get(str(kwargs["operation_mode"]).lower(), 0)
        if cmd:
            await self._bridge.manager.send_water_heater(self._node_id, self._key, **cmd)

    async def async_set_operation_mode(self, operation_mode: str) -> None:
        code = _WH_MODE_STR_TO_INT.get(str(operation_mode).lower(), 0)
        await self._bridge.manager.send_water_heater(self._node_id, self._key, mode=code)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._bridge.manager.send_water_heater(self._node_id, self._key, on=True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._bridge.manager.send_water_heater(self._node_id, self._key, on=False)
