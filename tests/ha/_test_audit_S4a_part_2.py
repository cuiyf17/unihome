# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_audit_S4a' == '__init__' else _il.import_module('.test_audit_S4a', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

# ------------------------------------------------------------------ [40], [77], [149], [150] CloudAccountManager


async def test_cloud_logout_vs_renew_race_and_import_xh_atomic(monkeypatch) -> None:
    stores: dict[str, _MemStore] = {}
    mgr = CloudAccountManager(None, store_factory=lambda k: stores.setdefault(k, _MemStore(k)))
    old_api = SimpleNamespace(closed=False)

    async def _close():
        old_api.closed = True

    old_api.close = _close
    mgr.api = old_api
    mgr._allow_session = True
    mgr.data = {"region": "cn", "user_id": "u1", "devices": []}

    sync_started = asyncio.Event()
    sync_release = asyncio.Event()

    async def _slow_sync(_api, _region, **_kw):
        sync_started.set()
        await sync_release.wait()
        return _make_snap(["d1"], uid="u1")

    mgr._sync = _slow_sync
    renew_task = asyncio.create_task(mgr.async_renew())
    await sync_started.wait()

    await mgr.async_logout()
    sync_release.set()
    with pytest.raises(LoginError):
        await renew_task

    assert mgr.logged_in is False
    assert mgr.api is None
    assert old_api.closed is True
    assert stores["unihome.cloud_account"].data == {"logged_out": True}

    # [40] Part 2: async_import_xiaomi_home closes previous api, preserves old devices during _run_sync,
    # and rolls back token_store when _restore fails.
    import custom_components.unihome.migration.import_xh as import_xh_mod

    fake_imported = SimpleNamespace(
        region="cn",
        user_id="u2",
        central_client_id="cid-2",
        central_ca_pem="CA",
        token_record=lambda: {"kind": "oauth", "access_token": "tok2"},
        central_record=lambda: {"client_id": "cid-2", "ca_pem": "CA", "cert_pem": "CERT2"},
    )
    monkeypatch.setattr(import_xh_mod, "async_import_from_ha", AsyncMock(return_value=fake_imported))

    mgr2 = CloudAccountManager(
        SimpleNamespace(config_entries=SimpleNamespace(async_entries=lambda _d: [])),
        store_factory=lambda k: stores.setdefault(k + "_2", _MemStore(k)),
    )
    await mgr2.token_store.save({"access_token": "prev_tok"})
    prev_api = SimpleNamespace(closed=False)

    async def _close_prev():
        prev_api.closed = True

    prev_api.close = _close_prev
    mgr2.api = prev_api
    mgr2.data = {"region": "cn", "user_id": "u_prev", "devices": [{"did": "keep_during_sync"}]}

    # Failed restore must NOT overwrite token_store
    mgr2._restore = lambda *_a: (_ for _ in ()).throw(RuntimeError("restore boom"))
    assert await mgr2.async_import_xiaomi_home() is False
    assert await mgr2.token_store.load() == {"access_token": "prev_tok"}

    # Successful restore keeps prev devices visible during _run_sync, then atomically switches & closes prev_api
    new_api = SimpleNamespace(closed=False)
    seen_dids_during_sync: list[int] = []

    async def _import_sync(_api, _region, **_kw):
        seen_dids_during_sync.append(len(mgr2.data.get("devices") or ()))
        return _make_snap(["imported_dev"], uid="u2")

    mgr2._restore = lambda _r, _ts, _tok: new_api
    mgr2._sync = _import_sync
    assert await mgr2.async_import_xiaomi_home() is True
    assert seen_dids_during_sync == [1]
    assert prev_api.closed is True
    assert mgr2.api is new_api
    assert [d["did"] for d in mgr2.data["devices"]] == ["imported_dev"]
