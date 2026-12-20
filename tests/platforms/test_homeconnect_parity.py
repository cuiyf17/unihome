"""Tests for Bosch HomeConnect parity/fixes and Aqara hub catalog/zeroconf fixes."""
from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.unihome.ecosystems.aqara import hub_from_zeroconf
from unihome.core.bus import EventBus, PROP
from unihome.core.entities import Platform, build_entities
from unihome.core.spec import parse_spec
from unihome.core.spec_i18n import localize
from unihome.core.types import ActionCall, PropKey, PropValue
from unihome.platforms.aqara.catalog import build_catalog
from unihome.platforms.homeconnect import converter as hc_conv
from unihome.platforms.homeconnect.client import HomeConnectConfig
from unihome.platforms.homeconnect.protocol import DEFAULT_BSH_FEATURES, HCMessage
from unihome.platforms.homeconnect.transport import HomeConnectTransport


def test_default_bsh_features_and_spec_doc_parity() -> None:
    assert DEFAULT_BSH_FEATURES[558]["name"] == "BSH.Common.Option.StartInRelative"
    assert DEFAULT_BSH_FEATURES[5121]["name"] == "Dishcare.Dishwasher.Option.IntensivZone"
    assert DEFAULT_BSH_FEATURES[5123]["name"] == "Dishcare.Dishwasher.Option.HygienePlus"
    assert DEFAULT_BSH_FEATURES[5126]["name"] == "Dishcare.Dishwasher.Option.ExtraDry"

    spec = parse_spec(hc_conv.SPEC_DOC)
    descs_raw = build_entities(spec, hc_conv.MODEL, customizes=False)
    by_key_raw = {d.key: d for d in descs_raw}

    # Existing (2,1)..(2,8) preserved (without generic dishwasher customize override)
    for existing in (
        "switch_2_1",
        "sensor_2_2",
        "select_2_3",
        "sensor_2_4",
        "sensor_2_5",
        "binary_sensor_2_6",
        "switch_2_7",
        "switch_2_8",
    ):
        assert existing in by_key_raw

    descs = build_entities(spec, hc_conv.MODEL)
    by_key = {d.key: d for d in descs}

    # New (2,9)..(2,17)
    assert by_key["switch_2_9"].platform is Platform.SWITCH
    assert by_key["switch_2_10"].platform is Platform.SWITCH
    assert by_key["switch_2_11"].platform is Platform.SWITCH
    assert by_key["number_2_12"].platform is Platform.NUMBER
    assert by_key["number_2_12"].unit == "s"
    assert by_key["sensor_2_13"].platform is Platform.SENSOR
    assert by_key["sensor_2_13"].device_class == "timestamp"
    assert by_key["binary_sensor_2_14"].platform is Platform.BINARY_SENSOR
    assert by_key["binary_sensor_2_14"].device_class == "running"
    assert by_key["binary_sensor_2_14"].options.get("entity_category") == "diagnostic"
    assert by_key["binary_sensor_2_15"].platform is Platform.BINARY_SENSOR
    assert by_key["binary_sensor_2_15"].device_class is None
    assert by_key["binary_sensor_2_15"].options.get("entity_category") == "diagnostic"
    assert by_key["sensor_2_16"].platform is Platform.SENSOR
    assert by_key["binary_sensor_2_17"].platform is Platform.BINARY_SENSOR
    assert by_key["binary_sensor_2_17"].device_class == "connectivity"
    assert by_key["binary_sensor_2_17"].options.get("entity_category") == "diagnostic"

    loc = {d.key: d.name for d in localize(spec, descs, {}, lang="zh-CN")}
    assert loc["switch_2_9"] == "洗碗机强化洗"
    assert loc["switch_2_10"] == "洗碗机超干烘干"
    assert loc["switch_2_11"] == "洗碗机高温除菌"
    assert loc["number_2_12"] == "洗碗机预约延时"
    assert loc["sensor_2_13"] == "洗碗机预计完成时间"
    assert loc["binary_sensor_2_14"] == "洗碗机远程控制已激活"
    assert loc["binary_sensor_2_15"] == "洗碗机允许远程启动"
    assert loc["sensor_2_16"] == "洗碗机当前运行程序"
    assert loc["binary_sensor_2_17"] == "洗碗机在线状态"


