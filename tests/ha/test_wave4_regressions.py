"""Wave 4 regression tests: smarthome-core@a58049d kernels, .rodata RSS wins, and P0/P1 fixes."""
from __future__ import annotations

import asyncio
import gzip
import json
import struct
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.unihome import _async_stop_runtime, device_trigger as dt_mod
from custom_components.unihome.core.cloud import CloudAccountManager
from custom_components.unihome.core.mesh_self_heal import MeshResetSelfHealer
from custom_components.unihome.ecosystems import haier_cloud, panasonic_cloud
from unihome.ble.adapter import BleAdapter
from unihome.ble.ad import parse_ad_structures, parse_relevant_ad_structures
from unihome.ble.mesh import (
    MeshDecoder,
    decrypt_access,
    decrypt_network_pdu,
    encrypt_access,
    encrypt_network_pdu,
)
from unihome.core.bus import EventBus
from unihome.core.customizes import store as customizes_store
from unihome.core.native import get_native_core
from unihome.core.spec_store import get_spec_store
from unihome.core.types import DeviceInfo, PropKey, PropValue, TransportKind
from unihome.net.mqtt import MqttClient, build_publish
from unihome.router import RouterConfig, TransportRouter
from unihome.transports.base import Transport
from unihome.transports.esphome_mesh.pool import EspHomeProxyPool
from unihome.transports.esphome_mesh.state import MeshStateStore
from unihome.transports.esphome_mesh.transport import EspHomeMeshTransport
from unihome.transports.gateway_root.converters import catalog as xg3_catalog
from unihome.transports.xiaomihub.link import codec as link_codec

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# 1. smarthome-core@a58049d Rust kernels
# ---------------------------------------------------------------------------


def test_parse_ble_ad_ltv_and_hci_tap_decoder_with_engine() -> None:
    native = get_native_core()
    mac = "AA:BB:CC:11:22:33"
    mac_le = bytes.fromhex(mac.replace(":", ""))[::-1]
    mibeacon = bytes.fromhex("5850610c01") + mac_le + b"\x04\x10\x02\xe8\x00"
    ad = (
        b"\x02\x01\x06"
        + b"\x05\x09Lamp"
        + bytes([3 + len(mibeacon), 0x16, 0x95, 0xFE]) + mibeacon
        + b"\x05\xFF\x69\x09\xAA\xBB"
        + b"\x03\x03\x28\x18"
    )
    name, svc, mfr, mesh_msgs, mesh_bcns, uuids = native.parse_ble_ad_ltv(ad)
    assert name == "Lamp"
    assert svc[0xFE95] == mibeacon
    assert mfr[0x0969] == b"\xAA\xBB"
    assert mesh_msgs == [] and mesh_bcns == []
    assert 0x1828 in uuids

    adv = parse_ad_structures(mac, -63, ad, source_node="rn01")
    assert adv.name == "Lamp" and adv.mibeacon == mibeacon
    assert parse_relevant_ad_structures(mac, -80, b"\x02\x01\x06\x03\x09Hi") is None

    # HciTapDecoder: legacy (0x02) + extended (0x0D) + RSSI 127 skip + BleMeshEngine RSSI feed
    legacy = bytearray([0x02, 0x02, 0x00, 0x01]) + mac_le + bytes([len(ad)]) + ad + bytes([(-55) & 0xFF])
    legacy += bytes([0x00, 0x00]) + mac_le + bytes([len(ad)]) + ad + bytes([127])
    ext_hdr = bytearray(24)
    ext_hdr[2] = 0x01
    ext_hdr[3:9] = mac_le
    ext_hdr[13] = (-64) & 0xFF
    ext_hdr[23] = len(ad)
    ext = bytes([0x0D, 0x01]) + bytes(ext_hdr) + ad
    wire = (
        b"UH\x00\x00"
        + b"UH" + struct.pack("<H", len(legacy)) + bytes(legacy)
        + b"UH" + struct.pack("<H", len(ext)) + ext
    )

    dec = native.HciTapDecoder()
    eng = native.BleMeshEngine(64)
    out = []
    for idx in range(0, len(wire), 5):
        out.extend(dec.feed_to_engine(wire[idx : idx + 5], eng, 7, True))
    assert len(out) == 2
    assert out[0][0] == mac and out[0][1] == -55
    assert out[1][0] == mac and out[1][1] == -64
    assert eng.resolve_nearest_proxy(0xAABBCC112233, 60_000) == 7


