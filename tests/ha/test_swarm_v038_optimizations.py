"""Regression tests for v0.3.8 swarm audit fixes and optimizations."""
from __future__ import annotations

import asyncio
import struct
from types import SimpleNamespace
from unittest.mock import AsyncMock

import custom_components.unihome._util as _util
from custom_components.unihome.core.cloud import CloudAccountManager
from custom_components.unihome.core.supervisor import ReadScheduler
from custom_components.unihome.ecosystems.lan_brands import _normalize_brand_discovery
from custom_components.unihome.runtime import UniHomeRuntime
from custom_components.unihome.video.go2rtc import UniHomeWebRTCProvider
from custom_components.unihome.video.manager import VideoManager
from scripts.build_release_zip import minify_js
from unihome.ble import mesh as meshmod
from unihome.ble.adapter import BleAdapter, MeshNode, ProxyObs
from unihome.core.bus import EventBus
from unihome.core.types import PropKey, PropValue
from unihome.platforms.haier.profiles import HAIER_PROFILES, profile_from_digital_model, register_profile
from unihome.platforms.haier.transport import HaierLanConfig, HaierLanTransport
from unihome.transports.esphome_mesh.pool import EspHomeProxyPool, MeshStateStore, _find_cccd_handle
from unihome.transports.esphome_mesh.transport import EspHomeMeshTransport


async def test_runtime_spawn_returns_task_and_read_scheduler_cancel_cancels_workers():
    loop = asyncio.get_running_loop()
    rt = SimpleNamespace(
        _stopped=False,
        _tasks=set(),
        hass=SimpleNamespace(loop=loop, async_create_task=lambda c: loop.create_task(c)),
        hub=SimpleNamespace(_state={}, _did_values={}),
    )
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def _slow_work() -> None:
        started.set()
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    task = UniHomeRuntime._spawn(rt, _slow_work())  # type: ignore[arg-type]
    assert isinstance(task, asyncio.Task)
    sched = ReadScheduler(rt)
    sched._workers.add(task)
    await started.wait()
    sched.cancel()
    await asyncio.sleep(0)
    assert cancelled.is_set()
    assert not sched._workers

    rt._stopped = True

    async def _noop() -> None:
        return None

    assert UniHomeRuntime._spawn(rt, _noop()) is None  # type: ignore[arg-type]


async def test_cloud_account_manager_async_close_flushes_delayed_snapshot():
    fake_store = SimpleNamespace(async_save=AsyncMock())
    cam = CloudAccountManager(SimpleNamespace(data={}), entry_id="e1")
    cam._snap_store = fake_store
    cam._delay_save_armed = True
    await cam.async_close()
    assert fake_store.async_save.await_count == 1
    assert cam._delay_save_armed is False


def test_get_device_by_did_cross_entry_fallback_and_scoped_reg_invalidation():
    dev_other = SimpleNamespace(id="d_other", identifiers={("unihome", "111")}, config_entries={"other_entry"})
    fake_reg = SimpleNamespace(
        devices={"d_other": dev_other},
        async_get=lambda did_id: {"d_other": dev_other}.get(did_id),
        async_get_devices=lambda identifiers=None: [dev_other] if identifiers == {("unihome", "111")} else [],
    )
    assert _util.get_device_by_did(fake_reg, "111", None) is dev_other
    assert _util.get_device_by_did(fake_reg, "111", "missing_entry") is dev_other

    # Scoped _on_ha_reg_updated preserves _ext_reg_idx on UniHome-only updates, invalidates on external updates
    ext_dev = SimpleNamespace(id="d_ext", identifiers={("hue", "h1")}, area_id=None, name_by_user=None, disabled_by=None)
    devs = {"d_other": dev_other, "d_ext": ext_dev}
    fake_reg2 = SimpleNamespace(devices=devs, async_get=lambda k: devs.get(k))
    sentinel_idx = ({}, {}, {})
    rt = SimpleNamespace(
        _unsubs=[lambda: None],
        _ext_reg_idx=sentinel_idx,
        _ext_reg_idx_fp=(id(fake_reg2), "gen", 0),
        _ext_reg_gen=0,
        _dev_reg_sig={"111": ("x",)},
        _did_to_dev_id={"111": "d_other"},
        _reg_lookups=lambda: (fake_reg2, None),
    )
    UniHomeRuntime._on_ha_reg_updated(rt, SimpleNamespace(event_type="device_registry_updated", data={"device_id": "d_other"}))
    assert rt._ext_reg_idx is sentinel_idx
    assert rt._ext_reg_gen == 0
    assert "111" not in rt._dev_reg_sig

    UniHomeRuntime._on_ha_reg_updated(rt, SimpleNamespace(event_type="device_registry_updated", data={"device_id": "d_ext"}))
    assert rt._ext_reg_idx is None
    assert rt._ext_reg_gen == 1


