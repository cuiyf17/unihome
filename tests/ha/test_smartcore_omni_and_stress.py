"""Tests for SmartCore OmniSwitchboard anti-echo, WS, OptionsFlow, Diagnostics & 150-dev stress."""
from __future__ import annotations

import json
from pathlib import Path
import resource
import sys
from typing import Any

from tests.ha.conftest import (  # noqa: F401
    harness,
    hass,
    light_info,
    plug_info,
    ws,
)
from unihome.core.types import TransportKind


class _FakeState:
    def __init__(self, entity_id: str, state: str, attributes: dict) -> None:
        self.entity_id = entity_id
        self.state = state
        self.attributes = attributes


class _FakeStates:
    def __init__(self) -> None:
        self._items: dict[str, _FakeState] = {}

    def async_set(self, entity_id: str, state: str, attributes: dict | None = None) -> None:
        self._items[entity_id] = _FakeState(entity_id, state, dict(attributes or {}))

    def async_all(self) -> list[_FakeState]:
        return list(self._items.values())

    def get(self, entity_id: str) -> _FakeState | None:
        return self._items.get(entity_id)


async def test_omni_anti_echo_stagger_ws_options_and_diagnostics(harness, ws, tmp_path: Path) -> None:
    from custom_components.unihome.config_flow import UniHomeConfigFlow
    from custom_components.unihome.diagnostics import async_get_config_entry_diagnostics

    harness.hass.config.config_dir = str(tmp_path)
    if getattr(harness.hass, "states", None) is None:
        harness.hass.states = _FakeStates()
    harness.add(TransportKind.XIAOMIHUB, [light_info(), plug_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    # 1. OmniSwitchboard anti-echo suppression across ecosystems
    harness.hass.states.async_set("light.test_lamp", "off", {"friendly_name": "测试灯"})
    rt.smartcore.sync_all_to_switchboard("ha")
    r1 = rt.smartcore.dispatch_command("light.test_lamp", "turn_on", {"brightness": 120}, origin="hap")
    assert r1["dispatched"] is True and r1["suppressed_echo"] is False
    r2 = rt.smartcore.dispatch_command("light.test_lamp", "turn_on", {"brightness": 120}, origin="ha")
    assert r2["dispatched"] is False and r2["suppressed_echo"] is True

    # 2. Save Gemini API key via WS & ensure never echoed in WS status or Diagnostics
    secret_key = "AIzaSySecretUnitTestKey999999"
    _c, _i, gem_saved = await ws(
        "unihome/smartcore_gemini_action",
        action="save",
        config={"enabled": True, "api_key": secret_key, "model": "gemini-2.5-flash"},
    )
    assert gem_saved["ok"] is True and gem_saved["key_set"] is True
    assert secret_key not in json.dumps(gem_saved)

    _c, _i, st = await ws("unihome/smartcore_status")
    assert "switchboard" in st
    assert secret_key not in json.dumps(st)

    # Non-admin denied
    _c, _i, err = await ws("unihome/smartcore_status", admin=False)
    assert err[0] == "unauthorized"

    # Diagnostics redaction check (inject simulated secrets to verify scrub)
    rt.smartcore._hap = type(
        "_StubHap",
        (),
        {
            "status": lambda self: {
                "enabled": True,
                "running": True,
                "active_sessions": 2,
                "pincode": "123-45-678",
                "private_key": "deadbeef" * 8,
                "setup_uri": "X-HM://0023SECRETURI",
                "qr_code": "MT:SECRETQRPAYLOAD",
                "manual_code": "34970112332",
                "storage_path": "/secret/path/.storage",
            },
            "async_stop": lambda self: __import__("asyncio").sleep(0),
        },
    )()
    diag = await async_get_config_entry_diagnostics(harness.hass, entry)
    diag_txt = json.dumps(diag)
    assert "smartcore" in diag
    assert "123-45-678" not in diag_txt
    assert ("deadbeef" * 8) not in diag_txt
    assert "X-HM://0023SECRETURI" not in diag_txt
    assert "MT:SECRETQRPAYLOAD" not in diag_txt
    assert "34970112332" not in diag_txt
    assert "/secret/path/.storage" not in diag_txt
    assert secret_key not in diag_txt

    # 3. OptionsFlow SmartCore step navigation
    harness.hass.config_entries.entries[entry.entry_id] = entry
    flow = UniHomeConfigFlow.async_get_options_flow(entry)
    flow.hass = harness.hass
    flow.handler = entry.entry_id
    step = await flow.async_step_init({"section": "smartcore_matter"})
    assert step["type"] == "form" and step["step_id"] == "smartcore_matter"
    saved = await flow.async_step_smartcore_matter(
        {"enabled": True, "node_label": "Flow Bridge", "listen_port": 5541, "strip_global_ipv6": True}
    )
    assert saved["type"] == "create_entry"
    assert saved["data"]["smartcore"]["matter"]["listen_port"] == 5541

    await rt.smartcore.async_stop()


def test_150_device_dual_hap_matter_stress_and_memory_budget(tmp_path: Path) -> None:
    """Start HAP + Matter simultaneously with 150 devices, drive updates, and verify RSS < 15 MB & clean stop."""
    from unihome.core.native import get_native_core

    nat = get_native_core()
    sb = nat.OmniSwitchboard(1500)
    devs = [
        {
            "entity_id": f"{'climate' if i % 5 == 0 else 'light'}.stress_{i}",
            "did": f"{10000 + i}",
            "name": f"Stress Device {i}",
            "room": f"Zone {i % 8}",
            "domain": "climate" if i % 5 == 0 else "light",
            "aliases": [f"Alias {i}"],
            "state": "cool" if i % 5 == 0 else "on",
            "attributes": (
                {"temperature": 25.0, "current_temperature": 24.5, "hvac_modes": ["off", "cool"]}
                if i % 5 == 0
                else {"brightness": 190, "supported_color_modes": ["brightness"]}
            ),
            "ranges": {},
            "fast_path": True,
            "updated_at_ms": 1000,
            "revision": 0,
        }
        for i in range(150)
    ]

    rss_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    divisor = 1024 * 1024 if sys.platform == "darwin" else 1024

    hap = nat.HapBridgeServer(
        json.dumps({
            "bridge_name": "Stress HAP",
            "bind_ip": "127.0.0.1",
            "port": 0,
            "mac": "02:AA:BB:CC:DD:01",
            "pincode": "123-45-678",
            "setup_id": "STRS",
            "category": 2,
            "config_version": 1,
            "import_state": None,
        }),
        sb,
    )
    matter = nat.MatterBridgeServer(
        json.dumps({
            "listen_port": 0,
            "vendor_id": 65521,
            "product_id": 32768,
            "vendor_name": "UniHome",
            "product_name": "Stress Matter",
            "node_label": "Stress Matter",
            "location": "CN",
            "discriminator": 3840,
            "passcode": 20202021,
            "pbkdf2_iterations": 1000,
            "storage_path": str(tmp_path / "fabrics.json"),
            "unique_id": "stress-matter",
            "hardware_version": 1,
            "hardware_version_string": "1.0",
            "software_version": 1,
            "software_version_string": "1.3.0",
            "auto_open_commissioning": True,
        }),
        sb,
    )
    hap_port = hap.start()
    mat_port = matter.start()
    assert hap_port > 0 and mat_port > 0
    assert sb.is_runtime_running() is True

    try:
        devs_json = json.dumps(devs)
        hap.update_devices_json(devs_json)
        matter.set_devices_json(devs_json)
        for j in range(150):
            sb.update_state_json(json.dumps(devs[j]), "ha")
            sb.dispatch_command_json(
                json.dumps({
                    "id": 0,
                    "entity_id": devs[j]["entity_id"],
                    "did": devs[j]["did"],
                    "domain": devs[j]["domain"],
                    "service": "turn_on" if devs[j]["domain"] == "light" else "set_temperature",
                    "params": {"temperature": 24} if devs[j]["domain"] == "climate" else {},
                    "origin": "hap" if j % 2 == 0 else "matter",
                    "context_id": f"stress-{j}",
                    "fast_path": True,
                    "ts_ms": 5000 + j,
                })
            )
        _ = sb.drain_driver_commands_json(256)
        assert hap.metrics()["accessory_count"] == 151
        assert matter.metrics()["bridged_devices"] == 150
    finally:
        hap.stop()
        matter.stop()
        sb.shutdown()

    assert sb.is_runtime_running() is False
    rss_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    delta_mb = (rss_after - rss_before) / divisor
    assert delta_mb < 15.0, f"RSS growth too high: {delta_mb:.2f} MiB"


async def test_omni_zero_disk_io_nan_safety_and_options_restart(
    harness, tmp_path: Path, monkeypatch
) -> None:
    """Verify zero event-loop disk I/O, NaN attribute filtering, entity removal, and live enable/disable + restart."""
    from homeassistant.helpers import area_registry as ar, entity_registry as er

    harness.hass.config.config_dir = str(tmp_path)
    if getattr(harness.hass, "states", None) is None:
        harness.hass.states = _FakeStates()
    harness.add(TransportKind.XIAOMIHUB, [light_info(), plug_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    # Register area and entity metadata in live registries
    areg = ar.async_get(harness.hass)
    area = areg.async_get_or_create("客厅")
    ereg = er.async_get(harness.hass)
    ereg.async_get_or_create(
        "light",
        "unihome",
        "u_nan_1",
        suggested_object_id="nan_lamp",
    )
    ereg.async_update_entity(
        "light.nan_lamp",
        area_id=area.id,
        labels={"main", "warm"},
        aliases=["吸顶灯"],
    )
    ereg.async_get_or_create(
        "sensor",
        "unihome",
        "u_diag_1",
        suggested_object_id="diag_hidden",
        disabled_by="user",
    )

    harness.hass.states.async_set(
        "light.nan_lamp",
        "on",
        {
            "friendly_name": "客厅灯",
            "brightness": 180,
            "bad_nan": float("nan"),
            "bad_inf": float("inf"),
            "mixed_list": [1.0, float("nan"), "ok"],
        },
    )
    harness.hass.states.async_set("sensor.diag_hidden", "12", {"friendly_name": "Disabled"})

    # Guard against any disk reads during build_entity_snapshots()
    real_read_text = Path.read_text

    def _forbid_storage_read(self: Path, *args, **kwargs):
        if ".storage" in str(self):
            raise AssertionError(f"unexpected event-loop disk read: {self}")
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _forbid_storage_read)

    snaps = rt.smartcore.build_entity_snapshots()
    assert len(snaps) == 1
    snap = snaps[0]
    assert snap["entity_id"] == "light.nan_lamp"
    assert snap["area_id"] == area.id
    assert snap["area_name"] == "客厅"
    assert snap["room"] == "客厅"
    assert set(snap["labels"]) == {"main", "warm"}
    assert snap["platform"] == "unihome"
    assert snap["aliases"] == ["吸顶灯"]
    assert "bad_nan" not in snap["attributes"]
    assert "bad_inf" not in snap["attributes"]
    assert snap["attributes"]["mixed_list"] == [1.0, "ok"]

    # State update with NaN & entity removal via _on_ha_state_changed
    rt.smartcore.ensure_active()
    rt.smartcore.sync_all_to_switchboard("ha")
    rt.smartcore._on_ha_state_changed(
        type(
            "_Ev",
            (),
            {
                "context": None,
                "data": {
                    "entity_id": "light.nan_lamp",
                    "new_state": _FakeState(
                        "light.nan_lamp",
                        "off",
                        {"brightness": 0, "bad_nan": float("nan")},
                    ),
                },
            },
        )()
    )
    dev_json = json.loads(rt.smartcore.switchboard.get_device_json("light.nan_lamp"))
    assert dev_json["state"] == "off"
    assert dev_json["room"] == "客厅"
    assert "bad_nan" not in dev_json["attributes"]

    rt.smartcore._on_ha_state_changed(
        type("_Ev", (), {"context": None, "data": {"entity_id": "light.nan_lamp", "new_state": None}})()
    )
    assert rt.smartcore.switchboard.get_device_json("light.nan_lamp") in (None, "")

    # Live options enable -> disable -> stop/start recovery
    opts = dict(entry.options)
    opts["smartcore"] = {"matter": {"enabled": True, "listen_port": 0, "node_label": "Opt Bridge"}}
    harness.hass.config_entries.async_update_entry(entry, options=opts)
    await harness.hass.async_block_till_done()
    assert rt.smartcore.matter.status()["running"] is True

    opts2 = dict(entry.options)
    opts2["smartcore"] = {"matter": {"enabled": False, "listen_port": 0, "node_label": "Opt Bridge"}}
    harness.hass.config_entries.async_update_entry(entry, options=opts2)
    await harness.hass.async_block_till_done()
    assert rt.smartcore.matter.status()["running"] is False

    await rt.smartcore.async_stop()
    assert rt.smartcore._stopped is True
    opts3 = dict(entry.options)
    opts3["smartcore"] = {"matter": {"enabled": True, "listen_port": 0, "node_label": "Recovered"}}
    harness.hass.config_entries.async_update_entry(entry, options=opts3)
    rt.smartcore.start_enabled()
    await harness.hass.async_block_till_done()
    assert rt.smartcore._stopped is False
    assert rt.smartcore.matter.status()["running"] is True
    await rt.smartcore.async_stop()


async def test_smartcore_homeassistant_started_refreshes_filtered_bridges(harness, tmp_path: Path) -> None:
    """When SmartCore starts during early boot, homeassistant_started refreshes HAP and Matter filters."""
    harness.hass.config.config_dir = str(tmp_path)
    if getattr(harness.hass, "states", None) is None:
        harness.hass.states = _FakeStates()
    harness.hass.is_running = False
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    await rt.smartcore.matter.async_start(
        {"listen_port": 0, "filter": {"domains": ["cover"]}}
    )
    assert rt.smartcore.matter.status()["metrics"]["bridged_devices"] == 0

    rt.smartcore.start_enabled()
    harness.hass.states.async_set("cover.late_curtain", "open", {"friendly_name": "Late Curtain"})
    harness.hass.states.async_set("light.unmatched_lamp", "on", {"friendly_name": "Lamp"})
    await rt.smartcore._async_post_ha_start_refresh()

    assert rt.smartcore.matter.status()["metrics"]["bridged_devices"] == 1
    assert rt.smartcore.matter._server.endpoint_id_for("cover.late_curtain") is not None
    assert rt.smartcore.matter._server.endpoint_id_for("light.unmatched_lamp") is None
    await rt.smartcore.async_stop()


async def test_smartcore_tracked_filter_dedup_and_jsonwire_utf8(harness, tmp_path: Path, monkeypatch) -> None:
    """Verify O(1) tracked-entity gating, duplicate state suppression, and multi-kwarg orjson UTF-8."""
    from unihome.net.jsonwire import dumps_compact

    raw = dumps_compact(
        {"room": "客厅", "ok": True, "val": 1},
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        default=str,
    )
    assert raw == '{"ok":true,"room":"客厅","val":1}'

    harness.hass.config.config_dir = str(tmp_path)
    if getattr(harness.hass, "states", None) is None:
        harness.hass.states = _FakeStates()
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    harness.hass.states.async_set("cover.tracked_one", "open", {"friendly_name": "Tracked"})
    harness.hass.states.async_set("sensor.unbridged_noise", "42", {"friendly_name": "Noise"})

    await rt.smartcore.matter.async_start(
        {"listen_port": 0, "filter": {"domains": ["cover"]}}
    )
    assert rt.smartcore._tracked_eids == frozenset({"cover.tracked_one"})

    push_calls: list[tuple[str, str]] = []
    cls = type(rt.smartcore)
    orig_push = cls._push_snapshot_to_switchboard
    orig_batch = cls._push_snapshots_to_switchboard

    def _spy_one(self_mgr, sb, snap, origin):
        push_calls.append((origin, snap["entity_id"]))
        return orig_push(self_mgr, sb, snap, origin)

    def _spy_batch(self_mgr, sb, snaps, origin):
        for s in snaps:
            push_calls.append((origin, s["entity_id"]))
        return orig_batch(self_mgr, sb, snaps, origin)

    monkeypatch.setattr(cls, "_push_snapshot_to_switchboard", _spy_one)
    monkeypatch.setattr(cls, "_push_snapshots_to_switchboard", _spy_batch)

    # 1. Unbridged entity change must be dropped in O(1) without pushing to Rust switchboard
    rt.smartcore._on_ha_state_changed(
        type(
            "_Ev",
            (),
            {
                "context": None,
                "data": {
                    "entity_id": "sensor.unbridged_noise",
                    "new_state": _FakeState("sensor.unbridged_noise", "43", {"friendly_name": "Noise"}),
                },
            },
        )()
    )
    assert push_calls == []

    # 2. Bridged entity state change pushes once, then identical repeat is suppressed
    ev_closed = type(
        "_Ev",
        (),
        {
            "context": None,
            "data": {
                "entity_id": "cover.tracked_one",
                "new_state": _FakeState("cover.tracked_one", "closed", {"friendly_name": "Tracked"}),
            },
        },
    )()
    rt.smartcore._on_ha_state_changed(ev_closed)
    rt.smartcore._on_ha_state_changed(ev_closed)
    assert push_calls == [("ha", "cover.tracked_one")]

    await rt.smartcore.async_stop()


async def test_codex_switchboard_lifecycle_timeout_echo_and_stagger_regressions(hass) -> None:
    """Regression suite covering Switchboard deletion, timeout revert, echo mismatch, timestamps, backpressure & stagger."""
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from custom_components.unihome.bridges.omni_bridge import SmartCoreOmniManager
    from unihome.core.native import get_native_core

    nat = get_native_core()
    sb = nat.OmniSwitchboard(500)
    try:
        # 1. Opposite physical confirmation notifies HAP & clears echo suppression for Matter retry
        sb.update_state_json(json.dumps({"entity_id": "light.r", "did": "did_r", "state": "off", "updated_at_ms": 500}), "driver")
        r_hap = json.loads(sb.dispatch_command_json(json.dumps({"entity_id": "light.r", "service": "turn_on", "origin": "hap"})))
        assert r_hap["dispatched"] is True
        notified = sb.update_state_json(json.dumps({"entity_id": "light.r", "did": "did_r", "state": "off", "updated_at_ms": 501}), "driver")
        assert "hap" in notified
        r_mat = json.loads(sb.dispatch_command_json(json.dumps({"entity_id": "light.r", "service": "turn_on", "origin": "matter"})))
        assert r_mat["dispatched"] is True and r_mat["suppressed_echo"] is False

        # 2. Stale same-origin timestamp cannot overwrite newer state; same-ms & cross-origin pass
        sb.update_state_json(json.dumps({"entity_id": "light.r", "did": "did_r", "state": "off", "updated_at_ms": 501}), "driver")
        sb.update_state_json(json.dumps({"entity_id": "light.r", "did": "did_r", "state": "on", "updated_at_ms": 500}), "driver")
        assert json.loads(sb.get_device_json("light.r"))["state"] == "off"
        assert sb.metrics()["stale_state_dropped"] >= 1

        # 3. Removed device purges outbound commands and blocks in-batch execution via is_command_valid
        hub = SimpleNamespace(
            set_props=AsyncMock(side_effect=TimeoutError("timeout")),
            get_props=AsyncMock(return_value={}),
        )
        desc = SimpleNamespace(key="lamp", props={"on": SimpleNamespace(siid=2, piid=1)}, options={})
        ent = SimpleNamespace(did="did_f", entity_id="light.f", desc=desc)
        mgr = SmartCoreOmniManager(hass, SimpleNamespace(hub=hub, manager=SimpleNamespace(objects={"l": ent})))
        mgr._switchboard = sb
        sb.update_state_json(json.dumps({"entity_id": "light.f", "did": "did_f", "state": "off", "updated_at_ms": 100}), "driver")
        sb.dispatch_command_json(json.dumps({"entity_id": "light.f", "service": "turn_on", "origin": "hap"}))
        await mgr._drain_once()
        await asyncio.sleep(0)
        assert hub.set_props.await_count == 1
        assert json.loads(sb.get_device_json("light.f"))["state"] == "off"
        assert sb.metrics()["pending_confirmations"] >= 1
        assert sb.metrics()["command_timeouts"] >= 1
        assert hub.get_props.await_count >= 1

        sb.dispatch_command_json(json.dumps({"entity_id": "light.f", "service": "turn_off", "origin": "hap"}))
        sb.remove_device("light.f")
        await mgr._drain_once()
        assert hub.set_props.await_count == 1

        # 4. Full command queue rejects 4097th command without dropping first command
        sb_full = nat.OmniSwitchboard(500)
        try:
            sb_full.update_state_json(json.dumps({"entity_id": "light.first", "did": "d0", "state": "on"}), "driver")
            r0 = json.loads(sb_full.dispatch_command_json(json.dumps({"entity_id": "light.first", "service": "turn_off", "origin": "hap"})))
            assert r0["dispatched"] is True
            for i in range(1, 4096):
                eid = f"light.q_{i}"
                sb_full.update_state_json(json.dumps({"entity_id": eid, "did": f"d{i}", "state": "off"}), "driver")
                assert json.loads(sb_full.dispatch_command_json(json.dumps({"entity_id": eid, "service": "turn_on", "origin": "hap"})))["dispatched"] is True
            sb_full.update_state_json(json.dumps({"entity_id": "light.ov", "did": "dov", "state": "off"}), "driver")
            rov = json.loads(sb_full.dispatch_command_json(json.dumps({"entity_id": "light.ov", "service": "turn_on", "origin": "matter"})))
            assert rov["dispatched"] is False and rov["queue_full"] is True and rov["status"] == "busy"
            drained = sb_full.drain_driver_commands_py(4100)
            assert len(drained) == 4096 and drained[0]["id"] == r0["command_id"] and drained[0]["service"] == "turn_off"
        finally:
            sb_full.shutdown()

        # 5. BatchStaggerQueue route change updates lane, gateway_key, ready_at_ms & supports remove_target
        stagger = nat.BatchStaggerQueue()
        stagger.enqueue("target_1", "brightness", "1", "ble_mesh", "A", 100)
        stagger.enqueue("target_1", "brightness", "2", "lan", "B", 101)
        ready = json.loads(stagger.pop_ready_json(101, 10))
        assert len(ready) == 1 and ready[0]["lane"] == "lan" and ready[0]["gateway_key"] == "B" and ready[0]["ready_at_ms"] == 101
        stagger.enqueue("target_2", "on", "true", "ble_mesh", "A", 200)
        assert stagger.remove_target("target_2") == 1
        assert len(stagger) == 0
    finally:
        sb.shutdown()


async def test_omni_bridge_fast_path_readback_and_entity_index_validation() -> None:
    """Verify _resolve_ent_desc cache validation, _readback_prop_bg signature, and _try_hub_fast_path results."""
    from types import SimpleNamespace as NS
    from unittest.mock import create_autospec

    from custom_components.unihome.bridges.omni_bridge import SmartCoreOmniManager
    from unihome.core.bus import EventBus
    from unihome.core.hub import Hub
    from unihome.core.types import DeviceInfo, PropKey, PropValue
    from unihome.router.router import TransportRouter

    did = "proxy.900000000.00005"
    eid = "climate.test"
    old_ent = NS(did=did, entity_id=eid, desc=NS(key="ac", props={"on": NS(siid=2, piid=1)}, options={}))
    new_ent = NS(did=did, entity_id=eid, desc=NS(key="ac", props={"on": NS(siid=2, piid=1)}, options={}))
    objs: dict[str, Any] = {"id": old_ent}
    hub = create_autospec(Hub, instance=True)
    hub.spec_for.return_value = None
    mgr = SmartCoreOmniManager(NS(), NS(hub=hub, manager=NS(objects=objs)))

    # 1. Same-length in-place replacement invalidates stale object; hot-reload & removal work.
    assert mgr._resolve_ent_desc(did, eid)[2] is old_ent
    objs["id"] = new_ent
    assert mgr._resolve_ent_desc(did, eid)[2] is new_ent

    renamed_ent = NS(did=did, entity_id="climate.renamed", desc=new_ent.desc)
    objs["id"] = renamed_ent
    assert mgr._resolve_ent_desc(did, eid)[1] is None
    assert mgr._resolve_ent_desc(did, "climate.renamed")[2] is renamed_ent

    objs2 = {"id": new_ent}
    mgr.rt = NS(hub=hub, manager=NS(objects=objs2))
    assert mgr._resolve_ent_desc(did, eid)[2] is new_ent
    objs2.clear()
    assert mgr._resolve_ent_desc(did, eid)[1] is None

    # 2. _readback_prop_bg uses Hub.get_props([PropKey(...)]) and tolerates errors without re-sending writes.
    mgr.rt = NS(hub=hub, manager=NS(objects={"id": new_ent}))
    await mgr._readback_prop_bg(hub, did, (2, 2))
    hub.get_props.assert_awaited_once_with([PropKey(did, 2, 2)])
    hub.get_props.reset_mock()
    hub.get_props.side_effect = TimeoutError("read timeout")
    await mgr._readback_prop_bg(hub, did, (2, 2))
    assert hub.set_props.await_count == 0

    # 3. _try_hub_fast_path checks returned PropValue codes and keys.
    for bad_res in (
        [],
        [PropValue(PropKey(did, 2, 1), None, code=-4003)],
        [PropValue(PropKey(did, 2, 2), True, code=0)],
    ):
        hub.set_props.return_value = bad_res
        status, _, _ = await mgr._try_hub_fast_path(did, eid, "turn_on", {})
        assert status == "failed"

    # Real Hub retains _unconfirmed_writes on code=1 (protocol accepted, pending confirm).
    class _AcceptedTransport:
        kind = TransportKind.MIIO_LAN
        name = "miio_lan"
        supports_push = False
        multi_device_batch = False

        async def set_props(self, values):
            return [PropValue(v.key, v.value, code=1, source=self.kind) for v in values]

        def can_reach(self, _did: str) -> bool:
            return True

    bus = EventBus()
    real_hub = Hub(bus, TransportRouter([_AcceptedTransport()], bus), validate=False)
    real_hub._on_devices((TransportKind.MIIO_LAN, [DeviceInfo(did=did, model="090615.aircondition.ktp")]))
    mgr_real = SmartCoreOmniManager(NS(), NS(hub=real_hub, manager=NS(objects={"id": new_ent})))
    status_ok, pk, resolved_did = await mgr_real._try_hub_fast_path(did, eid, "turn_on", {})
    assert resolved_did == did
    assert status_ok == "ok" and pk == (2, 1)
    assert PropKey(did, 2, 1) in real_hub._unconfirmed_writes

