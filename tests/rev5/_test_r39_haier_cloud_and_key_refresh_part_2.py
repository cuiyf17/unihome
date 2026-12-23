# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_r39_haier_cloud_and_key_refresh' == '__init__' else _il.import_module('.test_r39_haier_cloud_and_key_refresh', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def test_haier_account_manager_store_login_sync_refresh_and_logout(
    hass: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from custom_components.unihome.const import DOMAIN
    from custom_components.unihome.ecosystems.haier_cloud import (
        INJECT_HAIER_CLOUD,
        STORE_KEY,
        HaierAccountManager,
        haier_manager,
    )

    hot_updates: list[tuple[str, str, int | None]] = []

    class _FakeHaierTransport:
        def hot_update_key(self, dev: str, key: str, vers: int | None = None) -> bool:
            hot_updates.append((dev, key, vers))
            return True

    entry = SimpleNamespace(
        entry_id="entry-haier-1",
        options={"haier": {"enabled": False, "devices": []}},
        runtime_data=None,
    )
    monkeypatch.setattr(
        hass.config_entries,
        "async_update_entry",
        lambda ent, options=None, **_kw: setattr(ent, "options", dict(options or {})),
    )

    class _FakeCloud:
        def __init__(self) -> None:
            self.calls: list[str] = []

        async def login_password(self, username: str, password: str, **_kw: Any) -> HaierCredentials:
            self.calls.append("login_password")
            return HaierCredentials(
                access_token=SECRET_ATOK,
                refresh_token=SECRET_RTOK,
                client_id="cid-mgr",
                expires_at=9_999_999_999.0,
                account_hint="138****5678",
            )

        async def refresh_tokens(self, creds: HaierCredentials) -> HaierCredentials:
            self.calls.append("refresh_tokens")
            return HaierCredentials(
                access_token=f"{SECRET_ATOK}-refreshed",
                refresh_token=creds.refresh_token,
                client_id=creds.client_id,
                expires_at=9_999_999_999.0,
                account_hint=creds.account_hint,
            )

        async def ensure_access_token(self, creds: HaierCredentials) -> tuple[str, HaierCredentials, bool]:
            self.calls.append("ensure_access_token")
            return creds.access_token, creds, False

        async def list_devices(self, creds: HaierCredentials) -> list[HaierCloudDevice]:
            self.calls.append("list_devices")
            return [
                HaierCloudDevice("04E229A94F38", "Hot Water", "LHPA200-1.0HU1", online=True),
            ]

        async def fetch_local_key(self, creds: HaierCredentials, did: str) -> tuple[str, int | None]:
            self.calls.append(f"fetch_local_key:{did}")
            return NEW_LKEY, 7

    fake_cloud = _FakeCloud()
    hass.data.setdefault(DOMAIN, {})[INJECT_HAIER_CLOUD] = fake_cloud

    mgr = haier_manager(hass, entry)
    assert haier_manager(hass, entry) is mgr

    # Password login persists to Store and returns redacted public dict.
    pub = await mgr.async_login(username="13800135678", password=SECRET_PW)
    assert pub["logged_in"] is True
    assert pub["has_refresh_token"] is True
    assert pub["account_hint"] == "138****5678"
    _assert_no_secrets(pub)
    assert hass.data["_stores"][STORE_KEY][entry.entry_id]["refresh_token"] == SECRET_RTOK

    # Clearing in-memory cache verifies Store reload on a new manager instance.
    hass.data[DOMAIN]["_haier_account"].clear()
    mgr_reloaded = HaierAccountManager(hass, entry)
    status_reloaded = await mgr_reloaded.async_status()
    assert status_reloaded["logged_in"] is True
    assert status_reloaded["has_refresh_token"] is True
    assert status_reloaded["account_hint"] == "138****5678"
    _assert_no_secrets(status_reloaded)

    # Refresh token login (without access_token) calls refresh_tokens; access_token login seeds directly.
    await mgr.async_login(refresh_token=SECRET_RTOK, username="13800135678")
    assert "refresh_tokens" in fake_cloud.calls
    tok_pub = await mgr.async_login(access_token=SECRET_ATOK, username="user@example.com")
    assert tok_pub["logged_in"] is True and tok_pub["has_refresh_token"] is False
    with pytest.raises(HaierCloudError):
        await mgr.async_login()

    # Sync combines LAN UDP discovery + cloud inventory + localKey fetch and hot-updates transport.
    async def fake_sweep(*_a: Any, **_kw: Any) -> list[Any]:
        return [
            SimpleNamespace(device_id="04E229A94F38", host="192.0.2.77", port=56800),
        ]

    monkeypatch.setattr("custom_components.unihome.ecosystems.haier_cloud.async_udiscovery_sweep", fake_sweep)
    rt = SimpleNamespace(
        applied_options={},
        stack=SimpleNamespace(transports=[_FakeHaierTransport()]),
    )
    entry.runtime_data = rt
    sync_res = await mgr.async_sync_devices(rt)
    assert sync_res["ok"] is True
    assert sync_res["haier_lan"][0]["has_key"] is True
    assert sync_res["haier_lan"][0]["localkey_version"] == 7
    assert "key" not in sync_res["haier_lan"][0]
    _assert_no_secrets(sync_res)
    assert entry.options["haier"]["devices"][0]["key"] == NEW_LKEY
    assert hot_updates[-1] == ("04E229A94F38", NEW_LKEY, 7)

    # Key rotation recovery updates options, applied_options, and live transport.
    hot_updates.clear()
    refreshed = await mgr.async_refresh_local_key("04:E2:29:A9:4F:38")
    assert refreshed == (NEW_LKEY, 7)
    assert rt.applied_options["haier"]["devices"][0]["localkey_version"] == 7
    assert hot_updates == [("04E229A94F38", NEW_LKEY, 7)]

    # Logout clears stored tokens cleanly and marks detached_external=True.
    out = await mgr.async_logout()
    assert out["logged_in"] is False and out["has_refresh_token"] is False
    assert hass.data["_stores"][STORE_KEY][entry.entry_id]["access_token"] == ""
    assert hass.data["_stores"][STORE_KEY][entry.entry_id]["refresh_token"] == ""
    assert hass.data["_stores"][STORE_KEY][entry.entry_id]["detached_external"] is True
