"""Tests for BTHome v1/v2 parsing, BLE unification, and ESPHome BLE proxy forwarding."""
from __future__ import annotations

import struct
from types import SimpleNamespace

from cryptography.hazmat.primitives.ciphers.aead import AESCCM

from unihome.ble import (
    BTHOME_V1_ENC_UUID16,
    BTHOME_V1_UUID16,
    BTHOME_V2_UUID16,
    BleAdapter,
    BleKeyInfo,
    BleSettings,
    BleakSource,
    CachedKeyProvider,
    parse_bthome,
)
from unihome.ble.ad import build_service_data_ad
from unihome.core import bus as busmod
from unihome.core.bus import EventBus
from unihome.platforms.esphome import EspHomeManager, EspHomeNodeSpec


def test_parse_bthome_v2_plain_and_events() -> None:
    # dev_info=0x40 (v2, unencrypted), pkt_id=9, temp=23.45C (2345 LE), door=True, button=double_press (0x02)
    payload = bytes([0x40, 0x00, 9, 0x02]) + struct.pack("<h", 2345) + bytes([0x1A, 1, 0x3A, 0x02])
    frame = parse_bthome(BTHOME_V2_UUID16, payload, mac="AA:BB:CC:DD:EE:10")
    assert frame.version == 2
    assert not frame.encrypted
    assert frame.packet_id == 9
    by_name = {m.name: m for m in frame.measurements}
    assert by_name["temperature"].value == 23.45
    assert by_name["door"].value is True
    assert by_name["button"].value == "double_press"


def test_parse_bthome_v2_and_v1_encrypted() -> None:
    mac = "54:48:E6:8F:80:A5"
    mac_b = bytes.fromhex(mac.replace(":", ""))
    key = bytes.fromhex("231d39c1d7cc1ab1aee224cd096db932")
    cnt = struct.pack("<I", 0x11223344)

    # v2 encrypted
    plain_v2 = bytes([0x02]) + struct.pack("<h", 2510) + bytes([0x21, 1])
    nonce_v2 = mac_b + struct.pack("<HB", BTHOME_V2_UUID16, 0x41) + cnt
    ct_v2 = AESCCM(key, tag_length=4).encrypt(nonce_v2, plain_v2, None)
    payload_v2 = bytes([0x41]) + ct_v2[:-4] + cnt + ct_v2[-4:]
    f2 = parse_bthome(BTHOME_V2_UUID16, payload_v2, mac=mac, bindkey=key)
    assert f2.encrypted is True
    assert f2.counter == 0x11223344
    assert {m.name: m.value for m in f2.measurements} == {"temperature": 25.1, "motion": True}

    # v1 plain (ctrl=0x03 uint8 len=3 => obj=0x02 len2? wait ctrl = (dtype<<5)|(1+len) -> 2-byte temp=0x23)
    plain_v1 = bytes([0x23, 0x02]) + struct.pack("<h", 2150) + bytes([0x02, 0x01, 88])
    f1p = parse_bthome(BTHOME_V1_UUID16, plain_v1, mac=mac)
    assert {m.name: m.value for m in f1p.measurements} == {"temperature": 21.5, "battery": 88}

    # v1 encrypted
    nonce_v1 = mac_b + struct.pack("<H", BTHOME_V1_ENC_UUID16) + cnt
    ct_v1 = AESCCM(key, tag_length=4).encrypt(nonce_v1, plain_v1, None)
    payload_v1_enc = ct_v1[:-4] + cnt + ct_v1[-4:]
    f1e = parse_bthome(BTHOME_V1_ENC_UUID16, payload_v1_enc, mac=mac, bindkey=key)
    assert f1e.encrypted is True
    assert {m.name: m.value for m in f1e.measurements} == {"temperature": 21.5, "battery": 88}


def test_ble_adapter_bthome_dedup_and_bleak_forwarding() -> None:
    bus = EventBus()
    props: list = []
    events: list = []
    bus.subscribe(busmod.PROP, props.append)
    bus.subscribe(busmod.EVENT, events.append)

    adapter = BleAdapter(
        bus,
        CachedKeyProvider([BleKeyInfo(mac="AA:BB:CC:DD:EE:22", did="bthome_door1", name="Door")]),
        BleSettings(publish_rssi=True),
    )
    payload = bytes([0x40, 0x00, 12, 0x1A, 1, 0x3A, 0x01])
    src = BleakSource(adapter, scanner_factory=lambda **kw: None)
    src._on_detect(
        SimpleNamespace(address="AA:BB:CC:DD:EE:22", name="Door"),
        SimpleNamespace(service_data={"0000fcd2-0000-1000-8000-00805f9b34fb": payload}, rssi=-62, local_name="Door"),
    )
    assert len(props) == 2  # door binary + rssi
    assert props[0].key.did == "bthome_door1"
    assert props[0].value is True
    assert len(events) == 1
    assert events[0].args == [{"event_type": "press"}]

    # Duplicate packet_id dropped
    src._on_detect(
        SimpleNamespace(address="AA:BB:CC:DD:EE:22", name="Door"),
        SimpleNamespace(service_data={"0000fcd2-0000-1000-8000-00805f9b34fb": payload}, rssi=-62, local_name="Door"),
    )
    assert adapter.stats["duplicate"] == 1


