# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_esphome_mesh_integration' == '__init__' else _il.import_module('.test_esphome_mesh_integration', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def test_pool_backoff_roaming_coexistence_and_manager_socket_sharing() -> None:
    bus = EventBus()
    adapter = BleAdapter(bus)
    state = MeshStateStore(net_key=NET, app_key=APP)
    ext_active = False

    class _MockManagerClient:
        def __init__(self, nid: str, *, flags: int = 0x07, free: int = 1, adv_tx: bool = True) -> None:
            self.nid = nid
            self.flags = flags
            self.connections_free = free
            self.connections_limit = 3
            self.adv_cb: Any = None
            self.writes: list[tuple[int, int, bytes]] = []
            self.adv_tx_pdus: list[bytes] = []
            self.ble_connects = 0
            self.ble_disconnects = 0
            self.services = {"send_mesh_pdu": SimpleNamespace(name="send_mesh_pdu", key=1)} if adv_tx else {}

        async def connect(self, login: bool = True) -> None:
            pass

        async def disconnect(self) -> None:
            pass

        async def device_info(self):
            return SimpleNamespace(
                name=self.nid, friendly_name=self.nid, mac_address="AA:BB:CC:00:00:01",
                esphome_version="2026.9.0", bluetooth_proxy_feature_flags=self.flags,
            )

        async def list_entities_services(self):
            class SwitchInfo:
                def __init__(self, key: int, name: str, object_id: str, entity_category: int = 0) -> None:
                    self.key = key
                    self.name = name
                    self.object_id = object_id
                    self.entity_category = entity_category

            sw1 = SwitchInfo(1, "Relay 1", "relay_1")
            sw_rst = SwitchInfo(2, "Restart Device", "restart_device", entity_category=2)
            return [sw1, sw_rst], list(self.services.values())

        def subscribe_states(self, _cb):
            return lambda: None

        def subscribe_bluetooth_le_raw_advertisements(self, cb):
            self.adv_cb = cb
            return lambda: None

        def subscribe_bluetooth_connections_free(self, cb):
            cb(self.connections_free, self.connections_limit)
            return lambda: None

        def switch_command(self, key: int, state_val: bool) -> None:
            pass

        async def ble_connect(self, addr: int, **_kw: Any) -> int:
            self.ble_connects += 1
            return 23

        async def ble_disconnect(self, addr: int) -> None:
            self.ble_disconnects += 1

        async def ble_get_services(self, addr: int, **_kw: Any):
            return [
                SimpleNamespace(
                    uuid=GATT_PROXY_SERVICE_UUID,
                    characteristics=[
                        SimpleNamespace(uuid=GATT_PROXY_DATA_IN_UUID, handle=10, cccd_handle=0),
                        SimpleNamespace(uuid=GATT_PROXY_DATA_OUT_UUID, handle=11, cccd_handle=12),
                    ],
                )
            ]

        async def ble_start_notify(self, addr: int, handle: int, **_kw: Any) -> None:
            pass

        async def ble_write_descriptor(self, addr: int, handle: int, data: bytes, **_kw: Any) -> None:
            pass

        async def ble_write_gatt(self, addr: int, handle: int, data: bytes, **_kw: Any) -> None:
            self.writes.append((addr, handle, data))

        async def send_adv_mesh_pdu(self, net_pdu: bytes) -> bool:
            self.adv_tx_pdus.append(net_pdu)
            return True

    clients: dict[str, _MockManagerClient] = {}
    mgr = EspHomeManager(
        client_factory=lambda s: clients.setdefault(s.node_id, _MockManagerClient(s.node_id))
    )
    mgr.set_specs([
        EspHomeNodeSpec("p_a", "p_a", "Proxy A", "10.0.0.10"),
        EspHomeNodeSpec("p_b", "p_b", "Proxy B", "10.0.0.11"),
    ])
    await mgr.connect("p_a")
    await mgr.connect("p_b")

    # Switch discovery + diagnostic/restart guard + service discovery
    assert mgr.list_services("p_a")
    assert mgr.node_health("p_a")["supports_mesh_service"] is True
    assert mgr.node_health("p_a")["ble_slots_free"] == 1
    snap_a = await mgr.set_switch("p_a", "Relay 1", True)
    assert any(s["name"] == "Relay 1" and s["state"] is True for s in snap_a["switches"])
    with pytest.raises(PermissionError):
        await mgr.set_switch("p_a", "Restart Device", True)
    assert await mgr.execute_service("p_a", "send_mesh_pdu", {"pdu_hex": "00" * 14}) is True
    assert len(clients["p_a"].adv_tx_pdus) == 1

    # Socket sharing: pool attaches to mgr without opening new TCP sockets
    dec = mesh.MeshDecoder(NET, APP, own_address=state.unicast_address)
    pool = EspHomeProxyPool(
        adapter,
        state,
        decoder=dec,
        external_gatt_active=lambda: ext_active,
        roam_delta_db=6,
        roam_cooldown_s=30.0,
    )
    detach = pool.attach_esphome_manager(mgr)
    assert set(pool._shared_nodes) == {"p_a", "p_b"}

    # Emit 0x1828 proxy ads through mgr's BLE callback -> pool ingests with source_node
    nid = mesh.k3(NET)
    proxy_ad = ad.build_service_data_ad(0x1828, b"\x00" + nid)
    clients["p_a"].adv_cb(SimpleNamespace(advertisements=[
        SimpleNamespace(address=0x112233445501, rssi=-70, address_type=0, data=proxy_ad)
    ]))
    clients["p_b"].adv_cb(SimpleNamespace(advertisements=[
        SimpleNamespace(address=0x112233445502, rssi=-60, address_type=0, data=proxy_ad)
    ]))
    assert mgr.node_health("p_a")["adv_rx_per_s"] > 0

    best = pool.select_best_candidate()
    assert best is not None and best.proxy_key == "p_b" and best.rssi == -60

    # HA Bleak coexistence guard blocks GATT connect when external_gatt_active is True
    ext_active = True
    assert await pool.connect_gatt_candidate(best) is False
    ext_active = False
    assert await pool.connect_gatt_candidate(best) is True
    assert pool.active_session is not None and pool.active_session.proxy_key == "p_b"
    assert clients["p_b"].writes  # Proxy config blacklist filter written

    # Roam hysteresis: +5 dB or <30s does not roam; >=+6 dB after 30s does roam
    cand_strong = ProxyCandidate("p_a", "11:22:33:44:55:01", 0, -55, time.monotonic())
    assert pool.should_roam(cand_strong) is False
    pool.active_session.connected_at -= 35.0
    assert pool.should_roam(cand_strong) is False  # only +5 dB (-55 vs -60)
    cand_strong.rssi = -54
    assert pool.should_roam(cand_strong) is True

    # Per-(proxy, mac) jittered exponential backoff in [5s, 120s]
    d1 = pool._record_cand_failure("p_a", "11:22:33:44:55:01")
    d2 = pool._record_cand_failure("p_a", "11:22:33:44:55:01")
    assert CAND_BACKOFF_MIN_S <= d1 <= CAND_BACKOFF_MAX_S
    assert d2 > d1 and d2 <= CAND_BACKOFF_MAX_S

    # 0x2A ADV-TX cascade when GATT session is dropped
    await pool._disconnect_session()
    ok, bearer, _detail = await pool.send_mesh_pdus_detailed([b"\x68" + b"\x02" * 13])
    assert ok is True and bearer == "adv_0x2a"

    detach()
    await pool.stop()
    await mgr.async_close()
