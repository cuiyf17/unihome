"""Zigbee + BLE (MiBeacon) decoders."""
from __future__ import annotations

import json

from unihome.core.types import ActionCall, PropKey, PropValue, TransportKind
from unihome.transports.gateway_root.converters import ble, zigbee


def test_decode_mi_spec_report():
    payload = {
        "cmd": "report",
        "did": "lumi.158d0001",
        "mi_spec": [
            {"siid": 2, "piid": 1, "value": True},
            {"siid": 2, "piid": 2, "value": 42},
        ],
    }
    props = zigbee.decode_report(payload)
    assert [(p.key.siid, p.key.piid, p.value) for p in props] == [(2, 1, True), (2, 2, 42)]
    assert all(p.key.did == "lumi.158d0001" for p in props)
    assert all(p.source is TransportKind.GATEWAY_ROOT for p in props)


def test_decode_report_from_bytes():
    raw = json.dumps({"cmd": "heartbeat", "did": "lumi.x",
                      "mi_spec": [{"siid": 3, "piid": 1, "value": 88}]}).encode()
    props = zigbee.decode_report(raw)
    assert len(props) == 1 and props[0].value == 88


def test_decode_report_ignores_non_report_and_bad():
    assert zigbee.decode_report({"cmd": "write", "did": "x"}) == []
    assert zigbee.decode_report(b"not-json") == []
    assert zigbee.decode_report({"cmd": "report"}) == []  # no did


def test_legacy_res_name_needs_map():
    payload = {"cmd": "report", "did": "lumi.y",
               "params": [{"res_name": "8.0.2021", "value": 2980}]}
    assert zigbee.decode_report(payload) == []  # unmapped -> skipped
    res_map = {"8.0.2021": (3, 1)}
    props = zigbee.decode_report(payload, res_map=res_map)
    assert len(props) == 1
    assert (props[0].key.siid, props[0].key.piid, props[0].value) == (3, 1, 2980)


def test_zigbee_event_decode():
    payload = {"cmd": "report", "did": "lumi.btn",
               "mi_spec_event": [{"siid": 5, "eiid": 1, "args": [{"id": "click", "value": 1}]}]}
    events = zigbee.decode_event(payload)
    assert len(events) == 1
    assert (events[0].siid, events[0].eiid) == (5, 1)
    assert events[0].args == [{"id": "click", "value": 1}]


def test_encode_set_get_action():
    did = "lumi.z"
    sv = zigbee.encode_set(did, [PropValue(key=PropKey(did, 2, 1), value=True)])
    obj = json.loads(sv)
    assert obj == {"cmd": "write", "did": did, "mi_spec": [{"siid": 2, "piid": 1, "value": True}]}

    gv = json.loads(zigbee.encode_get(did, [PropKey(did, 2, 1), PropKey(did, 2, 2)]))
    assert gv == {"cmd": "read", "did": did,
                  "mi_spec": [{"siid": 2, "piid": 1}, {"siid": 2, "piid": 2}]}

    av = json.loads(zigbee.encode_action(ActionCall(did=did, siid=4, aiid=1, params=(7,))))
    assert av == {"cmd": "action", "did": did,
                  "mi_spec": [{"siid": 4, "aiid": 1, "in": [7]}]}


def test_ble_decode_sensor_props():
    frame = {
        "method": "_async.ble_event",
        "params": {
            "dev": {"did": "blt.3.abc", "mac": "AA:BB:CC:DD:EE:FF"},
            "evt": [
                {"eid": 0x1004, "edata": "e400"},   # temperature 22.8 C (0x00e4 = 228)
                {"eid": 0x1006, "edata": "1b02"},   # humidity 53.9 % (0x021b = 539)
                {"eid": 0x100A, "edata": "5b"},     # battery 91 %
            ],
            "gwts": 1700000000,
        },
    }
    props, events = ble.decode_ble_event(frame)
    assert events == []
    by_sp = {(p.key.siid, p.key.piid): p.value for p in props}
    assert by_sp[(2, 1)] == 22.8
    assert by_sp[(2, 2)] == 53.9
    assert by_sp[(3, 1)] == 91
    assert all(p.key.did == "blt.3.abc" for p in props)


