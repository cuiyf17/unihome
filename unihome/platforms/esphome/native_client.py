# ruff: noqa: E402, F401, F811, F821, F822
"""Native Rust-backed ESPHome Native API (:6053) asyncio TCP client.

Replaces ``aioesphomeapi.APIClient`` using ``unihome_core`` framing/Noise ``NNpsk0``
and protobuf codecs together with ``EspHomeProxyClient``'s BLE proxy machinery.
"""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


import asyncio
import contextlib
from collections.abc import Callable
from dataclasses import dataclass
import json
import logging
import struct
import time
from typing import Any

from unihome.core.native import get_native_core
from unihome.transports.esphome_mesh.api import (
    _BLE_SUB_RAW_PAYLOAD,
    MSG_BLE_CONN_FREE_SUB_REQ,
    MSG_BLE_SUB_ADV_REQ,
    MSG_CONNECT_REQ,
    MSG_CONNECT_RESP,
    MSG_DEVICE_INFO_REQ,
    MSG_DEVICE_INFO_RESP,
    MSG_EXECUTE_SERVICE_REQ,
    MSG_LIST_ENTITIES_DONE,
    MSG_LIST_ENTITIES_REQ,
    MSG_LIST_ENTITIES_SERVICE_RESP,
    EspHomeApiError,
    EspHomeDeviceInfo as _BaseDeviceInfo,
    EspHomeProxyClient,
    pb_iter_views,
)

_LOG = logging.getLogger(__name__)
_NATIVE = get_native_core()

_DECODE_HELLO = _NATIVE.esphome_decode_hello
_DECODE_AUTH = _NATIVE.esphome_decode_auth
_DECODE_DEVICE_INFO = _NATIVE.esphome_decode_device_info
_DECODE_LIST_ENTITY = _NATIVE.esphome_decode_list_entity
_DECODE_ENTITY_STATE = _NATIVE.esphome_decode_entity_state

_ENCODE_HELLO = _NATIVE.esphome_encode_hello
_ENCODE_AUTH = _NATIVE.esphome_encode_auth
_ENCODE_GET_TIME_RESP = _NATIVE.esphome_encode_get_time_resp
_ENCODE_EXECUTE_SERVICE = _NATIVE.esphome_encode_execute_service
_ENCODE_SWITCH_CMD = _NATIVE.esphome_encode_switch_cmd
_ENCODE_NUMBER_CMD = _NATIVE.esphome_encode_number_cmd
_ENCODE_BUTTON_CMD = _NATIVE.esphome_encode_button_cmd
_ENCODE_SELECT_CMD = _NATIVE.esphome_encode_select_cmd
_ENCODE_TEXT_CMD = _NATIVE.esphome_encode_text_cmd
_ENCODE_LIGHT_CMD = _NATIVE.esphome_encode_light_cmd
_ENCODE_CLIMATE_CMD = _NATIVE.esphome_encode_climate_cmd
_ENCODE_COVER_CMD = _NATIVE.esphome_encode_cover_cmd
_ENCODE_FAN_CMD = _NATIVE.esphome_encode_fan_cmd
_ENCODE_LOCK_CMD = _NATIVE.esphome_encode_lock_cmd
_ENCODE_WATER_HEATER_CMD = _NATIVE.esphome_encode_water_heater_cmd

MSG_SUBSCRIBE_STATES_REQ = 20
MSG_BINARY_SENSOR_STATE_RESP = 21
MSG_COVER_STATE_RESP = 22
MSG_FAN_STATE_RESP = 23
MSG_LIGHT_STATE_RESP = 24
MSG_SENSOR_STATE_RESP = 25
MSG_SWITCH_STATE_RESP = 26
MSG_TEXT_SENSOR_STATE_RESP = 27
MSG_COVER_COMMAND_REQ = 30
MSG_FAN_COMMAND_REQ = 31
MSG_LIGHT_COMMAND_REQ = 32
MSG_SWITCH_COMMAND_REQ = 33
MSG_GET_TIME_REQ = 36
MSG_GET_TIME_RESP = 37
MSG_CLIMATE_STATE_RESP = 47
MSG_CLIMATE_COMMAND_REQ = 48
MSG_NUMBER_STATE_RESP = 50
MSG_NUMBER_COMMAND_REQ = 51
MSG_SELECT_STATE_RESP = 53
MSG_SELECT_COMMAND_REQ = 54
MSG_LOCK_STATE_RESP = 59
MSG_LOCK_COMMAND_REQ = 60
MSG_BUTTON_COMMAND_REQ = 62
MSG_TEXT_STATE_RESP = 98
MSG_TEXT_COMMAND_REQ = 99
MSG_EXECUTE_SERVICE_RESP = 131
MSG_WATER_HEATER_STATE_RESP = 133
MSG_WATER_HEATER_COMMAND_REQ = 134

