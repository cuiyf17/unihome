import struct

from unihome.ble import ad
from unihome.ble.mibeacon import build_frame

MAC = "A4:C1:38:11:22:33"


def fe95_adv(extra=b""):
    frame = build_frame(version=3, product_id=0x055B, frame_cnt=1, mac=MAC,
                        objects=struct.pack("<HBh", 0x1004, 2, 215))
    return ad.build_ad_structure(0x01, b"\x06") + ad.build_service_data_ad(0xFE95, frame) + extra


def test_parse_ad_structures():
    raw = fe95_adv(ad.build_ad_structure(0x09, b"LYWSD03MMC")
                   + ad.build_ad_structure(0x2B, bytes(20))
                   + ad.build_ad_structure(0x2A, b"\x01" + bytes(21))
                   + ad.build_service_data_ad(0x1828, b"\x00" + bytes(8)))
    a = ad.parse_ad_structures("aa:bb:cc:dd:ee:ff", -60, raw)
    assert a.mac == "AA:BB:CC:DD:EE:FF" and a.rssi == -60 and a.name == "LYWSD03MMC"
    assert a.mibeacon is not None and a.mesh_proxy == b"\x00" + bytes(8)
    assert len(a.mesh_messages) == 1 and len(a.mesh_beacons) == 1


def test_parse_ad_truncated_is_safe():
    a = ad.parse_ad_structures("AA:BB:CC:DD:EE:FF", -60, fe95_adv()[:-3] + b"")
    assert a.mibeacon is None
    assert ad.parse_ad_structures("AA:BB:CC:DD:EE:FF", -60, b"\x00\x05").service_data == {}
    assert ad.parse_ad_structures("AA:BB:CC:DD:EE:FF", -60, b"").service_data == {}


def test_esphome_raw_batch():
    payload = ad.build_esphome_raw_advs([(MAC, -71, fe95_adv()), ("11:22:33:44:55:66", -90, b"")])
    advs = ad.parse_esphome_message(ad.ESPHOME_MSG_LE_RAW_ADVS, payload)
    assert [a.mac for a in advs] == [MAC, "11:22:33:44:55:66"]
    assert advs[0].rssi == -71 and advs[0].mibeacon is not None


def test_esphome_legacy_message():
    sd = (ad.pb_bytes(1, b"0000fe95-0000-1000-8000-00805f9b34fb") + ad.pb_bytes(3, b"\x01\x02\x03"))
    msg = (ad.pb_varint(1, int(MAC.replace(":", ""), 16)) + ad.pb_bytes(2, b"name")
           + ad.pb_varint(3, (-55 << 1) ^ (-55 >> 63)) + ad.pb_bytes(5, sd))
    (a,) = ad.parse_esphome_message(ad.ESPHOME_MSG_LE_ADV, msg)
    assert a.mac == MAC and a.rssi == -55 and a.name == "name" and a.service_data[0xFE95] == b"\x01\x02\x03"


def test_esphome_garbage_and_unknown_type():
    assert ad.parse_esphome_message(ad.ESPHOME_MSG_LE_RAW_ADVS, b"\x0a\xff\xff") == []
    assert ad.parse_esphome_message(ad.ESPHOME_MSG_LE_RAW_ADVS, b"\x0b") == []
    assert ad.parse_esphome_message(1, b"\x08\x01") == []
    assert ad.parse_esphome_message(ad.ESPHOME_MSG_LE_ADV, struct.pack("<B", 0x09) + b"\x00") == []


def test_ad_accepts_bytearray_and_writable_memoryview():
    raw = fe95_adv(ad.build_ad_structure(0x09, b"Sensor"))
    for wrap in (bytearray, lambda b: memoryview(bytearray(b))):
        buf = wrap(raw)
        assert ad.has_relevant_ble_ad(buf) is True
        parsed = ad.parse_ad_structures(MAC, -55, buf)
        assert parsed.name == "Sensor" and parsed.mibeacon is not None
        rel = ad.parse_relevant_ad_structures(MAC, -55, buf)
        assert rel is not None and rel.mibeacon is not None

        batch = ad.build_esphome_raw_advs([(MAC, -60, raw)])
        advs = ad.parse_esphome_message(ad.ESPHOME_MSG_LE_RAW_ADVS, wrap(batch))
        assert len(advs) == 1 and advs[0].mibeacon is not None

        sd = ad.pb_bytes(1, wrap(b"0000fe95-0000-1000-8000-00805f9b34fb")) + ad.pb_bytes(3, wrap(b"\x01\x02"))
        msg = ad.pb_varint(1, int(MAC.replace(":", ""), 16)) + ad.pb_bytes(5, wrap(sd))
        (leg,) = ad.parse_esphome_message(ad.ESPHOME_MSG_LE_ADV, wrap(msg))
        assert leg.service_data[0xFE95] == b"\x01\x02"


def test_uuid_to_u16_rejects_signed_and_non_hex_strings():
    assert ad.uuid_to_u16("fe95") == 0xFE95
    assert ad.uuid_to_u16("0000FE95-0000-1000-8000-00805F9B34FB") == 0xFE95
    for bad in ("-001", "+001", "0x01", "0000-001-0000-1000-8000-00805f9b34fb", "0000+001-0000-1000-8000-00805f9b34fb"):
        assert ad.uuid_to_u16(bad) is None
