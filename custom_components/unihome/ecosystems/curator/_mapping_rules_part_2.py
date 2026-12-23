from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mapping_rules' == '__init__' else _il.import_module('.mapping_rules', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def resolve_homekit_mapping(
    rec: EntityRecord,
    cluster_members: Iterable[EntityRecord] = (),
) -> dict[str, Any]:
    """Resolve exact HomeKit accessory type, HAP service, linked sensors, and coverage."""
    dom = rec.domain
    attrs = _merged_attrs(rec)
    dc = rec.device_class
    sf_present = "supported_features" in attrs and attrs.get("supported_features") is not None
    sf = _safe_int(attrs.get("supported_features"), 0)
    linked = discover_homekit_linked_sensors(rec, cluster_members)

    supported = True
    unsupported_reason = ""
    accessory_type = ""
    hap_service = ""
    config_type = ""
    needs_accessory_mode = False
    natively_covered: set[str] = set()
    device_class_fix = ""

    if dom == "climate":
        if _climate_uses_heater_cooler(rec):
            accessory_type, hap_service, config_type = "HeaterCooler", "HeaterCooler", "heater_cooler"
        else:
            accessory_type, hap_service, config_type = "Thermostat", "Thermostat", "thermostat"
        natively_covered.add("temperature")
        if attrs.get("current_humidity") is not None or (sf & 4):
            natively_covered.add("humidity")
    elif dom == "fan":
        config_type = _infer_fan_config_type(rec)
        if config_type == "air_purifier":
            accessory_type, hap_service = "AirPurifier", "AirPurifier"
            if "linked_pm25_sensor" in linked:
                natively_covered.add("pm25")
            if "linked_humidity_sensor" in linked:
                natively_covered.add("humidity")
            if "linked_temperature_sensor" in linked:
                natively_covered.add("temperature")
        else:
            accessory_type, hap_service = "Fan", "Fanv2"
    elif dom == "humidifier":
        accessory_type, hap_service = "HumidifierDehumidifier", "HumidifierDehumidifier"
        if dc != "dehumidifier" and _DEHUMIDIFIER_HINT_RE.search(_text_blob(rec)):
            device_class_fix = "dehumidifier"
        if attrs.get("current_humidity") is not None or "linked_humidity_sensor" in linked:
            natively_covered.add("humidity")
    elif dom == "switch":
        config_type = _infer_switch_config_type(rec)
        if config_type == "outlet":
            accessory_type, hap_service = "Outlet", "Outlet"
            if dc != "outlet":
                device_class_fix = "outlet"
        elif config_type in ("valve", "faucet", "sprinkler", "shower"):
            accessory_type, hap_service = "ValveSwitch", "Valve"
        else:
            accessory_type, hap_service = "Switch", "Switch"
    elif dom == "light":
        accessory_type, hap_service = "Light", "Lightbulb"
    elif dom == "cover":
        if sf_present and sf == 0:
            supported = False
            unsupported_reason = "cover_missing_features"
        elif dc in ("garage", "garage_door", "gate") and (not sf_present or (sf & 3)):
            accessory_type, hap_service = "GarageDoorOpener", "GarageDoorOpener"
        elif dc == "window" and (not sf_present or (sf & 4)):
            accessory_type, hap_service = "Window", "Window"
        elif dc == "door" and (not sf_present or (sf & 4)):
            accessory_type, hap_service = "Door", "Door"
        elif not sf_present or (sf & 4):
            accessory_type, hap_service = "WindowCovering", "WindowCovering"
        elif sf & 3:
            accessory_type, hap_service = "WindowCoveringBasic", "WindowCovering"
        elif sf & 128:
            accessory_type, hap_service = "WindowCovering", "WindowCovering"
        else:
            supported = False
            unsupported_reason = "cover_missing_features"
        if not dc:
            txt = _text_blob(rec)
            if _CURTAIN_HINT_RE.search(txt):
                device_class_fix = "curtain"
            elif _GARAGE_HINT_RE.search(txt):
                device_class_fix = "garage"
    elif dom == "valve":
        accessory_type, hap_service = "Valve", "Valve"
    elif dom == "vacuum":
        if sf_present and sf > 0 and not (sf & 0x2000):
            supported = False
            unsupported_reason = "vacuum_missing_start_feature"
        else:
            accessory_type, hap_service = "Vacuum", "Switch"
    elif dom == "lawn_mower":
        accessory_type, hap_service = "LawnMower", "Switch"
    elif dom == "lock":
        accessory_type, hap_service, needs_accessory_mode = "Lock", "LockMechanism", True
    elif dom == "alarm_control_panel":
        accessory_type, hap_service = "SecuritySystem", "SecuritySystem"
    elif dom == "water_heater":
        accessory_type, hap_service = "WaterHeater", "Thermostat"
        natively_covered.add("temperature")
    elif dom == "camera":
        accessory_type, hap_service, needs_accessory_mode = "Camera", "CameraRTPStreamManagement", True
        if "linked_motion_sensor" in linked:
            natively_covered.update(("motion", "occupancy"))
    elif dom == "media_player":
        if dc == "receiver":
            accessory_type, hap_service, needs_accessory_mode = "ReceiverMediaPlayer", "Television", True
        elif dc in ("tv", "projector"):
            accessory_type, hap_service, needs_accessory_mode = "TelevisionMediaPlayer", "Television", True
        elif sf_present and not (sf & _MEDIA_ACTIVE_FEATURES):
            supported = False
            unsupported_reason = "media_player_no_supported_features"
        else:
            accessory_type, hap_service = "MediaPlayer", "Switch"
    elif dom == "remote":
        if sf & 4:
            accessory_type, hap_service, needs_accessory_mode = "ActivityRemote", "Television", True
        else:
            accessory_type, hap_service = "Switch", "Switch"
    elif dom in _ACTIVATE_ONLY_DOMAINS or dom in ("automation",):
        accessory_type, hap_service = "Switch", "Switch"
    elif dom in ("select", "input_select"):
        accessory_type, hap_service = "SelectSwitch", "Switch"
    elif dom in ("input_boolean",):
        accessory_type, hap_service = "Switch", "Switch"
    elif dom in ("person", "device_tracker"):
        accessory_type, hap_service = "BinarySensor", "OccupancySensor"
    elif dom == "binary_sensor":
        info = HOMEKIT_BINARY_SENSOR_SERVICES.get(dc)
        if info is None:
            supported = False
            unsupported_reason = f"unsupported_homekit_binary_class:{dc or 'none'}"
        else:
            accessory_type, hap_service = "BinarySensor", info[0]
    elif dom == "sensor":
        unit = str(attrs.get("unit_of_measurement") or "").strip()
        if dc == "temperature" or unit in ("°C", "°F"):
            accessory_type, hap_service = "TemperatureSensor", "TemperatureSensor"
        elif dc == "humidity" and (not unit or unit == "%"):
            accessory_type, hap_service = "HumiditySensor", "HumiditySensor"
        elif dc == "illuminance" or unit == "lx":
            accessory_type, hap_service = "LightSensor", "LightSensor"
        elif dc in HOMEKIT_SUPPORTED_SENSOR_CLASSES:
            accessory_type, hap_service = f"{dc.title().replace('_', '')}Sensor", "AirQualitySensor"
            if dc == "pm25":
                accessory_type = "PM25Sensor"
            elif dc == "pm10":
                accessory_type = "PM10Sensor"
            elif dc == "carbon_dioxide":
                accessory_type, hap_service = "CarbonDioxideSensor", "CarbonDioxideSensor"
            elif dc == "carbon_monoxide":
                accessory_type, hap_service = "CarbonMonoxideSensor", "CarbonMonoxideSensor"
            elif dc == "gas":
                accessory_type, hap_service = "AirQualitySensor", "AirQualitySensor"
        else:
            supported = False
            unsupported_reason = f"unsupported_homekit_sensor_class:{dc or 'none'}"
    else:
        supported = False
        unsupported_reason = f"unsupported_homekit_domain:{dom}"

    display = accessory_type if not supported or not hap_service or hap_service == accessory_type else f"{accessory_type} ({hap_service})"
    if not supported:
        display = unsupported_reason

    return {
        "supported": supported,
        "unsupported_reason": unsupported_reason,
        "accessory_type": accessory_type,
        "hap_service": hap_service,
        "config_type": config_type,
        "needs_accessory_mode": needs_accessory_mode,
        "linked_sensors": linked,
        "natively_covered_sensor_classes": sorted(natively_covered),
        "display_label": display,
        "device_class_fix": device_class_fix,
        "semantic_profile": resolve_semantic_profile(rec),
    }
