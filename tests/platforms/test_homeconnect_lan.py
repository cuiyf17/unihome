# ruff: noqa: E402, F401, F811, F821, F822
"""Tests for native Bosch / Siemens Home Connect LAN protocol, OAuth PKCE, converter & transport."""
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
import io
import json
import ssl
import zipfile
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import aiohttp
import pytest

from unihome.core.bus import EventBus, PROP
from unihome.core.types import ActionCall, PropKey, PropValue
from unihome.platforms.homeconnect import converter as hc_conv
from unihome.platforms.homeconnect.client import HomeConnectConfig, HomeConnectLanClient
from unihome.platforms.homeconnect.cloud import decode_jwt_sub, extract_oauth_code, start_oauth_pkce
from unihome.platforms.homeconnect.protocol import (
    DECRYPT_DIRECTION,
    ENCRYPT_DIRECTION,
    HCAesCipher,
    HCMessage,
    HomeConnectAuthError,
    build_psk_ssl_context,
    decode_b64_key,
    parse_hc_message,
    parse_profile_upload,
)
from unihome.platforms.homeconnect.transport import HomeConnectTransport
_load_split_part('_test_homeconnect_lan_part_1', globals())
_load_split_part('_test_homeconnect_lan_part_2', globals())


def test_parse_mdns_homeconnect_packet_valid_compression_and_malformed() -> None:
    import socket
    import struct
    from unihome.platforms.homeconnect.protocol import (
        SERVICE_TYPE,
        parse_mdns_homeconnect_packet,
    )

    def _dns_label(name: str) -> bytes:
        out = bytearray()
        for part in name.rstrip(".").split("."):
            b = part.encode("ascii")
            out.append(len(b))
            out.extend(b)
        out.append(0)
        return bytes(out)

    def _txt_rdata(items: list[str]) -> bytes:
        out = bytearray()
        for it in items:
            b = it.encode("utf-8")
            out.append(len(b))
            out.extend(b)
        return bytes(out)

    svc = SERVICE_TYPE.rstrip(".")
    inst = f"Bosch-Dishwasher-010203040506.{svc}"
    host = "bosch-010203040506.local"

    # Build packet with compression pointer in PTR target and SRV/TXT/A records.
    pkt = bytearray(struct.pack("!HHHHHH", 0, 0x8400, 1, 4, 0, 0))
    # Question: _homeconnect._tcp.local. PTR IN
    qname_off = len(pkt)
    pkt.extend(_dns_label(svc))
    pkt.extend(struct.pack("!HH", 12, 1))
    # PTR: _homeconnect._tcp.local. (ptr to qname_off) -> inst
    pkt.extend(struct.pack("!H", 0xC000 | qname_off))
    inst_bytes = _dns_label(inst)
    pkt.extend(struct.pack("!HHIH", 12, 1, 120, len(inst_bytes)))
    inst_off = len(pkt)
    pkt.extend(inst_bytes)
    # SRV: inst (ptr to inst_off) -> port 443, host
    srv_rdata = struct.pack("!HHH", 0, 0, 443) + _dns_label(host)
    pkt.extend(struct.pack("!H", 0xC000 | inst_off))
    pkt.extend(struct.pack("!HHIH", 33, 1, 120, len(srv_rdata)))
    host_off = len(pkt) + 6
    pkt.extend(srv_rdata)
    # TXT: inst (ptr to inst_off)
    txt_rdata = _txt_rdata(["id=010203040506", "mac=AA-BB-CC-DD-EE-FF", "brand=BOSCH", "type=Dishwasher", "vib=SMS6", "tls=1", "vers=1.0"])
    pkt.extend(struct.pack("!H", 0xC000 | inst_off))
    pkt.extend(struct.pack("!HHIH", 16, 1, 120, len(txt_rdata)))
    pkt.extend(txt_rdata)
    # A: host (ptr to host_off) -> 192.168.1.44
    pkt.extend(struct.pack("!H", 0xC000 | host_off))
    pkt.extend(struct.pack("!HHIH", 1, 1, 120, 4))
    pkt.extend(socket.inet_aton("192.168.1.44"))

    devs = parse_mdns_homeconnect_packet(bytes(pkt))
    assert len(devs) == 1
    d = devs[0]
    assert d.host == "192.168.1.44"
    assert d.port == 443
    assert d.tls is True
    assert d.ha_id == "010203040506"
    assert d.mac == "aa:bb:cc:dd:ee:ff"
    assert d.brand == "Bosch"
    assert d.appliance_type == "Dishwasher"
    assert d.vib == "SMS6"

    # Without A record -> falls back to sender_ip; port 80 / tls=0 -> tls=False.
    pkt_no_a = bytearray(struct.pack("!HHHHHH", 0, 0x8400, 0, 2, 0, 0))
    pkt_no_a.extend(_dns_label(inst))
    srv_aes = struct.pack("!HHH", 0, 0, 80) + _dns_label(host)
    pkt_no_a.extend(struct.pack("!HHIH", 33, 1, 120, len(srv_aes)))
    pkt_no_a.extend(srv_aes)
    txt_aes = _txt_rdata(["id=HC_AES_1", "tls=0"])
    pkt_no_a.extend(_dns_label(inst))
    pkt_no_a.extend(struct.pack("!HHIH", 16, 1, 120, len(txt_aes)))
    pkt_no_a.extend(txt_aes)
    aes_devs = parse_mdns_homeconnect_packet(bytes(pkt_no_a), sender_ip="10.0.0.77")
    assert len(aes_devs) == 1 and aes_devs[0].host == "10.0.0.77" and aes_devs[0].tls is False

    # Short / query / truncated packets safely return []
    assert parse_mdns_homeconnect_packet(b"\x00\x01") == []
    assert parse_mdns_homeconnect_packet(struct.pack("!HHHHHH", 0, 0x0000, 0, 0, 0, 0)) == []
    assert parse_mdns_homeconnect_packet(bytes(pkt)[:20]) == []


