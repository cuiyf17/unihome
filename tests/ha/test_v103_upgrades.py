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
