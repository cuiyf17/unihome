# ruff: noqa: E402, F401, F811, F821, F822
"""Integration tests for Part I.2 SmartCoreIoHub transports (MQTT, ZhongHong UDP/TCP, HomeConnect WS)."""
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
import base64
import contextlib
import hashlib
import json
import logging
import os
import socket
import ssl
import struct
import sys
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import aiohttp
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from unihome.core.bus import EventBus
from unihome.core.native import get_native_core
from unihome.core.types import DeviceInfo, PropKey, PropValue
from unihome.net import io_hub as io_hub_mod
from unihome.net import mqtt as mqtt_mod
from unihome.net.mqtt import (
    CONNACK,
    CONNECT,
    DISCONNECT,
    PINGREQ,
    PINGRESP,
    PUBACK,
    PUBCOMP,
    PUBREC,
    PUBREL,
    SUBACK,
    SUBSCRIBE,
    MqttError,
    MqttSession,
    build_ack,
    build_publish,
    packet,
    read_packet,
)
from unihome.platforms.homeconnect import client as hc_client_mod
from unihome.platforms.homeconnect.client import HomeConnectConfig, HomeConnectLanClient
from unihome.platforms.homeconnect.protocol import HomeConnectAuthError
from unihome.platforms.zhonghong import protocol as zh_proto
from unihome.platforms.zhonghong.client import (
    ZhongHongClient,
    ZhongHongConfig,
    ZhongHongUdpClient,
)
from unihome.transports.central_mips import mqtt as mips_mqtt_mod
from unihome.transports.central_mips import protocol as mips_proto
from unihome.transports.central_mips.transport import CentralMipsConfig, CentralMipsTransport
from unihome.transports.cloud.mqtt_transport import CloudMqttTransport
from unihome.transports.cloud.oauth import CloudEndpoints, OAuthClient
_load_split_part('_test_io_hub_transports_part_1', globals())
_load_split_part('_test_io_hub_transports_part_2', globals())
_load_split_part('_test_io_hub_transports_part_3', globals())


@pytest.mark.asyncio
async def test_r5_02_pinned_mtls_tls13_cert_refusal_reports_auth_true() -> None:
    srv_cert, srv_key, srv_pin = _make_self_signed_pem("hub.local")
    cli_cert, cli_key, _ = _make_self_signed_pem("untrusted-client.local")
    srv_ctx = _ctx_from_pem(srv_cert, srv_key, is_server=True, verify_client=True)
    srv_ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    cli_ctx = _ctx_from_pem(cli_cert, cli_key, is_server=False)

    async def refuse_after_tls(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(reader.read(64), timeout=0.5)
        writer.close()

    srv = await asyncio.start_server(refuse_after_tls, "127.0.0.1", 0, ssl=srv_ctx)
    port = srv.sockets[0].getsockname()[1]
    try:
        client = mips_mqtt_mod.MqttClient("r5-02-refused")
        with pytest.raises(mips_mqtt_mod.MqttError) as exc_info:
            await client.connect(
                "127.0.0.1",
                port,
                ssl_ctx=cli_ctx,
                expected_peer_sha256={srv_pin},
                native_tls="pinned_mtls",
                native_cert_pem=cli_cert,
                native_key_pem=cli_key,
            )
        assert exc_info.value.auth is True
        assert client._s.peer_cert_der is not None

        # Also verify _native_close_exc maps eof/reset consistently with _on_native_closed
        assert isinstance(mqtt_mod._native_close_exc("eof"), asyncio.IncompleteReadError)
        assert isinstance(mqtt_mod._native_close_exc("Connection reset by peer"), ConnectionResetError)
    finally:
        srv.close()
        if hasattr(srv, "close_clients"):
            srv.close_clients()
        await asyncio.wait_for(srv.wait_closed(), timeout=5.0)


@pytest.mark.asyncio
async def test_r5_09_and_r5_10_11_ws_pong_none_and_runtime_error_mapping() -> None:
    from unihome.platforms.homeconnect.client import _NativeWsAdapter
    from unihome.platforms.zhonghong.client import _NativeTcpReader, _NativeTcpWriter

    hub = io_hub_mod.get_io_hub()
    assert hub is not None
    try:
        pongs: list[float] = []
        hub._wss[42] = io_hub_mod._WsEntry(
            conn_fut=None,
            on_msg=lambda _b, _d: None,
            on_pong=pongs.append,
            on_closed=lambda _r: None,
            connected=True,
        )
        hub._dispatch_event(("ws_pong", 42, None))
        assert pongs == [0.0]
        hub._wss.pop(42, None)

        reader = _NativeTcpReader()
        writer = _NativeTcpWriter(reader)
        writer.attach(hub, 999999)
        with pytest.raises(ConnectionResetError):
            writer.write(b"\x01\x02")

        ws = _NativeWsAdapter()
        ws.attach(hub, 999999)
        with pytest.raises(ConnectionResetError):
            await ws.send_str("hi")
        with pytest.raises(ConnectionResetError):
            await ws.send_bytes(b"hi")
        with pytest.raises(ConnectionResetError):
            await ws.ping(b"p")
        with pytest.raises(ConnectionResetError):
            await ws.pong(b"p")
    finally:
        await io_hub_mod.async_close_io_hub()

