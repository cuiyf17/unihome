# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_esphome_mesh_integration' == '__init__' else _il.import_module('.test_esphome_mesh_integration', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

MAC1 = "A4:C1:38:11:22:33"
KEY16 = bytes(range(16))
NET = bytes.fromhex("7dd7364cd842ad18c17c2b820c84c3d6")
APP = bytes.fromhex("63964771734fbd76e3b40519d1d94a48")
DEVKEY = bytes.fromhex("00112233445566778899aabbccddeeff")
# ---- 1. ad.py / mibeacon.py / bthome.py / catalog.py ------------------------

def test_ad_sig_mesh_types_and_fields() -> None:
    assert ad.AD_MESH_MESSAGE == 0x2A
    assert ad.AD_MESH_BEACON == 0x2B
    assert ad.mac_from_int(0xA4C138112233) == MAC1

    pdu = mesh.build_unsegmented_access_pdu(
        net_key=NET, app_key=APP, iv_index=0, seq=1, src=0x10, dst=1, access=mesh.OP_ONOFF_STATUS + b"\x01"
    )
    beacon = mesh.build_secure_beacon(NET, 2)
    raw = (
        ad.build_service_data_ad(0xFE95, b"\x58\x50\x5b\x05\x01\x33\x22\x11\x38\xc1\xa4")
        + ad.build_ad_structure(ad.AD_MESH_MESSAGE, pdu)
        + ad.build_ad_structure(ad.AD_MESH_BEACON, beacon)
    )
    parsed = ad.parse_ad_structures(MAC1, -55, raw, source_node="proxy_a", rx_mono=12.5)
    assert parsed.mesh_messages == [pdu]
    assert parsed.mesh_beacons == [beacon]
    assert parsed.source_node == "proxy_a"
    assert parsed.rx_mono == 12.5
def test_mibeacon_v5_mesh_bits_capability_and_legacy_ctr() -> None:
    assert not hasattr(mibeacon, "FE95_UUID16")
    objs = struct.pack("<HBhH", 0x100D, 4, 245, 510)

    # Unprovisioned plain v5 mesh frame (state bits 2..3 == 0)
    raw_unprov = mibeacon.build_frame(
        version=5, product_id=0x055B, frame_cnt=1, mac=MAC1, objects=objs, mesh_info=0x0010
    )
    f_unprov = mibeacon.parse_frame(raw_unprov)
    assert f_unprov.mesh_state == 0
    assert f_unprov.mesh_unprovisioned is True

    # Provisioned v5 mesh frame (state bits 2..3 == 2)
    raw_prov = mibeacon.build_frame(
        version=5, product_id=0x055B, frame_cnt=2, mac=MAC1, objects=objs, bindkey=KEY16, mesh_info=0x0028
    )
    f_prov = mibeacon.parse_frame(raw_prov)
    assert f_prov.mesh_state == 2
    assert f_prov.mesh_unprovisioned is False

    # 2-byte capability 0x20 IO + bond_ability=3 (0x18) in v5
    raw_cap = mibeacon.build_frame(
        version=5, product_id=0x055B, frame_cnt=3, mac=MAC1, objects=objs, bindkey=KEY16, capability=0x38
    )
    f_cap = mibeacon.parse_frame(raw_cap)
    assert f_cap.capability == 0x38
    assert f_cap.mac_le == bytes.fromhex("33221138c1a4")
    plain, cnt = mibeacon.decrypt_payload(f_cap, KEY16)
    assert plain == objs and cnt == 3

    # v2/v3 single-pass CTR matches multi-block keystream
    long_objs = b"\x0d\x10\x04\x01\x00\x02\x00" * 5  # 35 bytes (>2 AES blocks)
    raw_v3 = mibeacon.build_frame(
        version=3, product_id=0x01AA, frame_cnt=4, mac=MAC1, objects=long_objs, bindkey=KEY16[:12], ext_cnt=9
    )
    p3, c3 = mibeacon.decrypt_payload(mibeacon.parse_frame(raw_v3), KEY16[:12])
    assert p3 == long_objs and c3 == (4 | (9 << 8))