def test_door_inversion_matches_miot_contact_state() -> None:
    conv = hc_conv.HomeConnectConverter()
    dev = hc_conv.device_info("homeconnect:1", host="192.0.2.10")

    def _decode_door(raw_val: Any) -> bool:
        pvs, _ = conv.decode([{"uid": 527, "value": raw_val}], device=dev)
        return next(pv.value for pv in pvs if (pv.key.siid, pv.key.piid) == hc_conv.DOOR_OPEN)

    # Open -> False (so UniHomeBinarySensor with binary_invert_flag renders True = Open)
    assert _decode_door(0) is False
    assert _decode_door("Open") is False
    # Closed / Locked -> True (so binary_invert_flag renders False = Closed)
    assert _decode_door(1) is True
    assert _decode_door("Closed") is True
    assert _decode_door(2) is True
    assert _decode_door("Locked") is True


def test_selected_program_options_and_start_program_per_device() -> None:
    conv = hc_conv.HomeConnectConverter()
    dev1 = hc_conv.device_info("homeconnect:dw1", host="192.0.2.11")
    dev2 = hc_conv.device_info("homeconnect:dw2", host="192.0.2.12")

    # Decode SelectedProgram (257) with nested options on dev1
    pvs, _ = conv.decode(
        [
            {
                "uid": 257,
                "value": 8194,
                "options": [
                    {"uid": 5121, "value": True},
                    {"uid": 5126, "value": False},
                    {"uid": 558, "value": 1800},
                ],
            },
            {"uid": 523, "value": True},
            {"uid": 517, "value": True},
        ],
        device=dev1,
    )
    got = {(pv.key.siid, pv.key.piid): pv.value for pv in pvs}
    assert got[hc_conv.PROGRAM] == "Dishcare.Dishwasher.Program.Intensiv70"
    assert got[hc_conv.INTENSIV_ZONE] is True
    assert got[hc_conv.EXTRA_DRY] is False
    assert got[hc_conv.START_IN_RELATIVE] == 1800
    assert got[hc_conv.REMOTE_CONTROL_ACTIVE] is True
    assert got[hc_conv.REMOTE_START_ALLOWED] is True

    # Also update dev1 via encode_set (turn on HygienePlus, turn off StartInRelative)
    steps = conv.encode_set(
        dev1.did,
        [
            PropValue(PropKey(dev1.did, *hc_conv.HYGIENE_PLUS), True),
            PropValue(PropKey(dev1.did, *hc_conv.START_IN_RELATIVE), 0),
        ],
        device=dev1,
    )
    assert ("value", 5123, True) in steps
    assert ("value", 558, 0) in steps

    # Pressing start_program on dev1 with empty params uses 8194 + active options (5121, 5123)
    kind, puid, opts = conv.encode_action(ActionCall(dev1.did, *hc_conv.ACT_START_PROGRAM), device=dev1)
    assert kind == "start_program"
    assert puid == 8194
    assert {"uid": 5121, "value": True} in opts
    assert {"uid": 5123, "value": True} in opts
    assert all(o["uid"] not in (5126, 558) for o in opts)

    # Selecting program on dev2 via encode_set tracks independently of dev1
    steps2 = conv.encode_set(
        dev2.did,
        [PropValue(PropKey(dev2.did, *hc_conv.PROGRAM), "Dishcare.Dishwasher.Program.Kurz60")],
        device=dev2,
    )
    assert steps2 == [("select_program", 8201, [])]
    kind2, puid2, opts2 = conv.encode_action(ActionCall(dev2.did, *hc_conv.ACT_START_PROGRAM), device=dev2)
    assert (kind2, puid2, opts2) == ("start_program", 8201, [])


def test_program_finish_time_and_active_program() -> None:
    fixed_now = datetime(2026, 12, 16, 10, 0, 0, tzinfo=UTC)
    conv = hc_conv.HomeConnectConverter(now_fn=lambda: fixed_now)
    dev = hc_conv.device_info("homeconnect:dw1", host="192.0.2.11")

    # Running with 3600s remaining -> finish time +1h and active-program label
    pvs, _ = conv.decode(
        [
            {"uid": 552, "value": 3},     # Run
            {"uid": 544, "value": 3600},  # 60m
            {"uid": 256, "value": 8201},  # Kurz60
        ],
        device=dev,
    )
    got = {(pv.key.siid, pv.key.piid): pv.value for pv in pvs}
    assert got[hc_conv.PROGRAM_FINISH_TIME] == fixed_now + timedelta(seconds=3600)
    assert got[hc_conv.ACTIVE_PROGRAM] == "Express 60"

    # Separate RemainingProgramTime update keeps using remembered Run state
    pvs2, _ = conv.decode([{"uid": 544, "value": 1800}], device=dev)
    got2 = {(pv.key.siid, pv.key.piid): pv.value for pv in pvs2}
    assert got2[hc_conv.PROGRAM_FINISH_TIME] == fixed_now + timedelta(seconds=1800)

    # Finished / ActiveProgram=0 clears both
    pvs3, _ = conv.decode([{"uid": 552, "value": 6}, {"uid": 256, "value": 0}], device=dev)
    got3 = {(pv.key.siid, pv.key.piid): pv.value for pv in pvs3}
    assert got3[hc_conv.PROGRAM_FINISH_TIME] is None
    assert got3[hc_conv.ACTIVE_PROGRAM] is None


