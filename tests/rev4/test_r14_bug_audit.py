# ruff: noqa: E402, F401, F811, F821, F822
"""R14 Lane 4 systematic bug & edge-case regression suite.

All tests are offline and guarded by ``guard_loopback(..., sendto=True)``, with deterministic
event-driven synchronization and zero timer delays.
"""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


import asyncio
import datetime as _dt
import json
import os
import stat
import struct
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.helpers import guard_loopback, self_signed
from unihome.core.bus import EventBus
from unihome.core.types import DeviceInfo, PropKey, PropValue
_load_split_part('_test_r14_bug_audit_part_1', globals())
_load_split_part('_test_r14_bug_audit_part_2', globals())


# ------------------------------------------------------------------ 8. WebSocket validation & retrust pins


async def test_ws_central_retrust_prefix_isolation_and_strict_ports(hass):
    from custom_components.unihome.const import DOMAIN
    from custom_components.unihome.ws.common import _save_gateway_entry
    from custom_components.unihome.ws.ecosystems import ws_haier_save, ws_sgcc_save
    from custom_components.unihome.ws.gateway import (
        ws_central_host_clear,
        ws_central_ssh_probe,
        ws_central_ssh_save,
    )
    from homeassistant.config_entries import ConfigEntry

    pins_seed = {
        "10.0.0.1": {"sha256": "fp1", "host": "10.0.0.1", "hub_key": "10.0.0.1"},
        "10.0.0.1:8883": {"sha256": "fp1p", "host": "10.0.0.1", "hub_key": "10.0.0.1:8883"},
        "hub-primary": {"sha256": "fp1k", "host": "10.0.0.1", "hub_key": "hub-primary"},
        "10.0.0.10": {"sha256": "fp10", "host": "10.0.0.10", "hub_key": "10.0.0.10"},
        "10.0.0.100:8883": {"sha256": "fp100", "host": "10.0.0.100", "hub_key": "10.0.0.100:8883"},
    }
    retrusted: list[str | None] = []

    class _FakeCp:
        def retrust(self, target: str | None = None) -> bool:
            retrusted.append(target)
            return True

    entry = ConfigEntry(
        domain=DOMAIN,
        options={
            "central_hosts": [
                {"host": "10.0.0.1", "port": 18883},
                {"host": "10.0.0.10", "port": 18883},
            ],
            "central_pins": dict(pins_seed),
            "gateways": ["corrupt-item", {"host": "10.0.0.5"}],
        },
    )
    rt = SimpleNamespace(
        entry=entry,
        options=entry.options,
        applied_options={"central_pins": dict(pins_seed)},
        option=lambda k: entry.options.get(k),
        central_ssh_payload=lambda d: {"enabled": d["central_ssh"]["enabled"]},
        _router_transports=lambda: [("central_mips", SimpleNamespace(cert_provider=_FakeCp()))],
        sgcc=SimpleNamespace(start=lambda: None, async_status_payload=lambda: _coro({"ok": True})),
    )
    entry.runtime_data = rt
    hass.config_entries.entries[entry.entry_id] = entry

    # 8a) Clearing 10.0.0.1 removes 10.0.0.1, 10.0.0.1:8883, and hub-primary, keeping 10.0.0.10 & 10.0.0.100:8883
    conn = _WsConn()
    ws_central_host_clear(hass, conn, {"id": 1, "type": "unihome/central_host_clear", "host": "10.0.0.1", "retrust": True})
    assert conn.results[1]["retrust_cleared"] is True
    remaining_pins = entry.options["central_pins"]
    assert set(remaining_pins) == {"10.0.0.10", "10.0.0.100:8883"}
    assert "hub-primary" in retrusted
    assert "10.0.0.10" not in retrusted

    # 8b) Bool / zero / out-of-range ports rejected in ws_central_ssh_probe and ws_central_ssh_save
    ws_central_ssh_probe(hass, conn, {"id": 2, "type": "unihome/central_ssh_probe", "host": "10.0.0.2", "port": True})
    await conn.flush()
    assert conn.errors[2][0] == "invalid_settings"
    ws_central_ssh_probe(hass, conn, {"id": 3, "type": "unihome/central_ssh_probe", "host": "10.0.0.2", "lan_port": 0})
    await conn.flush()
    assert conn.errors[3][0] == "invalid_settings"
    ws_central_ssh_save(hass, conn, {"id": 4, "type": "unihome/central_ssh_save", "host": "10.0.0.2", "port": False})
    assert conn.errors[4][0] == "invalid_settings"
    ws_central_ssh_save(hass, conn, {"id": 5, "type": "unihome/central_ssh_save", "host": "10.0.0.2", "remote_port": True})
    assert conn.errors[5][0] == "invalid_settings"

    # 8c) ws_haier_save, ws_sgcc_save, and _save_gateway_entry input validation
    ws_haier_save(hass, conn, {"id": 6, "type": "unihome/haier_save", "host": "10.0.0.9", "port": 0})
    assert conn.errors[6][0] == "invalid_args"
    ws_haier_save(hass, conn, {"id": 7, "type": "unihome/haier_save", "host": "10.0.0.9", "port": True})
    assert conn.errors[7][0] == "invalid_args"
    ws_sgcc_save(hass, conn, {"id": 8, "type": "unihome/sgcc_save", "daily_budget": True})
    await conn.flush()
    assert conn.errors[8][0] == "invalid_args"

    rt.options = entry.options
    _save_gateway_entry(hass, rt, "10.0.0.6", {"host": "10.0.0.6", "model": "lumi.gateway.mgl03"})
    assert entry.options["gateways"] == [{"host": "10.0.0.5"}, {"host": "10.0.0.6", "model": "lumi.gateway.mgl03"}]