_LIST_ENTITY_MSG_TYPES = frozenset({
    12, 13, 14, 15, 16, 17, 18,
    MSG_LIST_ENTITIES_SERVICE_RESP,
    46, 49, 52, 58, 61, 97, 132,
})

_STATE_MSG_TYPES = frozenset({
    MSG_BINARY_SENSOR_STATE_RESP,
    MSG_COVER_STATE_RESP,
    MSG_FAN_STATE_RESP,
    MSG_LIGHT_STATE_RESP,
    MSG_SENSOR_STATE_RESP,
    MSG_SWITCH_STATE_RESP,
    MSG_TEXT_SENSOR_STATE_RESP,
    MSG_CLIMATE_STATE_RESP,
    MSG_NUMBER_STATE_RESP,
    MSG_SELECT_STATE_RESP,
    MSG_LOCK_STATE_RESP,
    MSG_TEXT_STATE_RESP,
    MSG_WATER_HEATER_STATE_RESP,
})


@dataclass(frozen=True, slots=True)
class EspHomeDeviceInfo(_BaseDeviceInfo):
    """Full ESPHome DeviceInfoResponse metadata."""

    uses_password: bool = False
    compilation_time: str = ""
    model: str = ""
    has_deep_sleep: bool = False
    project_name: str = ""
    project_version: str = ""
    webserver_port: int = 0
    legacy_bluetooth_proxy_version: int = 0
    manufacturer: str = ""
    legacy_voice_assistant_version: int = 0
    suggested_area: str = ""
    voice_assistant_feature_flags: int = 0
    api_encryption_supported: bool = False


@dataclass(frozen=True, slots=True)
class UserServiceArg:
    """User service argument descriptor matching ``UserServiceArg`` contract."""

    name: str = ""
    type: int = 0


@dataclass(frozen=True, slots=True)
class UserService:
    """User service descriptor matching ``UserService`` contract."""

    name: str = ""
    key: int = 0
    args: tuple[UserServiceArg, ...] = ()
    supports_response: int = 0


@dataclass(slots=True)
class SensorInfo:
    object_id: str = ""
    key: int = 0
    name: str = ""
    icon: str = ""
    unit_of_measurement: str = ""
    accuracy_decimals: int = 0
    force_update: bool = False
    device_class: str = ""
    state_class: int = 0
    disabled_by_default: bool = False
    entity_category: int = 0
    device_id: int = 0


@dataclass(slots=True)
class TextSensorInfo:
    object_id: str = ""
    key: int = 0
    name: str = ""
    icon: str = ""
    disabled_by_default: bool = False
    entity_category: int = 0
    device_class: str = ""
    device_id: int = 0


@dataclass(slots=True)
class BinarySensorInfo:
    object_id: str = ""
    key: int = 0
    name: str = ""
    device_class: str = ""
    is_status_binary_sensor: bool = False
    disabled_by_default: bool = False
    icon: str = ""
    entity_category: int = 0
    device_id: int = 0


@dataclass(slots=True)
class SwitchInfo:
    object_id: str = ""
    key: int = 0
    name: str = ""
    icon: str = ""
    assumed_state: bool = False
    disabled_by_default: bool = False
    entity_category: int = 0
    device_class: str = ""
    device_id: int = 0