def test_find_cccd_handle_and_sig_mesh_lighting_decode_correlate():
    ch_desc_only = SimpleNamespace(
        handle=0x10,
        descriptors=[SimpleNamespace(uuid="00002902-0000-1000-8000-00805f9b34fb", handle=0x11)],
    )
    assert _find_cccd_handle(ch_desc_only) == 0x11
    ch_direct = SimpleNamespace(cccd_handle=0x22, descriptors=[])
    assert _find_cccd_handle(ch_direct) == 0x22

    # Transition targets on Lightness / CTL / CTL Temp Status
    msg_l = meshmod.decode_access(0x0020, 0x0001, meshmod.OP_LIGHTNESS_STATUS + struct.pack("<HHB", 1000, 32768, 5))
    assert msg_l is not None and msg_l.kind == "lightness" and msg_l.data["lightness"] == 32768
    msg_c = meshmod.decode_access(0x0020, 0x0001, meshmod.OP_CTL_STATUS + struct.pack("<HHHHB", 1000, 3000, 65535, 4500, 3))
    assert msg_c is not None and msg_c.kind == "ctl" and msg_c.data["lightness"] == 65535 and msg_c.data["temperature"] == 4500
    msg_t = meshmod.decode_access(0x0021, 0x0001, meshmod.OP_CTL_TEMP_STATUS + struct.pack("<HhHhB", 3000, 0, 5000, -10, 2))
    assert msg_t is not None and msg_t.kind == "ctl_temp" and msg_t.data["temperature"] == 5000

    loop = asyncio.new_event_loop()
    try:
        corr = meshmod.TxCorrelator()
        async def _check() -> None:
            fut_bri = corr.register(0x0020, 2, 2)
            fut_ct = corr.register(0x0020, 2, 3)
            assert corr.resolve(msg_l) is True
            assert corr.resolve(msg_t) is True
            assert (await fut_bri).data["lightness"] == 32768
            assert (await fut_ct).data["temperature"] == 5000

        loop.run_until_complete(_check())
    finally:
        loop.close()

    dev_spec = SimpleNamespace(formats={})
    assert EspHomeMeshTransport._extract_reply_value(dev_spec, 2, 2, msg_l) == 50  # type: ignore[arg-type]
    assert EspHomeMeshTransport._extract_reply_value(dev_spec, 2, 3, msg_t) == 5000  # type: ignore[arg-type]
    assert EspHomeMeshTransport._extract_reply_value(dev_spec, 2, 3, msg_c) == 4500  # type: ignore[arg-type]


async def test_mesh_pool_restart_resubscribes_and_ble_adapter_lru():
    bus = EventBus()
    adp = BleAdapter(bus)
    pool = EspHomeProxyPool(adp, MeshStateStore(None))
    await pool.start()
    assert pool._mesh_unsub is not None
    await pool.stop()
    assert pool._mesh_unsub is None and pool._adv_unsub is None
    await pool.start()
    assert pool._mesh_unsub is not None and pool._adv_unsub is not None
    await pool.stop()

    # True LRU on _proxy_obs
    adp._proxy_obs["k_old"] = {"p1": ProxyObs(-50.0, -50)}
    adp._record_proxy_obs("k_old", "p1", -45, ttl=5, now=1.0)
    assert list(adp._proxy_obs.keys())[-1] == "k_old"
    node = MeshNode(did="mesh_1", address=0x10, mac="AA:BB:CC:DD:EE:01")
    assert node.mac == "AA:BB:CC:DD:EE:01"


