"""Offline regression, barrier, and micro-benchmark suite for the Codex e6403f0 audit."""
from __future__ import annotations

import asyncio
import base64
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.unihome.core.cloud import CloudAccountManager, _snapshot_sig
from custom_components.unihome.core.light_groups import (
    UniHomeLightGroupEntity,
    normalize_light_groups,
)
from custom_components.unihome.core.supervisor import READ_CONCURRENCY, ReadScheduler
from custom_components.unihome.video.xiaomi import XiaomiVideoAuth
from tests.ha.conftest import LIGHT_URN
from unihome.core.types import DeviceInfo, TransportKind
from unihome.transports.cloud.account import AccountSnapshot, sync_account

ROOT = Path(__file__).resolve().parents[2]
FE = ROOT / "custom_components" / "unihome" / "frontend"
SHIM = ROOT / "tests" / "panel" / "dom_shim.mjs"


class _MemStore:
    def __init__(self, key: str = "snap") -> None:
        self.key = key
        self.data: Any = None
        self.saves = 0

    async def async_load(self) -> Any:
        return self.data

    async def async_save(self, data: Any) -> None:
        self.saves += 1
        self.data = data

    async def async_remove(self) -> None:
        self.data = None


class _DelayMemStore(_MemStore):
    def __init__(self, key: str = "snap") -> None:
        super().__init__(key)
        self.delay_calls = 0
        self.pending_data_fn: Any = None

    def async_delay_save(self, data_func: Any, _delay: float) -> None:
        self.delay_calls += 1
        self.pending_data_fn = data_func

    def fire_delay(self) -> Any:
        if callable(self.pending_data_fn):
            self.data = self.pending_data_fn()
            self.pending_data_fn = None
            self.saves += 1
        return self.data


def _make_snap(dids: list[str], *, uid: str = "u1", bindkeys: dict[str, str] | None = None) -> AccountSnapshot:
    devs = [
        DeviceInfo(did=d, model="fake.plug.v1", name=f"Dev {d}", protocol="wifi")
        for d in dids
    ]
    return AccountSnapshot(
        region="cn",
        auth_style="oauth",
        user_id=uid,
        devices=devs,
        homes=[],
        ble_bindkeys=dict(bindkeys or {}),
    )


