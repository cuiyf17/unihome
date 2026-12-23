# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'native_client' == '__init__' else _il.import_module('.native_client', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EspHomeNativeClientSplitMixin1:
    __slots__ = ()

    @property
    def _connection(self) -> Any:
        """Expose active transport handle for ``EspHomeManager.get_client`` liveness check."""
        return (self._writer if self._writer is not None else self._native_conn_id) if self._connected else None
    async def connect(self, timeout: float = 10.0, *, login: bool = True) -> EspHomeDeviceInfo:
        async with self._connect_lock:
            if (
                self._writer is not None
                or self._native_conn_id
                or self._connected
                or self._rx_task is not None
                or self._ping_task is not None
            ):
                await self._close_impl()
            self._session_gen += 1
            gen = self._session_gen
            self._reset_conn_fields()
            self._entities.clear()
            self.services.clear()
            self._states_subscribed = False
            self._ble_adv_subscribed = False
            self._conn_free_subscribed = False
            try:
                hello_pb = _ENCODE_HELLO(self.client_info, 1, 10)
                hello_resp = await self._open_and_hello(hello_pb, timeout=timeout, gen=gen)
                hello = _DECODE_HELLO(hello_resp)
                api_maj = int(hello.get("api_version_major", 1))
                api_min = int(hello.get("api_version_minor", 10))
                server_name = str(hello.get("name") or self.name)
                for fnum, wtype, val in pb_iter_views(hello_resp):
                    if fnum == 5 and wtype == 0:
                        self.server_keepalive_interval = int(val)  # type: ignore[arg-type]
                self._api_major = api_maj
                self._api_minor = api_min

                authed = False
                if login and (api_maj, api_min) < (1, 10):
                    await self._authenticate(timeout=min(timeout, 5.0))
                    authed = True

                t_info = time.monotonic()
                info_raw = await self._request_one(MSG_DEVICE_INFO_REQ, b"", MSG_DEVICE_INFO_RESP, timeout=timeout)
                self._record_rtt((time.monotonic() - t_info) * 1000.0)
                dinfo = _DECODE_DEVICE_INFO(info_raw, api_maj, api_min)
                if login and not authed and bool(dinfo.get("uses_password")):
                    await self._authenticate(timeout=min(timeout, 5.0))

                dev_name = str(dinfo.get("name") or server_name or self.name)
                self.name = dev_name
                self.device_info_obj = EspHomeDeviceInfo(
                    uses_password=bool(dinfo.get("uses_password", False)),
                    name=dev_name,
                    friendly_name=str(dinfo.get("friendly_name") or dev_name),
                    mac_address=str(dinfo.get("mac_address") or ""),
                    esphome_version=str(dinfo.get("esphome_version") or ""),
                    compilation_time=str(dinfo.get("compilation_time") or ""),
                    model=str(dinfo.get("model") or ""),
                    has_deep_sleep=bool(dinfo.get("has_deep_sleep", False)),
                    project_name=str(dinfo.get("project_name") or ""),
                    project_version=str(dinfo.get("project_version") or ""),
                    webserver_port=int(dinfo.get("webserver_port") or 0),
                    legacy_bluetooth_proxy_version=int(dinfo.get("legacy_bluetooth_proxy_version") or 0),
                    manufacturer=str(dinfo.get("manufacturer") or ""),
                    legacy_voice_assistant_version=int(dinfo.get("legacy_voice_assistant_version") or 0),
                    bluetooth_proxy_feature_flags=int(
                        dinfo.get("bluetooth_proxy_feature_flags_compat")
                        or dinfo.get("bluetooth_proxy_feature_flags")
                        or 0
                    ),
                    suggested_area=str(dinfo.get("suggested_area") or ""),
                    voice_assistant_feature_flags=int(dinfo.get("voice_assistant_feature_flags") or 0),
                    bluetooth_mac_address=str(dinfo.get("bluetooth_mac_address") or ""),
                    api_encryption_supported=bool(dinfo.get("api_encryption_supported", False)),
                    api_version_major=api_maj,
                    api_version_minor=api_min,
                )
                if not self._native_conn_id:
                    self._ping_task = asyncio.create_task(self._ping_loop(gen), name=f"esphome-ping-{self.name}")
                self.last_error = ""
                return self.device_info_obj
            except Exception as exc:
                self.last_error = str(exc)
                await self._close_impl()
                raise EspHomeApiError(f"{self.name}: {exc}") from exc
            except BaseException:
                await self._close_impl()
                raise
    async def _authenticate(self, *, timeout: float = 5.0) -> None:
        auth_req = _ENCODE_AUTH(self.password)
        auth_resp = await self._request_one(MSG_CONNECT_REQ, auth_req, MSG_CONNECT_RESP, timeout=timeout)
        if _DECODE_AUTH(auth_resp):
            raise EspHomeApiError("invalid password")
    async def device_info(self) -> EspHomeDeviceInfo:
        return self.device_info_obj
    async def list_entities_services(self, timeout: float = 10.0) -> tuple[list[Any], list[UserService]]:
        self._entities.clear()
        self.services.clear()
        fut: asyncio.Future[tuple[list[Any], list[UserService]]] = asyncio.get_running_loop().create_future()
        self._supersede_future(self._pending_list_entities)
        self._pending_list_entities = fut
        try:
            await self._write_and_drain([(MSG_LIST_ENTITIES_REQ, b"")], timeout=timeout)
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            if self._pending_list_entities is fut:
                self._pending_list_entities = None
    def subscribe_states(self, on_state: Callable[[Any], Any]) -> Callable[[], None]:
        self._state_listeners.append(on_state)
        if self._connected and not self._states_subscribed:
            self._states_subscribed = True
            self._send_packet(MSG_SUBSCRIBE_STATES_REQ, b"")

        def _unsub() -> None:
            if on_state in self._state_listeners:
                self._state_listeners.remove(on_state)

        return _unsub
    # ---- synchronous non-blocking entity commands --------------------------

    def switch_command(self, key: int, state: bool) -> None:
        self._send_packet(MSG_SWITCH_COMMAND_REQ, _ENCODE_SWITCH_CMD(int(key), bool(state)))
    def number_command(self, key: int, state: float) -> None:
        self._send_packet(MSG_NUMBER_COMMAND_REQ, _ENCODE_NUMBER_CMD(int(key), float(state)))
    def button_command(self, key: int) -> None:
        self._send_packet(MSG_BUTTON_COMMAND_REQ, _ENCODE_BUTTON_CMD(int(key)))
    def select_command(self, key: int, state: str) -> None:
        self._send_packet(MSG_SELECT_COMMAND_REQ, _ENCODE_SELECT_CMD(int(key), str(state)))
    def text_command(self, key: int, state: str) -> None:
        self._send_packet(MSG_TEXT_COMMAND_REQ, _ENCODE_TEXT_CMD(int(key), str(state)))
    def light_command(
        self,
        key: int,
        *,
        state: bool | None = None,
        brightness: float | None = None,
        color_mode: int | None = None,
        color_brightness: float | None = None,
        rgb: tuple[float, float, float] | None = None,
        white: float | None = None,
        color_temperature: float | None = None,
        cold_white: float | None = None,
        warm_white: float | None = None,
        transition_length: float | int | None = None,
        flash_length: float | int | None = None,
        effect: str | None = None,
        device_id: int | None = None,
    ) -> None:
        params: dict[str, Any] = {}
        if state is not None:
            params["state"] = bool(state)
        for name, val in (
            ("brightness", brightness),
            ("color_brightness", color_brightness),
            ("white", white),
            ("color_temperature", color_temperature),
            ("cold_white", cold_white),
            ("warm_white", warm_white),
        ):
            if val is not None:
                params[name] = float(val)
        if rgb is not None:
            params["rgb"] = (float(rgb[0]), float(rgb[1]), float(rgb[2]))
        if color_mode is not None:
            params["color_mode"] = int(color_mode)
        if transition_length is not None:
            params["transition_length"] = (
                int(round(transition_length * 1000))
                if isinstance(transition_length, float)
                else int(transition_length)
            )
        if flash_length is not None:
            params["flash_length"] = (
                int(round(flash_length * 1000))
                if isinstance(flash_length, float)
                else int(flash_length)
            )
        if effect is not None:
            params["effect"] = str(effect)
        if device_id is not None:
            params["device_id"] = int(device_id)
        self._send_packet(MSG_LIGHT_COMMAND_REQ, _ENCODE_LIGHT_CMD(int(key), params))
    def climate_command(
        self,
        key: int,
        *,
        mode: int | None = None,
        target_temperature: float | None = None,
        target_temperature_low: float | None = None,
        target_temperature_high: float | None = None,
        fan_mode: int | None = None,
        swing_mode: int | None = None,
        custom_fan_mode: str | None = None,
        preset: int | None = None,
        custom_preset: str | None = None,
        target_humidity: float | None = None,
        device_id: int | None = None,
    ) -> None:
        params: dict[str, Any] = {}
        for name, val in (
            ("mode", mode),
            ("fan_mode", fan_mode),
            ("swing_mode", swing_mode),
            ("preset", preset),
            ("device_id", device_id),
        ):
            if val is not None:
                params[name] = int(val)
        for name, val in (
            ("target_temperature", target_temperature),
            ("target_temperature_low", target_temperature_low),
            ("target_temperature_high", target_temperature_high),
            ("target_humidity", target_humidity),
        ):
            if val is not None:
                params[name] = float(val)
        if custom_fan_mode is not None:
            params["custom_fan_mode"] = str(custom_fan_mode)
        if custom_preset is not None:
            params["custom_preset"] = str(custom_preset)
        self._send_packet(MSG_CLIMATE_COMMAND_REQ, _ENCODE_CLIMATE_CMD(int(key), params))
    def cover_command(
        self,
        key: int,
        *,
        legacy_command: int | None = None,
        position: float | None = None,
        tilt: float | None = None,
        stop: bool = False,
        stop_tilt: bool = False,
        toggle: bool = False,
        device_id: int | None = None,
    ) -> None:
        params: dict[str, Any] = {
            "stop": bool(stop),
            "stop_tilt": bool(stop_tilt),
            "toggle": bool(toggle),
        }
        if legacy_command is not None:
            params["legacy_command"] = int(legacy_command)
        if position is not None:
            params["position"] = float(position)
        if tilt is not None:
            params["tilt"] = float(tilt)
        if device_id is not None:
            params["device_id"] = int(device_id)
        self._send_packet(MSG_COVER_COMMAND_REQ, _ENCODE_COVER_CMD(int(key), params))
    def fan_command(
        self,
        key: int,
        *,
        state: bool | None = None,
        speed: int | None = None,
        oscillating: bool | None = None,
        direction: int | None = None,
        speed_level: int | None = None,
        preset_mode: str | None = None,
        device_id: int | None = None,
    ) -> None:
        params: dict[str, Any] = {}
        if state is not None:
            params["state"] = bool(state)
        if oscillating is not None:
            params["oscillating"] = bool(oscillating)
        for name, val in (
            ("speed", speed),
            ("direction", direction),
            ("speed_level", speed_level),
            ("device_id", device_id),
        ):
            if val is not None:
                params[name] = int(val)
        if preset_mode is not None:
            params["preset_mode"] = str(preset_mode)
        self._send_packet(MSG_FAN_COMMAND_REQ, _ENCODE_FAN_CMD(int(key), params))
    def lock_command(
        self,
        key: int,
        command: int,
        *,
        code: str | None = None,
        device_id: int | None = None,
    ) -> None:
        payload = _ENCODE_LOCK_CMD(
            int(key),
            int(command),
            str(code) if code is not None else None,
            int(device_id) if device_id is not None else None,
        )
        self._send_packet(MSG_LOCK_COMMAND_REQ, payload)
    def water_heater_command(
        self,
        key: int,
        *,
        mode: int | None = None,
        target_temperature: float | None = None,
        target_temperature_low: float | None = None,
        target_temperature_high: float | None = None,
        on: bool | None = None,
        away: bool | None = None,
        device_id: int | None = None,
    ) -> None:
        params: dict[str, Any] = {}
        if mode is not None:
            params["mode"] = int(mode)
        if device_id is not None:
            params["device_id"] = int(device_id)
        for name, val in (
            ("target_temperature", target_temperature),
            ("target_temperature_low", target_temperature_low),
            ("target_temperature_high", target_temperature_high),
        ):
            if val is not None:
                params[name] = float(val)
        if on is not None:
            params["on"] = bool(on)
        if away is not None:
            params["away"] = bool(away)
        self._send_packet(MSG_WATER_HEATER_COMMAND_REQ, _ENCODE_WATER_HEATER_CMD(int(key), params))
    async def execute_service(
        self,
        service: UserService | Any | str,
        data: dict[str, Any] | None = None,
        *,
        return_response: bool = False,
        timeout: float = 5.0,
    ) -> Any:
        svc = self.services.get(service) if isinstance(service, str) else service
        if svc is None or not self._connected:
            return False
        if svc.name == "send_mesh_pdu" and data:
            pdus = data.get("net_pdus")
            if isinstance(pdus, (list, tuple)) and pdus:
                return await self.send_adv_mesh_pdu(pdus)
            pdu = data.get("net_pdu")
            if isinstance(pdu, (bytes, bytearray)):
                return await self.send_adv_mesh_pdu(pdu)
            pdu_hex = str(data.get("pdu_hex") or "")
            if pdu_hex:
                return await self.send_adv_mesh_pdu(bytes.fromhex(pdu_hex))

        payload_dict = dict(data) if data else {}
        svc_args = getattr(svc, "args", None) or ()
        if svc_args:
            arg_specs = [(str(a.name), int(a.type)) for a in svc_args]
        else:
            arg_specs = _infer_service_arg_specs(payload_dict)

        call_id: int | None = None
        fut: asyncio.Future[dict[str, Any]] | None = None
        if return_response:
            self._exec_call_seq += 1
            call_id = self._exec_call_seq
            fut = asyncio.get_running_loop().create_future()
            self._pending_exec_resp[call_id] = fut

        req_pb = _ENCODE_EXECUTE_SERVICE(
            int(svc.key),
            arg_specs,
            json.dumps(payload_dict),
            call_id=call_id,
            return_response=bool(return_response),
            api_major=self._api_major,
            api_minor=self._api_minor,
        )
        try:
            await self._write_and_drain([(MSG_EXECUTE_SERVICE_REQ, req_pb)], timeout=timeout)
            if fut is not None:
                return await asyncio.wait_for(fut, timeout=timeout)
            return True
        finally:
            if call_id is not None:
                self._pending_exec_resp.pop(call_id, None)
