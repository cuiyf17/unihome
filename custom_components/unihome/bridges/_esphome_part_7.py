from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'esphome' == '__init__' else _il.import_module('.esphome', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class UniHomeEspClimate(_UniHomeEspEntity, ClimateEntity):
    """Bridged ESPHome climate entity (including custom external_components)."""

    __slots__ = ("_builtin_fan_modes", "_builtin_presets")

    def __init__(self, bridge: EspHomeHaBridge, node_id: str, mac: str, info: Any, esp_kind: str) -> None:
        super().__init__(bridge, node_id, mac, info, esp_kind)
        raw_unit = str(getattr(getattr(info, "temperature_unit", None), "name", getattr(info, "temperature_unit", "")) or "")
        unit = UnitOfTemperature.FAHRENHEIT if "FAHRENHEIT" in raw_unit.upper() or raw_unit == "1" else UnitOfTemperature.CELSIUS
        set_temperature_unit(self, ClimateEntity, unit)
        _apply_esp_temp_range(
            self,
            info,
            min_attr="visual_min_temperature",
            max_attr="visual_max_temperature",
            step_attr="visual_target_temperature_step",
            prec_attr="visual_current_temperature_step",
        )

        modes: list[HVACMode] = []
        for raw_m in getattr(info, "supported_modes", None) or ():
            hm = _CLIMATE_INT_TO_HVAC.get(_esp_int(raw_m)) or _CLIMATE_NAME_TO_HVAC.get(
                str(getattr(raw_m, "name", raw_m) or "").upper()
            )
            if hm is not None and hm not in modes:
                modes.append(hm)
        if not modes:
            modes = [HVACMode.OFF, HVACMode.HEAT]
        self._attr_hvac_modes = modes

        self._builtin_fan_modes, all_fans = _collect_esp_modes(
            info, "supported_fan_modes", "supported_custom_fan_modes", _FAN_MODE_INT_TO_STR
        )
        self._attr_fan_modes = all_fans or None

        swing_list = _map_esp_modes(getattr(info, "supported_swing_modes", None), _SWING_MODE_INT_TO_STR)
        self._attr_swing_modes = list(dict.fromkeys(s for s in swing_list if s)) or None

        self._builtin_presets, all_presets = _collect_esp_modes(
            info, "supported_presets", "supported_custom_presets", _PRESET_INT_TO_STR
        )
        self._attr_preset_modes = all_presets or None

        min_h = _finite_float(getattr(info, "visual_min_humidity", None))
        max_h = _finite_float(getattr(info, "visual_max_humidity", None))
        if min_h is not None and max_h is not None and max_h > min_h:
            self._attr_min_humidity = min_h
            self._attr_max_humidity = max_h

        flags = int(getattr(info, "feature_flags", 0) or 0)
        two_pt = bool(getattr(info, "supports_two_point_target_temperature", False) or (flags & 2))
        tgt_hum = bool(getattr(info, "supports_target_humidity", False) or (flags & 16))
        feat = ClimateEntityFeature.TARGET_TEMPERATURE_RANGE if two_pt else ClimateEntityFeature.TARGET_TEMPERATURE
        if tgt_hum:
            feat |= ClimateEntityFeature.TARGET_HUMIDITY
        if all_fans:
            feat |= ClimateEntityFeature.FAN_MODE
        if self._attr_swing_modes:
            feat |= ClimateEntityFeature.SWING_MODE
        if all_presets:
            feat |= ClimateEntityFeature.PRESET_MODE
        if HVACMode.OFF in modes:
            feat |= ClimateEntityFeature.TURN_OFF
        if any(m != HVACMode.OFF for m in modes):
            feat |= ClimateEntityFeature.TURN_ON
        self._attr_supported_features = feat

    @property
    def hvac_mode(self) -> HVACMode | None:
        st = self._raw_state()
        if st is None or bool(getattr(st, "missing_state", False)):
            return None
        raw = getattr(st, "mode", None)
        return _CLIMATE_INT_TO_HVAC.get(_esp_int(raw)) or _CLIMATE_NAME_TO_HVAC.get(
            str(getattr(raw, "name", raw) or "").upper()
        )

    @property
    def hvac_action(self) -> Any:
        st = self._raw_state()
        if st is None or bool(getattr(st, "missing_state", False)):
            return None
        raw = getattr(st, "action", None)
        mapped = _CLIMATE_ACTION_MAP.get(_esp_int(raw)) or _CLIMATE_ACTION_MAP.get(
            str(getattr(raw, "name", raw) or "").upper()
        )
        if mapped is None:
            return None
        return _coerce_enum(HVACAction, mapped) or mapped

    native_current_temperature = _esp_float_prop("current_temperature")
    native_target_temperature = _esp_float_prop("target_temperature")
    native_target_temperature_low = _esp_float_prop("target_temperature_low")
    native_target_temperature_high = _esp_float_prop("target_temperature_high")
    current_humidity = _esp_float_prop("current_humidity")
    target_humidity = _esp_float_prop("target_humidity")

    def _mode_with_custom(self, custom_attr: str, raw_attr: str, table: Mapping[int, str]) -> str | None:
        st = self._raw_state()
        if st is None:
            return None
        custom = str(getattr(st, custom_attr, "") or "").strip()
        if custom:
            return custom
        raw = getattr(st, raw_attr, None)
        return table.get(_esp_int(raw))

    @property
    def fan_mode(self) -> str | None:
        return self._mode_with_custom("custom_fan_mode", "fan_mode", _FAN_MODE_INT_TO_STR)

    @property
    def swing_mode(self) -> str | None:
        st = self._raw_state()
        if st is None:
            return None
        raw = getattr(st, "swing_mode", None)
        return _SWING_MODE_INT_TO_STR.get(_esp_int(raw))

    @property
    def preset_mode(self) -> str | None:
        return self._mode_with_custom("custom_preset", "preset", _PRESET_INT_TO_STR)

    def _encode_hvac_mode(self, mode: HVACMode | str) -> Any:
        hm = mode if isinstance(mode, HVACMode) else _CLIMATE_NAME_TO_HVAC.get(str(mode).upper())
        if hm is None:
            hm = _coerce_enum(HVACMode, str(mode).lower())
        code = _HVAC_TO_CLIMATE_INT.get(hm, 0)
        return _esp_model_enum("ClimateMode", code)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        await self._bridge.manager.send_climate(
            self._node_id, self._key, mode=self._encode_hvac_mode(hvac_mode)
        )

    async def async_set_temperature(self, **kwargs: Any) -> None:
        cmd: dict[str, Any] = {}
        if kwargs.get("hvac_mode") is not None:
            cmd["mode"] = self._encode_hvac_mode(kwargs["hvac_mode"])
        if ATTR_TEMPERATURE in kwargs and kwargs[ATTR_TEMPERATURE] is not None:
            cmd["target_temperature"] = float(kwargs[ATTR_TEMPERATURE])
        if kwargs.get("target_temp_low") is not None:
            cmd["target_temperature_low"] = float(kwargs["target_temp_low"])
        if kwargs.get("target_temp_high") is not None:
            cmd["target_temperature_high"] = float(kwargs["target_temp_high"])
        if cmd:
            await self._bridge.manager.send_climate(self._node_id, self._key, **cmd)

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        low = str(fan_mode).strip().lower()
        if low in self._builtin_fan_modes and low in _FAN_MODE_STR_TO_INT:
            await self._bridge.manager.send_climate(
                self._node_id, self._key, fan_mode=_esp_model_enum("ClimateFanMode", _FAN_MODE_STR_TO_INT[low])
            )
        else:
            await self._bridge.manager.send_climate(self._node_id, self._key, custom_fan_mode=str(fan_mode))

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        code = _SWING_MODE_STR_TO_INT.get(str(swing_mode).strip().lower(), 0)
        await self._bridge.manager.send_climate(
            self._node_id, self._key, swing_mode=_esp_model_enum("ClimateSwingMode", code)
        )

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        low = str(preset_mode).strip().lower()
        if low in self._builtin_presets and low in _PRESET_STR_TO_INT:
            await self._bridge.manager.send_climate(
                self._node_id, self._key, preset=_esp_model_enum("ClimatePreset", _PRESET_STR_TO_INT[low])
            )
        else:
            await self._bridge.manager.send_climate(self._node_id, self._key, custom_preset=str(preset_mode))

    async def async_set_humidity(self, humidity: int) -> None:
        await self._bridge.manager.send_climate(self._node_id, self._key, target_humidity=float(humidity))

    async def async_turn_on(self) -> None:
        for cand in (HVACMode.AUTO, HVACMode.HEAT_COOL, HVACMode.HEAT, HVACMode.COOL):
            if cand in self._attr_hvac_modes:
                await self.async_set_hvac_mode(cand)
                return
        non_off = [m for m in self._attr_hvac_modes if m != HVACMode.OFF]
        if non_off:
            await self.async_set_hvac_mode(non_off[0])

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)