@pytest.mark.asyncio
async def test_homeconnect_transport_connectivity_prop_lifecycle() -> None:
    class _MiniWs:
        def __init__(self) -> None:
            self.closed = False
            self._rx: asyncio.Queue[Any] = asyncio.Queue()
            self._rx.put_nowait(
                SimpleNamespace(
                    type=1,  # TEXT
                    data=HCMessage(
                        sid=1,
                        msg_id=1,
                        resource="/ei/initialValues",
                        version=2,
                        action="POST",
                        data=[{"edMsgID": 10}],
                    ).dump(),
                )
            )

        async def send_str(self, data: str) -> None:
            import json

            m = json.loads(data)
            res = m.get("resource")
            if res == "/ci/services":
                payload = [{"service": "ei", "version": 2}, {"service": "ro", "version": 1}]
            elif res == "/ro/allMandatoryValues":
                payload = [{"uid": 539, "value": 2}, {"uid": 527, "value": 1}]
            else:
                payload = []
            if m.get("action") in ("GET", "POST"):
                rsp = HCMessage(
                    sid=m.get("sID"),
                    msg_id=m.get("msgID"),
                    resource=res,
                    version=m.get("version", 1),
                    action="RESPONSE",
                    data=payload,
                )
                self._rx.put_nowait(SimpleNamespace(type=1, data=rsp.dump()))

        async def receive(self, timeout: float | None = None):
            return await self._rx.get()

        async def close(self) -> None:
            self.closed = True
            self._rx.put_nowait(SimpleNamespace(type=8, data=None))  # CLOSE

    ws = _MiniWs()
    bus = EventBus()
    seen: list[PropValue] = []
    bus.subscribe(PROP, seen.append)
    psk64 = base64.urlsafe_b64encode(b"K" * 32).decode("ascii").rstrip("=")
    tr = HomeConnectTransport(
        bus,
        HomeConnectConfig(host="192.0.2.50", psk=psk64, ha_id="ha1"),
        ws_connect=lambda _u, **_kw: asyncio.sleep(0, result=ws),
    )
    did = "homeconnect:ha1"
    await tr.start()
    try:
        await asyncio.sleep(0.05)
        conn_events = [pv.value for pv in seen if (pv.key.siid, pv.key.piid) == hc_conv.CONNECTIVITY]
        assert conn_events[-1] is True

        dev = tr._devices[did]
        tr._set_online(dev, False)
        conn_events2 = [pv.value for pv in seen if (pv.key.siid, pv.key.piid) == hc_conv.CONNECTIVITY]
        assert conn_events2[-1] is False
    finally:
        await tr.stop()


def test_aqara_catalog_and_zeroconf_model_inference() -> None:
    cat = build_catalog()
    g2h = cat.get("lumi.camera.gwagl02")
    assert g2h is not None
    assert g2h.family == "G2H"
    assert "Camera Hub G2H" in g2h.name

    g2h_pro = cat.get("lumi.camera.agl001")
    assert g2h_pro is not None
    assert g2h_pro.family == "G2H"
    assert "Camera Hub G2H Pro" in g2h_pro.name

    for g3_id in ("lumi.camera.gwpagl01", "lumi.camera.gwpgl1"):
        g3 = cat.get(g3_id)
        assert g3 is not None
        assert g3.family == "G3"

    row_pro = hub_from_zeroconf("_aqara._tcp.local.", "Camera-Hub-G2HPro-7045._aqara._tcp.local.", "10.0.0.10", 54321, {})
    assert row_pro is not None
    assert row_pro["model"] == "lumi.camera.agl001"
    assert "rooted" in row_pro["transports"]

    row_g2h = hub_from_zeroconf("_aqara._tcp.local.", "Camera-Hub-G2H-F30A._aqara._tcp.local.", "10.0.0.11", 54321, {})
    assert row_g2h is not None
    assert row_g2h["model"] == "lumi.camera.gwagl02"
    assert "rooted" in row_g2h["transports"]
