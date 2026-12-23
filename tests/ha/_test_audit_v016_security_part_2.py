# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_audit_v016_security' == '__init__' else _il.import_module('.test_audit_v016_security', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

@pytest.mark.parametrize("method", ["qr", "oauth"])
async def test_panel_login_promotes_mode_local_disabled_cloud_to_cloud_auto_fallback(hass, harness, ws, method):
    class _PanelLoginMgr:
        methods = ("qr", "oauth")

        def __init__(self, _region, store):
            self._store = store
            self._flows = {"flow-p0": SimpleNamespace(oauth_state="st-p0")}

        async def start(self, m="qr"):
            return SimpleNamespace(
                flow_id="flow-p0",
                method=m,
                url="https://example.invalid/login",
                qr_image_url="https://example.invalid/qr.png" if m == "qr" else "",
                expires_in=300.0,
            )

        async def poll(self, fid):
            await self._store.save({"kind": "oauth", "access_token": "tok-p0"})
            return SimpleNamespace(flow_id=fid, method="qr", state="done", error="")

        async def submit_oauth_code(self, fid, _code, _state):
            await self._store.save({"kind": "oauth", "access_token": "tok-p0"})
            return SimpleNamespace(flow_id=fid, method="oauth", state="done", error="")

        def take_api(self, _fid):
            return SimpleNamespace(style="oauth", close=lambda: None)

        async def close(self):
            pass

    async def _fake_sync(_api, region, **_kw):
        return AccountSnapshot(
            region=region,
            auth_style="oauth",
            user_id="12345",
            devices=[light_info(token=FAKE_TOKEN)],
            homes=[],
            miio_tokens={"1001": FAKE_TOKEN},
            ble_bindkeys={},
        )

    harness.account_kw = {
        "login_factory": _PanelLoginMgr,
        "sync": _fake_sync,
        "restore": lambda _r, _ts, _t: SimpleNamespace(style="oauth", close=lambda: None),
    }
    harness.add(TransportKind.CLOUD_HTTP, [light_info()])
    harness.add(TransportKind.CLOUD_MQTT, [light_info()])

    entry = await harness.setup(
        mode=MODE_LOCAL,
        options={"transports": {"cloud_http": {"enabled": False}, "cloud_mqtt": {"enabled": False}}},
    )
    assert entry.data[CONF_MODE] == MODE_LOCAL
    assert TransportKind.CLOUD_HTTP not in harness.transports
    assert TransportKind.CLOUD_MQTT not in harness.transports

    _, _, start = await ws("unihome/cloud_login_start", method=method, region="cn")
    assert start["flow_id"] == "flow-p0"

    if method == "qr":
        _, _, done = await ws("unihome/cloud_login_poll", flow_id="flow-p0")
    else:
        _, _, done = await ws(
            "unihome/cloud_oauth_submit",
            flow_id="flow-p0",
            code_or_url="http://homeassistant.local:8123/?code=CODE1&state=st-p0",
        )
    assert done["state"] == "done"
    await hass.async_block_till_done()

    assert entry.data[CONF_MODE] == MODE_CLOUD
    assert entry.options["transports"]["cloud_http"]["enabled"] is None
    assert entry.options["transports"]["cloud_mqtt"]["enabled"] is None
    assert hass.config_entries.reloads == 1
    assert TransportKind.CLOUD_HTTP in harness.transports
    assert TransportKind.CLOUD_MQTT in harness.transports
