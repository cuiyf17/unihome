# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mqtt_transport' == '__init__' else _il.import_module('.mqtt_transport', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _CloudMqttTransportSplitMixin1:
    __slots__ = ()

    def _on_ping_rtt(self, rtt_ms: float) -> None:
        self._record_rtt(rtt_ms)
    @property
    def supports_push(self) -> bool:
        return True
    def has_push(self, did: str) -> bool:
        return bool(self.health.connected and did in self._watched)
    def _record_refused(self, did: str, refused_list: Iterable[str]) -> None:
        topics = [t for t in refused_list if t]
        if not topics:
            return
        ref_map = getattr(self, "_refused_topics", None)
        if ref_map is None:
            ref_map = self._refused_topics = {}
        counts = getattr(self, "_refused_counts", None)
        if counts is None:
            counts = self._refused_counts = {}
        bucket = ref_map.get(did)
        if bucket is None and len(ref_map) < 4096:
            bucket = ref_map[did] = set()
        for t in topics:
            if bucket is not None and len(bucket) < 16:
                bucket.add(t)
            kind = _topic_kind(t)
            counts[kind] = counts.get(kind, 0) + 1
        _LOG.debug(
            "cloud mqtt: broker refused %s for %s",
            ", ".join(_topic_kind(t) for t in topics),
            did,
        )
    def diagnostic_stats(self) -> dict[str, Any]:
        """Return bounded in-memory MQTT subscription and push coverage counts."""
        ref_map = getattr(self, "_refused_topics", None) or {}
        counts = getattr(self, "_refused_counts", None) or {}
        core_dids = sorted(
            did for did, ts in ref_map.items() if any(not t.endswith("/state/#") for t in ts)
        )[:64]
        return {
            "connected": bool(getattr(getattr(self, "health", None), "connected", False)),
            "known_dids": len(getattr(self, "_known_dids", ())),
            "watched_dids": len(getattr(self, "_watched", ())),
            "pushed_dids": len(getattr(self, "_pushed_dids", ())),
            "pushed_keys_total": sum(
                len(v) for v in (getattr(self, "_pushed_keys", None) or {}).values()
            ),
            "refused_dids": len(ref_map),
            "refused_by_topic": dict(counts),
            "refused_core_dids": core_dids,
        }
    def has_verified_push(self, did: str) -> bool:
        """Return True only when connected, watched, and at least one live push was observed."""
        return bool(self.health.connected and did in self._watched and did in self._pushed_dids)
    def has_pushed_key(self, did: str, siid: int, piid: int) -> bool:
        """Return True when connected, watched, and *(siid, piid)* was pushed."""
        return bool(
            self.health.connected
            and did in self._watched
            and (siid, piid) in self._pushed_keys.get(did, ())
        )
    def push_dids(self) -> set[str]:
        return set(self._watched)
    def _pause_auth_reconnect(self) -> None:
        self._auth_paused = True
        if hasattr(self.client, "reconnect"):
            self.client.reconnect = False
    # ---- auth ----
    async def update_oauth(self, oauth: OAuthClient | None) -> None:
        """Hot-swap or retire the OAuth session handle in place across reauth."""
        if oauth is None:
            self.oauth = None
            self._last_token = None
            self._force_refresh = False
            self._auth_paused = False
            self._auth_retried_once = False
            if not self._stopped:
                await self.stop()
            return
        if oauth is self.oauth and not self._auth_paused:
            return
        was_running = not self._stopped
        self.oauth = oauth
        self._last_token = None
        self._force_refresh = False
        self._auth_paused = False
        self._auth_retried_once = False
        if hasattr(self.client, "reconnect"):
            self.client.reconnect = self._want_reconnect
        if was_running:
            self._pushed_dids.clear()
            self._pushed_keys.clear()
            self._prop_diff.clear()
            sess = getattr(self.client, "session", None)
            clear_fn: Any = getattr(sess, "clear_prop_diff", None)
            if callable(clear_fn):
                clear_fn()
            await self.client.stop()
            await self.client.start()
    async def _credentials(self) -> tuple[str | None, str | None]:
        force, self._force_refresh = self._force_refresh, False
        oauth = self.oauth
        if oauth is None:
            raise ConnectionError("cloud token unavailable")
        if not self._stopped and not self.health.connected:
            self.health.state = "connecting"      # a new connect attempt is starting
        try:
            if force and isinstance(oauth, OAuthClient) and self._last_token is not None:
                token = await oauth.access_token(force_refresh=True, failed_token=self._last_token)
            else:
                token = await oauth.access_token(force_refresh=force)
        except AuthError as e:
            self._record_error(e, count=False)
            if self.oauth is oauth:
                self._pause_auth_reconnect()
                if callable(self._on_auth_error):
                    try:
                        self._on_auth_error(e)
                    except Exception:
                        _LOG.debug("cloud mqtt auth error callback failed", exc_info=True)
            raise ConnectionError("cloud token unavailable") from e
        except TransportError as e:
            self._force_refresh = self._force_refresh or force
            self._record_error(e, count=False)
            raise ConnectionError("cloud token unavailable") from e
        self._last_token = token
        return oauth.client_id, token
    def _on_auth_failed(self) -> None:
        self._record_error("broker rejected credentials")
        self._force_refresh = True
        if not self._auth_retried_once:
            self._auth_retried_once = True
            backoff = getattr(self.client, "backoff", None)
            reset = getattr(backoff, "reset", None)
            if callable(reset):
                reset()
    def _sync_native_prop_diff(self) -> None:
        sess = getattr(self.client, "session", None)
        setter = getattr(sess, "set_prop_diff", None)
        if not callable(setter):
            return
        eligible = [
            did
            for did in self._known_dids
            if did not in self._excluded
            and (model := self._device_models.get(did))
            and not is_presence_model(model)
        ]
        mode = "off" if _LOG.isEnabledFor(logging.DEBUG) else "cloud_mqtt"
        setter(mode, eligible_dids=eligible, excluded_dids=self._excluded)
    def _apply_suback_results(
        self,
        did_list: Iterable[str],
        sent_topics: Iterable[str],
        codes: Any,
    ) -> set[str]:
        sent_list = list(sent_topics)
        refused: set[str] = set()
        if codes is None:
            self._confirmed_topics.update(sent_list)
        elif isinstance(codes, (list, tuple)):
            for idx, topic in enumerate(sent_list):
                code = codes[idx] if idx < len(codes) else None
                if isinstance(code, int) and 0 <= code < 0x80:
                    self._confirmed_topics.add(topic)
                else:
                    refused.add(topic)
        else:
            refused.update(sent_list)
        if refused:
            self._confirmed_topics.difference_update(refused)
            self._drop_client_subs(list(refused))

        ref_map = getattr(self, "_refused_topics", None)
        retry_map = getattr(self, "_refused_retry_at", None)
        now = time.monotonic()
        for did in did_list:
            if did not in self._known_dids or did in self._excluded:
                self._watched.discard(did)
                continue
            d_topics = device_topics(did)
            d_refused = [t for t in d_topics if t in refused]
            if d_refused:
                self._watched.discard(did)
                self._record_refused(did, d_refused)
                if isinstance(retry_map, dict) and (did in retry_map or len(retry_map) < 4096):
                    retry_map[did] = now + _REFUSED_RETRY_S
            elif all(t in self._confirmed_topics for t in d_topics):
                if ref_map is not None:
                    ref_map.pop(did, None)
                if isinstance(retry_map, dict):
                    retry_map.pop(did, None)
                self._watched.add(did)
            else:
                self._watched.discard(did)
        return refused
    def _clear_push_state(self, did: str, *, clear_native: bool = True) -> None:
        self._pushed_dids.discard(did)
        keys = self._pushed_keys.pop(did, None)
        inv_dev = getattr(self._prop_diff, "invalidate_device", None)
        if callable(inv_dev):
            inv_dev(did)
        elif keys:
            for siid, piid in keys:
                self._prop_diff.invalidate_key(did, siid, piid)
        sess = getattr(self.client, "session", None)
        if keys:
            inv = getattr(sess, "invalidate_prop", None)
            if callable(inv):
                for siid, piid in keys:
                    inv(did, siid, piid)
        clear_fn: Any = getattr(sess, "clear_prop_diff", None)
        if clear_native and callable(clear_fn):
            clear_fn()
    def _topics_to_release(self, did: str) -> list[str]:
        d_topics = device_topics(did)
        if did in self._watched:
            return d_topics
        subs = getattr(self.client, "_subs", None)
        sub_map = subs if isinstance(subs, dict) else ()
        return [t for t in d_topics if t in self._confirmed_topics or t in sub_map]
    def _bump_intent(self, did: str) -> int:
        ver = self._intent_ver.get(did, 0) + 1
        self._intent_ver[did] = ver
        return ver
    def _on_connect(self) -> None:
        self._auth_paused = False
        self._auth_retried_once = False
        ref_map = getattr(self, "_refused_topics", None)
        if ref_map is not None:
            ref_map.clear()
        now_mono = time.monotonic()
        retry_map = getattr(self, "_refused_retry_at", None)
        if isinstance(retry_map, dict):
            for rd, ts in list(retry_map.items()):
                if ts <= now_mono:
                    retry_map.pop(rd, None)
        self._confirmed_topics.clear()
        restore_res = getattr(self.client, "last_restore_results", None)
        if isinstance(restore_res, dict):
            with contextlib.suppress(Exception):
                self.client.last_restore_results = None
            self._watched.clear()
            self._apply_suback_results(
                self._known_dids - self._excluded,
                restore_res.keys(),
                list(restore_res.values()),
            )
        else:
            subs = getattr(self.client, "_subs", None)
            if isinstance(subs, dict):
                for did in list(self._known_dids - self._excluded):
                    d_topics = device_topics(did)
                    if all(t in subs for t in d_topics):
                        self._confirmed_topics.update(d_topics)
                        self._watched.add(did)
                    else:
                        self._watched.discard(did)
        ref_dids = ref_map if isinstance(ref_map, dict) else {}
        missing_dids = [
            did
            for did in sorted(self._known_dids - self._excluded)
            if did not in self._watched
            and did not in ref_dids
            and did not in self._pending_watch
            and now_mono >= self._refused_retry_at.get(did, 0.0)
            and any(t not in self._confirmed_topics for t in device_topics(did))
        ]
        if missing_dids:
            self._schedule_watch(
                missing_dids,
                expected_versions={d: self._intent_ver.get(d, 0) for d in missing_dids},
            )
        self._sync_native_prop_diff()
        record_connected(self.health, state="connected")
    def is_device_confirmed_online(self, did: str) -> bool:
        """Return True while connected and *did* had live MQTT push/online within TTL."""
        if not self.health.connected:
            return False
        ts = self._confirmed_online_dids.get(did)
        return ts is not None and (time.monotonic() - ts) < _CONFIRMED_ONLINE_TTL_S
    def is_device_offline_authoritative(self, did: str) -> bool:
        """Return True only when connected and the broker explicitly reported *did* offline."""
        return bool(self.health.connected) and did in self._explicit_offline_dids
    def _note_live_traffic(self, did: str) -> None:
        if not did or did in self._excluded:
            return
        was_confirmed = self.is_device_confirmed_online(did)
        if len(self._confirmed_online_dids) >= 8192 and did not in self._confirmed_online_dids:
            self._confirmed_online_dids.clear()
        self._confirmed_online_dids[did] = time.monotonic()
        is_stateless = did.startswith(("blt.", "proxy."))
        if (
            did in self._explicit_offline_dids
            or did in self._disconnect_offline_dids
            or (is_stateless and (not was_confirmed or did not in self._online_dids))
        ):
            self._explicit_offline_dids.discard(did)
            self._disconnect_offline_dids.discard(did)
            self._online_dids.add(did)
            self.bus.publish(topics.AVAILABILITY, topics.AvailEvent(did, True, self.kind, origin=self))
    def _mark_all_offline(self) -> None:
        self._confirmed_online_dids.clear()
        if not self._online_dids:
            return
        dids = list(self._online_dids)
        self._online_dids.clear()
        self._disconnect_offline_dids.update(dids)
        for did in dids:
            self.bus.publish(topics.AVAILABILITY, topics.AvailEvent(did, False, self.kind, origin=self))
    def _on_disconnect(self, err: BaseException | None) -> None:
        was_connected = bool(self.health.connected)
        self.health.connected = False
        self._confirmed_topics.clear()
        self._pushed_dids.clear()
        self._pushed_keys.clear()
        self._prop_diff.clear()
        self._mark_all_offline()
        sess = getattr(self.client, "session", None)
        clear_fn: Any = getattr(sess, "clear_prop_diff", None)
        if callable(clear_fn):
            clear_fn()
        # The client reconnects on its own with a bounded backoff. Until stop() the path is
        # trying, not idle (unless paused on dead refresh token awaiting reauth).
        self.health.state = "idle" if self._stopped else ("error" if self._auth_paused else "connecting")
        if err is not None:
            if getattr(err, "code", None) == _RC_SESSION_TAKEN_OVER:
                self.client_uuid = secrets.token_hex(16)
                self.client.client_id = f"ha.{self.client_uuid}"
                _LOG.warning(
                    "cloud mqtt session taken over (rc=0x8e); rotated client_id for next reconnect"
                )
            routine_rotation = was_connected and (
                isinstance(err, EOFError) or getattr(err, "code", None) == _RC_SESSION_TAKEN_OVER
            )
            self._record_error(err, count=not routine_rotation)       # type and message: the panel and the log show why
    def _on_bus_prop(self, pv: Any) -> None:
        if isinstance(pv, PropValue) and pv.code == 0 and pv.source is not self.kind:
            self._prop_diff.invalidate_key(pv.key.did, pv.key.siid, pv.key.piid)
            sess = getattr(self.client, "session", None)
            inv = getattr(sess, "invalidate_prop", None)
            if callable(inv):
                inv(pv.key.did, pv.key.siid, pv.key.piid)
    def _on_bus_devices(self, payload: Any) -> None:
        parsed = parse_devices_bus_payload(payload)
        if parsed is None:
            return
        _src, infos = parsed
        dids: list[str] = []
        seen: set[str] = set()
        for d in infos:
            did = getattr(d, "did", None)
            if not did or not isinstance(did, str) or not _is_cloud_watchable_did(did):
                continue
            model = getattr(d, "model", None)
            if isinstance(model, str) and model:
                self._device_models[did] = model
            if did not in self._known_dids:
                self._bump_intent(did)
            self._known_dids.add(did)
            self._unwatched_dids.discard(did)
            if time.monotonic() < self._refused_retry_at.get(did, 0.0):
                continue
            if (
                did in seen
                or did in self._excluded
                or did in self._watched
                or did in self._pending_watch
            ):
                continue
            seen.add(did)
            dids.append(did)
        if getattr(self.client, "connected", False):
            self._sync_native_prop_diff()
        if not dids:
            return
        self._schedule_watch(
            dids,
            expected_versions={d: self._intent_ver.get(d, 0) for d in dids},
        )
    def _schedule_watch(
        self,
        dids: list[str],
        *,
        expected_versions: Mapping[str, int] | None = None,
    ) -> None:
        if not dids or self._stopped:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        def _on_watch_done(t: asyncio.Task[Any]) -> None:
            self._watch_tasks.discard(t)
            if not t.cancelled():
                exc = t.exception()
                if exc is not None:
                    _LOG.debug("cloud mqtt: background watch failed: %s", exc)

        self._pending_watch.update(dids)
        task = loop.create_task(self._watch_impl(dids, expected_versions=expected_versions))
        self._watch_tasks.add(task)
        task.add_done_callback(_on_watch_done)
    # ---- lifecycle ----
    async def start(self) -> None:
        if self._start_task is not None and not self._start_task.done():
            await asyncio.shield(self._start_task)
            return
        self._stopped = False
        self._auth_paused = False
        self._auth_retried_once = False
        if hasattr(self.client, "reconnect"):
            self.client.reconnect = self._want_reconnect
        task = asyncio.create_task(self._start())
        self._start_task = task
        try:
            await task
        except BaseException:
            # Stop any started client (connect/rx/ping tasks and socket) on failed or cancelled start.
            await finish_cleanup(self.stop())
            raise
        finally:
            if self._start_task is task:
                self._start_task = None
    async def _start(self) -> None:
        if self._need_default_ssl and getattr(self.client, "ssl", None) is None:
            if isinstance(self.client, _BaseMqttClient) and can_use_native_mqtt():
                self.client._native_tls = "system"
                self.client._ssl_factory = lambda: asyncio.to_thread(_ssl.create_default_context)
            else:
                self.client.ssl = await asyncio.to_thread(_ssl.create_default_context)
        if self._unsub_devices is None:
            self._unsub_devices = self.bus.subscribe(topics.DEVICES, self._on_bus_devices)
        if self._unsub_prop is None:
            self._unsub_prop = self.bus.subscribe(topics.PROP, self._on_bus_prop)
        if self._initial_dids:
            await self.watch(self._initial_dids)
        self.health.state = "connecting"
        await self.client.start()
        if self.device_source is not None:
            try:
                devs = await self.device_source.list_devices()
            except TransportError as e:
                self.health.last_error = str(e)[:200]
            else:
                for d in devs:
                    did = getattr(d, "did", None)
                    model = getattr(d, "model", None)
                    if isinstance(did, str) and did and isinstance(model, str) and model:
                        self._device_models[did] = model
                await self.watch(d.did for d in devs)
                self._sync_native_prop_diff()
    async def stop(self) -> None:
        self._stopped = True
        self._mark_all_offline()
        if self._unsub_devices is not None:
            self._unsub_devices()
            self._unsub_devices = None
        if self._unsub_prop is not None:
            self._unsub_prop()
            self._unsub_prop = None
        tasks = list(self._watch_tasks)
        self._watch_tasks.clear()
        if self._start_task is not None and self._start_task is not asyncio.current_task():
            tasks.append(self._start_task)
        self._start_task = None
        await cancel_tasks(tasks, exclude_current=False)
        self._pending_watch.clear()
        self._confirmed_topics.clear()
        self._refused_retry_at.clear()
        self._unwatched_dids.clear()
        self._pushed_dids.clear()
        self._pushed_keys.clear()
        ref_map = getattr(self, "_refused_topics", None)
        if ref_map is not None:
            ref_map.clear()
        counts = getattr(self, "_refused_counts", None)
        if counts is not None:
            counts.clear()
        self._prop_diff.clear()
        sess = getattr(self.client, "session", None)
        clear_fn: Any = getattr(sess, "clear_prop_diff", None)
        if callable(clear_fn):
            clear_fn()
        await self.client.stop()
        self.health.connected = False
        self.health.state = "idle"
    async def set_excluded(self, excluded: Iterable[str]) -> None:
        """Unsubscribe excluded DIDs and re-watch any newly included DIDs."""
        prev_excluded = set(self._excluded)
        self._excluded = normalize_excluded(excluded)
        newly_excluded = self._excluded - prev_excluded
        ref_map = getattr(self, "_refused_topics", None)
        for d in self._excluded:
            if ref_map is not None:
                ref_map.pop(d, None)
            self._refused_retry_at.pop(d, None)
            if d in newly_excluded or d in self._pushed_dids or d in self._pushed_keys:
                self._clear_push_state(d, clear_native=False)
        for d in prev_excluded - self._excluded:
            self._refused_retry_at.pop(d, None)
        if newly_excluded:
            sess = getattr(self.client, "session", None)
            clear_fn: Any = getattr(sess, "clear_prop_diff", None)
            if callable(clear_fn):
                clear_fn()
        async with self._watch_lock:
            topics_to_unsub: list[str] = []
            for d in self._excluded:
                rel = self._topics_to_release(d)
                self._pending_watch.discard(d)
                self._watched.discard(d)
                d_topics = device_topics(d)
                self._confirmed_topics.difference_update(d_topics)
                self._drop_client_subs(d_topics)
                if rel:
                    topics_to_unsub.extend(rel)
            if topics_to_unsub:
                await self._unsubscribe_topics(list(dict.fromkeys(topics_to_unsub)))
            now_mono = time.monotonic()
            add_back = sorted(
                d for d in self._known_dids
                if d not in self._excluded
                and d not in self._watched
                and d not in self._pending_watch
                and now_mono >= self._refused_retry_at.get(d, 0.0)
            )
        if add_back:
            await self.watch(add_back)
        self._sync_native_prop_diff()
    async def _unsubscribe_topics(self, topic_list: list[str]) -> None:
        if not topic_list:
            return
        unsub_many = getattr(self.client, "unsubscribe_many", None)
        if callable(unsub_many) and inspect.iscoroutinefunction(unsub_many):
            try:
                await unsub_many(topic_list)
                return
            except Exception as exc:
                _LOG.debug("cloud mqtt: batch unsubscribe failed (%s)", type(exc).__name__)
        for t in topic_list:
            try:
                await self.client.unsubscribe(t)
            except Exception as exc:
                _LOG.debug("cloud mqtt: unsubscribe failed (%s)", type(exc).__name__)
    def _drop_client_subs(self, topic_list: list[str]) -> None:
        subs = getattr(self.client, "_subs", None)
        if isinstance(subs, dict):
            for t in topic_list:
                subs.pop(t, None)
    async def watch(self, dids: Iterable[str]) -> None:
        raw_dids = [did for did in dids if _is_cloud_watchable_did(did)]
        expected_versions: dict[str, int] = {}
        for did in dict.fromkeys(raw_dids):
            self._known_dids.add(did)
            self._unwatched_dids.discard(did)
            expected_versions[did] = self._bump_intent(did)
        await self._watch_impl(raw_dids, expected_versions=expected_versions)
