# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_r15_cloud_certs' == '__init__' else _il.import_module('.test_r15_cloud_certs', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def test_import_xh_multi_entry_and_login_reauth_flow_fixes(hass, tmp_path: Path):
    from custom_components.unihome.core.cloud import CloudAccountManager
    from custom_components.unihome.config_flow import UniHomeConfigFlow
    from custom_components.unihome.migration.import_xh import discover_xiaomi_home_storage
    from unihome.transports.cloud.account import default_central_cn

    # 1) import_xh maps {(uid, region): entry_data} per candidate (Entry #1 meta does not leak to Entry #2)
    xh = tmp_path / ".storage" / "xiaomi_home"
    for uid, reg, tok in (("1111", "cn", "tok-1"), ("2222", "de", "tok-2")):
        p = xh / "miot_config" / f"{uid}_{reg}.dict"
        p.parent.mkdir(parents=True, exist_ok=True)
        body = json.dumps({"auth_info": {"access_token": tok, "refresh_token": "ref", "expires_ts": 4_000_000_000}}).encode()
        p.write_bytes(body + hashlib.sha256(body).digest())
    cert_dir = xh / "cert"
    cert_dir.mkdir(parents=True, exist_ok=True)
    vdid2 = "8877665544332211"
    c2, k2 = self_signed(default_central_cn("2222", vdid2), valid_for=datetime.timedelta(days=1))
    (cert_dir / "2222_de.cert").write_bytes(c2)
    (cert_dir / "2222_de.key").write_bytes(k2)
    (tmp_path / ".storage" / "core.config_entries").write_text(json.dumps({
        "data": {"entries": [
            {"domain": "xiaomi_home", "data": {"uid": "9999", "cloud_server": "us", "virtual_did": "wrong-vid",
                                               "oauth_redirect_url": "http://entry1.local/cb"}},
            {"domain": "xiaomi_home", "data": {"uid": "2222", "cloud_server": "de", "virtual_did": vdid2,
                                               "oauth_redirect_url": "http://entry2.local/cb"}},
        ]}
    }), encoding="utf-8")
    imp = discover_xiaomi_home_storage(tmp_path)
    assert imp is not None and imp.user_id == "2222" and imp.region == "de"
    assert imp.redirect_uri == "http://entry2.local/cb"
    assert imp.central_client_id == vdid2

    # 2) _central_pem returns "-" when central.client_id is missing
    acc = CloudAccountManager(hass, store_factory=lambda _k: _MemStore(), client_id="cid-1")
    acc.data = {"central": {"cert_pem": "CERT", "client_id": ""}}
    assert acc._central_pem() == "-"

    # 3) login_flow: region saved on FIELD_SKIP, prior QR cancelled on region switch, async_remove cleans up
    cancelled: list[str] = []
    closed: list[int] = []

    class _FakeFlowAcc:
        def __init__(self):
            self.client_id = ""
            self.n = 0
            self.marked_out = False

        async def async_login_start(self, region, method):
            self.n += 1
            return {"flow_id": f"f-{region}-{self.n}", "qr_image_url": "data:x", "url": "https://x"}

        async def async_login_cancel(self, fid):
            cancelled.append(fid)

        async def async_mark_logged_out(self):
            self.marked_out = True

        async def async_close(self):
            closed.append(1)

    fake_acc = _FakeFlowAcc()
    hass.data.setdefault("unihome", {})["account_factory"] = lambda _h, _e: fake_acc
    flow = UniHomeConfigFlow()
    flow.hass = hass
    flow.context = {}
    await flow.async_step_cloud_qr()
    await flow.async_step_cloud_qr({"region": "de"})
    assert cancelled == ["f-cn-1"]
    res_skip = await flow.async_step_cloud_qr({"region": "sg", "skip_login": True})
    assert res_skip["options"]["cloud_region"] == "sg"
    assert res_skip["options"]["auto_import_xh"] is False and len(closed) == 1

    # async_remove cancels pending reauth login
    class _FakeReauthAcc:
        data = {"region": "de", "auth_style": "oauth"}
        methods = lambda _self, _r: ["qr", "oauth"]  # noqa: E731

        async def async_login_start(self, region, method):
            assert method == "oauth"
            return {"flow_id": "reauth-f1", "qr_image_url": "", "url": "https://oauth.example/auth"}

        async def async_oauth_submit(self, fid, code_or_url):
            assert fid == "reauth-f1" and "code=OK" in code_or_url
            return {"state": "done"}

        async def async_login_cancel(self, fid):
            cancelled.append(fid)

    reauth_acc = _FakeReauthAcc()
    entry = SimpleNamespace(entry_id="e1", options={}, runtime_data=SimpleNamespace(account=reauth_acc))
    hass.config_entries.entries["e1"] = entry
    rflow = UniHomeConfigFlow()
    rflow.hass = hass
    rflow.context = {"entry_id": "e1"}
    rform = await rflow.async_step_reauth()
    assert rform["type"] == "form" and rform["step_id"] == "reauth_oauth"
    assert rform["description_placeholders"] == {"url": "https://oauth.example/auth"}
    assert rflow._reauth_method == "oauth"
    rflow.async_remove()
    await hass.async_block_till_done()
    assert "reauth-f1" in cancelled

    # OAuth reauth submits code_or_url directly and aborts reauth_successful
    rflow2 = UniHomeConfigFlow()
    rflow2.hass = hass
    rflow2.context = {"entry_id": "e1"}
    rform2 = await rflow2.async_step_reauth()
    assert rform2["step_id"] == "reauth_oauth"
    done = await rflow2.async_step_reauth_oauth({"code_or_url": "http://127.0.0.1/?code=OK"})
    assert done == {"type": "abort", "reason": "reauth_successful"}