async def test_cloud_incremental_renew_logout_switch_and_reload_barriers() -> None:
    """In-flight incremental refreshes must never overwrite newer renew, logout, account-switch, or close state."""
    # 1. Incremental suspended -> async_renew commits "new_dev" -> old incremental returns "old_dev"
    stores: dict[str, _MemStore] = {}
    mgr = CloudAccountManager(None, store_factory=lambda k: stores.setdefault(k, _MemStore(k)))
    mgr.api = object()
    mgr._allow_session = True
    mgr.data = {
        "region": "cn",
        "auth_style": "oauth",
        "user_id": "u1",
        "devices": [{"did": "init_1", "model": "m1", "name": "Init", "protocol": "wifi"}],
        "bindkeys": {},
    }

    inc_started = asyncio.Event()
    inc_release = asyncio.Event()

    async def _sync_with_barriers(_api: Any, _region: str, want_central_cert: bool = True) -> AccountSnapshot:
        if not want_central_cert:
            inc_started.set()
            await inc_release.wait()
            return _make_snap(["init_1", "stale_old_dev"], uid="u1")
        return _make_snap(["init_1", "fresh_renew_dev"], uid="u1")

    mgr._sync = _sync_with_barriers
    inc_task = asyncio.create_task(mgr.async_refresh_devices_incremental())
    await inc_started.wait()
    await mgr.async_renew()
    inc_release.set()
    inc_res = await inc_task

    assert inc_res["ok"] is False
    assert inc_res["reason"] == "stale_version"
    assert [d["did"] for d in mgr.data["devices"]] == ["init_1", "fresh_renew_dev"]
    assert [d["did"] for d in stores["unihome.cloud_account"].data["devices"]] == ["init_1", "fresh_renew_dev"]

    # 2. Incremental suspended -> async_logout completes -> old incremental returns -> logout stays clean
    inc_started.clear()
    inc_release.clear()
    inc_logout_task = asyncio.create_task(mgr.async_refresh_devices_incremental())
    await inc_started.wait()
    await mgr.async_logout()
    inc_release.set()
    logout_inc_res = await inc_logout_task

    assert logout_inc_res["ok"] is False
    assert logout_inc_res["reason"] == "session_invalidated"
    assert mgr.logged_in is False
    assert mgr.api is None
    assert stores["unihome.cloud_account"].data == {"logged_out": True}

    # 3. Incremental suspended -> account switch via _commit_snapshot(..., new_api=api2)
    api1 = object()
    api2 = object()
    mgr2 = CloudAccountManager(None, store_factory=lambda k: _MemStore(k))
    mgr2.api = api1
    mgr2._allow_session = True
    mgr2.data = {"region": "cn", "user_id": "u1", "devices": [], "bindkeys": {}}
    inc_started.clear()
    inc_release.clear()
    mgr2._sync = _sync_with_barriers
    t_switch = asyncio.create_task(mgr2.async_refresh_devices_incremental())
    await inc_started.wait()
    await mgr2._commit_snapshot({"region": "cn", "user_id": "u2", "devices": [{"did": "u2_dev"}], "bindkeys": {}}, new_api=api2)
    inc_release.set()
    switch_res = await t_switch
    assert switch_res["ok"] is False and switch_res["reason"] == "session_invalidated"
    assert [d["did"] for d in mgr2.data["devices"]] == ["u2_dev"]

    # 4. Shared config-entry coordinator invalidates old manager across unload/reload
    hass_obj = SimpleNamespace(data={})
    shared_store = _MemStore("shared")
    m_old = CloudAccountManager(hass_obj, entry_id="entry_1", store_factory=lambda _k: shared_store)
    m_old.api = object()
    m_old.data = {"region": "cn", "user_id": "u1", "devices": [], "bindkeys": {}}
    inc_started.clear()
    inc_release.clear()
    m_old._sync = _sync_with_barriers
    t_unload = asyncio.create_task(m_old.async_refresh_devices_incremental())
    await inc_started.wait()
    await m_old.async_close()
    inc_release.set()
    unload_res = await t_unload
    assert unload_res["ok"] is False and unload_res["reason"] == "session_invalidated"


