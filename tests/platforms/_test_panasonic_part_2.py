# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_panasonic' == '__init__' else _il.import_module('.test_panasonic', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def test_ecosystem_lan_brands_and_cloud_store_isolation(tmp_path) -> None:
    from homeassistant.helpers.storage import Store

    # Stub Store in-memory for tests/ha/stubs if needed
    saved_stores: dict[str, dict] = {}

    async def _store_load(self):
        return saved_stores.get(self.key)

    async def _store_save(self, data):
        saved_stores[self.key] = dict(data)

    entry = SimpleNamespace(entry_id="e_pana", data={}, options={})
    hass = SimpleNamespace(
        data={},
        config_entries=SimpleNamespace(
            async_entries=lambda dom: (
                [SimpleNamespace(entry_id="e_ech", title="Panasonic AC", data={"host": "10.0.0.60"}, options={}, source="user")]
                if dom == "echonetlite"
                else []
            ),
            async_update_entry=lambda ent, options=None: setattr(ent, "options", options or {}),
        ),
    )

    hints = extract_ha_brand_hints(hass)
    assert any(h["brand"] == "panasonic" and h["ready_zero_key"] is True for h in hints)

    async def _none():
        return []

    scan = await async_scan_lan_brands(
        hass,
        {},
        discoverers={
            b: (
                (lambda: asyncio.sleep(0, result=[
                    EchonetDiscoveryInfo(
                        host="10.0.0.61",
                        port=3610,
                        manufacturer_code="00000B",
                        uid="UID1",
                        eojs=((0x01, 0x30, 0x01),),
                        primary_eoj=(0x01, 0x30, 0x01),
                        model="panasonic.ac.lan",
                        name="Panasonic ECHONET AC",
                    ),
                    TaiseiaDiscoveryInfo(
                        host="10.0.0.62",
                        port=TAISEIA_PORT,
                        mac="11:22:33:44:55:66",
                        device_id="112233445566",
                        type_id=1,
                        model="panasonic.ac.lan",
                        name="CZ-T006",
                    ),
                ]))
                if b == "panasonic"
                else _none
            )
            for b in (*LAN_BRANDS, "aqara")
        },
    )
    pana_rows = [r for r in scan["discovered"] if r["brand"] == "panasonic"]
    assert len(pana_rows) == 2
    assert all(r["ready_zero_key"] is True for r in pana_rows)

    def _cloud_handler(url: str, body: dict, headers: dict, ssl_obj):
        if url.endswith("/UsrGetToken"):
            return {"results": {"token": "T1"}}
        if url.endswith("/UsrLogin"):
            return {"results": {"usrId": "u_cn", "ssId": "ss_secret", "familyId": "f1", "realFamilyId": "rf1"}}
        if url.endswith("/UsrGetBindDevInfo"):
            return {
                "results": {
                    "devList": [
                        {
                            "deviceId": "AA_0820_01",
                            "params": {"token": "secret_dev_tok", "devSubTypeId": "FV-54BA1C", "deviceName": "Bath Heater"},
                        }
                    ]
                }
            }
        raise AssertionError(url)

    mock_http = _MockCloudHttpSession(_cloud_handler)
    sess = PanasonicChinaSession(mock_http)
    hass.data["unihome"] = {"panasonic_cloud_session": sess}

    with patch.object(Store, "async_load", _store_load), patch.object(Store, "async_save", _store_save):
        res = await async_handle_lan_brands_action(
            hass,
            entry,
            None,
            "panasonic_cloud_login",
            {"protocol": "lan_brands", "action": "panasonic_cloud_login", "config": {"username": "13800138000", "password": "pw"}},
        )
        assert res["ok"] is True and res["synced"] == 1
        assert res["panasonic_account"]["logged_in"] is True
        # Secrets must ONLY be in Store, NEVER in entry.options or WS return
        opts_dump = repr(entry.options)
        res_dump = repr(res)
        for secret in ("secret_dev_tok", "ss_secret", '"pw"'):
            assert secret not in opts_dump
            assert secret not in res_dump

        # Save a LAN device and confirm cloud_devices are preserved
        save_res = await async_handle_lan_brands_action(
            hass,
            entry,
            None,
            "save",
            {"protocol": "lan_brands", "action": "save", "brand": "panasonic", "config": {"host": "10.0.0.62", "port": TAISEIA_PORT, "protocol": "taiseia"}},
        )
        assert save_res["ok"] is True
        assert len(entry.options["panasonic"]["cloud_devices"]) == 1
        assert len(entry.options["panasonic"]["devices"]) == 1
        assert "panasonic" in build_lan_brands_summary(hass, entry.options)["brands"]

        # Logout clears Store & cloud_devices while preserving LAN device
        out_res = await async_handle_lan_brands_action(
            hass,
            entry,
            None,
            "panasonic_cloud_logout",
            {"protocol": "lan_brands", "action": "panasonic_cloud_logout"},
        )
        assert out_res["ok"] is True
        assert entry.options["panasonic"]["cloud_devices"] == []
        assert len(entry.options["panasonic"]["devices"]) == 1
        assert entry.options["panasonic"]["enabled"] is True

        # Confirm manager singleton reuse without error
        assert panasonic_manager(hass, entry) is panasonic_manager(hass, entry)