async def test_esphome_mesh_transport_rtt_channel_and_avail() -> None:
    bus = EventBus()
    avails: list[AvailEvent] = []
    bus.subscribe(busmod.AVAILABILITY, avails.append)

    state = MeshStateStore(
        net_key=NET,
        app_key=APP,
        devices={
            "mesh_switch": MeshDeviceSpec(
                did="mesh_switch", mac=MAC1, pri_address=0x0010, category="switch"
            )
        },
    )
    transport = EspHomeMeshTransport(bus, state, ack_timeout_s=1.0)
    assert transport.channel == "passive"

    # Simulate an active connected proxy client with ADV-TX and inject replies
    class _FakeTxProxy:
        name = "p1"
        connected = True
        connections_free = 1
        supports_adv_tx = True

        def __init__(self) -> None:
            self.tx: list[bytes] = []
            self.reply_seq = 10
            self.rx_node = mesh.MeshDecoder(NET, APP, iv_index=state.iv_index, own_address=0x0010)

        async def send_adv_mesh_pdu(self, net_pdu: bytes) -> bool:
            self.tx.append(net_pdu)
            # Decode controller's TX (including multi-segment SAR) and synthesize a reply into BleAdapter
            msgs = self.rx_node.ingest_network_pdu(net_pdu)
            for m in msgs:
                if m.kind == "vendor":
                    op = bytes.fromhex(m.data["opcode"])
                    params = bytes.fromhex(m.data["params"])
                    if op == mesh.OP_MIOT_GET:
                        reply_acc = mesh.OP_MIOT_STATUS + bytes([params[0], params[1], 1])
                    elif op == mesh.OP_MIOT_ACTION:
                        reply_acc = mesh.OP_MIOT_ACTION_ACK + bytes([params[0], params[1]])
                    else:
                        reply_acc = mesh.OP_MIOT_STATUS + bytes([params[0], params[1], 1])
                elif m.kind == "sig" and m.data.get("opcode") in ("8201", "8202"):
                    reply_acc = mesh.OP_ONOFF_STATUS + b"\x01"
                else:
                    continue
                self.reply_seq += 1
                reply_pdu = mesh.build_unsegmented_access_pdu(
                    net_key=NET, app_key=APP, iv_index=state.iv_index, seq=self.reply_seq,
                    src=0x0010, dst=state.unicast_address, access=reply_acc,
                )
                asyncio.get_running_loop().call_soon(
                    transport.adapter.ingest_mesh_pdu, reply_pdu, transport.kind
                )
            return True

        async def close(self) -> None:
            pass

    fake_p = _FakeTxProxy()
    transport.pool._clients["p1"] = fake_p
    await transport.start()
    assert transport.channel == "adv_0x2a"
    assert any(isinstance(a, AvailEvent) and a.origin is transport for a in avails)

    # get_props & set_props measure real RTT
    res_get = await transport.get_props([PropKey("mesh_switch", 2, 1)])
    assert res_get[0].value is True and res_get[0].source is transport.kind
    assert transport.health.rtt_ms_ewma is not None and transport.health.rtt_ms_ewma >= 0.0

    res_set = await transport.set_props([PropValue(PropKey("mesh_switch", 2, 1), True)])
    assert res_set[0].code == 0

    # call_action with >11B payload triggers upper-transport segmented SAR TX
    act_res = await transport.call_action(ActionCall("mesh_switch", 4, 1, ("long-action-payload",)))
    assert act_res["code"] == 0 and act_res["bearer"] == "adv_0x2a"
    assert len(fake_p.tx) >= 2  # Segmented across >=2 Network PDUs

    await transport.stop()