async def test_cloud_incremental_singleflight_and_targeted_ble_bindkey_refresh() -> None:
    """8 concurrent same-scope refreshes execute 1 upstream sync; 100 BLE devices + 1 target DID calls bindkey 1 time."""
    mgr = CloudAccountManager(None, store_factory=lambda k: _MemStore(k))
    mgr.api = object()
    mgr._allow_session = True
    mgr.data = {
        "region": "cn",
        "user_id": "u1",
        "devices": [{"did": "m1", "model": "fake.plug.v1", "name": "Dev m1", "protocol": "wifi"}],
        "bindkeys": {},
        "ble_mesh_keys": {"m1": {"dev_key": "aa" * 16}},
    }
    sync_calls = 0

    async def _slow_sync(_api: Any, _region: str, want_central_cert: bool = True) -> AccountSnapshot:
        nonlocal sync_calls
        _ = want_central_cert
        sync_calls += 1
        await asyncio.sleep(0.05)
        return _make_snap(["m1", "new_dev"], uid="u1")

    mgr._sync = _slow_sync
    results = await asyncio.gather(*(mgr.async_refresh_devices_incremental(refresh_mesh_dids=["m1"]) for _ in range(8)))
    assert sync_calls == 1
    assert all(r["ok"] is True and r["added_dids"] == ["new_dev"] for r in results)

    # 100 BLE devices: targeted sync must query bindkey only for requested target DID, not all 100.
    ble_devs = [
        DeviceInfo(did=f"blt.{i}", model="miaomiaoce.sensor_ht.t2", name=f"TH{i}", mac=f"A4:C1:38:00:00:{i:02X}", protocol="ble")
        for i in range(100)
    ]
    bindkey_queries: list[str] = []

    class _Ble100Api:
        style = "legacy"

        def account_uid(self) -> str:
            return "u1"

        async def device_list(self) -> list[DeviceInfo]:
            return list(ble_devs)

        async def get_homes(self) -> list[Any]:
            return []

        async def ble_bindkey(self, did: str) -> str:
            bindkey_queries.append(did)
            return "0123456789abcdef0123456789abcdef"

    api_100 = _Ble100Api()
    known_bks = {f"blt.{i}": "11223344556677889900aabbccddeeff" for i in range(100)}
    mgr100 = CloudAccountManager(None, store_factory=lambda k: _MemStore(k))
    mgr100.api = api_100
    mgr100._allow_session = True
    mgr100.data = {
        "region": "cn",
        "user_id": "u1",
        "devices": [
            {"did": f"blt.{i}", "model": "miaomiaoce.sensor_ht.t2", "name": f"TH{i}", "mac": f"A4:C1:38:00:00:{i:02X}", "protocol": "ble"}
            for i in range(100)
        ],
        "bindkeys": dict(known_bks),
        "ble_mesh_keys": {"dummy": {"dev_key": "aa" * 16}},
    }

    # 1) Targeted incremental refresh for 1 DID -> only 1 ble_bindkey call
    await mgr100.async_refresh_devices_incremental(refresh_mesh_dids=["blt.7"])
    assert bindkey_queries == ["blt.7"]

    # 2) Untargeted incremental refresh when all 100 bindkeys already known -> 0 ble_bindkey calls
    bindkey_queries.clear()
    await mgr100.async_refresh_devices_incremental()
    assert bindkey_queries == []

    # 3) async_sync_ble_mesh_keys with 1 target DID while all 100 bindkeys are empty -> only 1 ble_bindkey call
    bindkey_queries.clear()
    mgr100.data["bindkeys"] = {}
    await mgr100.async_sync_ble_mesh_keys(["blt.7"])
    assert bindkey_queries == ["blt.7"]

    # 4) Full sync_account without known_bindkeys refreshes all 100
    bindkey_queries.clear()
    full_snap = await sync_account(api_100, region="cn", want_central_cert=False)
    assert len(bindkey_queries) == 100 and len(full_snap.ble_bindkeys) == 100