def test_lan_brands_ip_cipher_ver_and_haier_uhome_json_write():
    midea_row = _normalize_brand_discovery("midea", {"ip": "192.168.10.20", "mac": "aabbccddeeff", "id": "m1"})
    tuya_row = _normalize_brand_discovery("tuya", {"ip": "192.168.10.21", "gw_id": "t1", "product_key": "pk1"})
    gree_row = _normalize_brand_discovery("gree", {"host": "192.168.10.22", "mac": "112233445566", "cipher_ver": 2})
    assert midea_row["host"] == "192.168.10.20"
    assert tuya_row["host"] == "192.168.10.21"
    assert gree_row["version"] == "v2" and gree_row["cipher_version"] == 2


async def test_haier_non_lhpa200_uhome_json_executes_locally_and_video_teardown():
    model = "TEST-UHOME-JSON-WASHER"
    prof = profile_from_digital_model(
        model,
        "测试洗衣机",
        [{"name": "onOffStatus", "desc": "开关", "readable": True, "writable": True, "valueRange": {"type": "LIST", "dataList": [{"data": "true"}, {"data": "false"}]}}],
    )
    register_profile(prof)
    try:
        tr = HaierLanTransport(
            EventBus(),
            [HaierLanConfig(host="127.0.0.1", mac="AA11BB22CC44", model=model, name="Washer", protocol="uhome_json")],
        )
        fake_client = SimpleNamespace(
            _proto="uhome_json",
            _writer=object(),
            _resolved_mac="",
            _localkey_version=None,
            set_property=AsyncMock(return_value={"ok": True, "attrs": {"on_off_status": True}}),
            close=AsyncMock(),
        )
        tr._acquire_lan_client_locked = AsyncMock(return_value=(fake_client, True))  # type: ignore[method-assign]
        tr._started = True
        res = await tr.set_props([PropValue(PropKey("haier:AA11BB22CC44", 2, 1), True)])
        assert len(res) == 1 and res[0].value is True
        fake_client.set_property.assert_awaited_once()
    finally:
        HAIER_PROFILES.pop(model, None)

    # WebRTC session cleanup on provider + VideoManager.async_stop
    sup_mock = SimpleNamespace(
        async_delete_stream=AsyncMock(),
        release_stream_ref=lambda: None,
    )
    prov = UniHomeWebRTCProvider(
        SimpleNamespace(),
        sup_mock,
        resolve_stream=lambda _c: None,
        on_close=AsyncMock(),
    )
    ws_cli = SimpleNamespace(close=AsyncMock())
    sess_mock = SimpleNamespace(flush_task=None, ws_client=ws_cli, stream_id="cam1", camera=SimpleNamespace())
    prov._sessions["s1"] = sess_mock  # type: ignore[assignment]
    await prov.async_close_all_sessions()
    ws_cli.close.assert_awaited_once()
    sup_mock.async_delete_stream.assert_awaited_once_with("cam1")
    assert not prov._sessions
    vm = VideoManager(
        SimpleNamespace(data={}, loop=asyncio.get_running_loop()),
        SimpleNamespace(entry_id="e1", options={}),
        SimpleNamespace(option=lambda _k: {}),
    )
    vm.provider = prov
    prov.async_close_all_sessions = AsyncMock()  # type: ignore[method-assign]
    await vm.async_stop()
    prov.async_close_all_sessions.assert_awaited_once()


def test_build_release_zip_minify_js_handles_nested_and_quoted_braces():
    import subprocess

    sample = (
        "export function demo(a, b) {\n"
        "  const fn = (x) => `outer ${`inner ${x}` + \"}\" + '/*'}`;\n"
        "  return `<div data-x=\"${a ? '{ok}' : b}\"><span>${fn(a)}</span></div>`;\n"
        "}\n"
    )
    out = minify_js(sample)
    chk = subprocess.run(["node", "--input-type=module", "--check"], input=out, capture_output=True, text=True)
    assert chk.returncode == 0, chk.stderr + "\n" + out
