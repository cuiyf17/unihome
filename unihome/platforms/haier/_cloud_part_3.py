# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'cloud' == '__init__' else _il.import_module('.cloud', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class HaierCloudWsSession:
    """Persistent Haier cloud WebSocket companion for digital-model attributes and commands."""

    __slots__ = (
        "_client_id",
        "_connected",
        "_device_ids",
        "_get_creds",
        "_hb_task",
        "_heartbeat_s",
        "_last_cloud_attrs",
        "_last_fallback_fetch_at",
        "_on_attrs",
        "_on_creds_updated",
        "_on_online",
        "_on_schema",
        "_schema_synced",
        "_send_lock",
        "_stopped",
        "_task",
        "_ws",
    )

    def __init__(
        self,
        get_creds: Callable[[], Awaitable[tuple[HaierCloudClient, HaierCredentials] | None]],
        device_ids: list[str],
        *,
        on_attrs: Callable[[str, dict[str, Any]], None] | None = None,
        on_schema: Callable[[str, list[dict[str, Any]]], None] | None = None,
        on_online: Callable[[str, bool], None] | None = None,
        on_creds_updated: Callable[[HaierCredentials], Any] | None = None,
        heartbeat_s: float = 60.0,
    ) -> None:
        self._get_creds = get_creds
        self._device_ids = list(
            dict.fromkeys(
                norm_mac_compact(d)
                for d in device_ids
                if d
            )
        )
        self._on_attrs = on_attrs
        self._on_schema = on_schema
        self._on_online = on_online
        self._on_creds_updated = on_creds_updated
        self._heartbeat_s = max(5.0, float(heartbeat_s))
        self._stopped = False
        self._connected = False
        self._ws: Any = None
        self._client_id = ""
        self._task: asyncio.Task[None] | None = None
        self._hb_task: asyncio.Task[None] | None = None
        self._send_lock = asyncio.Lock()
        self._last_cloud_attrs: dict[str, dict[str, Any]] = {}
        self._schema_synced: set[str] = set()
        self._last_fallback_fetch_at = -1e9

    @property
    def connected(self) -> bool:
        return self._connected and self._ws is not None

    def start(self) -> None:
        if not self._device_ids:
            return
        self._stopped = False
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="haier_cloud_ws")

    async def stop(self) -> None:
        self._stopped = True
        self._connected = False
        for t in (self._hb_task, self._task):
            if t is not None and not t.done():
                t.cancel()
        ws, self._ws = self._ws, None
        if ws is not None:
            with contextlib.suppress(Exception):
                await ws.close()
        for t in (self._hb_task, self._task):
            if t is not None:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await t
        self._hb_task = None
        self._task = None
        self._last_cloud_attrs.clear()
        self._schema_synced.clear()
        self._last_fallback_fetch_at = -1e9

    async def send_command(
        self,
        device_id: str,
        cmd_args: Mapping[str, Any],
        *,
        delay_seconds: int = 0,
    ) -> bool:
        """Send a ``BatchCmdReq`` command over the live cloud WebSocket."""
        ws = self._ws
        if ws is None or not self._connected or not cmd_args:
            return False
        did = norm_mac_compact(device_id)
        sn = secrets.token_hex(16)
        payload = {
            "agClientId": self._client_id or "unihome",
            "topic": "BatchCmdReq",
            "content": {
                "trace": secrets.token_hex(16),
                "sn": sn,
                "data": [
                    {
                        "sn": sn,
                        "index": 0,
                        "delaySeconds": max(0, int(delay_seconds)),
                        "subSn": f"{sn}:0",
                        "deviceId": did,
                        "cmdArgs": dict(cmd_args),
                    }
                ],
            },
        }
        async with self._send_lock:
            cur_ws = self._ws
            if cur_ws is None or not self._connected:
                return False
            await cur_ws.send_str(json.dumps(payload, separators=(",", ":")))
        return True

    def _emit_raw_attrs(self, did: str, raw_attrs: list[dict[str, Any]]) -> None:
        if self._on_attrs is None:
            return
        prev = self._last_cloud_attrs.setdefault(did, {})
        out: dict[str, Any] = {}
        for attr in raw_attrs:
            if not isinstance(attr, Mapping) or "value" not in attr:
                continue
            name = attr.get("name")
            if not name:
                continue
            key = str(name)
            val = attr["value"]
            if key not in prev or type(prev[key]) is not type(val) or prev[key] != val:
                prev[key] = val
                out[key] = val
        if out:
            with contextlib.suppress(Exception):
                self._on_attrs(did, out)

    def _handle_text(self, raw_text: str) -> None:
        try:
            msg = json.loads(raw_text)
        except ValueError:
            return
        if not isinstance(msg, Mapping) or msg.get("topic") != "GenMsgDown":
            return
        content = msg.get("content")
        if not isinstance(content, Mapping):
            return
        btype = content.get("businType")
        bdata = content.get("data")
        if not isinstance(bdata, str) or not bdata:
            return
        try:
            inner = json.loads(base64.b64decode(bdata))
        except Exception:
            return
        if not isinstance(inner, Mapping):
            return
        if btype == "DigitalModel":
            did = norm_mac_compact(str(inner.get("dev") or ""))
            args_b64 = inner.get("args")
            if not did or not isinstance(args_b64, str):
                return
            try:
                raw_json = zlib.decompress(base64.b64decode(args_b64), 16 + zlib.MAX_WBITS)
                dm = json.loads(raw_json.decode("utf-8"))
            except Exception:
                return
            attrs = dm.get("attributes") if isinstance(dm, Mapping) else None
            if isinstance(attrs, list):
                self._emit_raw_attrs(did, attrs)
        elif btype in ("DevOnlineNotify", "DevOfflineNotify"):
            online = btype == "DevOnlineNotify"
            for raw_did in inner.get("devs") or ():
                did = norm_mac_compact(str(raw_did or ""))
                if did and self._on_online is not None:
                    with contextlib.suppress(Exception):
                        self._on_online(did, online)

    async def _heartbeat_loop(self, ws: Any, cid: str) -> None:
        try:
            while not self._stopped and self._ws is ws:
                await asyncio.sleep(self._heartbeat_s)
                if self._stopped or self._ws is not ws:
                    break
                hb = {
                    "agClientId": cid,
                    "topic": "HeartBeat",
                    "content": {"sn": secrets.token_hex(16), "duration": 0},
                }
                async with self._send_lock:
                    if self._ws is ws:
                        await ws.send_str(json.dumps(hb, separators=(",", ":")))
        except asyncio.CancelledError:
            raise
        except Exception:
            with contextlib.suppress(Exception):
                await ws.close()

    async def _connect_once(self) -> bool:
        ctx = await self._get_creds()
        if ctx is None:
            return False
        client, creds = ctx
        if not creds.has_auth:
            return False
        token, upd, chg = await client.ensure_access_token(creds)
        if chg and self._on_creds_updated is not None:
            with contextlib.suppress(Exception):
                res = self._on_creds_updated(upd)
                if inspect.isawaitable(res):
                    await res
        cid = upd.client_id or f"unihome-{secrets.token_hex(8)}"
        self._client_id = cid
        dm_fetched = False

        async def _sync_digital_models(*, mark_online: bool = True) -> None:
            nonlocal dm_fetched
            dm_fetched = True
            for did in self._device_ids:
                with contextlib.suppress(Exception):
                    raw_attrs = await client.fetch_digital_model(upd, did)
                    if raw_attrs:
                        if did not in self._schema_synced:
                            self._schema_synced.add(did)
                            if self._on_schema is not None:
                                with contextlib.suppress(Exception):
                                    self._on_schema(did, raw_attrs)
                        self._emit_raw_attrs(did, raw_attrs)
                        if mark_online and self._on_online is not None:
                            with contextlib.suppress(Exception):
                                self._on_online(did, True)

        try:
            gw = await client.fetch_wss_gateway(upd)
            import aiohttp

            ws_to_cls = getattr(aiohttp, "ClientWSTimeout", None)
            ws_timeout = ws_to_cls(ws_close=15.0) if ws_to_cls is not None else 15.0
            async with client._session.ws_connect(
                f"{gw}/userag",
                params={"token": token, "agClientId": cid},
                timeout=ws_timeout,
            ) as ws:
                self._ws = ws
                self._connected = True
                await ws.send_str(
                    json.dumps(
                        {
                            "agClientId": cid,
                            "topic": "BoundDevs",
                            "content": {"devs": list(self._device_ids)},
                        },
                        separators=(",", ":"),
                    )
                )
                self._hb_task = asyncio.create_task(self._heartbeat_loop(ws, cid))
                await _sync_digital_models()
                async for msg in ws:
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        self._handle_text(msg.data)
                    elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSING, aiohttp.WSMsgType.ERROR):
                        break
        except asyncio.CancelledError:
            raise
        except Exception:
            if not dm_fetched:
                now_m = time.monotonic()
                if now_m - self._last_fallback_fetch_at >= 60.0:
                    self._last_fallback_fetch_at = now_m
                    await _sync_digital_models(mark_online=False)
            raise
        return True

    async def _run(self) -> None:
        backoff = 5.0
        try:
            while not self._stopped:
                had_auth = True
                t0 = time.monotonic()
                try:
                    had_auth = await self._connect_once()
                    if had_auth and (time.monotonic() - t0) >= 30.0:
                        backoff = 5.0
                except asyncio.CancelledError:
                    raise
                except HaierCloudError as err:
                    if err.code == "haier_auth":
                        _LOG.warning("Haier cloud WS auth failed; stopping reconnect loop: %s", err)
                        break
                    _LOG.debug("Haier cloud WS error (%s); retrying", err.code)
                except Exception as err:
                    _LOG.debug("Haier cloud WS connect error (%s); retrying", type(err).__name__)
                finally:
                    self._connected = False
                    self._ws = None
                    if self._hb_task is not None and not self._hb_task.done():
                        self._hb_task.cancel()
                        with contextlib.suppress(asyncio.CancelledError, Exception):
                            await self._hb_task
                    self._hb_task = None
                if self._stopped or not had_auth:
                    break
                await asyncio.sleep(backoff)
                backoff = min(60.0, backoff * 2.0)
        except asyncio.CancelledError:
            raise
