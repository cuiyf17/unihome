"""Tests for r63: Cloud Mesh key sync fixes, model-aware PR#7 MiBeacon EIDs & CSG Shenzhen tariff (#111)."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
from pathlib import Path
import shutil
import struct
import subprocess
from types import SimpleNamespace
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESCCM
import pytest

from custom_components.unihome.core.cloud import CloudAccountManager
from custom_components.unihome.ecosystems.sgcc_hub import SgccHub
from custom_components.unihome.runtime import UniHomeRuntime
from custom_components.unihome.ws.ecosystems import _handle_esphome_proxy_or_mesh
from unihome.ble import BleAdapter, BleKeyInfo, BleSettings, KeyProvider
from unihome.ble.catalog import default_ble_lock_entities
from unihome.ble.objects import PROPS, decode_object
from unihome.core.bus import EVENT, PROP, EventBus
from unihome.platforms.sgcc import (
    GD_RESIDENT_WINTER,
    PRESETS,
    SZ_RESIDENT_SUMMER,
    SZ_RESIDENT_WINTER,
    CSGApi,
    calibrate,
    daily_costs,
    month_status,
    parse_daily_rows,
    select_tariff,
)
from unihome.transports.cloud import OAuthApi
from unihome.transports.cloud.api import infer_device_protocol
from unihome.transports.esphome_mesh.state import MeshStateStore
from unihome.transports.esphome_mesh.transport import EspHomeMeshTransport

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def hass(tmp_path: Path) -> Any:
    return SimpleNamespace(
        config=SimpleNamespace(path=lambda *parts: str(tmp_path.joinpath(*parts))),
        data={},
    )


class _MemStore:
    def __init__(self, mem: dict[str, Any], key: str) -> None:
        self._mem = mem
        self._key = key

    async def async_load(self) -> Any:
        return self._mem.get(self._key)

    async def async_save(self, data: Any) -> None:
        self._mem[self._key] = json.loads(json.dumps(data))

    async def async_remove(self) -> None:
        self._mem.pop(self._key, None)


class _DictKeyProvider(KeyProvider):
    def __init__(self, entries: dict[str, BleKeyInfo]) -> None:
        self._entries = {k.upper(): v for k, v in entries.items()}

    def lookup(self, mac: str) -> BleKeyInfo | None:
        return self._entries.get(mac.upper())


def _encrypt_mibeacon_v5(
    *,
    mac: str,
    pid: int,
    cnt: int,
    ext_cnt: tuple[int, int, int],
    bindkey: bytes,
    objects: bytes,
) -> bytes:
    # version=5 (0x5000) | encrypted (0x0008) | has_mac (0x0010) | has_obj (0x0040)
    fctrl = 0x5058
    mac_le = bytes.fromhex(mac.replace(":", ""))[::-1]
    nonce = struct.pack("<6sHBBBB", mac_le, pid, cnt & 0xFF, ext_cnt[0], ext_cnt[1], ext_cnt[2])
    ct = AESCCM(bindkey, tag_length=4).encrypt(nonce, objects, b"\x11")
    return struct.pack("<HHB", fctrl, pid, cnt & 0xFF) + mac_le + ct[:-4] + bytes(ext_cnt) + ct[-4:]


# ---------------------------------------------------------------------------
# 1. Cloud BLE Mesh Key Sync fixes
# ---------------------------------------------------------------------------


def test_pid_21_inferred_as_mesh() -> None:
    assert infer_device_protocol("100999888", urn="", model="linp.switch.sw1b2", pid=21) == "mesh"
    assert infer_device_protocol("100999889", urn="", model="unknown.mesh", pid="21") == "mesh"


@pytest.mark.asyncio
async def test_cloud_mesh_sync_unwraps_nested_ctl_dicts_and_hydrates_transport(
    hass,
    tmp_path: Path,
) -> None:
    net_hex = "11" * 16
    app_hex = "22" * 16
    sec_net = "33" * 16
    sec_app = "44" * 16
    dev_hex = "55" * 16
    calls: list[str] = []

    class _NestedMeshApi:
        style = "legacy"

        async def blemesh_ctl_info(self) -> dict[str, Any]:
            calls.append("ctl_info")
            return {
                "primary_netkey": {"id": 0, "key": net_hex, "iv_index": "0000012a"},
                "ctl_appkey": {"id": 0, "key": app_hex, "bind_id": 0},
                "net_keys": [{"id": 1, "key": sec_net, "iv_index": "0x0000012b"}],
                "app_keys": [{"id": 2, "key": sec_app, "bind_id": 1}],
            }

        async def blemesh_query_dev(self, did: str) -> dict[str, Any]:
            calls.append(f"query_dev:{did}")
            return {
                "did": did,
                "pdid": 9527,
                "mac": "AA:BB:CC:11:22:33",
                "pri_address": 0x0018,
                "dev_key": {"key": dev_hex},
                "appkey_id_list": [{"netkey_id": 1, "appkey_id": 2}],
            }

        async def blemesh_query_model(self, pdid: int) -> dict[str, Any]:
            calls.append(f"query_model:{pdid}")
            return {"elements": [{"index": 0}, {"index": 1}]}

    mem: dict[str, Any] = {}
    acc = CloudAccountManager(hass, store_factory=lambda k: _MemStore(mem, k), restore=None)
    acc.api = _NestedMeshApi()
    acc.data = {
        "region": "cn",
        "auth_style": "legacy",
        "devices": [{"did": "9001", "model": "linp.switch.db2", "pid": 21}],
        "bindkeys": {},
    }

    res = await acc.async_sync_ble_mesh_keys()
    assert res == {"ok": True, "count": 1, "dids": ["9001"]}
    keys = acc.ble_mesh_keys()["9001"]
    assert keys["net_key"] == sec_net
    assert keys["app_key"] == sec_app
    assert keys["dev_key"] == dev_hex
    assert keys["iv_index"] == 0x12A
    assert keys["pri_address"] == 0x0018
    assert keys["ele_num"] == 2
    assert "network_id" in keys
    assert calls[0] == "ctl_info"

    tr = EspHomeMeshTransport(
        EventBus(),
        MeshStateStore(tmp_path / "mesh_state.json", auto_load=False),
        key_provider=acc,
    )
    assert tr.sync_keys(persist=False) is True
    assert tr.state.keys_ready is True
    assert tr.state.net_key == bytes.fromhex(sec_net)
    assert tr.state.app_key == bytes.fromhex(sec_app)
    assert tr.state.devices["9001"].dev_key == bytes.fromhex(dev_hex)


@pytest.mark.asyncio
async def test_cloud_mesh_sync_recovers_legacy_corrupt_dict_and_family_only_keys(
    hass,
    tmp_path: Path,
) -> None:
    net_hex = "aa" * 16
    app_hex = "bb" * 16

    class _FamilyOnlyApi:
        style = "legacy"

        async def blemesh_ctl_info(self) -> dict[str, Any]:
            return {
                "primary_netkey": {"id": 0, "key": net_hex},
                "ctl_appkey": {"id": 0, "key": app_hex},
                "iv_index": "0x00000010",
            }

        async def blemesh_query_dev(self, _did: str) -> dict[str, Any]:
            return {}

    mem: dict[str, Any] = {}
    acc = CloudAccountManager(hass, store_factory=lambda k: _MemStore(mem, k), restore=None)
    # 1. Corrupt pre-v0.4.10 stored mapping fields self-heal on read
    acc.data = {
        "region": "cn",
        "devices": [],
        "ble_mesh_keys": {
            "__legacy_corrupt__": {
                "net_key": {"id": 0, "key": net_hex},
                "app_key": {"id": 0, "key": app_hex},
            }
        },
    }
    healed = acc.ble_mesh_keys()["__legacy_corrupt__"]
    assert healed["net_key"] == net_hex
    assert healed["app_key"] == app_hex
    assert "network_id" in healed

    # 2. Fresh sync with 0 Mesh devices still caches __family__ keys for provisioning
    acc.data = {"region": "cn", "devices": [{"did": "wifi.1", "model": "xiaomi.light.lamp", "ip": "1.2.3.4"}], "bindkeys": {}}
    acc.api = _FamilyOnlyApi()
    res = await acc.async_sync_ble_mesh_keys()
    assert res == {"ok": True, "count": 0, "dids": []}
    fam = acc.ble_mesh_keys()["__family__"]
    assert fam["net_key"] == net_hex and fam["app_key"] == app_hex and fam["iv_index"] == 16

    tr = EspHomeMeshTransport(
        EventBus(),
        MeshStateStore(tmp_path / "fam_state.json", auto_load=False),
        key_provider=acc,
    )
    assert tr.sync_keys(persist=False) is True
    assert tr.state.keys_ready is True
    assert "__family__" not in tr.state.devices


@pytest.mark.asyncio
async def test_cloud_mesh_sync_oauth_reports_oauth_requires_qr_without_marking_auth_dead(
    hass,
    tmp_path: Path,
) -> None:
    auth_errors: list[Any] = []

    class _OAuthDeniedApi:
        style = "oauth"

        async def blemesh_ctl_info(self) -> Any:
            from unihome.transports.cloud.api import AuthError

            raise AuthError("OAuth rejected /v2/blemesh/ctl_info")

        async def blemesh_query_dev(self, _did: str) -> Any:
            return {}

    assert isinstance(OAuthApi, type)
    mem: dict[str, Any] = {}
    acc = CloudAccountManager(hass, store_factory=lambda k: _MemStore(mem, k), restore=None)
    acc.on_auth_error = auth_errors.append
    acc.api = _OAuthDeniedApi()
    acc.data = {
        "region": "cn",
        "auth_style": "oauth",
        "devices": [{"did": "8001", "model": "xiaomi.light.ceil", "protocol": "mesh"}],
        "bindkeys": {},
    }

    res = await acc.async_sync_ble_mesh_keys()
    assert res == {"ok": False, "reason": "oauth_requires_qr", "count": 0, "dids": []}
    assert acc.auth_failed is False
    assert auth_errors == []

    # Verify ws/ecosystems returns actionable reason="oauth_requires_qr" & auth_style="oauth"
    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt.hass = hass
    rt.entry = None
    rt.stack = None
    rt.mesh_pool = None
    rt._router_ble = None
    rt.option = lambda _k, d=None: d
    rt.account = acc
    sent: list[dict[str, Any]] = []
    conn = SimpleNamespace(
        send_result=lambda _id, r: sent.append(r),
        send_error=lambda _id, code, msg: sent.append({"error": code, "message": msg}),
    )
    ok = await _handle_esphome_proxy_or_mesh(
        hass,
        conn,
        {"id": 9, "type": "unihome/ecosystems", "action": "mesh_sync_keys"},
        rt,
        "mesh_sync_keys",
    )
    assert ok is True
    assert sent[0]["keys_ready"] is False
    assert sent[0]["reason"] == "oauth_requires_qr"
    assert sent[0]["auth_style"] == "oauth"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_ecosystems_view_mesh_sync_keys_reason_messages() -> None:
    fe = ROOT / "custom_components" / "unihome" / "frontend"
    shim = ROOT / "tests" / "panel" / "dom_shim.mjs"
    script = f"""
