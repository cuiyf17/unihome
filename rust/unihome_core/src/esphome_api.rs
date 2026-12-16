use protocols_core::esphome_proto::{
    decode_auth_resp as rust_decode_auth, decode_device_info_resp_compat as rust_decode_devinfo,
    decode_entity_state as rust_decode_state, decode_hello_resp as rust_decode_hello,
    decode_list_entity as rust_decode_entity, encode_auth_req as rust_encode_auth,
    encode_button_cmd as rust_encode_button, encode_climate_cmd as rust_encode_climate,
    encode_cover_cmd as rust_encode_cover,
    encode_execute_service_req_with_api as rust_encode_exec_svc,
    encode_fan_cmd as rust_encode_fan, encode_get_time_resp as rust_encode_get_time,
    encode_hello_req_with_version as rust_encode_hello, encode_light_cmd as rust_encode_light,
    encode_lock_cmd as rust_encode_lock, encode_number_cmd as rust_encode_number,
    encode_select_cmd as rust_encode_select, encode_switch_cmd as rust_encode_switch,
    encode_text_cmd as rust_encode_text, encode_water_heater_cmd as rust_encode_water_heater,
    ClimateCmd, CoverCmd, EspHomeEntityOrService, EspHomeEntityState, FanCmd, LightCmd, LockCmd,
    WaterHeaterCmd,
};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyAny, PyBytes, PyDict, PyList, PyTuple};

fn u32_vec_to_py<'py>(py: Python<'py>, items: &[u32]) -> PyResult<Bound<'py, PyTuple>> {
    Ok(PyTuple::new_bound(py, items.iter().copied()))
}

fn str_vec_to_py<'py>(py: Python<'py>, items: &[String]) -> PyResult<Bound<'py, PyTuple>> {
    Ok(PyTuple::new_bound(py, items.iter().map(|s| s.as_str())))
}

#[pyfunction]
pub fn esphome_decode_hello<'py>(
    py: Python<'py>,
    payload: &[u8],
) -> PyResult<Bound<'py, PyDict>> {
    let h = rust_decode_hello(payload).map_err(|e| PyValueError::new_err(e.to_string()))?;
    let d = PyDict::new_bound(py);
    d.set_item("api_version_major", h.api_version_major)?;
    d.set_item("api_version_minor", h.api_version_minor)?;
    d.set_item("server_info", h.server_info)?;
    d.set_item("name", h.name)?;
    Ok(d)
}

#[pyfunction]
pub fn esphome_decode_auth(payload: &[u8]) -> PyResult<bool> {
    let a = rust_decode_auth(payload).map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(a.invalid_password)
}

#[pyfunction]
#[pyo3(signature = (payload, api_major = 1, api_minor = 10))]
pub fn esphome_decode_device_info<'py>(
    py: Python<'py>,
    payload: &[u8],
    api_major: u32,
    api_minor: u32,
) -> PyResult<Bound<'py, PyDict>> {
    let info = rust_decode_devinfo(payload, api_major, api_minor)
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    let compat_flags = info.bluetooth_proxy_feature_flags_compat(api_major, api_minor);
    let d = PyDict::new_bound(py);
    d.set_item("uses_password", info.uses_password)?;
    d.set_item("name", info.name)?;
    d.set_item("mac_address", info.mac_address)?;
    d.set_item("esphome_version", info.esphome_version)?;
    d.set_item("compilation_time", info.compilation_time)?;
    d.set_item("model", info.model)?;
    d.set_item("has_deep_sleep", info.has_deep_sleep)?;
    d.set_item("project_name", info.project_name)?;
    d.set_item("project_version", info.project_version)?;
    d.set_item("webserver_port", info.webserver_port)?;
    d.set_item(
        "legacy_bluetooth_proxy_version",
        info.legacy_bluetooth_proxy_version,
    )?;
    d.set_item("manufacturer", info.manufacturer)?;
    d.set_item("friendly_name", info.friendly_name)?;
    d.set_item(
        "legacy_voice_assistant_version",
        info.legacy_voice_assistant_version,
    )?;
    d.set_item(
        "bluetooth_proxy_feature_flags",
        info.bluetooth_proxy_feature_flags,
    )?;
    d.set_item("bluetooth_proxy_feature_flags_compat", compat_flags)?;
    d.set_item("suggested_area", info.suggested_area)?;
    d.set_item(
        "voice_assistant_feature_flags",
        info.voice_assistant_feature_flags,
    )?;
    d.set_item("bluetooth_mac_address", info.bluetooth_mac_address)?;
    d.set_item(
        "api_encryption_supported",
        info.api_encryption_supported,
    )?;
    Ok(d)
}

