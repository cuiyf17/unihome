# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mqtt_transport' == '__init__' else _il.import_module('.mqtt_transport', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _CloudMqttTransportSplitMixin2:
    __slots__ = ()

    async def _watch_impl(
        self,
        raw_dids: list[str],
        *,
        expected_versions: Mapping[str, int] | None = None,
    ) -> None:
        def _is_stale(d: str) -> bool:
            if d not in self._known_dids or d in self._excluded:
                return True
            if expected_versions is not None and self._intent_ver.get(d, 0) != expected_versions.get(d, 0):
                return True
            return False

        try:
            async with self._watch_lock:
                did_list = [
                    did
                    for did in dict.fromkeys(raw_dids)
                    if not _is_stale(did) and did not in self._watched
                ]
                if not did_list:
                    return
                batch_dids: list[str] = []
                new_subs: dict[str, int] = {}
                add_sub = getattr(self.client, "add_subscription", None)
                if callable(add_sub):
                    for did in did_list:
                        batch_dids.append(did)
                        for t in device_topics(did):
                            add_sub(t, qos=1)
                            if t not in self._confirmed_topics:
                                new_subs[t] = 1
                    if batch_dids:
                        if self.client.connected:
                            refused: set[str] = set()
                            if new_subs:
                                try:
                                    codes = await self.client.subscribe_many(new_subs)
                                except Exception as exc:
                                    stale_topics = [
                                        t
                                        for d in batch_dids
                                        if _is_stale(d)
                                        for t in device_topics(d)
                                    ]
                                    if stale_topics:
                                        self._drop_client_subs(stale_topics)
                                    _LOG.debug(
                                        "cloud mqtt: batch subscribe deferred to reconnect (%s)",
                                        type(exc).__name__,
                                    )
                                    codes = None
                                    failed_sub = True
                                else:
                                    failed_sub = False
                                if not failed_sub:
                                    active_batch = [d for d in batch_dids if not _is_stale(d)]
                                    refused = self._apply_suback_results(
                                        active_batch, new_subs.keys(), codes
                                    )
                            else:
                                active_batch = [d for d in batch_dids if not _is_stale(d)]
                                refused = self._apply_suback_results(active_batch, (), [])
                            dropped = [d for d in batch_dids if _is_stale(d)]
                            if dropped:
                                drop_topics: list[str] = []
                                for d in dropped:
                                    self._watched.discard(d)
                                    d_topics = device_topics(d)
                                    self._confirmed_topics.difference_update(d_topics)
                                    self._drop_client_subs(d_topics)
                                    drop_topics.extend(t for t in d_topics if t not in refused)
                                if drop_topics:
                                    await self._unsubscribe_topics(list(dict.fromkeys(drop_topics)))
                        else:
                            self._watched.update(d for d in batch_dids if not _is_stale(d))
                else:
                    ref_map = getattr(self, "_refused_topics", None)
                    for did in did_list:
                        if _is_stale(did):
                            continue
                        d_refused: list[str] = []
                        d_topics = device_topics(did)
                        for t in d_topics:
                            rc = await self.client.subscribe(t, qos=1)
                            if isinstance(rc, int) and rc >= 0x80:
                                d_refused.append(t)
                            elif rc is None or (isinstance(rc, int) and 0 <= rc < 0x80):
                                self._confirmed_topics.add(t)
                            else:
                                d_refused.append(t)
                        if d_refused:
                            self._watched.discard(did)
                            self._confirmed_topics.difference_update(d_refused)
                            self._drop_client_subs(d_refused)
                            self._record_refused(did, d_refused)
                            if did in self._refused_retry_at or len(self._refused_retry_at) < 4096:
                                self._refused_retry_at[did] = time.monotonic() + _REFUSED_RETRY_S
                        elif not _is_stale(did):
                            if ref_map is not None:
                                ref_map.pop(did, None)
                            self._refused_retry_at.pop(did, None)
                            self._watched.add(did)
                        else:
                            self._watched.discard(did)
                            self._confirmed_topics.difference_update(d_topics)
                            self._drop_client_subs(d_topics)
                            await self._unsubscribe_topics(d_topics)
        finally:
            self._pending_watch.difference_update(raw_dids)
        self._sync_native_prop_diff()
    async def unwatch(self, did: str) -> None:
        self._bump_intent(did)
        self._known_dids.discard(did)
        self._pending_watch.discard(did)
        self._refused_retry_at.pop(did, None)
        if did not in self._unwatched_dids and len(self._unwatched_dids) >= _MAX_UNWATCHED_DIDS:
            self._unwatched_dids.discard(next(iter(self._unwatched_dids)))
        self._unwatched_dids.add(did)
        ref_map = getattr(self, "_refused_topics", None)
        if ref_map is not None:
            ref_map.pop(did, None)
        self._clear_push_state(did)
        self._sync_native_prop_diff()
        async with self._watch_lock:
            rel = self._topics_to_release(did)
            self._watched.discard(did)
            d_topics = device_topics(did)
            self._confirmed_topics.difference_update(d_topics)
            self._drop_client_subs(d_topics)
            if rel:
                await self._unsubscribe_topics(rel)
    @property
    def watched(self) -> frozenset[str]:
        return frozenset(self._watched)
    # ---- push decode ----
    @staticmethod
    def _parse_int(v: Any) -> int:
        out = coerce_int(v)
        if out is None:
            raise ValueError("invalid int")
        return out
    def _on_message(self, topic: str, payload: bytes, qos: int, retain: bool) -> None:
        if not topic.startswith("device/"):
            return
        parts = topic.split("/")
        if len(parts) < 3:
            return
        kind = parts[2]
        if kind == "up":
            if len(parts) < 4 or parts[3] not in ("properties_changed", "event_occured"):
                return
        elif kind != "state":
            return
        did = parts[1]
        if did in self._excluded or did in self._unwatched_dids:
            return
        try:
            msg = loads(payload) if payload else {}
        except ValueError:
            _LOG.debug("cloud mqtt: undecodable payload on %s", topic)
            return
        if kind == "state":
            if not isinstance(msg, dict):
                return
            self._state(did, msg)
            return
        params = msg.get("params", msg) if isinstance(msg, dict) else msg
        try:
            if kind == "up" and parts[3] == "properties_changed":
                siid = self._parse_int(parts[4]) if len(parts) >= 5 else None
                piid = self._parse_int(parts[5]) if len(parts) >= 6 else None
                self._prop(did, siid, piid, params)
            elif kind == "up":
                siid = self._parse_int(parts[4]) if len(parts) >= 5 else None
                eiid = self._parse_int(parts[5]) if len(parts) >= 6 else None
                self._event(did, siid, eiid, params)
        except (TypeError, ValueError, KeyError, OverflowError):   # OverflowError: ids of Infinity
            _LOG.debug("cloud mqtt: bad message on %s", topic)
    def _resolve_item_target(
        self, did: str, siid: int | None, iid: int | None, iid_key: str, item: dict[str, Any]
    ) -> tuple[str, int, int] | None:
        raw_did = item.get("did")
        if raw_did is None or raw_did == "":
            item_did = did
        elif isinstance(raw_did, (bool, list, dict)):
            return None
        else:
            item_did = str(raw_did)
        if item_did in self._excluded or item_did in self._unwatched_dids:
            return None
        raw_siid = item.get("siid")
        raw_iid = item.get(iid_key)
        return (
            item_did,
            self._parse_int(siid if raw_siid is None else raw_siid),
            self._parse_int(iid if raw_iid is None else raw_iid),
        )
    def _record_pushed(self, did: str, siid: int, piid: int) -> None:
        self._pushed_dids.add(did)
        keys = self._pushed_keys.get(did)
        if keys is None:
            if len(self._pushed_keys) < 8192:
                self._pushed_keys[did] = {(siid, piid)}
        elif len(keys) < 256:
            keys.add((siid, piid))
    def _prop(self, did: str, siid: int | None, piid: int | None, params: Any) -> None:
        if siid is not None and piid is not None and params is not None and not isinstance(params, (dict, list)):
            if did not in self._excluded:
                self._note_live_traffic(did)
                self._record_pushed(did, siid, piid)
                if not should_emit_prop(
                    self._prop_diff,
                    did,
                    siid,
                    piid,
                    params,
                    model=self._device_models.get(did),
                    allow_none=False,
                ):
                    if _LOG.isEnabledFor(logging.DEBUG):
                        _LOG.debug("cloud mqtt prop dedup %s %d:%d=%r", did, siid, piid, params)
                    return
                if _LOG.isEnabledFor(logging.DEBUG):
                    _LOG.debug("cloud mqtt prop %s %d:%d=%r", did, siid, piid, params)
                self.bus.publish(topics.PROP, PropValue(PropKey(did, siid, piid), params, source=self.kind))
            return
        items = params if isinstance(params, list) else (params,)
        for item in items:
            if not isinstance(item, dict) or "value" not in item:
                continue
            try:
                target = self._resolve_item_target(did, siid, piid, "piid", item)
            except (TypeError, ValueError, KeyError, OverflowError):
                continue
            if target is None:
                continue
            item_did, item_siid, item_piid = target
            self._note_live_traffic(item_did)
            self._record_pushed(item_did, item_siid, item_piid)
            val = item["value"]
            if not should_emit_prop(
                self._prop_diff,
                item_did,
                item_siid,
                item_piid,
                val,
                model=self._device_models.get(item_did),
                allow_none=True,
            ):
                if _LOG.isEnabledFor(logging.DEBUG):
                    _LOG.debug("cloud mqtt prop dedup %s %d:%d=%r", item_did, item_siid, item_piid, val)
                continue
            if _LOG.isEnabledFor(logging.DEBUG):
                _LOG.debug("cloud mqtt prop %s %d:%d=%r", item_did, item_siid, item_piid, val)
            self.bus.publish(topics.PROP, PropValue(
                PropKey(item_did, item_siid, item_piid),
                val, source=self.kind))
    def _event(self, did: str, siid: int | None, eiid: int | None, params: Any) -> None:
        items = params if isinstance(params, list) else (params,)
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                target = self._resolve_item_target(did, siid, eiid, "eiid", item)
            except (TypeError, ValueError, KeyError, OverflowError):
                continue
            if target is None:
                continue
            ev_did, ev_siid, ev_eiid = target
            args = item.get("arguments", item.get("args", []))
            self._note_live_traffic(ev_did)
            self._pushed_dids.add(ev_did)
            self.bus.publish(topics.EVENT, Event(
                did=ev_did, siid=ev_siid, eiid=ev_eiid,
                args=[a for a in args if isinstance(a, dict)] if isinstance(args, list) else [],
                source=self.kind))
    def _state(self, did: str, msg: dict[str, Any]) -> None:
        ev = str(msg.get("event", "")).lower()
        if ev in ("online", "offline"):
            online = ev == "online"
            if online:
                self._explicit_offline_dids.discard(did)
                self._disconnect_offline_dids.discard(did)
                self._online_dids.add(did)
                if len(self._confirmed_online_dids) >= 8192 and did not in self._confirmed_online_dids:
                    self._confirmed_online_dids.clear()
                self._confirmed_online_dids[did] = time.monotonic()
            else:
                self._online_dids.discard(did)
                self._disconnect_offline_dids.discard(did)
                self._confirmed_online_dids.pop(did, None)
                self._explicit_offline_dids.add(did)
            self.bus.publish(topics.AVAILABILITY, topics.AvailEvent(did, online, self.kind, origin=self))
    # ---- Transport contract: push only ----
    async def list_devices(self) -> list[DeviceInfo]:
        if self.device_source is not None:
            return await self.device_source.list_devices()
        return []
    def can_reach(self, did: str) -> bool:
        return False  # no request/response path; push only
    async def get_props(self, keys: Iterable[PropKey]) -> list[PropValue]:
        raise NotSupported("cloud MQTT is push only")
    async def set_props(self, values: Iterable[PropValue]) -> list[PropValue]:
        raise NotSupported("cloud MQTT is push only")
    async def call_action(self, call: ActionCall) -> dict:
        raise NotSupported("cloud MQTT is push only")
