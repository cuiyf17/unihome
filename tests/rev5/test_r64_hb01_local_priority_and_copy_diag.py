"""Regression tests for Hassbian #330: hb01 local-first Mesh routing, partial batch reads, and modal copy."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from unihome.ble.adapter import BleAdapter
from unihome.core.bus import EventBus
from unihome.core.types import DeviceInfo, PropKey, TransportKind
from unihome.router import RouterConfig, TransportRouter
from unihome.transports.base import DeviceOffline
from unihome.transports.esphome_mesh.state import MeshDeviceSpec, MeshStateStore
from unihome.transports.esphome_mesh.transport import EspHomeMeshTransport
from unihome.transports.gateway_root import GatewayRootConfig, GatewayRootTransport
from unihome.transports.gateway_root.mqtt_bridge import MqttBridge

from tests.rev5.test_r61_v047_hb01_fast_poll_and_gw_read import _Clock, _DummyCloudHttp, _FakeMqtt

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.asyncio
async def test_router_tries_local_active_mesh_before_cloud_on_cache_miss() -> None:
    """When gateway_root returns -4001 passively and esphome_mesh fails, router tries allow_active_mesh before cloud."""
    clock = _Clock(1000.0)
    bus = EventBus()
    did = "1161972700"
    gw = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", protocol="wifi", online=True)
    hb01 = DeviceInfo(did=did, model="linp.sensor_occupy.hb01", protocol="ble_mesh", parent_did="gw1", online=True)

    def _reply(topic: str, payload: bytes, cb) -> None:
        if topic != "miio/command":
            return
        req = json.loads(payload.decode())
        if req.get("method") == "get_properties":
            res = [
                {"did": p["did"], "siid": p["siid"], "piid": p["piid"], "code": 0, "value": 1}
                for p in req["params"]
            ]
            cb("miio/command_ack", json.dumps({"id": req["id"], "result": res}).encode())

    class _PassiveEsphomeStub:
        kind = TransportKind.ESPHOME_MESH
        health = type("_H", (), {"connected": True, "state": "connected", "rtt_ms_ewma": None, "last_ok": None, "last_err": None})()

        def can_reach(self, _did: str) -> bool:
            return True

        async def get_props(self, keys):
            raise DeviceOffline("no GATT proxy connected")

        async def set_props(self, items):
            raise DeviceOffline("read-only")

        async def call_action(self, call):
            raise DeviceOffline("read-only")

    mqtt = _FakeMqtt(responder=_reply)
    cfg = GatewayRootConfig(host="10.0.0.10", gateway_did="gw1", devices=[gw, hb01], cache_ttl=30.0)
    bridge = MqttBridge(bus, mqtt, cfg)
    bridge.clock = clock
    gw_tr = GatewayRootTransport(bus, cfg, bridge=bridge)
    gw_tr._active_mesh_read_ok.add("other_mesh_did")
    cloud = _DummyCloudHttp(val=9)
    cloud.health = type("_H", (), {"connected": True, "state": "connected", "rtt_ms_ewma": None})()
    router = TransportRouter([gw_tr, _PassiveEsphomeStub(), cloud], bus, config=RouterConfig(hedge_reads=False), clock=clock)

    await gw_tr.start()
    try:
        res = await router.get_props([PropKey(did, 2, 1)])
        assert len(res) == 1
        assert (res[0].code, res[0].value, res[0].source) == (0, 1, TransportKind.GATEWAY_ROOT)
        assert cloud.calls == []
    finally:
        await gw_tr.stop()


@pytest.mark.asyncio
async def test_router_tries_esphome_mesh_before_cloud_when_gateway_unproven() -> None:
    """Even if gateway_root has not seen miio/command_ack, esphome_mesh runs in local_rest before cloud."""
    clock = _Clock(1000.0)
    bus = EventBus()
    did = "1161972700"
    gw = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", protocol="wifi", online=True)
    hb01 = DeviceInfo(did=did, model="linp.sensor_occupy.hb01", protocol="ble_mesh", parent_did="gw1", online=True)

    class _WorkingEsphomeStub:
        kind = TransportKind.ESPHOME_MESH
        health = type("_H", (), {"connected": True, "state": "connected", "rtt_ms_ewma": None, "last_ok": None, "last_err": None})()

        def can_reach(self, _did: str) -> bool:
            return True

        async def get_props(self, keys):
            return [PropKey(k.did, k.siid, k.piid) for k in keys]

        async def set_props(self, items):
            return []

        async def call_action(self, call):
            return {}

    from unihome.core.types import PropValue

    async def _esp_get(keys):
        return [PropValue(k, True, code=0, source=TransportKind.ESPHOME_MESH) for k in keys]

    esp = _WorkingEsphomeStub()
    esp.get_props = _esp_get  # type: ignore[method-assign]

    mqtt = _FakeMqtt(responder=None)
    cfg = GatewayRootConfig(host="10.0.0.10", gateway_did="gw1", devices=[gw, hb01], cache_ttl=30.0)
    bridge = MqttBridge(bus, mqtt, cfg)
    bridge.clock = clock
    gw_tr = GatewayRootTransport(bus, cfg, bridge=bridge)
    cloud = _DummyCloudHttp(val=9)
    cloud.health = type("_H", (), {"connected": True, "state": "connected", "rtt_ms_ewma": None})()
    router = TransportRouter([gw_tr, esp, cloud], bus, config=RouterConfig(hedge_reads=False), clock=clock)

    await gw_tr.start()
    try:
        res = await router.get_props([PropKey(did, 2, 1)])
        assert len(res) == 1
        assert (res[0].code, res[0].value, res[0].source) == (0, True, TransportKind.ESPHOME_MESH)
        assert cloud.calls == []
    finally:
        await gw_tr.stop()


@pytest.mark.asyncio
async def test_esphome_mesh_get_props_preserves_partial_success_on_config_timeout() -> None:
    """Multi-key Mesh get_props returns succeeded occupancy value and -4001 for a timed-out secondary prop."""
    bus = EventBus()
    state = MeshStateStore(
        net_key=b"\x01" * 16,
        app_key=b"\x02" * 16,
        devices={
            "1161972700": MeshDeviceSpec(
                did="1161972700",
                pri_address=0x0102,
                mac="AA:BB:CC:DD:EE:01",
                model="linp.sensor_occupy.hb01",
                category="occupancy",
                dev_key=b"\x03" * 16,
            )
        },
    )
    adapter = BleAdapter(bus)
    tr = EspHomeMeshTransport(bus, state, adapter=adapter, ack_timeout_s=0.05)

    async def _dispatch_ok(_pdus, **_kw):
        await asyncio.sleep(0)
        return True, "gatt", "ok"

    tr._dispatch_pool_pdus = _dispatch_ok  # type: ignore[method-assign]
    fut_ok: asyncio.Future[object] = asyncio.get_running_loop().create_future()
    fut_timeout: asyncio.Future[object] = asyncio.get_running_loop().create_future()
    fut_ok.set_result(type("_Msg", (), {"kind": "onoff", "data": {"on": True}})())

    class _Correlator:
        def register(self, _dst: int, siid: int, piid: int):
            return fut_ok if (siid, piid) == (2, 1) else fut_timeout

    tr.correlator = _Correlator()  # type: ignore[assignment]
    res = await tr.get_props([PropKey("1161972700", 2, 1), PropKey("1161972700", 3, 1)])
    assert [(pv.key.siid, pv.key.piid, pv.code, pv.value) for pv in res] == [
        (2, 1, 0, True),
        (3, 1, -4001, None),
    ]
    assert "1161972700" not in tr._unreachable_dids


def test_frontend_dialog_copy_text_and_cover_honest_controls() -> None:
    """Verify JS helpers: copyText mounts inside dialog[open] and covers respect supported_features/assumed_state."""
    if shutil.which("node") is None:
        pytest.skip("node not available")
    fe = ROOT / "custom_components" / "unihome" / "frontend"
    script = f"""