#[pyfunction]
#[pyo3(signature = (msg_type, payload, api_major = 1, api_minor = 10))]
pub fn esphome_decode_list_entity<'py>(
    py: Python<'py>,
    msg_type: u32,
    payload: &[u8],
    api_major: u32,
    api_minor: u32,
) -> PyResult<Option<Bound<'py, PyDict>>> {
    let Some(item) = rust_decode_entity(msg_type, payload)
        .map_err(|e| PyValueError::new_err(e.to_string()))?
    else {
        return Ok(None);
    };
    let d = PyDict::new_bound(py);
    match item {
        EspHomeEntityOrService::Service(s) => {
            d.set_item("kind", "service")?;
            d.set_item("name", s.name)?;
            d.set_item("key", s.key)?;
            d.set_item("supports_response", s.supports_response)?;
            let args = PyList::empty_bound(py);
            for a in s.args {
                let ad = PyDict::new_bound(py);
                ad.set_item("name", a.name)?;
                ad.set_item("type", a.arg_type)?;
                args.append(ad)?;
            }
            d.set_item("args", args)?;
        }
        EspHomeEntityOrService::Sensor(v) => {
            d.set_item("kind", "sensor")?;
            d.set_item("object_id", v.object_id)?;
            d.set_item("key", v.key)?;
            d.set_item("name", v.name)?;
            d.set_item("icon", v.icon)?;
            d.set_item("unit_of_measurement", v.unit_of_measurement)?;
            d.set_item("accuracy_decimals", v.accuracy_decimals)?;
            d.set_item("force_update", v.force_update)?;
            d.set_item("device_class", v.device_class)?;
            d.set_item("state_class", v.state_class)?;
            d.set_item("disabled_by_default", v.disabled_by_default)?;
            d.set_item("entity_category", v.entity_category)?;
            d.set_item("device_id", v.device_id)?;
        }
        EspHomeEntityOrService::TextSensor(v) => {
            d.set_item("kind", "text_sensor")?;
            d.set_item("object_id", v.object_id)?;
            d.set_item("key", v.key)?;
            d.set_item("name", v.name)?;
            d.set_item("icon", v.icon)?;
            d.set_item("disabled_by_default", v.disabled_by_default)?;
            d.set_item("entity_category", v.entity_category)?;
            d.set_item("device_class", v.device_class)?;
            d.set_item("device_id", v.device_id)?;
        }
        EspHomeEntityOrService::BinarySensor(v) => {
            d.set_item("kind", "binary_sensor")?;
            d.set_item("object_id", v.object_id)?;
            d.set_item("key", v.key)?;
            d.set_item("name", v.name)?;
            d.set_item("device_class", v.device_class)?;
            d.set_item("is_status_binary_sensor", v.is_status_binary_sensor)?;
            d.set_item("disabled_by_default", v.disabled_by_default)?;
            d.set_item("icon", v.icon)?;
            d.set_item("entity_category", v.entity_category)?;
            d.set_item("device_id", v.device_id)?;
        }
        EspHomeEntityOrService::Switch(v) => {
            d.set_item("kind", "switch")?;
            d.set_item("object_id", v.object_id)?;
            d.set_item("key", v.key)?;
            d.set_item("name", v.name)?;
            d.set_item("icon", v.icon)?;
            d.set_item("assumed_state", v.assumed_state)?;
            d.set_item("disabled_by_default", v.disabled_by_default)?;
            d.set_item("entity_category", v.entity_category)?;
            d.set_item("device_class", v.device_class)?;
            d.set_item("device_id", v.device_id)?;
        }
        EspHomeEntityOrService::Number(v) => {
            d.set_item("kind", "number")?;
            d.set_item("object_id", v.object_id)?;
            d.set_item("key", v.key)?;
            d.set_item("name", v.name)?;
            d.set_item("icon", v.icon)?;
            d.set_item("min_value", v.min_value)?;
            d.set_item("max_value", v.max_value)?;
            d.set_item("step", v.step)?;
            d.set_item("disabled_by_default", v.disabled_by_default)?;
            d.set_item("entity_category", v.entity_category)?;
            d.set_item("unit_of_measurement", v.unit_of_measurement)?;
            d.set_item("mode", v.mode)?;
            d.set_item("device_class", v.device_class)?;
            d.set_item("device_id", v.device_id)?;
        }
        EspHomeEntityOrService::Button(v) => {
            d.set_item("kind", "button")?;
            d.set_item("object_id", v.object_id)?;
            d.set_item("key", v.key)?;
            d.set_item("name", v.name)?;
            d.set_item("icon", v.icon)?;
            d.set_item("disabled_by_default", v.disabled_by_default)?;
            d.set_item("entity_category", v.entity_category)?;
            d.set_item("device_class", v.device_class)?;
            d.set_item("device_id", v.device_id)?;
        }
        EspHomeEntityOrService::Light(v) => {
            d.set_item("kind", "light")?;
            d.set_item("object_id", v.object_id)?;
            d.set_item("key", v.key)?;
            d.set_item("name", v.name)?;
            d.set_item(
                "supported_color_modes",
                u32_vec_to_py(py, &v.supported_color_modes)?,
            )?;
            d.set_item("min_mireds", v.min_mireds)?;
            d.set_item("max_mireds", v.max_mireds)?;
            d.set_item("effects", str_vec_to_py(py, &v.effects)?)?;
            d.set_item("disabled_by_default", v.disabled_by_default)?;
            d.set_item("icon", v.icon)?;
            d.set_item("entity_category", v.entity_category)?;
            d.set_item("device_id", v.device_id)?;
        }
        EspHomeEntityOrService::Select(v) => {
            d.set_item("kind", "select")?;
            d.set_item("object_id", v.object_id)?;
            d.set_item("key", v.key)?;
            d.set_item("name", v.name)?;
            d.set_item("icon", v.icon)?;
            d.set_item("options", str_vec_to_py(py, &v.options)?)?;
            d.set_item("disabled_by_default", v.disabled_by_default)?;
            d.set_item("entity_category", v.entity_category)?;
            d.set_item("device_id", v.device_id)?;
        }
        EspHomeEntityOrService::Climate(v) => {
            let mut supported_presets = v.supported_presets.clone();
            if supported_presets.is_empty() && (api_major, api_minor) < (1, 5) && v.legacy_supports_away {
                supported_presets = vec![1, 5]; // HOME / AWAY compat
            }
            d.set_item("kind", "climate")?;
            d.set_item("object_id", v.object_id)?;
            d.set_item("key", v.key)?;
            d.set_item("name", v.name)?;
            d.set_item("supports_current_temperature", v.supports_current_temperature)?;
            d.set_item(
                "supports_two_point_target_temperature",
                v.supports_two_point_target_temperature,
            )?;
            d.set_item("supported_modes", u32_vec_to_py(py, &v.supported_modes)?)?;
            d.set_item("visual_min_temperature", v.visual_min_temperature)?;
            d.set_item("visual_max_temperature", v.visual_max_temperature)?;
            d.set_item(
                "visual_target_temperature_step",
                v.visual_target_temperature_step,
            )?;
            d.set_item("supports_action", v.supports_action)?;
            d.set_item(
                "supported_fan_modes",
                u32_vec_to_py(py, &v.supported_fan_modes)?,
            )?;
            d.set_item(
                "supported_swing_modes",
                u32_vec_to_py(py, &v.supported_swing_modes)?,
            )?;
            d.set_item(
                "supported_custom_fan_modes",
                str_vec_to_py(py, &v.supported_custom_fan_modes)?,
            )?;
            d.set_item("supported_presets", u32_vec_to_py(py, &supported_presets)?)?;
            d.set_item(
                "supported_custom_presets",
                str_vec_to_py(py, &v.supported_custom_presets)?,
            )?;
            d.set_item("disabled_by_default", v.disabled_by_default)?;
            d.set_item("icon", v.icon)?;
            d.set_item("entity_category", v.entity_category)?;
            d.set_item(
                "visual_current_temperature_step",
                v.visual_current_temperature_step,
            )?;
            d.set_item("supports_current_humidity", v.supports_current_humidity)?;
            d.set_item("supports_target_humidity", v.supports_target_humidity)?;
            d.set_item("visual_min_humidity", v.visual_min_humidity)?;
            d.set_item("visual_max_humidity", v.visual_max_humidity)?;
            d.set_item("device_id", v.device_id)?;
            d.set_item("feature_flags", v.feature_flags)?;
            d.set_item("temperature_unit", v.temperature_unit)?;
        }
        EspHomeEntityOrService::Cover(v) => {
            d.set_item("kind", "cover")?;
            d.set_item("object_id", v.object_id)?;
            d.set_item("key", v.key)?;
            d.set_item("name", v.name)?;
            d.set_item("assumed_state", v.assumed_state)?;
            d.set_item("supports_position", v.supports_position)?;
            d.set_item("supports_tilt", v.supports_tilt)?;
            d.set_item("device_class", v.device_class)?;
            d.set_item("disabled_by_default", v.disabled_by_default)?;
            d.set_item("icon", v.icon)?;
            d.set_item("entity_category", v.entity_category)?;
            d.set_item("supports_stop", v.supports_stop)?;
            d.set_item("device_id", v.device_id)?;
            d.set_item("supports_stop_tilt", v.supports_stop_tilt)?;
            d.set_item("supports_toggle", v.supports_toggle)?;
        }
        EspHomeEntityOrService::Fan(v) => {
            d.set_item("kind", "fan")?;
            d.set_item("object_id", v.object_id)?;
            d.set_item("key", v.key)?;
            d.set_item("name", v.name)?;
            d.set_item("supports_oscillation", v.supports_oscillation)?;
            d.set_item("supports_speed", v.supports_speed)?;
            d.set_item("supports_direction", v.supports_direction)?;
            d.set_item("supported_speed_count", v.supported_speed_count)?;
            d.set_item("disabled_by_default", v.disabled_by_default)?;
            d.set_item("icon", v.icon)?;
            d.set_item("entity_category", v.entity_category)?;
            d.set_item(
                "supported_preset_modes",
                str_vec_to_py(py, &v.supported_preset_modes)?,
            )?;
            d.set_item("device_id", v.device_id)?;
        }
        EspHomeEntityOrService::Lock(v) => {
            d.set_item("kind", "lock")?;
            d.set_item("object_id", v.object_id)?;
            d.set_item("key", v.key)?;
            d.set_item("name", v.name)?;
            d.set_item("icon", v.icon)?;
            d.set_item("disabled_by_default", v.disabled_by_default)?;
            d.set_item("entity_category", v.entity_category)?;
            d.set_item("assumed_state", v.assumed_state)?;
            d.set_item("supports_open", v.supports_open)?;
            d.set_item("requires_code", v.requires_code)?;
            d.set_item("code_format", v.code_format)?;
            d.set_item("device_id", v.device_id)?;
        }
        EspHomeEntityOrService::Text(v) => {
            d.set_item("kind", "text")?;
            d.set_item("object_id", v.object_id)?;
            d.set_item("key", v.key)?;
            d.set_item("name", v.name)?;
            d.set_item("icon", v.icon)?;
            d.set_item("disabled_by_default", v.disabled_by_default)?;
            d.set_item("entity_category", v.entity_category)?;
            d.set_item("min_length", v.min_length)?;
            d.set_item("max_length", v.max_length)?;
            d.set_item("pattern", v.pattern)?;
            d.set_item("mode", v.mode)?;
            d.set_item("device_id", v.device_id)?;
        }
        EspHomeEntityOrService::WaterHeater(v) => {
            d.set_item("kind", "water_heater")?;
            d.set_item("object_id", v.object_id)?;
            d.set_item("key", v.key)?;
            d.set_item("name", v.name)?;
            d.set_item("icon", v.icon)?;
            d.set_item("disabled_by_default", v.disabled_by_default)?;
            d.set_item("entity_category", v.entity_category)?;
            d.set_item("device_id", v.device_id)?;
            d.set_item("min_temperature", v.min_temperature)?;
            d.set_item("max_temperature", v.max_temperature)?;
            d.set_item("target_temperature_step", v.target_temperature_step)?;
            d.set_item("supported_modes", u32_vec_to_py(py, &v.supported_modes)?)?;
            d.set_item("supported_features", v.supported_features)?;
            d.set_item("temperature_unit", v.temperature_unit)?;
        }
    }
    Ok(Some(d))
}