async def test_esphome_bluetooth_proxy_forwards_bthome_to_ble_adapter() -> None:
    bus = EventBus()
    props: list = []
    bus.subscribe(busmod.PROP, props.append)
    adapter = BleAdapter(bus)

    class _ProxyClient:
        def __init__(self, spec) -> None:
            self._ble_cb = None

        async def connect(self, login: bool = True) -> None:
            pass

        async def disconnect(self) -> None:
            pass

        async def device_info(self):
            return SimpleNamespace(
                name="proxy1", friendly_name="Proxy 1", mac_address="AA:BB:CC:00:00:01",
                esphome_version="2026.10.1", bluetooth_proxy_feature_flags=1,
            )

        async def list_entities_services(self):
            return [], []

        def subscribe_states(self, cb) -> None:
            pass

        def subscribe_bluetooth_le_raw_advertisements(self, cb) -> None:
            self._ble_cb = cb

    proxy_clients: list[_ProxyClient] = []
    mgr = EspHomeManager(
        client_factory=lambda spec: proxy_clients.append(c := _ProxyClient(spec)) or c,
        ble_adv_callback=adapter.ingest_advertisement,
    )
    mgr.set_specs([EspHomeNodeSpec("p1", "p1", "Proxy 1", "10.0.0.50")])
    await mgr.connect("p1")

    bth_raw = bytes([0x40, 0x01, 77, 0x02]) + struct.pack("<h", 2240)
    ad_bytes = build_service_data_ad(0xFCD2, bth_raw)
    proxy_clients[0]._ble_cb(SimpleNamespace(
        advertisements=[SimpleNamespace(address=0x112233445566, rssi=-58, address_type=0, data=ad_bytes)]
    ))
    vals = {p.key.piid: p.value for p in props}
    assert vals[0x01] == 77
    assert vals[0x02] == 22.4
    await mgr.async_close()


def test_parse_bthome_v1_rejects_non_finite_float() -> None:
    import pytest
    from unihome.ble.bthome import BTHomeError

    # ctrl: dtype=2 (float), len=5 (1 obj byte + 4 float bytes) -> (2<<5)|5 = 0x45
    nan_payload = bytes([0x45, 0x02]) + struct.pack("<f", float("nan"))
    with pytest.raises(BTHomeError, match="non-finite"):
        parse_bthome(BTHOME_V1_UUID16, nan_payload, mac="AA:BB:CC:DD:EE:10")


def test_parse_bthome_accepts_bytearray_and_writable_memoryview(monkeypatch) -> None:
    from unihome.ble import bthome as bt_mod

    mac = "54:48:E6:8F:80:A5"
    mac_be = bytes.fromhex(mac.replace(":", ""))
    key = bytes.fromhex("231d39c1d7cc1ab1aee224cd096db932")
    cnt = struct.pack("<I", 42)
    plain_v2 = bytes([0x02]) + struct.pack("<h", 2400)
    nonce_v2 = mac_be + struct.pack("<HB", BTHOME_V2_UUID16, 0x41) + cnt
    ct_v2 = AESCCM(key, tag_length=4).encrypt(nonce_v2, plain_v2, None)
    # Official BTHome v2: dev_info=0x41 -> v2, encrypted (bit 1 is reserved and must be 0)
    payload_v2 = bytes([0x41]) + ct_v2[:-4] + cnt + ct_v2[-4:]

    for wrap in (bytearray, lambda b: memoryview(bytearray(b))):
        f = parse_bthome(BTHOME_V2_UUID16, wrap(payload_v2), mac=mac, bindkey=wrap(key))
        assert f.mac == mac and f.counter == 42
        assert {m.name: m.value for m in f.measurements} == {"temperature": 24.0}

    # Verify cryptography fallback also handles bytearray and writable memoryview
    monkeypatch.setattr(bt_mod, "_NATIVE_AES_CCM_DECRYPT", None)
    for wrap in (bytearray, lambda b: memoryview(bytearray(b))):
        f_fb = parse_bthome(BTHOME_V2_UUID16, wrap(payload_v2), mac=mac, bindkey=wrap(key))
        assert f_fb.mac == mac and f_fb.counter == 42


