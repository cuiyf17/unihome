# ruff: noqa: E402, F401, F811, F821, F822
"""Round 2 audit regression & coverage tests for slice S13_r2_cc_ha."""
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
from pathlib import Path
import socket
import sys
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import HomeAssistantError

from custom_components.unihome import (
    _apply_live_options,
    _can_apply_options_live,
    const as unihome_const,
    services as unihome_services,
)
from custom_components.unihome.bridges.omni_bridge import SmartCoreOmniManager
from custom_components.unihome.camera import UniHomeCamera, UniHomeDirectCamera
from custom_components.unihome.const import DOMAIN, LIVE_KEYS, SERVICES
from custom_components.unihome.core.device_notices import DeviceNotices
from custom_components.unihome.core.light_groups import UniHomeLightGroupEntity
from custom_components.unihome.core.mesh_self_heal import MeshResetSelfHealer
from custom_components.unihome.core.stack_adapter import (
    DiscoveredCentralHubs,
    _scan_yaml_bt_proxies,
)
from custom_components.unihome.ws import migration as ws_mig
from custom_components.unihome.ws import smartcore as ws_sc
from unihome.core.entities import EntityDesc, Platform, PropRef
from unihome.core.types import DeviceInfo, TransportKind

from .conftest import FakeConnection, light_info
_load_split_part('_test_r2_cc_ha_part_1', globals())
_load_split_part('_test_r2_cc_ha_part_2', globals())


# ------------------------------------------------------------------ R2[38]: omni_bridge.py _resolve_eids_for_did & _drain_loop


async def test_r2_38_omni_resolve_eids_for_did_and_drain_loop(hass, monkeypatch: pytest.MonkeyPatch) -> None:
    mgr_objs = {
        "k1": SimpleNamespace(did="d_obj", entity_id="light.from_obj"),
        "k2": SimpleNamespace(did="d_other", entity_id="light.other"),
    }
    bo_desc = EntityDesc(platform=Platform.SWITCH, key="switch_2", siid=2, name="Switch", disabled=False)
    bo_desc_dis = EntityDesc(platform=Platform.SWITCH, key="switch_3", siid=3, name="Disabled", disabled=True)

    class _Mgr:
        objects = mgr_objs
        descs = {"d_bo": [bo_desc, bo_desc_dis]}

        @staticmethod
        def entity_rows(did: str) -> list[dict[str, str]]:
            return [{"entity_id": "sensor.from_row"}] if did == "d_row" else []

    rt = SimpleNamespace(hass=hass, manager=_Mgr(), bridge_only={"d_bo"})
    omni = SmartCoreOmniManager(hass, rt)

    # 1. mgr.objects lookup + cache hit
    assert omni._resolve_eids_for_did("d_obj") == ("light.from_obj",)
    mgr_objs.clear()
    assert omni._resolve_eids_for_did("d_obj") == ("light.from_obj",)

    # 2. mgr.entity_rows fallback
    assert omni._resolve_eids_for_did("d_row") == ("sensor.from_row",)

    # 3. bridge_only fallback (skips disabled descs and populates _bridge_only_desc_map)
    bo_eids = omni._resolve_eids_for_did("d_bo")
    assert len(bo_eids) == 1
    assert omni._bridge_only_desc_map[bo_eids[0]] == ("d_bo", bo_desc)

    # 4. _drain_loop handles active batch, idle backoff, and stop
    seq = iter([True, False, False])
    sleep_calls: list[float] = []

    async def _fake_drain_once(_self: Any) -> bool:
        try:
            return next(seq)
        except StopIteration:
            omni._stopped = True
            return False

    async def _fake_sleep(sec: float) -> None:
        sleep_calls.append(sec)

    monkeypatch.setattr(SmartCoreOmniManager, "_drain_once", _fake_drain_once)
    monkeypatch.setattr("custom_components.unihome.bridges.omni_bridge.asyncio.sleep", _fake_sleep)
    await omni._drain_loop()
    assert len(sleep_calls) >= 2
    assert sleep_calls[1] > sleep_calls[0]


# ------------------------------------------------------------------ DUP[11]: smartcore_hap.py lifecycle