#[pyfunction]
pub fn esphome_decode_entity_state<'py>(
    py: Python<'py>,
    msg_type: u32,
    payload: &[u8],
) -> PyResult<Option<Bound<'py, PyDict>>> {
    let Some(st) =
        rust_decode_state(msg_type, payload).map_err(|e| PyValueError::new_err(e.to_string()))?
    else {
        return Ok(None);
    };
    let d = PyDict::new_bound(py);
    match st {
        EspHomeEntityState::BinarySensor(s) => {
            d.set_item("kind", "binary_sensor")?;
            d.set_item("key", s.key)?;
            d.set_item("state", s.state)?;
            d.set_item("missing_state", s.missing_state)?;
            d.set_item("device_id", s.device_id)?;
        }
        EspHomeEntityState::Cover(s) => {
            d.set_item("kind", "cover")?;
            d.set_item("key", s.key)?;
            d.set_item("legacy_state", s.legacy_state)?;
            d.set_item("position", s.position)?;
            d.set_item("tilt", s.tilt)?;
            d.set_item("current_operation", s.current_operation)?;
            d.set_item("device_id", s.device_id)?;
        }
        EspHomeEntityState::Fan(s) => {
            d.set_item("kind", "fan")?;
            d.set_item("key", s.key)?;
            d.set_item("state", s.state)?;
            d.set_item("oscillating", s.oscillating)?;
            d.set_item("speed", s.speed)?;
            d.set_item("direction", s.direction)?;
            d.set_item("speed_level", s.speed_level)?;
            d.set_item("preset_mode", s.preset_mode)?;
            d.set_item("device_id", s.device_id)?;
        }
        EspHomeEntityState::Light(s) => {
            d.set_item("kind", "light")?;
            d.set_item("key", s.key)?;
            d.set_item("state", s.state)?;
            d.set_item("brightness", s.brightness)?;
            d.set_item("color_mode", s.color_mode)?;
            d.set_item("color_brightness", s.color_brightness)?;
            d.set_item("red", s.red)?;
            d.set_item("green", s.green)?;
            d.set_item("blue", s.blue)?;
            d.set_item("white", s.white)?;
            d.set_item("color_temperature", s.color_temperature)?;
            d.set_item("cold_white", s.cold_white)?;
            d.set_item("warm_white", s.warm_white)?;
            d.set_item("effect", s.effect)?;
            d.set_item("device_id", s.device_id)?;
        }
        EspHomeEntityState::Sensor(s) => {
            d.set_item("kind", "sensor")?;
            d.set_item("key", s.key)?;
            d.set_item("state", s.state)?;
            d.set_item("missing_state", s.missing_state)?;
            d.set_item("device_id", s.device_id)?;
        }
        EspHomeEntityState::Switch(s) => {
            d.set_item("kind", "switch")?;
            d.set_item("key", s.key)?;
            d.set_item("state", s.state)?;
            d.set_item("missing_state", s.missing_state)?;
            d.set_item("device_id", s.device_id)?;
        }
        EspHomeEntityState::TextSensor(s) => {
            d.set_item("kind", "text_sensor")?;
            d.set_item("key", s.key)?;
            d.set_item("state", s.state)?;
            d.set_item("missing_state", s.missing_state)?;
            d.set_item("device_id", s.device_id)?;
        }
        EspHomeEntityState::Climate(s) => {
            d.set_item("kind", "climate")?;
            d.set_item("key", s.key)?;
            d.set_item("mode", s.mode)?;
            d.set_item("current_temperature", s.current_temperature)?;
            d.set_item("target_temperature", s.target_temperature)?;
            d.set_item("target_temperature_low", s.target_temperature_low)?;
            d.set_item("target_temperature_high", s.target_temperature_high)?;
            d.set_item("unused_legacy_away", s.unused_legacy_away)?;
            d.set_item("action", s.action)?;
            d.set_item("fan_mode", s.fan_mode)?;
            d.set_item("swing_mode", s.swing_mode)?;
            d.set_item("custom_fan_mode", s.custom_fan_mode)?;
            d.set_item("preset", s.preset)?;
            d.set_item("custom_preset", s.custom_preset)?;
            d.set_item("current_humidity", s.current_humidity)?;
            d.set_item("target_humidity", s.target_humidity)?;
            d.set_item("device_id", s.device_id)?;
            d.set_item("missing_state", s.missing_state)?;
        }
        EspHomeEntityState::Number(s) => {
            d.set_item("kind", "number")?;
            d.set_item("key", s.key)?;
            d.set_item("state", s.state)?;
            d.set_item("missing_state", s.missing_state)?;
            d.set_item("device_id", s.device_id)?;
        }
        EspHomeEntityState::Select(s) => {
            d.set_item("kind", "select")?;
            d.set_item("key", s.key)?;
            d.set_item("state", s.state)?;
            d.set_item("missing_state", s.missing_state)?;
            d.set_item("device_id", s.device_id)?;
        }
        EspHomeEntityState::Lock(s) => {
            d.set_item("kind", "lock")?;
            d.set_item("key", s.key)?;
            d.set_item("state", s.state)?;
            d.set_item("device_id", s.device_id)?;
        }
        EspHomeEntityState::Text(s) => {
            d.set_item("kind", "text")?;
            d.set_item("key", s.key)?;
            d.set_item("state", s.state)?;
            d.set_item("missing_state", s.missing_state)?;
            d.set_item("device_id", s.device_id)?;
        }
        EspHomeEntityState::WaterHeater(s) => {
            d.set_item("kind", "water_heater")?;
            d.set_item("key", s.key)?;
            d.set_item("current_temperature", s.current_temperature)?;
            d.set_item("target_temperature", s.target_temperature)?;
            d.set_item("mode", s.mode)?;
            d.set_item("device_id", s.device_id)?;
            d.set_item("state", s.state)?;
            d.set_item("target_temperature_low", s.target_temperature_low)?;
            d.set_item("target_temperature_high", s.target_temperature_high)?;
            d.set_item("missing_state", s.missing_state)?;
        }
    }
    Ok(Some(d))
}