# ---- 6. v0.7.0 / v0.8.0 link hardening, SAR Ack, Groups & Curtain ----

async def test_esphome_v08_scanner_state_keepalive_and_watchdog() -> None:
    from unihome.transports.esphome_mesh import EspHomeDeviceInfo
    from unihome.transports.esphome_mesh.api import (
        BLE_PROXY_FEATURE_STATE_AND_MODE,
        MSG_BLE_SCANNER_STATE_RESP,
    )
    from unihome.transports.esphome_mesh.pool import _is_stale_gatt_connect_error

    client = EspHomeProxyClient("10.0.0.5", name="scan_node")
    client.device_info_obj = EspHomeDeviceInfo(
        name="scan_node",
        bluetooth_proxy_feature_flags=BLE_PROXY_FEATURE_STATE_AND_MODE,
    )
    client._connected = True
    client.server_keepalive_interval = 45
    assert client._effective_ping_timing() == (45.0, 67.5)

    sent_msgs: list[tuple[int, bytes]] = []

    async def _fake_write(packets, **_kw):
        sent_msgs.extend(packets)

    client._write_and_drain = _fake_write  # type: ignore[method-assign]
    client._sub_retry_delays = (0.01, 0.01)
    await client.subscribe_ble_adv()
    assert client._sub_watchdog_task is not None
    await asyncio.sleep(0.05)
    assert client.subscription_conflict is True
    assert any(mtype == MSG_BLE_SUB_ADV_REQ for mtype, _ in sent_msgs)

    scanner_pb = pb_field_varint(1, 2) + pb_field_varint(2, 1) + pb_field_varint(3, 1)
    client._dispatch_packet(MSG_BLE_SCANNER_STATE_RESP, scanner_pb)
    assert client.subscription_confirmed is True
    assert client.subscription_conflict is False
    assert client.scanner_state == 2 and client.scanner_mode == 1
    assert client._sub_watchdog_task is None

    exc_3e = EspHomeApiError("connect failed", error_code=0x3E)
    assert exc_3e.error_code == 0x3E
    assert _is_stale_gatt_connect_error(exc_3e, client) is True
    await client.close()