@dataclass(slots=True)
class NumberInfo:
    object_id: str = ""
    key: int = 0
    name: str = ""
    icon: str = ""
    min_value: float = 0.0
    max_value: float = 100.0
    step: float = 1.0
    disabled_by_default: bool = False
    entity_category: int = 0
    unit_of_measurement: str = ""
    mode: int = 0
    device_class: str = ""
    device_id: int = 0


@dataclass(slots=True)
class ButtonInfo:
    object_id: str = ""
    key: int = 0
    name: str = ""
    icon: str = ""
    disabled_by_default: bool = False
    entity_category: int = 0
    device_class: str = ""
    device_id: int = 0


@dataclass(slots=True)
class LightInfo:
    object_id: str = ""
    key: int = 0
    name: str = ""
    supported_color_modes: tuple[int, ...] = ()
    min_mireds: float = 0.0
    max_mireds: float = 0.0
    effects: tuple[str, ...] = ()
    disabled_by_default: bool = False
    icon: str = ""
    entity_category: int = 0
    device_id: int = 0


@dataclass(slots=True)
class SelectInfo:
    object_id: str = ""
    key: int = 0
    name: str = ""
    icon: str = ""
    options: tuple[str, ...] = ()
    disabled_by_default: bool = False
    entity_category: int = 0
    device_id: int = 0


@dataclass(slots=True)
class ClimateInfo:
    object_id: str = ""
    key: int = 0
    name: str = ""
    supports_current_temperature: bool = False
    supports_two_point_target_temperature: bool = False
    supported_modes: tuple[int, ...] = ()
    visual_min_temperature: float = 0.0
    visual_max_temperature: float = 0.0
    visual_target_temperature_step: float = 0.0
    supports_action: bool = False
    supported_fan_modes: tuple[int, ...] = ()
    supported_swing_modes: tuple[int, ...] = ()
    supported_custom_fan_modes: tuple[str, ...] = ()
    supported_presets: tuple[int, ...] = ()
    supported_custom_presets: tuple[str, ...] = ()
    disabled_by_default: bool = False
    icon: str = ""
    entity_category: int = 0
    visual_current_temperature_step: float = 0.0
    supports_current_humidity: bool = False
    supports_target_humidity: bool = False
    visual_min_humidity: float = 0.0
    visual_max_humidity: float = 0.0
    device_id: int = 0
    feature_flags: int = 0
    temperature_unit: int = 0


@dataclass(slots=True)
class CoverInfo:
    object_id: str = ""
    key: int = 0
    name: str = ""
    assumed_state: bool = False
    supports_position: bool = False
    supports_tilt: bool = False
    device_class: str = ""
    disabled_by_default: bool = False
    icon: str = ""
    entity_category: int = 0
    supports_stop: bool = False
    device_id: int = 0
    supports_stop_tilt: bool = False
    supports_toggle: bool = False


@dataclass(slots=True)
class FanInfo:
    object_id: str = ""
    key: int = 0
    name: str = ""
    supports_oscillation: bool = False
    supports_speed: bool = False
    supports_direction: bool = False
    supported_speed_count: int = 0
    disabled_by_default: bool = False
    icon: str = ""
    entity_category: int = 0
    supported_preset_modes: tuple[str, ...] = ()
    device_id: int = 0


@dataclass(slots=True)
class LockInfo:
    object_id: str = ""
    key: int = 0
    name: str = ""
    icon: str = ""
    disabled_by_default: bool = False
    entity_category: int = 0
    assumed_state: bool = False
    supports_open: bool = False
    requires_code: bool = False
    code_format: str = ""
    device_id: int = 0


@dataclass(slots=True)
class TextInfo:
    object_id: str = ""
    key: int = 0
    name: str = ""
    icon: str = ""
    disabled_by_default: bool = False
    entity_category: int = 0
    min_length: int = 0
    max_length: int = 255
    pattern: str = ""
    mode: int = 0
    device_id: int = 0