#[pyfunction]
#[pyo3(signature = (client_info = "UniHome", api_major = 1, api_minor = 10))]
pub fn esphome_encode_hello<'py>(
    py: Python<'py>,
    client_info: &str,
    api_major: u32,
    api_minor: u32,
) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &rust_encode_hello(client_info, api_major, api_minor))
}

#[pyfunction]
pub fn esphome_encode_auth<'py>(py: Python<'py>, password: &str) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &rust_encode_auth(password))
}

#[pyfunction]
#[pyo3(signature = (epoch_seconds, timezone = ""))]
pub fn esphome_encode_get_time_resp<'py>(
    py: Python<'py>,
    epoch_seconds: u32,
    timezone: &str,
) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &rust_encode_get_time(epoch_seconds, timezone))
}

#[pyfunction]
#[pyo3(signature = (key, arg_specs, args_json, call_id = None, return_response = false, api_major = 1, api_minor = 10))]
pub fn esphome_encode_execute_service<'py>(
    py: Python<'py>,
    key: u32,
    arg_specs: Vec<(String, u32)>,
    args_json: &str,
    call_id: Option<u32>,
    return_response: bool,
    api_major: u32,
    api_minor: u32,
) -> PyResult<Bound<'py, PyBytes>> {
    let args_val: serde_json::Value = serde_json::from_str(args_json)
        .map_err(|e| PyValueError::new_err(format!("invalid args_json: {e}")))?;
    let specs_ref: Vec<(&str, u32)> = arg_specs.iter().map(|(n, t)| (n.as_str(), *t)).collect();
    let raw = rust_encode_exec_svc(
        key,
        &specs_ref,
        &args_val,
        call_id,
        return_response,
        api_major,
        api_minor,
    )
    .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &raw))
}