def test_bthome_cleanup_and_decrypt_before_dedup() -> None:
    assert not hasattr(bthome, "BTHOME_UUID16S")
    from cryptography.hazmat.primitives.ciphers.aead import AESCCM

    bus = EventBus()
    prov = CachedKeyProvider([BleKeyInfo(mac=MAC1, bindkey=KEY16, did="bt_dev")])
    adapter = BleAdapter(bus, prov)

    plain = bytes([0x02]) + struct.pack("<h", 2310)
    cnt_b = struct.pack("<I", 42)
    mac_be = bytes.fromhex(MAC1.replace(":", ""))
    nonce = mac_be + struct.pack("<HB", bthome.BTHOME_V2_UUID16, 0x41) + cnt_b
    ct = AESCCM(KEY16, tag_length=4).encrypt(nonce, plain, None)
    # Official BTHome v2: dev_info=0x41 (v2 + enc); MAC comes from advertisement metadata
    payload = bytes([0x41]) + ct[:-4] + cnt_b + ct[-4:]

    assert adapter.ingest_bthome(bthome.BTHOME_V2_UUID16, payload, -55, mac=MAC1, source_node="p1") == 1
    # Forged payload with same counter must fail AEAD BEFORE duplicate check
    forged = bytearray(payload)
    forged[2] ^= 0xFF
    assert adapter.ingest_bthome(bthome.BTHOME_V2_UUID16, bytes(forged), -55, mac=MAC1, source_node="p2") == 0
    assert adapter.stats["decrypt_failed"] == 1
    assert adapter.stats["duplicate"] == 0

    # Valid duplicate from second proxy increments duplicate and updates ProxyObs
    assert adapter.ingest_bthome(bthome.BTHOME_V2_UUID16, payload, -48, mac=MAC1, source_node="p2") == 0
    assert adapter.stats["duplicate"] == 1
    obs = adapter.proxy_observations(MAC1)
    assert obs["p1"].dedup_wins == 1 and obs["p2"].dedup_wins == 0 and obs["p2"].last_rssi == -48
def test_catalog_indexed_bytes_decode() -> None:
    res = catalog.decode_for_model(1371, 0x100D, bytes.fromhex("e4001b02"))
    assert res is not None
    assert {r.key: r.value for r in res} == {"temperature": 22.8, "humidity": 53.9}
# ---- 2. mesh.py security, replay bitmap, SAR TX & correlator ----------------

def test_mesh_ivi_zero_reject_and_node_identity_match() -> None:
    # IVI=1 at iv_index=0 must be rejected
    pdu_iv1 = mesh.encrypt_network_pdu(
        net_key=NET, iv_index=1, ctl=False, ttl=5, seq=1, src=0x10, dst=1, transport_pdu=b"\x00abcd"
    )
    assert mesh.decrypt_network_pdu(pdu_iv1, NET, 0) is None
    assert mesh.decrypt_network_pdu(pdu_iv1, NET, 1) is not None

    # Node Identity 0x01 proxy adv matching
    ik = mesh.identity_key(NET)
    nid = mesh.k3(NET)
    adv_rand = b"\x01\x02\x03\x04\x05\x06\x07\x08"
    h = mesh.aes_ecb(ik, b"\x00" * 6 + adv_rand + struct.pack(">H", 0x0025))[8:16]
    svc_data = b"\x01" + h + adv_rand
    assert mesh.match_proxy_adv(svc_data, nid, identity_key=ik, known_addresses={0x0024, 0x0025}) is True
    assert mesh.match_proxy_adv_addr(svc_data, nid, identity_key=ik, known_addresses={0x0025}) == (True, 0x0025)
    assert mesh.match_proxy_adv(svc_data, nid, identity_key=ik, known_addresses={0x0024}) is False
