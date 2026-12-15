"""Regression tests for QR login / STS / Reauth fixes and ESPHome API / pool / semantics / bindkey updates."""

from __future__ import annotations

import asyncio
from http.cookies import SimpleCookie
from pathlib import Path
import struct
import sys
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_ROOT / "tests" / "ha" / "stubs"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from custom_components.unihome.core.cloud import CloudAccountManager, make_qr_fetcher  # noqa: E402
from custom_components.unihome.core.login_flow import CloudLoginSteps  # noqa: E402
from custom_components.unihome.core.reauth import ReauthSteps  # noqa: E402
from unihome.ble.adapter import BleAdapter  # noqa: E402
from unihome.core.bus import EventBus  # noqa: E402
from unihome.core.types import DeviceInfo  # noqa: E402
from unihome.transports.cloud.account import CloudAccount  # noqa: E402
from unihome.transports.cloud.api import AuthError, CloudApi, CloudError  # noqa: E402
from unihome.transports.cloud.legacy import LegacyApi, LegacyAuth  # noqa: E402
from unihome.transports.cloud.login import LoginManager  # noqa: E402
from unihome.transports.cloud.regions import CloudEndpoints  # noqa: E402
from unihome.transports.cloud.tokens import TokenStore  # noqa: E402
from unihome.transports.esphome_mesh.api import (  # noqa: E402
    MSG_PING_RESP,
    EspHomeApiError,
    EspHomeProxyClient,
    EspHomeServiceDef,
    GattCharacteristic,
    GattDescriptor,
    pb_iter_views,
)
from unihome.transports.esphome_mesh.pool import EspHomeProxyPool, ProxyConfig  # noqa: E402
from unihome.transports.esphome_mesh.state import MeshStateStore  # noqa: E402
from unihome.transports.gateway_root.converters.catalog import Conv  # noqa: E402
from unihome.transports.gateway_root.converters.semantics import decode as decode_conv  # noqa: E402


class _MemTokenStore(TokenStore):
    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    async def load(self, kind: str) -> dict[str, Any] | None:
        return self._data.get(kind)

    async def save(self, tok: dict[str, Any]) -> None:
        self._data[str(tok.get("kind") or "legacy")] = dict(tok)

    async def clear(self, kind: str) -> None:
        self._data.pop(kind, None)


class _FakeHttpResp:
    def __init__(
        self,
        status: int,
        *,
        text: str = "",
        body: bytes = b"",
        headers: dict[str, str] | None = None,
        set_cookies: list[str] | None = None,
        cookies: dict[str, tuple[str, str]] | None = None,
    ) -> None:
        self.status = status
        self._text = text
        self._body = body
        self._raw_hdrs = dict(headers or {})
        self._set_cookies = list(set_cookies or [])
        self.headers = _MultiHeaders(self._raw_hdrs, self._set_cookies)
        jar: SimpleCookie[str] = SimpleCookie()
        for name, (val, dom) in (cookies or {}).items():
            jar[name] = val
            if dom:
                jar[name]["domain"] = dom
        self.cookies = jar
        self.content = SimpleNamespace(read=self._read)

    async def _read(self, n: int) -> bytes:
        return self._body[:n]

    async def text(self) -> str:
        return self._text

    async def read(self) -> bytes:
        return self._body

    async def __aenter__(self) -> _FakeHttpResp:
        return self

    async def __aexit__(self, *args: Any) -> bool:
        return False


class _MultiHeaders(dict):
    def __init__(self, base: dict[str, str], set_cookies: list[str]) -> None:
        super().__init__(base)
        self._set_cookies = set_cookies

    def getall(self, key: str, default: Any = None) -> list[str]:
        if key.lower() == "set-cookie":
            return list(self._set_cookies)
        val = self.get(key)
        return [val] if val is not None else ([] if default is None else list(default))