async def test_dup11_smartcore_hap_create_wait_refresh_and_ensure_started(
    hass, harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness.hass.config.config_dir = str(tmp_path)
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    hap = entry.runtime_data.smartcore.hap

    # 1. async_create_bridge isolates import_state and resets _trimmed_import_state
    hap._trimmed_import_state = True
    res = await hap.async_create_bridge(bridge_name="Fresh Bridge", port=0, pincode="123-45-678")
    assert res["ok"] is True
    assert hap._trimmed_import_state is False
    assert hap._config["active"]["import_state"] is None

    # 2. async_refresh_devices advertises mDNS when config_version changes
    adv_calls: list[int] = []

    async def _spy_adv(self: Any, _srv: Any, port: int) -> None:
        adv_calls.append(port)

    monkeypatch.setattr(type(hap), "_async_advertise_mdns", _spy_adv)
    snap = {"entity_id": "light.test_new", "domain": "light", "name": "Test New", "state": "on", "attributes": {}}
    hap.omni._push_snapshots_to_switchboard(hap.omni.switchboard, [snap], "ha")
    await hap.async_refresh_devices(snapshots=[snap])
    assert len(adv_calls) == 1

    # 3. async_ensure_started returns already_running when active, and recovers after stop
    st_running = await hap.async_ensure_started()
    assert st_running["already_running"] is True
    await hap.async_stop()
    assert hap._running is False
    st_restarted = await hap.async_ensure_started()
    assert st_restarted["ok"] is True and hap._running is True
    await hap.async_stop()

    # 4. _wait_port_free: succeeds on ephemeral free port, returns False when bound
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    busy_port = sock.getsockname()[1]
    sock.close()
    assert await hap._wait_port_free(busy_port, timeout_s=0.3) is True

    bound_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    bound_sock.bind(("0.0.0.0", 0))
    held_port = bound_sock.getsockname()[1]
    try:
        assert await hap._wait_port_free(held_port, timeout_s=0.2) is False
    finally:
        bound_sock.close()


# ------------------------------------------------------------------ R2[60] part 2: stack_adapter.py


async def test_r2_60_stack_adapter_scan_yaml_bt_proxies_and_zeroconf_standby_filter(
    hass, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _scan_yaml_bt_proxies("") == []

    y_ok = tmp_path / "proxy1.yaml"
    y_ok.write_text("esphome:\n  name: proxy1\nbluetooth_proxy:\n  active: true\n", encoding="utf-8")
    y_no_bt = tmp_path / "sensor1.yaml"
    y_no_bt.write_text("esphome:\n  name: sensor1\n", encoding="utf-8")

    fake_specs = [
        SimpleNamespace(official_active=True, host="192.168.1.10", yaml_path=str(y_ok), node_id="off1", port=6053),
        SimpleNamespace(official_active=False, host="192.168.1.11", yaml_path=str(y_no_bt), node_id="s1", port=6053),
        SimpleNamespace(
            official_active=False,
            host="192.168.1.12",
            yaml_path=str(y_ok),
            node_id="proxy1",
            port=6053,
            noise_psk="abc123==",
        ),
    ]
    monkeypatch.setattr("unihome.platforms.esphome.scan_yaml_dir", lambda _d: fake_specs)
    proxies = _scan_yaml_bt_proxies(str(tmp_path))
    assert proxies == [
        {
            "host": "192.168.1.12",
            "port": 6053,
            "proxy_id": "proxy1",
            "name": "proxy1",
            "noise_psk": "abc123==",
        }
    ]

    # DiscoveredCentralHubs._from_ha_zeroconf filters standby (usable=False) hubs
    class _FakeDNSPointer:
        def __init__(self, alias: str) -> None:
            self.alias = alias

    class _FakeAsyncServiceInfo:
        def __init__(self, _stype: str, name: str) -> None:
            self.name = name
            self.port = 18883
            if "standby" in name:
                self.properties = {b"profile": b"standby"}
                self.addresses = [socket.inet_aton("192.168.1.99")]
            else:
                self.properties = {b"profile": b"primary"}
                self.addresses = [socket.inet_aton("192.168.1.88")]

        def load_from_cache(self, _zc: Any) -> bool:
            return True

        async def async_request(self, _zc: Any, _timeout_ms: int) -> bool:
            return True

    class _FakeBrowser:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            pass

        async def async_cancel(self) -> None:
            return None

    fake_zc_pkg = SimpleNamespace(
        DNSPointer=_FakeDNSPointer,
        ServiceStateChange=SimpleNamespace(Added="added", Updated="updated"),
    )
    fake_zc_aio = SimpleNamespace(
        AsyncServiceBrowser=_FakeBrowser,
        AsyncServiceInfo=_FakeAsyncServiceInfo,
    )
    fake_zc_inst = SimpleNamespace(
        zeroconf=SimpleNamespace(
            cache=SimpleNamespace(
                async_entries_with_name=lambda _st: [
                    _FakeDNSPointer("hub-standby._miio._tcp.local."),
                    _FakeDNSPointer("hub-primary._miio._tcp.local."),
                ]
            )
        )
    )
    fake_ha_zc = SimpleNamespace(async_get_async_instance=AsyncMock(return_value=fake_zc_inst))
    monkeypatch.setitem(sys.modules, "zeroconf", fake_zc_pkg)
    monkeypatch.setitem(sys.modules, "zeroconf.asyncio", fake_zc_aio)
    monkeypatch.setitem(sys.modules, "homeassistant.components.zeroconf", fake_ha_zc)
    monkeypatch.setattr(
        "unihome.transports.central_mips.mdns.decode_profile",
        lambda p: SimpleNamespace(usable=(p == "primary")),
    )

    hubs = DiscoveredCentralHubs([], hass=hass)
    recs = await hubs._from_ha_zeroconf("_miio._tcp.local.", 0.3)
    assert len(recs) == 1
    assert recs[0].host == "192.168.1.88"
    assert recs[0].port == 18883
    assert hubs._standby_hosts == {"192.168.1.99"}
