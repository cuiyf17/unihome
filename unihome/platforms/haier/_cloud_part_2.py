# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'cloud' == '__init__' else _il.import_module('.cloud', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class HaierCloudClient:
    """HTTP client for Haier China SmartHome tokens, device inventory, and uSDK localKey."""

    __slots__ = (
        "__dict__",
        "_refresh_cooldown_until",
        "_session",
        "account_host",
        "app_id",
        "gw_host",
        "gw_port",
        "oauth_host",
        "retries",
        "timeout",
        "uws_host",
    )

    def __init__(
        self,
        session: Any,
        *,
        account_host: str = HAIER_ZJ_HOST,
        oauth_host: str = HAIER_OAUTH_HOST,
        uws_host: str = HAIER_UWS_HOST,
        gw_host: str = CHINA_GW_HOST,
        gw_port: int = CHINA_GW_PORT,
        app_id: str = DEFAULT_APP_ID,
        timeout: float = 15.0,
        retries: int = 2,
    ) -> None:
        self._session = session
        self.account_host = account_host.rstrip("/")
        self.oauth_host = oauth_host.rstrip("/")
        self.uws_host = uws_host.rstrip("/")
        self.gw_host = gw_host
        self.gw_port = int(gw_port)
        self.app_id = app_id
        self.timeout = max(2.0, float(timeout))
        self.retries = max(1, int(retries))
        self._refresh_cooldown_until: dict[str, float] = {}

    async def _req_json(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        json_body: Mapping[str, Any] | None = None,
    ) -> Any:
        import aiohttp

        host = urlsplit(url).netloc or "haier cloud"
        connect_to = min(8.0, self.timeout)
        client_timeout = aiohttp.ClientTimeout(
            total=self.timeout,
            connect=connect_to,
            sock_connect=connect_to,
            sock_read=self.timeout,
        )
        raw = b""
        status = 0
        for attempt in range(self.retries):
            req_headers = dict(headers or {})
            if attempt > 0:
                await asyncio.sleep(0.25)
                req_headers["Connection"] = "close"
            try:
                async with asyncio.timeout(self.timeout):
                    async with self._session.request(
                        method,
                        url,
                        json=json_body,
                        headers=req_headers,
                        allow_redirects=False,
                        timeout=client_timeout,
                    ) as resp:
                        raw = await read_bounded_response(resp, _MAX_BODY_BYTES) or b""
                        status = resp.status
                        break
            except TimeoutError:
                if attempt + 1 >= self.retries:
                    raise HaierCloudError(
                        "haier_timeout",
                        f"Haier cloud request timed out ({host}; check network or proxy bypass for *.haier.net)",
                    ) from None
            except aiohttp.ClientError as err:
                if attempt + 1 >= self.retries:
                    raise HaierCloudError(
                        "haier_http",
                        f"Haier cloud unreachable ({host}): {type(err).__name__}",
                    ) from None
        if status in (401, 403):
            raise HaierCloudError("haier_auth", f"Haier auth rejected (HTTP {status})")
        if status >= 400:
            raise HaierCloudError("haier_http", f"Haier cloud returned HTTP {status}")
        if len(raw) > _MAX_BODY_BYTES:
            raise HaierCloudError("haier_bad_reply", "Haier cloud reply exceeded size cap")
        try:
            return json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            raise HaierCloudError("haier_bad_reply", "Haier cloud reply is not valid JSON") from None

    def _auth_headers(
        self,
        url: str,
        client_id: str,
        *,
        app_source: str = DEFAULT_APP_SOURCE,
        access_token: str = "",
        body_text: str = "",
    ) -> dict[str, str]:
        app_id, app_key = _app_creds(app_source, self.app_id)
        ts = str(int(time.time() * 1000))
        seq = time.strftime("%Y%m%d%H%M%S") + f"{secrets.randbelow(900000) + 100000}"
        hdr = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "appId": app_id,
            "appKey": app_key,
            "clientId": client_id,
            "timestamp": ts,
            "sequenceId": seq,
            "sign": _sign_request(app_id, app_key, ts, url, body_text),
            "timezone": "+8",
            "language": "zh-CN",
            "User-Agent": "okhttp/4.9.3",
        }
        if access_token:
            hdr["accessToken"] = access_token
        return hdr

    async def login_password(
        self,
        username: str,
        password: str,
        *,
        client_id: str = "",
        app_source: str = APP_SOURCE_APP,
    ) -> HaierCredentials:
        """Sign in with Haier account username and password."""
        user = str(username or "").strip()
        pw = str(password or "")
        if not user or not pw:
            raise HaierCloudError("haier_config", "username and password are required")
        cid = client_id.strip() or f"unihome-{secrets.token_hex(8)}"
        raw_src = str(app_source or "").strip().lower()
        src = APP_SOURCE_APP if raw_src in ("", "haier") else raw_src
        url = f"{self.account_host}/api-gw/oauthserver/account/v1/login"
        body = {"username": user, "password": pw}
        raw = await self._req_json(
            "POST",
            url,
            headers=self._auth_headers(url, cid, app_source=src, body_text=json.dumps(body)),
            json_body=body,
        )
        return _token_bundle(
            _extract_data(raw),
            fallback_client_id=cid,
            app_source=src,
            account_hint=_mask_account(user),
            username=user,
            password=pw,
        )

    async def refresh_tokens(self, creds: HaierCredentials) -> HaierCredentials:
        """Exchange ``refresh_token`` for a fresh ``access_token``."""
        if not creds.refresh_token:
            raise HaierCloudError("haier_auth", "refresh_token is missing")
        cid = creds.client_id or f"unihome-{secrets.token_hex(8)}"
        src = str(creds.app_source or DEFAULT_APP_SOURCE).strip().lower() or DEFAULT_APP_SOURCE
        if src == APP_SOURCE_OAUTH:
            url = f"{self.oauth_host}/api-gw/ha/se/account/refresh/token"
            body = {
                "refreshToken": creds.refresh_token,
                "clientId": cid,
                "grantType": "refresh_token",
            }
            headers = {
                "Connection": "keep-alive",
                "Content-Type": "application/json;charset=utf-8",
                "User-Agent": "Apache-HttpClient/4.5.14 (Java/1.8.0_442)",
                "appId": OAUTH_REFRESH_APP_ID,
                "appVersion": OAUTH_REFRESH_APP_VERSION,
                "clientId": cid,
                "Accept-Language": "zh",
                "timestamp": str(int(time.time() * 1000)),
            }
        else:
            url = f"{self.account_host}/api-gw/oauthserver/account/v1/refreshToken"
            body = {"refreshToken": creds.refresh_token}
            headers = self._auth_headers(url, cid, app_source=src, body_text=json.dumps(body))
        raw = await self._req_json("POST", url, headers=headers, json_body=body)
        return _token_bundle(
            _extract_data(raw),
            fallback_client_id=cid,
            fallback_refresh=creds.refresh_token,
            app_source=src,
            account_hint=creds.account_hint,
            username=creds.username,
            password=creds.password,
        )

    async def ensure_access_token(
        self,
        creds: HaierCredentials,
        *,
        now: float | None = None,
    ) -> tuple[str, HaierCredentials, bool]:
        """Return a valid ``access_token``, refreshing or re-logging in with saved password."""
        cur = time.time() if now is None else float(now)
        if creds.access_token and (creds.expires_at <= 0.0 or cur + TOKEN_REFRESH_MARGIN_S < creds.expires_at):
            return creds.access_token, creds, False
        cooldown_key = creds.refresh_token or creds.client_id or creds.account_hint
        if (
            creds.access_token
            and cur < creds.expires_at
            and cur < self._refresh_cooldown_until.get(cooldown_key, 0.0)
        ):
            return creds.access_token, creds, False
        if creds.refresh_token:
            try:
                updated = await self.refresh_tokens(creds)
                self._refresh_cooldown_until.pop(cooldown_key, None)
                return updated.access_token, updated, True
            except HaierCloudError as err:
                if creds.username and creds.password:
                    pass
                elif creds.access_token and cur < creds.expires_at and err.code != "haier_auth":
                    self._refresh_cooldown_until[cooldown_key] = cur + OAUTH_REFRESH_COOLDOWN_S
                    return creds.access_token, creds, False
                else:
                    raise
        if creds.username and creds.password:
            updated = await self.login_password(
                creds.username,
                creds.password,
                client_id=creds.client_id,
            )
            self._refresh_cooldown_until.pop(cooldown_key, None)
            return updated.access_token, updated, True
        if creds.access_token and cur < creds.expires_at:
            return creds.access_token, creds, False
        if creds.access_token and creds.expires_at <= 0.0:
            return creds.access_token, creds, False
        raise HaierCloudError("haier_auth", "Haier account credentials expired")

    async def list_devices(self, creds: HaierCredentials) -> list[HaierCloudDevice]:
        """Fetch registered Haier SmartHome devices for the signed-in account."""
        cid = creds.client_id or "unihome"
        token, upd, _chg = await self.ensure_access_token(creds)
        url = f"{self.uws_host}/uds/v1/protected/deviceinfos"
        raw = await self._req_json(
            "GET",
            url,
            headers=self._auth_headers(url, cid, app_source=upd.app_source, access_token=token),
        )
        items: Any = None
        if isinstance(raw, Mapping):
            ret_code = raw.get("retCode")
            if ret_code not in _OK_RET_CODES:
                raise HaierCloudError("haier_http", str(raw.get("retInfo") or ret_code))
            items = raw.get("deviceinfos") or raw.get("devices") or raw.get("data")
            if isinstance(items, Mapping):
                items = items.get("deviceinfos") or items.get("devices") or items.get("list")
        if not isinstance(items, list):
            return []
        out: list[HaierCloudDevice] = []
        for it in items:
            if not isinstance(it, Mapping):
                continue
            did = str(it.get("deviceId") or it.get("device_id") or it.get("devId") or "").strip().upper()
            if not did:
                continue
            base_info = it.get("baseInfo") if isinstance(it.get("baseInfo"), Mapping) else {}
            type_info = it.get("typeInfo") if isinstance(it.get("typeInfo"), Mapping) else {}
            pcode = str(
                it.get("productCodeT")
                or it.get("productCode")
                or it.get("product_code")
                or base_info.get("productCodeT")
                or base_info.get("productCode")
                or type_info.get("productCode")
                or ""
            ).strip()
            wtype = str(
                it.get("wifiType")
                or it.get("typeId")
                or type_info.get("typeId")
                or ""
            ).strip()
            dtype = str(it.get("deviceType") or type_info.get("name") or "").strip()
            raw_model = str(
                it.get("deviceModel")
                or it.get("model")
                or it.get("productNameT")
                or it.get("productName")
                or base_info.get("deviceModel")
                or base_info.get("productNameT")
                or type_info.get("model")
                or ""
            ).strip()
            if pcode.lower() == "gk0gxp009" or "lhpa200" in raw_model.lower():
                model = raw_model or "LHPA200-1.0HU1"
            else:
                model = raw_model or pcode or dtype or wtype or f"haier-{did[-6:].lower()}"
            name = str(
                it.get("deviceName") or it.get("name") or dtype or raw_model or model or did
            ).strip()
            online = bool(it.get("isOnline") or it.get("online"))
            out.append(HaierCloudDevice(did, name, model, pcode, online, wtype))
        return out

    async def fetch_local_key(self, creds: HaierCredentials, device_id: str) -> tuple[str, int | None]:
        """Fetch ``(local_key, version)`` for *device_id* over the uSDK MQTT gateway."""
        token, _upd, _chg = await self.ensure_access_token(creds)
        try:
            return await fetch_china_local_key(
                token,
                device_id,
                host=self.gw_host,
                port=self.gw_port,
                timeout=min(self.timeout, 10.0),
            )
        except (HaierProtocolError, TimeoutError, OSError) as err:
            raise HaierCloudError("haier_key", str(err) or type(err).__name__) from None

    async def fetch_digital_model(
        self, creds: HaierCredentials, device_id: str
    ) -> list[dict[str, Any]]:
        """Fetch cloud digital-model attribute list for *device_id*."""
        cid = creds.client_id or "unihome"
        token, upd, _chg = await self.ensure_access_token(creds)
        did = norm_mac_compact(device_id)
        url = f"{self.uws_host}/shadow/v1/devdigitalmodels"
        body = {"deviceInfoList": [{"deviceId": did}]}
        raw = await self._req_json(
            "POST",
            url,
            headers=self._auth_headers(
                url,
                cid,
                app_source=upd.app_source,
                access_token=token,
                body_text=json.dumps(body),
            ),
            json_body=body,
        )
        data = _extract_data(raw)
        det = data.get("detailInfo")
        if not isinstance(det, Mapping):
            return []
        blob = det.get(did) or det.get(did.lower())
        if blob is None and len(det) == 1:
            blob = next(iter(det.values()))
        if isinstance(blob, str):
            try:
                parsed = json.loads(blob)
            except ValueError:
                return []
        elif isinstance(blob, Mapping):
            parsed = blob
        else:
            return []
        attrs = parsed.get("attributes") if isinstance(parsed, Mapping) else None
        return [dict(a) for a in attrs if isinstance(a, Mapping)] if isinstance(attrs, list) else []

    async def fetch_wss_gateway(self, creds: HaierCredentials) -> str:
        """Assign the Haier SmartHome cloud WebSocket gateway URL."""
        cid = creds.client_id or "unihome"
        token, upd, _chg = await self.ensure_access_token(creds)
        url = f"{self.uws_host}/gmsWS/wsag/assign"
        body = {"clientId": cid, "token": token}
        raw = await self._req_json(
            "POST",
            url,
            headers=self._auth_headers(
                url,
                cid,
                app_source=upd.app_source,
                access_token=token,
                body_text=json.dumps(body),
            ),
            json_body=body,
        )
        data = _extract_data(raw)
        addr = str(data.get("agAddr") or "").strip()
        if addr.startswith("http://"):
            addr = "wss://" + addr[7:]
        elif addr.startswith("https://"):
            addr = "wss://" + addr[8:]
        scheme = urlsplit(addr).scheme.lower()
        if scheme not in ("ws", "wss"):
            raise HaierCloudError("haier_bad_reply", "unexpected Haier WSS gateway address")
        return addr.rstrip("/")