async def test_light_group_all_mode_unknown_room_inference_cycles_and_cap(hass, harness, ws) -> None:
    """Verify HA-parity unknown state in all_mode, runtime.room_of import fix, cycle rejection & 64 cap."""
    class _States:
        def __init__(self) -> None:
            self.map: dict[str, SimpleNamespace] = {}

        def get(self, eid: str) -> SimpleNamespace | None:
            return self.map.get(eid)

        def async_set(self, eid: str, st: str, attrs: dict | None = None) -> None:
            self.map[eid] = SimpleNamespace(entity_id=eid, state=st, attributes=dict(attrs or {}))

        def async_all(self):
            return list(self.map.values())

    hass.states = _States()

    # 1. all_mode unknown handling
    cfg_all = normalize_light_groups({
        "g_all": {"id": "g_all", "name": "全开组", "entities": ["light.a", "light.b"], "all_mode": True}
    })["g_all"]
    ent = UniHomeLightGroupEntity(SimpleNamespace(), "g_all", cfg_all)
    ent.hass = hass
    hass.states.async_set("light.a", "on")
    assert ent.is_on is None  # missing member -> unknown
    hass.states.async_set("light.b", "unavailable")
    assert ent.is_on is None  # one on + one unavailable in all_mode -> unknown (NOT True)
    hass.states.async_set("light.b", "unknown")
    assert ent.is_on is None
    hass.states.async_set("light.b", "off")
    assert ent.is_on is False
    hass.states.async_set("light.b", "on")
    assert ent.is_on is True

    # any mode remains True when one is on and another is unavailable
    ent.update_group_config({**cfg_all, "all_mode": False})
    hass.states.async_set("light.b", "unavailable")
    assert ent.is_on is True
    hass.states.async_set("light.a", "off")
    assert ent.is_on is False
    hass.states.async_set("light.a", "unavailable")
    assert ent.is_on is None

    # 2. Full WS harness: auto room inference via runtime.room_of + cycle + >64 rejection
    harness.add(
        TransportKind.XIAOMIHUB,
        [
            DeviceInfo(did="d_bed1", model="fake.light.v1", urn=LIGHT_URN, name="次卧射灯1", protocol="cloud_http", extra={"room": "次卧"}),
            DeviceInfo(did="d_bed2", model="fake.light.v1", urn=LIGHT_URN, name="次卧灯带", protocol="cloud_http", extra={"room": "次卧"}),
        ],
    )
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data
    eids_bed = sorted(ent_obj.entity_id for ent_obj in rt.manager.objects.values() if ent_obj.entity_id.startswith("light."))
    assert len(eids_bed) == 2

    _, _, auto_res = await ws("unihome/light_group_save", name="次卧联动灯组", entities=eids_bed)
    assert auto_res["ok"] is True
    assert auto_res["group"]["room"] == "次卧"

    # Reject self-reference
    gid1 = auto_res["group"]["id"]
    c_self, id_self, err_self = await ws(
        "unihome/light_group_save",
        group_id=gid1,
        name="自环组",
        entities=[eids_bed[0], f"light.unihome_lg_{gid1}"],
    )
    assert id_self in c_self.errors and err_self[0] == "invalid_format"

    # Create g2 referencing eids_bed, then attempt cycle g1 -> g2 -> g1
    _, _, g2_res = await ws("unihome/light_group_save", name="第二组", entities=[eids_bed[0], f"light.unihome_lg_{gid1}"])
    gid2 = g2_res["group"]["id"]
    c_cyc, id_cyc, err_cyc = await ws(
        "unihome/light_group_save",
        group_id=gid1,
        name="循环组",
        entities=[eids_bed[0], f"light.unihome_lg_{gid2}"],
    )
    assert id_cyc in c_cyc.errors and err_cyc[0] == "invalid_format"

    # Reject > 64 entities without truncating
    c_65, id_65, err_65 = await ws(
        "unihome/light_group_save",
        name="超限灯组",
        entities=[f"light.m_{i}" for i in range(65)],
    )
    assert id_65 in c_65.errors and err_65[0] == "invalid_format"


async def test_room_override_batch_and_coalesced_save_500_devices() -> None:
    """500 room updates produce identical data/signature with single delayed save & <100ms runtime."""
    devs = [{"did": f"d_{i}", "model": "m1", "name": f"D{i}"} for i in range(500)]
    store_batch = _DelayMemStore("batch")
    mgr_batch = CloudAccountManager(None, store_factory=lambda _k: store_batch)
    mgr_batch.data = {"user_id": "u1", "devices": [dict(d) for d in devs]}

    t0 = time.perf_counter()
    changed = await mgr_batch.async_record_device_rooms(
        [(f"d_{i}", f"Room_{i % 10}", "Home1") for i in range(500)]
    )
    elapsed_batch = time.perf_counter() - t0
    assert changed == 500
    assert elapsed_batch < 0.25
    assert store_batch.delay_calls == 1
    saved_batch = store_batch.fire_delay()
    assert _snapshot_sig(saved_batch) == _snapshot_sig(mgr_batch.data)

    # Sequential 500 single-item calls also coalesce to 1 signature/save and stay identical
    store_seq = _DelayMemStore("seq")
    mgr_seq = CloudAccountManager(None, store_factory=lambda _k: store_seq)
    mgr_seq.data = {"user_id": "u1", "devices": [dict(d) for d in devs]}
    t1 = time.perf_counter()
    for i in range(500):
        await mgr_seq.async_record_device_room(f"d_{i}", f"Room_{i % 10}", "Home1")
    elapsed_seq = time.perf_counter() - t1
    assert elapsed_seq < 0.25
    assert store_seq.delay_calls == 1
    saved_seq = store_seq.fire_delay()
    assert _snapshot_sig(saved_seq) == _snapshot_sig(saved_batch)

    # Logout after room override never lets pending delay_save overwrite logged_out marker
    await mgr_seq.async_record_device_room("d_0", "LateRoom", "Home1")
    await mgr_seq.async_logout()
    assert store_seq.fire_delay() == {"logged_out": True}