def test_ble_negative_temperature():
    frame = {"method": "_async.ble_event",
             "params": {"dev": {"did": "blt.3.x"},
                        "evt": [{"eid": 0x1004, "edata": "9cff"}]}}  # 0xff9c = -100 -> -10.0
    props, _ = ble.decode_ble_event(frame)
    assert props[0].value == -10.0


def test_ble_motion_event_and_unknown_skip():
    frame = {"method": "_async.ble_event",
             "params": {"dev": {"did": "blt.3.pir"},
                        "evt": [{"eid": 0x0003, "edata": "64"},   # motion
                                {"eid": 0x9999, "edata": "00"}]}}  # unknown -> skip
    props, events = ble.decode_ble_event(frame)
    assert props == []
    assert len(events) == 1
    assert (events[0].siid, events[0].eiid) == (8, 2)
    assert events[0].args == [{"id": "motion", "value": 100}]


def test_ble_ignores_other_methods():
    assert ble.decode_ble_event({"method": "props"}) == ([], [])
    assert ble.decode_ble_event(b"garbage") == ([], [])


def test_zigbee_and_semantics_tolerate_none_nan_bool_and_non_numeric():
    from unihome.transports.gateway_root.converters import catalog, mgl03, semantics

    for mode in ("u8_1_100", "u8_0_100", "u8_0_100_ro", "hpa_to_pa"):
        assert zigbee.decode_miot_lumi_val(mode, "bad") is None
        assert zigbee.decode_miot_lumi_val(mode, None) is None
        assert zigbee.decode_miot_lumi_val(mode, float("nan")) is None
        assert zigbee.decode_miot_lumi_val(mode, float("inf")) is None
        assert zigbee._encode_miot_lumi_val(mode, None) is None
    assert zigbee.decode_miot_lumi_val("curtain_motor", None) is None
    assert zigbee.decode_miot_lumi_val("curtain_motor", "bad") == "bad"
    assert zigbee.decode_miot_lumi_val("curtain_status", "unknown") == 4
    assert zigbee._encode_miot_lumi_val("u8_power_on", None) == 0
    assert zigbee._encode_miot_lumi_val("u8_power_on", float("nan")) == 0
    assert zigbee._encode_miot_lumi_val("u8_1_100", "bad") == "bad"

    mconv = catalog.Conv("MathConv", "inching_time", params={"multiply": 0.5})
    assert semantics.encode(mconv, None) is None
    assert semantics.encode(mconv, "bad") == "bad"
    assert semantics.encode(mconv, True) is True

    # Bool siid/piid/eiid must not be coerced to 1/0
    assert zigbee.decode_report({
        "cmd": "report",
        "did": "lumi.x",
        "mi_spec": [{"siid": True, "piid": 1, "value": 1}, {"siid": 2, "piid": 1, "value": 5}],
    })[0].key.siid == 2
    assert zigbee.decode_event({
        "cmd": "report",
        "did": "lumi.x",
        "mi_spec": [{"siid": True, "eiid": 1}],
    }) == []
    assert mgl03.decode_miio_props({
        "method": "properties_changed",
        "did": "lumi.gw",
        "params": [{"siid": True, "piid": 1, "value": 1}],
    }) == []
    assert mgl03.decode_miio_write_acks({
        "did": "lumi.gw",
        "result": [{"siid": True, "piid": 1, "code": 0}],
    }) == []
    assert mgl03.decode_miio_events({
        "method": "event_occured",
        "did": "lumi.gw",
        "params": [{"siid": False, "eiid": 1}],
    }) == []
