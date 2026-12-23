# ruff: noqa: E402, F401, F811, F821, F822
"""Unit tests for Midea native LAN-direct platform (V2/V3 security, 0xAC/0xCC, transport)."""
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
from datetime import UTC, datetime
from hashlib import sha256
import ipaddress

import pytest

from unihome.core.bus import DEVICES, PROP, EventBus
from unihome.core.entities import Platform as EntityPlatform, build_entities
from unihome.core.spec import SpecLoader, parse_spec
from unihome.core.types import PropKey, PropValue
from unihome.platforms.midea import (
    DID_PREFIX,
    MODEL_AC,
    MODEL_CC,
    SPEC_DOC_AC,
    SPEC_DOC_CC,
    URN_AC,
    URN_CC,
    CCControlId,
    DeviceType,
    MideaAuthError,
    MideaConfig,
    MideaLanClient,
    MideaPlatform,
    MideaProtocolError,
    MideaTransport,
    async_discover_midea,
    entry_platform_options,
    probe_midea_lan,
)
from unihome.platforms.midea.converter import (
    AUX_HEAT,
    ECO,
    FAN_LEVEL,
    INDOOR_TEMP,
    MODE,
    ON,
    OUTDOOR_TEMP,
    SLEEP,
    SWING_H,
    SWING_V,
    TARGET_TEMP,
    TURBO,
    MideaAcConverter,
    MideaCcConverter,
)
from unihome.platforms.midea.protocol import (
    CRC8_854_TABLE,
    ACFanSpeed,
    ACMode,
    ACSwingMode,
    CCMode,
    build_ac_query,
    build_ac_set,
    build_cc_fe_set,
    build_cc_legacy_set,
    build_cc_query,
    build_uart_frame,
    crc8_calculate,
    decode_ac_state,
    decode_cc_state,
    frame_checksum,
)
from unihome.platforms.midea.security import (
    DISCOVERY_MSG,
    ENC_KEY,
    SIGN_KEY,
    V3PacketType,
    decode_discovery_response,
    decode_v2_packet,
    decode_v3_packet,
    derive_local_key,
    encode_v2_packet,
    encode_v3_encrypted,
    encode_v3_handshake,
    encrypt_aes_cbc,
    encrypt_aes_ecb,
    pack_v2_timestamp,
    sign_v2,
    udpid,
)
from unihome.platforms.registry import PlatformRegistry
_load_split_part('_test_midea_lan_part_1', globals())
_load_split_part('_test_midea_lan_part_2', globals())


@pytest.mark.asyncio
async def test_midea_v3_cc_fe_transport_and_secret_redaction() -> None:
    token_hex = "ab" * 32
    key_hex = "cd" * 32
    server, port, _ac, cc_state, frames, server_writers = await _start_fake_midea_server(
        device_type=DeviceType.COMMERCIAL_AC,
        version=3,
        device_id=778899,
        token=bytes.fromhex(token_hex),
        key=bytes.fromhex(key_hex),
        cc_fe=True,
    )
    tr: MideaTransport | None = None
    client: MideaLanClient | None = None
    try:
        client = MideaLanClient(
            "127.0.0.1",
            port=port,
            device_id=778899,
            device_type=DeviceType.COMMERCIAL_AC,
            token=token_hex,
            key=key_hex,
        )
        st = await client.query_state()
        assert st.is_fe_format is True
        assert st.target_temperature == 25.0
        await client.close()
        client = None

        bus = EventBus()
        cfg = MideaConfig(
            host="127.0.0.1",
            port=port,
            device_id=778899,
            device_type=DeviceType.COMMERCIAL_AC,
            token=token_hex,
            key=key_hex,
        )
        tr = MideaTransport(bus, cfg, poll_interval=5.0, readback_delay=0.05)
        await tr.start()
        did = f"{DID_PREFIX}778899"

        pvs = await tr.get_props([PropKey(did, *TARGET_TEMP), PropKey(did, *INDOOR_TEMP)])
        assert [p.value for p in pvs] == [25.0, 24.0]

        await tr.set_props(
            [
                PropValue(PropKey(did, *TARGET_TEMP), 22.5),
                PropValue(PropKey(did, *MODE), CCMode.HEAT),
                PropValue(PropKey(did, *SWING_V), True),
                PropValue(PropKey(did, *SLEEP), True),
            ]
        )
        await asyncio.sleep(0.12)
        assert cc_state["target_temp"] == 22.5
        assert cc_state["mode"] == CCMode.HEAT
        assert cc_state["swing"] is True
        assert cc_state["sleep"] is True
        assert any(f[9] == 0x02 and b"\x00\x03\x01\x7d\xff" in f[10:-2] for f in frames)

        snap = tr.snapshot()
        assert snap["devices"][0]["has_token"] is True
        assert snap["devices"][0]["has_key"] is True
        assert snap["devices"][0]["is_fe"] is True
        assert token_hex not in str(snap)
        assert key_hex not in str(snap)
    finally:
        if tr is not None:
            await tr.stop()
        if client is not None:
            await client.close()
        for w in list(server_writers):
            w.close()
        server.close()
        await server.wait_closed()