@dataclass(slots=True)
class WaterHeaterInfo:
    object_id: str = ""
    key: int = 0
    name: str = ""
    icon: str = ""
    disabled_by_default: bool = False
    entity_category: int = 0
    device_id: int = 0
    min_temperature: float = 0.0
    max_temperature: float = 0.0
    target_temperature_step: float = 0.0
    supported_modes: tuple[int, ...] = ()
    supported_features: int = 0
    temperature_unit: int = 0


@dataclass(slots=True)
class BinarySensorState:
    key: int = 0
    state: bool = False
    missing_state: bool = False
    device_id: int = 0


@dataclass(slots=True)
class CoverState:
    key: int = 0
    legacy_state: int = 0
    position: float = 0.0
    tilt: float = 0.0
    current_operation: int = 0
    device_id: int = 0


@dataclass(slots=True)
class FanState:
    key: int = 0
    state: bool = False
    oscillating: bool = False
    speed: int = 0
    direction: int = 0
    speed_level: int = 0
    preset_mode: str = ""
    device_id: int = 0


@dataclass(slots=True)
class LightState:
    key: int = 0
    state: bool = False
    brightness: float = 0.0
    color_mode: int = 0
    color_brightness: float = 0.0
    red: float = 0.0
    green: float = 0.0
    blue: float = 0.0
    white: float = 0.0
    color_temperature: float = 0.0
    cold_white: float = 0.0
    warm_white: float = 0.0
    effect: str = ""
    device_id: int = 0


@dataclass(slots=True)
class SensorState:
    key: int = 0
    state: float = 0.0
    missing_state: bool = False
    device_id: int = 0


@dataclass(slots=True)
class SwitchState:
    key: int = 0
    state: bool = False
    missing_state: bool = False
    device_id: int = 0


@dataclass(slots=True)
class TextSensorState:
    key: int = 0
    state: str = ""
    missing_state: bool = False
    device_id: int = 0


@dataclass(slots=True)
class ClimateState:
    key: int = 0
    mode: int = 0
    current_temperature: float = 0.0
    target_temperature: float = 0.0
    target_temperature_low: float = 0.0
    target_temperature_high: float = 0.0
    unused_legacy_away: bool = False
    action: int = 0
    fan_mode: int = 0
    swing_mode: int = 0
    custom_fan_mode: str = ""
    preset: int = 0
    custom_preset: str = ""
    current_humidity: float = 0.0
    target_humidity: float = 0.0
    device_id: int = 0
    missing_state: bool = False


@dataclass(slots=True)
class NumberState:
    key: int = 0
    state: float = 0.0
    missing_state: bool = False
    device_id: int = 0


@dataclass(slots=True)
class SelectState:
    key: int = 0
    state: str = ""
    missing_state: bool = False
    device_id: int = 0


@dataclass(slots=True)
class LockState:
    key: int = 0
    state: int = 0
    device_id: int = 0


@dataclass(slots=True)
class TextState:
    key: int = 0
    state: str = ""
    missing_state: bool = False
    device_id: int = 0


@dataclass(slots=True)
class WaterHeaterState:
    key: int = 0
    current_temperature: float = 0.0
    target_temperature: float = 0.0
    mode: int = 0
    device_id: int = 0
    state: int = 0
    target_temperature_low: float = 0.0
    target_temperature_high: float = 0.0
    missing_state: bool = False


_INFO_CLASS_MAP: dict[str, type[Any]] = {
    "sensor": SensorInfo,
    "text_sensor": TextSensorInfo,
    "binary_sensor": BinarySensorInfo,
    "switch": SwitchInfo,
    "number": NumberInfo,
    "button": ButtonInfo,
    "light": LightInfo,
    "select": SelectInfo,
    "climate": ClimateInfo,
    "cover": CoverInfo,
    "fan": FanInfo,
    "lock": LockInfo,
    "text": TextInfo,
    "water_heater": WaterHeaterInfo,
}

_STATE_CLASS_MAP: dict[str, type[Any]] = {
    "binary_sensor": BinarySensorState,
    "cover": CoverState,
    "fan": FanState,
    "light": LightState,
    "sensor": SensorState,
    "switch": SwitchState,
    "text_sensor": TextSensorState,
    "climate": ClimateState,
    "number": NumberState,
    "select": SelectState,
    "lock": LockState,
    "text": TextState,
    "water_heater": WaterHeaterState,
}


