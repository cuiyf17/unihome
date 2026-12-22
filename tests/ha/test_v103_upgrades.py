"""Regression tests for UniHome v1.0.3 platforms, security hardening, and Rust diagnostics."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from custom_components.unihome.const import PLATFORMS
from custom_components.unihome.driver_registry import _DRIVER_LOCKS
from custom_components.unihome.ecosystems.haier_cloud import _scrub_url
from custom_components.unihome.ecosystems.proactive_diagnostics import (
    async_collect_proactive_diagnostics,
)
from unihome.core.native import get_native_core
from unihome.core.values import safe_int
from unihome.platforms.haier.cloud import scrub_haier_url
from unihome.transports.xiaomihub.link.config import LinkConfig, discover_local_link_config


def test_v103_platforms_and_helpers_registered() -> None:
    for plat in ("siren", "valve", "update"):
        assert plat in PLATFORMS
    assert isinstance(_DRIVER_LOCKS, dict)
    assert safe_int("42") == 42
    assert safe_int("bad", 7) == 7


def test_v103_haier_url_query_scrubbing() -> None:
    raw = "https://uws.haier.net/oauth/callback?code=SEC123&access_token=TOK456&state=ok"
    scrubbed = scrub_haier_url(raw)
    assert "SEC123" not in scrubbed
    assert "TOK456" not in scrubbed
    assert "state=ok" in scrubbed
    assert _scrub_url(raw) == scrubbed


def test_v103_local_xiaomihub_link_discovery(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    link_file = tmp_path / "unihome-link.json"
    payload = {
        "enabled": True,
        "tcp_port": 18443,
        "key": "aa" * 32,
        "socket_path": "/tmp/xiaomihub/link.sock",
    }
    link_file.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv("XIAOMIHUB_LINK_CONFIG", str(link_file))
    cfg = discover_local_link_config()
    assert cfg["tcp_port"] == 18443
    assert cfg["key"] == "aa" * 32
    lc = LinkConfig.from_dict({})
    assert lc.tcp_port == 18443
    assert lc.key == "aa" * 32


def test_v103_rust_matter_hap_tariff_and_proactive_diagnostics() -> None:
    nat = get_native_core()
    assert nat.matter_is_weak_passcode_py(20202021) is True
    assert nat.matter_is_weak_passcode_py(12345678) is True
    disc, passcode = nat.matter_generate_random_credentials_py()
    assert 0 <= int(disc) < 4096
    assert nat.matter_is_weak_passcode_py(int(passcode)) is False
    assert 1 <= int(passcode) <= 99_999_998

    devs = [
        {"entity_id": f"light.dev_{i}", "domain": "light", "name": f"Lamp {i}", "state": "on"}
        for i in range(310)
    ]
    shards_raw = nat.hap_plan_shards_py(
        "UniHome SmartCore Bridge",
        "AA:BB:CC:DD:EE:01",
        "UH01",
        json.dumps(devs),
        "{}",
        "preserve_single_then_domain",
        149,
    )
    shards = json.loads(shards_raw)
    assert len(shards) == 3

    st_cold = SimpleNamespace(
        entity_id="sensor.balcony_door_battery",
        state="22",
        attributes={"device_class": "battery", "friendly_name": "Balcony Sensor", "voltage_mv": 2880},
    )
    st_dead = SimpleNamespace(
        entity_id="sensor.hall_motion_battery",
        state="9",
        attributes={"device_class": "battery", "friendly_name": "Hall Sensor", "voltage_mv": 2650},
    )
    hass_stub = SimpleNamespace(states=SimpleNamespace(async_all=lambda: [st_cold, st_dead]))
    report = asyncio.run(async_collect_proactive_diagnostics(hass_stub, None, ambient_temp_c=2.0))
    assert report["ok"] is True
    assert report["counts"]["battery_alerts"] == 2
    by_eid = {row["entity_id"]: row for row in report["battery_alerts"]}
    assert by_eid["sensor.balcony_door_battery"]["cold_sag_compensated"] is True
    assert by_eid["sensor.hall_motion_battery"]["needs_replacement"] is True
    assert report["hap_capacity"]["bridged_limit"] == 149


def test_router_central_virtual_event_entities_and_event_attributes() -> None:
    """BE6500 Pro (xiaomi.router.rd08) exposes active notify/event virtual-service while speed sensors omit state_class."""
    from custom_components.unihome.event import event_attributes, source_name
    from unihome.core.customizes import build_entities_for_model
    from unihome.core.spec import parse_spec

    doc = {
        "type": "urn:miot-spec-v2:device:router:0000A036:xiaomi-rd08:1",
        "description": "Router",
        "services": [
            {
                "iid": 2,
                "type": "urn:miot-spec-v2:service:router:00007864:xiaomi-rd08:1",
                "description": "路由器",
                "properties": [
                    {"iid": 1, "type": "urn:miot-spec-v2:property:download-speed:0000009E:xiaomi-rd08:1", "description": "下载速度", "format": "uint32", "access": ["read", "notify"]},
                    {"iid": 2, "type": "urn:miot-spec-v2:property:upload-speed:0000009F:xiaomi-rd08:1", "description": "上传速度", "format": "uint32", "access": ["read", "notify"]},
                    {"iid": 3, "type": "urn:miot-spec-v2:property:connected-device-number:000000A0:xiaomi-rd08:1", "description": "连接设备数", "format": "uint16", "access": ["read", "notify"]},
                ],
                "events": [
                    {"iid": 1, "type": "urn:miot-spec-v2:event:device-connect:00005060:xiaomi-rd08:1", "description": "设备接入", "arguments": []},
                ],
            },
            {
                "iid": 5,
                "type": "urn:miot-spec-v2:service:indicator-light:00007803:xiaomi-rd08:1",
                "description": "指示灯",
                "properties": [
                    {"iid": 1, "type": "urn:miot-spec-v2:property:on:00000006:xiaomi-rd08:1", "description": "开关", "format": "bool", "access": ["read", "write", "notify"]},
                ],
            },
            {
                "iid": 7,
                "type": "urn:miot-spec-v2:service:virtual-service:000078E0:xiaomi-rd08:1",
                "description": "虚拟服务",
                "properties": [
                    {"iid": 1, "type": "urn:miot-spec-v2:property:virtual-param:00000259:xiaomi-rd08:1", "description": "事件名称", "format": "string", "access": []},
                ],
                "actions": [
                    {"iid": 1, "type": "urn:miot-spec-v2:action:emit-virtual-event:000028A1:xiaomi-rd08:1", "description": "产生虚拟事件", "in": [1], "out": []},
                ],
                "events": [
                    {"iid": 1, "type": "urn:miot-spec-v2:event:virtual-event:00005069:xiaomi-rd08:1", "description": "虚拟事件发生", "arguments": [1]},
                ],
            },
        ],
    }
    spec = parse_spec(doc)
    by_key = {e.key: e for e in build_entities_for_model(spec, "xiaomi.router.rd08")}
    assert "notify_7_1" in by_key and by_key["notify_7_1"].disabled is False
    assert "event_7_1" in by_key and by_key["event_7_1"].disabled is False
    assert "entity_category" not in by_key["event_7_1"].options
    assert by_key["event_2_1"].disabled is True
    assert by_key["light_5"].disabled is True
    assert "state_class" not in by_key["sensor_2_1"].options
    assert "state_class" not in by_key["sensor_2_2"].options

    ev = SimpleNamespace(siid=7, eiid=1, args=[{"piid": 1, "value": "睡觉"}], source="central_mips")
    assert source_name(ev, spec) == "睡觉"
    attrs = event_attributes(ev, spec)
    assert attrs["event_name"] == "睡觉"
    assert attrs["virtual_param"] == "睡觉"
    assert attrs["source_name"] == "睡觉"


@pytest.mark.asyncio
async def test_router_central_hub_port_18883_fallback_and_scene_fallbacks() -> None:
    """DiscoveredCentralHubs probes router 18883 when mDNS is isolated, and scenes fall back across central/legacy/v1."""
    from custom_components.unihome.core.stack_adapter import DiscoveredCentralHubs
    from unihome.core.types import DeviceInfo
    from unihome.stack import CENTRAL_SERVICE
    from unihome.transports.cloud.api import CloudApi, CloudError

    fake_acc = SimpleNamespace(
        devices=lambda: [
            DeviceInfo(did="r1", model="xiaomi.router.rd08", name="BE6500 Pro", ip="192.168.31.1"),
        ]
    )

    async def fake_probe(host: str, port: int) -> bool:
        return (host, port) == ("192.168.31.1", 18883)

    dch = DiscoveredCentralHubs([], hass=SimpleNamespace(), account=fake_acc, probe=fake_probe)
    recs = await dch.browse(CENTRAL_SERVICE)
    assert len(recs) == 1 and recs[0].host == "192.168.31.1" and recs[0].port == 18883

    class _FallbackSceneApi(CloudApi):
        style = "legacy"
        path_prop_get = "/miotspec/prop/get"
        path_prop_set = "/miotspec/prop/set"
        path_action = "/miotspec/action"

        def __init__(self) -> None:
            self.calls: list[tuple[str, dict]] = []

        async def _call(self, path: str, payload: dict):
            self.calls.append((path, dict(payload)))
            if path == self.path_scene_run and isinstance(payload.get("scene_id"), str):
                return {"code": -1, "message": "int64 scene_id required"}
            if path == self.path_scene_run and payload.get("scene_id") == 999:
                return {"code": -2, "message": "legacy scene"}
            if path == self.path_scene_run and payload.get("scene_id") == 888:
                return {"code": 0, "result": True}
            if path == self.path_scene_start_legacy and payload.get("us_id") == 999:
                return {"code": 0, "result": {"started": True}}
            raise CloudError("unexpected", code=-9)

        async def device_list(self):
            return []

    f_api = _FallbackSceneApi()
    r1 = await f_api.run_scene("888", home_id="h1")
    assert r1 == {"result": True}
    r2 = await f_api.run_scene("999", home_id="h1")
    assert r2 == {"started": True}

    # CloudAccountManager.async_run_scene: Tier 1 local central_mips -> Tier 2 OAuth 403 sibling LegacyApi fallback
    from custom_components.unihome.core.cloud import CloudAccountManager

    stores: dict[str, object] = {}

    class _Mem:
        def __init__(self, k: str) -> None:
            self.k = k

        async def async_load(self):
            return stores.get(self.k)

        async def async_save(self, v):
            stores[self.k] = v

    acc = CloudAccountManager(None, store_factory=_Mem)
    acc.data = {"user_id": "1001", "region": "cn", "scenes": [{"id": "555", "name": "睡觉", "home_id": "h1"}]}

    local_called: list[str] = []

    class _FakeCentral:
        kind = "central_mips"
        health = SimpleNamespace(connected=True)

        async def run_scene(self, sid: str) -> dict:
            local_called.append(sid)
            return {"code": 0, "id": sid}

    rt = SimpleNamespace(stack=SimpleNamespace(transports=[_FakeCentral()]))
    res_loc = await acc.async_run_scene("555", home_id="h1", rt=rt)
    assert res_loc["code"] == 0 and local_called == ["555"]

    class _OAuth403:
        style = "oauth"

        async def run_scene(self, sid: str, *, home_id: str = "") -> dict:
            raise CloudError("/appgateway/miot/appsceneservice/AppSceneService/RunScene: HTTP 403", status=403)

    sibling_called: list[tuple[str, str]] = []

    class _FakeSibLegacy:
        async def run_scene(self, sid: str, *, home_id: str = "") -> dict:
            sibling_called.append((sid, home_id))
            return {"ok": True}

        async def close(self) -> None:
            pass

    async def _fake_open_sib():
        return _FakeSibLegacy()

    acc.api = _OAuth403()
    acc._open_sibling_legacy_api = _fake_open_sib  # type: ignore[method-assign]
    res_fb = await acc.async_run_scene("555", home_id="h1", rt=None)
    assert res_fb == {"ok": True} and sibling_called == [("555", "h1")]