def test_mesh_pdu_codec_roundtrip_with_mesh_decoder() -> None:
    native = get_native_core()
    net_key = bytes.fromhex("7dd7364cd842ad18c17c2b820c84c3d6")
    app_key = bytes.fromhex("63964771734fbd76e3b40519d1d94a48")
    dev_key = bytes.fromhex("9d6dd0e96eb25dc19a40ed9914f8f03f")
    codec = native.MeshPduCodec(net_key, app_key, 0x12345678, 0x0001)

    enc_acc = encrypt_access(
        app_key, dev=False, iv_index=0x12345678, seq=42, src=0x0010, dst=0x0001,
        access=b"\x82\x04\x01", _pdu_codec=codec,
    )
    dec_acc = decrypt_access(
        app_key, dev=False, iv_index=0x12345678, seq=42, src=0x0010, dst=0x0001,
        enc=enc_acc, _pdu_codec=codec,
    )
    assert dec_acc == b"\x82\x04\x01"

    enc_dev = encrypt_access(
        dev_key, dev=True, iv_index=0x12345678, seq=43, src=0x0001, dst=0x0010,
        access=b"\x80\x03\x00", _pdu_codec=codec,
    )
    assert decrypt_access(
        dev_key, dev=True, iv_index=0x12345678, seq=43, src=0x0001, dst=0x0010,
        enc=enc_dev, _pdu_codec=codec,
    ) == b"\x80\x03\x00"

    pdu = encrypt_network_pdu(
        net_key=net_key, iv_index=0x12345678, ctl=False, ttl=7, seq=42, src=0x0010, dst=0x0001,
        transport_pdu=bytes([0x40 | (codec.aid & 0x3F)]) + enc_acc, _pdu_codec=codec,
    )
    npdu = decrypt_network_pdu(pdu, net_key, 0x12345678, _pdu_codec=codec)
    assert npdu is not None and npdu.src == 0x0010 and npdu.dst == 0x0001

    sender = MeshDecoder(net_key, app_key, iv_index=0x12345678, own_address=0x0010)
    receiver = MeshDecoder(net_key, app_key, iv_index=0x12345678, own_address=0x0001)
    pdus, used = sender.build_access_pdus(0x0001, b"\x82\x04\x01", seq=100)
    assert used == 1 and len(pdus) == 1
    msgs = receiver.ingest_network_pdu(pdus[0])
    assert len(msgs) == 1 and msgs[0].kind == "onoff" and msgs[0].data["on"] is True


def test_mqtt_single_buffer_link_wire_and_prop_diff_py() -> None:
    native = get_native_core()
    dec = native.MqttStreamDecoder()
    pkt = build_publish("device/1/prop", b'{"value":1}', qos=0)
    res = dec.feed_bytes(pkt, 4, False)
    assert len(res) == 1
    kind, _flags, topic, _mid, payload, raw_remaining = res[0]
    assert kind == 3 and topic == "device/1/prop" and payload == b'{"value":1}'
    assert raw_remaining == b""
    assert MqttClient  # import sanity

    # Link codec wire-link roundtrip + pending_bytes()
    body = {"ok": True, "n": -42, "f": 3.5, "b": b"\x01\x02", "xs": [1, "a", None]}
    wire = link_codec.encode_frame(link_codec.RESULT, seq=17, body=body)
    fdec = link_codec.FrameDecoder()
    assert fdec.feed(wire[:3]) == []
    assert len(fdec._buf) == 3
    frames = fdec.feed(wire[3:])
    assert frames == [(link_codec.RESULT, 17, body)]
    assert fdec._buf == b""

    # PropDiffCache.check_and_update_py scalar + type separation
    pdiff = native.PropDiffCache(16)
    assert pdiff.check_and_update_py("d1", 2, 1, True) is True
    assert pdiff.check_and_update_py("d1", 2, 1, True) is False
    assert pdiff.check_and_update_py("d1", 2, 1, 1) is True
    assert pdiff.check_and_update_py("d1", 2, 1, "1") is True
    assert pdiff.check_and_update_py("d1", 2, 1, None) is True
    assert pdiff.check_and_update_py("d1", 2, 1, None) is False
    assert pdiff.check_and_update_py("d1", 2, 1, 2.5) is True
    assert pdiff.check_and_update_py("d1", 2, 1, 2.5) is False


