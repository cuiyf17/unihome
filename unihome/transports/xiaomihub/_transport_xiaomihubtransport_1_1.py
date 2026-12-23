# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'transport' == '__init__' else _il.import_module('.transport', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _XiaomiHubTransportSplitMixin1:
    __slots__ = ()

    def _set_op_rtt(self, did: str, rtt_ms: float) -> None:
        if did not in self._last_op_rtt_ms and len(self._last_op_rtt_ms) >= 4096:
            self._last_op_rtt_ms.pop(next(iter(self._last_op_rtt_ms)), None)
        self._last_op_rtt_ms[did] = rtt_ms
    def pop_op_rtt_ms(self, did: str) -> float | None:
        """Return and clear the latest wire RTT (ms) measured for *did*."""
        return self._last_op_rtt_ms.pop(did, None)
    # ---- lifecycle ----------------------------------------------------
    @property
    def supports_push(self) -> bool:
        return True
    def is_local_mips_push(self, did: str) -> bool:
        return False
    def is_device_offline_authoritative(self, did: str) -> bool:
        """Return False for passive BLE ``blt.*``, proxy ``proxy.*``, disconnected links, or an offline bridge."""
        if did.startswith(("blt.", "proxy.")):
            return False
        return bool(self.health.connected) and self._bridge_online is not False
    def is_push_only_read(self, did: str) -> bool:
        """True when reads for *did* only consult local push cache."""
        node = self._nodes.get(P.nid_for_did(did))
        real = node.did if node is not None else did
        return real.startswith("blt.") or (node is not None and not node.mesh)
    def has_push(self, did: str) -> bool:
        """True when push updates can deliver state for *did*."""
        if not self.can_reach(did):
            return False
        node = self._nodes.get(P.nid_for_did(did))
        if node is None:
            return False
        if self.is_push_only_read(did):
            return bool(node.online is True or node.last or node.did in self._pushed_event_dids)
        return True
    def has_verified_push(self, did: str) -> bool:
        """True when live online push state or events have been received for *did*."""
        if not self.can_reach(did):
            return False
        node = self._nodes.get(P.nid_for_did(did))
        if node is None:
            return False
        if self.is_push_only_read(did):
            return bool(node.online is not False and (bool(node.last) or node.did in self._pushed_event_dids))
        return True
    def has_pushed_key(
        self,
        did: str,
        siid: int,
        piid: int,
        *,
        max_age_s: float | None = None,
    ) -> bool:
        if not self.can_reach(did):
            return False
        node = self._nodes.get(P.nid_for_did(did))
        if node is None:
            return False
        hit = node.last.get((siid, piid))
        if hit is None:
            return False
        if max_age_s is not None and (time.monotonic() - float(hit[1])) > float(max_age_s):
            return False
        return True
    async def start(self) -> None:
        if self._tasks or not self.cfg.enabled:
            return
        self._stopping = False
        self._state = "searching"
        self._unsub = self.bus.subscribe(busmod.DEVICES, self._on_devices)
        self._tasks = [asyncio.create_task(self._run(), name="xhub-run")]
        if self.cfg.http_ports:
            self._tasks.append(asyncio.create_task(self._http_loop(), name="xhub-http"))
        try:  # first sweep is bounded; the transport keeps searching in the background
            async with asyncio.timeout(15.0):
                await self._first_sweep.wait()
        except TimeoutError:
            pass
        except asyncio.CancelledError:
            await self.stop()
            raise
    async def stop(self) -> None:
        await finish_cleanup(self._stop())
    async def _stop(self) -> None:
        self._stopping = True
        if self._unsub:
            self._unsub()
            self._unsub = None
        await cancel_tasks(self._tasks, exclude_current=False)
        self._tasks = []
        if self._devices_handle:
            self._devices_handle.cancel()
            self._devices_handle = None
        client, self._client = self._client, None
        if client:
            await client.close()
        self._on_disconnected()
        if self._http:
            await self._http.close()
            self._http = None
        self._state = "stopped"
        self._first_sweep.clear()
    def status(self) -> dict[str, Any]:
        """Small, secret-free summary for the HA panel's "xiaomihub link" card."""
        br = self._hub_bridge or {}
        st = br.get("status")
        return {
            "state": self._state,
            "broker": self._cand.label if self._cand and self._connected else None,
            "hub_http": self._hub_http_base or None,
            "bridge_online": self._bridge_online,
            "hub_bridge_connected": st.get("connected") if isinstance(st, Mapping) else None,
            "nodes": len(self._nodes),
            "error": self._last_error,
        }
    @property
    def channel(self) -> str | None:
        """``mqtt`` while connected, else None (the router keeps stats per channel)."""
        return "mqtt" if self._connected else None
    @property
    def _connected(self) -> bool:
        return self._client is not None and self._client.is_open
    # ---- discovery / session loop ------------------------------------
    async def _run(self) -> None:
        backoff = Backoff(self.cfg.rediscover_min_s, self.cfg.rediscover_max_s, jitter="spread")
        stable_s = stable_after(self.cfg.rediscover_max_s)
        while not self._stopping:
            try:
                client = await self._find_and_connect()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                client = None
                mark_error(self, type(exc).__name__)
            self._first_sweep.set()
            if client is None:
                if self._state != "auth_required":
                    self._state = "searching"
                await asyncio.sleep(backoff.next())
                continue
            connected_at = self._connected_at or time.monotonic()
            await client.closed.wait()
            reason = client.close_reason
            self._client = None
            self._on_disconnected()
            await client.close()
            if reason is not None and not self._stopping:
                mark_error(self, type(reason).__name__)
            if self._route_changed and not self._stopping:
                self._route_changed = False
                backoff.reset()
                continue
            await asyncio.sleep(after_session(backoff, time.monotonic() - connected_at, stable_s=stable_s,
                                              settle_s=min(1.0, self.cfg.rediscover_min_s)))
    async def _find_and_connect(self) -> MqttClient | None:
        last_good = self._last_good
        auth_failed = False
        if last_good is not None:
            try:
                res = await self._probe_candidate(last_good, defer_auth_state=True)
            except AuthError:
                auth_failed = True
                res = None
            if res is not None:
                client, topics, buf, end_probe = res
                self._activate_candidate(last_good, client, topics, buf, end_probe)
                return client

        bridge = await self._probe_hub_http()
        cands = build_candidates(self.cfg, bridge, None)
        if last_good is not None:
            cands = [c for c in cands if c != last_good]
        if not cands:
            if auth_failed:
                self._state = "auth_required"
                mark_error(self, "broker refused credentials")
            return None
        if len(cands) == 1:
            try:
                res = await self._probe_candidate(cands[0], defer_auth_state=True)
            except AuthError:
                auth_failed = True
                res = None
            if res is None:
                if auth_failed:
                    self._state = "auth_required"
                    mark_error(self, "broker refused credentials")
                return None
            client, topics, buf, end_probe = res
            self._activate_candidate(cands[0], client, topics, buf, end_probe)
            return client

        tasks: dict[
            asyncio.Task[tuple[MqttClient, P.Topics, list[tuple[str, bytes, bool]], Callable[[], None]] | None],
            int,
        ] = {
            asyncio.create_task(self._probe_candidate(c, defer_auth_state=True), name=f"xhub-probe-{i}"): i
            for i, c in enumerate(cands)
        }
        winners: dict[int, tuple[MqttClient, P.Topics, list[tuple[str, bytes, bool]], Callable[[], None]]] = {}
        done_idx: set[int] = set()
        pending: set[asyncio.Task] = set(tasks)
        grace = min(0.25, max(0.05, self.cfg.probe_connect_timeout_s))
        deadline: float | None = None
        chosen: int | None = None
        try:
            while pending:
                timeout = None if deadline is None else max(0.0, deadline - time.monotonic())
                done, pending = await asyncio.wait(
                    pending, timeout=timeout, return_when=asyncio.FIRST_COMPLETED,
                )
                for t in done:
                    idx = tasks[t]
                    done_idx.add(idx)
                    try:
                        res = t.result()
                    except BaseException as exc:
                        if isinstance(exc, AuthError):
                            auth_failed = True
                        res = None
                    if res is not None:
                        winners[idx] = res
                if winners:
                    best = min(winners)
                    if all(j in done_idx for j in range(best)):
                        chosen = best
                        break
                    if deadline is None:
                        deadline = time.monotonic() + grace
                    elif time.monotonic() >= deadline:
                        chosen = best
                        break
            if chosen is None and winners:
                chosen = min(winners)
            if chosen is None:
                if auth_failed:
                    self._state = "auth_required"
                    mark_error(self, "broker refused credentials")
                return None
            client, topics, buf, end_probe = winners.pop(chosen)
            self._activate_candidate(cands[chosen], client, topics, buf, end_probe)
            return client
        finally:
            for t in pending:
                t.cancel()
            if pending:
                leftover = await asyncio.gather(*pending, return_exceptions=True)
                for item in leftover:
                    if isinstance(item, tuple) and len(item) >= 1 and isinstance(item[0], MqttClient):
                        await asyncio.shield(item[0].close())
            for loser_client, *_ in winners.values():
                await asyncio.shield(loser_client.close())
    def _activate_candidate(
        self,
        cand: Candidate,
        client: MqttClient,
        topics: P.Topics,
        buf: list[tuple[str, bytes, bool]],
        end_probe: Callable[[], None] | None = None,
    ) -> None:
        self._cand = self._last_good = cand
        self._topics = topics
        self._client = client
        self._bridge_online = None
        for t, p, r in buf:
            self._on_message(t, p, r)
        if end_probe is not None:
            end_probe()
        self._connected_at = time.monotonic()
        self._state = "connected"
        mark_connected(self, state="connected", clock=lambda: self._connected_at or time.monotonic())
    def _ensure_http(self) -> aiohttp.ClientSession | None:
        if self._stopping or not self.cfg.http_ports:
            return None
        if self._http is None:
            import aiohttp

            self._http = aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=4))
        return self._http
    async def _probe_hub_http(self) -> dict[str, Any] | None:
        http = self._ensure_http()
        if http is None:
            return None
        for base in http_bases(self.cfg):
            doc = await HubHttp(http, base, timeout=self.cfg.http_timeout_s).ha_bridge()
            if doc is not None:
                self._hub_http_base, self._hub_bridge = base, doc
                return doc
        return None
    async def _try(self, cand: Candidate) -> MqttClient | None:
        res = await self._probe_candidate(cand)
        if res is None:
            return None
        client, topics, buf, end_probe = res
        self._activate_candidate(cand, client, topics, buf, end_probe)
        return client
    async def _probe_candidate(
        self, cand: Candidate, *, defer_auth_state: bool = False,
    ) -> tuple[MqttClient, P.Topics, list[tuple[str, bytes, bool]], Callable[[], None]] | None:
        if cand.from_http and self.cfg.tls and not cand.tls:
            return None
        topics = P.Topics(cand.topic_prefix, cand.discovery_prefix)
        ctx = None
        if cand.tls:
            ca_file = self.cfg.ca_file or ""
            tls_verify = bool(self.cfg.tls_verify)
            ssl_key = (ca_file, tls_verify)
            ctx = self._ssl_ctx_cache.get(ssl_key)
            if ctx is None:
                try:
                    ctx = await asyncio.to_thread(ssl.create_default_context, cafile=ca_file or None)
                except (OSError, ssl.SSLError):
                    return None
                if not tls_verify:
                    ctx.check_hostname = False
                    ctx.verify_mode = ssl.CERT_NONE
                self._ssl_ctx_cache[ssl_key] = ctx
        timeout = self.cfg.probe_connect_timeout_s if cand.loopback else self.cfg.connect_timeout_s
        cid = self.cfg.client_id or f"unihome_xhub_{secrets.token_hex(4)}"
        evidence = asyncio.Event()
        buf: list[tuple[str, bytes, bool]] = []
        probing = True

        def _end_probe() -> None:
            nonlocal probing
            probing = False

        def on_msg(topic: str, payload: bytes, retain: bool) -> None:
            if probing:
                if len(buf) < 4096:
                    buf.append((topic, payload, retain))
                if (topic == topics.availability and payload.strip().lower() == b"online") or (
                        topics.parse_discovery_topic(topic) and P.parse_discovery(topics, topic, payload)):
                    evidence.set()
            else:
                self._on_message(topic, payload, retain)

        explicit_host = (
            (cand.loopback and cand.port in self.cfg.mqtt_ports and (not self.cfg.tls or cand.tls))
            or (
                bool(self.cfg.host)
                and cand.host.strip("[]").lower() == self.cfg.host.strip("[]").lower()
                and cand.port in self.cfg.mqtt_ports
                and (not self.cfg.tls or cand.tls)
            )
        )
        allow_creds = not cand.from_http or explicit_host
        client = MqttClient(
            cand.host,
            cand.port,
            client_id=cid,
            username=self.cfg.username if allow_creds else "",
            password=self.cfg.password if allow_creds else "",
            ssl_ctx=ctx,
            keepalive=self.cfg.keepalive_s,
            connect_timeout=timeout,
            on_message=on_msg,
            on_ping=self._record_rtt,
        )
        ok = False
        try:
            await client.connect()
            await client.subscribe([topics.availability, topics.state_filter, *topics.discovery_filters],
                                   timeout=timeout)
            try:
                async with asyncio.timeout(self.cfg.probe_window_s):
                    await evidence.wait()
            except TimeoutError:
                return None
            ok = True
        except AuthError:
            if defer_auth_state:
                raise
            self._state = "auth_required"
            mark_error(self, "broker refused credentials")
            return None
        except (MqttError, ValueError):
            return None
        finally:
            if not ok:
                await asyncio.shield(client.close())
        return client, topics, buf, _end_probe
    def _on_disconnected(self) -> None:
        self.health.connected = False
        self._connected_at = None
        for node in self._nodes.values():
            self._set_online(node, False)
        for waiters in self._inflight.values():
            for w in waiters:
                if not w.fut.done():
                    w.fut.cancel()
        self._inflight.clear()
        self._last_op_rtt_ms.clear()
        self._pushed_event_dids.clear()
        if self._state == "connected":
            self._state = "searching"
        self.health.state = self._state
    def _bridge_route(self, bridge: Mapping[str, Any] | None) -> tuple[bool, str, int | None, bool, str, str] | None:
        if not isinstance(bridge, Mapping):
            return None
        enabled = bool(bridge.get("enabled"))
        host = bridge.get("host").strip("[]") if isinstance(bridge.get("host"), str) else ""
        port = bridge.get("port") if is_valid_port(bridge.get("port")) else None
        tls = bool(bridge.get("tls"))
        tp = bridge.get("topic_prefix")
        dp = bridge.get("discovery_prefix")
        tp_s = tp if isinstance(tp, str) and tp else self.cfg.topic_prefix
        dp_s = dp if isinstance(dp, str) and dp else self.cfg.discovery_prefix
        return (enabled, host, port, tls, tp_s, dp_s)
    def _cand_route(self, cand: Candidate | None) -> tuple[bool, str, int | None, bool, str, str] | None:
        if cand is None:
            return None
        return (True, cand.host.strip("[]"), cand.port, cand.tls, cand.topic_prefix, cand.discovery_prefix)
    # ---- HTTP extras --------------------------------------------------
    async def _http_loop(self) -> None:
        while not self._stopping:
            await self._first_sweep.wait()
            if self._stopping:
                return
            try:
                await self.refresh_http()
            except asyncio.CancelledError:
                raise
            except Exception:
                _LOG.debug("xhub http refresh failed", exc_info=True)
            delay = self.cfg.http_refresh_s
            if isinstance(delay, bool) or not isinstance(delay, (int, float)) or not math.isfinite(delay) or delay < MIN_HTTP_REFRESH_S:
                delay = MIN_HTTP_REFRESH_S
            await asyncio.sleep(delay)
    async def refresh_http(self) -> None:
        """Learn DIDs (and names/models) from the hub's read-only HTTP surface."""
        http = self._ensure_http()
        if http is None:
            return
        if not self._hub_http_base:
            await self._probe_hub_http()
        if not self._hub_http_base:
            return
        h = HubHttp(http, self._hub_http_base, timeout=self.cfg.http_timeout_s)
        learned: dict[str, dict[str, Any]] = {}
        for row in await h.topo_dids():
            learned[row["did"]] = {"name": row["name"], "ip": row["ip"], "model": ""}
        if self.cfg.stok:
            for row in await h.devicelist(self.cfg.stok):
                did = str(row.get("did") or "").strip()
                if did:
                    learned[did] = {"name": str(row.get("name") or ""), "ip": str(row.get("onip") or ""),
                                    "model": str(row.get("model") or ""), "mac": str(row.get("mac") or "")}
        if learned:
            meta_changed = any(self._info_by_did.get(d) != v for d, v in learned.items())
            for d, v in learned.items():
                if d not in self._info_by_did and len(self._info_by_did) >= 4096:
                    self._info_by_did.pop(next(iter(self._info_by_did)), None)
                self._info_by_did[d] = v
            self.register_dids(learned)
            if meta_changed:
                self._schedule_devices()
        bridge = await h.ha_bridge()
        if bridge:
            old_route = self._bridge_route(self._hub_bridge)
            new_route = self._bridge_route(bridge)
            active_route = self._cand_route(self._cand)
            prior_tls = bool(
                self.cfg.tls
                or (old_route is not None and old_route[0] and old_route[3])
                or (active_route is not None and active_route[3])
            )
            if new_route is not None and new_route[0] and prior_tls and not new_route[3]:
                _LOG.warning("xhub ignoring HTTP bridge TLS downgrade to %s:%s", new_route[1], new_route[2])
            else:
                self._hub_bridge = bridge
                route_changed = (
                    (old_route is not None and new_route != old_route)
                    or (active_route is not None and new_route is not None and new_route[0] and new_route != active_route)
                )
                if route_changed:
                    self._last_good = None
                    new_cand = reported_candidate(self.cfg, bridge)
                    if new_cand is not None:
                        self._topics = P.Topics(new_cand.topic_prefix, new_cand.discovery_prefix)
                    self._route_changed = True
                    old_client = self._client
                    if old_client is not None:
                        await old_client.close()
        elif not learned:
            self._hub_http_base = ""
    # ---- DID registry -------------------------------------------------
    def register_dids(self, dids: Iterable[str]) -> None:
        """Teach the real DIDs so pushes use them instead of ``xh_<hash>`` ids."""
        changed = False
        for did in dids:
            did = str(did).strip()
            if not did or P.NODE_ID_RE.fullmatch(did):
                continue
            nid = P.node_id_for_did(did)
            if self._did_by_nid.get(nid) == did:
                continue
            self._did_by_nid[nid] = did
            node = self._nodes.get(nid)
            if node is not None:
                node.did = did
                changed = True
        if changed:
            self._schedule_devices()
    def set_excluded(self, excluded: Iterable[str]) -> None:
        """Skip excluded DIDs in reachability checks and push decoding."""
        self._excluded = normalize_excluded(excluded)
        self._excluded_nids = {P.nid_for_did(d) for d in self._excluded}
        if self._pushed_event_dids:
            self._pushed_event_dids = {
                dk for dk in self._pushed_event_dids if not self._is_excluded(dk)
            }
    def _is_excluded(self, did: str, nid: str | None = None) -> bool:
        if not self._excluded:
            return False
        return (
            did in self._excluded
            or (nid is not None and nid in self._excluded_nids)
            or P.nid_for_did(did) in self._excluded_nids
        )
    def _on_devices(self, payload: Any) -> None:
        parsed = parse_devices_bus_payload(payload)
        if parsed is None:
            return
        source, devices = parsed
        if source == self.kind:
            return
        self.register_dids(d.did for d in devices if getattr(d, "did", ""))
    def _real_did(self, node: _Node) -> str | None:
        return None if P.NODE_ID_RE.fullmatch(node.did) else node.did
    # ---- inbound ------------------------------------------------------
    def _node(self, nid: str) -> _Node:
        node = self._nodes.get(nid)
        if node is None:
            if len(self._nodes) >= 1024:
                raise KeyError(nid)
            node = self._nodes[nid] = _Node(nid, self._did_by_nid.get(nid, nid))
            self._schedule_devices()
        return node
    def _on_message(self, topic: str, payload: bytes, retain: bool) -> None:
        t = self._topics
        if topic == t.availability:
            txt = payload.strip().lower()
            if txt in (b"online", b"offline"):
                self._bridge_online = txt == b"online"
                self._state = "connected" if self._bridge_online else "hub_offline"
                self.health.state = self._state
                for node in self._nodes.values():
                    self._set_online(node, self._bridge_online)
            return
        nid = t.parse_state_topic(topic)
        if nid is not None:
            if not retain:
                self._on_state(nid, payload)
            return
        parsed_disc = t.parse_discovery_topic(topic)
        if parsed_disc is not None:
            self._on_discovery(topic, payload, parsed=parsed_disc)
    def _on_discovery(
        self, topic: str, payload: bytes, *, parsed: tuple[str, str, str] | None = None
    ) -> None:
        if not payload:  # HA convention: empty retained payload removes the entity
            if parsed is None:
                parsed = self._topics.parse_discovery_topic(topic)
            node = self._nodes.get(parsed[1]) if parsed else None
            if node and parsed:
                node.keys.discard(parsed[2])
                if not node.keys:
                    for siid, piid in node.last:
                        self._prop_lru.pop((node.nid, siid, piid), None)
                    del self._nodes[node.nid]
                self._schedule_devices()
            return
        entry = P.parse_discovery(self._topics, topic, payload, parsed=parsed)
        if entry is None:
            return
        try:
            node = self._node(entry.nid)
        except KeyError:
            return
        node.keys.add(entry.key)
        node.pdid = entry.pdid or node.pdid
        node.name = entry.name or node.name
        node.model = entry.model or node.model
        node.room = entry.suggested_area or node.room
        if entry.writable or entry.key == "event" or P._PROP_KEY_RE.fullmatch(entry.key):
            node.mesh = True
        if node.online is None:
            self._set_online(node, self._bridge_online is not False)
        self._schedule_devices()