def test_mesh_rpl_after_mic_and_64bit_sliding_window() -> None:
    dec = mesh.MeshDecoder(NET, APP, iv_index=0, own_address=0x0001)

    # Forged access payload (valid Network key + matching AID, corrupted access MIC) at seq=10 must NOT poison RPL
    valid10 = mesh.build_unsegmented_access_pdu(
        net_key=NET, app_key=APP, iv_index=0, seq=10, src=0x0020, dst=1, access=mesh.OP_ONOFF_STATUS + b"\x01"
    )
    net_dec10 = mesh.decrypt_network_pdu(valid10, NET, 0)
    assert net_dec10 is not None
    bad_tpdu = bytearray(net_dec10.transport_pdu)
    bad_tpdu[-1] ^= 0xFF
    forged = mesh.encrypt_network_pdu(
        net_key=NET, iv_index=0, ctl=False, ttl=5, seq=10, src=0x0020, dst=1, transport_pdu=bytes(bad_tpdu)
    )
    assert dec.ingest_network_pdu(forged) == []
    assert dec.stats["undecryptable"] == 1

    # Legitimate seq=10 arrives after forged seq=10 and succeeds
    ok10 = valid10
    assert len(dec.ingest_network_pdu(ok10)) == 1

    # Out-of-order multi-proxy delivery within 64-bit window (seq=8, then seq=9) succeeds
    ok8 = mesh.build_unsegmented_access_pdu(
        net_key=NET, app_key=APP, iv_index=0, seq=8, src=0x0020, dst=1, access=mesh.OP_ONOFF_STATUS + b"\x00"
    )
    ok9 = mesh.build_unsegmented_access_pdu(
        net_key=NET, app_key=APP, iv_index=0, seq=9, src=0x0020, dst=1, access=mesh.OP_ONOFF_STATUS + b"\x01"
    )
    assert len(dec.ingest_network_pdu(ok8)) == 1
    assert len(dec.ingest_network_pdu(ok9)) == 1
    # Replay of seq=8 is dropped
    assert dec.ingest_network_pdu(ok8) == []
    assert dec.stats["replayed"] == 1

    # Advance to seq=100; seq=20 (delta=80 >= 64) is rejected
    ok100 = mesh.build_unsegmented_access_pdu(
        net_key=NET, app_key=APP, iv_index=0, seq=100, src=0x0020, dst=1, access=mesh.OP_ONOFF_STATUS + b"\x01"
    )
    ok20 = mesh.build_unsegmented_access_pdu(
        net_key=NET, app_key=APP, iv_index=0, seq=20, src=0x0020, dst=1, access=mesh.OP_ONOFF_STATUS + b"\x00"
    )
    assert len(dec.ingest_network_pdu(ok100)) == 1
    assert dec.ingest_network_pdu(ok20) == []
def test_mesh_sar_timeouts_and_segmented_tx_roundtrip() -> None:
    # Proxy SAR 20s timeout
    asm = mesh.ProxyAssembler()
    assert asm.feed(bytes([0x40 | mesh.PROXY_MSG_NETWORK]) + b"\xaa\xbb") is None
    asm._started_at -= 25.0
    assert asm.feed(bytes([0xC0 | mesh.PROXY_MSG_NETWORK]) + b"\xcc") is None

    # Proxy SAR TX splitter (<= 20 bytes per write at MTU 23)
    long_pdu = bytes(range(35))
    chunks = mesh.sar_encode(mesh.PROXY_MSG_NETWORK, long_pdu, mtu=23)
    assert len(chunks) == 2 and all(len(c) <= 20 for c in chunks)
    asm2 = mesh.ProxyAssembler()
    assert asm2.feed(chunks[0]) is None
    assert asm2.feed(chunks[1]) == (mesh.PROXY_MSG_NETWORK, long_pdu)

    # Upper-transport segmented SAR TX (>11B MIoT payload) roundtrips through MeshDecoder
    long_miot = mesh.encode_miot_set(2, 5, b"hello-segmented-payload", ack=True, tid=7)
    assert len(long_miot) > 11
    pdus, used = mesh.build_access_pdus(
        net_key=NET, app_key=APP, iv_index=0, seq=50, src=0x7E88, dst=0x0020, access=long_miot
    )
    assert used == len(pdus) and len(pdus) >= 2
    rx = mesh.MeshDecoder(NET, APP, iv_index=0, own_address=0x0020)
    decoded: list[mesh.MeshMessage] = []
    for p in pdus:
        decoded.extend(rx.ingest_network_pdu(p))
    assert len(decoded) == 1
    assert decoded[0].src == 0x7E88 and decoded[0].dst == 0x0020