class _SeqHttpSession:
    def __init__(self, actions: list[Any]) -> None:
        self.actions = list(actions)
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.closed = False

    def get(self, url: str, **kwargs: Any) -> Any:
        self.calls.append(("GET", url, kwargs))
        nxt = self.actions.pop(0)
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt

    def post(self, url: str, **kwargs: Any) -> Any:
        self.calls.append(("POST", url, kwargs))
        nxt = self.actions.pop(0)
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt


@pytest.mark.asyncio
async def test_qr_fetcher_manual_xiaomi_redirect_and_ua_and_ssrf_block() -> None:
    sess = _SeqHttpSession(
        [
            _FakeHttpResp(
                302,
                headers={"Location": "https://fds.api.xiaomi.com/qr/step2.png"},
            ),
            _FakeHttpResp(
                200,
                body=b"\x89PNG\r\n",
                headers={"Content-Type": "image/png; charset=utf-8"},
            ),
        ]
    )
    fetch = make_qr_fetcher(sess, timeout=2.0)
    data_uri = await fetch("https://account.xiaomi.com/longPolling/qr")
    assert data_uri is not None and data_uri.startswith("data:image/png;base64,")
    assert len(sess.calls) == 2
    assert sess.calls[0][2]["allow_redirects"] is False
    assert "User-Agent" in sess.calls[0][2]["headers"]
    assert sess.calls[1][1] == "https://fds.api.xiaomi.com/qr/step2.png"

    # Rejects redirect to non-Xiaomi host
    sess_bad = _SeqHttpSession(
        [
            _FakeHttpResp(302, headers={"Location": "https://evil.example/steal.png"}),
        ]
    )
    assert await make_qr_fetcher(sess_bad, timeout=2.0)("https://account.xiaomi.com/qr") is None
    assert len(sess_bad.calls) == 1

    # Rejects initial non-Xiaomi host without calling session
    sess_unused = _SeqHttpSession([])
    assert await make_qr_fetcher(sess_unused, timeout=2.0)("https://127.0.0.1/qr.png") is None
    assert sess_unused.calls == []


@pytest.mark.asyncio
async def test_login_start_qr_inlines_with_https_fallback() -> None:
    class _Mgr:
        async def start(self, method: str) -> Any:
            return SimpleNamespace(
                flow_id="f-1",
                url="https://account.xiaomi.com/qr/confirm",
                qr_image_url="https://account.xiaomi.com/longPolling/img.png",
                expires_in=120.0,
            )

        async def close(self) -> None:
            return None

    async def _fake_fetcher(url: str) -> str | None:
        return "data:image/png;base64,AQID"

    acc = CloudAccountManager(
        SimpleNamespace(async_create_task=asyncio.create_task, data={}),
        store_factory=lambda _k: SimpleNamespace(
            async_load=lambda: asyncio.sleep(0, result=None),
            async_save=lambda _d: asyncio.sleep(0),
            async_remove=lambda: asyncio.sleep(0),
        ),
        login_factory=lambda region, store: _Mgr(),
        sync=lambda api, region: asyncio.sleep(0, result=None),
        fetch_qr=_fake_fetcher,
    )
    res = await acc.async_login_start("cn", "qr")
    assert set(res) == {"flow_id", "method", "url", "qr_image_url", "expires_in"}
    assert res["qr_image_url"] == "data:image/png;base64,AQID"

    class _LoginFlow(CloudLoginSteps):
        def __init__(self) -> None:
            self._login_account = SimpleNamespace(
                async_login_start=lambda r, m: asyncio.sleep(0, result=res),
            )

    lf = _LoginFlow()
    assert await lf._login_new_qr() is True
    assert lf._login_qr is not None
    assert lf._login_qr["qr"] == "data:image/png;base64,AQID"

    class _ReauthFlow(ReauthSteps):
        def async_show_form(self, **kw: Any) -> Any:
            return kw

    rf = _ReauthFlow()
    entry = SimpleNamespace(options={"cloud_region": "cn"})
    qr_dict = await rf._reauth_new_qr(entry, SimpleNamespace(data={}, async_login_start=acc.async_login_start))
    assert qr_dict is not None
    assert qr_dict["qr"] == "data:image/png;base64,AQID"

    # When fetch_qr returns None, qr_image_url falls back to raw HTTPS URL
    acc_fb = CloudAccountManager(
        SimpleNamespace(async_create_task=asyncio.create_task, data={}),
        store_factory=lambda _k: SimpleNamespace(
            async_load=lambda: asyncio.sleep(0, result=None),
            async_save=lambda _d: asyncio.sleep(0),
            async_remove=lambda: asyncio.sleep(0),
        ),
        login_factory=lambda region, store: _Mgr(),
        sync=lambda api, region: asyncio.sleep(0, result=None),
        fetch_qr=lambda _url: asyncio.sleep(0, result=None),
    )
    res_fb = await acc_fb.async_login_start("cn", "qr")
    assert res_fb["qr_image_url"] == "https://account.xiaomi.com/longPolling/img.png"