#[pyfunction]
pub fn esphome_encode_switch_cmd<'py>(
    py: Python<'py>,
    key: u32,
    state: bool,
) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &rust_encode_switch(key, state))
}

#[pyfunction]
pub fn esphome_encode_number_cmd<'py>(
    py: Python<'py>,
    key: u32,
    state: f32,
) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &rust_encode_number(key, state))
}

#[pyfunction]
pub fn esphome_encode_button_cmd<'py>(py: Python<'py>, key: u32) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &rust_encode_button(key))
}

#[pyfunction]
pub fn esphome_encode_select_cmd<'py>(
    py: Python<'py>,
    key: u32,
    state: &str,
) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &rust_encode_select(key, state))
}

#[pyfunction]
pub fn esphome_encode_text_cmd<'py>(py: Python<'py>, key: u32, state: &str) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &rust_encode_text(key, state))
}

fn opt_item<'py, T: FromPyObject<'py>>(
    d: &Bound<'py, PyDict>,
    key: &str,
) -> PyResult<Option<T>> {
    match d.get_item(key)? {
        Some(v) if !v.is_none() => Ok(Some(v.extract::<T>()?)),
        _ => Ok(None),
    }
}

#[pyfunction]
pub fn esphome_encode_light_cmd<'py>(
    py: Python<'py>,
    key: u32,
    params: &Bound<'py, PyDict>,
) -> PyResult<Bound<'py, PyBytes>> {
    let rgb = match params.get_item("rgb")? {
        Some(v) if !v.is_none() => {
            let tup: (f32, f32, f32) = v.extract()?;
            Some(tup)
        }
        _ => None,
    };
    let cmd = LightCmd {
        key,
        state: opt_item(params, "state")?,
        brightness: opt_item(params, "brightness")?,
        color_mode: opt_item(params, "color_mode")?,
        color_brightness: opt_item(params, "color_brightness")?,
        rgb,
        white: opt_item(params, "white")?,
        color_temperature: opt_item(params, "color_temperature")?,
        cold_white: opt_item(params, "cold_white")?,
        warm_white: opt_item(params, "warm_white")?,
        transition_length: opt_item(params, "transition_length")?,
        flash_length: opt_item(params, "flash_length")?,
        effect: opt_item(params, "effect")?,
        device_id: opt_item(params, "device_id")?,
    };
    Ok(PyBytes::new_bound(py, &rust_encode_light(&cmd)))
}

