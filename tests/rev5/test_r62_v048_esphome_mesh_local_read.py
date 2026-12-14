"""Regression tests for Hassbian #319: ESPHome BLE Mesh local read after key sync / QR login."""
from __future__ import annotations

import struct
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_ROOT / "tests" / "ha" / "stubs"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from custom_components.unihome.core.cloud import CloudAccountManager  # noqa: E402
from custom_components.unihome.core.stack_adapter import to_stack_options  # noqa: E402
from custom_components.unihome.runtime import UniHomeRuntime  # noqa: E402
from custom_components.unihome.ws.ecosystems import (  # noqa: E402
    _collect_proxies,
    _handle_esphome_proxy_or_mesh,
)
from tests.ha.conftest import hass  # noqa: E402,F401
from unihome.ble import mesh as meshmod  # noqa: E402
from unihome.ble.ad import Advertisement  # noqa: E402
from unihome.ble.adapter import BleAdapter  # noqa: E402
from unihome.ble.sources import HaBluetoothSource  # noqa: E402
from unihome.core.bus import AVAILABILITY, DEVICES, EventBus  # noqa: E402
from unihome.core.spec import DeviceSpec, SpecProperty, SpecService, Urn  # noqa: E402
from unihome.core.types import DeviceInfo, PropKey, PropValue, TransportKind  # noqa: E402
from typing import Any  # noqa: E402
from unihome.stack import Providers, build_stack  # noqa: E402
from unihome.transports.esphome_mesh.api import (  # noqa: E402
    EspHomeDeviceInfo,
    GattCharacteristic,
    GattDescriptor,
    GattService,
)
from unihome.transports.esphome_mesh.pool import (  # noqa: E402
    GATT_PROXY_DATA_IN_UUID,
    GATT_PROXY_DATA_OUT_UUID,
    GATT_PROXY_SERVICE_UUID,
    EspHomeProxyPool,
    ProxyConfig,
)
from unihome.transports.esphome_mesh.state import MeshStateStore  # noqa: E402
from unihome.transports.esphome_mesh.transport import EspHomeMeshTransport  # noqa: E402


NET_KEY = bytes.fromhex("0102030405060708090a0b0c0d0e0f10")
APP_KEY = bytes.fromhex("1112131415161718191a1b1c1d1e1f20")
DEV_KEY = bytes.fromhex("2122232425262728292a2b2c2d2e2f30")
HB01_DID = "1161972700"
HB01_MAC = "A4:C1:38:11:22:33"
HB01_ADDR = 0x0042


def _make_hb01_spec() -> DeviceSpec:
    return DeviceSpec(
        urn=Urn.parse("urn:miot-spec-v2:device:occupancy-sensor:0000A0BF:linp-hb01:3:0000C824"),
        services={
            2: SpecService(
                siid=2,
                urn=Urn.parse("urn:miot-spec-v2:service:occupancy-sensor:000078C0:linp-hb01:1"),
                properties={
                    1: SpecProperty(
                        siid=2,
                        piid=1,
                        urn=Urn.parse("urn:miot-spec-v2:property:occupancy-status:00000166:linp-hb01:1"),
                        format="bool",
                        access=("read", "notify"),
                    ),
                },
            )
        },
    )


class _DummyTokenProvider:
    def __init__(self, *, keys_loaded: bool) -> None:
        self.keys_loaded = keys_loaded
        self.specs: dict[str, DeviceSpec] = {HB01_DID: _make_hb01_spec()}

    def devices(self) -> list[DeviceInfo]:
        return [
            DeviceInfo(
                did=HB01_DID,
                model="linp.sensor_occupy.hb01",
                name="Linptech Occupancy HB01",
                mac=HB01_MAC,
                protocol="mesh",
            )
        ]

    def spec(self, did: str) -> DeviceSpec | None:
        return self.specs.get(did)

    def ble_keys(self) -> dict[str, Any]:
        return {}

    def cloud(self) -> Any:
        return None

    def ble_mesh_keys(self) -> dict[str, Any]:
        if not self.keys_loaded:
            return {}
        return {
            HB01_DID: {
                "did": HB01_DID,
                "net_key": NET_KEY.hex(),
                "app_key": APP_KEY.hex(),
                "iv_index": 0,
                "unicast_addr": HB01_ADDR,
                "ele_num": 1,
                "dev_key": DEV_KEY.hex(),
                "mac": HB01_MAC,
                "model": "linp.sensor_occupy.hb01",
            }
        }