def test_pool_backoff_circuit_breaker_health_and_segment_ack() -> None:
    from unihome.transports.esphome_mesh import BreakerState, ConnectionBackoff, ProxyCircuitBreaker, ProxyHealth

    now = [100.0]
    br = ProxyCircuitBreaker(failures=2, cooldown=5.0, max_cooldown=20.0, clock=lambda: now[0])
    assert br.state is BreakerState.CLOSED and br.acquire() is True
    br.record_failure()
    assert br.state is BreakerState.CLOSED
    br.record_failure()
    assert br.state is BreakerState.OPEN and br.acquire() is False
    now[0] += 6.0
    assert br.state is BreakerState.HALF_OPEN and br.acquire() is True
    assert br.acquire() is False
    br.record_success()
    assert br.state is BreakerState.CLOSED

    bo = ConnectionBackoff(1.0, 10.0, spread=0.0, stable_s=15.0, settle_s=0.5)
    assert bo.after_session(3.0) == 1.0
    assert bo.after_session(20.0) == 0.5 and bo.attempt == 0

    h = ProxyHealth()
    h.observe_rssi(-60)
    h.record_outcome(True)
    assert h.ema_rssi == -60.0 and h.success_rate > 0.75

    # Segmented unicast RX to controller queues a CTL=1 Segment Ack Network PDU
    ack_seqs = iter(range(50, 70))
    dec = mesh.MeshDecoder(NET, APP, iv_index=0, own_address=0x0010, controller_addr=0x0010, next_seq=lambda: next(ack_seqs))
    long_access = mesh.OP_MIOT_STATUS + bytes([2, 1]) + b"long-segmented-reply"
    segs, _ = mesh.build_access_pdus(
        net_key=NET, app_key=APP, iv_index=0, seq=10, src=0x0022, dst=0x0010, access=long_access,
    )
    assert len(segs) >= 2
    out_msgs = []
    for seg_pdu in segs:
        out_msgs.extend(dec.ingest_network_pdu(seg_pdu))
    assert len(out_msgs) == 1
    acks = dec.pop_pending_segment_acks()
    assert len(acks) == 1
    ctl_pdu = mesh.decrypt_network_pdu(acks[0], NET, 0)
    assert ctl_pdu is not None and ctl_pdu.ctl is True and ctl_pdu.src == 0x0010 and ctl_pdu.dst == 0x0022
async def test_esphome_mesh_group_multicast_curtain_and_stale_gatt_retry() -> None:
    bus = EventBus()
    state = MeshStateStore(
        net_key=NET,
        app_key=APP,
        devices={
            "grp_room": MeshDeviceSpec(did="grp_room", pri_address=0xC001, category="light"),
            "curtain_1": MeshDeviceSpec(did="curtain_1", pri_address=0x0033, category="curtain"),
        },
    )
    tr = EspHomeMeshTransport(bus, state, ack_timeout_s=0.2)

    class _FakeGattAndAdvProxy:
        name = "p_retry"
        connected = True
        connections_free = 1
        supports_adv_tx = True
        supports_remote_caching = False

        def __init__(self) -> None:
            self.adv_tx: list[bytes] = []
            self.connect_attempts = 0
            self.disconnects = 0

        async def ble_connect(self, addr: int, **_kw: Any) -> int:
            self.connect_attempts += 1
            if self.connect_attempts == 1:
                raise EspHomeApiError("BLE connect failed (err=62)", error_code=0x3E)
            return 23

        async def ble_disconnect(self, addr: int) -> None:
            self.disconnects += 1

        async def ble_get_services(self, addr: int, **_kw: Any):
            return [
                SimpleNamespace(
                    uuid=GATT_PROXY_SERVICE_UUID,
                    characteristics=[
                        SimpleNamespace(uuid=GATT_PROXY_DATA_IN_UUID, handle=10, cccd_handle=0),
                        SimpleNamespace(uuid=GATT_PROXY_DATA_OUT_UUID, handle=11, cccd_handle=0),
                    ],
                )
            ]

        async def ble_start_notify(self, addr: int, handle: int, **_kw: Any) -> None:
            pass

        async def ble_write_gatt(self, addr: int, handle: int, data: bytes, **_kw: Any) -> None:
            self.adv_tx.append(data)

        async def send_adv_mesh_pdu(self, net_pdu: bytes) -> bool:
            self.adv_tx.append(net_pdu)
            return True

        async def close(self) -> None:
            pass

    proxy = _FakeGattAndAdvProxy()
    tr.pool._clients["p_retry"] = proxy

    # Stale 0x3E error triggers disconnect + single retry -> succeeds on attempt 2 even without CCCD 0x2902
    cand = ProxyCandidate("p_retry", "AA:BB:CC:00:11:22", 0, -58, time.monotonic())
    assert await tr.pool.connect_gatt_candidate(cand, timeout=10.0) is True, tr.pool.last_gatt_error
    assert proxy.connect_attempts == 2 and proxy.disconnects >= 1
    await tr.pool._disconnect_session()

    # Mesh Group write uses unack AppKey multicast immediately (no Ack wait), and get_props rejects groups
    rx_member = mesh.MeshDecoder(NET, APP, iv_index=state.iv_index, own_address=0x0040)
    res_grp = await tr.set_props([PropValue(PropKey("grp_room", 2, 1), True)])
    assert res_grp[0].code == 0 and len(proxy.adv_tx) >= 1
    decoded_grp = rx_member.ingest_network_pdu(proxy.adv_tx[-1])
    assert decoded_grp and decoded_grp[0].dst == 0xC001
    assert decoded_grp[0].kind == "sig" and decoded_grp[0].data["opcode"] == "8203"
    with pytest.raises(NotSupported):
        await tr.get_props([PropKey("grp_room", 2, 1)])

    # Curtain piid=1 learns uint8 (not bool) on C5 MIoT status reports
    state.devices["curtain_1"].learned_rules.clear()
    curtain_msg = mesh.MeshMessage(src=0x0033, dst=state.unicast_address, kind="miot_status", data={"siid": 2, "piid": 1, "raw": b"\x01"})
    tr._learn_from_message(curtain_msg, "p_retry")
    assert state.devices["curtain_1"].learned_rules[(2, 1)].fmt == "uint8"
    grp_pdus = tr.build_group_command_pdus(0xC001, brightness_pct=50, color_temp_k=4000)
    assert len(grp_pdus) == 1
    await tr.stop()
