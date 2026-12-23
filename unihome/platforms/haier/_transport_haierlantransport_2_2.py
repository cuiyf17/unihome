# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'transport' == '__init__' else _il.import_module('.transport', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _HaierLanTransportSplitMixin2:
    __slots__ = ()

    async def _handle_lock_or_guard_locked(
        self, dev: _HaierDev, key: PropKey, value: Any, spec: HaierAttrSpec
    ) -> PropValue | None:
        if spec.key == "dual_heater_lock":
            lock_on = bool(value)
            changed_lock = dev.cfg.dual_heater_lock != lock_on
            dev.cfg.dual_heater_lock = lock_on
            dev.attrs["dual_heater_lock"] = lock_on
            if changed_lock and callable(self._persist):
                res = self._persist("haier_locks", {dev.info.did: lock_on})
                if inspect.isawaitable(res):
                    await res
            pv = PropValue(key=key, value=lock_on, code=0, source=self.kind)
            self.bus.publish(PROP, pv)
            if lock_on and (
                bool(dev.attrs.get("dual_heater")) or dev.attrs.get("mode") == "dual_heat"
            ):
                with contextlib.suppress(Exception):
                    await self._send_dual_heater_off_locked(dev)
            return pv
        if dev.cfg.dual_heater_lock and _is_dual_heat_value(spec.key, value):
            self._reset_dual_heater_state(dev)
            coerced: Any = False if spec.key == "dual_heater" else "heat_pump"
            return PropValue(key=key, value=coerced, code=0, source=self.kind)
        return None
    async def _send_cloud_prop_locked(
        self,
        dev: _HaierDev,
        key: PropKey,
        spec: HaierAttrSpec,
        norm_val: Any,
        cloud_id: str,
        *,
        publish: bool = True,
    ) -> PropValue:
        if not spec.cloud_key or self._cloud_ws is None or not self._cloud_ws.connected:
            raise TransportError("haier cloud session not connected for digital-model control")
        delay_s = 0
        if spec.cloud_key == "heatingMode" and (
            dev.attrs.get("on_off_status") is False or dev.attrs.get("power") is False
        ):
            on_ok = await self._cloud_ws.send_command(cloud_id, {"onOffStatus": True})
            if on_ok:
                delay_s = 3
                prof_attrs = self._profile_for_dev(dev).attrs
                for idx, attr_spec in enumerate(prof_attrs, 1):
                    if attr_spec.key in ("on_off_status", "power"):
                        dev.attrs[attr_spec.key] = True
                        self.bus.publish(
                            PROP,
                            PropValue(
                                key=PropKey(dev.info.did, 2, idx),
                                value=True,
                                code=0,
                                source=self.kind,
                            ),
                        )
        cmd_args: dict[str, Any] = {spec.cloud_key: encode_cloud_value(spec, norm_val)}
        mirrored_spec: HaierAttrSpec | None = None
        mirror_ckey = _MIRROR_CLOUD_KEYS.get(spec.cloud_key)
        mirror_key = _MIRROR_ATTR_KEYS.get(spec.key)
        if mirror_ckey or mirror_key:
            prof = self._profile_for_dev(dev)
            by_cloud = cloud_attr_index(prof)
            if mirror_ckey and mirror_ckey in by_cloud:
                mirrored_spec = by_cloud[mirror_ckey][0]
            elif mirror_key:
                hit = profile_key_index(prof).get(mirror_key)
                if hit is not None and hit[1].cloud_key:
                    mirrored_spec = hit[1]
            if mirrored_spec is not None and mirrored_spec.writable and mirrored_spec.cloud_key:
                cmd_args[mirrored_spec.cloud_key] = encode_cloud_value(mirrored_spec, norm_val)
        if delay_s > 0 and (
            isinstance(self._cloud_ws, HaierCloudWsSession)
            or "delay_seconds" in inspect.signature(self._cloud_ws.send_command).parameters
        ):
            ok = await self._cloud_ws.send_command(cloud_id, cmd_args, delay_seconds=delay_s)
        else:
            ok = await self._cloud_ws.send_command(cloud_id, cmd_args)
        if not ok:
            raise TransportError("haier cloud command failed")
        dev.attrs[spec.key] = norm_val
        pv = PropValue(key=key, value=norm_val, code=0, source=self.kind)
        if publish:
            self.bus.publish(PROP, pv)
        self._sync_paired_attrs(dev, spec.key, norm_val, publish=True)
        if mirrored_spec is not None and mirrored_spec.cloud_key in cmd_args:
            dev.attrs[mirrored_spec.key] = norm_val
            self._publish_attr(dev, mirrored_spec.key, norm_val)
        return pv
    async def set_props(self, values: Iterable[PropValue | tuple[PropKey, Any]]) -> list[PropValue]:
        if not self._started:
            raise TransportError("haier LAN transport not started")
        parsed: list[tuple[PropKey, Any, _HaierDev, Any]] = []
        for item in values:
            key, value = (item.key, item.value) if isinstance(item, PropValue) else item
            dev = self._devs.get(key.did)
            if dev is None:
                raise NotSupported(f"haier: unknown device {key.did}")
            prof = self._profile_for_dev(dev)
            idx = key.piid - 1
            if key.siid not in (1, 2) or not (0 <= idx < len(prof.attrs)):
                raise NotSupported(f"haier: invalid property index {key.siid}.{key.piid}")
            spec = prof.attrs[idx]
            if not spec.writable:
                raise NotSupported(f"haier attribute not writable: {spec.key}")
            value = _clamp_spec_value(spec, value)
            parsed.append((key, value, dev, spec))

        by_did: dict[str, list[tuple[PropKey, Any, _HaierDev, Any]]] = {}
        for entry in parsed:
            by_did.setdefault(entry[0].did, []).append(entry)

        results: dict[PropKey, PropValue] = {}

        async def _write_did(did: str, items: list[tuple[PropKey, Any, _HaierDev, Any]]) -> None:
            dev = self._devs[did]
            cloud_id = dev.cfg.mac or did.removeprefix("haier:")
            is_lhpa200 = self._is_lhpa200(dev)
            if dev.session is not None:
                async with dev.lock:
                    for key, value, _, spec in items:
                        handled = await self._handle_lock_or_guard_locked(dev, key, value, spec)
                        if handled is not None:
                            results[key] = handled
                            continue
                        attr_name = spec.key
                        if (
                            attr_name == "power"
                            and dev.session.connected
                            and attr_name not in dev.pending
                            and attr_name in dev.attrs
                            and bool(dev.attrs[attr_name]) == bool(value)
                        ):
                            results[key] = PropValue(
                                key=key, value=bool(value), code=0, source=self.kind
                            )
                            continue
                        norm_val = _norm_mode_value(is_lhpa200, attr_name, value)
                        if not (is_lhpa200 and attr_name in _USS_WRITABLE_ATTRS):
                            if not spec.cloud_key or self._cloud_ws is None or not self._cloud_ws.connected:
                                raise TransportError("haier cloud session not connected for digital-model control")
                        dev.pending[attr_name] = (norm_val, self._clock() + self._confirm_window)
                        opt_pv = PropValue(key=key, value=norm_val, code=0, source=self.kind)
                        self.bus.publish(PROP, opt_pv)
                        self._arm(dev)
                        if not (is_lhpa200 and attr_name in _USS_WRITABLE_ATTRS):
                            try:
                                results[key] = await self._send_cloud_prop_locked(
                                    dev, key, spec, norm_val, cloud_id, publish=False
                                )
                            except Exception as err:
                                dev.pending.pop(attr_name, None)
                                if attr_name in dev.attrs:
                                    self.bus.publish(
                                        PROP,
                                        PropValue(
                                            key=key, value=dev.attrs[attr_name], code=0, source=self.kind
                                        ),
                                    )
                                self._record_error(err)
                                raise TransportError(str(err)) from err
                            continue
                        try:
                            t_cmd = self._clock()
                            attrs = await dev.session.send_command(
                                attr_name, value, timeout=dev.cfg.timeout
                            )
                            cmd_ms = max(0.0, (self._clock() - t_cmd) * 1000.0)
                            link_rtt = (
                                self.health.rtt_ms_ewma
                                if self.health.rtt_ms_ewma is not None
                                else getattr(dev.session, "last_rtt_ms", None)
                            )
                            self._last_op_rtt_ms[did] = (
                                min(cmd_ms, float(link_rtt))
                                if isinstance(link_rtt, (int, float)) and link_rtt > 0.0
                                else cmd_ms
                            )
                            dev.attrs.update(attrs)
                            final_val = dev.attrs.get(attr_name, norm_val)
                            if final_val == norm_val:
                                dev.pending.pop(attr_name, None)
                            res_pv = PropValue(key=key, value=final_val, code=0, source=self.kind)
                            if final_val != norm_val:
                                self.bus.publish(PROP, res_pv)
                            self._sync_paired_attrs(dev, attr_name, final_val, publish=True)
                            results[key] = res_pv
                        except NotSupported:
                            dev.pending.pop(attr_name, None)
                            raise
                        except Exception as err:
                            if spec.cloud_key and self._cloud_ws is not None and self._cloud_ws.connected:
                                with contextlib.suppress(Exception):
                                    if await self._cloud_ws.send_command(
                                        cloud_id, {spec.cloud_key: encode_cloud_value(spec, norm_val)}
                                    ):
                                        dev.attrs[attr_name] = norm_val
                                        self._sync_paired_attrs(dev, attr_name, norm_val, publish=True)
                                        results[key] = opt_pv
                                        continue
                            dev.pending.pop(attr_name, None)
                            if attr_name in dev.attrs:
                                self.bus.publish(
                                    PROP,
                                    PropValue(
                                        key=key, value=dev.attrs[attr_name], code=0, source=self.kind
                                    ),
                                )
                            self._record_error(err)
                            raise TransportError(str(err)) from err
                return

            async with dev.lock:
                eff_proto = (dev.resolved_proto or dev.cfg.protocol).strip().lower()
                if eff_proto == "uss":
                    try:
                        for key, value, _, spec in items:
                            handled = await self._handle_lock_or_guard_locked(dev, key, value, spec)
                            if handled is not None:
                                results[key] = handled
                                continue
                            attr_name = spec.key
                            norm_val = _norm_mode_value(is_lhpa200, attr_name, value)
                            if not (is_lhpa200 and attr_name in _USS_WRITABLE_ATTRS):
                                results[key] = await self._send_cloud_prop_locked(
                                    dev, key, spec, norm_val, cloud_id
                                )
                                continue
                            attrs, _kv = await uss_set_property(
                                dev.cfg.host,
                                dev.cfg.mac,
                                dev.cfg.key,
                                attr_name,
                                value,
                                port=dev.cfg.port,
                                timeout=dev.cfg.timeout,
                                model=dev.cfg.model,
                            )
                            dev.attrs.update(attrs)
                            final_val = dev.attrs.get(attr_name, norm_val)
                            results[key] = self._publish_and_sync_prop(dev, key, attr_name, final_val)
                    except NotSupported:
                        raise
                    except Exception as err:
                        self._set_dev_online(dev, False)
                        self._record_error(err)
                        raise TransportError(str(err)) from err
                    return

                cloud_ready = bool(self._cloud_ws is not None and self._cloud_ws.connected)
                use_lan_json = (
                    eff_proto == "uhome_json"
                    or (dev.json_client is not None and dev.json_client._writer is not None)
                    or not cloud_ready
                )
                lan_items = []
                for key, value, _, spec in items:
                    handled = await self._handle_lock_or_guard_locked(dev, key, value, spec)
                    if handled is not None:
                        results[key] = handled
                        continue
                    attr_name = spec.key
                    norm_val = _norm_mode_value(is_lhpa200, attr_name, value)
                    if not use_lan_json and not (is_lhpa200 and attr_name in _USS_WRITABLE_ATTRS) and spec.cloud_key and cloud_ready:
                        results[key] = await self._send_cloud_prop_locked(
                            dev, key, spec, norm_val, cloud_id
                        )
                        continue
                    lan_items.append((key, value, attr_name, norm_val, spec))
                if not lan_items:
                    return

                dev_prof = self._profile_for_dev(dev)
                client: HaierLanClient | None = None
                reusable = False
                try:
                    was_cached = dev.json_client is not None and dev.json_client._writer is not None
                    client, reusable = await self._acquire_lan_client_locked(dev)
                    self._note_resolved_client(dev, client)
                    for idx_item, (key, value, attr_name, norm_val, _spec) in enumerate(lan_items):
                        t_cmd = self._clock()
                        try:
                            rsp = await client.set_property(attr_name, value, profile=dev_prof)
                        except NotSupported:
                            raise
                        except Exception:
                            if not (reusable and was_cached and idx_item == 0):
                                raise
                            await self._drop_json_client_locked(dev)
                            t_cmd = self._clock()
                            client, reusable = await self._acquire_lan_client_locked(dev)
                            self._note_resolved_client(dev, client)
                            rsp = await client.set_property(attr_name, value, profile=dev_prof)
                        self._last_op_rtt_ms[did] = max(0.0, (self._clock() - t_cmd) * 1000.0)
                        if isinstance(rsp, dict):
                            rc = rsp.get("code")
                            if (
                                rsp.get("ok") is False
                                or (isinstance(rc, int) and not isinstance(rc, bool) and rc != 0)
                                or rsp.get("error")
                            ):
                                raise TransportError(
                                    f"haier set rejected: {rsp.get('error') or rc or 'ok=False'}"
                                )
                            if isinstance(rsp.get("attrs"), dict):
                                dev.attrs.update(rsp["attrs"])
                        dev.attrs[attr_name] = (
                            dev.attrs.get(attr_name, norm_val) if client._proto == "uss" else norm_val
                        )
                        final_val = dev.attrs[attr_name]
                        results[key] = self._publish_and_sync_prop(dev, key, attr_name, final_val)
                except NotSupported:
                    raise
                except Exception as err:
                    if reusable:
                        await self._drop_json_client_locked(dev)
                    pending_items = [row for row in lan_items if row[0] not in results]
                    if (
                        cloud_ready
                        and pending_items
                        and all(bool(row[4].cloud_key) for row in pending_items)
                    ):
                        for key, _value, _attr_name, norm_val, spec in pending_items:
                            results[key] = await self._send_cloud_prop_locked(
                                dev, key, spec, norm_val, cloud_id
                            )
                    else:
                        self._set_dev_online(dev, False)
                        self._record_error(err)
                        raise TransportError(str(err)) from err
                finally:
                    if client is not None and not reusable:
                        await client.close()

        if len(by_did) == 1:
            did, items = next(iter(by_did.items()))
            await _write_did(did, items)
        elif by_did:
            outcomes = await asyncio.gather(
                *(_write_did(did, items) for did, items in by_did.items()),
                return_exceptions=True,
            )
            for err in outcomes:
                if isinstance(err, BaseException):
                    raise err
        return [results[key] for key, _, _, _ in parsed]
    async def call_action(self, call: ActionCall) -> Any:
        dev = self._devs.get(call.did)
        if dev is None:
            raise NotSupported(f"haier: unknown device {call.did}")
        if call.siid == 2:
            prof = self._profile_for_dev(dev)
            idx = call.aiid - 1
            if 0 <= idx < len(prof.actions):
                _akey, _aname, ckey = prof.actions[idx]
                if self._cloud_ws is not None and self._cloud_ws.connected:
                    cloud_id = dev.cfg.mac or call.did.removeprefix("haier:")
                    arg: Any = ckey if ckey == "stopCurrentAlarm" else True
                    if await self._cloud_ws.send_command(cloud_id, {ckey: arg}):
                        return {"ok": True}
                raise TransportError(f"haier cloud session not connected for action {ckey}")
        raise NotSupported(f"haier: action {call.siid}.{call.aiid} not supported")