import assert from "node:assert/strict";
const Eco = await import("{fe.as_uri()}/ecosystems-view.js");
const cases = [
  ["oauth_requires_qr", "扫码登录"],
  ["not_logged_in", "登录小米账号"],
  ["transport_disabled", "ESPHome Mesh 传输已关闭"],
  ["no_mesh_keys", "未返回可用 Mesh 密钥"],
];
for (const [reason, expectText] of cases) {{
  const toasts = [];
  const panel = {{
    _effLang: () => "zh",
    _busy: new Set(),
    _ws: async (_t, _p) => ({{ ok: true, keys_ready: false, reason, auth_style: reason === "oauth_requires_qr" ? "oauth" : "legacy", mesh_pool: {{ keys_ready: false }} }}),
    _toast: (m) => toasts.push(m),
    _s: {{ eco: {{ mesh_pool: {{}} }}, _lazy: {{ ecosystems: {{}} }} }},
    _render: () => {{}},
  }};
  await Eco.handleAction({{ fn: "mp_sync_keys", ds: {{}}, panel, WS: {{ ECOSYSTEMS: "u/e", ESPHOME_ACTION: "u/ea", ECOSYSTEM_ACTION: "u/ec" }} }});
  assert.ok(toasts[0]?.includes(expectText), `${{reason}} -> ${{toasts[0]}}`);
}}
// Family-key ready without device count
const famToasts = [];
await Eco.handleAction({{
  fn: "mp_sync_keys",
  ds: {{}},
  panel: {{
    _effLang: () => "zh",
    _busy: new Set(),
    _ws: async () => ({{ ok: true, keys_ready: true, key_count: 0, mesh_device_count: 0, candidate_count: 1, channel: "gatt", mesh_pool: {{ keys_ready: true }} }}),
    _toast: (m) => famToasts.push(m),
    _s: {{ eco: {{ mesh_pool: {{}} }}, _lazy: {{ ecosystems: {{}} }} }},
    _render: () => {{}},
  }},
  WS: {{ ECOSYSTEMS: "u/e", ESPHOME_ACTION: "u/ea", ECOSYSTEM_ACTION: "u/ec" }},
}});
assert.ok(famToasts[0].includes("家族密钥"), famToasts[0]);
console.log("ECO_SYNC_MSG_OK");
"""
    proc = subprocess.run(
        ["node", "--import", str(shim), "--input-type=module", "-e", script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"{proc.stderr}\n{proc.stdout}"


# ---------------------------------------------------------------------------
# 2. Clean-Room PR #7 Rewrite: Model-Aware MIoT Lock, Linptech HS1BB2/ES5B & Battery EIDs
# ---------------------------------------------------------------------------


def _kv_props(eid: int, data: bytes, *, model: str = "") -> dict[str, Any]:
    return {r.key: r.value for r in decode_object(eid, data, model=model) if r.kind == "prop"}


def _events(eid: int, data: bytes, *, model: str = "") -> list[tuple[str, Any]]:
    return [(r.key, r.value) for r in decode_object(eid, data, model=model) if r.kind == "event"]


def test_pr7_model_aware_miot_lock_linptech_and_extended_battery_eids() -> None:
    ts = 1_750_000_000

    # 1) 0x4A14 across Lumi (<HIBBB), Xiaomi V2 (<BHIBB), Loock (<BBBHI), 4cs (<BBBHI)
    lumi_unlock = struct.pack("<HIBBB", 5, ts, 2, 2, 2)  # unlock_outside, fingerprint, outdoor
    assert _kv_props(0x4A14, lumi_unlock, model="lumi.lock.mcn008") == {
        "lock_position": "outdoor",
        "locked": False,
    }
    assert _events(0x4A14, lumi_unlock, model="lumi.lock.mcn008")[0][1]["action"] == "unlock_outside"

    s20_away = struct.pack("<BHIBB", 11, 2, ts, 2, 7)  # v2: action=7 away_mode_on
    assert _kv_props(0x4A14, s20_away, model="xiaomi.lock.s20pro") == {
        "lock_position": "outdoor",
        "armed": True,
    }
    assert _events(0x4A14, s20_away, model="xiaomi.lock.s20pro")[0][1]["action"] == "away_mode_on"

    # Cross-offset collision regression: <BBBHI valid ts & enums beats invalid byte shift
    loock_unlock_in = struct.pack("<BBBHI", 1, 3, 2, 42, ts)
    evs_loock = _events(0x4A14, loock_unlock_in, model="loock.lock.v2203")
    assert evs_loock[0][1] == {
        "action": "unlock_inside",
        "method": "password",
        "key_id": "42",
        "device_time": ts,
        "position": "indoor",
    }

    cs4_remote = struct.pack("<BBBHI", 2, 15, 2, 8, ts)
    assert _events(0x4A14, cs4_remote, model="xiaomi.lock.4cs")[0][1]["method"] == "remote"

    # 2) 0x4E14 service-3 lock event (OMS <HBBBI + fallback to 0x4A14)
    oms_ev = struct.pack("<HBBBI", 7, 2, 2, 2, ts)
    assert _events(0x4E14, oms_ev, model="oms.lock.dl01")[0][1]["action"] == "unlock_outside"
    assert _events(0x4E14, lumi_unlock)[0][1]["action"] == "unlock_outside"

    # 3) 0x4A07 / 0x4E07 exceptions (Standard vs Xiaomi V2 vs OMS)
    assert _kv_props(0x4A07, struct.pack("<BI", 9, ts), model="xiaomi.lock.s20pro") == {
        "lock_error": "door_left_open",
        "door_open": True,
        "door_left_open": True,
    }
    assert _kv_props(0x4A07, struct.pack("<BI", 23, ts), model="xiaomi.lock.s20pro") == {
        "lock_error": "lithium_battery_temp_normal",
    }
    assert _kv_props(0x4A07, struct.pack("<IB", ts, 25), model="lumi.lock.mcn008") == {
        "lock_error": "door_forced_open",
        "tamper": True,
    }
    assert _kv_props(0x4E07, struct.pack("<BI", 24, ts), model="oms.lock.dl01") == {
        "lock_error": "door_left_open",
        "door_open": True,
        "door_left_open": True,
    }

    # 4) 0x4C15 / 0x5015 door state disambiguation
    assert _kv_props(0x4C15, b"\x01")["locked"] is True
    assert _kv_props(0x5015, b"\x02")["locked"] is False
    assert _kv_props(0x4C15, b"\x03", model="xiaomi.lock.s20pro")["door_stuck"] is False
    assert _kv_props(0x4C15, b"\x03")["door_left_open"] is True
    assert _kv_props(0x4C15, bytes([20]), model="loock.lock.v2203")["locked"] is True
    assert _kv_props(0x4C15, bytes([20]), model="xiaomi.lock.s20pro")["door_stuck"] is True

    # 5) Doorbell 0x5606/0x5A06/0x5E06
    for db_eid in (0x5606, 0x5A06, 0x5E06):
        assert _events(db_eid, b"\x01") == [("action", {"action": "doorbell"})]

    # 6) Extended battery & low battery EIDs
    for bat_eid in (0x5403, 0x5803, 0x5C03, 0x6003):
        assert _kv_props(bat_eid, b"\x48") == {"battery": 72}
    for low_eid in (0x5201, 0x5601, 0x5A01, 0x5E01):
        assert _kv_props(low_eid, b"\x00") == {"battery_low": True}

    # 7) Linptech HS1BB2 & ES5B EIDs + strict length/sanity guard
    assert _kv_props(0x4835, struct.pack("<H", 300)) == {"no_motion_seconds": 18000, "motion": False}
    assert _kv_props(0x4835, b"\x00") == {"no_motion_seconds": 0, "motion": True}
    assert _kv_props(0x4851, struct.pack("<H", 400)) == {"has_someone_minutes": 400, "motion": True}
    assert _kv_props(0x4852, struct.pack("<I", 500)) == {"no_one_minutes": 500, "motion": False}
    assert _kv_props(0x4835, struct.pack("<I", 200_000)) == {}
    assert _kv_props(0x4851, b"\x01\x02\x03") == {}
    assert _events(0x4A1C, b"") == [("action", {"action": "device_reset"})]
    assert _events(0x5661, b"\x01") == [("action", {"action": "off_light_leave"})]
    assert _events(0x5661, b"") == []


def test_pr7_end_to_end_ble_adapter_v5_aesccm_and_lock_entities() -> None:
    mac = "AA:BB:CC:DD:EE:01"
    bindkey = bytes.fromhex("00112233445566778899aabbccddeeff")
    ts = 1_750_000_123
    objs = (
        struct.pack("<HB", 0x4A14, 9) + struct.pack("<BHIBB", 5, 9, ts, 1, 2)
        + struct.pack("<HBB", 0x5C03, 1, 64)
        + struct.pack("<HBB", 0x5A01, 1, 0)
    )
    frame = _encrypt_mibeacon_v5(mac=mac, pid=12345, cnt=1, ext_cnt=(1, 0, 0), bindkey=bindkey, objects=objs)

    bus = EventBus()
    props_seen: list[tuple[tuple[int, int], Any]] = []
    events_seen: list[tuple[tuple[int, int], dict[str, Any]]] = []
    bus.subscribe(PROP, lambda pv: props_seen.append(((pv.key.siid, pv.key.piid), pv.value)))
    bus.subscribe(EVENT, lambda ev: events_seen.append(((ev.siid, ev.eiid), ev.args)))

    kp = _DictKeyProvider({mac: BleKeyInfo(did="lock.s20", mac=mac, bindkey=bindkey, model="xiaomi.lock.s20pro")})
    adapter = BleAdapter(bus, kp, BleSettings(enabled=True, catalog=False))
    n = adapter.ingest_mibeacon(frame, rssi=-50, fallback_mac=mac)
    assert n > 0
    prop_map = dict(props_seen)
    assert prop_map[PROPS["lock_action"]] == "unlock_inside"
    assert prop_map[PROPS["lock_method"]] == "key"
    assert prop_map[PROPS["lock_key_id"]] == "9"
    assert prop_map[PROPS["lock_position"]] == "indoor"
    assert prop_map[PROPS["locked"]] is False
    assert prop_map[PROPS["battery"]] == 64
    assert prop_map[PROPS["battery_low"]] is True
    assert events_seen[0][0] == (7, 1)

    descs = {d.key: d for d in default_ble_lock_entities()}
    assert {"lock_position", "lock_error", "battery_low"} <= set(descs)


# ---------------------------------------------------------------------------
# 3. Issue #111: Shenzhen CSG 0.6628 tariff, base calibration & live ladder sync
# ---------------------------------------------------------------------------


def test_issue111_shenzhen_csg_tariff_preset_and_non_tou_calibration() -> None:
    sz_summer = select_tariff({"province": "csg_090000", "org_name": "南方电网 · 深圳"}, [{"month": "2026-07"}])
    assert sz_summer is SZ_RESIDENT_SUMMER
    assert sz_summer.tier_prices == (0.6628, 0.7128, 0.9628)

    sz_winter = select_tariff({"province": "csg_090000", "org_name": "南方电网 · 深圳"}, [{"month": "2026-12"}])
    assert sz_winter is SZ_RESIDENT_WINTER
    assert sz_winter.tier_prices == (0.6628, 0.7128, 0.9628)
    assert "sz_resident_summer" in PRESETS and "sz_resident_winter" in PRESETS

    # Guangdong non-Shenzhen still picks 0.589 preset
    gd_w = select_tariff({"province": "csg_030000", "org_name": "南方电网 · 广东"}, [{"month": "2026-12"}])
    assert gd_w.tier_prices[0] == 0.589

    # Base-offset calibration corrects mismatched 0.589 -> ~0.6628 from full monthly bill even without TOU columns
    daily = [{"date": f"2026-11-{d:02d}", "total_usage": 5.0} for d in range(1, 31)]  # 150 kWh
    months = [{"month": "2026-11", "total_usage": 150.0, "total_charge": round(150.0 * 0.6628, 2)}]
    calibrated, rep = calibrate(GD_RESIDENT_WINTER, daily, months)
    assert calibrated.tier_prices[0] == pytest.approx(0.6628, abs=0.0005)
    assert rep["max_residual"] <= 0.1


def test_issue111_csg_live_charge_detail_client_and_hub_sync(hass, tmp_path: Path) -> None:
    today = dt.date.today()
    yday = today - dt.timedelta(days=1)
    ym_str = yday.strftime("%Y-%m")
    day_str = yday.isoformat()

    class _Resp:
        def __init__(self, body: dict[str, Any]) -> None:
            self._raw = json.dumps(body).encode("utf-8")
            self.headers = {"x-auth-token": "tok_sz"}

        def read(self) -> bytes:
            return self._raw

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    class _SzOpener:
        def open(self, req, timeout: float = 0):  # noqa: ARG002
            path = req.full_url.split("/ucs/ma/", 1)[1]
            if path == "zt/user/getUserInfo":
                return _Resp({"sta": "00", "data": {"custNumber": "cust_sz"}})
            if path == "zt/eleCustNumber/queryBindEleUsers":
                return _Resp({
                    "sta": "00",
                    "data": [{
                        "areaCode": "090000",
                        "bindingId": "bind_sz",
                        "eleCustNumber": "090000123456",
                        "orgName": "深圳供电局",
                    }],
                })
            if path == "zt/charge/queryMeteringPoint":
                return _Resp({"sta": "00", "data": [{"meteringPointId": "mp_sz", "meteringPointNumber": "1"}]})
            if path == "zt/charge/queryUserAccountNumberSurplus":
                return _Resp({"sta": "00", "data": [{"balance": "320.50", "arrears": "0"}]})
            if path == "zt/charge/getAnalyzeFeeDetails":
                return _Resp({"sta": "00", "data": {"electricAndChargeList": []}})
            if path == "zt/charge/queryDayElectricByMPoint":
                req_obj = json.loads(req.data.decode("utf-8"))
                if req_obj.get("yearMonth") == yday.strftime("%Y%m"):
                    return _Resp({"sta": "00", "data": {"result": [{"date": day_str, "power": "10.0"}]}})
                return _Resp({"sta": "00", "data": {"result": []}})
            if path == "zt/charge/queryDayElectricChargeByMPoint":
                return _Resp({
                    "sta": "00",
                    "data": {
                        "totalElectricity": "13.26",
                        "totalPower": "20.0",
                        "ladderEle": 1,
                        "ladderEleSurplus": "180.0",
                        "ladderEleTariff": "0.6628",
                        "result": [
                            {"date": day_str, "power": "10.0", "charge": "6.628"},
                        ],
                    },
                })
            raise AssertionError(f"unexpected path {path}")

    api = CSGApi(auth_token="tok_sz", opener=_SzOpener())
    cfg = {"enabled": True, "provider": "csg", "auth_token": "tok_sz"}
    hub = SgccHub(
        hass,
        SimpleNamespace(option=lambda k: cfg if k == "sgcc" else {}),
        data_dir=tmp_path,
        api_factory=lambda **_kw: api,
        stats_importer=lambda _h, _m, _r: None,
    )
    asyncio.run(hub.async_sync(force=True))
    recs = hub.account_records()
    uid = next(iter(recs))
    rec = recs[uid]
    ms = rec["month"]
    assert ms["month"] == ym_str
    assert ms["cost"] == pytest.approx(13.26, abs=0.01)
    assert ms["tier_name"] == "第一档"
    assert ms["to_next_tier"] == 180.0
    assert ms["prices"]["平"] == pytest.approx(0.6628, abs=0.0001)

    parsed_day = parse_daily_rows([{"day": day_str, "dayElePq": "10.0", "dayEleCost": 6.628}])
    costs = daily_costs(SZ_RESIDENT_WINTER, parsed_day, [])
    assert costs[0]["estimated"] is False
    assert costs[0]["cost"] == pytest.approx(6.628, abs=0.001)
    ms_direct = month_status(SZ_RESIDENT_WINTER, parsed_day, today=yday, meta={"csg_ladder": {"month": ym_str, "tier": 2, "tariff": 0.7128, "remaining_kwh": 120.5}})
    assert ms_direct["tier_name"] == "第二档"
    assert ms_direct["to_next_tier"] == 120.5
    assert ms_direct["prices"]["平"] == 0.7128
    asyncio.run(hub.async_close())


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_energy_view_renders_shenzhen_csg_tariffs() -> None:
    fe = ROOT / "custom_components" / "unihome" / "frontend"
    shim = ROOT / "tests" / "panel" / "dom_shim.mjs"
    script = f"""
import assert from "node:assert/strict";
const Eng = await import("{fe.as_uri()}/energy-view.js");
const html = Eng.render({{
  data: {{ provider: "csg", enabled: true, has_token: true, accounts: [] }},
  busy: new Set(),
  icon: (n) => `<i data-i="${{n}}"></i>`,
  lang: "zh",
  draft: {{ provider: "csg" }},
}});
assert.ok(html.includes("sz_resident_summer"), "renders Shenzhen summer option");
assert.ok(html.includes("sz_resident_winter"), "renders Shenzhen winter option");
console.log("SZ_ENERGY_UI_OK");
"""
    proc = subprocess.run(
        ["node", "--import", str(shim), "--input-type=module", "-e", script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"{proc.stderr}\n{proc.stdout}"