async def test_esphome_v09_health_seeds_climate_rgb_and_pacing(tmp_path, monkeypatch) -> None:
    from unihome.transports.esphome_mesh import pool as poolmod
    from unihome.transports.esphome_mesh.transport import _resolve_rule_target

    state_file = tmp_path / "mesh_state.json"
    state = MeshStateStore(
        state_file,
        net_key=NET,
        app_key=APP,
        devices={
            "clim_1": MeshDeviceSpec(did="clim_1", pri_address=0x0044, category="climate"),
        },
    )
    assert _resolve_rule_target(state.devices["clim_1"], 2, 3, for_set=True) == (0x0044, "C5", "", False)

    tr = EspHomeMeshTransport(EventBus(), state, ack_timeout_s=0.1)
    tr.pool.import_health_seeds({"p_fast": {"rtt_ms": 14.5, "ema_rssi": -54.0, "success_rate": 0.92}})
    exported = tr.pool.export_health_seeds()
    assert exported["p_fast"]["rtt_ms"] == 14.5
    assert exported["p_fast"]["ema_rssi"] == -54.0
    assert exported["p_fast"]["success_rate"] == pytest.approx(0.8775, abs=1e-4)

    # Verify stop persists seeds into MeshStateStore and reloads cleanly
    await tr.stop()
    reloaded = MeshStateStore(state_file, net_key=NET, app_key=APP)
    assert reloaded.proxy_health_seeds["p_fast"]["rtt_ms"] == 14.5

    # Verify 12 ms GATT chunk pacing helper
    sleeps: list[float] = []
    writes: list[bytes] = []

    async def _rec_sleep(d: float) -> None:
        sleeps.append(d)

    class _PaceClient:
        async def ble_write_gatt(self, addr: int, handle: int, data: bytes, **_kw: Any) -> None:
            writes.append(data)

    monkeypatch.setattr(poolmod.asyncio, "sleep", _rec_sleep)
    await poolmod._write_gatt_chunks_paced(_PaceClient(), 1, 10, [b"a", b"b", b"c"])
    assert writes == [b"a", b"b", b"c"]
    assert sleeps == [poolmod._GATT_SAR_PACE_S, poolmod._GATT_SAR_PACE_S]

    # Group RGB multicast
    await state.ensure_seq_reserved(1, fsync=True)
    rx_member = mesh.MeshDecoder(NET, APP, iv_index=state.iv_index, own_address=0x0040)
    rgb_pdus = tr.build_group_command_pdus(0xC001, rgb_u32=0xFF3366, color_piid=4)
    assert len(rgb_pdus) == 1
    dec_rgb = rx_member.ingest_network_pdu(rgb_pdus[0])
    assert dec_rgb and dec_rgb[0].dst == 0xC001 and dec_rgb[0].data["opcode"] == "c48f03"