async def test_homeconnect_cloud_pkce_profiles_and_error_paths() -> None:
    from aiohttp import web
    from unihome.platforms.homeconnect.cloud import async_fetch_cloud_profiles
    from unihome.platforms.homeconnect.protocol import HomeConnectProtocolError

    def _make_jwt(sub: str) -> str:
        hdr = base64.urlsafe_b64encode(b'{"alg":"none"}').decode("ascii").rstrip("=")
        pay = base64.urlsafe_b64encode(json.dumps({"sub": sub}).encode("utf-8")).decode("ascii").rstrip("=")
        return f"{hdr}.{pay}.sig"

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr(
            "HA1_FeatureMapping.xml",
            "<featureMapping><feature refUID='200'>BSH.Common.Status.OperationState</feature></featureMapping>",
        )
        zf.writestr(
            "HA1_DeviceDescription.xml",
            "<deviceDescription><status uid='200' access='read'/></deviceDescription>",
        )
    iddf_zip = zip_buf.getvalue()

    mode = {"case": "ok"}

    async def handle_token(request: web.Request) -> web.Response:
        if mode["case"] == "oauth_401":
            return web.Response(status=401, text="denied")
        if mode["case"] == "token_non_json":
            return web.Response(status=200, text="not-json", content_type="text/html")
        return web.json_response({"access_token": _make_jwt("hc_user_1")})

    async def handle_paired(request: web.Request) -> web.Response:
        if mode["case"] == "region_401":
            return web.Response(status=401, text="wrong region")
        return web.json_response({
            "appliances": [
                {"haId": "DEMO1", "isDemo": True},
                {"haId": "HA1", "mac": "112233445566", "brand": "Bosch", "haType": "Dishwasher", "vib": "SMS8"},
            ]
        })

    async def handle_enc(request: web.Request) -> web.Response:
        return web.json_response({"tls": {"key": base64.urlsafe_b64encode(b"k" * 32).decode("ascii").rstrip("=")}})

    async def handle_iddf(request: web.Request) -> web.Response:
        if mode["case"] == "bad_zip":
            return web.Response(status=200, body=b"not a zip")
        return web.Response(status=200, body=iddf_zip)

    app = web.Application()
    app.router.add_post("/security/oauth/token", handle_token)
    app.router.add_get("/api/account/v2/accounts/{hc_id}/paired-appliances", handle_paired)
    app.router.add_get("/api/appliance/v2/appliances/{ha_id}/encryption-information", handle_enc)
    app.router.add_get("/api/iddf/v1/iddf/{ha_id}", handle_iddf)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    from unihome.platforms.homeconnect import cloud as hc_cloud
    orig_regions = dict(hc_cloud.REGIONS)
    hc_cloud.REGIONS["CN"] = (f"http://127.0.0.1:{port}", f"http://127.0.0.1:{port}")
    try:
        async with aiohttp.ClientSession() as sess:
            recs = await async_fetch_cloud_profiles("hcauth://auth/prod?code=abc123", "ver1", "CN", session=sess)
            assert len(recs) == 1
            assert recs[0]["ha_id"] == "HA1"
            assert recs[0]["tls"] is True
            assert "512" in recs[0]["features"] or 512 in recs[0]["features"]

            mode["case"] = "bad_zip"
            recs_no_xml = await async_fetch_cloud_profiles("abc123", "ver1", "CN", session=sess)
            assert len(recs_no_xml) == 1 and "features" not in recs_no_xml[0]

            mode["case"] = "oauth_401"
            with pytest.raises(HomeConnectAuthError, match="401"):
                await async_fetch_cloud_profiles("abc123", "ver1", "CN", session=sess)

            mode["case"] = "token_non_json"
            with pytest.raises(HomeConnectProtocolError, match="invalid JSON"):
                await async_fetch_cloud_profiles("abc123", "ver1", "CN", session=sess)

            mode["case"] = "region_401"
            with pytest.raises(HomeConnectAuthError, match="Wrong Home Connect region"):
                await async_fetch_cloud_profiles("abc123", "ver1", "CN", session=sess)
    finally:
        hc_cloud.REGIONS.clear()
        hc_cloud.REGIONS.update(orig_regions)
        await runner.cleanup()