def test_midea_platform_registry_entities_and_options() -> None:
    plat = MideaPlatform()
    assert plat.name == "midea"
    assert plat.title == "Midea"

    reg = PlatformRegistry()
    reg.register(plat)
    assert "midea" in reg
    assert reg.for_model(MODEL_AC)[1].converter == "midea_ac"
    assert reg.for_model(MODEL_CC)[1].converter == "midea_cc"
    assert isinstance(reg.converter_for(MODEL_AC), MideaAcConverter)
    assert isinstance(reg.converter_for(MODEL_CC), MideaCcConverter)

    # Verify SPEC_DOC_AC and SPEC_DOC_CC build valid HA climate entities
    ents_ac = build_entities(parse_spec(SPEC_DOC_AC), MODEL_AC, hide_non_standard=False)
    clim_ac = next(e for e in ents_ac if e.platform is EntityPlatform.CLIMATE)
    assert clim_ac.props["target_temperature"].siid == 2
    assert clim_ac.props["target_temperature"].piid == 3
    assert clim_ac.options["temp_range"] == (13.0, 43.0, 0.5)
    assert "swing" in clim_ac.props and "swing_horizontal" in clim_ac.props

    ents_cc = build_entities(parse_spec(SPEC_DOC_CC), MODEL_CC, hide_non_standard=False)
    clim_cc = next(e for e in ents_cc if e.platform is EntityPlatform.CLIMATE)
    assert clim_cc.options["temp_range"] == (16.0, 32.0, 0.5)
    assert URN_AC != URN_CC

    # entry_platform_options
    assert entry_platform_options({}) is None
    assert entry_platform_options({"midea": {"host": "192.0.2.10", "enabled": False}}) is None
    assert entry_platform_options({"midea": {"devices": [{"host": ""}]}}) is None
    parsed = entry_platform_options(
        {
            "midea": {
                "devices": [
                    {"host": "192.0.2.10", "device_id": 111, "device_type": 0xAC},
                    {"host": "192.0.2.11", "device_id": 222, "device_type": "0xCC"},
                ]
            }
        }
    )
    assert parsed == {
        "enabled": True,
        "transports": {
            "lan": [
                {"host": "192.0.2.10", "port": 6444, "device_id": 111, "device_type": 0xAC},
                {"host": "192.0.2.11", "port": 6444, "device_id": 222, "device_type": "0xCC"},
            ]
        },
    }

    # Ensure unused imports in test assertions stay exercised
    assert ON == (2, 1) and MODE == (2, 2) and TURBO == (2, 5)
    assert AUX_HEAT == (2, 7) and SWING_H == (3, 3)
