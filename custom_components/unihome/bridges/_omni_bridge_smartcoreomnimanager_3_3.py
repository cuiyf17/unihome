from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'omni_bridge' == '__init__' else _il.import_module('.omni_bridge', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _SmartCoreOmniManagerSplitMixin3:
    __slots__ = ()

    async def _drain_once(self) -> bool:
        eng = self._state_engine
        sb = self._switchboard
        if self._stopped or sb is None:
            return False
        if eng is not None and callable(getattr(eng, "drain_prepared_lanes_py", None)):
            lanes: Any = None
            with suppress(Exception):
                lanes = eng.drain_prepared_lanes_py(128, None, _SELF_CTX_TTL_MS)
            if not lanes:
                return False
            if len(lanes) == 1:
                for item in lanes[0]:
                    await self._execute_outbound_command(item)
                return True

            async def _run_lane(items: list[Mapping[str, Any]]) -> None:
                for item in items:
                    await self._execute_outbound_command(item)

            await asyncio.gather(*(_run_lane(lane) for lane in lanes), return_exceptions=True)
            return True

        cmds: Any = None
        with suppress(Exception):
            drain_py = getattr(sb, "drain_driver_commands_py", None)
            if callable(drain_py):
                cmds = drain_py(128)
            else:
                raw = sb.drain_driver_commands_json(128)
                if raw and raw != "[]":
                    cmds = _json_loads(raw)
        if not cmds:
            return False
        if len(cmds) == 1:
            await self._execute_outbound_command(cmds[0])
            return True
        groups: dict[str, list[Mapping[str, Any]]] = {}
        for cmd in cmds:
            key = str(cmd.get("did") or cmd.get("entity_id") or "")
            groups.setdefault(key, []).append(cmd)

        async def _run_group(items: list[Mapping[str, Any]]) -> None:
            for item in items:
                await self._execute_outbound_command(item)

        await asyncio.gather(*(_run_group(g) for g in groups.values()), return_exceptions=True)
        return True
    async def _drain_until_empty(self) -> None:
        self._drain_running = True
        try:
            while not self._stopped and self._switchboard is not None:
                self._drain_pending = False
                if not await self._drain_once() and not self._drain_pending:
                    break
        finally:
            self._drain_running = False
    async def _drain_loop(self) -> None:
        idle_sleep = _DRAIN_INTERVAL_S
        while not self._stopped:
            if await self._drain_once():
                idle_sleep = _DRAIN_INTERVAL_S
            else:
                await asyncio.sleep(idle_sleep)
                idle_sleep = min(_DRAIN_IDLE_MAX_S, idle_sleep * 1.5)
    async def _readback_prop_bg(self, hub: Any, did: str, key: tuple[int, int]) -> None:
        from unihome.core.types import PropKey

        try:
            await hub.get_props([PropKey(did, key[0], key[1])])
        except Exception as err:
            _LOG.debug(
                "Fast-path readback failed for %s %d.%d: %s",
                did,
                key[0],
                key[1],
                type(err).__name__,
            )
    async def _dispatch_hub_prop_write(
        self,
        hub: Any,
        did: str,
        eid: str,
        siid: int,
        piid: int,
        val: Any,
        *,
        generation: int = 0,
        command_id: int = 0,
    ) -> tuple[str, tuple[int, int] | None, str]:
        sb = self._switchboard
        if sb is not None and (generation > 0 or command_id > 0):
            valid_fn = getattr(sb, "is_command_valid", None)
            if callable(valid_fn) and not valid_fn(eid, did, generation):
                return ("stale", None, did)
        from unihome.core.types import PropKey, is_write_ok

        target_key = PropKey(did, siid, piid)
        try:
            res = await hub.set_props(did, {(siid, piid): val})
            if not isinstance(res, Iterable) or isinstance(res, (str, bytes)):
                return ("failed", (siid, piid), did)
            matched = [r for r in res if getattr(r, "key", None) == target_key]
            if not matched:
                return ("failed", (siid, piid), did)
            if any(not is_write_ok(getattr(r, "code", None)) for r in matched):
                return ("failed", (siid, piid), did)
            return ("ok", (siid, piid), did)
        except NotImplementedError:
            return ("not_handled", None, did)
        except TimeoutError:
            return ("timeout", (siid, piid), did)
        except Exception:
            return ("failed", (siid, piid), did)
    async def _try_hub_fast_path(
        self,
        did: str,
        eid: str,
        service: str,
        params: Mapping[str, Any],
        *,
        generation: int = 0,
        command_id: int = 0,
        pre_resolved: Any = None,
    ) -> tuple[str, tuple[int, int] | None, str]:
        """Dispatch directly through UniHome's in-memory Hub using Rust `FastPathSpec` resolution."""
        if not did and not eid:
            return ("not_handled", None, did)
        hub = getattr(self.rt, "hub", None)
        if hub is None or not callable(getattr(hub, "set_props", None)):
            return ("not_handled", None, did)

        if isinstance(pre_resolved, tuple) and len(pre_resolved) == 5:
            _kind, r_did, r_siid, r_piid, r_val = pre_resolved
            return await self._dispatch_hub_prop_write(
                hub,
                str(r_did),
                eid,
                int(r_siid),
                int(r_piid),
                r_val,
                generation=generation,
                command_id=command_id,
            )

        did, desc, ent_obj = self._resolve_ent_desc(did, eid)
        if desc is None or not did:
            return ("not_handled", None, did)
        props = getattr(desc, "props", None) or {}
        svc = service.lower()
        ref: Any = None
        val: Any = None
        if svc in ("turn_on", "turn_off"):
            if params:
                return ("not_handled", None, did)
            ref = props.get("on")
            if ref is None:
                return ("not_handled", None, did)
            inverted = bool(getattr(ent_obj, "_invert", False)) or bool(
                (getattr(desc, "options", None) or {}).get("invert", False)
            )
            val = (svc == "turn_off") if inverted else (svc == "turn_on")
        elif svc == "set_temperature":
            if "temperature" not in params or len(params) != 1:
                return ("not_handled", None, did)
            raw_t = params["temperature"]
            if isinstance(raw_t, bool) or not isinstance(raw_t, (int, float)) or not math.isfinite(raw_t):
                return ("not_handled", None, did)
            ref = props.get("target_temperature") or props.get("temperature")
            if ref is None:
                return ("not_handled", None, did)
            val = raw_t
        else:
            return ("not_handled", None, did)

        siid = getattr(ref, "siid", None)
        piid = getattr(ref, "piid", None)
        if (
            isinstance(siid, bool)
            or isinstance(piid, bool)
            or not isinstance(siid, int)
            or not isinstance(piid, int)
            or siid <= 0
            or piid <= 0
        ):
            return ("not_handled", None, did)
        spec_fn = getattr(hub, "spec_for", None)
        spec = spec_fn(did) if callable(spec_fn) else None
        if spec is not None and callable(getattr(spec, "prop", None)):
            prop = spec.prop(siid, piid)
            if prop is not None:
                fmt = str(getattr(prop, "format", None) or getattr(prop, "fmt", "") or "").lower()
                if svc in ("turn_on", "turn_off") and fmt and fmt != "bool":
                    return ("not_handled", None, did)
                if svc == "set_temperature" and fmt in ("bool", "string"):
                    return ("not_handled", None, did)

        return await self._dispatch_hub_prop_write(
            hub,
            did,
            eid,
            siid,
            piid,
            val,
            generation=generation,
            command_id=command_id,
        )
    async def _execute_outbound_command(self, cmd: Mapping[str, Any]) -> None:
        if self._stopped:
            return
        eid = str(cmd.get("entity_id") or "").strip()
        did = str(cmd.get("did") or "").strip()
        domain = str(cmd.get("domain") or (eid.split(".", 1)[0] if "." in eid else "")).strip().lower()
        service = str(cmd.get("service") or "").strip()
        params = dict(cmd.get("params") or {}) if isinstance(cmd.get("params"), Mapping) else {}
        if not eid or not domain or not service:
            return
        tracked = self._tracked_eids
        if tracked is not None and eid not in tracked:
            return
        cmd_id = int(cmd.get("id") or 0)
        gen = int(cmd.get("generation") or 0)
        sb = self._switchboard
        if sb is not None and (cmd_id > 0 or gen > 0):
            valid_fn = getattr(sb, "is_command_valid", None)
            if callable(valid_fn) and not valid_fn(eid, did, gen):
                return

        origin = str(cmd.get("origin") or "").strip().lower()
        if origin == "gemini":
            allowlist = self._gemini_exposed_allowlist()
            if allowlist is not None and eid not in allowlist:
                _LOG.debug("Blocked Gemini outbound command for unexposed entity %s", eid)
                return

        status, readback_key, resolved_did = await self._try_hub_fast_path(
            did,
            eid,
            service,
            params,
            generation=gen,
            command_id=cmd_id,
            pre_resolved=cmd.get("fast_action"),
        )
        if resolved_did and not did:
            did = resolved_did
        if status == "ok":
            if readback_key is not None and did:
                sched = getattr(self.rt, "schedule_vrf_write_confirm", None)
                if callable(sched):
                    from unihome.core.types import PropKey

                    hub = getattr(self.rt, "hub", None)
                    uw = getattr(hub, "_unconfirmed_writes", None)
                    pk = PropKey(did, readback_key[0], readback_key[1])
                    if isinstance(uw, Mapping) and pk in uw:
                        sched(did, {readback_key: uw[pk][1]})
                    elif hub is not None and callable(getattr(hub, "cached", None)):
                        pv = hub.cached(pk)
                        if pv is not None:
                            sched(did, {readback_key: pv.value})
            return
        if status == "stale":
            return
        if status in ("timeout", "failed"):
            if sb is not None and cmd_id > 0:
                report_fn = getattr(sb, "report_command_outcome", None)
                if callable(report_fn):
                    with suppress(Exception):
                        report_fn(cmd_id, status, status)
            self._last_pushed.pop(eid, None)
            if status == "timeout" and readback_key is not None and did:
                hub = getattr(self.rt, "hub", None)
                if hub is not None and callable(getattr(hub, "get_props", None)):
                    self._spawn_bg(self._readback_prop_bg(hub, did, readback_key))
            return
        if eid in self._bridge_only_desc_map or bool(cmd.get("bridge_only")):
            return
        if sb is not None and (cmd_id > 0 or gen > 0):
            valid_fn = getattr(sb, "is_command_valid", None)
            if callable(valid_fn) and not valid_fn(eid, did, gen):
                return

        ctx_id = str(cmd.get("ha_context_id") or "")
        if not ctx_id:
            eng = self._state_engine
            if eng is not None:
                ctx_id = eng.generate_self_context(_SELF_CTX_TTL_MS)
            else:
                ctx_id = f"sc_{uuid.uuid4().hex[:20]}"
                self._self_ctx[ctx_id] = time.monotonic() + 2.5

        svc_data = {"entity_id": eid, **params}
        svcs = getattr(self.hass, "services", None)
        if svcs is not None and hasattr(svcs, "async_call"):
            try:
                await svcs.async_call(
                    domain,
                    service,
                    svc_data,
                    blocking=False,
                    context=Context(id=ctx_id),
                )
            except TimeoutError:
                if sb is not None and cmd_id > 0 and callable(getattr(sb, "report_command_outcome", None)):
                    with suppress(Exception):
                        sb.report_command_outcome(cmd_id, "timeout", "ha_service_timeout")
                self._last_pushed.pop(eid, None)
            except Exception:
                if sb is not None and cmd_id > 0 and callable(getattr(sb, "report_command_outcome", None)):
                    with suppress(Exception):
                        sb.report_command_outcome(cmd_id, "failed", "ha_service_error")
                self._last_pushed.pop(eid, None)
    def dispatch_command(
        self,
        entity_id: str,
        service: str,
        params: Mapping[str, Any] | None = None,
        *,
        origin: str = "ha",
    ) -> dict[str, Any]:
        if self._stopped:
            return {"dispatched": False, "error": "smartcore_stopped", "entity_id": entity_id}
        if str(origin or "").strip().lower() == "gemini":
            allowlist = self._gemini_exposed_allowlist()
            if allowlist is not None and entity_id not in allowlist:
                return {
                    "dispatched": False,
                    "blocked": True,
                    "error": "entity_not_exposed",
                    "entity_id": entity_id,
                }
        self._ensure_listeners()
        payload = {
            "id": 0,
            "entity_id": entity_id,
            "did": "",
            "domain": entity_id.split(".", 1)[0] if "." in entity_id else "",
            "service": service,
            "params": dict(params or {}),
            "origin": origin,
            "context_id": f"sc_{uuid.uuid4().hex[:12]}",
            "fast_path": False,
            "ts_ms": int(time.time() * 1000),
        }
        res_raw = self.switchboard.dispatch_command_json(_json_dumps(payload, allow_nan=False, ensure_ascii=False))
        return dict(_json_loads(res_raw))
    async def async_stop(self) -> None:
        if self._stopped and self._switchboard is None and not self._started:
            return
        self._stopped = True
        self._started = False
        if self._ha_started_unsub is not None:
            with suppress(Exception):
                self._ha_started_unsub()
            self._ha_started_unsub = None
        if self._ha_unsub is not None:
            with suppress(Exception):
                self._ha_unsub()
            self._ha_unsub = None
        if self._er_unsub is not None:
            with suppress(Exception):
                self._er_unsub()
            self._er_unsub = None
        for u in self._bus_unsubs:
            with suppress(Exception):
                u()
        self._bus_unsubs.clear()
        wfd, self._wakeup_fd = self._wakeup_fd, None
        if wfd is not None:
            rem_reader = getattr(getattr(self.hass, "loop", None), "remove_reader", None)
            if callable(rem_reader):
                with suppress(Exception):
                    rem_reader(wfd)
        task, self._drain_task = self._drain_task, None
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await task
        bg_tasks = list(self._bg_tasks)
        self._bg_tasks.clear()
        for bg in bg_tasks:
            if not bg.done():
                bg.cancel()
        for bg in bg_tasks:
            with suppress(asyncio.CancelledError, Exception):
                await bg
        if self._hap is not None:
            with suppress(Exception):
                await self._hap.async_stop()
        if self._matter is not None:
            with suppress(Exception):
                await self._matter.async_stop()
        if self._gemini is not None:
            with suppress(Exception):
                await self._gemini.async_stop()
        mdns, self._mdns = self._mdns, None
        if mdns is not None:
            with suppress(Exception):
                await run_blocking(self.hass, mdns.stop)
        if self._state_engine is not None:
            with suppress(Exception):
                self._state_engine.reset()
        self._state_engine = None
        sb, self._switchboard = self._switchboard, None
        self._native = None
        self._entity_meta.clear()
        self._did_to_eids.clear()
        self._last_pushed.clear()
        self._tracked_eids = None
        if sb is not None:
            should_shutdown = True
            with suppress(Exception):
                from unihome.net.io_hub import async_release_switchboard

                should_shutdown = await async_release_switchboard(sb)
            if should_shutdown:
                with suppress(Exception):
                    await run_blocking(self.hass, sb.shutdown)
    @staticmethod
    def _module_status(mod: Any, *, include_qr: bool) -> dict[str, Any]:
        if mod is None:
            return {"enabled": False, "running": False}
        fn = mod.status
        if include_qr:
            return dict(fn())
        if accepts_kw(fn, "include_qr"):
            return dict(fn(include_qr=False))
        res = dict(fn())
        for key in ("setup_uri", "setup_qr_svg", "qr_code", "qr_svg"):
            res.pop(key, None)
        return res
    def status(self, *, include_qr: bool = True) -> dict[str, Any]:
        sb_metrics = (
            dict(self._switchboard.metrics())
            if self._switchboard is not None
            else {
                "total_devices": 0,
                "fast_path_devices": 0,
                "total_commands": 0,
                "fast_path_commands": 0,
                "ha_fallback_commands": 0,
                "echo_suppressed": 0,
                "runtime_running": False,
            }
        )
        if self._state_engine is not None:
            with suppress(Exception):
                sb_metrics["state_engine"] = dict(self._state_engine.stats())
        return {
            "runtime_running": self.is_runtime_running(),
            "switchboard": sb_metrics,
            "hap": self._module_status(self._hap, include_qr=include_qr),
            "matter": self._module_status(self._matter, include_qr=include_qr),
            "gemini": (
                self._gemini.status()
                if self._gemini is not None
                else {"enabled": False, "running": False}
            ),
        }
