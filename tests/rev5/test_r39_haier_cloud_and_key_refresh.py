# ruff: noqa: E402, F401, F811, F821, F822
"""Clean-room tests for Haier cloud auth, localKey refresh, UDP 7083 sweep, and WS handlers."""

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
import json
from pathlib import Path
import struct
import sys
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest

_STUBS = str(Path(__file__).resolve().parents[1] / "ha" / "stubs")
if _STUBS not in sys.path:
    sys.path.insert(0, _STUBS)

from tests.ha.conftest import harness, hass, spec_loader, ws  # noqa: E402, F401
from unihome.core.bus import EventBus  # noqa: E402
from unihome.core.types import PropKey, PropValue  # noqa: E402
from unihome.platforms.haier.cloud import (  # noqa: E402
    APP_SOURCES,
    DEFAULT_APP_ID,
    OAUTH_REFRESH_APP_ID,
    TOKEN_REFRESH_MARGIN_S,
    HaierCloudClient,
    HaierCloudDevice,
    HaierCloudError,
    HaierCredentials,
    _sign_request,
)
from unihome.platforms.haier.protocol import HaierProtocolError  # noqa: E402
from unihome.platforms.haier.transport import HaierLanConfig, HaierLanTransport  # noqa: E402
from unihome.platforms.haier.uss import (  # noqa: E402
    INFO_HELLO_RESP,
    TYPE_BYTE_V2,
    HaierUssSession,
    async_udiscovery_sweep,
    build_udiscovery_query,
    decode_uss,
    encode_uss,
    parse_udiscovery_reply,
)
from unihome.transports.base import NotSupported  # noqa: E402
_load_split_part('_test_r39_haier_cloud_and_key_refresh_part_1', globals())
_load_split_part('_test_r39_haier_cloud_and_key_refresh_part_2', globals())


async def test_external_haier_entry_sync_and_retention_after_uninstall(hass: Any) -> None:
    from custom_components.unihome.const import DOMAIN
    from custom_components.unihome.ecosystems.haier_cloud import STORE_KEY, HaierAccountManager

    ext_entry = SimpleNamespace(
        entry_id="haier-ext-1",
        domain="haier",
        title="Haier: 13656037822",
        data={
            "account": {
                "token": SECRET_ATOK,
                "refresh_token": SECRET_RTOK,
                "client_id": "cid-ext",
                "app_source": "wxapp",
                "expires_at": 5000.0,
            }
        },
        options={},
    )
    hass.config_entries.entries["haier-ext-1"] = ext_entry
    entry = SimpleNamespace(entry_id="unihome-e1", options={}, runtime_data=None)

    mgr = HaierAccountManager(hass, entry)
    st1 = await mgr.async_status()
    assert st1["logged_in"] is True
    assert st1["external_haier_detected"] is True
    assert st1["client_id"] == "cid-ext"
    assert st1["account_hint"] == "136****7822"
    _assert_no_secrets(st1)
    assert hass.data["_stores"][STORE_KEY]["unihome-e1"]["refresh_token"] == SECRET_RTOK

    # Removing external haier entry keeps stored UniHome credentials intact.
    hass.config_entries.entries.pop("haier-ext-1", None)
    hass.data[DOMAIN]["_haier_account"].clear()
    mgr2 = HaierAccountManager(hass, entry)
    st2 = await mgr2.async_status()
    assert st2["logged_in"] is True
    assert st2["external_haier_detected"] is False
    assert st2["client_id"] == "cid-ext"

    # Explicit logout stays logged out even if external haier entry reappears.
    hass.config_entries.entries["haier-ext-1"] = ext_entry
    out = await mgr2.async_logout()
    assert out["logged_in"] is False
    hass.data[DOMAIN]["_haier_account"].clear()
    st3 = await HaierAccountManager(hass, entry).async_status()
    assert st3["logged_in"] is False


