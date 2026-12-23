# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'root' == '__init__' else _il.import_module('.root', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _RootManagerSplitMixin1:
    __slots__ = ()

    def classify(self, device: DeviceInfo) -> str:
        model = (device.model or "").lower()
        for token, klass in _MODEL_CLASSES.items():
            if token in model:
                return klass
        return "unknown"
    @staticmethod
    def known_class(klass: str | None) -> bool:
        return bool(klass) and klass in set(_MODEL_CLASSES.values())
    def plan(
        self,
        device: DeviceInfo,
        *,
        reveal_token: bool = False,
        model_class: str | None = None,
        pubkey: str | None = None,
        ensure_daemons: bool = False,
    ) -> RootPlan:
        """Build the plan. The token is shown as ``<token>`` unless
        ``reveal_token`` is set; only :meth:`enable` uses the real token,
        so plans shown in the panel or logs never carry it.

        ``model_class`` forces a known class when the model string is not
        recognised. Raises ``ValueError`` for a malformed ip, token or key.
        """
        klass = self.classify(device)
        if klass == "unknown" and self.known_class(model_class):
            klass = model_class  # type: ignore[assignment]
        blockers: list[str] = []
        if device.ip:
            ip = validate_ip(device.ip)
        else:
            ip = "<device-ip>"
            blockers.append("device ip unknown")
        if device.token is None:
            token = "<token-required>"
            blockers.append("device token required for the miio step; none set")
        else:
            validate_token(device.token)
            token = device.token if reveal_token else TOKEN_PLACEHOLDER
        if pubkey is not None:
            pubkey = validate_pubkey(pubkey)
        if klass in _MULTIMODE_PLANS:
            plan = self._plan_multimode(klass, ip, token, pubkey)
        else:
            builder = getattr(self, f"_plan_{klass}", self._plan_unknown)
            plan = builder(ip, token, pubkey)
        if ensure_daemons and klass in ("multimode_gw1", "multimode_gw2", "aqara_hub"):
            dsteps = self.daemon_startup_steps(klass)
            if plan.steps:
                plan.steps = [*plan.steps[:-1], *dsteps, plan.steps[-1]]
            else:
                plan.steps = dsteps
        if plan.method != "manual":
            needs_host = any(s.where == "host" and not s.manual for s in plan.steps)
            if not needs_host:
                blockers = [b for b in blockers if "token" not in b]
            plan.blockers = blockers
            plan.warnings.extend(b for b in blockers if b not in plan.warnings)
        return plan
    @staticmethod
    def mqtt_startup_step() -> RootStep:
        """Guarded startup step for the gateway's internal mosquitto broker."""
        return RootStep(
            "Ensure internal mosquitto broker is running without duplicating it",
            command=guard_daemon_launch("mosquitto", MOSQUITTO_LAUNCH_CMD),
        )
    @staticmethod
    def openmiio_startup_step() -> RootStep:
        """Guarded startup step for ``/data/openmiio_agent`` (patches loopback mosquitto & bridges BLE/Z3)."""
        return RootStep(
            "Ensure openmiio_agent bridge is running without duplicating it",
            command=guard_daemon_launch("openmiio_agent", OPENMIIO_LAUNCH_CMD),
        )
    @classmethod
    def daemon_startup_steps(cls, model_class: str) -> list[RootStep]:
        """Guarded startup steps for mosquitto and Z3GatewayHost (prevents duplicate EZSP reset loops)."""
        steps = [cls.mqtt_startup_step()]
        if model_class in ("multimode_gw1", "multimode_gw2", "aqara_hub"):
            steps.append(
                RootStep(
                    "Ensure Z3GatewayHost is running without duplicate EZSP serial contention",
                    command=guard_daemon_launch(
                        "Z3GatewayHost",
                        Z3GATEWAY_LAUNCH_CMD,
                        extra_names=("Z3GatewayHost_MQTT",),
                    ),
                )
            )
        return steps
    async def recover_mqtt_service(
        self,
        device: DeviceInfo,
        *,
        port: int = 1883,
        model_class: str | None = None,
        runner: ShellRunner | None = None,
        runner_factory: Callable[[str, str], ShellRunner] | None = None,
        host_runner: HostRunner | None = None,
        tcp_probe: Callable[[str, int, float], Awaitable[bool]] | None = None,
        settle_s: float = 1.0,
    ) -> MqttRecoveryResult:
        """Safely check a rooted gateway's MQTT broker and start ``mosquitto`` only if stopped."""
        from unihome.net.engine import tcp_probe as _engine_tcp_probe
        from unihome.transports._common import is_valid_port

        from .shell import SshShell, TelnetShell

        ip = validate_ip(device.ip or "")
        if not is_valid_port(port):
            raise ValueError(f"bad port: {port!r}")
        klass = self.classify(device)
        if klass == "unknown" and self.known_class(model_class):
            klass = model_class  # type: ignore[assignment]
        if klass == "unknown":
            return MqttRecoveryResult(
                status="unsupported_model",
                ok=False,
                reason=f"unsupported gateway model: {device.model or 'unknown'}",
                hint="请确认网关型号或先通过 Root 网关向导完成识别。",
            )
        method = "ssh" if klass in ("multimode_gw2", "router_rd08") else "telnet"
        if runner is not None:
            sh = runner
        elif runner_factory is not None:
            sh = runner_factory(method, ip)
        elif method == "ssh":
            sh = SshShell(ip)
        else:
            sh = TelnetShell(ip)

        async def _probe_tcp(host: str, p: int, timeout: float = 1.5) -> bool:
            if tcp_probe is not None:
                return bool(await tcp_probe(host, p, timeout))
            return (await _engine_tcp_probe(host, p, timeout=timeout)) is not None

        has_valid_token = isinstance(device.token, str) and bool(_TOKEN_RE.fullmatch(device.token))
        reopened_shell = False
        connected = False
        try:
            try:
                await sh.connect()
                connected = True
            except PermissionError as exc:
                return MqttRecoveryResult(
                    status="permission_denied",
                    ok=False,
                    method=method,
                    reason=_redact_secret_text(str(exc) or f"{method} authentication failed", device.token),
                    hint=(
                        f"网关 {ip} 的 {method.upper()} 认证失败，请检查管理权限/凭据，"
                        "或重新通过 Root 网关向导配置后再试。"
                    ),
                )
            except (OSError, TimeoutError, ConnectionError) as exc:
                if klass == "multimode_gw2" and runner is None and runner_factory is None:
                    # Multimode Gateway 2 (mcn001/mgl001) rooted via XiaomiGateway3 uses Telnet :23.
                    alt_sh = TelnetShell(ip)
                    try:
                        await alt_sh.connect()
                        sh = alt_sh
                        method = "telnet"
                        connected = True
                    except PermissionError as alt_perm:
                        return MqttRecoveryResult(
                            status="permission_denied",
                            ok=False,
                            method="telnet",
                            reason=_redact_secret_text(str(alt_perm) or "telnet authentication failed", device.token),
                            hint=(
                                f"网关 {ip} 的 TELNET 认证失败，请检查管理权限/凭据，"
                                "或重新通过 Root 网关向导配置后再试。"
                            ),
                        )
                    except (OSError, TimeoutError, ConnectionError):
                        pass
                if not connected and klass == "router_rd08":
                    return MqttRecoveryResult(
                        status="shell_unreachable",
                        ok=False,
                        method=method,
                        reason=f"{method} connect failed: {type(exc).__name__}",
                        hint=f"无法通过 SSH 连接 {ip}，请确认路由器 SSH 已开启且网络可达。",
                    )
                if not connected:
                    if not has_valid_token:
                        return MqttRecoveryResult(
                            status="permission_denied",
                            ok=False,
                            method=method,
                            reason=f"{method} closed and gateway token unavailable",
                            hint=(
                                f"网关 {ip} 的 {method.upper()} 端口未开启且缺少 32 位 token。"
                                "请先登录米家账号同步 token，或手动开启网关管理端口后重试。"
                            ),
                        )
                    hr = host_runner or LocalExecRunner()
                    tok = str(device.token)
                    extra = device.extra if isinstance(device.extra, dict) else {}
                    miot_key = str(
                        extra.get("miot_key") or extra.get("key") or extra.get("bindkey") or ""
                    ).strip()
                    dev_did = str(device.did or extra.get("did") or "").strip()
                    dev_mac = str(device.mac or extra.get("mac") or "").strip()
                    ip_info_params = json.dumps({"ssid": '""', "pswd": f"1; {MGL03_TELNET_CMD}"})
                    # Probe list of (argv, force_telnet_probe_even_on_miio_err)
                    reopen_steps: list[tuple[tuple[str, ...], bool]] = []
                    if klass == "multimode_gw1":
                        argv_en, _ = _miio_raw(ip, tok, "enable_telnet_service", "")
                        argv_ip, _ = _miio_raw(ip, tok, "set_ip_info", ip_info_params)
                        reopen_steps.extend(((argv_en, False), (argv_ip, True)))
                        if len(miot_key) == 16 and dev_did.isdigit() and dev_mac:
                            for mac_cand in dict.fromkeys((dev_mac.upper(), dev_mac.lower())):
                                pw = miio_system_command_password(dev_did, mac_cand, miot_key)
                                sys_p = json.dumps({"password": pw, "command": MGL03_TELNET_CMD})
                                argv_sc, _ = _miio_raw(ip, tok, "system_command", sys_p)
                                reopen_steps.append((argv_sc, True))
                    elif klass == "multimode_gw2":
                        argv_ip, _ = _miio_raw(ip, tok, "set_ip_info", ip_info_params)
                        argv_put, _ = _miio_raw(ip, tok, "set_ip_info", f'["PUT={_MULTIMODE_PLANS[klass][1]}"]')
                        reopen_steps.extend(((argv_ip, True), (argv_put, False)))
                        if len(miot_key) == 16 and dev_did.isdigit() and dev_mac:
                            for mac_cand in dict.fromkeys((dev_mac.upper(), dev_mac.lower())):
                                pw = miio_system_command_password(dev_did, mac_cand, miot_key)
                                sys_p = json.dumps({"password": pw, "command": MGL03_TELNET_CMD})
                                argv_sc, _ = _miio_raw(ip, tok, "system_command", sys_p)
                                reopen_steps.append((argv_sc, True))
                    else:
                        argv_en, _ = _miio_raw(ip, tok, "enable_telnet_service", "")
                        argv_ip, _ = _miio_raw(ip, tok, "set_ip_info", ip_info_params)
                        reopen_steps.extend(((argv_en, False), (argv_ip, True)))
                    last_err = type(exc).__name__
                    for argv, probe_on_err in reopen_steps:
                        unlock_res = await hr.run_argv(argv, timeout=6.0)
                        if not unlock_res.ok:
                            last_err = _redact_secret_text(unlock_res.stderr or last_err, tok)
                            if not probe_on_err:
                                continue
                        if settle_s > 0:
                            await asyncio.sleep(settle_s)
                        cand_shells: list[tuple[str, ShellRunner]] = [(method, sh)]
                        if (
                            klass == "multimode_gw2"
                            and method == "ssh"
                            and runner is None
                            and runner_factory is None
                        ):
                            cand_shells.insert(0, ("telnet", TelnetShell(ip)))
                        for cand_m, cand_sh in cand_shells:
                            try:
                                await cand_sh.connect()
                                sh = cand_sh
                                method = cand_m
                                connected = True
                                reopened_shell = True
                                break
                            except PermissionError as auth_exc:
                                return MqttRecoveryResult(
                                    status="permission_denied",
                                    ok=False,
                                    method=cand_m,
                                    reason=_redact_secret_text(
                                        str(auth_exc) or f"{cand_m} authentication failed", tok
                                    ),
                                    hint=(
                                        f"已尝试重新开启 {ip} 的 {cand_m.upper()} 但认证被拒绝，"
                                        "请检查凭据或重新运行 Root 向导。"
                                    ),
                                )
                            except (OSError, TimeoutError, ConnectionError) as retry_exc:
                                retry_err_name = type(retry_exc).__name__
                                if probe_on_err and settle_s > 0:
                                    await asyncio.sleep(settle_s)
                                    try:
                                        await cand_sh.connect()
                                        sh = cand_sh
                                        method = cand_m
                                        connected = True
                                        reopened_shell = True
                                        break
                                    except PermissionError as auth_exc2:
                                        return MqttRecoveryResult(
                                            status="permission_denied",
                                            ok=False,
                                            method=cand_m,
                                            reason=_redact_secret_text(
                                                str(auth_exc2) or f"{cand_m} authentication failed", tok
                                            ),
                                            hint=(
                                                f"已尝试重新开启 {ip} 的 {cand_m.upper()} 但认证被拒绝，"
                                                "请检查凭据或重新运行 Root 向导。"
                                            ),
                                        )
                                    except (OSError, TimeoutError, ConnectionError) as retry_exc2:
                                        retry_err_name = type(retry_exc2).__name__
                                if unlock_res.ok:
                                    last_err = retry_err_name
                        if connected:
                            break
                    if not connected:
                        hint = (
                            f"无法开启或连接 {ip} 的 {method.upper()} 管理通道。"
                            "较新固件（如 mgl03 >= 1.5.4）可能拦截了本地 miIO 解锁，请手动开启管理通道或检查网关状态。"
                        )
                        return MqttRecoveryResult(
                            status="shell_unreachable",
                            ok=False,
                            method=method,
                            reason=f"{method} unreachable after unlock attempt: {last_err}",
                            hint=hint,
                        )

            probe_cmd = _mqtt_probe_command(port)
            probe_res = await sh.run(probe_cmd)
            pub, lo_only, running, listeners = _classify_mqtt_probe(probe_res.stdout, port=port)
            has_openmiio_bin, openmiio_running = _parse_openmiio_probe(probe_res.stdout)
            need_openmiio = has_openmiio_bin and not openmiio_running
            if pub and not need_openmiio:
                if await _probe_tcp(ip, port, 1.5):
                    return MqttRecoveryResult(
                        status="already_listening",
                        ok=True,
                        method=method,
                        reopened_shell=reopened_shell,
                        started_daemon=False,
                        listeners=listeners,
                        reason=f"mosquitto already listening on :{port}",
                    )
                return MqttRecoveryResult(
                    status="service_running_port_unreachable",
                    ok=False,
                    method=method,
                    reopened_shell=reopened_shell,
                    started_daemon=False,
                    listeners=listeners,
                    reason=f"mosquitto is listening on {','.join(listeners)} but {ip}:{port} is unreachable",
                    hint="网关端 MQTT 服务已在监听，但本机无法访问该端口；请检查防火墙、VLAN 或网关 IP。",
                )
            if running and not need_openmiio:
                if not lo_only and not listeners and await _probe_tcp(ip, port, 1.5):
                    return MqttRecoveryResult(
                        status="already_listening",
                        ok=True,
                        method=method,
                        reopened_shell=reopened_shell,
                        started_daemon=False,
                        listeners=listeners,
                        reason=f"mosquitto already reachable on :{port}",
                    )
                detail = (
                    f"mosquitto is running on loopback only ({','.join(listeners)})"
                    if lo_only
                    else f"mosquitto process is running without listening on :{port}"
                )
                return MqttRecoveryResult(
                    status="service_running_port_unreachable",
                    ok=False,
                    method=method,
                    reopened_shell=reopened_shell,
                    started_daemon=False,
                    listeners=listeners,
                    reason=detail,
                    hint=(
                        "网关 mosquitto 进程已在运行但未对局域网开放 1883（为避免重复启动未强杀）。"
                        "请在网关上检查 mosquitto 配置或手动恢复公开监听。"
                    ),
                )

            daemon_label = "openmiio_agent" if need_openmiio else "mosquitto"
            start_cmd = (
                self.openmiio_startup_step().command
                if need_openmiio
                else self.mqtt_startup_step().command
            )
            start_res = await sh.run(start_cmd)
            if not start_res.ok:
                err_txt = _redact_secret_text(start_res.stderr or start_res.stdout, device.token)
                return MqttRecoveryResult(
                    status="start_failed",
                    ok=False,
                    method=method,
                    reopened_shell=reopened_shell,
                    started_daemon=False,
                    listeners=listeners,
                    reason=f"{daemon_label} start failed (exit {start_res.exit_code}): {err_txt}",
                    hint=(
                        f"请登录网关确认 {daemon_label} 可执行文件正常，"
                        "或手动恢复 MQTT 服务后检查端口 1883。"
                    ),
                )
            if settle_s > 0:
                await asyncio.sleep(max(settle_s, 1.5) if need_openmiio else settle_s)
            after_res = await sh.run(probe_cmd)
            pub2, lo_only2, running2, listeners2 = _classify_mqtt_probe(after_res.stdout, port=port)
            if pub2 or await _probe_tcp(ip, port, 1.5):
                return MqttRecoveryResult(
                    status="recovered",
                    ok=True,
                    method=method,
                    reopened_shell=reopened_shell,
                    started_daemon=True,
                    listeners=listeners2,
                    reason=f"started {daemon_label} and verified :{port} reachable",
                )
            if lo_only2:
                return MqttRecoveryResult(
                    status="service_running_port_unreachable",
                    ok=False,
                    method=method,
                    reopened_shell=reopened_shell,
                    started_daemon=True,
                    listeners=listeners2,
                    reason=f"mosquitto started on loopback only ({','.join(listeners2)})",
                    hint="mosquitto 已启动但仅监听回环地址，请检查网关 mosquitto 配置或手动开启局域网监听。",
                )
            return MqttRecoveryResult(
                status="start_failed",
                ok=False,
                method=method,
                reopened_shell=reopened_shell,
                started_daemon=True,
                listeners=listeners2,
                reason=(
                    f"mosquitto started (running={running2}) but port :{port} is still unreachable"
                ),
                hint="已尝试启动 mosquitto，但端口 1883 仍不可达；请登录网关查看 mosquitto 日志与监听配置。",
            )
        finally:
            if connected:
                await sh.close()
    def attach_plan(self, device: DeviceInfo, *, model_class: str | None = None) -> RootPlan:
        """Build a guarded startup/attach plan for an already-rooted gateway."""
        klass = self.classify(device)
        if klass == "unknown" and self.known_class(model_class):
            klass = model_class  # type: ignore[assignment]
        method = "ssh" if klass in ("multimode_gw2", "router_rd08") else "telnet"
        steps = [
            *self.daemon_startup_steps(klass),
            RootStep("Verify the internal mosquitto is listening on 1883", command="netstat -ltn | grep ':1883'"),
        ]
        return RootPlan(model_class=klass, method=method, steps=steps)
    async def enable(
        self,
        device: DeviceInfo,
        *,
        dry_run: bool = True,
        confirm: str | None = None,
        runner: ShellRunner | None = None,
        host_runner: HostRunner | None = None,
        model_class: str | None = None,
        pubkey: str | None = None,
    ) -> RootResult:
        """Return the plan (dry run) or execute it (real run).

        A real run needs ``dry_run=False`` AND ``confirm == "I-UNDERSTAND"`` AND a
        ``runner``. Any missing condition yields a dry-run result; nothing runs.
        Host steps (the miIO call that opens telnet/ssh) run first with
        ``host_runner`` (exec, no shell; pass :class:`LocalExecRunner` for the
        real one). A plan with host steps and no ``host_runner`` is refused, so
        nothing on this host is executed implicitly. The device ``runner`` is
        connected only after the host steps.
        """
        plan = self.plan(device, model_class=model_class, pubkey=pubkey)  # redacted copy
        if dry_run or confirm != CONFIRM_TOKEN or runner is None:
            reason = "dry_run" if dry_run else (
                "missing confirm token" if confirm != CONFIRM_TOKEN else "no runner"
            )
            return RootResult(plan=plan, executed=False, message=f"not executed: {reason}")
        if not plan.auto_runnable:
            return RootResult(
                plan=plan, executed=False,
                message="plan has no auto-runnable steps; follow it manually",
            )
        if plan.blockers:
            return RootResult(
                plan=plan, executed=False,
                message="not executed: " + "; ".join(plan.blockers),
            )

        results: list[ShellResult] = []
        real = self.plan(device, reveal_token=True, model_class=model_class, pubkey=pubkey)
        hosts = [s for s in real.steps if s.where == "host" and not s.manual and s.argv]
        devs = [s for s in real.steps if s.where == "device" and not s.manual and s.command]
        if hosts and host_runner is None:
            return RootResult(
                plan=plan, executed=False,
                message="not executed: plan has host steps and no host_runner",
            )
        _LOG.warning("executing root plan for %s (%s)", device.did, plan.model_class)
        for step in hosts:
            res = await host_runner.run_argv(step.argv)  # type: ignore[union-attr]
            results.append(res)
            if not res.ok:
                return RootResult(
                    plan=plan, executed=True, results=results,
                    message=f"step failed: {step.description} (exit {res.exit_code})",
                )
        if not devs:
            return RootResult(plan=plan, executed=True, results=results, message="ok")
        await runner.connect()
        try:
            for step in devs:
                res = await runner.run(step.command)
                results.append(res)
                if not res.ok:
                    return RootResult(
                        plan=plan, executed=True, results=results,
                        message=f"step failed: {step.description} (exit {res.exit_code})",
                    )
        finally:
            await runner.close()
        return RootResult(plan=plan, executed=True, results=results, message="ok")
    # -- per-class plans ---------------------------------------------------
    @staticmethod
    def _plan_multimode(model_class: str, ip: str, token: str, pubkey: str | None) -> RootPlan:
        """Both Multimode gateways: open a shell over miIO, add our key, check mosquitto."""
        method, shell_cmd, open_desc, key_dir, verify_desc, warning = _MULTIMODE_PLANS[model_class]
        argv, shown = _miio_raw(ip, token, "set_ip_info", f'["PUT={shell_cmd}"]')
        return RootPlan(
            model_class=model_class,
            method=method,
            steps=[
                RootStep(open_desc, command=shown, where="host", argv=argv),
                _key_step(key_dir, pubkey),
                RootStep(verify_desc, command="netstat -ltn | grep ':1883'"),
            ],
            warnings=[warning],
        )
    def _plan_aqara_hub(self, ip: str, token: str, pubkey: str | None) -> RootPlan:
        argv, shown = _miio_raw(ip, token, "enable_telnet_service", "")
        return RootPlan(
            model_class="aqara_hub",
            method="telnet",
            steps=[
                RootStep(
                    "Enable telnet via the local developer command (runs on this host)",
                    command=shown, where="host", argv=argv,
                ),
                RootStep(
                    "Confirm the zigbee daemon's MQTT is reachable on 1883",
                    command="netstat -ltn | grep ':1883'",
                ),
            ],
            warnings=["some Aqara hubs disable telnet after a cloud firmware push"],
        )
    def _plan_router_rd08(self, ip: str, token: str, pubkey: str | None) -> RootPlan:
        return RootPlan(
            model_class="router_rd08",
            method="ssh",
            reaches_hub=True,
            steps=[
                RootStep(
                    "Enable SSH in the router admin UI (one-time, user action)",
                    manual=True,
                ),
                RootStep(
                    "Confirm the embedded hub process is running (homed/miio_client)",
                    command="ps | grep -E 'homed|miio_client' | grep -v grep",
                ),
                RootStep(
                    "Confirm the hub's local MQTT broker on 1883",
                    command="netstat -ltn | grep ':1883'",
                ),
                RootStep(
                    "Locate the hub's device database for discovery",
                    command="ls -1 /data/homed/*.db 2>/dev/null || ls -1 /tmp/miio/*.json",
                ),
            ],
            warnings=[
                "a router central hub also serves the production mesh; do not "
                "restart its hub process while devices are live",
            ],
        )
    def _plan_unknown(self, ip: str, token: str, pubkey: str | None) -> RootPlan:
        return RootPlan(
            model_class="unknown",
            method="manual",
            steps=[
                RootStep("Model not recognised; identify the gateway class first", manual=True),
            ],
            warnings=["no rooting plan for this model; add it to _MODEL_CLASSES"],
        )