async def test_tx_correlator_matches_miot_and_onoff() -> None:
    corr = mesh.TxCorrelator()
    f1 = corr.register(0x0010, 2, 1)
    f2 = corr.register(0x0011, 3, 2)
    f3 = corr.register(0x0012, 2, 1)

    assert corr.resolve(mesh.MeshMessage(0x0010, 0x7E88, "miot_status", {"siid": 2, "piid": 1, "raw": b"\x01"}))
    assert corr.resolve(mesh.MeshMessage(0x0011, 0x7E88, "miot_action_ack", {"siid": 3, "aiid": 2, "raw": b""}))
    assert corr.resolve(mesh.MeshMessage(0x0012, 0x7E88, "onoff", {"on": True}))

    assert (await f1).data["raw"] == b"\x01"
    assert (await f2).kind == "miot_action_ack"
    assert (await f3).data["on"] is True
# ---- 3. adapter.py multi-proxy MiBeacon & HaBluetoothSource -----------------

def test_adapter_mibeacon_decrypt_before_dedup_wrap_and_proxy_obs() -> None:
    bus = EventBus()
    props: list[PropValue] = []
    bus.subscribe(busmod.PROP, props.append)
    prov = CachedKeyProvider([BleKeyInfo(mac=MAC1, bindkey=KEY16, did="mb_1")])
    adapter = BleAdapter(bus, prov)
    objs = struct.pack("<HBhH", 0x100D, 4, 250, 500)

    # First arrival at ext_cnt=0xFFFFFF (full_cnt = 0xFFFFFFFE) via proxy_a
    raw1 = mibeacon.build_frame(
        version=5, product_id=0x055B, frame_cnt=0xFE, mac=MAC1, objects=objs, bindkey=KEY16, ext_cnt=0xFFFFFF
    )
    assert adapter.ingest_mibeacon(raw1, -65, source_node="proxy_a") == 2

    # Forged frame at same counter must increment decrypt_failed, NOT duplicate
    bad = bytearray(raw1)
    bad[-2] ^= 0xFF
    assert adapter.ingest_mibeacon(bytes(bad), -40, source_node="proxy_b") == 0
    assert adapter.stats["decrypt_failed"] == 1 and adapter.stats["duplicate"] == 0

    # Duplicate from proxy_b updates ProxyObs without publishing duplicate values
    assert adapter.ingest_mibeacon(raw1, -50, source_node="proxy_b") == 0
    assert adapter.stats["duplicate"] == 1

    # 32-bit counter wrap forward to 0x00000002, then delayed 0xFFFFFFFF from slower proxy_c
    raw_wrap = mibeacon.build_frame(
        version=5, product_id=0x055B, frame_cnt=2, mac=MAC1, objects=objs, bindkey=KEY16, ext_cnt=0
    )
    raw_prev = mibeacon.build_frame(
        version=5, product_id=0x055B, frame_cnt=0xFF, mac=MAC1, objects=objs, bindkey=KEY16, ext_cnt=0xFFFFFF
    )
    assert adapter.ingest_mibeacon(raw_wrap, -62, source_node="proxy_a") == 2
    assert adapter.ingest_mibeacon(raw_prev, -58, source_node="proxy_c") == 2
    assert adapter.ingest_mibeacon(raw_prev, -58, source_node="proxy_b") == 0

    obs = adapter.proxy_observations(MAC1)
    assert obs["proxy_a"].dedup_wins == 2
    assert obs["proxy_b"].pkt_count == 2 and obs["proxy_b"].dedup_wins == 0
    assert obs["proxy_c"].dedup_wins == 1
    best_name, _ = adapter.best_proxy(MAC1)  # type: ignore[misc]
    assert best_name == "proxy_b"
