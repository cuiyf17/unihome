# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_r2_cc_ha' == '__init__' else _il.import_module('.test_r2_cc_ha', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def test_r2_5_ws_smartcore_hap_matter_gemini_actions(hass) -> None:
    conn = FakeConnection()
    hap = SimpleNamespace(
        async_scan_legacy=AsyncMock(return_value={"total": 1}),
        async_takeover=AsyncMock(return_value={"ok": True, "port": 21064}),
        async_rollback=AsyncMock(return_value={"ok": True}),
        async_create_bridge=AsyncMock(return_value={"ok": True, "port": 21065}),
        async_ensure_started=AsyncMock(return_value={"ok": True}),
        async_user_stop=AsyncMock(),
        _async_load_store=AsyncMock(),
        status=lambda: {"running": False, "setup_uri": "X-HM://1", "setup_qr_svg": "<svg/>"},
    )
    matter = SimpleNamespace(
        async_scan_hamh=AsyncMock(return_value=[{"bridge_id": "b1"}]),
        async_import_hamh=AsyncMock(return_value={"ok": True, "bridge_id": "b1"}),
        async_check_port=AsyncMock(return_value={"ok": True, "port": 5540}),
        async_start=AsyncMock(return_value={"ok": True}),
        async_user_stop=AsyncMock(),
        async_open_commissioning_window=AsyncMock(return_value={"ok": True}),
        async_revoke_commissioning_window=AsyncMock(return_value={"ok": True}),
        async_remove_fabric=AsyncMock(return_value={"ok": True}),
        async_update_filter=AsyncMock(return_value={"ok": True}),
        _async_load_store=AsyncMock(),
        status=lambda: {"running": False, "pairing": {"manual_code": "123"}},
    )
    gemini = SimpleNamespace(
        _async_load_store=AsyncMock(),
        status=lambda: {"enabled": True},
        async_save_config=AsyncMock(return_value={"saved": True}),
        async_sync_graph=AsyncMock(return_value={"nodes": 3}),
        async_process_command=AsyncMock(return_value={"reply": "done"}),
    )
    rt = SimpleNamespace(smartcore=SimpleNamespace(hap=hap, matter=matter, gemini=gemini))
    ce = ConfigEntry(DOMAIN, data={"mode": "local"}, options={})
    ce.runtime_data = rt
    hass.config_entries.entries[ce.entry_id] = ce

    async def _call_sc(fn: Any, msg: dict[str, Any]) -> None:
        fn(hass, conn, msg)
        await asyncio.gather(*list(conn.tasks))
        conn.tasks.clear()
        await hass.async_block_till_done()

    # HAP actions + range error
    for mid, payload in enumerate(
        [
            {"action": "scan"},
            {"action": "takeover", "entry_id": "hk1", "port": 21064},
            {"action": "rollback", "entry_id": "hk1"},
            {"action": "create_bridge", "bridge_name": "B1", "port": 21065, "pincode": "111-22-333"},
            {"action": "start"},
            {"action": "stop"},
            {"action": "qr"},
        ],
        start=1,
    ):
        await _call_sc(ws_sc.ws_smartcore_hap_action, {"id": mid, "type": "unihome/smartcore_hap_action", **payload})
        assert mid in conn.results

    await _call_sc(
        ws_sc.ws_smartcore_hap_action,
        {"id": 99, "type": "unihome/smartcore_hap_action", "action": "create_bridge", "port": 70000},
    )
    assert conn.errors[99][0] == "invalid_args"

    # Matter actions + validation errors
    for mid, payload in enumerate(
        [
            {"action": "scan_hamh", "storage_path": "/tmp/hamh"},
            {"action": "import_hamh", "bridge_id": "b1", "storage_path": "/tmp/hamh"},
            {"action": "check_port", "port": 5540, "http_port": 8482},
            {"action": "start", "port": 5540, "passcode": 20202021, "discriminator": 3840, "strip_global_ipv6": True, "node_label": "UH"},
            {"action": "stop"},
            {"action": "open_commissioning", "timeout_secs": 300, "passcode": 20202021, "discriminator": 100},
            {"action": "revoke_commissioning"},
            {"action": "remove_fabric", "fabric_index": 1},
            {"action": "update_filter", "filter": {"include_domains": ["light"]}},
            {"action": "qr"},
        ],
        start=101,
    ):
        await _call_sc(ws_sc.ws_smartcore_matter_action, {"id": mid, "type": "unihome/smartcore_matter_action", **payload})
        assert mid in conn.results

    for mid, bad_payload in (
        (190, {"action": "remove_fabric"}),
        (191, {"action": "remove_fabric", "fabric_index": 255}),
        (192, {"action": "start", "passcode": 0}),
        (193, {"action": "start", "discriminator": 5000}),
    ):
        await _call_sc(
            ws_sc.ws_smartcore_matter_action,
            {"id": mid, "type": "unihome/smartcore_matter_action", **bad_payload},
        )
        assert conn.errors[mid][0] == "invalid_args"

    # Gemini actions + text validation
    for mid, payload in enumerate(
        [
            {"action": "status"},
            {"action": "save", "config": {"enabled": True}},
            {"action": "sync_graph"},
            {"action": "test_fast_intent", "text": "开灯", "lang": "zh"},
            {"action": "command", "text": "关灯", "lang": "zh"},
        ],
        start=201,
    ):
        await _call_sc(ws_sc.ws_smartcore_gemini_action, {"id": mid, "type": "unihome/smartcore_gemini_action", **payload})
        assert mid in conn.results

    await _call_sc(
        ws_sc.ws_smartcore_gemini_action,
        {"id": 290, "type": "unihome/smartcore_gemini_action", "action": "test_fast_intent", "text": "   "},
    )
    assert conn.errors[290][0] == "invalid_args"
    await _call_sc(
        ws_sc.ws_smartcore_gemini_action,
        {"id": 291, "type": "unihome/smartcore_gemini_action", "action": "command", "text": "x" * 2001},
    )
    assert conn.errors[291][0] == "invalid_args"
