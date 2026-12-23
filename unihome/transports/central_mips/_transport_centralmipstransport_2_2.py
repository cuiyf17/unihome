# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'transport' == '__init__' else _il.import_module('.transport', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _CentralMipsTransportSplitMixin2:
    __slots__ = ()

    async def _connect_attempt(self) -> None:
        self._cert_gen = getattr(self.cert_provider, "generation", None)
        ssh_cfg = CentralSshConfig.from_dict(self.config.ssh) if self.config.ssh else None
        use_ssh = bool(ssh_cfg and ssh_cfg.enabled and ssh_cfg.host)
        bridge: CentralSshBridge | None = None
        ssh_err: str | None = None
        host: str | None = None
        port: int | None = None
        use_tls = True
        channel: str | None = None

        cached_probe, self._upgraded_ssh_probe = self._upgraded_ssh_probe, None
        if use_ssh and ssh_cfg is not None:
            self.state = "connecting"
            try:
                if self._ssh_bridge_factory is not None:
                    bridge = self._ssh_bridge_factory(ssh_cfg)
                elif cached_probe is not None and cached_probe.host == ssh_cfg.host:
                    async def _cached_probe(_cfg: CentralSshConfig, _p: CentralSshProbe = cached_probe) -> CentralSshProbe:
                        return _p

                    bridge = CentralSshBridge(ssh_cfg, probe_fn=_cached_probe)
                else:
                    bridge = CentralSshBridge(ssh_cfg)
                self._starting_bridge = bridge
                host, port = await bridge.start()
                use_tls = bridge.use_tls
                channel = bridge.active_mode or "ssh_tunnel"
            except (CentralSshError, TimeoutError, ValueError, OSError, RuntimeError) as exc:
                ssh_err = str(exc) or type(exc).__name__
                if not self._ssh_warned:
                    self._ssh_warned = True
                    _LOG.warning("central_mips SSH fast-link failed (%s); falling back to LAN mTLS", ssh_err)
                else:
                    _LOG.debug("central_mips SSH fast-link failed (%s); falling back to LAN mTLS", ssh_err)
                if bridge is not None:
                    await bridge.stop()
                    bridge = None

        bundle = None
        if use_tls:
            try:
                bundle = await self.cert_provider.get_certs()
            except CertsUnavailable as exc:
                if bridge is not None:
                    await bridge.stop()
                self.state = "idle" if ssh_err else "waiting_certs"
                self.health.last_error = (
                    f"SSH failed ({ssh_err}); waiting for central hub cert"
                    if ssh_err
                    else "waiting for cloud login (central hub cert)"
                )
                raise TransportError(str(exc)) from exc
            except Exception as exc:
                if bridge is not None:
                    await bridge.stop()
                self.state = "waiting_certs"
                self._record_error(f"certs: {type(exc).__name__}")
                raise TransportError(f"cert provider failed: {type(exc).__name__}") from exc
        else:
            if not (self.config.client_id or self.client_id):
                try:
                    bundle = await self.cert_provider.get_certs()
                except Exception:
                    bundle = None

        if host is None or port is None:
            try:
                host, port = await self._resolve()
            except TransportError:
                if use_ssh and ssh_cfg is not None and ssh_cfg.host:
                    host, port = ssh_cfg.host, self._port or 18883
                else:
                    raise

        if use_tls and host is not None:
            per_hub_fn = getattr(self.cert_provider, "get_certs_for_hub", None)
            if callable(per_hub_fn):
                try:
                    bundle = await per_hub_fn(host, port)
                except CertsUnavailable as exc:
                    if bridge is not None:
                        await bridge.stop()
                    self.state = "idle" if ssh_err else "waiting_certs"
                    self.health.last_error = (
                        f"SSH failed ({ssh_err}); waiting for central hub cert"
                        if ssh_err
                        else "waiting for cloud login (central hub cert)"
                    )
                    raise TransportError(f"{host}:{port}: {exc}") from exc
                except Exception as exc:
                    if bridge is not None:
                        await bridge.stop()
                    self.state = "waiting_certs"
                    self._record_error(f"certs: {type(exc).__name__}")
                    raise TransportError(f"{host}:{port}: cert provider failed: {type(exc).__name__}") from exc

        self.state = "connecting"
        ctx = None
        expected_pin: Any = None
        own_uid = ""
        cached_expires_at: float | None = None
        if use_tls and bundle is not None:
            try:
                cache = self._ssl_cache
                if cache is not None and cache[0] == bundle and cache[1] is build_ssl_context_with_pin:
                    _b, _fn, ctx, expected_pin, cn, own_uid, cached_expires_at = cache
                else:
                    def _build_tls() -> tuple[Any, Any, str, str, float | None]:
                        if build_ssl_context_with_pin is _ORIG_BUILD_SSL:
                            built_ctx, exp_pin = _build_ssl_context_and_pins(bundle)
                        else:
                            built_ctx, pin_first = build_ssl_context_with_pin(bundle)
                            exp_pin = (cert_pins_for_bundle(bundle) or pin_first) if pin_first is not None else None
                        leaf_cn = cert_common_name(bundle.cert_pem)
                        return built_ctx, exp_pin, leaf_cn, uid_from_cn(leaf_cn), cert_not_after(bundle.cert_pem)

                    ctx, expected_pin, cn, own_uid, cached_expires_at = await asyncio.to_thread(_build_tls)
                    self._ssl_cache = (bundle, build_ssl_context_with_pin, ctx, expected_pin, cn, own_uid, cached_expires_at)
            except Exception as exc:
                if bridge is not None:
                    await bridge.stop()
                self._record_error(f"certs: {type(exc).__name__}")
                raise TransportError(f"client certs unusable: {type(exc).__name__}") from exc
            client_id = _select_cert_client_id(bundle, self.config.client_id, self.client_id, cn=cn)
        else:
            client_id = (
                self.config.client_id
                or (bundle.client_id if bundle is not None else "")
                or self.client_id
                or _fallback_client_id()
            )
        self.client_id = client_id
        self._update_topic_cache()

        ports = [port]
        if bridge is None and use_tls and port in (8883, 18883):
            alt = 18883 if port == 8883 else 8883
            if alt not in ports:
                ports.append(alt)

        client: MqttClient | None = None
        first_exc: MqttError | None = None
        last_exc: MqttError | None = None
        connected_port = port
        use_native_pinned_mtls = bool(
            use_tls and bundle is not None and ctx is not None and expected_pin
        )
        for cand_port in ports:
            cand_client = MqttClient(
                self.client_id, keepalive=self.keepalive,
                on_message=self._on_message, on_close=self._on_close,
                on_ping=self._on_ping_rtt,
                ping_tick=max(15.0, self.keepalive / 2) if self.keepalive else 15.0,
                ack_timeout=self.request_timeout, version=P.MQTT_VERSION,
            )
            try:
                await cand_client.connect(
                    host,
                    cand_port,
                    ssl_ctx=ctx,
                    timeout=self.connect_timeout,
                    expected_peer_sha256=expected_pin,
                    native_tls="pinned_mtls" if use_native_pinned_mtls else None,
                    native_cert_pem=bundle.cert_pem if (use_native_pinned_mtls and bundle is not None) else None,
                    native_key_pem=bundle.key_pem if (use_native_pinned_mtls and bundle is not None) else None,
                )
                client = cand_client
                connected_port = cand_port
                break
            except MqttError as exc:
                if first_exc is None:
                    first_exc = exc
                if cand_port == port or not isinstance(exc.__cause__, ConnectionRefusedError):
                    last_exc = exc
                elif last_exc is None:
                    last_exc = first_exc
                if exc.auth and use_tls:
                    break
        if client is None:
            if self._last_good_endpoint == (host, port):
                self._last_good_endpoint = None
            if bridge is None:
                self._rotate_hub_pool((host, port))
            exc = last_exc or MqttError("connect failed")
            if bridge is not None:
                await bridge.stop()
            if exc.auth and use_tls:
                # A refused cert triggers immediate renewal instead of blind retries.
                self.state = "cert_rejected"
                self._record_error("hub rejected the client certificate; renewing")
                self._report_auth_failure()
            else:
                self.state = "idle"
                self._record_error(str(exc))
            raise TransportError(f"{host}:{port}: {exc}") from exc
        self._last_failed_endpoint = None
        resolved_ep = (host, port)
        if bridge is None and self._host is not None and not self._hubs_seeded:
            self._port = connected_port
        port = connected_port
        if use_tls and bundle is not None:
            self._cert_pem = bundle.cert_pem
            self.cert_expires_at = cached_expires_at
            want_uid = self._expected_uid or own_uid
            peer_uid = uid_from_cn(
                peer_common_name(client.peer_cert) or peer_common_name_der(client.peer_cert_der)
            )
            if want_uid and peer_uid and peer_uid != want_uid:
                self._last_good_endpoint = None
                if bridge is None:
                    self._rotate_hub_pool(resolved_ep if resolved_ep in self._hub_pool else (host, port))
                await client.disconnect()
                if bridge is not None:
                    await bridge.stop()
                self.state = "no_hub"
                self._record_error("hub belongs to another home")
                raise TransportError("hub cert uid does not match this home")
        else:
            self._cert_pem = None
            self.cert_expires_at = None
        self._ssh_bridge = bridge
        self.channel = channel
        self._local_bus = bool(
            bridge is not None
            and not use_tls
            and (getattr(bridge, "remote_port", 0) == 8884 or channel == "lan_direct")
        )
        self._mqtt = client
        rmax = getattr(client, "receive_maximum", 65535)
        self._inflight = asyncio.Semaphore(min(16, max(1, int(rmax) - 2)))
        self._lost = asyncio.Event()
        self._subscribed.clear()
        self._deferred_devices = None
        self.endpoint = (host, port)
        self.health.instance_id = f"{host}:{port}"
        try:
            await client.subscribe([(f, P.QOS) for f in P.base_filters(self.client_id, local_bus=self._local_bus)])
            self._initial_setup = True
            seeded_fallback = False
            try:
                try:
                    await self.list_devices()
                except TransportError as exc:
                    if bridge is not None and not use_tls:
                        self._local_bus = not self._local_bus
                        await client.subscribe([(f, P.QOS) for f in P.base_filters(self.client_id, local_bus=self._local_bus)])
                        await self.list_devices()
                    elif self._ever_connected and self._devices and "timed out" in str(exc):
                        _LOG.info(
                            "central_mips: getDevList timed out on reconnect; keeping %d cached devices",
                            len(self._devices),
                        )
                        await self._sync_subscriptions()
                    elif use_tls and "timed out" in str(exc) and self._seed_devices is not None:
                        can_seed = len(self._hub_pool) <= 1 or self._devlist_timeouts >= len(self._hub_pool)
                        seeded = self._seed_from_cloud() if can_seed else {}
                        if seeded:
                            await client.ping(timeout=2.0)
                            seeded_fallback = True
                            _LOG.info(
                                "central_mips: hub %s:%d timed out on proxy/getDevList; "
                                "keeping mTLS link active with %d cloud-seeded devices",
                                host, port, len(seeded),
                            )
                            old_devs = self._devices
                            self._devices = seeded
                            self._devlist_known = False
                            self._deferred_devices = (old_devs, seeded)
                            await self._sync_subscriptions()
                        else:
                            raise
                    else:
                        raise
            finally:
                self._initial_setup = False
            if not seeded_fallback:
                with contextlib.suppress(Exception):
                    await client.ping(timeout=2.0)
        except asyncio.CancelledError:
            self._deferred_devices = None
            await self._drop("cancelled", publish=False)
            self.state = "idle"
            raise
        except (MqttError, TransportError, TimeoutError, OSError) as exc:
            self._deferred_devices = None
            await self._drop(str(exc), publish=False)
            self.state = "idle"
            raise TransportError(f"session setup failed: {exc}") from exc
        self.state = "connected"
        self._sync_native_prop_diff()
        record_connected(self.health, state="connected")
        self._ever_connected = True
        self._last_good_endpoint = (host, port)
        self.idle_hub = False
        deferred, self._deferred_devices = self._deferred_devices, None
        if deferred is not None:
            self._publish_devices(*deferred)
        if seeded_fallback:
            self._schedule_devlist_retry()
        _LOG.info(
            "central_mips connected to %s:%d via %s (%d devices)",
            host, port, channel or "mtls", len(self._devices),
        )
    def _on_close(self, exc: BaseException | None) -> None:
        self._record_error(f"link lost: {type(exc).__name__ if exc else 'closed'}")
        if self._stopping:
            return
        if self._drop_task is None or self._drop_task.done():
            self._drop_task = asyncio.get_running_loop().create_task(self._drop("link lost", publish=True))
    async def _drop(self, reason: str, *, publish: bool) -> None:
        client, self._mqtt = self._mqtt, None
        bridge, self._ssh_bridge = self._ssh_bridge, None
        self.channel = None
        self._local_bus = False
        self.health.connected = False
        if self.state == "connected":
            self.state = "idle"
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(AmbiguousTransportError(f"central_mips: {reason}"))
        self._pending.clear()
        self._subscribed.clear()
        self._pushed_keys.clear()
        self._prop_diff.clear()
        self._confirmed_online_dids.clear()
        sess = getattr(client, "_s", None)
        clear_fn: Any = getattr(sess, "clear_prop_diff", None)
        if callable(clear_fn):
            clear_fn()
        self._deferred_devices = None
        self._last_op_rtt_ms.clear()
        self._rtt_spike_pending = False
        for did in [d for d, lock in self._did_locks.items() if not lock.locked()]:
            self._did_locks.pop(did, None)
        # both are detached now: a cancelled wait must not leave the SSH child running
        await finish_cleanup(self._close_link(client, bridge))
        if publish:
            offline = {}
            for did, dev in self._devices.items():
                if dev.online is not False:
                    self.bus.publish(B.AVAILABILITY, B.AvailEvent(did, False, self.kind, origin=self))
                # Remember the device as offline (copy: the original is shared
                # on the bus) so the next list_devices() re-announces it online.
                offline[did] = replace(dev, online=False)
            self._devices = offline
        self._lost.set()
    @staticmethod
    async def _close_link(client: Any, bridge: Any) -> None:
        try:
            if client is not None:
                await client.disconnect()
        finally:
            if bridge is not None:
                await bridge.stop()
    def _ssh_enabled(self) -> bool:
        return bool(self.config.ssh and self.config.ssh.get("enabled") and self.config.ssh.get("host"))
    def _on_ping_rtt(self, rtt_ms: float) -> None:
        if self._rtt_seed:
            self._rtt_seed = False
            self._rtt_spike_pending = False
            self.health.rtt_ms_ewma = None
            self._record_rtt(rtt_ms)
            return
        cur = self.health.rtt_ms_ewma
        if cur is not None and rtt_ms > max(cur * 5.0, 50.0) and not self._rtt_spike_pending:
            self._rtt_spike_pending = True
            self._record_rtt(min(rtt_ms, max(cur * 2.5, 25.0)))
            return
        self._rtt_spike_pending = False
        self._record_rtt(rtt_ms)
    # ------------------------------------------------------------------ requests
    def _drain_stale_pending(self, rids: Iterable[int] | None = None) -> None:
        """Drop already-finished entries and cancel any remaining pending futures in *rids*."""
        for done_rid in [k for k, f in self._pending.items() if f.done()]:
            self._pending.pop(done_rid, None)
        if rids is not None:
            for rid in rids:
                fut = self._pending.pop(rid, None)
                if fut is not None and not fut.done():
                    fut.cancel()
    async def _request(self, method: str, payload: dict[str, Any],
                       timeout: float | None = None, *, count_error: bool = True,
                       rtt_out: list[float] | None = None,
                       rid_sink: set[int] | None = None) -> Any:
        client = self._mqtt
        if client is None or not client.connected:
            raise TransportError("central_mips not connected")
        if len(self._pending) > 32:
            self._drain_stale_pending()
        rid = self._next_rpc_id()
        sent = False
        try:
            async with self._inflight:
                t_wire = time.monotonic()
                fut = asyncio.get_running_loop().create_future()
                prev_fut = self._pending.pop(rid, None)
                if prev_fut is not None and not prev_fut.done():
                    prev_fut.cancel()
                self._pending[rid] = fut
                if rid_sink is not None:
                    rid_sink.add(rid)
                try:
                    await client.publish(
                        P.request_topic(method, local_bus=self._local_bus),
                        P.encode_request(rid, self.client_id, payload),
                        qos=P.QOS,
                    )
                    sent = True
                    result = await asyncio.wait_for(fut, timeout or self.request_timeout)
                    wire_ms = (time.monotonic() - t_wire) * 1000.0
                    if rtt_out is not None:
                        rtt_out.append(wire_ms)
                finally:
                    stale = self._pending.pop(rid, None)
                    if stale is not None and not stale.done():
                        stale.cancel()
        except TimeoutError as exc:
            if count_error:
                self._record_error(f"{method} timeout")
            if sent:
                raise AmbiguousTransportError(f"{method} timed out") from exc
            raise TransportError(f"{method} timed out") from exc
        except MqttError as exc:
            if count_error:
                self._record_error(str(exc))
            if sent or "ack timeout" in str(exc).lower() or isinstance(exc.__cause__, TimeoutError):
                raise AmbiguousTransportError(str(exc)) from exc
            raise TransportError(str(exc)) from exc
        # Only seed RTT when ping hasn't populated it yet; ongoing link RTT comes from MQTT PING.
        if self.health.rtt_ms_ewma is None:
            self._rtt_seed = True          # a request time, not a link time: the first ping replaces it
        self._record_rtt(wire_ms, alpha=1.0, preserve_existing=True)
        return result
    def _check(self, did: str) -> None:
        if not self.connected:
            raise TransportError("central_mips not connected")
        if self._devlist_known and did not in self._devices:
            raise NotSupported(f"{did} not on this central hub")
    # ------------------------------------------------------------------ discovery
    def _next_rpc_id(self) -> int:
        rid = self._req_id
        self._req_id = (self._req_id + 1) % P.U32_MAX
        return rid
    def _seed_from_cloud(self) -> dict[str, DeviceInfo]:
        if self._seed_devices is None:
            return {}
        try:
            raw = list(self._seed_devices() or ())
        except Exception:
            return {}
        out: dict[str, DeviceInfo] = {}
        for d in raw:
            did = str(getattr(d, "did", "") or "").strip()
            if not did or did.startswith(_NON_MIOT_PREFIXES) or ":" in did:
                continue
            proto = str(getattr(d, "protocol", "") or "").strip().lower()
            if proto in _NON_MIOT_PROTOCOLS:
                continue
            extra = dict(getattr(d, "extra", None) or {})
            extra.setdefault("specV2Access", True)
            extra.setdefault("pushAvailable", True)
            out[did] = replace(
                d,
                online=d.online,
                extra=extra,
            )
        return out
    def _schedule_devlist_retry(self) -> None:
        async def _retry() -> None:
            await asyncio.sleep(5.0)
            if self._stopping or not self.connected or self._devlist_known:
                return
            with contextlib.suppress(TransportError, MqttError, TimeoutError, OSError):
                await self.list_devices()

        spawn_bg_task(
            self._bg_tasks,
            _retry(),
            name="central-mips-devlist-retry",
            log=_LOG,
            label="central_mips devlist retry",
        )
    async def list_devices(self) -> list[DeviceInfo]:
        quiet_idle_probe = self._initial_setup and not self._ever_connected and not self._ssh_enabled()
        timeout = (
            self.config.devlist_timeout
            if self.config.devlist_timeout is not None
            else (
                (
                    min(
                        self.request_timeout,
                        3.5 if self._devlist_timeouts == 0 and self._seed_devices is None else 8.0,
                    )
                )
                if quiet_idle_probe
                else (max(self.request_timeout, 15.0) if self.request_timeout >= 5.0 else self.request_timeout)
            )
        )
        try:
            result = await self._request(
                P.M_DEVLIST, P.devlist_payload(), timeout=timeout, count_error=not quiet_idle_probe,
            )
        except TransportError as exc:
            if "timed out" in str(exc):
                self._devlist_timeouts += 1
                if quiet_idle_probe:
                    if self._devlist_timeouts >= 2:
                        self.idle_hub = True
                        self.health.last_error = ""
                        _LOG.info(
                            "central_mips: hub %s ignored external proxy/getDevList twice; "
                            "parking idle until SSH fast-link is configured",
                            self.endpoint,
                        )
                elif self._devlist_timeouts >= 2:
                    self.health.last_error = "proxy/getDevList timeout (idle hub or needs SSH fast-link)"
            raise
        result = self._unwrap_devlist(result)
        self._devlist_timeouts = 0
        self.idle_hub = False
        devs = _parse_devlist(result)
        old = self._devices
        new_map = {d.did: d for d in devs}
        self._apply_devices(new_map, publish=False)
        await self._sync_subscriptions()
        if self._initial_setup:
            self._deferred_devices = (old, new_map)
        else:
            self._publish_devices(old, new_map)
        return list(self._devices.values())
    @staticmethod
    def _unwrap_devlist(result: Any) -> dict[str, Any]:
        if isinstance(result, dict) and "devList" not in result and isinstance(result.get("result"), dict):
            result = result["result"]
        if not isinstance(result, dict) or "devList" not in result:
            raise TransportError("getDevList: reply has no devList")
        return result
    async def _refresh_changed(self, dids: list[str]) -> None:
        """Re-read only the devices a devListChange push named."""
        result = self._unwrap_devlist(await self._request(P.M_DEVLIST, P.devlist_payload(dids)))
        fresh = {d.did: d for d in _parse_devlist(result)}
        old = self._devices
        did_set = set(dids)
        merged = {did: d for did, d in old.items() if did not in did_set}
        merged.update(fresh)  # a named did missing from the answer has left the hub
        self._apply_devices(merged, publish=False)
        await self._sync_subscriptions()
        self._publish_devices(old, merged)
    def _sync_native_prop_diff(self) -> None:
        sess = getattr(self._mqtt, "_s", None)
        setter = getattr(sess, "set_prop_diff", None)
        if not callable(setter):
            return
        eligible = [
            did
            for did, d in self._devices.items()
            if did not in self._excluded
            and getattr(d, "model", None)
            and not is_presence_model(getattr(d, "model", None))
        ]
        mode = "off" if _LOG.isEnabledFor(logging.DEBUG) else "central_mips"
        setter(
            mode,
            client_id=self.client_id,
            local_bus=self._local_bus,
            eligible_dids=eligible,
            excluded_dids=self._excluded,
        )
    def _invalidate_native_prop(self, did: str, siid: int, piid: int) -> None:
        sess = getattr(self._mqtt, "_s", None)
        inv = getattr(sess, "invalidate_prop", None)
        if callable(inv):
            inv(did, siid, piid)
    def _apply_devices(self, new: dict[str, DeviceInfo], *, publish: bool = True) -> None:
        old = self._devices
        self._devices = new
        self._devlist_known = True
        for did in old.keys() - self._devices.keys():
            self._last_op_rtt_ms.pop(did, None)
            self._pushed_keys.pop(did, None)
            self._confirmed_online_dids.pop(did, None)
            lock = self._did_locks.get(did)
            if lock is not None and not lock.locked():
                self._did_locks.pop(did, None)
        self._sync_native_prop_diff()
        if publish:
            self._publish_devices(old, new)
    def is_device_confirmed_online(self, did: str) -> bool:
        """Return True once *did* has live push/read/write/action confirmation within TTL."""
        ts = self._confirmed_online_dids.get(did)
        return ts is not None and (time.monotonic() - ts) < _CONFIRMED_ONLINE_TTL_S
    def is_device_offline_authoritative(self, did: str) -> bool:
        """Return False when link is down or *did* is passive BLE, proxy, absent, unmanaged, or sleepy."""
        if not self.connected or did.startswith(("blt.", "proxy.")):
            return False
        dev = self._devices.get(did)
        if dev is None:
            return False
        if not _flag_enabled(dev.extra.get("specV2Access")) and not _flag_enabled(dev.extra.get("pushAvailable")):
            return False
        if is_sleepy_device_info(dev):
            return False
        return True