def test_xg3_and_customizes_rodata_parity() -> None:
    customizes_store.clear_shipped_cache()
    xg3_catalog.clear_cache()
    store = get_spec_store()
    assert store.available is True
    assert xg3_catalog.is_loaded() is True
    hit = xg3_catalog.lookup("lumi.sensor_ht.v1")
    assert hit is not None and hit[1].kind == "zigbee"
    assert xg3_catalog.model_kind("miaomiaoce.sensor_ht.t2") == "ble"

    gz = ROOT / "unihome" / "core" / "customizes" / "data" / "miot_customizes.json"
    if not gz.is_file():
        gz = ROOT / "unihome" / "core" / "customizes" / "data" / "miot_customizes.json.gz"
    raw = gzip.decompress(gz.read_bytes()) if gz.suffix == ".gz" else gz.read_bytes()
    doc = json.loads(raw.decode("utf-8"))
    customizes_store.set_user_customizes({"fake.wave4.v1": {"chunk_properties": 2}})
    try:
        layered = customizes_store.load_customizes()
        assert customizes_store._shipped.cache_info().currsize == 0
        assert layered.model_options("fake.wave4.v1") == {"chunk_properties": 2}
        parsed_doc = customizes_store.parse(doc)
        sample_model = next(m for m in doc["models"] if "*" not in m and "?" not in m and "[" not in m)
        assert layered.model_options(sample_model) == parsed_doc.model_options(sample_model)
        assert "chunk_coordinators" in layered.model_options("xiaomi.aircondition.mc1")
    finally:
        customizes_store.set_user_customizes({})


# ---------------------------------------------------------------------------
# 2. P0 / P1 regressions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_runtime_async_stop_idempotent_and_cancels_tasks_and_cloud_inflight(
    harness: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = await harness.setup()
    rt = entry.runtime_data
    rt.last_seen["d1"] = 1.0

    order: list[str] = []
    orig_sup_stop = rt.supervisor.stop
    orig_stack_stop = rt.stack.stop

    def _sup_stop() -> None:
        order.append("supervisor_stop")
        orig_sup_stop()

    async def _stack_stop() -> None:
        order.append("stack_stop")
        await orig_stack_stop()

    monkeypatch.setattr(rt.supervisor, "stop", _sup_stop)
    monkeypatch.setattr(rt.stack, "stop", _stack_stop)

    async def _slow_worker() -> None:
        await asyncio.sleep(60.0)

    worker = rt._spawn(_slow_worker())
    assert worker is not None

    await asyncio.gather(rt.async_stop(), rt.async_stop())
    assert order == ["supervisor_stop", "stack_stop"]
    assert worker.cancelled()
    assert rt.last_seen == {}

    # _async_stop_runtime wrapper invokes rt.async_stop cleanly once
    called = 0

    async def _fake_stop() -> None:
        nonlocal called
        called += 1

    await _async_stop_runtime(
        SimpleNamespace(data={}),
        SimpleNamespace(async_stop=_fake_stop, _ai=None),
    )
    assert called == 1

    # CloudAccountManager.async_close cancels inflight_inc tasks
    hass = SimpleNamespace(data={})
    mgr = CloudAccountManager(hass, entry_id="e_w4", store_factory=lambda _k: SimpleNamespace(
        async_load=lambda: asyncio.sleep(0),
        async_save=lambda _d: asyncio.sleep(0),
    ))
    pending = asyncio.create_task(asyncio.sleep(60.0))
    mgr._coord.inflight_inc[("k",)] = pending
    await mgr.async_close()
    assert pending.cancelled()
    assert mgr._coord.inflight_inc == {}