def test_ha_bluetooth_source_forwards_mesh_and_source_node(monkeypatch) -> None:
    import sys
    from types import ModuleType

    bus = EventBus()
    props: list[PropValue] = []
    bus.subscribe(busmod.PROP, props.append)
    adapter = BleAdapter(bus)
    adapter.set_mesh(mesh.MeshDecoder(NET, APP, own_address=1), [MeshNode("m1", 0x10)])

    pdu = mesh.build_unsegmented_access_pdu(
        net_key=NET, app_key=APP, iv_index=0, seq=1, src=0x10, dst=1, access=mesh.OP_ONOFF_STATUS + b"\x01"
    )
    raw_ad = ad.build_ad_structure(ad.AD_MESH_MESSAGE, pdu)
    callbacks: list[Any] = []
    fake_bt = ModuleType("homeassistant.components.bluetooth")
    fake_bt.BluetoothScanningMode = SimpleNamespace(PASSIVE="passive")
    fake_bt.async_register_callback = lambda _h, cb, _m, _mode: callbacks.append(cb) or (lambda: None)
    fake_bt.async_discovered_service_info = lambda _h, connectable=False: []
    if "homeassistant" not in sys.modules:
        fake_ha = ModuleType("homeassistant")
        monkeypatch.setitem(sys.modules, "homeassistant", fake_ha)
    if "homeassistant.components" not in sys.modules:
        fake_comp = ModuleType("homeassistant.components")
        monkeypatch.setitem(sys.modules, "homeassistant.components", fake_comp)
    monkeypatch.setattr(sys.modules["homeassistant.components"], "bluetooth", fake_bt, raising=False)
    monkeypatch.setitem(sys.modules, "homeassistant.components.bluetooth", fake_bt)

    src = HaBluetoothSource(adapter, SimpleNamespace())
    assert src.start() is True
    callbacks[-1](
        SimpleNamespace(
            address="AA:BB:CC:DD:EE:01",
            rssi=-52,
            name="",
            source="esp_hallway",
            service_data={},
            raw=raw_ad,
        ),
        None,
    )
    assert len(props) == 1 and props[0].value is True
    assert adapter.proxy_observations("AA:BB:CC:DD:EE:01")["esp_hallway"].last_rssi == -52
    src.stop()
# ---- 4. Pure-Python Noise :6053 API client loopback test --------------------