@pytest.mark.asyncio
async def test_legacy_finish_sts_cookies_allowlist_and_post_to_cuserid() -> None:
    ep = CloudEndpoints.for_region("cn")
    store = _MemTokenStore()
    sess = _SeqHttpSession(
        [
            # First hop sets EXPIRED + account-scoped serviceToken and redirects to api.io.mi.com
            _FakeHttpResp(
                302,
                headers={"Location": "https://sts.api.io.mi.com/sts?d=1"},
                set_cookies=[
                    "serviceToken=EXPIRED; Domain=account.xiaomi.com",
                    "yetAnotherServiceToken=acc_tok_1234; Domain=account.xiaomi.com",
                ],
            ),
            # Second hop sets api.io.mi.com serviceToken + cUserId
            _FakeHttpResp(
                200,
                set_cookies=[
                    "yetAnotherServiceToken=api_yast_9999; Domain=.api.io.mi.com",
                    "serviceToken=api_st_real_8888; Domain=.api.io.mi.com",
                    "cUserId=c_uid_cookie_42; Domain=.api.io.mi.com",
                    "userId=123456; Domain=.api.io.mi.com",
                ],
            ),
        ]
    )
    auth = LegacyAuth(ep, store, session=sess)  # type: ignore[arg-type]
    await auth._finish(
        {
            "code": 0,
            "ssecurity": "AQIDBA==",
            "location": "https://account.xiaomi.com/sts?ticket=1",
        },
        {"User-Agent": auth.user_agent},
    )
    saved = await store.load("legacy")
    assert saved is not None
    assert saved["service_token"] == "api_st_real_8888"
    assert saved["user_id"] == "123456"
    assert saved["c_user_id"] == "c_uid_cookie_42"

    # Disallowed redirect host rejected
    sess_evil = _SeqHttpSession(
        [_FakeHttpResp(302, headers={"Location": "https://evil.example/sts"})]
    )
    auth_evil = LegacyAuth(ep, _MemTokenStore(), session=sess_evil)  # type: ignore[arg-type]
    with pytest.raises(AuthError, match="disallowed"):
        await auth_evil._finish(
            {"code": 0, "ssecurity": "AQID", "location": "https://account.xiaomi.com/sts"},
            {},
        )

    # LegacyApi._post_to sends cUserId and omits blank userId when only c_user_id exists
    captured_cookies: list[dict[str, str]] = []

    class _CapturePostSession:
        closed = False

        def post(self, url: str, **kwargs: Any) -> Any:
            captured_cookies.append(dict(kwargs.get("cookies") or {}))
            return _FakeHttpResp(200, body=b"{}")

    auth_post = LegacyAuth(ep, store, session=_CapturePostSession())  # type: ignore[arg-type]
    api = LegacyApi(auth_post)
    from unihome.transports.cloud import rc4 as _rc4

    orig_decrypt = _rc4.decrypt
    _rc4.decrypt = lambda _sn, _raw: b'{"code":0,"result":{}}'
    try:
        await api._post_to(
            "/home/device_list",
            {},
            {"ssecurity": "AQIDBA==", "service_token": "tokA", "user_id": "", "c_user_id": "cuid-1"},
        )
        await api._post_to(
            "/home/device_list",
            {},
            {"ssecurity": "AQIDBA==", "service_token": "tokA", "user_id": "uid-2", "c_user_id": "cuid-2"},
        )
    finally:
        _rc4.decrypt = orig_decrypt

    assert captured_cookies[0]["cUserId"] == "cuid-1"
    assert "userId" not in captured_cookies[0]
    assert captured_cookies[1]["userId"] == "uid-2"
    assert captured_cookies[1]["cUserId"] == "cuid-2"


