"""Regression tests for v0.6.22 post-audit fixes: G2H Wi-Fi liveness, HomeKit paired, Cloud/BLE/Mesh RTT."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import tests.ha.conftest as _ha_conftest  # noqa: F401
from custom_components.unihome.core.cloud import LiveCloudApi
from custom_components.unihome.ecosystems.bridges import (
    _HK_STORAGE_PAIRED_CACHE,
    inspect_homekit_bridges,
    warm_homekit_storage_paired_cache,
)
from custom_components.unihome.video.g2h import async_probe_host_ports_with_liveness
from custom_components.unihome.video.manager import VideoManager
from unihome.core.bus import EventBus
from unihome.transports.cloud.http_transport import CloudHttpTransport
from unihome.platforms.esphome.native_client import EspHomeNativeClient


def test_g2h_wifi_rst_proves_host_alive_while_timeout_marks_offline(monkeypatch: Any) -> None:
    """TCP ConnectionRefusedError on :23/:554 keeps Wi-Fi G2H camera online; timeout marks offline."""
    mode = {"state": "rst"}

    async def _fake_open_conn(_host: str, _port: int) -> tuple[Any, Any]:
        if mode["state"] == "rst":
            raise ConnectionRefusedError("Connection refused")
        raise TimeoutError("timed out")

    monkeypatch.setattr(asyncio, "open_connection", _fake_open_conn)

    async def _run() -> None:
        open_p, alive = await async_probe_host_ports_with_liveness("192.168.1.88", (23, 554), timeout=0.2)
        assert open_p == set()
        assert alive is True

        opts: dict[str, Any] = {
            "video": {
                "enabled": True,
                "sources": {
                    "g2h_living": {
                        "id": "g2h_living",
                        "name": "客厅摄像头",
                        "kind": "g2h_ram",
                        "host": "192.168.1.88",
                        "port": 554,
                        "enabled": True,
                    }
                },
                "lock_cameras": {},
            }
        }
        rt = SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d), excluded=set())
        mgr = VideoManager(None, SimpleNamespace(options=opts, entry_id="e1"), rt)
        mgr._record_host_ports("192.168.1.88", open_p, replace_ports=(23, 554), push=False, host_alive=alive)
        rows = mgr.collect_panel_device_rows(allow_recheck=False)
        assert len(rows) == 1
        assert rows[0]["online"] is True
        assert rows[0]["path"] == "G2H (待开启 Telnet)"

        # Genuine Wi-Fi power-off / timeout -> offline
        mode["state"] = "timeout"
        open_p2, alive2 = await async_probe_host_ports_with_liveness("192.168.1.88", (23, 554), timeout=0.2)
        assert open_p2 == set() and alive2 is False
        mgr._record_host_ports("192.168.1.88", open_p2, replace_ports=(23, 554), push=False, host_alive=alive2)
        rows2 = mgr.collect_panel_device_rows(allow_recheck=False)
        assert rows2[0]["online"] is False

    asyncio.run(_run())


def test_homekit_bridge_paired_detected_from_hass_data_and_storage(tmp_path: Path) -> None:
    """HomeKit Bridge paired status resolves from hass.data['homekit'] and .storage state fallback."""
    storage_dir = tmp_path / ".storage"
    storage_dir.mkdir(parents=True)
    (storage_dir / "homekit.entry_disk.state").write_text(
        json.dumps({"data": {"paired_clients": {"client-uuid-1": "aa" * 32}}}),
        encoding="utf-8",
    )

    e_mem = SimpleNamespace(
        entry_id="entry_mem",
        title="HASS Bridge:21064",
        source="user",
        data={"port": 21064, "mode": "bridge"},
        options={},
        runtime_data=None,
        disabled_by=None,
        state=SimpleNamespace(name="LOADED"),
    )
    e_disk = SimpleNamespace(
        entry_id="entry_disk",
        title="HASS Bridge:21065",
        source="user",
        data={"port": 21065, "mode": "bridge"},
        options={},
        runtime_data=None,
        disabled_by=None,
        state=SimpleNamespace(name="LOADED"),
    )
    hk_obj = SimpleNamespace(
        _port=21064,
        _homekit_mode="bridge",
        driver=SimpleNamespace(state=SimpleNamespace(paired=False, paired_clients={"ios-1": b"pk"})),
        bridge=SimpleNamespace(accessories={}),
    )
    hass = SimpleNamespace(
        config=SimpleNamespace(config_dir=str(tmp_path), path=lambda rel: str(tmp_path / rel)),
        config_entries=SimpleNamespace(async_entries=lambda dom: [e_mem, e_disk] if dom == "homekit" else []),
        data={"homekit": {"entry_mem": SimpleNamespace(homekit=hk_obj)}},
        states=SimpleNamespace(async_all=lambda: [], get=lambda _e: None),
    )
    _HK_STORAGE_PAIRED_CACHE.clear()
    warm_homekit_storage_paired_cache(hass)
    bridges = {b["entry_id"]: b for b in inspect_homekit_bridges(hass)}
    assert bridges["entry_mem"]["paired"] is True
    assert bridges["entry_mem"]["paired_clients"] == ["ios-1"]
    assert bridges["entry_disk"]["paired"] is True
    assert bridges["entry_disk"]["paired_clients"] == ["client-uuid-1"]


def test_live_cloud_api_forwards_on_http_rtt_and_native_esphome_rtt() -> None:
    """Slotted LiveCloudApi forwards on_http_rtt so CloudHttpTransport records RTT; EspHomeApiClient reads io_hub RTT."""
    inner_api = SimpleNamespace(
        on_http_rtt=None,
        _http_rtt_observed=0,
        max_batch=100,
    )

    async def _dev_list() -> list[Any]:
        inner_api._http_rtt_observed += 1
        cb = inner_api.on_http_rtt
        if callable(cb):
            cb(42.5)
        return []

    inner_api.device_list = _dev_list
    live_api = LiveCloudApi(SimpleNamespace(api=inner_api, report_auth_error=lambda _e: None))
    tr = CloudHttpTransport(EventBus(), live_api)
    asyncio.run(tr.list_devices())
    assert tr.health.rtt_ms_ewma is not None and abs(tr.health.rtt_ms_ewma - 42.5) < 0.1

    cl = EspHomeNativeClient("192.168.1.50", 6053)
    cl._connected = True
    cl._native_conn_id = 7
    cl._io_hub = SimpleNamespace(esphome_rtt_ms=lambda cid: 2.4 if cid == 7 else None)
    assert cl.rtt_ms == 2.4


def test_runtime_transport_rows_populates_esphome_mesh_and_ble_rtt() -> None:
    """transport_rows() surfaces live RTT for esphome_mesh (proxy pool) and ble (BLE proxy / local)."""
    from custom_components.unihome.runtime import UniHomeRuntime

    mesh_tr = SimpleNamespace(
        kind="esphome_mesh",
        supports_push=True,
        can_reach=lambda _did: True,
        health=SimpleNamespace(
            kind="esphome_mesh",
            connected=True,
            state="connected",
            rtt_ms_ewma=None,
            errors=0,
            last_error="",
            last_error_type="",
            instance_id="",
        ),
        pool=SimpleNamespace(best_proxy_rtt_ms=lambda: 3.2),
    )
    esp_node = SimpleNamespace(
        connected=True,
        device_info={"bluetooth_proxy_feature_flags": 7},
        client=SimpleNamespace(rtt_ms=2.6),
    )
    fake_rt = SimpleNamespace(
        stack=SimpleNamespace(
            transports=[mesh_tr],
            status_rows=lambda: [],
            ble=SimpleNamespace(stats={"frames": 12}, can_reach=lambda _did: True),
            ble_source=SimpleNamespace(active=False),
        ),
        hub=SimpleNamespace(devices={"blt.3.abc": object()}, sources=lambda _did: ["ble"]),
        _router_transports=lambda: [("esphome_mesh", mesh_tr)],
        _esphome=SimpleNamespace(_nodes={"n1": esp_node}, _ble_adv_callback=lambda *_a: None),
        is_esphome_enabled=lambda: True,
        excluded=set(),
    )
    rows = {r["kind"]: r for r in UniHomeRuntime.transport_rows(fake_rt)}
    assert rows["esphome_mesh"]["rtt_ms"] == 3.2
    assert rows["ble"]["rtt_ms"] == 2.6


def test_esphome_mesh_separates_gateway_link_rtt_from_ble_air_ack() -> None:
    """BLE Mesh 485ms air-interface ACK must not poison gateway link rtt_ms_ewma or Overview card."""
    from custom_components.unihome.runtime import UniHomeRuntime
    from unihome.transports.esphome_mesh.state import MeshStateStore
    from unihome.transports.esphome_mesh.transport import EspHomeMeshTransport

    tr = EspHomeMeshTransport(EventBus(), MeshStateStore())
    tr.health.connected = True
    tr.health.state = "connected"
    tr.pool.best_proxy_rtt_ms = lambda: 4.2  # type: ignore[method-assign]
    tr._record_link_rtt(485.0, "mesh_dev_1")
    tr._record_ack_rtt("mesh_dev_1", 485.0, bearer="adv_0x2a")

    assert tr.health.rtt_ms_ewma == 4.2
    assert tr.pop_op_rtt_ms("mesh_dev_1") == 4.2
    assert tr.avg_ack_ms == 485.0

    # Even if rtt_ms_ewma had an old 485ms seed, transport_rows() prefers live best_proxy_rtt_ms()
    tr.health.rtt_ms_ewma = 485.0
    fake_rt = SimpleNamespace(
        stack=SimpleNamespace(transports=[tr], status_rows=lambda: [], ble=None, ble_source=None),
        hub=SimpleNamespace(devices={}, sources=lambda _did: []),
        _router_transports=lambda: [("esphome_mesh", tr)],
        _esphome=None,
        is_esphome_enabled=lambda: False,
        excluded=set(),
    )
    rows = {r["kind"]: r for r in UniHomeRuntime.transport_rows(fake_rt)}
    assert rows["esphome_mesh"]["rtt_ms"] == 4.2