async def test_ws_haier_probe_actions_and_ws_haier_save_validation(
    hass: Any,
    harness: Any,
    ws: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from custom_components.unihome.const import DOMAIN
    from custom_components.unihome.ecosystems.haier_cloud import INJECT_HAIER_CLOUD

    entry = await harness.setup()

    class _FakeWsCloud:
        async def login_password(self, username: str, password: str, **_kw: Any) -> HaierCredentials:
            if password == "bad":
                raise HaierCloudError("haier_auth", "invalid password")
            return HaierCredentials(
                access_token=SECRET_ATOK,
                refresh_token=SECRET_RTOK,
                client_id="ws-cid",
                expires_at=9_999_999_999.0,
                account_hint="al***@example.com",
            )

        async def ensure_access_token(self, creds: HaierCredentials) -> tuple[str, HaierCredentials, bool]:
            return creds.access_token, creds, False

        async def list_devices(self, creds: HaierCredentials) -> list[HaierCloudDevice]:
            return [HaierCloudDevice("04E229A94F38", "Heater", "LHPA200-1.0HU1", online=True)]

        async def fetch_local_key(self, creds: HaierCredentials, did: str) -> tuple[str, int | None]:
            return SECRET_LKEY, 3

    hass.data.setdefault(DOMAIN, {})[INJECT_HAIER_CLOUD] = _FakeWsCloud()

    async def fake_sweep(*_a: Any, **_kw: Any) -> list[Any]:
        return [
            SimpleNamespace(
                device_id="04E229A94F38",
                host="192.0.2.77",
                port=56800,
                firmware=("1.0",),
                protocol_tag="uSSv2",
                sdk_version="2.0.0",
            )
        ]

    monkeypatch.setattr("custom_components.unihome.ecosystems.haier_cloud.async_udiscovery_sweep", fake_sweep)

    probed_args: list[dict[str, Any]] = []

    async def fake_probe_haier_lan(**kwargs: Any) -> dict[str, Any]:
        probed_args.append(kwargs)
        return {"ok": True, "protocol": "uss", "attrs": {"power": True}}

    monkeypatch.setattr("unihome.platforms.haier.probe_haier_lan", fake_probe_haier_lan)

    # ws_haier_save: validation rejects port=0 and port=True.
    _c, _i, err_zero = await ws("unihome/haier_save", host="192.0.2.77", port=0)
    assert err_zero[0] == "invalid_args"
    _c, _i, err_bool = await ws("unihome/haier_save", host="192.0.2.77", port=True)
    assert err_bool[0] in ("invalid_args", "invalid_format")

    # ws_haier_save: saves device + localkey_version and redacts key in response.
    _c, _i, saved = await ws(
        "unihome/haier_save",
        host="192.0.2.77",
        port=56800,
        mac="04E229A94F38",
        key=SECRET_LKEY,
        localkey_version=3,
        name="Water Heater",
    )
    assert saved["ok"] is True
    assert saved["haier_lan"][0]["has_key"] is True
    assert saved["haier_lan"][0]["localkey_version"] == 3
    _assert_no_secrets(saved)
    await hass.async_block_till_done()

    # Probe resolves masked key "***" from stored options.
    _c, _i, probe_res = await ws("unihome/haier_probe", action="probe", host="192.0.2.77", key="***")
    assert probe_res["ok"] is True
    assert probed_args[-1]["key"] == SECRET_LKEY

    # Discover, account_status, login (error + success), sync, logout actions.
    _c, _i, disc_res = await ws("unihome/haier_probe", action="discover")
    assert disc_res["ok"] is True and disc_res["discovered"][0]["device_id"] == "04E229A94F38"

    _c, _i, st_res = await ws("unihome/haier_probe", action="account_status")
    assert st_res["ok"] is True and st_res["haier_account"]["logged_in"] is False

    _c, _i, bad_login = await ws(
        "unihome/haier_probe", action="login", username="alice@example.com", password="bad"
    )
    assert bad_login[0] == "haier_auth"

    _c, _i, login_res = await ws(
        "unihome/haier_probe", action="login", username="alice@example.com", password=SECRET_PW
    )
    assert login_res["ok"] is True
    assert login_res["haier_account"]["logged_in"] is True
    assert login_res["haier_account"]["has_refresh_token"] is True
    _assert_no_secrets(login_res)
    await hass.async_block_till_done()

    _c, _i, sync_res = await ws("unihome/haier_probe", action="sync")
    assert sync_res["ok"] is True and sync_res["haier_lan"][0]["has_key"] is True
    _assert_no_secrets(sync_res)
    await hass.async_block_till_done()

    _c, _i, logout_res = await ws("unihome/haier_probe", action="logout")
    assert logout_res["ok"] is True and logout_res["haier_account"]["logged_in"] is False

    # delete_host removes device cleanly.
    _c, _i, del_res = await ws("unihome/haier_save", delete_host="192.0.2.77")
    assert del_res["ok"] is True and del_res["haier_lan"] == []
    await hass.async_block_till_done()
    assert entry.runtime_data.option("haier")["devices"] == []


def test_china_gateway_ssl_cn_only_hostname_verification() -> None:
    import ssl

    from unihome.platforms.haier.uss import (
        _china_gateway_ssl_context,
        _verify_gateway_peer_hostname,
    )

    ctx = _china_gateway_ssl_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is False

    class _FakeSsl:
        def __init__(self, cert: dict[str, Any]) -> None:
            self._cert = cert

        def getpeercert(self) -> dict[str, Any]:
            return self._cert

    class _FakeWriter:
        def __init__(self, cert: dict[str, Any]) -> None:
            self._ssl = _FakeSsl(cert)

        def get_extra_info(self, name: str) -> Any:
            return self._ssl if name == "ssl_object" else None

    _verify_gateway_peer_hostname(
        _FakeWriter({"subject": ((("commonName", "gw.haier.net"),),)}),  # type: ignore[arg-type]
        "gw.haier.net",
    )
    _verify_gateway_peer_hostname(
        _FakeWriter({"subjectAltName": (("DNS", "gw.haier.net"),)}),  # type: ignore[arg-type]
        "gw.haier.net",
    )
    with pytest.raises(HaierProtocolError):
        _verify_gateway_peer_hostname(
            _FakeWriter({"subject": ((("commonName", "evil.example"),),)}),  # type: ignore[arg-type]
            "gw.haier.net",
        )
    with pytest.raises(HaierProtocolError):
        _verify_gateway_peer_hostname(
            _FakeWriter({"subjectAltName": (("DNS", "evil.example"),)}),  # type: ignore[arg-type]
            "gw.haier.net",
        )


async def test_haier_list_devices_uses_product_name_and_type_for_washer() -> None:
    """Casarte/Haier appliances without deviceModel must use productNameT/productCodeT/deviceType, never LHPA200."""
    from unihome.platforms.haier.cloud import HaierCloudClient, HaierCredentials

    class _FakeResp:
        status = 200

        def __init__(self, payload: dict[str, Any]) -> None:
            self._payload = payload
            self.content = self

        async def read(self, _limit: int = -1) -> bytes:
            import json as _j

            return _j.dumps(self._payload).encode()

        async def __aenter__(self) -> _FakeResp:
            return self

        async def __aexit__(self, *_a: Any) -> None:
            return None

    class _FakeSess:
        def request(self, _method: str, _url: str, **_kw: Any) -> _FakeResp:
            return _FakeResp(
                {
                    "retCode": "00000",
                    "deviceinfos": [
                        {
                            "deviceId": "3429efd175ea",
                            "deviceName": "卡萨帝洗衣机",
                            "productNameT": "C8 HD13L5EU1",
                            "productCodeT": "CD0B40000",
                            "deviceType": "洗衣机",
                            "isOnline": True,
                            "wifiType": "2008610800820324020000000000000000000000",
                        }
                    ],
                }
            )

    creds = HaierCredentials(
        access_token="tok",
        refresh_token="rtok",
        client_id="cid-1",
        app_source="wxapp",
        expires_at=9999999999.0,
    )
    devs = await HaierCloudClient(_FakeSess()).list_devices(creds)
    assert len(devs) == 1
    assert devs[0].device_id == "3429EFD175EA"
    assert devs[0].model == "C8 HD13L5EU1"
    assert devs[0].product_code == "CD0B40000"


async def test_haier_login_retry_sync_isolation_and_wxapp_fallback(
    hass: Any,
    harness: Any,
    ws: Any,
) -> None:
    """Transient timeouts retry with Connection: close, post-login sync timeouts keep session logged in, and wxapp refresh_token falls back cleanly."""
    from custom_components.unihome.const import DOMAIN
    from custom_components.unihome.ecosystems.haier_cloud import INJECT_HAIER_CLOUD, HaierAccountManager

    calls: list[dict[str, Any]] = []

    def retry_handler(_method: str, _url: str, kw: dict[str, Any]) -> Any:
        calls.append(dict(kw["headers"]))
        if len(calls) == 1:
            raise TimeoutError("stalled edge IP")
        return _FakeResponse(
            200,
            {
                "retCode": "00000",
                "data": {
                    "tokenInfo": {
                        "accountToken": SECRET_ATOK,
                        "refreshToken": SECRET_RTOK,
                        "expiresIn": 3600,
                    }
                },
            },
        )

    client_retry = HaierCloudClient(_FakeHttpSession(retry_handler), retries=2)
    creds = await client_retry.login_password("alice@example.com", SECRET_PW, app_source="haier")
    assert creds.access_token == SECRET_ATOK
    assert creds.app_source == "app"
    assert len(calls) == 2
    assert calls[1].get("Connection") == "close"

    # Exhausted retries surface haier_timeout naming host without leaking secrets.
    client_dead = HaierCloudClient(_FakeHttpSession(lambda *_a: TimeoutError("dead")), retries=2)
    with pytest.raises(HaierCloudError) as to_err:
        await client_dead.login_password("alice@example.com", SECRET_PW)
    assert to_err.value.code == "haier_timeout"
    assert "zj.haier.net" in str(to_err.value)
    _assert_no_secrets(str(to_err.value))

    # Post-login device sync timeout must not fail ws_haier_probe(action="login").
    await harness.setup()

    class _LoginOkSyncTimeoutCloud:
        async def login_password(self, username: str, password: str, **_kw: Any) -> HaierCredentials:
            return HaierCredentials(
                access_token=SECRET_ATOK,
                refresh_token=SECRET_RTOK,
                client_id="cid-sync-to",
                expires_at=9_999_999_999.0,
                account_hint="al***@example.com",
            )

        async def ensure_access_token(self, c: HaierCredentials) -> tuple[str, HaierCredentials, bool]:
            return c.access_token, c, False

        async def list_devices(self, _c: HaierCredentials) -> list[HaierCloudDevice]:
            raise HaierCloudError("haier_timeout", "Haier cloud request timed out (uws.haier.net)")

        async def refresh_tokens(self, c: HaierCredentials) -> HaierCredentials:
            if c.app_source != "wxapp":
                raise HaierCloudError("haier_auth", "Haier API error 43005")
            return HaierCredentials(
                access_token=f"{SECRET_ATOK}-wx",
                refresh_token=SECRET_RTOK,
                client_id=c.client_id,
                app_source="wxapp",
                expires_at=9_999_999_999.0,
            )

    hass.data.setdefault(DOMAIN, {})[INJECT_HAIER_CLOUD] = _LoginOkSyncTimeoutCloud()
    _c, iden, res = await ws(
        "unihome/haier_probe",
        action="login",
        username="alice@example.com",
        password=SECRET_PW,
    )
    assert iden not in _c.errors
    assert res["ok"] is True
    assert res["haier_account"]["logged_in"] is True
    assert res["sync_error_code"] == "haier_timeout"
    assert "uws.haier.net" in res["sync_error"]
    _assert_no_secrets(res)

    # Refresh-token login with app_source="app" or "haier" falls back to "wxapp" when 43005 rejects wrong appId.
    mgr = HaierAccountManager(hass, SimpleNamespace(entry_id="e-wx", options={}, runtime_data=None))
    pub = await mgr.async_login(refresh_token=SECRET_RTOK, app_source="haier")
    assert pub["logged_in"] is True and pub["app_source"] == "wxapp"