@pytest.mark.asyncio
async def test_legacy_qr_wait_2fa_expired_transient_and_login_manager() -> None:
    ep = CloudEndpoints.for_region("cn")
    # 1. ServerDisconnectedError + HTTP 503 then notificationUrl -> TwoFactorRequired
    sess = _SeqHttpSession(
        [
            aiohttp.ServerDisconnectedError("reset"),
            _FakeHttpResp(503),
            _FakeHttpResp(200, text='&&&START&&&{"code":0,"notificationUrl":"/fe/am/verify?id=1"}'),
        ]
    )
    auth = LegacyAuth(ep, _MemTokenStore(), session=sess)  # type: ignore[arg-type]
    mgr = LoginManager(make_legacy=lambda: auth, ttl=30.0)
    flow_stub = SimpleNamespace(
        id="f1", method="qr", deadline=1e12, state="pending", error="", task=None, oauth_state="", api=None
    )
    await mgr._run_qr(flow_stub, auth, "https://lp.account.xiaomi.com/lp/test")  # type: ignore[arg-type]
    assert flow_stub.state == "error"
    assert "https://account.xiaomi.com/fe/am/verify?id=1" in flow_stub.error

    # 2. Terminal code 70016 fails immediately without looping until deadline
    sess_exp = _SeqHttpSession(
        [_FakeHttpResp(200, text='&&&START&&&{"code":70016,"desc":"QR expired"}')]
    )
    auth_exp = LegacyAuth(ep, _MemTokenStore(), session=sess_exp)  # type: ignore[arg-type]
    with pytest.raises(AuthError, match="expired"):
        await auth_exp.qr_wait("https://lp.account.xiaomi.com/lp/test", deadline=1e12, poll_timeout=1.0)
    assert len(sess_exp.calls) == 1

    # 3. HTTP 410 fails immediately
    sess_410 = _SeqHttpSession([_FakeHttpResp(410)])
    auth_410 = LegacyAuth(ep, _MemTokenStore(), session=sess_410)  # type: ignore[arg-type]
    with pytest.raises(AuthError, match="expired"):
        await auth_410.qr_wait("https://lp.account.xiaomi.com/lp/test", deadline=1e12, poll_timeout=1.0)


