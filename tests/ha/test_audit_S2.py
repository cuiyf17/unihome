"""Regression tests for UniHome audit slice S2_cc_ai_sc."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import socket
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.ha.conftest import FakeConnection, harness, hass, light_info, plug_info, ws  # noqa: F401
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


# ---------------------------------------------------------------------------
# [3] + [62] + [39]: SmartCore Gemini Home security, dry-run, validation, lock
# ---------------------------------------------------------------------------


async def test_s2_003_gemini_disabled_and_test_fast_intent_dry_run(harness, ws, tmp_path: Path) -> None:
    harness.hass.config.config_dir = str(tmp_path)
    if getattr(harness.hass, "states", None) is None:
        harness.hass.states = _FakeStates()
    harness.hass.states.async_set("light.living_main", "off", {"friendly_name": "客厅主灯"})
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    # 1. Disabled Gemini must refuse async_process_command without waking switchboard
    res_off = await rt.smartcore.gemini.async_process_command("打开客厅主灯", lang="zh", skip_llm=True)
    assert res_off["ok"] is False
    assert res_off["enabled"] is False
    assert res_off["error"] == "gemini_disabled"
    assert res_off["executed_actions"] == []
    assert rt.smartcore._switchboard is None

    # 2. Enable Gemini and run WS test_fast_intent -> must be dry-run (zero switchboard dispatch)
    _c, _i, saved = await ws(
        "unihome/smartcore_gemini_action",
        action="save",
        config={"enabled": True},
    )
    assert saved["enabled"] is True

    # Drain any pre-existing items first
    rt.smartcore.switchboard.drain_driver_commands_json(128)

    _c, _i, dry_res = await ws(
        "unihome/smartcore_gemini_action",
        action="test_fast_intent",
        text="打开客厅主灯",
        lang="zh",
    )
    assert dry_res["ok"] is True
    assert dry_res["dry_run"] is True
    assert dry_res["used_fast_intent"] is True
    assert dry_res["executed_actions"] == []
    assert json.loads(rt.smartcore.switchboard.drain_driver_commands_json(128)) == []

    # 3. Overlong text rejected by WS schema/handler
    _c, _i, err_res = await ws(
        "unihome/smartcore_gemini_action",
        action="command",
        text="x" * 2001,
        lang="zh",
    )
    assert err_res[0] == "invalid_args"
    await rt.smartcore.async_stop()


async def test_s2_062_gemini_exposed_allowlist_no_fallback(harness, tmp_path: Path) -> None:
    harness.hass.config.config_dir = str(tmp_path)
    if getattr(harness.hass, "states", None) is None:
        harness.hass.states = _FakeStates()
    harness.hass.states.async_set("light.exposed_lamp", "off", {"friendly_name": "客厅灯"})
    harness.hass.states.async_set("light.secret_lamp", "off", {"friendly_name": "保险箱灯"})
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    # 1. Explicit empty exposed_entities=[] must NOT fall back to exposing all entities
    await rt.smartcore.gemini.async_save_config({"enabled": True, "exposed_entities": []})
    assert rt.smartcore.gemini._last_sync_report["entity_count"] == 0
    res_empty = await rt.smartcore.gemini.async_process_command("打开客厅灯", lang="zh", skip_llm=True)
    assert res_empty["executed_actions"] == []

    # 2. Allowlist ["light.exposed_lamp"] allows exposed_lamp and blocks secret_lamp
    await rt.smartcore.gemini.async_save_config(
        {"enabled": True, "exposed_entities": ["light.exposed_lamp"]}
    )
    assert rt.smartcore.gemini._last_sync_report["entity_count"] == 1
    res_secret = await rt.smartcore.gemini.async_process_command("打开保险箱灯", lang="zh", skip_llm=True)
    assert res_secret["executed_actions"] == []

    # 3. OmniBridge also enforces allowlist for origin="gemini"
    blocked = rt.smartcore.dispatch_command("light.secret_lamp", "turn_on", origin="gemini")
    assert blocked["dispatched"] is False
    assert blocked["error"] == "entity_not_exposed"

    svc_calls: list[tuple[str, str, dict]] = []

    class _FakeServices:
        async def async_call(self, domain, service, data, **_kw):
            svc_calls.append((domain, service, data))

    harness.hass.services = _FakeServices()
    await rt.smartcore._execute_outbound_command(
        {"entity_id": "light.secret_lamp", "domain": "light", "service": "turn_on", "origin": "gemini"}
    )
    assert svc_calls == []
    await rt.smartcore.async_stop()


async def test_s2_039_gemini_config_validation_and_lock(harness, tmp_path: Path) -> None:
    harness.hass.config.config_dir = str(tmp_path)
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data
    gem = rt.smartcore.gemini

    for bad_patch in (
        {"timeout_ms": "5000"},
        {"max_context_chars": -1},
        {"exposed_entities": "light.a"},
        {"protocol": "invalid_proto"},
        {"enabled": "yes"},
    ):
        with pytest.raises(ValueError):
            await gem.async_save_config(bad_patch)

    # Store & in-memory config remain clean and uncorrupted
    assert gem._config["timeout_ms"] == 15000
    assert gem._config["max_context_chars"] == 24000
    assert gem._config["exposed_entities"] is None

    # Concurrent start + stop serialized cleanly
    await asyncio.gather(
        gem.async_save_config({"enabled": True}),
        gem.async_stop(),
    )
    if gem._running:
        await gem.async_stop()
    await rt.smartcore.async_stop()


# ---------------------------------------------------------------------------
# [5] + [6] + [7] + [74] + [148]: Bridges & Omni Switchboard
# ---------------------------------------------------------------------------


async def test_s2_005_dynamic_tracked_admission_and_import_hamh(harness, tmp_path: Path, monkeypatch) -> None:
    ha_cfg = tmp_path / "ha"
    (ha_cfg / ".storage").mkdir(parents=True)
    mh_data = tmp_path / "matter-hub" / "data"
    app_dir = mh_data / "app"
    app_dir.mkdir(parents=True)
    (app_dir / "driver.json").write_text('{"kind":"file","type":"kv"}', encoding="utf-8")
    (app_dir / "bridges.ids").write_text('["b1"]', encoding="utf-8")
    (app_dir / "bridges.b1").write_text(
        json.dumps({
            "id": "b1",
            "name": "Imported Light Hub",
            "port": 0,
            "filter": {"include": [{"type": "domain", "value": "light"}], "exclude": []},
        }),
        encoding="utf-8",
    )

    harness.hass.config.config_dir = str(ha_cfg)
    if getattr(harness.hass, "states", None) is None:
        harness.hass.states = _FakeStates()
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    harness.hass.states.async_set("cover.first", "open", {"friendly_name": "First Cover"})
    await rt.smartcore.matter.async_start({"listen_port": 0, "filter": {"domains": ["cover"]}})
    assert rt.smartcore._tracked_eids == frozenset({"cover.first"})

    # Newly added matching entity arrives via state_changed -> dynamically admitted
    harness.hass.states.async_set("cover.second", "closed", {"friendly_name": "Second Cover"})
    rt.smartcore._on_ha_state_changed(
        SimpleNamespace(
            context=None,
            data={
                "entity_id": "cover.second",
                "new_state": _FakeState("cover.second", "closed", {"friendly_name": "Second Cover"}),
            },
        )
    )
    assert "cover.second" in rt.smartcore._tracked_eids
    assert "cover.second" in rt.smartcore.matter._bridged_eids
    await asyncio.sleep(0.02)
    assert rt.smartcore.matter._server.endpoint_id_for("cover.second") is not None

    # Unmatched entity still dropped
    rt.smartcore._on_ha_state_changed(
        SimpleNamespace(
            context=None,
            data={
                "entity_id": "sensor.noise",
                "new_state": _FakeState("sensor.noise", "1", {"friendly_name": "Noise"}),
            },
        )
    )
    assert "sensor.noise" not in rt.smartcore._tracked_eids

    # import_hamh while running refreshes _bridged_eids and _tracked_eids
    harness.hass.states.async_set("light.new_lamp", "on", {"friendly_name": "Lamp"})
    imp = await rt.smartcore.matter.async_import_hamh(storage_path=str(mh_data))
    assert imp["ok"] is True
    assert rt.smartcore.matter._bridged_eids == frozenset({"light.new_lamp"})
    assert rt.smartcore._tracked_eids == frozenset({"light.new_lamp"})
    await rt.smartcore.async_stop()


async def test_s2_006_007_hap_takeover_create_restart_and_hot_reload(
    harness, tmp_path: Path, monkeypatch
) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

    st = tmp_path / ".storage"
    hk_eid = "01HAPTAKEOVER000000001"
    hk_disabled_eid = "01HAPDISABLED000000002"
    (st / "core.config_entries").parent.mkdir(parents=True, exist_ok=True)
    (st / "core.config_entries").write_text(
        json.dumps({
            "version": 1,
            "data": {
                "entries": [
                    {
                        "entry_id": hk_eid,
                        "domain": "homekit",
                        "title": "HASS Bridge:0",
                        "disabled_by": None,
                        "data": {"mode": "bridge", "port": 0},
                        "options": {},
                    },
                    {
                        "entry_id": hk_disabled_eid,
                        "domain": "homekit",
                        "title": "Disabled Bridge",
                        "disabled_by": None,
                        "data": {"mode": "bridge", "port": 0},
                        "options": {},
                    },
                ]
            },
        }),
        encoding="utf-8",
    )
    br_sk = Ed25519PrivateKey.generate()
    cl_sk = Ed25519PrivateKey.generate()
    for eid_item in (hk_eid, hk_disabled_eid):
        (st / f"homekit.{eid_item}.state").write_text(
            json.dumps({
                "mac": "AA:BB:CC:DD:EE:10",
                "config_version": 12,
                "private_key": br_sk.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()).hex(),
                "public_key": br_sk.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex(),
                "paired_clients": {
                    "11111111-2222-3333-4444-555555555555": cl_sk.public_key()
                    .public_bytes(Encoding.Raw, PublicFormat.Raw)
                    .hex()
                },
                "client_properties": {"11111111-2222-3333-4444-555555555555": {"permissions": 1}},
            }),
            encoding="utf-8",
        )
        (st / f"homekit.{eid_item}.aids").write_text(
            json.dumps({"version": 1, "data": {"allocations": {"light.d1": 1001}}}),
            encoding="utf-8",
        )
        (st / f"homekit.{eid_item}.iids").write_text(
            json.dumps({"version": 2, "data": {"allocations": {}}}),
            encoding="utf-8",
        )

    harness.hass.config.config_dir = str(tmp_path)
    disabled_calls: list[tuple[str, object]] = []
    entries_map = {
        hk_eid: SimpleNamespace(entry_id=hk_eid, disabled_by=None),
        hk_disabled_eid: SimpleNamespace(entry_id=hk_disabled_eid, disabled_by="user"),
    }
    harness.hass.config_entries.async_get_entry = lambda eid: entries_map.get(eid)

    async def _fake_disable(eid: str, disabler: object) -> None:
        disabled_calls.append((eid, disabler))

    harness.hass.config_entries.async_set_disabled_by = _fake_disable
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    # [7a] Missing explicit entry_id must NOT fall back to items[0]
    miss = await rt.smartcore.hap.async_takeover(entry_id="nonexistent_entry", port_override=0)
    assert miss["ok"] is False
    assert miss["error"] == "entry_not_found"

    # [7b] Takeover of already-disabled entry must NOT clear its disabled_by on failure
    async def _boom(self_hap, *_a, **_kw):
        raise RuntimeError("bind failed")

    with monkeypatch.context() as mp:
        mp.setattr(type(rt.smartcore.hap), "async_start", _boom)
        fail_res = await rt.smartcore.hap.async_takeover(entry_id=hk_disabled_eid, port_override=0)
        assert fail_res["ok"] is False
        assert disabled_calls == []

    # Successful takeover -> _release_heavy_ram trims import_state in memory
    ok_res = await rt.smartcore.hap.async_takeover(entry_id=hk_eid, port_override=0)
    assert ok_res["ok"] is True
    assert rt.smartcore.hap._trimmed_import_state is True
    assert "import_state" not in rt.smartcore.hap._config["active"]

    # [6] Hot reload changing bridge_name must reload import_state and keep paired_clients/aid
    opts = dict(entry.options)
    opts["smartcore"] = {"hap": {"enabled": True, "bridge_name": "Renamed Bridge", "port": 0}}
    harness.hass.config_entries.async_update_entry(entry, options=opts)
    await harness.hass.async_block_till_done()
    exported = json.loads(rt.smartcore.hap._server.export_state_json())
    assert "11111111-2222-3333-4444-555555555555" in exported.get("paired_clients", {})
    assert rt.smartcore.hap._server.aid_for_entity("light.d1") == 1001

    # [7d] async_user_stop followed by async_ensure_started persists enabled=True
    await rt.smartcore.hap.async_user_stop()
    assert entry.options["smartcore"]["hap"]["enabled"] is False
    restarted = await rt.smartcore.hap.async_ensure_started()
    assert restarted["ok"] is True
    assert rt.smartcore.hap._config["enabled"] is True
    assert entry.options["smartcore"]["hap"]["enabled"] is True

    # [7c] async_create_bridge after takeover must preserve primary & create an isolated fresh sub-bridge
    created = await rt.smartcore.hap.async_create_bridge(bridge_name="Fresh Bridge", port=0)
    assert created["ok"] is True
    bid = created.get("bridge_id")
    assert bid and rt.smartcore.hap.status()["primary_running"] is True
    assert rt.smartcore.hap._sub_servers[bid].metrics()["paired_clients_count"] == 0
    assert rt.smartcore.hap._sub_servers[bid].aid_for_entity("light.d1") != 1001
    disk_after = await rt.smartcore.hap._store.async_load()
    assert bid in disk_after["bridges"]
    assert "import_state" not in disk_after["bridges"][bid]

    await rt.smartcore.async_stop()


def test_s2_074_atomic_write_and_hamh_tolerance(tmp_path: Path, monkeypatch) -> None:
    from custom_components.unihome.bridges import _common, hamh_migrator

    # 1. Symlink refusal in bridges/_common.atomic_write_json
    real_file = tmp_path / "real.json"
    real_file.write_text("{}", encoding="utf-8")
    link_file = tmp_path / "link.json"
    link_file.symlink_to(real_file)
    with pytest.raises(OSError):
        _common.atomic_write_json(link_file, {"x": 1})

    # Normal write verifies fsync path & 0o600 mode
    fsync_calls: list[int] = []
    orig_fsync = hamh_migrator.os.fsync

    def _spy_fsync(fd: int) -> None:
        fsync_calls.append(fd)
        return orig_fsync(fd)

    monkeypatch.setattr("unihome.core._io.os.fsync", _spy_fsync)
    target = tmp_path / "cfg.json"
    _common.atomic_write_json(target, {"ok": True}, mode=0o600)
    assert json.loads(target.read_text(encoding="utf-8")) == {"ok": True}
    assert len(fsync_calls) >= 1

    # 2. Invalid deviceCount does not crash _parse_hamh_storage_dir
    mh = tmp_path / "mh"
    app = mh / "app"
    app.mkdir(parents=True)
    (app / "driver.json").write_text('{"kind":"file","type":"kv"}', encoding="utf-8")
    (app / "bridges.ids").write_text('["b1"]', encoding="utf-8")
    (app / "bridges.b1").write_text(
        json.dumps({"id": "b1", "name": "BadCount", "port": 5540, "deviceCount": "not-an-int"}),
        encoding="utf-8",
    )
    (app / "matter.pid").write_text(str(hamh_migrator.os.getpid()), encoding="utf-8")
    installs = hamh_migrator.scan_hamh_installations(
        config_dir=tmp_path / "ha",
        extra_paths=[mh],
        launch_agents_dir=tmp_path / "no_agents",
        include_home_defaults=False,
    )
    assert len(installs) == 1
    assert installs[0]["bridges"][0]["device_count"] == 0

    # 3. Stale PID pointing to unrelated live process (python/pytest) must not be labeled home-assistant-matter-hub
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", 0))
    port = sock.getsockname()[1]
    try:
        res = hamh_migrator.check_matter_port_conflict(
            port=port,
            installations=[{"pid": hamh_migrator.os.getpid(), "http_port": 8482}],
        )
        assert res["conflict"] is True
        assert res["process_name"] != "home-assistant-matter-hub"
    finally:
        sock.close()


async def test_s2_148_omni_drain_fast_path_and_stopped_dispatch(
    harness, tmp_path: Path, monkeypatch
) -> None:
    harness.hass.config.config_dir = str(tmp_path)
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    # 1. _on_switchboard_wakeup sets _drain_running=True before spawning
    spawned: list[object] = []

    def _spy_spawn(self_omni, coro):
        spawned.append(coro)
        assert self_omni._drain_running is True
        coro.close()
        return True

    rt.smartcore._switchboard = object()
    with monkeypatch.context() as mp:
        mp.setattr(type(rt.smartcore), "_spawn_bg", _spy_spawn)
        rt.smartcore._on_switchboard_wakeup()
        assert len(spawned) == 1
        # Second wakeup while _drain_running=True coalesces via _drain_pending
        rt.smartcore._on_switchboard_wakeup()
        assert len(spawned) == 1
        assert rt.smartcore._drain_pending is True
    rt.smartcore._drain_running = False
    rt.smartcore._switchboard = None

    # 2. _try_hub_fast_path timeout after set_props does NOT fall back to svcs.async_call
    svc_calls: list[tuple] = []

    class _FakeServices:
        async def async_call(self, *args, **kwargs):
            svc_calls.append((args, kwargs))

    harness.hass.services = _FakeServices()
    rt.hub.set_props = AsyncMock(side_effect=TimeoutError("radio timeout"))
    did = next(iter(rt.hub.devices))
    rows = rt.manager.entity_rows(did)
    light_row = next(r for r in rows if str(r.get("entity_id", "")).startswith("light."))
    await rt.smartcore._execute_outbound_command(
        {"did": did, "entity_id": light_row["entity_id"], "domain": "light", "service": "turn_on", "params": {}}
    )
    assert svc_calls == []

    # 3. dispatch_command after async_stop returns structured error without AttributeError
    await rt.smartcore.async_stop()
    res_stopped = rt.smartcore.dispatch_command("light.x", "turn_on")
    assert res_stopped["dispatched"] is False
    assert res_stopped["error"] == "smartcore_stopped"


# ---------------------------------------------------------------------------
# [73] + [157] + [205] + [207]: AI Control, WS AI, AI Task, Voice Audit
# ---------------------------------------------------------------------------


async def test_s2_073_ai_disabled_rule_management(harness, tmp_path: Path) -> None:
    harness.hass.config.config_dir = str(tmp_path)
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    rule_id = "rule_demo_1"
    entry = await harness.setup(
        options={
            "ai": {"enabled": False},
            "ai_rules": [
                {
                    "id": rule_id,
                    "name": "Night Light",
                    "status": "enabled",
                    "triggers": [{"type": "time", "at": "23:00"}],
                    "actions": [{"device": "d1", "prop": "light.on", "value": False}],
                }
            ],
        }
    )
    rt = entry.runtime_data
    assert rt.ai.enabled is False
    assert len(rt.ai.rule_rows()) == 1
    assert rt.ai.status()["rules"] == 1
    assert rt.ai._unsub is None
    assert rt.ai._tick_handle is None

    disabled = rt.ai.disable_rule(rule_id)
    assert disabled["status"] == "disabled"
    assert rt.ai._unsub is None
    assert rt.ai._tick_handle is None

    rt.ai.delete_rule(rule_id)
    assert rt.ai.rule_rows() == []
    assert rt.ai.status()["rules"] == 0


async def test_s2_157_ws_ai_ensure_agent_serialized(harness, tmp_path: Path, monkeypatch) -> None:
    from custom_components.unihome.ws.ai import ws_ai_settings_set, ws_ai_voice_set

    harness.hass.config.config_dir = str(tmp_path)
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup(options={"ai": {"enabled": True}})
    rt = entry.runtime_data
    rt.ai.agent_loaded = False
    rt.ai.stt_loaded = False

    ensure_calls: list[int] = []
    active = 0
    max_active = 0

    async def _fake_ensure(hass_, entry_, rt_):
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        ensure_calls.append(1)
        await asyncio.sleep(0.01)
        rt_.ai.agent_loaded = True
        rt_.ai.stt_loaded = True
        active -= 1

    import custom_components.unihome as cc_init

    monkeypatch.setattr(cc_init, "_ensure_ai_agent", _fake_ensure)

    conn = FakeConnection(admin=True)
    # Isolate ws/ai.py's _spawn_ensure_ai_agent path from entry update listeners (restored before teardown)
    monkeypatch.setattr(rt.entry, "_update_listeners", [])

    # 1. Back-to-back synchronous dispatch coalesces to a single _ensure_ai_agent task
    ws_ai_settings_set(
        harness.hass,
        conn,
        {"id": 1, "type": "unihome/ai_settings_set", "options": {"ai_model": "gpt-4o-mini"}},
    )
    ws_ai_voice_set(
        harness.hass,
        conn,
        {"id": 2, "type": "unihome/ai_voice_set", "stt": {"enabled": True}},
    )
    assert conn.errors == {}, f"errors={conn.errors}"
    assert len(rt.ai._tasks) == 1
    await asyncio.gather(*tuple(rt.ai._tasks), return_exceptions=True)
    assert len(ensure_calls) == 1
    assert max_active == 1

    # 2. Overlapping mid-flight calls serialize under _agent_ensure_lock (never concurrent)
    rt.ai.agent_loaded = False
    rt.ai.tts_loaded = False
    ensure_calls.clear()
    ws_ai_settings_set(
        harness.hass,
        conn,
        {"id": 3, "type": "unihome/ai_settings_set", "options": {"ai_model": "gpt-4o"}},
    )
    await asyncio.sleep(0)  # allow first task to enter lock and sleep
    ws_ai_voice_set(
        harness.hass,
        conn,
        {"id": 4, "type": "unihome/ai_voice_set", "tts": {"enabled": True}},
    )
    await asyncio.gather(*tuple(rt.ai._tasks), return_exceptions=True)
    assert max_active == 1
    assert len(ensure_calls) == 2


async def test_s2_205_ai_task_entity_id_fallback(monkeypatch) -> None:
    from custom_components.unihome import ai_task as ai_task_mod

    recorded: list[tuple[str, str]] = []
    monkeypatch.setattr(
        ai_task_mod,
        "record_assistant",
        lambda _cl, agent_id, content: recorded.append((agent_id, content)),
    )

    class _FakeClient:
        async def chat(self, _messages, **_kw):
            return "done"

    fake_ai = SimpleNamespace(
        enabled=True,
        task_cfg=SimpleNamespace(enabled=True, image_model=""),
        task_client=lambda: _FakeClient(),
    )
    fake_entry = SimpleNamespace(entry_id="e_task", runtime_data=SimpleNamespace(ai=fake_ai))
    ent = ai_task_mod.UniHomeAiTaskEntity(fake_entry)
    assert getattr(ent, "entity_id", None) is None
    res = await ent._async_generate_data(
        SimpleNamespace(instructions="summarize", structure=None, attachments=None),
        SimpleNamespace(conversation_id="c1"),
    )
    assert res.data == "done"
    assert recorded == [("e_task_ai_task", "done")]


def test_s2_207_shortcut_recipes_yaml_escape() -> None:
    from custom_components.unihome.ai.voice_audit import build_shortcut_recipes

    raw_room = 'Living "Main"\n  injected: true'
    raw_speaker = 'media_player.pod\\"1\n  bad: 1'
    out = build_shortcut_recipes(
        None,
        None,
        room=raw_room,
        speaker=raw_speaker,
    )
    lines = out["homekit_local_yaml"].splitlines()
    area_line = next(line for line in lines if line.strip().startswith("area:"))
    speaker_line = next(line for line in lines if line.strip().startswith("speaker:"))
    assert not any(line.strip().startswith(("injected:", "bad:")) for line in lines)
    parsed_area = json.loads(area_line.split("area:", 1)[1].strip())
    parsed_speaker = json.loads(speaker_line.split("speaker:", 1)[1].strip())
    assert "Main" in parsed_area
    assert "media_player.pod" in parsed_speaker