class _DummyCloudHttp:
    kind = TransportKind.CLOUD_HTTP
    supports_push = False

    def __init__(self) -> None:
        self.health = SimpleNamespace(connected=True, rtt_ms_ewma=250.0, errors=0, last_error="", last_error_type="")
        self.calls: list[list[PropKey]] = []

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    def can_reach(self, did: str) -> bool:
        return True

    async def list_devices(self) -> list[DeviceInfo]:
        return []

    async def get_props(self, keys: list[PropKey]) -> list[PropValue]:
        self.calls.append(list(keys))
        return [PropValue(key=k, value=False, code=-4001, source=self.kind) for k in keys]


class _FakeGattProxyClient:
    """Simulated ESPHome Bluetooth Proxy implementing GATT 0x1828 & OP_MIOT_STATUS replies."""

    def __init__(
        self,
        *,
        name: str = "esp_proxy_1",
        bt_mac: str = "AA:BB:CC:DD:EE:FF",
        wifi_mac: str = "AA:BB:CC:DD:EE:FD",
        subscription_conflict: bool = True,
        connections_free: int = 3,
        supports_adv_tx: bool = False,
        device_iv_index: int = 0x120,
        occ_value: int = 1,
    ) -> None:
        self.name = name
        self.connected = True
        self.connections_free = connections_free
        self.subscription_conflict = subscription_conflict
        self.supports_adv_tx = supports_adv_tx
        self.rtt_ms = 12.0
        self.device_info_obj = EspHomeDeviceInfo(
            name=name,
            friendly_name=name,
            mac_address=wifi_mac,
            bluetooth_mac_address=bt_mac,
            bluetooth_proxy_feature_flags=0x03,
        )
        self.notify_cbs: dict[tuple[int, int], Any] = {}
        self.connect_calls: list[tuple[int, int]] = []
        self.written_chunks: list[bytes] = []
        self._asm = meshmod.ProxyAssembler()
        self._dec = meshmod.MeshDecoder(
            NET_KEY,
            APP_KEY,
            iv_index=device_iv_index,
            device_keys={HB01_ADDR: DEV_KEY},
            own_address=HB01_ADDR,
        )
        self._iv = device_iv_index
        self._occ_value = occ_value
        self._dev_seq = 1
        self._on_raw_adv = None
        self._on_gatt_notify = None
        self._on_disconnect = None

    async def connect(self, timeout: float = 10.0) -> None:
        self.connected = True

    async def subscribe_bluetooth(self) -> None:
        pass

    async def close(self) -> None:
        self.connected = False

    async def ble_connect(
        self, address: int, *, address_type: int = 0, use_cache: bool = True, timeout: float = 10.0
    ) -> int:
        self.connect_calls.append((address, address_type))
        return 69

    async def ble_disconnect(self, address: int) -> None:
        pass

    async def ble_get_services(self, address: int, timeout: float = 10.0) -> list[GattService]:
        return [
            GattService(
                uuid=GATT_PROXY_SERVICE_UUID,
                handle=0x0010,
                characteristics=[
                    GattCharacteristic(uuid=GATT_PROXY_DATA_IN_UUID, handle=0x0012, properties=0x04),
                    GattCharacteristic(
                        uuid=GATT_PROXY_DATA_OUT_UUID,
                        handle=0x0014,
                        properties=0x10,
                        descriptors=[GattDescriptor(uuid="00002902-0000-1000-8000-00805f9b34fb", handle=0x0015)],
                    ),
                ],
            )
        ]

    async def ble_start_notify(self, address: int, handle: int, *, enable: bool = True, timeout: float = 6.0) -> None:
        pass

    async def ble_write_descriptor(self, address: int, handle: int, data: bytes, *, timeout: float = 6.0) -> None:
        pass

    async def ble_write_gatt(
        self, address: int, handle: int, data: bytes, *, response: bool = False, timeout: float = 6.0
    ) -> None:
        self.written_chunks.append(data)
        pkt = self._asm.feed(data)
        if pkt is None:
            return
        msg_type, pdu = pkt
        if msg_type != meshmod.PROXY_MSG_NETWORK:
            return
        msgs = self._dec.ingest_network_pdu(pdu)
        for msg in msgs:
            if msg.kind == "vendor" and bytes.fromhex(msg.data["opcode"]) == meshmod.OP_MIOT_GET:
                raw_p = bytes.fromhex(msg.data["params"])
                siid, piid = raw_p[0], raw_p[1]
                tid = raw_p[2] if len(raw_p) > 2 else 1
                access = (
                    meshmod.OP_MIOT_STATUS
                    + bytes([siid, piid])
                    + struct.pack("<I", self._occ_value)
                    + bytes([tid, meshmod.MIOT_TYPE_BOOL])
                )
                reply_pdus, _ = self._dec.build_access_pdus(
                    msg.src,
                    access,
                    seq=self._dev_seq,
                    iv_index=self._iv,
                )
                self._dev_seq += 1
                if callable(self._on_gatt_notify):
                    for rp in reply_pdus:
                        for chunk in meshmod.sar_encode(meshmod.PROXY_MSG_NETWORK, rp, mtu=69):
                            self._on_gatt_notify(self.name, address, 0x0014, chunk)


