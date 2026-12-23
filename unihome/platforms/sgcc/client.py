# ruff: noqa: E402, F401, F811, F821, F822
"""Pure-HTTP 95598 client and response parsers (no browser required)."""

from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


from collections.abc import Callable
import datetime as dt
import hashlib
import http.cookiejar
import json
from pathlib import Path
import random
import sys
import threading
import time
from typing import Any, NamedTuple
import urllib.error
import urllib.parse
import urllib.request

from unihome.core.values import safe_float

from .store import atomic_write_json

BASE_API = "https://www.95598.cn/api"
KEY_API = "/oauth2/outer/c02/f02"
AUTHORIZE_API = "/oauth2/oauth/authorize"
WEB_TOKEN_API = "/oauth2/outer/getWebToken"
LOGIN_API = "/osg-web0004/open/c44/f06"

ACCOUNTS_API = "/osg-open-uc0001/member/c9/f02"
BALANCE_API = "/osg-open-bc0001/member/c05/f01"
MONTH_BILL_API = "/osg-open-bc0001/member/c01/f02"
LADDER_API = "/osg-open-bc0001/member/c04/f03"
DAILY_API = "/osg-web0004/member/c24/f01"

AUTH_APIS = (ACCOUNTS_API, BALANCE_API, MONTH_BILL_API, LADDER_API, DAILY_API)

APP_KEY = "0329843199564c55809c77959792b558"
APP_SECRET = "4c1974786ee54d3bb4fb82c1ec5cd1a8"
SERVER_PUBLIC_KEY = (
    "04461932EDC916BFEF2EA324056296214E8281FDF9F962C82E28D59C7B98BB5ED"
    "479801B8AB8F86E933B73A136A431D40E0FF769A7209E63E67C8B9326F277A058"
)
TOKEN_STATE = "464606a4-184c-4beb-b442-2ab7761d0796"
USC_INFO = {"member": "0902", "devciceIp": "", "devciceId": "", "tenant": "state_grid"}
JSON_TYPE = "application/json;charset=UTF-8"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/156.0.8078.4 Safari/537.36"
)

BEARER_SAFETY_S = 300
GAP_RANGE_S = (0.3, 0.6)
TOKEN_REUSE_S = 14 * 86400
OK_CODES = ("1", "0000", "000000")
CAPTCHA_CODES = ("RK1003", "RK007", "RK008")

Transport = Callable[[str, str, dict[str, str], bytes | None], tuple[int, str]]


class _Session(NamedTuple):
    key_code: str
    public_key: str
    token: str
    access_token: str


class ApiError(RuntimeError):
    """95598 API failure without sensitive fields."""

    __slots__ = ("code",)

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


class ApiRateLimited(ApiError):
    """RK001 / 11401 rate limit."""

    __slots__ = ()


class ApiAuthError(ApiError):
    """Invalid credentials."""

    __slots__ = ()


class ApiNeedsHuman(ApiError):
    """Interactive verification requested by server."""

    __slots__ = ()


class ApiSessionDead(ApiError):
    """Session expired."""

    __slots__ = ()


def _smcrypto() -> Any:
    mod = globals().get("smcrypto")
    if mod is None:
        from . import smcrypto as mod
        globals()["smcrypto"] = mod
    return mod


def __getattr__(name: str) -> Any:
    if name == "smcrypto":
        return _smcrypto()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def normalize_ym(value: Any) -> str:
    text = str(value or "").strip().replace("/", "-")
    if len(text) == 6 and text.isdigit():
        return f"{text[:4]}-{text[4:]}"
    if len(text) >= 7:
        return text[:7]
    return text


def _nonneg(value: Any) -> float:
    v = safe_float(value, default=0.0)
    return 0.0 if v is None or v < 0 else v


def ymd(day: Any) -> str:
    text = str(day or "").strip().replace("/", "-")
    if len(text) == 8 and text.isdigit():
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return text[:10]
    return ""