import assert from 'node:assert/strict';
import {{ pathToFileURL }} from 'node:url';

let lastParent = null;
let execCalled = false;
const dlg = {{
  open: true,
  appendChild(el) {{ lastParent = dlg; el._parent = dlg; }},
}};
globalThis.document = {{
  body: {{ appendChild(el) {{ lastParent = 'body'; el._parent = 'body'; }} }},
  querySelector() {{ return null; }},
  createElement() {{
    return {{
      style: {{}},
      setAttribute() {{}},
      focus() {{}},
      select() {{}},
      setSelectionRange() {{}},
      remove() {{}},
    }};
  }},
  execCommand(cmd) {{ execCalled = (cmd === 'copy' && lastParent === dlg); return execCalled; }},
}};
Object.defineProperty(globalThis, 'navigator', {{ value: {{}}, configurable: true }});

const vu = await import(pathToFileURL({str(fe / 'view-utils.js')!r}));
const copied = await vu.copyText('{{"did":"1161972700"}}', {{ _dlg: dlg, _toast() {{}} }}, 'ok');
assert.equal(copied, true);
assert.equal(execCalled, true);

const dv = await import(pathToFileURL({str(fe / 'device-view.js')!r}));
const panel = {{
  _devs: [{{
    did: 'ha_ent:cover.g1',
    name: 'Left Gate',
    protocol: 'ha_entity',
    ha_entity_card: true,
    ha_entity_id: 'cover.g1',
    online: true,
    entities: [{{ entity_id: 'cover.g1', platform: 'cover', primary: true }}],
  }}],
  _s: {{ devices: [], rooms: ['Garage'] }},
  _dp: {{ dh: '', lg: 0, hs: 0, ro: [] }},
  _hass: {{
    language: 'zh-Hans',
    states: {{
      'cover.g1': {{
        state: 'unknown',
        attributes: {{ friendly_name: 'Left Gate', supported_features: 3, assumed_state: true }},
      }},
      'cover.yaml_g2': {{
        state: 'open',
        attributes: {{ friendly_name: 'Right Gate', supported_features: 11 }},
      }},
    }},
  }},
  _effLang() {{ return 'zh'; }},
  _homes() {{ return []; }},
  _entState(e) {{ return (e && e.entity_id && this._hass.states[e.entity_id]) || {{ state: 'unknown', attributes: {{}} }}; }},
}};
panel._s.devices = panel._devs;

const html = dv.renderDeviceDialog({{
  dev: panel._devs[0],
  panel,
  icon: () => '',
  lang: 'zh',
  tab: 'control',
  draft: {{}},
  busy: new Set(),
}});
assert.ok(html.includes('open_cover') && html.includes('close_cover'));
assert.ok(!html.includes('stop_cover'), 'must hide unsupported stop button');
assert.ok(html.includes('未确认'), 'must label unknown cover state honestly');

const prefsHtml = dv.renderDevicePrefsDialog({{ panel, icon: () => '', lang: 'zh' }});
assert.ok(prefsHtml.includes('cover.yaml_g2'), 'must surface device-less YAML HA entity in picker');
console.log('NODE_COPY_AND_COVER_OK');
"""
    proc = subprocess.run(
        ["node", "--import", str(ROOT / "tests" / "panel" / "dom_shim.mjs"), "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "NODE_COPY_AND_COVER_OK" in proc.stdout
