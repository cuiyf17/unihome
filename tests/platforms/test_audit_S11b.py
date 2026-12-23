# ruff: noqa: E402, F401, F811, F821, F822
"""Regression tests for audit slice S11b (R1 and R2 findings across LAN IoT platforms)."""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from unihome.core.bus import PROP, EventBus
from unihome.core.types import DeviceInfo, PropKey, PropValue
from unihome.platforms import _lan_common
from unihome.platforms._lan_common import BaseLanPlatformTransport, opt_int
from unihome.platforms.aqara.lan import AqaraLanConfig, AqaraLanTransport, UdpLanSocket
from unihome.platforms.broadlink.client import BroadlinkConfig, BroadlinkLanClient
from unihome.platforms.broadlink.protocol import (
    BROADLINK_PORT,
    PACKET_CMD,
    BroadlinkProtocolError,
    pack_packet,
    parse_plug_energy_response,
    parse_plug_power_response,
)
from unihome.platforms.esphome.config_manager import save_yaml_config
from unihome.platforms.esphome.manager import EspHomeManager, EspHomeNodeSpec, _raw_state_scalar
from unihome.platforms.esphome.native_client import CoverState
from unihome.platforms.hue.client import HueBridgeClient, HueConfig
from unihome.platforms.hue.converter import HueConverter
from unihome.platforms.hue.protocol import HueProtocolError
from unihome.platforms.hue.transport import HueTransport
from unihome.platforms.matter_bridge.client import _normalize_bridge_record
from unihome.platforms.matter_bridge.mapper import (
    BridgeFilter,
    EntitySnapshot,
    build_filter_preview,
    export_google_assistant_yaml,
    map_entities_to_endpoints,
)
from unihome.platforms.shelly.converter import LIGHT_ON, MODEL_LIGHT, PLUG_ON, ShellyConverter
from unihome.platforms.shelly.protocol import ShellyProtocolError, parse_shelly_info
from unihome.platforms.tuya import client as tuya_client_mod
from unihome.platforms.tuya import protocol as tuya_proto
from unihome.platforms.tuya.converter import TuyaSwitchConverter
from unihome.platforms.tuya.crypto import TuyaCryptoError, pkcs7_pad, pkcs7_unpad
from unihome.platforms.wiz.client import WizConfig, WizLanClient
from unihome.platforms.wiz.converter import WizConverter
from unihome.platforms.yeelight.client import YeelightConfig, YeelightLanClient
from unihome.platforms.yeelight.converter import YeelightConverter
from unihome.platforms.yeelight.transport import YeelightTransport
_load_split_part('_test_audit_S11b_part_1', globals())
_load_split_part('_test_audit_S11b_part_2', globals())


@pytest.mark.asyncio
async def test_tuya_heartbeat_failure_clears_state_and_read_loop_resyncs_bad_v33(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unihome.platforms.tuya.client import TuyaDeviceConfig, TuyaLanClient

    # R1[166]: _heartbeat_loop clears connected/_writer and cancels _read_task on failure
    class _ClosingWriter:
        def __init__(self, closing: bool = False) -> None:
            self.closed = closing

        def is_closing(self) -> bool:
            return self.closed

        def write(self, _data: bytes) -> None:
            pass

        async def drain(self) -> None:
            pass

        def close(self) -> None:
            self.closed = True

        async def wait_closed(self) -> None:
            pass

    cli = TuyaLanClient(
        TuyaDeviceConfig(host="127.0.0.1", device_id="d1", local_key="0123456789abcdef", heartbeat_interval=0.2)
    )
    w = _ClosingWriter(closing=True)
    cli._writer = w  # type: ignore[assignment]
    with pytest.raises(ConnectionError):
        await cli._send_and_wait(tuya_proto.HEART_BEAT, b"", expect_cmds=frozenset())

    w2 = _ClosingWriter(closing=False)
    cli._writer = w2  # type: ignore[assignment]
    cli._stopped = False
    cli.connected = True
    cli._last_rx_at = 0.0
    read_cancelled = False

    async def _hang_read() -> None:
        nonlocal read_cancelled
        try:
            await asyncio.sleep(10.0)
        except asyncio.CancelledError:
            read_cancelled = True
            raise

    cli._read_task = asyncio.create_task(_hang_read())
    await asyncio.sleep(0)

    async def _fail_hb(_self: TuyaLanClient) -> None:
        raise TimeoutError("hb timeout")

    monkeypatch.setattr(TuyaLanClient, "heartbeat", _fail_hb)
    await cli._heartbeat_loop()
    await asyncio.gather(cli._read_task, return_exceptions=True)
    assert cli.connected is False
    assert cli._writer is None
    assert read_cancelled is True

    # R1[229]: _read_loop resyncs past bad v3.3 ciphertext frame and decodes following valid frame
    v33_bad = bytes.fromhex("000055aa000000010000000400000009004d4074c40000aa55")
    valid_wire = tuya_proto.encode_command_frame(
        "3.3",
        2,
        tuya_proto.STATUS,
        {"dps": {"1": True}},
        local_key=b"0123456789abcdef",
        retcode=0,
    )
    got_dps: list[dict[str, Any]] = []
    cli2 = TuyaLanClient(
        TuyaDeviceConfig(host="127.0.0.1", device_id="d2", local_key="0123456789abcdef", version="3.3"),
        on_dps=lambda dps, _push: got_dps.append(dps),
    )

    chunks = [v33_bad + valid_wire, b""]

    class _ChunkReader:
        async def read(self, _n: int) -> bytes:
            return chunks.pop(0) if chunks else b""

    await cli2._read_loop(_ChunkReader())  # type: ignore[arg-type]
    assert got_dps == [{"1": True}]


def test_esphome_native_client_drops_malformed_execute_service_resp(caplog: pytest.LogCaptureFixture) -> None:
    from unihome.platforms.esphome.native_client import MSG_EXECUTE_SERVICE_RESP, EspHomeNativeClient

    client = EspHomeNativeClient("127.0.0.1", name="esphome-test")
    # Truncated varint / malformed wire payload in MSG_EXECUTE_SERVICE_RESP
    malformed = b"\x80"
    with caplog.at_level("WARNING"):
        client._dispatch_packet(MSG_EXECUTE_SERVICE_RESP, malformed)
    assert "dropping malformed EXECUTE_SERVICE_RESP" in caplog.text