async def _coro(val: Any) -> Any:
    return val


# ------------------------------------------------------------------ 9. Diagnostics redaction gaps


async def test_diagnostics_masks_endpoints_port_keys_mqtt_host_pass_token_and_steward_answer(hass):
    from custom_components.unihome.const import DOMAIN
    from custom_components.unihome.diagnostics import (
        REDACTED,
        async_get_config_entry_diagnostics,
        redact,
    )
    from homeassistant.config_entries import ConfigEntry

    raw = {
        "pass_token": "secret-pass-token-value",
        "central_pins": {
            "198.51.100.12:8883": {"sha256": "deadbeef"},
            "[2001:db8:abcd::9]:18883": {"sha256": "cafebabe"},
        },
        "ecosystems": {
            "lan_iot": {"mqtt_host": "198.51.100.55", "mqtt_port": 1883},
            "thread": {"otbr_url": "http://198.51.100.60:8081"},
            "zigbee": {"z2m_url": "http://[2001:db8::77]:8080"},
            "matter": {"server_url": "ws://203.0.113.9:5580/ws"},
        },
        "paths": [
            {"name": "zhonghong", "instance_id": "zhonghong:203.0.113.42:4196"},
            {"name": "gateway_root", "instance_id": "198.51.100.88:1883"},
        ],
        "xhub": {"broker": "198.51.100.5:1883", "hub_http": "http://198.51.100.5:18088"},
        "ai": {"base_url": "http://203.0.113.20:11434/v1"},
    }
    out = redact(raw)
    dumped = json.dumps(out)
    for leaked in (
        "secret-pass-token-value",
        "198.51.100.12",
        "2001:db8:abcd::9",
        "198.51.100.55",
        "198.51.100.60",
        "2001:db8::77",
        "203.0.113.9",
        "203.0.113.42",
        "198.51.100.88",
        "198.51.100.5",
        "203.0.113.20",
    ):
        assert leaked not in dumped
    assert out["pass_token"] == REDACTED
    assert "198.51.100.x:8883" in out["central_pins"]
    assert "[2001:db8:abcd::x]:18883" in out["central_pins"]
    assert out["ecosystems"]["lan_iot"]["mqtt_host"] == "198.51.100.x"
    assert out["paths"][0]["instance_id"] == "zhonghong:203.0.113.x:4196"
    assert out["ai"]["base_url"] == "http://203.0.113.x:11434/v1"

    # Entry diagnostics strips steward LLM reply text ("answer") while keeping counters
    fake_ai = SimpleNamespace(
        status=lambda: {
            "enabled": True,
            "actions_enabled": True,
            "model": "qwen",
            "detected": False,
            "key_set": True,
            "rules": 1,
            "pending": 0,
            "allowed": ["d1"],
            "steward": {
                "enabled": True,
                "interval_s": 900,
                "last": {"answer": "SENSITIVE-STEWARD-REPLY-TEXT", "error": None, "done": 2, "pending": 0},
            },
        },
        executor=SimpleNamespace(audit=lambda limit=20: []),
    )
    fake_rt = SimpleNamespace(
        status=lambda: {"devices": 0},
        transport_rows=lambda: [],
        stack=SimpleNamespace(snapshot=lambda: {}),
        pins={},
        pending_pins={},
        excluded=set(),
        filters={},
        hub=SimpleNamespace(devices={}, specs=None),
        ai=fake_ai,
        logs=SimpleNamespace(records=[]),
    )
    entry = ConfigEntry(domain=DOMAIN, data={}, options={})
    entry.runtime_data = fake_rt
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert "SENSITIVE-STEWARD-REPLY-TEXT" not in json.dumps(diag)
    assert diag["ai"]["steward"]["last"] == {"error": None, "done": 2, "pending": 0}