@pytest.mark.asyncio
async def test_router_stop_bounds_flush_and_stops_all_transports() -> None:
    class _SlowFlushRouter(TransportRouter):
        async def _flush_pending_writes(self, timeout_s: float = 1.5) -> None:
            await asyncio.sleep(60.0)

    class _Tr(Transport):
        kind = TransportKind.CENTRAL_MIPS

        def __init__(self, bus: EventBus) -> None:
            super().__init__(bus)
            self.stopped = False

        async def start(self) -> None:
            pass

        async def stop(self) -> None:
            self.stopped = True

        async def list_devices(self) -> list[DeviceInfo]:
            return []

        async def get_props(self, keys: list[PropKey]) -> list[PropValue]:
            return []

        async def set_props(self, values: list[PropValue]) -> list[PropValue]:
            return []

        def can_reach(self, did: str) -> bool:
            return False

        async def call_action(self, call: Any) -> dict[str, Any]:
            return {"code": 0}

    bus = EventBus()
    tr = _Tr(bus)
    router = _SlowFlushRouter([tr], bus, config=RouterConfig())
    await asyncio.wait_for(router.stop(), timeout=2.5)
    assert tr.stopped is True


def test_esphome_pool_and_transport_set_adapter_rebinds_without_leaks() -> None:
    bus = EventBus()
    a1 = BleAdapter(bus)
    a2 = BleAdapter(bus)
    state = MeshStateStore()
    pool = EspHomeProxyPool(a1, state)
    assert len(a1._mesh_listeners) == 1
    pool.set_adapter(a2)
    assert len(a1._mesh_listeners) == 0
    assert len(a2._mesh_listeners) == 1

    tr = EspHomeMeshTransport(bus, state, adapter=a1)
    assert len(a1._mesh_listeners) == 2
    assert tr.pool.adapter is a1
    tr.set_adapter(a2)
    assert tr.adapter is a2 and tr.pool.adapter is a2
    assert len(a1._mesh_listeners) == 0
    assert len(a2._mesh_listeners) == 3


def test_esphome_mesh_state_missing_file_marks_loaded(tmp_path: Path) -> None:
    st = MeshStateStore(path=tmp_path / "missing_seq.json")
    assert st._loaded is False
    st.load()
    assert st._loaded is True


def test_mesh_self_healer_bounds_last_beacon_ts() -> None:
    rt = SimpleNamespace(
        hass=None,
        entry=None,
        hub=SimpleNamespace(devices={}),
        stack=SimpleNamespace(ble=None),
    )
    healer = MeshResetSelfHealer(rt)
    now = time.time()
    healer._last_beacon_ts["AA:BB:CC:00:00:01"] = now - 90_000.0
    for i in range(300):
        healer._last_beacon_ts[f"AA:BB:CC:00:{i >> 8:02X}:{i & 0xFF:02X}"] = now - (300 - i)
    healer._prune_beacon_ts(now)
    assert "AA:BB:CC:00:00:01" not in healer._last_beacon_ts
    assert len(healer._last_beacon_ts) <= 256


@pytest.mark.asyncio
async def test_runtime_trigger_did_gating(hass: Any, harness: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = await harness.setup()
    rt = entry.runtime_data
    sent: list[tuple[str, str, Any]] = []
    monkeypatch.setattr(
        "custom_components.unihome.runtime.async_dispatcher_send",
        lambda _h, sig, kind, payload: sent.append((sig, kind, payload)),
    )

    rt._notify("1001", "prop", (2, 1))
    assert sent == []

    unreg = rt.register_trigger_did("1001")
    rt._notify("1001", "prop", (2, 1))
    assert len(sent) == 1 and sent[0][1:] == ("prop", (2, 1))
    unreg()
    rt._notify("1001", "prop", (2, 1))
    assert len(sent) == 1
    assert callable(dt_mod.async_attach_trigger)


def test_panasonic_and_haier_manager_entry_isolation() -> None:
    e1 = SimpleNamespace(entry_id="e_iso_1")
    e2 = SimpleNamespace(entry_id="e_iso_2")
    hass = SimpleNamespace(data={})
    try:
        m1 = panasonic_cloud.panasonic_manager(hass, e1)
        m2 = panasonic_cloud.panasonic_manager(hass, e2)
        assert m1 is not m2
        m1_again = panasonic_cloud.panasonic_manager(hass, e1)
        assert m1_again is m1
        e1_new = SimpleNamespace(entry_id="e_iso_1")
        m1_recreated = panasonic_cloud.panasonic_manager(hass, e1_new)
        assert m1_recreated is not m1
        assert haier_cloud.haier_manager(hass, e1) is not None
    finally:
        hass.data.clear()