async def test_esphome_yaml_dir_shared_manager_ble_filter_and_pdu_hex_execute_service() -> None:
    from unihome.platforms.esphome import EspHomeManager, EspHomeNodeSpec
    from unihome.stack import DEFAULT_OPTIONS, Providers, Stack, StackParts, TransportKind

    # 1. allow_shared_manager enables TransportKind.ESPHOME_MESH when cloud keys exist without static proxies
    norm = {
        **DEFAULT_OPTIONS,
        "transports": {
            TransportKind.ESPHOME_MESH: {"enabled": None, "options": {"allow_shared_manager": True}},
        },
    }

    class _KeyProv:
        def ble_mesh_keys(self) -> dict[str, Any]:
            return {"net_key": NET, "app_key": APP}

    stack = Stack(options=norm, bus=EventBus(), providers=Providers(tokens=_KeyProv()), parts=StackParts())
    found, reason, _extra, _ = await stack._detect(TransportKind.ESPHOME_MESH)
    assert found is True and "shared BLE Mesh" in reason

    # 2. Non-BLE ESP8266 node excluded from _shared_nodes; BLE/send_mesh_pdu node auto-bound;
    #    APIClient-style execute_service receives clean {"pdu_hex": ...} without net_pdu/net_pdus keys.
    class _SvcArg:
        def __init__(self, name: str) -> None:
            self.name = name

    class _RealStyleApiClient:
        def __init__(self, nid: str, *, flags: int, with_mesh_svc: bool) -> None:
            self.nid = nid
            self.flags = flags
            self.services = (
                {"send_mesh_pdu": SimpleNamespace(name="send_mesh_pdu", key=1, args=[_SvcArg("pdu_hex")])}
                if with_mesh_svc
                else {}
            )
            self.exec_calls: list[dict[str, Any]] = []

        async def connect(self, login: bool = True) -> None:
            pass

        async def disconnect(self) -> None:
            pass

        async def device_info(self):
            return SimpleNamespace(
                name=self.nid, friendly_name=self.nid, mac_address="AA:BB:CC:00:00:02",
                esphome_version="2026.7.0", bluetooth_proxy_feature_flags=self.flags,
            )

        async def list_entities_services(self):
            return [], list(self.services.values())

        def subscribe_states(self, _cb):
            return lambda: None

        def subscribe_bluetooth_le_raw_advertisements(self, _cb):
            return lambda: None

        async def execute_service(self, service: Any, data: dict[str, Any]) -> None:
            allowed = {a.name for a in service.args}
            assert set(data) == allowed
            self.exec_calls.append(dict(data))

    clients: dict[str, _RealStyleApiClient] = {}
    mgr = EspHomeManager(
        client_factory=lambda s: clients.setdefault(
            s.node_id,
            _RealStyleApiClient(
                s.node_id,
                flags=0x07 if s.node_id == "aq_ble" else 0,
                with_mesh_svc=s.node_id == "aq_ble",
            ),
        )
    )
    mgr.set_specs([
        EspHomeNodeSpec("plug_esp8266", "plug_esp8266", "Strip", "10.0.0.21"),
        EspHomeNodeSpec("aq_ble", "aq_ble", "Air Monitor", "10.0.0.22"),
    ])
    state = MeshStateStore(net_key=NET, app_key=APP)
    pool = EspHomeProxyPool(BleAdapter(EventBus()), state)
    detach = pool.attach_esphome_manager(mgr)
    try:
        await mgr.connect("plug_esp8266")
        await mgr.connect("aq_ble")
        assert set(pool._shared_nodes) == {"aq_ble"}
        adapter = pool._clients["aq_ble"]
        assert await adapter.send_adv_mesh_pdu(b"\x01\x02\x03") is True
        assert await adapter.send_adv_mesh_pdu([b"\xaa\xbb", b"\xcc\xdd"]) is True
        assert clients["aq_ble"].exec_calls == [
            {"pdu_hex": "010203"},
            {"pdu_hex": "aabb ccdd"},
        ]
        # Dropped underlying _connection after OTA reboot triggers stale-client cleanup & reconnect
        clients["aq_ble"]._connection = None
        assert mgr.is_connected("aq_ble") is False
        assert mgr.get_client("aq_ble") is None
    finally:
        detach()
        await mgr.async_close()
