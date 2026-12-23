# ruff: noqa: E402, F401, F811, F821, F822
"""R15 Lane 1 (r15-cloud) regression tests: Mijia Root ASN.1, 2-cert CA, PinningCertProvider,
split devices, shared homes/pagination, MQTTv5 + auth errors, import_xh & login/reauth lifecycle."""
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


import asyncio
import datetime
import hashlib
import json
import ssl
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography import x509

ROOT = Path(__file__).resolve().parents[2]
for p in (str(ROOT / "tests" / "ha" / "stubs"), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from tests.cloud.fakes import FAKE_CLIENT_ID, FakeBroker, FakeCloud  # noqa: E402
from tests.cloud.test_oauth_http import logged_in  # noqa: E402
from tests.helpers import guard_loopback, self_signed  # noqa: E402
_load_split_part('_test_r15_cloud_certs_part_1', globals())
_load_split_part('_test_r15_cloud_certs_part_2', globals())


async def test_oauth_webhook_ignores_missing_params_and_gc_logins(hass, monkeypatch):
    from custom_components.unihome.core.cloud import CloudAccountManager
    from unihome.transports.cloud.account import AccountSnapshot

    registered: dict[str, Any] = {}
    wh_mod = SimpleNamespace(
        async_register=lambda _h, _d, _n, wid, handler, **_kw: registered.setdefault(wid, handler),
        async_unregister=lambda _h, wid: registered.pop(wid, None),
    )
    monkeypatch.setitem(sys.modules, "homeassistant.components.webhook", wh_mod)

    submitted: list[tuple[str, str]] = []

    class _FakeMgr:
        methods = ["qr", "oauth"]

        def __init__(self):
            self._flows = {"f1": SimpleNamespace(oauth_state="st-ok", state="pending")}
            self.closed = False

        async def start(self, method="oauth"):
            return SimpleNamespace(
                flow_id="f1",
                method=method,
                url="https://account.xiaomi.com/oauth2/authorize?redirect_uri=http%3A%2F%2Fhomeassistant.local%3A8123%2Fapi%2Fwebhook%2Fwh1234&state=st-ok",
                qr_image_url="",
                expires_in=300,
            )

        async def _gc(self):
            pass

        async def submit_oauth_code(self, fid, code, state):
            submitted.append((code, state))
            return SimpleNamespace(flow_id=fid, method="oauth", state="done", error="")

        def take_api(self, fid):
            return SimpleNamespace(style="oauth", auth=None, close=lambda: asyncio.sleep(0))

        async def close(self):
            self.closed = True

    mgr = _FakeMgr()
    acc = CloudAccountManager(
        hass,
        store_factory=lambda _k: _MemStore(),
        login_factory=lambda _r, _s: mgr,
        sync=lambda _a, region, **_kw: asyncio.sleep(0, result=AccountSnapshot(region=region, auth_style="oauth", user_id="1")),
    )
    await acc.async_login_start("cn", "oauth")
    handler = registered["wh1234"]
    resp_missing = await handler(hass, "wh1234", SimpleNamespace(query={"code": "only-code"}))
    assert resp_missing.status == 200 and submitted == []

    # State mismatch via async_oauth_submit keeps flow alive for valid callback
    bad = await acc.async_oauth_submit("f1", "http://127.0.0.1/?code=C1&state=wrong")
    assert bad["state"] == "error" and "f1" in acc._logins

    ok = await acc.async_oauth_submit("f1", "http://127.0.0.1/?code=C1&state=st-ok")
    assert ok["state"] == "done" and submitted == [("C1", "st-ok")]

    # _gc_logins evicts expired flows
    mgr2 = _FakeMgr()
    mgr2._flows["f1"].state = "expired"
    acc._logins["f-exp"] = (mgr2, "cn")
    mgr2._flows["f-exp"] = SimpleNamespace(state="expired")
    await acc._gc_logins()
    assert "f-exp" not in acc._logins and mgr2.closed is True
    await acc.async_close()


async def test_live_api_and_cloud_mqtt_reauth_hot_swap():
    from custom_components.unihome.core.cloud import LiveCloudApi
    from unihome.core.bus import EventBus
    from unihome.transports.cloud.api import AuthError
    from unihome.transports.cloud.mqtt_transport import CloudMqttTransport
    from unihome.transports.cloud.regions import CloudEndpoints

    auth_reports: list[BaseException] = []
    acc = SimpleNamespace(api=None, report_auth_error=auth_reports.append)

    class _OldApi:
        async def ping(self):
            acc.api = _NewApi()
            raise AuthError("stale session")

    class _NewApi:
        async def ping(self):
            raise AuthError("current session expired")

    acc.api = _OldApi()
    live = LiveCloudApi(acc)
    with pytest.raises(AuthError):
        await live.ping()
    assert auth_reports == []

    with pytest.raises(AuthError):
        await live.ping()
    assert len(auth_reports) == 1

    stopped: list[str] = []
    started: list[str] = []

    class _FakeClient:
        def __init__(self, *a, **kw):
            self.connected = False

        async def start(self):
            started.append("start")

        async def stop(self):
            stopped.append("stop")

    ep = CloudEndpoints.for_region("cn")
    old_oauth = SimpleNamespace(endpoints=ep, device_id="ha.dev1", client_id="c1", access_token=None)
    new_oauth = SimpleNamespace(endpoints=ep, device_id="ha.dev1", client_id="c2")

    async def _old_tok(**_kw):
        raise AuthError("retired")

    async def _new_tok(**_kw):
        return "tok-2"

    old_oauth.access_token = _old_tok
    new_oauth.access_token = _new_tok
    mqtt_errors: list[BaseException] = []
    tr = CloudMqttTransport(
        EventBus(), old_oauth, client_uuid="u1", on_auth_error=mqtt_errors.append, client_factory=_FakeClient
    )
    tr._stopped = False
    await tr.update_oauth(new_oauth)
    assert started == ["start"] and stopped == ["stop"]
    assert await tr._credentials() == ("c2", "tok-2")

    # In-flight AuthError on retired oauth handle after swap must not fire on_auth_error
    async def _retire_then_fail(**_kw):
        tr.oauth = new_oauth
        raise AuthError("retired")

    old_oauth.access_token = _retire_then_fail
    tr.oauth = old_oauth
    with pytest.raises(ConnectionError):
        await tr._credentials()
    assert tr.oauth is new_oauth and mqtt_errors == []

    # Clearing oauth stops transport without firing on_auth_error
    await tr.update_oauth(None)
    assert tr._stopped is True
    with pytest.raises(ConnectionError):
        await tr._credentials()
    assert mqtt_errors == []


@pytest.mark.asyncio
async def test_live_cloud_api_open_close_when_logged_out():
    from custom_components.unihome.core.cloud import LiveCloudApi
    from unihome.core.bus import EventBus
    from unihome.transports.cloud.http_transport import CloudHttpTransport

    events: list[str] = []

    class _InnerApi:
        async def open(self):
            events.append("open")

        async def close(self):
            events.append("close")

    acc = SimpleNamespace(api=None, report_auth_error=lambda _e: None)
    live = LiveCloudApi(acc)
    # Logged out (api is None): open/close must be clean no-ops, never AttributeError
    await live.open()
    await live.close()
    assert events == []

    tr = CloudHttpTransport(EventBus(), live, list_on_start=False, refresh_interval_s=0)
    tr.health.connected = True
    tr.health.state = "connected"
    await tr.stop()
    assert tr.health.connected is False
    assert tr.health.state == "idle"

    # When logged in, open/close delegate to the underlying session
    acc.api = _InnerApi()
    await live.open()
    await live.close()
    assert events == ["open", "close"]