#[pyfunction]
pub fn esphome_encode_climate_cmd<'py>(
    py: Python<'py>,
    key: u32,
    params: &Bound<'py, PyDict>,
) -> PyResult<Bound<'py, PyBytes>> {
    let cmd = ClimateCmd {
        key,
        mode: opt_item(params, "mode")?,
        target_temperature: opt_item(params, "target_temperature")?,
        target_temperature_low: opt_item(params, "target_temperature_low")?,
        target_temperature_high: opt_item(params, "target_temperature_high")?,
        fan_mode: opt_item(params, "fan_mode")?,
        swing_mode: opt_item(params, "swing_mode")?,
        custom_fan_mode: opt_item(params, "custom_fan_mode")?,
        preset: opt_item(params, "preset")?,
        custom_preset: opt_item(params, "custom_preset")?,
        target_humidity: opt_item(params, "target_humidity")?,
        device_id: opt_item(params, "device_id")?,
    };
    Ok(PyBytes::new_bound(py, &rust_encode_climate(&cmd)))
}

#[pyfunction]
pub fn esphome_encode_cover_cmd<'py>(
    py: Python<'py>,
    key: u32,
    params: &Bound<'py, PyDict>,
) -> PyResult<Bound<'py, PyBytes>> {
    let cmd = CoverCmd {
        key,
        legacy_command: opt_item(params, "legacy_command")?,
        position: opt_item(params, "position")?,
        tilt: opt_item(params, "tilt")?,
        stop: opt_item::<bool>(params, "stop")?.unwrap_or(false),
        stop_tilt: opt_item::<bool>(params, "stop_tilt")?.unwrap_or(false),
        toggle: opt_item::<bool>(params, "toggle")?.unwrap_or(false),
        device_id: opt_item(params, "device_id")?,
    };
    Ok(PyBytes::new_bound(py, &rust_encode_cover(&cmd)))
}