@pytest.mark.asyncio
async def test_r62_post_boot_mesh_sync_keys_activates_esphome_mesh_local_read(
    hass, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hassbian #319: booting without Mesh keys and then clicking mesh_sync_keys dynamically wires EspHomeMeshTransport."""
    async def _noop_proxy_runner(self, cfg):
        return None

    monkeypatch.setattr(EspHomeProxyPool, "_proxy_runner", _noop_proxy_runner)

    tokens = _DummyTokenProvider(keys_loaded=False)
    cloud_http = _DummyCloudHttp()
    bus = EventBus()

    opts: dict[str, Any] = {
        "ble": {"enabled": True, "local_radio": False},
        "transports": {
            "esphome_mesh": {
                "enabled": None,
                "options": {
                    "allow_shared_manager": True,
                    "state_path": str(tmp_path / "mesh_state.json"),
                },
            }
        },
    }
    stack = await build_stack(opts, bus, providers=Providers(tokens=tokens))
    await stack.start()
    try:
        # Initially booted without keys -> ESPHOME_MESH not instantiated; router falls back to cloud_http.
        assert not any(t.kind is TransportKind.ESPHOME_MESH for t in stack.transports)
        stack.router.add_transport(cloud_http)

        proxy_client = _FakeGattProxyClient(device_iv_index=0x150, occ_value=1)
        esp_opt = {
            "proxies": [
                {"proxy_id": "esp_proxy_1", "host": "10.0.0.50", "port": 6053, "mac": "AA:BB:CC:DD:EE:FD"}
            ]
        }
        rt = UniHomeRuntime.__new__(UniHomeRuntime)
        rt.hass = hass
        rt.entry = None
        rt.stack = stack
        rt.hub = stack.hub
        rt.router = stack.router
        rt._stopped = False
        rt._mesh_mgr_detach = None
        rt.mesh_pool = None
        rt._router_ble = None
        rt._esphome = None
        rt.esphome = SimpleNamespace(node_ids=lambda: [], snapshot_all=lambda: [])
        rt.is_esphome_enabled = lambda: False
        rt.option = lambda k, d=None: esp_opt if k == "esphome" else d

        async def _fake_sync_ble_mesh_keys():
            tokens.keys_loaded = True
            return {"ok": True, "count": 1, "dids": [HB01_DID]}

        rt.account = SimpleNamespace(async_sync_ble_mesh_keys=_fake_sync_ble_mesh_keys)

        # Simulate specs already loaded into Hub during initial boot before Mesh keys were synced
        stack.hub._dev_specs[HB01_DID] = _make_hb01_spec()
        # Capture WS response from mesh_sync_keys
        sent: list[dict] = []
        conn = SimpleNamespace(
            send_result=lambda _id, res: sent.append(res),
            send_error=lambda _id, code, err: sent.append({"error": code, "message": err}),
        )
        ok = await _handle_esphome_proxy_or_mesh(
            hass, conn, {"id": 1, "type": "unihome/ecosystems", "action": "mesh_sync_keys"}, rt, "mesh_sync_keys"
        )
        assert ok is True
        assert sent and sent[0]["ok"] is True
        assert sent[0]["keys_ready"] is True
        assert sent[0]["mesh_device_count"] == 1
        assert sent[0]["pool_synced"] is True

        mesh_tr = next((t for t in stack.transports if t.kind is TransportKind.ESPHOME_MESH), None)
        assert isinstance(mesh_tr, EspHomeMeshTransport)
        # Format backfill ran dynamically on rescan so hb01 siid=2, piid=1 decodes as bool.
        assert mesh_tr.state.devices[HB01_DID].formats[(2, 1)] == "bool"
        assert mesh_tr.adapter._mesh_nodes[HB01_ADDR].formats[(2, 1)] == "bool"

        # Inject cached HA-source 0x1828 proxy ad keyed by BT MAC + Secure Network Beacon for IV=0x150
        mesh_tr.pool._clients["esp_proxy_1"] = proxy_client
        proxy_client._on_gatt_notify = lambda _pn, addr, handle, data: mesh_tr.pool._on_client_gatt_notify(
            "esp_proxy_1", proxy_client, addr, handle, data
        )
        mesh_tr.pool._refresh_proxy_aliases()
        nid_adv = b"\x00" + meshmod.k3(NET_KEY)
        beacon = meshmod.build_secure_beacon(NET_KEY, 0x150)
        adv = Advertisement(
            mac=HB01_MAC,
            rssi=-52,
            address_type=1,
            service_data={0x1828: nid_adv},
            mesh_beacons=[beacon],
            source_node="AA:BB:CC:DD:EE:FF",  # BT MAC reported by HA ESPHome scanner
        )
        mesh_tr.adapter.ingest_advertisement(adv, source_node="AA:BB:CC:DD:EE:FF")
        assert mesh_tr.state.iv_index == 0x150

        # Router get_props must now hit ESPHOME_MESH locally on-demand instead of CLOUD_HTTP!
        res = await stack.router.get_props([PropKey(HB01_DID, 2, 1)])
        assert len(res) == 1
        assert res[0].source is TransportKind.ESPHOME_MESH
        assert res[0].value is True
        assert res[0].code == 0
        assert not cloud_http.calls
        assert proxy_client.connect_calls == [(int(HB01_MAC.replace(":", ""), 16), 1)]
        # Wait: make sure stop cleanly closes fake client
    finally:
        await stack.stop()


@pytest.mark.asyncio
async def test_r62_qr_login_finalize_syncs_ble_mesh_keys_and_tolerates_failure() -> None:
    """_finalize_login best-effort populates ble_mesh_keys on legacy login without breaking on key-sync errors."""
    mgr = CloudAccountManager.__new__(CloudAccountManager)
    mgr.hass = None
    mgr.data = {"user_id": "1001", "devices": [], "homes": [], "ble_keys": {}, "ble_mesh_keys": {}}
    mgr.client_id = ""
    mgr._syncing = {}
    mgr._done = {}
    mgr._logins = {}
    mgr._unregister_oauth_webhook = lambda _fid: None

    snap = SimpleNamespace(
        user_id="1001",
        central={},
        devices=[],
        homes=[],
        ble_keys={},
    )
    mgr._run_sync = AsyncMock(return_value=snap)
    committed: list[dict] = []

    async def _fake_commit(merged: dict, *, new_api=None, allow_session: bool = False) -> None:
        committed.append(dict(merged))

    mgr._commit_snapshot = _fake_commit

    async def _fake_key_sync(*, _persist: bool = True, _target_data=None, _api=None):
        assert _persist is False
        assert _target_data is not None
        _target_data["ble_mesh_keys"] = {"net_key": NET_KEY.hex(), "app_key": APP_KEY.hex()}
        return {"ok": True, "count": 1}

    mgr.async_sync_ble_mesh_keys = _fake_key_sync
    api = SimpleNamespace(style="legacy")
    login_mgr = SimpleNamespace(take_api=lambda _fid: api)

    import custom_components.unihome.core.cloud as cloud_mod

    orig_s2d = cloud_mod.snapshot_to_dict
    cloud_mod.snapshot_to_dict = lambda s: {
        "user_id": s.user_id,
        "central": dict(s.central),
        "devices": list(s.devices),
        "homes": list(s.homes),
        "ble_keys": dict(s.ble_keys),
        "ble_mesh_keys": {},
    }
    try:
        res = await mgr._finalize_login("flow1", "qr", login_mgr, "cn")
        assert res["state"] == "done"
        assert committed and committed[0]["ble_mesh_keys"]["net_key"] == NET_KEY.hex()

        # Login still succeeds if key sync raises
        mgr.async_sync_ble_mesh_keys = AsyncMock(side_effect=RuntimeError("mesh endpoint timeout"))
        res2 = await mgr._finalize_login("flow2", "qr", login_mgr, "cn")
        assert res2["state"] == "done"
    finally:
        cloud_mod.snapshot_to_dict = orig_s2d


@pytest.mark.asyncio
async def test_r62_ha_source_address_type_replay_alias_and_conflict_election(
    hass, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HaBluetoothSource preserves address_type + replays 0x1828; Pool resolves BT/+2 aliases & elects conflict proxy."""
    bus = EventBus()
    adapter = BleAdapter(bus=bus)
    src = HaBluetoothSource(adapter, hass)

    state = MeshStateStore(net_key=NET_KEY, app_key=APP_KEY, auto_load=False)
    pool = EspHomeProxyPool(adapter, state)

    dec = meshmod.MeshDecoder(NET_KEY, APP_KEY)
    pool.decoder = dec
    await pool.start()
    try:
        nid_adv = b"\x00" + meshmod.k3(NET_KEY)

        # First, ingest an ad with BT MAC AA:BB:CC:DD:EE:FF BEFORE alias registration
        info_bt = SimpleNamespace(
            address=HB01_MAC,
            rssi=-55,
            address_type="random",
            name="hb01",
            service_data={"00001828-0000-1000-8000-00805f9b34fb": nid_adv},
            manufacturer_data={},
            service_uuids=["00001828-0000-1000-8000-00805f9b34fb"],
            source="AA:BB:CC:DD:EE:FF",
            device=SimpleNamespace(details={"address_type": "random"}),
        )
        src._on_service_info(info_bt)

        assert ("AA:BB:CC:DD:EE:FF", HB01_MAC) in pool._candidates
        assert pool._candidates[("AA:BB:CC:DD:EE:FF", HB01_MAC)].address_type == 1

        # Add proxy configured only with WiFi MAC (last byte FD -> BT MAC FF via +2 offset) and register client
        cl = SimpleNamespace(
            name="proxy_corridor",
            connected=True,
            connections_free=2,
            supports_adv_tx=False,
            subscription_conflict=True,
            rtt_ms=10.0,
            close=AsyncMock(),
        )
        pool._clients["proxy_corridor"] = cl
        pool.set_proxies([ProxyConfig(host="10.0.0.50", name="proxy_corridor", mac="AA:BB:CC:DD:EE:FD")])

        # Cached candidate & nearby map should remap cleanly from AA:BB:CC:DD:EE:FF to proxy_corridor
        assert ("proxy_corridor", HB01_MAC) in pool._candidates
        assert ("AA:BB:CC:DD:EE:FF", HB01_MAC) not in pool._candidates
        assert pool.snapshot()["candidate_count"] == 1
        assert pool.snapshot()["nearby_1828_count"] == 1

        # Conflict-tolerant election: sole conflict proxy with free GATT slots becomes primary instead of standby
        t0 = time.monotonic()
        pri, _sec = pool.elect_cluster_roles(now=t0)
        assert pri == "proxy_corridor"

        # Non-conflict peer with ADV-TX wins over conflict proxy once hold expires
        pool._clients["proxy_clean"] = SimpleNamespace(
            name="proxy_clean",
            connected=True,
            connections_free=2,
            supports_adv_tx=True,
            subscription_conflict=False,
            rtt_ms=10.0,
            close=AsyncMock(),
        )
        pri2, sec2 = pool.elect_cluster_roles(now=t0 + 200.0)
        assert pri2 == "proxy_clean"
        assert sec2 == "proxy_corridor"

        # replay_mesh_proxies replays cached HA Bluetooth 0x1828 entries even with bypass_dedup
        import homeassistant.components as ha_comp  # type: ignore

        fake_bt = SimpleNamespace(async_discovered_service_info=lambda _h, connectable=False: [info_bt])
        monkeypatch.setitem(sys.modules, "homeassistant.components.bluetooth", fake_bt)
        monkeypatch.setattr(ha_comp, "bluetooth", fake_bt, raising=False)
        replayed = src.replay_mesh_proxies()
        assert replayed == 1
    finally:
        await pool.stop()


@pytest.mark.asyncio
async def test_r62_sync_keys_emits_devices_event_and_skips_noop_decoder_rebuild(tmp_path: Path) -> None:
    """sync_keys emits DEVICES/AVAILABILITY on real changes and avoids rebuilding decoder on identical repeats."""
    bus = EventBus()
    dev_events: list[int] = []
    avail_events: list[tuple[str, bool]] = []
    bus.subscribe(DEVICES, lambda ev: dev_events.append(len(ev[1])))
    bus.subscribe(AVAILABILITY, lambda ev: avail_events.append((ev[0], ev[1])))

    tokens = _DummyTokenProvider(keys_loaded=False)
    state = MeshStateStore(tmp_path / "mesh_state.json", auto_load=False)
    tr = EspHomeMeshTransport(
        bus,
        state,
        proxies=[ProxyConfig(host="10.0.0.50", name="proxy_1", mac="AA:BB:CC:DD:EE:FD")],
        key_provider=tokens,
    )
    tr.pool._clients["proxy_1"] = SimpleNamespace(
        name="proxy_1",
        connected=True,
        connections_free=2,
        supports_adv_tx=True,
        subscription_conflict=False,
        close=AsyncMock(),
    )
    await tr.start()
    try:
        dev_events.clear()
        avail_events.clear()
        tokens.keys_loaded = True
        ok = tr.sync_keys()
        assert ok is True
        dec1 = tr.decoder
        assert dec1 is not None
        assert dev_events == [1]
        assert (HB01_DID, True) in avail_events

        # Repeating sync_keys with identical keys must NOT rebuild decoder or spam DEVICES
        ok2 = tr.sync_keys()
        assert ok2 is True
        assert tr.decoder is dec1
        assert dev_events == [1]
    finally:
        await tr.stop()


def test_r62_stack_options_and_ha_esphome_entry_mac_preservation(hass, monkeypatch: pytest.MonkeyPatch) -> None:
    """to_stack_options and _collect_proxies preserve proxy BT/WiFi MAC aliases."""
    ha_entry = SimpleNamespace(
        entry_id="ha_esp_1",
        title="Living Room Proxy",
        source="user",
        unique_id="aabbccddeeff",
        data={"host": "10.0.0.88", "port": 6053, "device_name": "living_proxy"},
        runtime_data=SimpleNamespace(
            device_info=SimpleNamespace(bluetooth_mac_address="AA:BB:CC:DD:EE:FF", mac_address="AA:BB:CC:DD:EE:FD")
        ),
    )
    monkeypatch.setattr(
        hass.config_entries,
        "async_entries",
        lambda dom=None: [ha_entry] if dom == "esphome" else [],
    )
    rt = SimpleNamespace(
        option=lambda k, d=None: {"proxies": [{"proxy_id": "p1", "host": "10.0.0.50", "mac": "aa:bb:cc:dd:ee:01"}]} if k == "esphome" else d,
        esphome=SimpleNamespace(node_ids=lambda: [], snapshot=lambda: {"nodes": []}, snapshot_all=lambda: []),
        mesh_pool=None,
        router=None,
        stack=None,
    )
    proxies = _collect_proxies(hass, rt)
    ha_row = next(p for p in proxies if p.get("proxy_id") == "living_proxy")
    assert ha_row["mac"] == "AA:BB:CC:DD:EE:FF"

    s_opts = to_stack_options({"esphome": {"proxies": [{"proxy_id": "p1", "host": "10.0.0.50", "mac": "aa:bb:cc:dd:ee:01"}]}})
    mesh_proxies = s_opts["transports"]["esphome_mesh"]["options"]["proxies"]
    assert mesh_proxies[0]["mac"] == "AA:BB:CC:DD:EE:01"
