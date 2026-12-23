# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'transport' == '__init__' else _il.import_module('.transport', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _CentralMipsTransportSplitMixin1:
    __slots__ = ()

    @property
    def state(self) -> str:
        return self._state

    @state.setter
    def state(self, value: str) -> None:
        self._state = value
        self.health.state = value
    # ------------------------------------------------------------------ lifecycle
    @property
    def supports_push(self) -> bool:
        return True
    @property
    def connected(self) -> bool:
        # True only while connected with session setup (subscriptions + device list) complete.
        return self.state == "connected" and self._mqtt is not None and self._mqtt.connected
    def pop_op_rtt_ms(self, did: str) -> float | None:
        """Return and clear the latest per-RPC wire RTT (ms) measured for ``did``."""
        return self._last_op_rtt_ms.pop(did, None)
    def _update_topic_cache(self) -> None:
        cid = self.client_id
        self._topic_cid = cid
        self._reply_topic = P.reply_topic(cid)
        self._devlist_topics = (
            P.devlist_change_topic(cid),
            P.devlist_change_topic(cid, local_bus=True),
        )
    def _on_connect_success(self) -> None:
        if self._consec_fails >= 3:
            _LOG.info("central_mips recovered after %d consecutive failures", self._consec_fails)
        self._consec_fails = 0
        self._no_hub_backoff.reset()
    def _on_connect_failure(self, context: str, exc: Exception) -> None:
        self._consec_fails += 1
        n = self._consec_fails
        if n <= 3 or n % 10 == 0:
            _LOG.warning("central_mips %s (%d): %s", context, n, exc)
        else:
            _LOG.debug("central_mips %s (%d): %s", context, n, exc)
    def _do_connect(self, err_ctx: str) -> Any:
        async def _run() -> bool:
            try:
                await self._connect_once()
                self._connected_at = time.monotonic()
                self._on_connect_success()
                return True
            except Exception as exc:
                self._on_connect_failure(err_ctx, exc)
                return False

        return _run()
    async def start(self) -> None:
        """Make one connection attempt, then keep the link up in the background."""
        self._stopping = False
        if self._unsub_prop is None:
            self._unsub_prop = self.bus.subscribe(B.PROP, self._on_bus_prop)
        if not self.config.enabled:
            self.state = "disabled"
            return
        await self._do_connect("first connect failed")
        if not self._stopping and (self._supervisor is None or self._supervisor.done()):
            self._supervisor = asyncio.create_task(self._supervise(), name="central-mips-supervisor")
    async def stop(self) -> None:
        await finish_cleanup(self._stop())
    async def _stop(self) -> None:
        self._stopping = True
        if self._unsub_prop is not None:
            self._unsub_prop()
            self._unsub_prop = None
        bg = list(self._bg_tasks)
        self._bg_tasks.clear()
        await cancel_tasks((self._supervisor, self._refresh_task, self._drop_task, *bg), exclude_current=False)
        self._supervisor = self._refresh_task = self._drop_task = None
        self._changed.clear()           # drop pending devlist re-reads so stop leaves no residue
        await self._drop("stopped", publish=True)
    async def _supervise(self) -> None:
        backoff = Backoff(self._rmin, self._rmax, jitter="spread")
        stable_s = stable_after(self._rmax)
        while not self._stopping:
            if self.connected:
                upgrade = await self._wait_lost_or_cert()
                if upgrade:
                    label = "SSH fast-link ready" if upgrade == "ssh" else "certificate renewed"
                    await self._drop(label, publish=False)
                    self.state = "idle"
                    if not await self._do_connect(f"reconnect ({label}) failed"):
                        backoff.failed()
                    continue
                session_s = max(0.0, time.monotonic() - self._connected_at) if self._connected_at else 0.0
                if session_s >= stable_s:
                    backoff.reset()
                elif session_s > 0.0:
                    backoff.failed()
                continue
            wait_cert = True
            if self.state == "no_hub":
                wait = self._no_hub_backoff.next()
            elif self.state in ("waiting_certs", "cert_rejected"):
                wait = {"cert_rejected": self._rmax}.get(self.state)
            elif self.idle_hub:
                wait = 300.0
            elif self._devlist_timeouts >= 2:
                wait = capped_doubling(self._rmax, 600.0, self._devlist_timeouts - 1)
            else:
                wait = extended_delay(backoff, self._consec_fails)
                wait_cert = False
            waiter = getattr(self.cert_provider, "wait_changed", None) if wait_cert else None
            if waiter is not None:
                if await waiter(wait, since=self._cert_gen):
                    self._no_hub_backoff.reset()
            elif wait_cert:
                delay = wait if wait is not None else self._rmax
                try:
                    await asyncio.wait_for(self._cert_poke.wait(), timeout=delay)
                    self._cert_poke.clear()
                    self._no_hub_backoff.reset()
                except TimeoutError:
                    pass
            else:
                await asyncio.sleep(wait if wait is not None else self._rmax)
            if not await self._do_connect("reconnect failed"):
                backoff.failed()
    async def _probe_ssh_upgrade(self) -> bool:
        """Check whether a configured SSH fast-link has become reachable while connected on mTLS."""
        if not self._ssh_enabled() or self._ssh_bridge is not None:
            return False
        ssh_cfg = CentralSshConfig.from_dict(self.config.ssh) if self.config.ssh else None
        if ssh_cfg is None or not ssh_cfg.host:
            return False
        if self._ssh_bridge_factory is not None:
            bridge = self._ssh_bridge_factory(ssh_cfg)
            try:
                await bridge.start()
                return True
            except (CentralSshError, TimeoutError, ValueError, OSError):
                return False
            finally:
                with contextlib.suppress(Exception):
                    await bridge.stop()
        try:
            cfg = ssh_cfg.validated()
            if cfg.mode == "lan_direct" and cfg.plaintext and cfg.lan_port > 0:
                if await tcp_probe(cfg.host, cfg.lan_port, timeout=min(0.6, cfg.connect_timeout)) is not None:
                    self._upgraded_ssh_probe = CentralSshProbe(
                        reachable=True,
                        host=cfg.host,
                        local_mips_port=cfg.lan_port,
                        plaintext_available=True,
                        central_running=True,
                        lan_direct_open=True,
                        recommended_mode="lan_direct",
                    )
                    return True
            if await tcp_probe(cfg.host, cfg.port, timeout=min(1.5, cfg.connect_timeout)) is None:
                return False
            probe = await probe_central_ssh(cfg)
            if probe.reachable and probe.recommended_mode:
                self._upgraded_ssh_probe = probe
                return True
            return False
        except (CentralSshError, TimeoutError, ValueError, OSError):
            return False
    async def _wait_lost_or_cert(self) -> str | bool:
        """Wait while connected. Returns truthy reason when cert changed or SSH fast-link is ready."""
        last_ssh_probe = time.monotonic()
        ssh_interval = self.config.ssh_upgrade_interval
        max_ssh_interval = max(600.0, ssh_interval) if ssh_interval > 0 else 600.0
        while not self._lost.is_set() and not self._stopping:
            lost = asyncio.ensure_future(self._lost.wait())
            poke = asyncio.ensure_future(self._cert_poke.wait())
            waiters = {lost, poke}
            slot_wait = getattr(self.cert_provider, "wait_changed", None)
            if slot_wait is not None:
                waiters.add(asyncio.ensure_future(slot_wait(None, since=self._cert_gen)))
            wait_s = self.config.cert_check_interval
            can_probe_ssh = (
                self._ssh_bridge is None
                and self._ssh_enabled()
                and self.config.ssh_upgrade_interval > 0
            )
            if can_probe_ssh:
                wait_s = min(wait_s, ssh_interval)
            try:
                await asyncio.wait(waiters, timeout=wait_s, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for w in waiters:
                    w.cancel()
                await asyncio.gather(*waiters, return_exceptions=True)
            self._cert_poke.clear()
            self._cert_gen = getattr(self.cert_provider, "generation", None)
            if self._lost.is_set() or self._stopping:
                return False
            if await self._cert_changed():
                return True
            if can_probe_ssh and (time.monotonic() - last_ssh_probe) >= ssh_interval:
                last_ssh_probe = time.monotonic()
                if await self._probe_ssh_upgrade():
                    return "ssh"
                ssh_interval = min(max(ssh_interval * 2.0, self.config.ssh_upgrade_interval), max_ssh_interval)
        return False
    async def _cert_changed(self) -> bool:
        try:
            bundle = await self.cert_provider.get_certs()
        except Exception:
            return False
        return self._cert_pem is not None and bundle.cert_pem != self._cert_pem
    def notify_cert_changed(self) -> None:
        """Called after a renewal so the link moves to the new cert now."""
        self._no_hub_backoff.reset()
        self._cert_poke.set()
    def _report_auth_failure(self) -> None:
        report = getattr(self.cert_provider, "report_auth_failure", None)
        if report is None:
            return
        try:
            res = report()
            if inspect.isawaitable(res):
                async def _run_auth_hook(aw: Any = res) -> None:
                    await aw

                spawn_bg_task(
                    self._bg_tasks,
                    _run_auth_hook(),
                    name="central-mips-auth-failure",
                    log=_LOG,
                    label="central_mips cert provider auth-failure hook",
                )
        except Exception:
            _LOG.exception("central_mips: cert provider auth-failure hook failed")
    def _rotate_hub_pool(self, failed_ep: tuple[str, int]) -> None:
        self._last_failed_endpoint = failed_ep
        if failed_ep in self._hub_pool and len(self._hub_pool) > 1:
            self._hub_pool = [ep for ep in self._hub_pool if ep != failed_ep] + [failed_ep]
    async def _resolve(self) -> tuple[str, int]:
        if self._host and not self._hubs_seeded:
            return self._host, self._port or mdns.DEFAULT_PORT
        if (
            self._hubs_seeded
            and not self._ever_connected
            and self._last_failed_endpoint is None
            and self._hub_pool
        ):
            return self._hub_pool[0]
        services: list[mdns.CentralService] = []
        discover_exc: Exception | None = None
        try:
            services = await mdns.discover(self._browser, self._discover_timeout)
        except Exception as exc:  # injected browser failure
            discover_exc = exc
        ranked = (
            mdns.rank_hubs(services, uid_mid=self._home_mid, group_id=self.config.group_id)
            if services
            else []
        )
        if ranked:
            ranked_eps: list[tuple[str, int]] = []
            for svc in ranked:
                ep = (
                    svc.address,
                    self._port or svc.port if self._host and not self._hubs_seeded else svc.port,
                )
                if ep not in ranked_eps:
                    ranked_eps.append(ep)
            self._hub_pool = ranked_eps + [ep for ep in self._hub_pool if ep not in ranked_eps]
            for ep in ranked_eps:
                if ep != self._last_failed_endpoint:
                    return ep
            for ep in self._hub_pool:
                if ep != self._last_failed_endpoint:
                    return ep
            return ranked_eps[0]
        if self._hub_pool:
            for ep in self._hub_pool:
                if ep != self._last_failed_endpoint:
                    return ep
            return self._hub_pool[0]
        if discover_exc is not None:
            self.state = "no_hub"
            raise TransportError(f"mDNS browse failed: {type(discover_exc).__name__}") from discover_exc
        if self._ever_connected and self._last_good_endpoint is not None:
            _LOG.debug(
                "central_mips: mDNS returned no hub; keeping last known endpoint %s:%d",
                self._last_good_endpoint[0],
                self._last_good_endpoint[1],
            )
            return self._last_good_endpoint
        self.state = "no_hub"
        raise TransportError("no _miot-central._tcp hub found")
    async def _connect_once(self) -> None:
        """One connection attempt. Stops any SSH fast-link started here if the attempt
        fails or cancels before handover so its ssh/socat child does not outlive the transport."""
        self._starting_bridge = None
        try:
            await self._connect_attempt()
        except BaseException:
            if self.state == "connecting":
                self.state = "idle"
            bridge, self._starting_bridge = self._starting_bridge, None
            if bridge is not None and bridge is not self._ssh_bridge:
                with contextlib.suppress(Exception):
                    await bridge.stop()
            raise
        self._starting_bridge = None