#[pyfunction]
pub fn esphome_encode_fan_cmd<'py>(
    py: Python<'py>,
    key: u32,
    params: &Bound<'py, PyDict>,
) -> PyResult<Bound<'py, PyBytes>> {
    let cmd = FanCmd {
        key,
        state: opt_item(params, "state")?,
        speed: opt_item(params, "speed")?,
        oscillating: opt_item(params, "oscillating")?,
        direction: opt_item(params, "direction")?,
        speed_level: opt_item(params, "speed_level")?,
        preset_mode: opt_item(params, "preset_mode")?,
        device_id: opt_item(params, "device_id")?,
    };
    Ok(PyBytes::new_bound(py, &rust_encode_fan(&cmd)))
}

#[pyfunction]
#[pyo3(signature = (key, command, code = None, device_id = None))]
pub fn esphome_encode_lock_cmd<'py>(
    py: Python<'py>,
    key: u32,
    command: u32,
    code: Option<String>,
    device_id: Option<u32>,
) -> Bound<'py, PyBytes> {
    let cmd = LockCmd {
        key,
        command,
        code,
        device_id,
    };
    PyBytes::new_bound(py, &rust_encode_lock(&cmd))
}

#[pyfunction]
pub fn esphome_encode_water_heater_cmd<'py>(
    py: Python<'py>,
    key: u32,
    params: &Bound<'py, PyDict>,
) -> PyResult<Bound<'py, PyBytes>> {
    let cmd = WaterHeaterCmd {
        key,
        mode: opt_item(params, "mode")?,
        target_temperature: opt_item(params, "target_temperature")?,
        target_temperature_low: opt_item(params, "target_temperature_low")?,
        target_temperature_high: opt_item(params, "target_temperature_high")?,
        on: opt_item(params, "on")?,
        away: opt_item(params, "away")?,
        device_id: opt_item(params, "device_id")?,
    };
    Ok(PyBytes::new_bound(py, &rust_encode_water_heater(&cmd)))
}

#[allow(dead_code)]
fn _unused_any_check(_: &Bound<'_, PyAny>) {}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(esphome_decode_hello, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_decode_auth, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_decode_device_info, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_decode_list_entity, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_decode_entity_state, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_encode_hello, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_encode_auth, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_encode_get_time_resp, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_encode_execute_service, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_encode_switch_cmd, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_encode_number_cmd, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_encode_button_cmd, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_encode_select_cmd, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_encode_text_cmd, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_encode_light_cmd, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_encode_climate_cmd, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_encode_cover_cmd, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_encode_fan_cmd, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_encode_lock_cmd, m)?)?;
    m.add_function(wrap_pyfunction!(esphome_encode_water_heater_cmd, m)?)?;
    Ok(())
}