async def test_esphome_api_noise_client_loopback_adv_and_tx() -> None:
    psk = os.urandom(32)
    psk_b64 = base64.b64encode(psk).decode("ascii")
    received_advs: list[ad.Advertisement] = []
    sent_mesh_pdus: list[bytes] = []

    def _frame(msg_type: int, payload: bytes, enc_cs: Any) -> bytes:
        hdr = struct.pack(">HH", msg_type, len(payload))
        ct = enc_cs.encrypt_with_ad(b"", hdr + payload)
        return bytes((0x01, (len(ct) >> 8) & 0xFF, len(ct) & 0xFF)) + ct

    async def _serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            hello = await reader.readexactly(3)
            assert hello == NOISE_CLIENT_HELLO
            fhdr = await reader.readexactly(3)
            fbody = await reader.readexactly((fhdr[1] << 8) | fhdr[2])
            assert fbody[0] == 0x00
            hs = NoiseNNpsk0Handshake(psk, initiator=False)
            hs.read_message_1(fbody[1:])
            msg2, srv_enc, srv_dec = hs.write_message_2(b"")
            srv_hello = b"\x01server\x00"
            writer.write(bytes((0x01, 0, len(srv_hello))) + srv_hello)
            hs_resp = b"\x00" + msg2
            writer.write(bytes((0x01, 0, len(hs_resp))) + hs_resp)
            await writer.drain()

            while True:
                rh = await reader.readexactly(3)
                ct = await reader.readexactly((rh[1] << 8) | rh[2])
                pt = srv_dec.decrypt_with_ad(b"", ct)
                mtype, mlen = struct.unpack_from(">HH", pt, 0)
                mpayload = pt[4:4 + mlen]

                if mtype == MSG_HELLO_REQ:
                    resp = pb_field_varint(1, 1) + pb_field_varint(2, 10) + pb_field_str(4, "proxy_noise")
                    writer.write(_frame(MSG_HELLO_RESP, resp, srv_enc))
                elif mtype == MSG_DEVICE_INFO_REQ:
                    resp = (
                        pb_field_str(2, "proxy_noise")
                        + pb_field_str(3, "AA:BB:CC:00:00:01")
                        + pb_field_str(4, "2026.9.0")
                        + pb_field_varint(15, 0x07)
                    )
                    writer.write(_frame(MSG_DEVICE_INFO_RESP, resp, srv_enc))
                elif mtype == MSG_LIST_ENTITIES_REQ:
                    svc = pb_field_str(1, "send_mesh_pdu") + pb_field_fixed32(2, 0x12345678)
                    writer.write(_frame(MSG_LIST_ENTITIES_SERVICE_RESP, svc, srv_enc))
                    writer.write(_frame(MSG_LIST_ENTITIES_DONE, b"", srv_enc))
                elif mtype == MSG_BLE_SUB_ADV_REQ:
                    writer.write(_frame(MSG_BLE_CONN_FREE_RESP, pb_field_varint(1, 2) + pb_field_varint(2, 3), srv_enc))
                    raw_adv = ad.build_service_data_ad(0x1828, b"\x00" + mesh.k3(NET))
                    item = pb_field_varint(1, 0xA4C138112233) + pb_field_varint(2, 100) + pb_field_bytes(4, raw_adv)
                    writer.write(_frame(MSG_BLE_RAW_ADV_RESP, pb_field_bytes(1, item), srv_enc))
                elif mtype == MSG_EXECUTE_SERVICE_REQ:
                    for fn, wt, val in pb_iter_views(mpayload):
                        if fn == 2 and wt == 2:
                            for sfn, swt, sval in pb_iter_views(val):  # type: ignore[arg-type]
                                if sfn == 4 and swt == 2:
                                    sent_mesh_pdus.append(bytes.fromhex(bytes(sval).decode("ascii")))  # type: ignore[arg-type]
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionResetError):
            pass
        finally:
            writer.close()

    srv = await asyncio.start_server(_serve, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    client = EspHomeProxyClient(
        "127.0.0.1",
        port,
        noise_psk=psk_b64,
        on_raw_adv=lambda _n, adv: received_advs.append(adv),
    )
    try:
        info = await client.connect(timeout=12.0)
        assert info.name == "proxy_noise" and client.supports_adv_tx
        await client.subscribe_bluetooth()
        for _ in range(30):
            if received_advs:
                break
            await asyncio.sleep(0.02)
        assert len(received_advs) == 1
        assert received_advs[0].source_node == "proxy_noise"
        assert received_advs[0].mesh_proxy == b"\x00" + mesh.k3(NET)
        assert client.connections_free == 2

        test_pdu = b"\x68" + b"\x01" * 13
        assert await client.send_adv_mesh_pdu(test_pdu) is True
        for _ in range(20):
            if sent_mesh_pdus:
                break
            await asyncio.sleep(0.02)
        assert sent_mesh_pdus == [test_pdu]
    finally:
        await client.close()
        srv.close()
        await srv.wait_closed()
async def test_esphome_api_plaintext_and_gatt_proxy_loopback() -> None:
    notifies: list[tuple[int, int, bytes]] = []
    gatt_writes: list[bytes] = []

    def _pt_frame(msg_type: int, payload: bytes) -> bytes:
        return b"\x00" + pb_encode_varint(len(payload)) + pb_encode_varint(msg_type) + payload

    async def _read_pt_varint(reader: asyncio.StreamReader) -> int:
        res = shift = 0
        while True:
            b = (await reader.readexactly(1))[0]
            res |= (b & 0x7F) << shift
            if not (b & 0x80):
                return res
            shift += 7

    async def _serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                pre = (await reader.readexactly(1))[0]
                assert pre == 0x00
                mlen = await _read_pt_varint(reader)
                mtype = await _read_pt_varint(reader)
                mpayload = await reader.readexactly(mlen) if mlen else b""
                if mtype == MSG_HELLO_REQ:
                    writer.write(_pt_frame(MSG_HELLO_RESP, pb_field_varint(1, 1) + pb_field_varint(2, 10)))
                elif mtype == MSG_DEVICE_INFO_REQ:
                    writer.write(_pt_frame(MSG_DEVICE_INFO_RESP, pb_field_str(2, "plain_proxy") + pb_field_varint(15, 0x07)))
                elif mtype == MSG_LIST_ENTITIES_REQ:
                    writer.write(_pt_frame(MSG_LIST_ENTITIES_DONE, b""))
                elif mtype == MSG_BLE_DEVICE_REQ:
                    addr = next(int(v) for fn, wt, v in pb_iter_views(mpayload) if fn == 1 and wt == 0)
                    writer.write(_pt_frame(
                        MSG_BLE_DEVICE_CONN_RESP,
                        pb_field_varint(1, addr) + pb_field_varint(2, 1) + pb_field_varint(3, 23),
                    ))
                elif mtype == MSG_BLE_GATT_SERVICES_REQ:
                    addr = next(int(v) for fn, wt, v in pb_iter_views(mpayload) if fn == 1 and wt == 0)
                    ch_in = pb_field_varint(2, 10) + pb_field_varint(5, 0x2ADD)
                    ch_out = pb_field_varint(2, 11) + pb_field_varint(5, 0x2ADE)
                    svc = pb_field_varint(2, 1) + pb_field_varint(4, 0x1828) + pb_field_bytes(3, ch_in) + pb_field_bytes(3, ch_out)
                    writer.write(_pt_frame(MSG_BLE_GATT_SERVICES_RESP, pb_field_varint(1, addr) + pb_field_bytes(2, svc)))
                    writer.write(_pt_frame(MSG_BLE_GATT_SERVICES_DONE, pb_field_varint(1, addr)))
                elif mtype == MSG_BLE_GATT_NOTIFY_REQ:
                    addr = next(int(v) for fn, wt, v in pb_iter_views(mpayload) if fn == 1 and wt == 0)
                    handle = next(int(v) for fn, wt, v in pb_iter_views(mpayload) if fn == 2 and wt == 0)
                    writer.write(_pt_frame(MSG_BLE_GATT_NOTIFY_RESP, pb_field_varint(1, addr) + pb_field_varint(2, handle)))
                elif mtype == MSG_BLE_GATT_WRITE_REQ:
                    addr = handle = 0
                    data = b""
                    for fn, wt, v in pb_iter_views(mpayload):
                        if fn == 1 and wt == 0:
                            addr = int(v)  # type: ignore[arg-type]
                        elif fn == 2 and wt == 0:
                            handle = int(v)  # type: ignore[arg-type]
                        elif fn == 4 and wt == 2:
                            data = bytes(v)  # type: ignore[arg-type]
                    gatt_writes.append(data)
                    writer.write(_pt_frame(
                        MSG_BLE_GATT_NOTIFY_DATA_RESP,
                        pb_field_varint(1, addr) + pb_field_varint(2, 11) + pb_field_bytes(3, b"\x00\xab"),
                    ))
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionResetError):
            pass
        finally:
            writer.close()

    srv = await asyncio.start_server(_serve, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    client = EspHomeProxyClient(
        "127.0.0.1",
        port,
        on_gatt_notify=lambda _n, addr, h, data: notifies.append((addr, h, data)),
    )
    try:
        info = await client.connect(timeout=5.0)
        assert info.name == "plain_proxy" and client.supports_active_ble
        mtu = await client.ble_connect(0x112233445566)
        assert mtu == 23
        svcs = await client.ble_get_services(0x112233445566)
        assert svcs[0].uuid == GATT_PROXY_SERVICE_UUID
        await client.ble_start_notify(0x112233445566, 11)
        await client.ble_write_gatt(0x112233445566, 10, b"\x02\xff")
        for _ in range(20):
            if notifies:
                break
            await asyncio.sleep(0.02)
        assert gatt_writes == [b"\x02\xff"]
        assert notifies == [(0x112233445566, 11, b"\x00\xab")]
    finally:
        await client.close()
        srv.close()
        await srv.wait_closed()
# ---- 5. state.py, pool.py, transport.py, manager.py integration -------------

def test_state_store_rpl_isolation_stride_and_persistence(tmp_path) -> None:
    st_path = tmp_path / "mesh_state.json"
    store = MeshStateStore(
        st_path,
        net_key=NET,
        app_key=APP,
        unicast_address=1,
        devices={"m1": MeshDeviceSpec(did="m1", pri_address=0x0010)},
    )
    addr = store.ensure_rpl_isolation()
    assert addr == CONTROLLER_RPL_DEFAULT
    assert store.apply_startup_stride() == 1 + STARTUP_SEQ_STRIDE
    store.record_learned_rule("m1", MeshRule(2, 1, "bool", 0, "8204"), learned_proto="sig")

    reloaded = MeshStateStore(st_path, net_key=NET, app_key=APP)
    assert reloaded.unicast_address == CONTROLLER_RPL_DEFAULT
    assert reloaded.seq == 1 + STARTUP_SEQ_STRIDE
    assert reloaded.devices["m1"].learned_rules[(2, 1)].notify == "8204"
    assert reloaded.devices["m1"].learned_proto == "sig"