@pytest.mark.asyncio
async def test_esphome_api_execute_service_pb_cccd_and_concurrent_futures() -> None:
    # 1. GattCharacteristic.cccd_handle accepts 2902 and 0x2902 short UUIDs
    c_short = GattCharacteristic(uuid="2ade", handle=10, descriptors=[GattDescriptor(uuid="2902", handle=12)])
    c_pref = GattCharacteristic(uuid="2ade", handle=10, descriptors=[GattDescriptor(uuid="0x2902", handle=14)])
    assert c_short.cccd_handle == 12
    assert c_pref.cccd_handle == 14

    # 2. execute_service protobuf fields match ESPHome api.proto
    captured: list[tuple[int, bytes]] = []
    client = EspHomeProxyClient("192.0.2.50", 6053)
    client._connected = True
    client.services["custom_svc"] = EspHomeServiceDef(name="custom_svc", key=0x12345678)

    async def _fake_write_and_drain(packets: list[tuple[int, bytes]], **_kw: Any) -> None:
        captured.extend(packets)

    client._write_and_drain = _fake_write_and_drain  # type: ignore[method-assign]
    ok = await client.execute_service("custom_svc", {"flag": True, "neg": -3, "ratio": 1.5, "msg": "hi"})
    assert ok is True
    assert len(captured) == 1
    _mtype, req_pb = captured[0]
    arg_payloads = [bytes(val) for fnum, wtype, val in pb_iter_views(req_pb) if fnum == 2 and wtype == 2]
    assert len(arg_payloads) == 4
    # bool -> field 1
    assert any(f == 1 and v == 1 for f, wt, v in pb_iter_views(arg_payloads[0]) if wt == 0)
    # int -3 -> field 2 legacy_int and field 5 int_ (sint32 zigzag(-3)=5)
    int_fields = {f: v for f, wt, v in pb_iter_views(arg_payloads[1]) if wt == 0}
    assert 2 in int_fields and int_fields[5] == 5
    # float 1.5 -> field 3 fixed32 IEEE754
    float_fields = {f: bytes(v) for f, wt, v in pb_iter_views(arg_payloads[2]) if wt == 5}
    assert abs(struct.unpack("<f", float_fields[3])[0] - 1.5) < 1e-6
    # str "hi" -> field 4
    str_fields = {f: bytes(v).decode() for f, wt, v in pb_iter_views(arg_payloads[3]) if wt == 2}
    assert str_fields[4] == "hi"

    # 3. Concurrent _pending_one waiters resolve FIFO, and superseding _pending_conn fails older waiter
    client._write_and_drain = lambda packets, **_kw: asyncio.sleep(0)  # type: ignore[method-assign]
    t1 = asyncio.create_task(client._request_one(7, b"", MSG_PING_RESP, timeout=2.0))
    t2 = asyncio.create_task(client._request_one(7, b"", MSG_PING_RESP, timeout=2.0))
    await asyncio.sleep(0.01)
    client._dispatch_packet(MSG_PING_RESP, b"one")
    client._dispatch_packet(MSG_PING_RESP, b"two")
    assert await t1 == b"one"
    assert await t2 == b"two"

    c1 = asyncio.create_task(client.ble_connect(0xAABBCCDDEEFF, timeout=2.0))
    await asyncio.sleep(0.01)
    c2 = asyncio.create_task(client.ble_connect(0xAABBCCDDEEFF, timeout=2.0))
    await asyncio.sleep(0.01)
    with pytest.raises(EspHomeApiError, match="superseded"):
        await c1
    c2.cancel()
    with pytest.raises(asyncio.CancelledError):
        await c2


@pytest.mark.asyncio
async def test_esphome_pool_set_proxies_ignores_metadata_only_updates(tmp_path: Any) -> None:
    pool = EspHomeProxyPool(
        BleAdapter(EventBus()),
        MeshStateStore(tmp_path / "mesh_state.json"),
    )
    pool._running = True
    stopped: list[str] = []
    started: list[str] = []

    async def _never_return() -> None:
        await asyncio.sleep(60)

    old_task = asyncio.create_task(_never_return())
    pool._configs["proxy_1"] = ProxyConfig(host="192.0.2.10", port=6053, name="proxy_1", room="Hall")
    pool._tasks["proxy_1"] = old_task

    orig_stop = pool._stop_proxy_task

    def _spy_stop(key: str) -> None:
        stopped.append(key)
        orig_stop(key)

    pool._stop_proxy_task = _spy_stop  # type: ignore[method-assign]
    pool._proxy_runner = lambda cfg, gen: (started.append(cfg.key) or _never_return())  # type: ignore[method-assign]

    # Metadata-only change (room & mac) must NOT stop/restart running proxy task
    pool.set_proxies(
        [ProxyConfig(host="192.0.2.10", port=6053, name="proxy_1", room="Bedroom", mac="AA:BB:CC:DD:EE:FF")]
    )
    assert stopped == []
    assert pool._configs["proxy_1"].room == "Bedroom"

    # Connection change (host) MUST stop and restart the proxy task
    pool.set_proxies(
        [ProxyConfig(host="192.0.2.11", port=6053, name="proxy_1", room="Bedroom", mac="AA:BB:CC:DD:EE:FF")]
    )
    await asyncio.sleep(0)
    assert stopped == ["proxy_1"]
    assert started == ["proxy_1"]
    pool._stop_proxy_task("proxy_1")
    await asyncio.sleep(0)