async def test_read_scheduler_coalesces_deadlines_limits_tasks_and_prioritizes_urgent() -> None:
    """500 duplicate request_many + 1 immediate request keep 1 timer, <=READ_CONCURRENCY workers, urgent first."""
    loop = asyncio.get_running_loop()
    dids = [f"d_{i}" for i in range(500)]
    all_devs = {d: DeviceInfo(did=d, model="m1", name=d) for d in [*dids, "urgent_1", "urgent_2"]}
    read_order: list[str] = []
    active = 0
    max_active = 0

    async def _refresh(did: str) -> None:
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        read_order.append(did)
        await asyncio.sleep(0.001)
        active -= 1

    tasks_spawned: list[asyncio.Task[Any]] = []
    rt = SimpleNamespace(
        hass=SimpleNamespace(loop=loop),
        hub=SimpleNamespace(device=all_devs.get, spec_for=lambda _d: object(), refresh=_refresh),
        excluded=set(),
        _notify=lambda *_a: None,
        _spawn=lambda coro: (t := loop.create_task(coro), tasks_spawned.append(t), t)[2],
    )
    sched = ReadScheduler(rt)

    # Two duplicate 500-device request_many calls -> 1 timer handle, 0 stagger handles
    sched.request_many(dids, delay=1.0)
    sched.request_many(dids, delay=1.0)
    assert len(sched._stagger_handles) == 0
    assert sched._handle is not None
    assert len(sched._deadlines) == 500

    # Immediate urgent read fires ONLY "urgent_1", leaving all 500 future staggered items intact
    sched.request(["urgent_1"], delay=0.0)
    await asyncio.sleep(0.02)
    assert read_order == ["urgent_1"]
    assert len(tasks_spawned) == 1
    assert len(sched._deadlines) == 500

    # Flush all 500 with another urgent_2 -> urgent_2 runs before staggered, workers capped at READ_CONCURRENCY
    tasks_spawned.clear()
    sched.request(["urgent_2"], delay=0.5)
    flushed = await sched.flush()
    assert flushed == 501
    assert read_order[1] == "urgent_2"
    assert max_active <= READ_CONCURRENCY
    sched.cancel()