def test_encrypted_bthome_monotonic_counter_and_64bit_replay_window(monkeypatch) -> None:
    from unihome.ble import adapter as adapter_mod

    mac = "54:48:E6:8F:80:A5"
    mac_be = bytes.fromhex(mac.replace(":", ""))
    key = bytes.fromhex("231d39c1d7cc1ab1aee224cd096db932")
    t_now = [1000.0]
    monkeypatch.setattr(adapter_mod.time, "monotonic", lambda: t_now[0])

    def make_v2(counter: int, temp_x100: int = 2300) -> bytes:
        cnt = struct.pack("<I", counter)
        plain = bytes([0x02]) + struct.pack("<h", temp_x100)
        nonce = mac_be + struct.pack("<HB", BTHOME_V2_UUID16, 0x41) + cnt
        ct = AESCCM(key, tag_length=4).encrypt(nonce, plain, None)
        return bytes([0x41]) + ct[:-4] + cnt + ct[-4:]

    def make_v1(counter: int, temp_x100: int = 2300) -> bytes:
        cnt = struct.pack("<I", counter)
        plain = bytes([0x23, 0x02]) + struct.pack("<h", temp_x100)
        nonce = mac_be + struct.pack("<H", BTHOME_V1_ENC_UUID16) + cnt
        ct = AESCCM(key, tag_length=4).encrypt(nonce, plain, None)
        return ct[:-4] + cnt + ct[-4:]

    bus = EventBus()
    adp = BleAdapter(
        bus,
        CachedKeyProvider([BleKeyInfo(mac=mac, bindkey=key, did="bt_enc_1")]),
        BleSettings(dedup_window=4),
    )

    f_10 = make_v2(10)
    assert adp.ingest_bthome(BTHOME_V2_UUID16, f_10, mac=mac) == 1

    # Push > dedup_window (4) newer frames (11..30) to evict any short FIFO
    for c in range(11, 31):
        assert adp.ingest_bthome(BTHOME_V2_UUID16, make_v2(c), mac=mac) == 1

    # Replaying old encrypted frame c=10 must STILL be rejected (inside 64-bit window & seen)
    assert adp.ingest_bthome(BTHOME_V2_UUID16, f_10, mac=mac) == 0

    # Out-of-order unseen frame within 64-bit window (c=5) accepted once, then rejected on replay
    f_5 = make_v2(5)
    assert adp.ingest_bthome(BTHOME_V2_UUID16, f_5, mac=mac) == 1
    assert adp.ingest_bthome(BTHOME_V2_UUID16, f_5, mac=mac) == 0

    # Advance past 64 and reject stale frame outside 64-bit window
    assert adp.ingest_bthome(BTHOME_V2_UUID16, make_v2(100), mac=mac) == 1
    assert adp.ingest_bthome(BTHOME_V2_UUID16, make_v2(20), mac=mac) == 0

    # Reboot recovery after >= 600s silence accepts reset counter (v1 encrypted too)
    t_now[0] += 650.0
    assert adp.ingest_bthome(BTHOME_V1_ENC_UUID16, make_v1(0), mac=mac) == 1
    assert adp.ingest_bthome(BTHOME_V1_ENC_UUID16, make_v1(0), mac=mac) == 0

    # Unencrypted BTHome still uses dev.recent dedup
    mac2 = "AA:BB:CC:DD:EE:99"
    adp2 = BleAdapter(bus, settings=BleSettings(accept_bthome_plain=True, dedup_window=4))
    plain_p = bytes([0x40, 0x00, 1, 0x02]) + struct.pack("<h", 2100)
    assert adp2.ingest_bthome(BTHOME_V2_UUID16, plain_p, mac=mac2) == 1
    assert adp2.ingest_bthome(BTHOME_V2_UUID16, plain_p, mac=mac2) == 0


def test_rust_bthome_native_codec_parity(monkeypatch) -> None:
    from unihome.ble import bthome as bt_mod

    assert bt_mod._NATIVE_BTHOME_PARSE is not None
    payload = (
        bytes([0x44, 0x00, 17, 0x02])
        + struct.pack("<h", -1234)
        + bytes([0x1A, 1, 0x3A, 0x04, 0x3C, 0x02, 5, 0x53, 3])
        + b"ok!"
        + bytes([0x54, 2, 0xCA, 0xFE])
    )
    rust_frame = parse_bthome(BTHOME_V2_UUID16, payload, mac="aa:bb:cc:dd:ee:ff")
    monkeypatch.setattr(bt_mod, "_NATIVE_BTHOME_PARSE", None)
    py_frame = parse_bthome(BTHOME_V2_UUID16, payload, mac="aa:bb:cc:dd:ee:ff")
    assert rust_frame == py_frame