def parse_daily_rows(raw_rows: Any) -> list[dict[str, Any]]:
    by_date: dict[str, dict[str, Any]] = {}
    for raw in raw_rows or ():
        if not isinstance(raw, dict):
            continue
        date = ymd(raw.get("day"))
        total = safe_float(raw.get("dayElePq"))
        if not date or total is None:
            continue
        src = raw
        ml = raw.get("meterList")
        if raw.get("thisVPq") in (None, "") and isinstance(ml, list) and ml and isinstance(ml[0], dict):
            src = ml[0]
        row_out: dict[str, Any] = {
            "date": date,
            "total_usage": 0.0 if total < 0 else total,
            "valley_usage": _nonneg(src.get("thisVPq")),
            "flat_usage": _nonneg(src.get("thisNPq")),
            "peak_usage": _nonneg(src.get("thisPPq")),
            "tip_usage": _nonneg(src.get("thisTPq")),
        }
        raw_cost = safe_float(src.get("dayEleCost") if src.get("dayEleCost") not in (None, "") else src.get("charge"))
        if raw_cost is not None and raw_cost >= 0:
            row_out["charge"] = round(raw_cost, 4)
        by_date[date] = row_out
    return [by_date[d] for d in sorted(by_date)]


def parse_month_rows(raw_rows: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for raw in raw_rows or ():
        if not isinstance(raw, dict):
            continue
        month = normalize_ym(raw.get("month"))
        if len(month) != 7:
            continue
        out.append({
            "month": month,
            "total_usage": safe_float(raw.get("monthEleNum")),
            "total_charge": safe_float(raw.get("monthEleCost")),
            "begin_date": raw.get("begDate"),
            "end_date": raw.get("endDate"),
            "meter_read_time": raw.get("mrDate"),
        })
    out.sort(key=lambda m: m["month"])
    return out


def parse_balance(raw: Any, user_id: str) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    return {
        "as_of": raw.get("amtTime") or raw.get("date"),
        "amount_due": safe_float(raw.get("sumMoney")),
        "user_id": str(user_id),
        "prepay_balance": safe_float(raw.get("prepayBal")),
        "month_estimate": safe_float(raw.get("estiAmt")),
        "history_owe": safe_float(raw.get("historyOwe")),
        "penalty": safe_float(raw.get("penalty")),
        "last_bill_usage": safe_float(raw.get("totalPq")),
    }


def parse_account_meta(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    return {
        "user_id": str(raw.get("consNo_dst") or ""),
        "sort_code": str(raw.get("consSortCode") or ""),
        "elec_type": str(raw.get("elecTypeCode") or ""),
        "province": str(raw.get("proNo") or raw.get("provinceId") or ""),
        "org_name": str(raw.get("orgName") or ""),
    }


def password_digest(password: str) -> str:
    return hashlib.md5(password.encode("utf-8")).hexdigest().upper()


def _dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _end_of_day_ts(now: float | None = None) -> float:
    tz = dt.timezone(dt.timedelta(hours=8))
    t = dt.datetime.fromtimestamp(now if now is not None else time.time(), tz)
    return t.replace(hour=23, minute=59, second=59, microsecond=0).timestamp()


def payload_of(plain: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(plain, dict):
        return {}
    data = plain.get("data")
    if isinstance(data, dict):
        biz = data.get("bizrt")
        return biz if isinstance(biz, dict) else data
    return plain


def srvrt_of(plain: dict[str, Any]) -> dict[str, Any]:
    data = plain.get("data") if isinstance(plain, dict) else None
    srv = data.get("srvrt") if isinstance(data, dict) else None
    return srv if isinstance(srv, dict) else {}


def message_of(plain: dict[str, Any]) -> str:
    srv = srvrt_of(plain)
    return str(srv.get("resultMessage") or plain.get("message") or "")[:80]


def decrypt_response(plain: dict[str, Any], key: str) -> dict[str, Any]:
    if not isinstance(plain, dict):
        return {}
    blob = plain.get("encryptData")
    if not blob and isinstance(plain.get("data"), str):
        blob = plain["data"]
    if blob and key:
        try:
            inner = json.loads(_smcrypto().sm4_decrypt_b64(str(blob), key))
            if isinstance(inner, dict):
                return inner
        except Exception:
            pass
    return plain


def classify_login_failure(plain: dict[str, Any]) -> ApiError:
    code = str(plain.get("code") or "")
    srv = srvrt_of(plain)
    text = message_of(plain)
    result_code = str(srv.get("resultCode") or "")
    if code in ("11401", "RK001") or "RK001" in text:
        return ApiRateLimited(f"RK001 daily limit reached: {text}", code)
    if code in CAPTCHA_CODES or any(tok in text for tok in CAPTCHA_CODES):
        tag = code if code in CAPTCHA_CODES else next((tok for tok in CAPTCHA_CODES if tok in text), "RK1003")
        return ApiNeedsHuman(
            f"human verification required ({tag}): 95598 requested graphic/slider verification (not a network timeout); "
            "log in on www.95598.cn in your browser and import session",
            tag,
        )
    if result_code == "4006" or any(
        tok in text
        for tok in ("新设备", "短信", "验证码", "滑块", "图形", "风险", "风控", "锁定", "冻结", "账号安全", "账号异常")
    ):
        return ApiNeedsHuman(f"verification required: {text}", code or result_code)
    if result_code in ("0100", "0101") or any(
        tok in text
        for tok in ("密码错误", "密码不正确", "密码有误", "密码无效", "账号或密码", "用户名或密码", "账号不存在", "未注册")
    ):
        return ApiAuthError(f"invalid account or password: {text}", code or result_code)
    if not plain:
        return ApiError("empty response from 95598", "cannot_connect")
    return ApiError(f"login incomplete: code={code} {text}", code)


def clear_bad_password_cache(state_path: Path | str) -> bool:
    """Clear any persisted ``badDigestMark`` in *state_path* so saved password changes can retry."""
    target = Path(state_path)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or not data.get("badDigestMark"):
        return False
    data["badDigestMark"] = ""
    atomic_write_json(target, data, indent=None, separators=(",", ":"))
    return True


def parse_imported_session(
    raw_session: str = "",
    *,
    token: str = "",
    key_code: str = "",
    public_key: str = "",
    account: str = "",
) -> dict[str, Any]:
    """Parse browser-exported 95598 session credentials into normalized fields."""
    tok = str(token or "").strip()
    kcode = str(key_code or "").strip()
    pubkey = str(public_key or "").strip()
    acct = str(account or "").strip()
    access_tok = ""
    bearer_deadline = 0.0
    user_info: dict[str, Any] = {}

    raw = str(raw_session or "").strip()
    if raw:
        if raw.startswith("{"):
            try:
                parsed = json.loads(raw)
            except ValueError as err:
                raise ValueError("SGCC session requires both token and keyCode (keyCode >= 16 chars)") from err
            if not isinstance(parsed, dict):
                raise ValueError("SGCC session requires both token and keyCode (keyCode >= 16 chars)")
            tok = str(parsed.get("token") or parsed.get("rsi") or tok).strip()
            kcode = str(parsed.get("keyCode") or parsed.get("key_code") or kcode).strip()
            pubkey = str(parsed.get("publicKey") or parsed.get("public_key") or pubkey).strip()
            access_tok = str(parsed.get("accessToken") or parsed.get("access_token") or "").strip()
            try:
                bearer_deadline = float(parsed.get("bearerDeadline") or parsed.get("bearer_deadline") or 0.0)
            except (TypeError, ValueError):
                bearer_deadline = 0.0
            raw_info = parsed.get("userInfo") if "userInfo" in parsed else parsed.get("user_info")
            if isinstance(raw_info, dict):
                user_info = dict(raw_info)
            acct = str(
                acct
                or parsed.get("account")
                or parsed.get("loginAccount")
                or user_info.get("loginAccount")
                or ""
            ).strip()
        elif ";" in raw and "=" in raw:
            kv: dict[str, str] = {}
            for seg in raw.split(";"):
                if "=" in seg:
                    k, v = seg.split("=", 1)
                    kv[k.strip()] = v.strip()
            tok = str(kv.get("token") or kv.get("rsi") or tok).strip()
            kcode = str(kv.get("keyCode") or kv.get("key_code") or kcode).strip()
            pubkey = str(kv.get("publicKey") or kv.get("public_key") or pubkey).strip()
            acct = str(acct or kv.get("account") or kv.get("loginAccount") or "").strip()
        elif ":" in raw:
            left, right = raw.split(":", 1)
            tok = tok or left.strip()
            kcode = kcode or right.strip()
        else:
            parts = raw.split()
            if len(parts) >= 2:
                tok = tok or parts[0].strip()
                kcode = kcode or parts[1].strip()

    if len(tok) < 8 or len(kcode) < 16:
        raise ValueError("SGCC session requires both token and keyCode (keyCode >= 16 chars)")

    return {
        "token": tok,
        "key_code": kcode,
        "public_key": pubkey,
        "account": acct,
        "access_token": access_tok,
        "bearer_deadline": bearer_deadline,
        "user_info": user_info,
    }


def import_session_state(
    state_path: Path | str,
    *,
    account: str = "",
    raw_session: str = "",
    token: str = "",
    key_code: str = "",
    public_key: str = "",
    now: float | None = None,
) -> dict[str, Any]:
    """Validate and persist a browser-verified 95598 session into *state_path*."""
    parsed = parse_imported_session(
        raw_session,
        token=token,
        key_code=key_code,
        public_key=public_key,
        account=account,
    )
    target = Path(state_path)
    existing: dict[str, Any] = {}
    try:
        loaded = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            existing = loaded
    except (OSError, ValueError):
        pass

    ts = float(time.time() if now is None else now)
    eff_account = str(account or parsed["account"] or existing.get("account") or "").strip()
    eff_pubkey = str(parsed["public_key"] or existing.get("publicKey") or SERVER_PUBLIC_KEY).strip()
    eff_info = parsed["user_info"] or (existing.get("userInfo") if isinstance(existing.get("userInfo"), dict) else {})
    data = {
        "account": eff_account,
        "keyCode": parsed["key_code"],
        "publicKey": eff_pubkey or SERVER_PUBLIC_KEY,
        "token": parsed["token"],
        "userInfo": eff_info,
        "accessToken": parsed["access_token"],
        "bearerDeadline": float(parsed["bearer_deadline"] or 0.0),
        "cooldownUntil": 0.0,
        "badDigestMark": "",
        "tokenAt": ts,
        "savedAt": int(ts),
    }
    atomic_write_json(target, data, indent=None, separators=(",", ":"))
    return {"imported": True, "has_session": True, "token_at": ts}


def has_reusable_session(
    state_path: Path | str,
    *,
    account: str = "",
    now: float | None = None,
) -> bool:
    """Return True if *state_path* contains a reusable imported/persisted 95598 session."""
    target = Path(state_path)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    tok = str(data.get("token") or "").strip()
    kcode = str(data.get("keyCode") or "").strip()
    if len(tok) < 8 or len(kcode) < 16:
        return False
    saved_acct = str(data.get("account") or "").strip()
    want_acct = str(account or "").strip()
    if want_acct and saved_acct and saved_acct != want_acct:
        return False
    try:
        token_at = float(data.get("tokenAt") or 0.0)
    except (TypeError, ValueError):
        token_at = 0.0
    ts = float(time.time() if now is None else now)
    return not token_at or (ts - token_at) < TOKEN_REUSE_S


def session_dead(plain: dict[str, Any]) -> bool:
    code = str(plain.get("code") or "")
    return code in ("-200", "-201") or "登录状态已失效" in message_of(plain)


def is_ok(plain: dict[str, Any]) -> bool:
    return str(plain.get("code") or "") in OK_CODES


class _LockedCookieJar(http.cookiejar.CookieJar):
    def __init__(self) -> None:
        super().__init__()
        self._thread_lock = threading.RLock()

    def add_cookie_header(self, request: Any) -> None:
        with self._thread_lock:
            super().add_cookie_header(request)

    def extract_cookies(self, response: Any, request: Any) -> None:
        with self._thread_lock:
            super().extract_cookies(response, request)

    def set_cookie(self, cookie: Any) -> None:
        with self._thread_lock:
            super().set_cookie(cookie)


def urllib_transport_factory() -> Transport:
    jar = _LockedCookieJar()
    local = threading.local()

    def opener() -> urllib.request.OpenerDirector:
        op = getattr(local, "opener", None)
        if op is None:
            op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
            local.opener = op
        return op

    def transport(method: str, url: str, headers: dict[str, str], body: bytes | None) -> tuple[int, str]:
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with opener().open(req, timeout=30) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, exc.read().decode("utf-8", "replace")
            finally:
                exc.close()
        except Exception as exc:
            return 0, type(exc).__name__

    def close() -> None:
        with jar._thread_lock:
            jar.clear()
        op = getattr(local, "opener", None)
        if op is not None:
            close_fn = getattr(op, "close", None)
            if callable(close_fn):
                close_fn()
            local.opener = None

    transport.close = close  # type: ignore[attr-defined]
    return transport


_load_split_part('_client_sgccapi_1_1', globals())
class SGCCApi(_SGCCApiSplitMixin1):
    """State Grid web session client supporting SM2/SM3/SM4 handshake and queries."""
    __slots__ = (
        "_auth_lock",
        "_clock",
        "_digest",
        "_fatal_login",
        "_gap_range",
        "_log",
        "_login_gate",
        "_next_send",
        "_pace_clock",
        "_saved_state",
        "_send_lock",
        "_sleep",
        "_state_path",
        "_transport",
        "access_token",
        "account",
        "bad_digest_mark",
        "bearer_deadline",
        "cooldown_until",
        "key_code",
        "logins",
        "public_key",
        "requests_sent",
        "token",
        "token_at",
        "user_info",
    )
    def __init__(
        self,
        account: str,
        password: str,
        *,
        transport: Transport | None = None,
        state_path: Path | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
        log: Callable[[str], None] | None = None,
        login_gate: Callable[[], None] | None = None,
        gap_range: tuple[float, float] = GAP_RANGE_S,
    ) -> None:
        self.account = str(account or "").strip()
        self._digest = password_digest(password) if password else ""
        self._transport = transport or urllib_transport_factory()
        self._state_path = Path(state_path) if state_path else Path(".sgcc_api_session")
        self._sleep = sleep
        self._clock = clock
        # request pacing runs on the monotonic clock: a wall-clock step back must not
        # turn the next gap into a sleep of the same length
        self._pace_clock: Callable[[], float] = time.monotonic
        self._log = log or (lambda _m: None)
        self.key_code = ""
        self.public_key = SERVER_PUBLIC_KEY
        self.token = ""
        self.user_info: dict[str, Any] = {}
        self.access_token = ""
        self.bearer_deadline = 0.0
        self.cooldown_until = 0.0
        self.requests_sent = 0
        self.logins = 0
        self.bad_digest_mark = ""
        self._login_gate = login_gate
        self._auth_lock = threading.RLock()
        self._send_lock = threading.Lock()
        self._next_send = 0.0
        lo, hi = float(gap_range[0]), float(gap_range[1])
        self._gap_range = (max(0.0, lo), max(0.0, lo, hi))
        self._fatal_login: ApiError | None = None
        self.token_at = 0.0
        self._saved_state: tuple[Any, ...] | None = None