def _build_dc_from_dict(cls: type[Any], data: dict[str, Any]) -> Any:
    kw = {name: data[name] for name in cls.__dataclass_fields__ if name in data}
    return cls(**kw)


def _infer_service_arg_specs(data: dict[str, Any]) -> list[tuple[str, int]]:
    specs: list[tuple[str, int]] = []
    for k, v in data.items():
        if isinstance(v, bool):
            specs.append((k, 0))
        elif isinstance(v, int):
            specs.append((k, 1))
        elif isinstance(v, float):
            specs.append((k, 2))
        elif isinstance(v, str):
            specs.append((k, 3))
        elif isinstance(v, (list, tuple)) and v:
            first = v[0]
            if isinstance(first, bool):
                specs.append((k, 4))
            elif isinstance(first, int):
                specs.append((k, 5))
            elif isinstance(first, float):
                specs.append((k, 6))
            elif isinstance(first, str):
                specs.append((k, 7))
    return specs


_load_split_part('_native_client_esphomenativeclient_1_1', globals())
class EspHomeNativeClient(_EspHomeNativeClientSplitMixin1, EspHomeProxyClient):
    """Full ESPHome Native API client backed by Rust ``unihome_core`` codecs."""
    def __init__(
        self,
        host: str = "",
        port: int = 6053,
        *,
        address: str | None = None,
        password: str | None = None,
        noise_psk: str | None = None,
        name: str = "",
        client_info: str = "UniHome",
        on_raw_adv: Callable[[str, Any], None] | None = None,
        on_gatt_notify: Callable[[str, int, int, bytes], None] | None = None,
        on_disconnect: Callable[[str, str], None] | None = None,
        on_scanner_state: Callable[[str, int, int, int], None] | None = None,
        tracked_addrs: set[int] | frozenset[int] | Callable[[], set[int] | frozenset[int]] | None = None,
    ) -> None:
        eff_host = str(host or address or "").strip()
        super().__init__(
            eff_host,
            port,
            noise_psk=str(noise_psk or ""),
            name=name,
            client_info=client_info,
            on_raw_adv=on_raw_adv,
            on_gatt_notify=on_gatt_notify,
            on_disconnect=on_disconnect,
            on_scanner_state=on_scanner_state,
            tracked_addrs=tracked_addrs,
        )
        self.password = str(password or "")
        self.device_info_obj = EspHomeDeviceInfo(name=self.name, friendly_name=self.name)
        self._entities: list[Any] = []
        self._state_listeners: list[Callable[[Any], Any]] = []
        self._states_subscribed = False
        self._ble_adv_subscribed = False
        self._conn_free_subscribed = False
        self._pending_list_entities: asyncio.Future[tuple[list[Any], list[UserService]]] | None = None
        self._pending_exec_resp: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._exec_call_seq = 0
        self._api_major = 1
        self._api_minor = 10
    def subscribe_bluetooth_le_raw_advertisements(
        self, cb: Callable[[Any], None]
    ) -> Callable[[], None]:
        unsub = super().subscribe_bluetooth_le_raw_advertisements(cb)
        if self._connected and not self._ble_adv_subscribed:
            self._ble_adv_subscribed = True
            self._send_packet(MSG_BLE_SUB_ADV_REQ, _BLE_SUB_RAW_PAYLOAD)
            self._arm_subscription_watchdog()
        return unsub
    def subscribe_bluetooth_connections_free(
        self, cb: Callable[[int, int], None]
    ) -> Callable[[], None]:
        unsub = super().subscribe_bluetooth_connections_free(cb)
        if self._connected and not self._conn_free_subscribed:
            self._conn_free_subscribed = True
            self._send_packet(MSG_BLE_CONN_FREE_SUB_REQ, b"")
        if self.connections_reported:
            with contextlib.suppress(Exception):
                cb(self.connections_free, self.connections_limit)
        return unsub
    # ---- packet dispatch & lifecycle ---------------------------------------

    def _dispatch_packet(self, msg_type: int, payload: bytes | memoryview) -> None:
        if msg_type == MSG_GET_TIME_REQ:
            resp = _ENCODE_GET_TIME_RESP(int(time.time()), "")
            self._spawn_bg(
                self._send_control_reply(MSG_GET_TIME_RESP, resp),
                name=f"esphome-time-{self.name}",
            )
            return

        if msg_type in _STATE_MSG_TYPES:
            raw_bytes = payload if isinstance(payload, bytes) else bytes(payload)
            try:
                decoded = _DECODE_ENTITY_STATE(msg_type, raw_bytes)
            except ValueError:
                return
            if decoded is not None:
                cls = _STATE_CLASS_MAP.get(str(decoded.get("kind") or ""))
                if cls is not None:
                    st_obj = _build_dc_from_dict(cls, decoded)
                    for cb in tuple(self._state_listeners):
                        with contextlib.suppress(Exception):
                            cb(st_obj)
            return

        if msg_type in _LIST_ENTITY_MSG_TYPES:
            raw_bytes = payload if isinstance(payload, bytes) else bytes(payload)
            try:
                decoded = _DECODE_LIST_ENTITY(msg_type, raw_bytes, self._api_major, self._api_minor)
            except ValueError:
                return
            if decoded is None:
                return
            kind = str(decoded.get("kind") or "")
            if kind == "service":
                args = tuple(
                    UserServiceArg(name=str(a.get("name") or ""), type=int(a.get("type") or 0))
                    for a in (decoded.get("args") or ())
                )
                svc = UserService(
                    name=str(decoded.get("name") or ""),
                    key=int(decoded.get("key") or 0),
                    args=args,
                    supports_response=int(decoded.get("supports_response") or 0),
                )
                if svc.name:
                    self.services[svc.name] = svc
            else:
                cls = _INFO_CLASS_MAP.get(kind)
                if cls is not None:
                    self._entities.append(_build_dc_from_dict(cls, decoded))
            return

        if msg_type == MSG_LIST_ENTITIES_DONE:
            if self._pending_list_entities is not None and not self._pending_list_entities.done():
                self._pending_list_entities.set_result((list(self._entities), list(self.services.values())))
            if self._pending_list_services is not None and not self._pending_list_services.done():
                self._pending_list_services.set_result(True)
            return

        if msg_type == MSG_EXECUTE_SERVICE_RESP:
            call_id = 0
            success = True
            err_msg = ""
            resp_data = b""
            try:
                for fnum, wtype, val in pb_iter_views(payload):
                    if fnum == 1 and wtype == 0:
                        call_id = int(val)  # type: ignore[arg-type]
                    elif fnum == 2 and wtype == 0:
                        success = bool(val)
                    elif fnum == 3 and wtype == 2:
                        err_msg = bytes(val).decode("utf-8", "replace")  # type: ignore[arg-type]
                    elif fnum == 4 and wtype == 2:
                        resp_data = bytes(val)  # type: ignore[arg-type]
            except (ValueError, struct.error) as exc:
                _LOG.warning("esphome %s: dropping malformed EXECUTE_SERVICE_RESP: %s", self.name, exc)
                return
            fut = self._pending_exec_resp.pop(call_id, None)
            if fut is not None and not fut.done():
                if not success:
                    fut.set_exception(EspHomeApiError(err_msg or "service execution failed"))
                else:
                    fut.set_result({"call_id": call_id, "success": success, "response_data": resp_data})
            return

        super()._dispatch_packet(msg_type, payload)
    def _fail_pending(self, exc: Exception) -> None:
        if self._pending_list_entities is not None and not self._pending_list_entities.done():
            self._pending_list_entities.set_exception(exc)
        for fut in list(self._pending_exec_resp.values()):
            if not fut.done():
                fut.set_exception(exc)
        self._pending_exec_resp.clear()
        super()._fail_pending(exc)
    async def _close_impl(self, *, caller: asyncio.Task[Any] | None = None) -> None:
        self._states_subscribed = False
        self._ble_adv_subscribed = False
        self._conn_free_subscribed = False
        await super()._close_impl(caller=caller)