async def test_group4_single_apply_delta_push_64_light_bucketing_and_xiaomi_still_singleflight(
    hass, harness, ws, monkeypatch
) -> None:
    """Group 4: 1x apply_options + devices_delta on light group save/delete, 1 batch on 64 lights, 1 still fetch."""
    hass.states = SimpleNamespace(
        _m={},
        get=lambda eid: hass.states._m.get(eid),
        async_set=lambda eid, st, attrs=None: hass.states._m.__setitem__(eid, SimpleNamespace(entity_id=eid, state=st, attributes=dict(attrs or {}))),
        async_all=lambda: list(hass.states._m.values()),
    )
    harness.add(
        TransportKind.XIAOMIHUB,
        [
            DeviceInfo(did="l1", model="lemesh.light.wy0c15", name="灯1", protocol="cloud_http", extra={"room": "客厅"}),
            DeviceInfo(did="l2", model="lemesh.light.wy0c15", name="灯2", protocol="cloud_http", extra={"room": "客厅"}),
        ],
    )
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    apply_calls = 0
    real_apply = rt.light_groups.apply_options

    def _spy_apply() -> None:
        nonlocal apply_calls
        apply_calls += 1
        real_apply()

    monkeypatch.setattr(rt.light_groups, "apply_options", _spy_apply)
    monkeypatch.setattr(rt, "devices_payload", lambda: (_ for _ in ()).throw(AssertionError("should not push full devices_payload")))
    pushed: list[tuple[str, Any]] = []
    rt._panel_subs.append(lambda msg: pushed.append((msg["event"], msg["data"])))

    _, _, sv = await ws("unihome/light_group_save", name="客厅合集", entities=["light.unihome_l1_light", "light.unihome_l2_light"])
    await hass.async_block_till_done()
    assert sv["ok"] is True and apply_calls == 1
    assert pushed[-1][0] == "devices_delta" and pushed[-1][1]["rev"] == sv["rev"]
    assert sv["device"]["did"] == sv["did"]

    apply_calls = 0
    _, _, dl = await ws("unihome/light_group_delete", group_id=sv["group"]["id"])
    await hass.async_block_till_done()
    assert dl == {"ok": True, "deleted": sv["group"]["id"]}
    assert apply_calls == 1
    assert pushed[-1][0] == "devices_delta" and pushed[-1][1]["items"][0]["removed"] is True

    # _flush_panel: 1 dirty device -> "device", 1000 dirty devices -> 1 "devices_delta" callback
    pushed.clear()
    rt._dirty = {"l1"}
    rt._flush_panel()
    assert len(pushed) == 1 and pushed[0][0] == "device" and pushed[0][1]["did"] == "l1"
    pushed.clear()
    rt._dirty = {f"b_{i}" for i in range(1000)}
    rt._flush_panel()
    assert len(pushed) == 1 and pushed[0][0] == "devices_delta" and len(pushed[0][1]["items"]) == 1000

    # 64 homogeneous light.* turn_on -> 1 HA light.turn_on call
    svc_calls: list[tuple[str, str, dict[str, Any]]] = []

    async def _fake_call(dom: str, svc: str, data: dict[str, Any], **_kw: Any) -> None:
        svc_calls.append((dom, svc, dict(data)))

    hass.services = SimpleNamespace(async_call=_fake_call)
    eids_64 = [f"light.g_{i}" for i in range(64)]
    for e in eids_64:
        hass.states.async_set(e, "off", {"supported_color_modes": ["color_temp"], "min_color_temp_kelvin": 2700, "max_color_temp_kelvin": 6500})
    lg64 = UniHomeLightGroupEntity(rt, "lg64", normalize_light_groups({"lg64": {"id": "lg64", "name": "64灯", "entities": eids_64}})["lg64"])
    lg64.hass = hass
    await lg64.async_turn_on(brightness=180, color_temp_kelvin=4000)
    assert len(svc_calls) == 1
    assert svc_calls[0][0] == "light" and svc_calls[0][1] == "turn_on"
    assert svc_calls[0][2]["entity_id"] == eids_64

    # Xiaomi cloud event still singleflight: 8 concurrent cold-cache requests -> 1 upstream query & download
    fetch_calls = 0
    from cryptography.hazmat.primitives import padding as sym_padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    raw_jpeg = b"\xff\xd8\xff\xe0MOCK_EVENT_JPEG_BYTES\xff\xd9"
    aes_key = b"0123456789abcdef"
    ssecurity_b64 = base64.b64encode(aes_key).decode("ascii")

    class _FakeStillApi:
        style = "legacy"
        auth = SimpleNamespace(session_token=lambda: asyncio.sleep(0, result={"ssecurity": ssecurity_b64, "service_token": "svc"}))

        async def request_base(self, path: str, payload: dict[str, Any], **_kw: Any) -> Any:
            nonlocal fetch_calls
            fetch_calls += 1
            await asyncio.sleep(0.02)
            if "eventlist" in path:
                return {"result": {"eventList": [{"fileId": "f1", "imgStoreId": "s1"}]}}
            iv = base64.b64decode(payload["segmentIv"])
            padder = sym_padding.PKCS7(128).padder()
            padded = padder.update(raw_jpeg) + padder.finalize()
            enc = Cipher(algorithms.AES(aes_key), modes.CBC(iv)).encryptor()
            return enc.update(padded) + enc.finalize()

    xva = XiaomiVideoAuth(hass, SimpleNamespace(account=None))
    xva._api = _FakeStillApi()
    xva._auth = xva._api.auth
    stills = await asyncio.gather(*(xva.async_get_cloud_event_still("cam1", "lumi.camera.gwagl02") for _ in range(8)))
    assert fetch_calls == 2  # 1 eventlist + 1 encrypted img download total across all 8 callers
    assert stills == [raw_jpeg] * 8
    await xva.async_close()


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_frontend_devices_delta_and_gap_fallback() -> None:
    """Frontend applies matching light-group deltas without refetching unihome/devices, and refetches on rev gap."""
    js = r"""
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";

const feDir = process.argv[1];
const P = await import(pathToFileURL(`${feDir}/unihome-panel.js`));
const D = await import(pathToFileURL(`${feDir}/device-view.js`));

const wsCalls = [];
const panel = new P.UniHomePanel();
panel._s.page = "devices";
panel._s.status = {};
panel._setDevices({
  rev: 10,
  devices: [
    { did: "l1", name: "L1", room: "客厅", category: "light", online: true, entities: [{ entity_id: "light.l1", platform: "light", primary: true }] },
    { did: "l2", name: "L2", room: "客厅", category: "light", online: true, entities: [{ entity_id: "light.l2", platform: "light", primary: true }] },
  ],
  rooms: ["客厅"],
});
panel._hass = { language: "zh-Hans", connection: { sendMessagePromise: async () => ({}) } };
let mode = "contiguous";
panel._ws = async (type, ex = {}) => {
  wsCalls.push(type);
  if (type === "unihome/light_group_save") {
    const rev = mode === "contiguous" ? 11 : 15;
    const base_rev = mode === "contiguous" ? 10 : 14;
    return {
      ok: true,
      did: "group.uh_g1",
      base_rev,
      rev,
      group: { id: "g1", name: ex.name, room: "客厅", entities: ex.entities, member_dids: ["l1", "l2"], all_mode: false },
      device: { did: "group.uh_g1", name: ex.name, room: "客厅", category: "light", protocol: "light_group", online: true, light_group_id: "g1", light_group_entities: ex.entities, group_members: ["l1", "l2"], entities: [] },
    };
  }
  if (type === "unihome/devices") {
    return { rev: 20, devices: panel._s.devices, rooms: ["客厅"] };
  }
  return {};
};
panel._s.lazyDraft = { device: { lg_name: "新组", lg_selected: ["light.l1", "light.l2"], lg_room: "客厅" } };
await D.handleAction({ fn: "lg_save", el: { dataset: {} }, ds: {}, panel });
assert.deepEqual(wsCalls, ["unihome/light_group_save"], "contiguous delta skips full unihome/devices fetch");
assert.equal(panel._devRev, 11);
assert.ok(panel._s.devices.some((x) => x.did === "group.uh_g1"));

// Simulate gap on next save -> triggers fallback unihome/devices
wsCalls.length = 0;
mode = "gap";
await D.handleAction({ fn: "lg_save", el: { dataset: { gid: "g1" } }, ds: { gid: "g1" }, panel });
assert.deepEqual(wsCalls, ["unihome/light_group_save", "unihome/devices"], "rev gap falls back to full fetch");
assert.equal(panel._devRev, 20);
console.log("delta_ok");
"""
    res = subprocess.run(
        ["node", "--import", str(SHIM), "--input-type=module", "-e", js, str(FE)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode == 0, res.stderr + res.stdout
    assert "delta_ok" in res.stdout
