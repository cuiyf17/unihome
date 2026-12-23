# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'client' == '__init__' else _il.import_module('.client', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _SGCCApiSplitMixin1:
    __slots__ = ()

    def _state_tuple(self) -> tuple[Any, ...]:
        return (
            self.account,
            self.key_code,
            self.public_key,
            self.token,
            dict(self.user_info),
            self.access_token,
            self.bearer_deadline,
            self.cooldown_until,
            self.bad_digest_mark,
            self.token_at,
        )
    def _digest_mark(self) -> str:
        return hashlib.sha256(self._digest.encode("utf-8")).hexdigest() if self._digest else ""
    def load_state(self) -> None:
        try:
            data = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        saved_acct = str(data.get("account") or "")
        if saved_acct and self.account and saved_acct != self.account:
            return
        self.key_code = str(data.get("keyCode") or "")
        self.public_key = str(data.get("publicKey") or "") or SERVER_PUBLIC_KEY
        self.token = str(data.get("token") or "")
        info = data.get("userInfo")
        self.user_info = info if isinstance(info, dict) else {}
        self.access_token = str(data.get("accessToken") or "")
        for attr, key in (
            ("bearer_deadline", "bearerDeadline"),
            ("cooldown_until", "cooldownUntil"),
            ("token_at", "tokenAt"),
        ):
            try:
                setattr(self, attr, float(data.get(key) or 0))
            except (TypeError, ValueError):
                setattr(self, attr, 0.0)
        self.bad_digest_mark = str(data.get("badDigestMark") or "")
        self._saved_state = self._state_tuple()
    def save_state(self) -> None:
        state = self._state_tuple()
        if state == self._saved_state:
            return
        data = {
            "account": self.account,
            "keyCode": self.key_code,
            "publicKey": self.public_key,
            "token": self.token,
            "userInfo": self.user_info,
            "accessToken": self.access_token,
            "bearerDeadline": self.bearer_deadline,
            "cooldownUntil": self.cooldown_until,
            "badDigestMark": self.bad_digest_mark,
            "tokenAt": self.token_at,
            "savedAt": int(self._clock()),
        }
        atomic_write_json(self._state_path, data, indent=None, separators=(",", ":"))
        self._saved_state = state
    def close(self) -> None:
        """Release any underlying HTTP transport resources (cookies/opener)."""
        close_fn = getattr(self._transport, "close", None)
        if callable(close_fn):
            close_fn()
        sm = globals().get("smcrypto") or sys.modules.get(f"{__package__}.smcrypto")
        if sm is not None:
            sm.clear_g_table()
    def __enter__(self) -> SGCCApi:
        return self
    def __exit__(self, *_exc: Any) -> None:
        self.close()
    def in_cooldown(self) -> bool:
        return self.cooldown_until > self._clock()
    def _snapshot(self) -> _Session:
        with self._auth_lock:
            return _Session(self.key_code, self.public_key, self.token, self.access_token)
    def _headers(self, api: str, ts: int, snap: _Session, with_key: bool = True) -> dict[str, str]:
        headers = {
            "Accept": JSON_TYPE,
            "Content-Type": JSON_TYPE,
            "version": "1.0",
            "source": "0901",
            "timestamp": str(ts),
            "wsgwType": "web",
            "appKey": APP_KEY,
            "User-Agent": USER_AGENT,
        }
        if with_key:
            headers["keyCode"] = snap.key_code
        if api in AUTH_APIS and snap.access_token:
            headers["Authorization"] = "Bearer " + snap.access_token[: len(snap.access_token) // 2]
            headers["t"] = snap.token[: len(snap.token) // 2]
        return headers
    def _send(self, api: str, body: bytes, headers: dict[str, str]) -> dict[str, Any]:
        with self._send_lock:
            now = self._pace_clock()
            start = max(now, self._next_send)
            self._next_send = start + random.uniform(*self._gap_range)
            self.requests_sent += 1
        delay = start - self._pace_clock()
        if delay > 0:
            self._sleep(delay)
        status, text = self._transport("POST", BASE_API + api, headers, body)
        if not text or not text.lstrip().startswith("{"):
            raise ApiError(f"{api} non-JSON response (HTTP {status})", "cannot_connect")
        try:
            plain = json.loads(text)
        except ValueError as err:
            raise ApiError(f"{api} invalid JSON", "bad_json") from err
        return plain if isinstance(plain, dict) else {}
    def _envelope(self, payload: Any, ts: int, wrap: bool, snap: _Session) -> dict[str, str]:
        inner = payload if not wrap else {
            "_access_token": snap.access_token[len(snap.access_token) // 2 :] if snap.access_token else "",
            "_t": snap.token[len(snap.token) // 2 :] if snap.token else "",
            "_data": payload,
            "_s": ts,
        }
        sm = _smcrypto()
        try:
            cipher = sm.sm4_encrypt_b64(_dump(inner), snap.key_code)
            skey = sm.sm2_encrypt_site(snap.key_code, snap.public_key)
        except ValueError as err:
            raise ApiError(f"envelope build failed: {err}", "bad_protocol") from err
        return {"data": cipher + sm.sm3_hex(cipher + str(ts)), "skey": skey, "timestamp": str(ts)}
    def _post(self, api: str, payload: Any, ts: int = 0, wrap: bool = True, snap: _Session | None = None) -> dict[str, Any]:
        ts = ts or int(self._clock() * 1000)
        snap = snap or self._snapshot()
        body = _dump(self._envelope(payload, ts, wrap, snap)).encode("utf-8")
        plain = self._send(api, body, self._headers(api, ts, snap))
        return decrypt_response(plain, snap.key_code)
    def handshake(self) -> None:
        sm = _smcrypto()
        local_key = sm.random_key(32)
        ts = int(self._clock() * 1000)
        cipher = sm.sm4_encrypt_b64(_dump({"client_id": APP_KEY, "client_secret": APP_SECRET}), local_key)
        body = {
            "data": cipher + sm.sm3_hex(cipher + str(ts)),
            "skey": sm.sm2_encrypt_site(local_key, SERVER_PUBLIC_KEY),
            "client_id": APP_KEY,
            "timestamp": str(ts),
        }
        headers = self._headers(KEY_API, ts, self._snapshot(), with_key=False)
        plain = self._send(KEY_API, _dump(body).encode("utf-8"), headers)
        biz = payload_of(decrypt_response(plain, local_key))
        self.key_code = str(biz.get("keyCode") or "")
        self.public_key = str(biz.get("publicKey") or "") or SERVER_PUBLIC_KEY
        if not self.key_code:
            raise ApiError(f"handshake failed: code={plain.get('code')}", str(plain.get("code") or ""))
    def _login_body(self) -> dict[str, Any]:
        return {
            "params": {
                "uscInfo": dict(USC_INFO),
                "quInfo": {
                    "optSys": "android",
                    "pushId": "000000",
                    "addressProvince": "110100",
                    "password": self._digest,
                    "addressRegion": "110101",
                    "account": self.account,
                    "addressCity": "330100",
                },
            }
        }
    def login(self) -> None:
        if not self.account or not self._digest:
            raise ApiAuthError("missing account or password", "missing_credentials")
        if self._fatal_login is not None:
            raise self._fatal_login
        if self.bad_digest_mark and self.bad_digest_mark == self._digest_mark():
            raise ApiAuthError("cached bad password; update password first", "bad_password_cached")
        if self.in_cooldown():
            raise ApiRateLimited("RK001 cooldown active until midnight", "RK001")
        try:
            if self._login_gate is not None:
                self._login_gate()
            self.handshake()
            self.logins += 1
            ts = int(self._clock() * 1000)
            plain = self._post(LOGIN_API, self._login_body(), ts)
            biz = payload_of(plain)
            if not biz.get("token"):
                self._fail_login(plain)
        except ApiError as exc:
            if isinstance(exc, (ApiAuthError, ApiNeedsHuman)) and self._fatal_login is None:
                self._fatal_login = exc
            raise
        self.token = str(biz["token"])
        self.token_at = self._clock()
        info = biz.get("userInfo")
        self.user_info = info[0] if isinstance(info, list) and info else (info if isinstance(info, dict) else {})
        self.access_token = ""
        self.bearer_deadline = 0.0
        self.bad_digest_mark = ""
        self.save_state()
    def _fail_login(self, plain: dict[str, Any]) -> None:
        err = classify_login_failure(plain)
        if isinstance(err, (ApiRateLimited, ApiNeedsHuman)):
            self.cooldown_until = _end_of_day_ts(self._clock())
            if isinstance(err, ApiNeedsHuman):
                self._fatal_login = err
        elif isinstance(err, ApiAuthError):
            self.bad_digest_mark = self._digest_mark()
            self._fatal_login = err
        self.save_state()
        raise err
    def ensure_bearer(self) -> bool:
        if self.access_token and self._clock() < self.bearer_deadline:
            return True
        with self._auth_lock:
            if self.access_token and self._clock() < self.bearer_deadline:
                return True
            return self._renew_bearer()
    def _renew_bearer(self) -> bool:
        snap = self._snapshot()
        if not snap.token or not snap.key_code:
            return False
        ts = int(self._clock() * 1000)
        auth, url = self._authorize(snap, ts)
        codes = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("code")
        code = codes[0] if codes else ""
        if not code:
            self._log(f"authorize missing code: {auth.get('code')}")
            return False
        tok = self._post(
            WEB_TOKEN_API,
            {
                "grant_type": "authorization_code",
                "sign": _smcrypto().sm3_hex(APP_KEY + str(ts)),
                "client_secret": APP_SECRET,
                "state": TOKEN_STATE,
                "key_code": snap.key_code,
                "client_id": APP_KEY,
                "timestamp": ts,
                "code": code,
            },
            ts,
            wrap=False,
            snap=snap,
        )
        biz = payload_of(tok)
        self.access_token = str(biz.get("access_token") or "")
        if not self.access_token:
            return False
        try:
            life = int(float(biz.get("expiresIn") or 1800))
        except (TypeError, ValueError):
            life = 1800
        self.bearer_deadline = self._clock() + max(60, life - BEARER_SAFETY_S)
        self.save_state()
        return True
    def _authorize(self, snap: _Session, ts: int) -> tuple[dict[str, Any], str]:
        form = urllib.parse.urlencode({
            "client_id": APP_KEY,
            "response_type": "code",
            "redirect_url": "/test",
            "timestamp": ts,
            "rsi": snap.token,
        }).encode("utf-8")
        headers = self._headers(AUTHORIZE_API, ts, snap, with_key=False)
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        auth = decrypt_response(self._send(AUTHORIZE_API, form, headers), snap.token)
        return auth, str(payload_of(auth).get("redirect_url") or "")
    def _worth_reusing(self) -> bool:
        if self.access_token and self._clock() < self.bearer_deadline:
            return True
        return not self.token_at or self._clock() - self.token_at < TOKEN_REUSE_S
    def connect(self) -> None:
        self.load_state()
        if self.token and self.key_code and self._worth_reusing() and self.ensure_bearer():
            return
        self.login()
        if not self.ensure_bearer():
            raise ApiSessionDead("login succeeded without bearer")
    def call(self, api: str, payload: Any) -> dict[str, Any]:
        if not self.ensure_bearer():
            with self._auth_lock:
                if not self.ensure_bearer():
                    self.login()
                    if not self.ensure_bearer():
                        raise ApiSessionDead("unable to exchange bearer")
        token_used = self.access_token
        plain = self._post(api, payload)
        if session_dead(plain):
            with self._auth_lock:
                if self.access_token == token_used:
                    self.login()
                    if not self.ensure_bearer():
                        raise ApiSessionDead("relogin did not yield bearer")
            plain = self._post(api, payload)
        if not is_ok(plain):
            raise ApiError(f"{api} failed: code={plain.get('code')} {message_of(plain)}", str(plain.get("code") or ""))
        return plain
    @property
    def user_id(self) -> str:
        return str(self.user_info.get("userId") or "")
    @property
    def login_account(self) -> str:
        return str(self.user_info.get("loginAccount") or self.user_info.get("nickname") or "")
    def accounts(self) -> list[dict[str, Any]]:
        plain = self.call(
            ACCOUNTS_API,
            {
                "serviceCode": "01010049",
                "source": "0902",
                "target": "-1",
                "uscInfo": dict(USC_INFO),
                "quInfo": {"userId": self.user_id},
                "token": self.token,
            },
        )
        rows = payload_of(plain).get("powerUserList") or []
        return [r for r in rows if isinstance(r, dict) and r.get("elecTypeCode") != "05"]
    @staticmethod
    def _pro(acct: dict[str, Any]) -> str:
        return str(acct.get("proNo") or acct.get("provinceId") or "")
    def balance(self, acct: dict[str, Any]) -> dict[str, Any]:
        plain = self.call(
            BALANCE_API,
            {
                "data": {
                    "srvCode": "",
                    "serialNo": "",
                    "channelCode": "0902",
                    "funcCode": "WEBA1007200",
                    "acctId": self.user_id,
                    "userName": self.login_account,
                    "promotType": "1",
                    "promotCode": "1",
                    "userAccountId": self.user_id,
                    "list": [{
                        "consNoSrc": acct.get("consNo_dst"),
                        "proCode": self._pro(acct),
                        "sceneType": acct.get("consSortCode") or acct.get("elecTypeCode"),
                        "consNo": acct.get("consNo"),
                        "orgNo": acct.get("orgNo"),
                    }],
                },
                "serviceCode": "0101143",
                "source": "SGAPP",
                "target": self._pro(acct),
            },
        )
        rows = (plain.get("data") or {}).get("list") or []
        return rows[0] if rows and isinstance(rows[0], dict) else {}
    def month_bills(self, acct: dict[str, Any], year: int) -> dict[str, Any]:
        plain = self.call(
            MONTH_BILL_API,
            {
                "data": {
                    "acctId": self.user_id,
                    "channelCode": "0902",
                    "clearCache": "11",
                    "consType": acct.get("constType"),
                    "funcCode": "ALIPAY_01",
                    "orgNo": acct.get("orgNo"),
                    "proCode": self._pro(acct),
                    "promotCode": "1",
                    "promotType": "1",
                    "serialNo": "",
                    "srvCode": "",
                    "userName": "",
                    "provinceCode": self._pro(acct),
                    "userAccountId": self.user_id,
                    "consNo": acct.get("consNo_dst"),
                    "queryYear": str(year),
                },
                "serviceCode": "BCP_000026",
                "source": "app",
                "target": self._pro(acct),
            },
        )
        data = plain.get("data")
        return data if isinstance(data, dict) else {}
    def daily(self, acct: dict[str, Any], start: str, end: str) -> list[dict[str, Any]]:
        year = int(start[:4])
        plain = self.call(
            DAILY_API,
            {
                "params1": {
                    "serviceCode": {
                        "order": "0101154",
                        "uploadPic": "0101296",
                        "pauseSCode": "0101250",
                        "pauseTCode": "0101251",
                        "listconsumers": "0101093",
                        "messageList": "0101343",
                        "submit": "0101003",
                        "sbcMsg": "0101210",
                        "powercut": "0104514",
                        "BkAuth01": "f15",
                        "BkAuth02": "f18",
                        "BkAuth03": "f02",
                        "BkAuth04": "f17",
                        "BkAuth05": "f05",
                        "BkAuth06": "f16",
                        "BkAuth07": "f01",
                        "BkAuth08": "f03",
                    },
                    "source": "SGAPP",
                    "target": self._pro(acct),
                    "uscInfo": dict(USC_INFO),
                    "quInfo": {"userId": self.user_id},
                    "token": self.token,
                },
                "params3": {
                    "data": {
                        "acctId": self.user_id,
                        "consNo": acct.get("consNo_dst"),
                        "consType": "01",
                        "endTime": end,
                        "orgNo": acct.get("orgNo"),
                        "queryYear": year,
                        "proCode": self._pro(acct),
                        "serialNo": "",
                        "srvCode": "",
                        "startTime": start,
                        "userName": self.login_account,
                        "funcCode": "WEBALIPAY_01",
                        "channelCode": "0902",
                        "clearCache": "11",
                        "promotCode": "1",
                        "promotType": "1",
                    },
                    "serviceCode": "BCP_000026",
                    "source": "app",
                    "target": self._pro(acct),
                },
                "params4": "010103",
            },
        )
        rows = (plain.get("data") or {}).get("sevenEleList") or []
        return [r for r in rows if isinstance(r, dict)]
