"""CLOUD_MQTT transport: Xiaomi cloud push (property changes, events, online state).

Push only. Control requests raise :class:`NotSupported`, so the router moves on
to CLOUD_HTTP. Authentication uses the OAuth access token as MQTT password; a
rejected CONNACK forces a token refresh before the next reconnect.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import secrets
import ssl as _ssl
from collections.abc import Callable, Iterable
from typing import Any

from unihome.core import bus as topics
from unihome.core.bus import EventBus
from unihome.core.native import get_native_core
from unihome.core.types import ActionCall, DeviceInfo, Event, PropKey, PropValue, TransportKind
from unihome.net.engine import cancel_tasks, finish_cleanup, record_connected
from unihome.net.jsonwire import loads
from unihome.net.mqtt import MqttClient as _BaseMqttClient, can_use_native_mqtt
from unihome.transports._common import (
    coerce_int,
    is_presence_model,
    normalize_excluded,
    parse_devices_bus_payload,
    should_emit_prop,
)
from unihome.transports.base import NotSupported, Transport, TransportError
from unihome.transports.cloud.api import AuthError, is_ghost_cloud_did
from unihome.transports.cloud.mqtt_client import MqttClient
from unihome.transports.cloud.oauth import OAuthClient
from unihome.transports.cloud.regions import CloudEndpoints

_LOG = logging.getLogger(__name__)
_PROP_DIFF_CACHE_CLS = get_native_core().PropDiffCache

_NON_CLOUD_DID_PREFIXES = (
    "xh_", "gwroot:", "aqara:", "esphome:", "haier:", "miwifi.",
    "homeconnect:", "zhonghong:", "tuya:", "gree:", "daikin:", "broadlink:",
    "midea:", "shelly:", "tplink:", "wiz:", "yeelight:", "hue:",
)
_RC_SESSION_TAKEN_OVER = 0x8E


def _is_cloud_watchable_did(did: str) -> bool:
    """Return True if ``did`` is a real Xiaomi cloud DID safe for MQTT topic filters.

    Literal ``#`` is allowed only inside non-terminal DIDs (e.g. ``12345#1`` VRF sub-devices),
    while bare/leading/trailing ``#``, ``##``, ``/``, ``+``, whitespace, and NUL are rejected.
    """
    if not isinstance(did, str) or not did:
        return False
    if "\x00" in did or "/" in did or "+" in did or any(ch.isspace() for ch in did):
        return False
    if "#" in did and (did.startswith("#") or did.endswith("#") or "##" in did):
        return False
    if is_ghost_cloud_did(did):
        return False
    return not did.lower().startswith(_NON_CLOUD_DID_PREFIXES)


def _topic_kind(topic: str) -> str:
    if topic.endswith("/up/properties_changed/#"):
        return "properties_changed"
    if topic.endswith("/up/event_occured/#"):
        return "event_occured"
    if topic.endswith("/state/#"):
        return "state"
    return "other"


def device_topics(did: str) -> list[str]:
    topics = [
        f"device/{did}/up/properties_changed/#",
        f"device/{did}/up/event_occured/#",
    ]
    if not did.startswith(("proxy.", "blt.")):
        topics.append(f"device/{did}/state/#")
    return topics


class CloudMqttTransport(Transport):
    kind = TransportKind.CLOUD_MQTT

    def __init__(
        self,
        bus: EventBus,
        oauth: OAuthClient,
        *,
        endpoints: CloudEndpoints | None = None,
        device_source: Transport | None = None,
        initial_dids: Iterable[str] = (),
        client_uuid: str | None = None,
        ssl_context: _ssl.SSLContext | None = None,
        keepalive: int = 60,
        on_auth_error: Callable[[BaseException], Any] | None = None,
        client_factory: Callable[..., MqttClient] = MqttClient,
        **client_kw: Any,
    ) -> None:
        super().__init__(bus)
        self.oauth = oauth
        self.endpoints = endpoints or oauth.endpoints
        self.device_source = device_source
        self._on_auth_error = on_auth_error
        self._initial_dids: tuple[str, ...] = tuple(
            dict.fromkeys(did for d in initial_dids if d and _is_cloud_watchable_did(did := str(d)))
        )
        raw_dev_id = str(getattr(oauth, "device_id", "") or "").removeprefix("ha.")
        self.client_uuid = client_uuid or raw_dev_id or secrets.token_hex(16)
        self._force_refresh = False
        self._stopped = True
        self._want_reconnect = bool(client_kw.get("reconnect", True))
        self._auth_paused = False
        self._auth_retried_once = False
        self._last_token: str | None = None
        self._watched: set[str] = set()
        self._pushed_dids: set[str] = set()
        self._pushed_keys: dict[str, set[tuple[int, int]]] = {}
        self._refused_topics: dict[str, set[str]] = {}
        self._refused_counts: dict[str, int] = {}
        self._prop_diff = _PROP_DIFF_CACHE_CLS(32768)
        self._pending_watch: set[str] = set()
        self._known_dids: set[str] = set(self._initial_dids)
        self._device_models: dict[str, str] = {}
        self._excluded: set[str] = set()
        self._unsub_devices: Callable[[], None] | None = None
        self._unsub_prop: Callable[[], None] | None = self.bus.subscribe(topics.PROP, self._on_bus_prop)
        self._watch_lock = asyncio.Lock()
        self._watch_tasks: set[asyncio.Task[Any]] = set()
        self._start_task: asyncio.Task[None] | None = None
        self._need_default_ssl = ssl_context is None and self.endpoints.mqtt_tls
        chunk = client_kw.pop("subscribe_chunk", 48)
        version = client_kw.pop("version", 5)
        ready_after_restore = client_kw.pop("ready_after_restore", True)
        self.client = client_factory(
            self.endpoints.mqtt_host,
            self.endpoints.mqtt_port,
            client_id=f"ha.{self.client_uuid}",
            credentials=self._credentials,
            ssl=ssl_context,
            keepalive=keepalive,
            on_message=self._on_message,
            on_connect=self._on_connect,
            on_disconnect=self._on_disconnect,
            on_auth_failed=self._on_auth_failed,
            on_ping=self._on_ping_rtt,
            subscribe_chunk=chunk,
            version=version,
            ready_after_restore=ready_after_restore,
            **client_kw,
        )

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
            if callable(getattr(sess, "clear_prop_diff", None)):
                sess.clear_prop_diff()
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

    def _on_connect(self) -> None:
        self._auth_paused = False
        self._auth_retried_once = False
        ref_map = getattr(self, "_refused_topics", None)
        if ref_map is not None:
            ref_map.clear()
        subs = getattr(self.client, "_subs", None)
        if isinstance(subs, dict):
            for did in self._known_dids - self._excluded - self._watched:
                if all(t in subs for t in device_topics(did)):
                    self._watched.add(did)
        self._sync_native_prop_diff()
        record_connected(self.health, state="connected")

    def _on_disconnect(self, err: BaseException | None) -> None:
        was_connected = bool(self.health.connected)
        self.health.connected = False
        self._pushed_dids.clear()
        self._pushed_keys.clear()
        self._prop_diff.clear()
        sess = getattr(self.client, "session", None)
        if callable(getattr(sess, "clear_prop_diff", None)):
            sess.clear_prop_diff()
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
            self._known_dids.add(did)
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
        task = loop.create_task(self.watch(dids))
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
        if callable(getattr(sess, "clear_prop_diff", None)):
            sess.clear_prop_diff()
        await self.client.stop()
        self.health.connected = False
        self.health.state = "idle"

    async def set_excluded(self, excluded: Iterable[str]) -> None:
        """Unsubscribe excluded DIDs and re-watch any newly included DIDs."""
        self._excluded = normalize_excluded(excluded)
        ref_map = getattr(self, "_refused_topics", None)
        if ref_map is not None:
            for d in self._excluded:
                ref_map.pop(d, None)
        async with self._watch_lock:
            to_unwatch = [d for d in self._watched if d in self._excluded]
            if to_unwatch:
                self._pending_watch.difference_update(to_unwatch)
                self._watched.difference_update(to_unwatch)
                topics_to_unsub = [t for d in to_unwatch for t in device_topics(d)]
                await self._unsubscribe_topics(topics_to_unsub)
            add_back = sorted(
                d for d in self._known_dids
                if d not in self._excluded and d not in self._watched and d not in self._pending_watch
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
        self._known_dids.update(raw_dids)
        try:
            async with self._watch_lock:
                did_list = [
                    did
                    for did in dict.fromkeys(raw_dids)
                    if did in self._known_dids and did not in self._excluded and did not in self._watched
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
                            new_subs[t] = 1
                            add_sub(t, qos=1)
                    if batch_dids and new_subs:
                        if self.client.connected:
                            try:
                                codes = await self.client.subscribe_many(new_subs)
                            except Exception as exc:
                                stale_topics = [
                                    t
                                    for d in batch_dids
                                    if d not in self._known_dids or d in self._excluded
                                    for t in device_topics(d)
                                ]
                                if stale_topics:
                                    self._drop_client_subs(stale_topics)
                                _LOG.debug(
                                    "cloud mqtt: batch subscribe deferred to reconnect (%s)",
                                    type(exc).__name__,
                                )
                            else:
                                refused: set[str] = set()
                                if isinstance(codes, (list, tuple)) and len(codes) == len(new_subs):
                                    for t, code in zip(new_subs, codes, strict=False):
                                        if isinstance(code, int) and code >= 0x80:
                                            refused.add(t)
                                if refused:
                                    self._drop_client_subs(list(refused))
                                ref_map = getattr(self, "_refused_topics", None)
                                accepted: list[str] = []
                                for d in batch_dids:
                                    d_topics = device_topics(d)
                                    d_refused = [t for t in d_topics if t in refused]
                                    if d_refused:
                                        self._record_refused(d, d_refused)
                                        continue
                                    if ref_map is not None:
                                        ref_map.pop(d, None)
                                    if d in self._known_dids and d not in self._excluded:
                                        accepted.append(d)
                                self._watched.update(accepted)
                                dropped = [
                                    d
                                    for d in batch_dids
                                    if d not in self._known_dids or d in self._excluded
                                ]
                                if dropped:
                                    await self._unsubscribe_topics(
                                        [t for d in dropped for t in device_topics(d)]
                                    )
                        else:
                            self._watched.update(
                                d for d in batch_dids if d in self._known_dids and d not in self._excluded
                            )
                else:
                    ref_map = getattr(self, "_refused_topics", None)
                    for did in did_list:
                        if did not in self._known_dids or did in self._excluded:
                            continue
                        d_refused: list[str] = []
                        for t in device_topics(did):
                            rc = await self.client.subscribe(t, qos=1)
                            if isinstance(rc, int) and rc >= 0x80:
                                d_refused.append(t)
                        if d_refused:
                            self._drop_client_subs(d_refused)
                            self._record_refused(did, d_refused)
                        elif did in self._known_dids and did not in self._excluded:
                            if ref_map is not None:
                                ref_map.pop(did, None)
                            self._watched.add(did)
                        else:
                            await self._unsubscribe_topics(device_topics(did))
        finally:
            self._pending_watch.difference_update(raw_dids)
        self._sync_native_prop_diff()

    async def unwatch(self, did: str) -> None:
        self._known_dids.discard(did)
        self._pending_watch.discard(did)
        self._pushed_dids.discard(did)
        self._pushed_keys.pop(did, None)
        ref_map = getattr(self, "_refused_topics", None)
        if ref_map is not None:
            ref_map.pop(did, None)
        self._sync_native_prop_diff()
        async with self._watch_lock:
            if did in self._watched:
                self._watched.discard(did)
                await self._unsubscribe_topics(device_topics(did))
            else:
                self._drop_client_subs(device_topics(did))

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
        if did in self._excluded:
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
        if item_did in self._excluded:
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
            self._pushed_dids.add(ev_did)
            self.bus.publish(topics.EVENT, Event(
                did=ev_did, siid=ev_siid, eiid=ev_eiid,
                args=[a for a in args if isinstance(a, dict)] if isinstance(args, list) else [],
                source=self.kind))

    def _state(self, did: str, msg: dict[str, Any]) -> None:
        ev = str(msg.get("event", "")).lower()
        if ev in ("online", "offline"):
            self.bus.publish(topics.AVAILABILITY, topics.AvailEvent(did, ev == "online", self.kind, origin=self))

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