def test_semantics_ble_lock_action_and_error() -> None:
    # Legacy 9-byte format stays unchanged
    conv_act = Conv("BLELockAction", "action")
    ts = 1700000123
    legacy_payload = bytes([0x01, 0x02, 0x02, 0x05, 0x00]) + struct.pack("<I", ts)
    res_legacy = decode_conv(conv_act, legacy_payload)
    assert res_legacy == {"action": "unlock", "method_id": 2, "key_id": 5, "timestamp": ts}

    # Alternate Xiaomi Std 9-byte format when b[2] is not a LOCK_ACTIONS2 byte
    alt_payload = struct.pack("<H", 3) + struct.pack("<I", ts) + bytes([1, 2, 1])  # action=1 lock, method=2 fingerprint, pos=1 indoor
    res_alt = decode_conv(conv_act, alt_payload)
    assert res_alt["action"] == "lock"
    assert res_alt["method"] == "fingerprint"
    assert res_alt["timestamp"] == ts

    # BLELockError decodes error name + timestamp while keeping action="error"
    conv_err = Conv("BLELockError", "error")
    err_payload = bytes([9]) + struct.pack("<I", ts)  # Std error 9 = lock_damaged
    assert decode_conv(conv_err, err_payload) == {
        "action": "error",
        "error": "lock_damaged",
        "timestamp": ts,
    }
    assert decode_conv(conv_err, None) == {"action": "error"}


@pytest.mark.asyncio
async def test_account_sync_aborts_ble_bindkey_batch_on_404() -> None:
    called_dids: list[str] = []

    class _FakeApi(CloudApi):
        style = "legacy"

        def account_uid(self) -> str:
            return "1001"

        async def _call(self, path: str, payload: dict[str, Any]) -> Any:
            return {"code": 0, "result": {}}

        async def device_list(self) -> list[DeviceInfo]:
            return [
                DeviceInfo(did="blt.1", name="Lock1", model="xiaomi.lock.test", mac="AA:BB:CC:DD:EE:01", protocol="ble"),
                DeviceInfo(did="blt.2", name="Lock2", model="xiaomi.lock.test", mac="AA:BB:CC:DD:EE:02", protocol="ble"),
                DeviceInfo(did="blt.3", name="Lock3", model="xiaomi.lock.test", mac="AA:BB:CC:DD:EE:03", protocol="ble"),
                DeviceInfo(did="blt.4", name="Lock4", model="xiaomi.lock.test", mac="AA:BB:CC:DD:EE:04", protocol="ble"),
            ]

        async def get_homes(self) -> list[dict[str, Any]]:
            return []

        async def ble_bindkey(self, did: str, *, pdid: int = 1) -> str | None:
            called_dids.append(did)
            if did == "blt.1":
                return "00112233445566778899aabbccddeeff"
            raise CloudError("not found", status=404)

    acc = CloudAccount(_FakeApi(), region="cn", bindkey_concurrency=1, want_central_cert=False)
    snap = await acc.sync_account()
    assert snap.ble_bindkeys == {"blt.1": "00112233445566778899aabbccddeeff"}
    assert called_dids == ["blt.1", "blt.2"]
