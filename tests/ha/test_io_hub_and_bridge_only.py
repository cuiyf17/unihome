"""Tests for SmartCoreIoHub asyncio bridge, bridge_only mode, AI guards, and optimizer snippet."""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from tests.ha.conftest import (  # noqa: F401
    harness,
    hass,
    light_info,
    plug_info,
)
from unihome.core.native import get_native_core
from unihome.core.types import TransportKind


async def test_async_io_hub_esphome_plaintext_loopback_and_ble_filter() -> None:
    from unihome.net.io_hub import async_close_io_hub, get_io_hub, set_allow_discovery_ads
    from unihome.transports.esphome_mesh.api import (
        MSG_BLE_RAW_ADV_RESP,
        MSG_DEVICE_INFO_REQ,
        MSG_DEVICE_INFO_RESP,
        MSG_HELLO_REQ,
        MSG_HELLO_RESP,
        EspHomeProxyClient,
        pb_field_str,
        pb_field_varint,
    )

    set_allow_discovery_ads(False)
    await async_close_io_hub()
    codec_cls = get_native_core().EsphomeStreamCodec
    codec = codec_cls(False)

    received_frames: list[tuple[int, bytes]] = []
    srv_closed = asyncio.Event()

    async def _handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        buf = bytearray()
        srv_codec = codec_cls(False)
        try:
            while True:
                chunk = await reader.read(4096)
                if not chunk:
                    break
                buf.extend(chunk)
                for msg_type, payload in srv_codec.feed_bytes(bytes(chunk)):
                    received_frames.append((msg_type, payload))
                    if msg_type == MSG_HELLO_REQ:
                        resp = pb_field_varint(1, 1) + pb_field_varint(2, 10) + pb_field_str(4, "loopback-esp")
                        writer.write(srv_codec.encode_frame(MSG_HELLO_RESP, resp))
                        await writer.drain()
                    elif msg_type == MSG_DEVICE_INFO_REQ:
                        info = pb_field_str(2, "loopback-esp") + pb_field_str(3, "AA:BB:CC:DD:EE:FF")
                        writer.write(srv_codec.encode_frame(MSG_DEVICE_INFO_RESP, info))
                        await writer.drain()
                        # Push one tracked BLE advertisement and one untracked BLE advertisement.
                        tracked_ad = bytes([0x02, 0x01, 0x06, 0x04, 0x16, 0x95, 0xFE, 0x01])
                        untracked_ad = bytes([0x02, 0x01, 0x06, 0x04, 0x16, 0x95, 0xFE, 0x02])

                        def _len_delim(fnum: int, data: bytes) -> bytes:
                            hdr = bytearray([(fnum << 3) | 2])
                            n = len(data)
                            while True:
                                b = n & 0x7F
                                n >>= 7
                                if n:
                                    hdr.append(b | 0x80)
                                else:
                                    hdr.append(b)
                                    break
                            return bytes(hdr) + data

                        adv1_pb = (
                            pb_field_varint(1, 0x112233445566)
                            + pb_field_varint(2, (-55) & 0xFFFFFFFF)
                            + pb_field_varint(3, 0)
                            + _len_delim(4, tracked_ad)
                        )
                        adv2_pb = (
                            pb_field_varint(1, 0x665544332211)
                            + pb_field_varint(2, (-60) & 0xFFFFFFFF)
                            + pb_field_varint(3, 0)
                            + _len_delim(4, untracked_ad)
                        )
                        raw_adv_pb = _len_delim(1, adv1_pb) + _len_delim(1, adv2_pb)
                        writer.write(srv_codec.encode_frame(MSG_BLE_RAW_ADV_RESP, raw_adv_pb))
                        await writer.drain()
        finally:
            writer.close()
            srv_closed.set()

    _ = codec
    server = await asyncio.start_server(_handle_client, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    seen_advs: list[tuple[str, str]] = []
    disconnected: list[str] = []

    client = EspHomeProxyClient(
        "127.0.0.1",
        port,
        name="loopback-esp",
        on_raw_adv=lambda node, adv: seen_advs.append((node, adv.mac)),
        on_disconnect=lambda _node, reason: disconnected.append(reason),
        tracked_addrs={0x112233445566},
    )
    try:
        assert get_io_hub() is not None
        info = await client.connect(timeout=5.0)
        assert client._native_conn_id > 0
        assert info.name == "loopback-esp"
        for _ in range(40):
            if seen_advs:
                break
            await asyncio.sleep(0.025)
        assert seen_advs == [("loopback-esp", "11:22:33:44:55:66")]
        assert client._ping_task is None
    finally:
        await client.close()
        server.close()
        await server.wait_closed()
        await asyncio.wait_for(srv_closed.wait(), timeout=2.0)
        await async_close_io_hub()


@pytest.mark.skipif(sys.platform == "win32", reason="Unix pipe fd required")
async def test_async_io_hub_hci_tap_fd_heartbeat_and_close() -> None:
    from unihome.net.io_hub import async_close_io_hub, get_io_hub

    hub = get_io_hub()
    assert hub is not None
    r_fd, w_fd = os.pipe()
    hbs: list[float] = []
    closed_fut: asyncio.Future[str] = asyncio.get_running_loop().create_future()
    try:
        tap_id = hub.attach_hci_tap_fd(
            r_fd,
            b"UH\x00\x00",
            5000,
            on_adv=lambda _adv: None,
            on_hb=lambda: hbs.append(1.0),
            on_closed=lambda reason: closed_fut.done() or closed_fut.set_result(reason),
        )
        for _ in range(30):
            if hbs:
                break
            await asyncio.sleep(0.02)
        assert hbs
        os.close(w_fd)
        w_fd = -1
        reason = await asyncio.wait_for(closed_fut, timeout=2.0)
        assert reason == "eof"
        hub.close_hci_tap(tap_id)  # idempotent after TapClosed

        # Error during attach_hci_tap_fd (e.g. negative heartbeat) must still close caller's fd_int.
        r2, w2 = os.pipe()
        try:
            with pytest.raises(ValueError):
                hub.attach_hci_tap_fd(
                    r2,
                    None,
                    -5,
                    on_adv=lambda _adv: None,
                    on_closed=lambda _r: None,
                )
            with pytest.raises(OSError):
                os.fstat(r2)
        finally:
            os.close(w2)

        # Native drain_events skips empty HciAdv and keeps refilling real events, and allow_untracked toggles.
        r3, w3 = os.pipe()
        seen_real: list[tuple[Any, ...]] = []
        closed3: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        tid3 = hub.attach_hci_tap_fd(
            r3,
            b"",
            5000,
            on_adv=lambda adv: seen_real.append(adv),
            on_closed=lambda r: closed3.done() or closed3.set_result(r),
            tracked_provider=None,
        )
        assert hub._last_allow_untracked is True
        try:
            # Subevent 0x02, num_reports=1, evt_type=0, addr_type=0, mac=66:55:44:33:22:11, MiBeacon 0xFE95
            ad = bytes([0x09, 0x16, 0x95, 0xFE, 0x50, 0x30, 0x01, 0x00, 0x00, 0x02])
            hci = bytes([0x02, 0x01, 0x00, 0x00, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, len(ad)]) + ad + bytes([(-52) & 0xFF])
            frame = b"UH" + len(hci).to_bytes(2, "little") + hci
            os.write(w3, frame)
            os.close(w3)
            w3 = -1
            for _ in range(40):
                if seen_real:
                    break
                await asyncio.sleep(0.02)
            assert seen_real
            await asyncio.wait_for(closed3, timeout=2.0)
        finally:
            if w3 >= 0:
                os.close(w3)
            hub.close_hci_tap(tid3)
    finally:
        if w_fd >= 0:
            os.close(w_fd)
        await async_close_io_hub()


async def test_bridge_only_no_ha_entities_and_smartcore_control(
    harness,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from custom_components.unihome.core import filters as flt

    harness.hass.config.config_dir = str(tmp_path)
    raw = flt.normalize({"bridge_only": ["bo.light.1"]})
    assert raw["bridge_only"] == ["bo.light.1"]
    assert flt.is_default(raw) is True
    assert flt.normalize(None) == flt.DEFAULT_FILTERS

    harness.add(
        TransportKind.XIAOMIHUB,
        [light_info(did="bo.light.1", name="隐形主灯"), plug_info(did="ha.plug.1", name="普通插座")],
    )
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup(options={"filters": {"bridge_only": ["bo.light.1"]}})
    rt = entry.runtime_data
    tr = harness.transports[TransportKind.XIAOMIHUB]

    assert "bo.light.1" in rt.bridge_only
    assert rt.manager.by_device.get("bo.light.1") == 0
    assert "bo.light.1" in rt.manager.descs
    assert not any(getattr(e, "did", None) == "bo.light.1" for e in rt.manager.objects.values())
    assert rt.manager.by_device.get("ha.plug.1", 0) > 0

    snaps = rt.smartcore.build_entity_snapshots()
    bo_snaps = [s for s in snaps if s["did"] == "bo.light.1"]
    light_snaps = [s for s in bo_snaps if s["domain"] == "light"]
    assert len(light_snaps) == 1
    bo_eid = light_snaps[0]["entity_id"]
    assert bo_eid.startswith("light.unihome_bo_")

    # Fast-path control reaches hub.set_props directly without calling HA services.
    ha_calls: list[tuple[str, str]] = []
    harness.hass.services = SimpleNamespace(
        async_call=AsyncMock(side_effect=lambda d, s, *a, **kw: ha_calls.append((d, s)))
    )
    rt.smartcore._ensure_rust_core()
    await rt.smartcore._execute_outbound_command({
        "entity_id": bo_eid,
        "did": "bo.light.1",
        "domain": "light",
        "service": "turn_on",
        "params": {},
    })
    assert any(w.key.did == "bo.light.1" and (w.key.siid, w.key.piid) == (2, 1) and w.value is True for w in tr.writes)
    assert ha_calls == []

    # Non-fast-path command for bridge_only entity: must not touch hass.services.
    await rt.smartcore._execute_outbound_command({
        "entity_id": bo_eid,
        "did": "bo.light.1",
        "domain": "light",
        "service": "turn_on",
        "params": {"brightness": 100},
    })
    assert ha_calls == []

    # Driver property change triggers _on_unihome_prop synthesis -> switchboard update.
    rt.smartcore.sync_all_to_switchboard("ha")
    monkeypatch.setattr(rt, "value", lambda did, siid, piid: True if (did, siid, piid) == ("bo.light.1", 2, 1) else None)
    rt.smartcore._on_unihome_prop(SimpleNamespace(did="bo.light.1"))
    assert rt.smartcore._last_pushed[bo_eid][0] == "on"


async def test_ai_forwarding_guard_and_esphome_mdns_optimizer_snippet(
    hass,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from custom_components.unihome import _ensure_ai_agent, _ensure_smartcore_gemini_agent
    from custom_components.unihome.ecosystems.system_optimizer import async_scan_ha_system

    forward = AsyncMock()
    hass_stub = SimpleNamespace(
        config=SimpleNamespace(components={"http", "frontend"}, config_dir="/tmp"),
        config_entries=SimpleNamespace(async_forward_entry_setups=forward, async_entries=lambda *a: []),
        data={},
    )
    entry_stub = MagicMock(entry_id="e1")
    ai_stub = SimpleNamespace(
        enabled=True,
        agent_loaded=False,
        stt_loaded=False,
        tts_loaded=False,
        task_loaded=False,
        stt_cfg=SimpleNamespace(enabled=True),
        tts_cfg=SimpleNamespace(enabled=True),
        task_cfg=SimpleNamespace(enabled=False),
    )
    rt_stub = SimpleNamespace(ai=ai_stub, attached_ai=ai_stub, option=lambda *a, **kw: None, bridge_only=set())

    await _ensure_smartcore_gemini_agent(hass_stub, entry_stub, rt_stub)
    await _ensure_ai_agent(hass_stub, entry_stub, rt_stub)
    assert forward.await_count == 0

    from homeassistant.config_entries import ConfigEntry

    hass.config.config_dir = str(tmp_path)
    ignored_esphome = ConfigEntry("esphome", title="ESP Proxy")
    ignored_esphome.entry_id = "esp1"
    ignored_esphome.source = "ignore"
    hass.config_entries.entries["esp1"] = ignored_esphome
    monkeypatch.setitem(sys.modules, "aioesphomeapi", SimpleNamespace())
    scan = await async_scan_ha_system(hass, rt_stub)
    guides = {g["id"]: g for g in scan["guides"]}
    assert "esphome_mdns_disable" in guides
    assert "not HA configuration.yaml" in guides["esphome_mdns_disable"]["snippet"]


async def test_optimizer_universal_stubs_archival_and_safe_takeover(
    hass,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from homeassistant.config_entries import ConfigEntry
    from custom_components.unihome.ecosystems.system_optimizer import (
        _install_override_stub,
        _remove_override_stub,
        async_apply_ha_optimization,
        async_scan_ha_system,
    )

    cfg_dir = tmp_path / "ha_cfg"
    (cfg_dir / ".storage").mkdir(parents=True)
    cc_dir = cfg_dir / "custom_components"
    cc_dir.mkdir(parents=True)
    hass.config.config_dir = str(cfg_dir)

    # 1. Stub install & remove, plus conflict refusal on real custom component
    assert _install_override_stub(cfg_dir, "esphome") == "installed"
    assert (cc_dir / "esphome" / ".unihome_stub").is_file()
    assert _remove_override_stub(cfg_dir, "esphome") == "removed"
    assert not (cc_dir / "esphome").exists()

    (cc_dir / "homekit_controller").mkdir()
    (cc_dir / "homekit_controller" / "manifest.json").write_text('{"domain":"homekit_controller","name":"Real"}', encoding="utf-8")
    assert _install_override_stub(cfg_dir, "homekit_controller") == "conflict_custom"
    assert _remove_override_stub(cfg_dir, "homekit_controller") == "skipped"
    assert (cc_dir / "homekit_controller" / "manifest.json").is_file()
    import shutil

    shutil.rmtree(cc_dir / "homekit_controller")

    # 2. Unused custom_components dir + active unihome / mcp_server protection in archive_custom_components
    (cc_dir / "legacy_unused").mkdir()
    (cc_dir / "legacy_unused" / "manifest.json").write_text('{"domain":"legacy_unused","name":"Legacy","version":"0.1"}', encoding="utf-8")
    (cc_dir / "unihome").mkdir()
    (cc_dir / "mcp_server").mkdir()

    # Entries: ignored esphome (triggers install_esphome_stub), idle bluetooth (safe), idle mcp_server (NOT auto-disabled), active xiaomi_miot
    e_esp = ConfigEntry("esphome", title="ESP")
    e_esp.entry_id = "e_esp"
    e_esp.source = "ignore"
    e_bt = ConfigEntry("bluetooth", title="BT")
    e_bt.entry_id = "e_bt"
    e_mcp = ConfigEntry("mcp_server", title="MCP")
    e_mcp.entry_id = "e_mcp"
    e_xm = ConfigEntry("xiaomi_miot", title="XM")
    e_xm.entry_id = "e_xm"
    for e in (e_esp, e_bt, e_mcp, e_xm):
        hass.config_entries.entries[e.entry_id] = e

    monkeypatch.setitem(sys.modules, "aioesphomeapi", SimpleNamespace())
    rt_stub = SimpleNamespace(option=lambda *a, **kw: None, bridge_only=set())

    scan = await async_scan_ha_system(hass, rt_stub)
    plan_ids = {p["id"] for p in scan["takeover_plan"]}
    assert "install_esphome_stub" in plan_ids
    assert "disable_redundant_and_idle" in plan_ids
    assert "archive_unused_custom_components" in plan_ids
    assert "mcp_sidecar_offload" in plan_ids
    assert "migrate_xiaomi_ecosystems" in plan_ids
    assert [c["domain"] for c in scan["unused_custom_components"]] == ["legacy_unused"]

    # apply_recommended_safe disables e_bt and installs esphome stub, but leaves mcp_server alone.
    res = await async_apply_ha_optimization(hass, rt_stub, {"apply_recommended_safe": True})
    assert res["ok"] is True
    assert res.get("restart_required") is True
    assert res["stub_actions"]["esphome"] == "installed"
    assert "e_bt" in res["disabled_entry_ids"]
    assert "e_mcp" not in res["disabled_entry_ids"]
    assert e_mcp.disabled_by is None

    # Archive unused dir; refuse unihome and active e_mcp
    arch = await async_apply_ha_optimization(
        hass, rt_stub, {"archive_custom_components": ["legacy_unused", "unihome", "mcp_server"]}
    )
    by_dom = {r["domain"]: r["status"] for r in arch["archived_custom_components"]}
    assert by_dom == {"legacy_unused": "archived", "unihome": "refused", "mcp_server": "refused"}
    assert not (cc_dir / "legacy_unused").exists()
    archived_dirs = list((cfg_dir / ".unihome_backups" / "archived_custom_components").rglob("legacy_unused"))
    assert len(archived_dirs) == 1


async def test_async_io_hub_allow_discovery_ads_toggle_and_runtime_wiring(harness, tmp_path: Path) -> None:
    """[2, 3] set_allow_discovery_ads(False/True) filters vs admits BTHome/MiBeacon/SwitchBot discovery ads."""
    from unihome.net.io_hub import async_close_io_hub, get_io_hub, set_allow_discovery_ads
    from unihome.transports.esphome_mesh.api import (
        MSG_BLE_RAW_ADV_RESP,
        MSG_DEVICE_INFO_REQ,
        MSG_DEVICE_INFO_RESP,
        MSG_HELLO_REQ,
        MSG_HELLO_RESP,
        EspHomeProxyClient,
        pb_field_str,
        pb_field_varint,
    )

    def _len_delim(fnum: int, data: bytes) -> bytes:
        hdr = bytearray([(fnum << 3) | 2])
        n = len(data)
        while True:
            b = n & 0x7F
            n >>= 7
            if n:
                hdr.append(b | 0x80)
            else:
                hdr.append(b)
                break
        return bytes(hdr) + data

    def _adv_pb(mac_u64: int, raw_ad: bytes) -> bytes:
        return _len_delim(
            1,
            pb_field_varint(1, mac_u64)
            + pb_field_varint(2, (-55) & 0xFFFFFFFF)
            + pb_field_varint(3, 0)
            + _len_delim(4, raw_ad),
        )

    bthome_ad = bytes([0x02, 0x01, 0x06, 0x05, 0x16, 0xD2, 0xFC, 0x40, 0x02])
    mibeacon_ad = bytes([0x02, 0x01, 0x06, 0x04, 0x16, 0x95, 0xFE, 0x50])
    switchbot_svc_ad = bytes([0x02, 0x01, 0x06, 0x04, 0x16, 0x3D, 0xFD, 0x01])
    switchbot_mfr_ad = bytes([0x02, 0x01, 0x06, 0x04, 0xFF, 0x69, 0x09, 0x01])
    unrelated_ad = bytes([0x02, 0x01, 0x06, 0x04, 0xFF, 0x4C, 0x00, 0x02])

    codec_cls = get_native_core().EsphomeStreamCodec
    srv_closed = asyncio.Event()
    phase_q: asyncio.Queue[int] = asyncio.Queue()

    async def _handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        srv_codec = codec_cls(False)
        sender_task: asyncio.Task[None] | None = None
        try:
            while True:
                chunk = await reader.read(4096)
                if not chunk:
                    break
                for msg_type, _payload in srv_codec.feed_bytes(bytes(chunk)):
                    if msg_type == MSG_HELLO_REQ:
                        resp = pb_field_varint(1, 1) + pb_field_varint(2, 10) + pb_field_str(4, "disc-esp")
                        writer.write(srv_codec.encode_frame(MSG_HELLO_RESP, resp))
                        await writer.drain()
                    elif msg_type == MSG_DEVICE_INFO_REQ:
                        info = pb_field_str(2, "disc-esp") + pb_field_str(3, "AA:BB:CC:DD:EE:11")
                        writer.write(srv_codec.encode_frame(MSG_DEVICE_INFO_RESP, info))
                        await writer.drain()

                        async def _send_batches() -> None:
                            while True:
                                batch_id = await phase_q.get()
                                if batch_id == 0:
                                    break
                                salt = bytes([batch_id])
                                payload = (
                                    _adv_pb(0xAA0000000001, bthome_ad + salt)
                                    + _adv_pb(0xAA0000000002, mibeacon_ad + salt)
                                    + _adv_pb(0xAA0000000003, switchbot_svc_ad + salt)
                                    + _adv_pb(0xAA0000000004, switchbot_mfr_ad + salt)
                                    + _adv_pb(0xAA0000000005, unrelated_ad + salt)
                                )
                                writer.write(srv_codec.encode_frame(MSG_BLE_RAW_ADV_RESP, payload))
                                await writer.drain()

                        sender_task = asyncio.create_task(_send_batches())
        finally:
            if sender_task is not None:
                sender_task.cancel()
            writer.close()
            srv_closed.set()

    server = await asyncio.start_server(_handle_client, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    seen_macs: list[str] = []
    client = EspHomeProxyClient(
        "127.0.0.1",
        port,
        name="disc-esp",
        on_raw_adv=lambda _node, adv: seen_macs.append(adv.mac),
        tracked_addrs={0x112233445566},
    )
    try:
        hub = get_io_hub()
        assert hub is not None
        assert hub._last_allow_discovery_ads is False
        await client.connect(timeout=5.0)

        # 1. Default (allow_discovery_ads=False): untracked discovery ads are dropped.
        await phase_q.put(1)
        await asyncio.sleep(0.1)
        assert seen_macs == []

        # 2. Enable discovery ads: BTHome/MiBeacon/SwitchBot pass; unrelated Apple ad still dropped.
        set_allow_discovery_ads(True)
        await phase_q.put(2)
        for _ in range(40):
            if len(seen_macs) >= 4:
                break
            await asyncio.sleep(0.025)
        assert sorted(seen_macs) == [
            "AA:00:00:00:00:01",
            "AA:00:00:00:00:02",
            "AA:00:00:00:00:03",
            "AA:00:00:00:00:04",
        ]

        # 3. Disable discovery ads again: untracked discovery ads are dropped once more.
        seen_macs.clear()
        set_allow_discovery_ads(False)
        await phase_q.put(3)
        await asyncio.sleep(0.1)
        assert seen_macs == []
        await phase_q.put(0)
    finally:
        await client.close()
        server.close()
        await server.wait_closed()
        await asyncio.wait_for(srv_closed.wait(), timeout=2.0)
        await async_close_io_hub()

    # 4. Runtime option ble_auto_discover_join toggles io_hub discovery flag via apply_ble_discovery_options().
    harness.hass.config.config_dir = str(tmp_path)
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup(options={"ble_auto_discover_join": False})
    try:
        hub = get_io_hub()
        assert hub is not None
        assert hub._last_allow_discovery_ads is False
        entry.runtime_data.options["ble_auto_discover_join"] = True
        entry.options = dict(entry.options, ble_auto_discover_join=True)
        entry.runtime_data.apply_ble_discovery_options()
        assert hub._last_allow_discovery_ads is True
    finally:
        await async_close_io_hub()


async def test_bridge_only_preserves_existing_entity_id_and_metadata(
    harness,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unihome.core.entities import EntityDesc, Platform
    from unihome.net.io_hub import async_close_io_hub

    harness.hass.config.config_dir = str(tmp_path)
    harness.add(
        TransportKind.XIAOMIHUB,
        [light_info(did="bo.existing.1", name="右台灯")],
    )
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup(options={"filters": {"bridge_only": ["bo.existing.1"]}})
    rt = entry.runtime_data

    active_desc = next(
        d for d in rt.manager.descs["bo.existing.1"] if not getattr(d, "disabled", False)
    )
    disabled_desc = EntityDesc(
        platform=Platform.SENSOR,
        key="diag_hidden_power",
        siid=99,
        name="Disabled Reg Prop",
        disabled=False,
    )
    rt.manager.descs["bo.existing.1"] = [active_desc, disabled_desc]

    existing_eid = "light.shu_fang_you_tai_deng"
    disabled_eid = "sensor.shu_fang_diag_hidden_power"
    uid_active = f"bo.existing.1_{active_desc.key}"
    uid_disabled = f"bo.existing.1_{disabled_desc.key}"

    fake_entries = {
        existing_eid: SimpleNamespace(
            entity_id=existing_eid,
            domain="light",
            platform="unihome",
            unique_id=uid_active,
            name="书房右台灯",
            original_name="右台灯",
            area_id="area_study",
            device_id=None,
            aliases=["右台灯别名"],
            labels=["desk"],
            disabled_by=None,
            hidden_by=None,
            entity_category=None,
        ),
        disabled_eid: SimpleNamespace(
            entity_id=disabled_eid,
            domain="sensor",
            platform="unihome",
            unique_id=uid_disabled,
            name="禁用传感器",
            original_name="禁用传感器",
            area_id="area_study",
            device_id=None,
            aliases=[],
            labels=[],
            disabled_by="user",
            hidden_by=None,
            entity_category=None,
        ),
    }

    class _FakeEntReg:
        entities = fake_entries

        @staticmethod
        def async_get_entity_id(domain: str, platform: str, unique_id: str) -> str | None:
            for e in fake_entries.values():
                if e.domain == domain and e.platform == platform and e.unique_id == unique_id:
                    return e.entity_id
            return None

        @staticmethod
        def async_get(entity_id: str) -> Any:
            return fake_entries.get(entity_id)

    from custom_components.unihome.bridges.omni_bridge import SmartCoreOmniManager

    monkeypatch.setattr(SmartCoreOmniManager, "_get_entity_registry", lambda _self: _FakeEntReg())
    monkeypatch.setattr(
        SmartCoreOmniManager,
        "_load_registries",
        lambda _self: ({"area_study": "书房"}, {}, _FakeEntReg()),
    )

    try:
        snaps = rt.smartcore.build_entity_snapshots()
        bo_snaps = [s for s in snaps if s["did"] == "bo.existing.1"]
        assert [s["entity_id"] for s in bo_snaps] == [existing_eid]
        snap = bo_snaps[0]
        assert snap["name"] == "书房右台灯"
        assert snap["area_id"] == "area_study"
        assert snap["room"] == "书房"
        assert snap["aliases"] == ["右台灯别名"]
        assert snap["labels"] == ["desk"]

        rt.smartcore._bridge_only_desc_map.clear()
        rt.smartcore._did_to_eids.pop("bo.existing.1", None)
        resolved = rt.smartcore._resolve_eids_for_did("bo.existing.1")
        assert resolved == (existing_eid,)
    finally:
        await async_close_io_hub()


async def test_smartcore_switchboard_binds_before_runtime_start(
    harness,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from custom_components.unihome.bridges.omni_bridge import SmartCoreOmniManager
    from custom_components.unihome.runtime import UniHomeRuntime
    from unihome.net.io_hub import async_close_io_hub

    harness.hass.config.config_dir = str(tmp_path)
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))

    events: list[str] = []
    orig_ensure_core = SmartCoreOmniManager._ensure_rust_core

    def _tracked_ensure_core(self: Any) -> Any:
        events.append("bind_switchboard")
        return orig_ensure_core(self)

    orig_start = UniHomeRuntime.start

    def _tracked_start(self: Any) -> None:
        events.append("rt.start")
        return orig_start(self)

    monkeypatch.setattr(SmartCoreOmniManager, "_ensure_rust_core", _tracked_ensure_core)
    monkeypatch.setattr(UniHomeRuntime, "start", _tracked_start)

    try:
        await harness.setup(options={"smartcore": {"hap": {"enabled": True}}})
        assert "bind_switchboard" in events
        assert "rt.start" in events
        assert events.index("bind_switchboard") < events.index("rt.start")
    finally:
        await async_close_io_hub()


async def test_smartcore_switchboard_not_bound_when_disabled(
    harness,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from custom_components.unihome.bridges.omni_bridge import SmartCoreOmniManager
    from custom_components.unihome.runtime import UniHomeRuntime
    from unihome.net.io_hub import async_close_io_hub

    harness.hass.config.config_dir = str(tmp_path)
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))

    events: list[str] = []
    orig_ensure_core = SmartCoreOmniManager._ensure_rust_core
    orig_start = UniHomeRuntime.start

    def _tracked_ensure_core(self: Any) -> Any:
        events.append("bind_switchboard")
        return orig_ensure_core(self)

    def _tracked_start(self: Any) -> None:
        events.append("rt.start")
        return orig_start(self)

    monkeypatch.setattr(SmartCoreOmniManager, "_ensure_rust_core", _tracked_ensure_core)
    monkeypatch.setattr(UniHomeRuntime, "start", _tracked_start)

    try:
        await harness.setup(options={})
        assert events == ["rt.start"]
    finally:
        await async_close_io_hub()
