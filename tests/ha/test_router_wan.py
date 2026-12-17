"""Tests for P1-5 UPnP IGD router WAN coordinator, entities, and entity adoption."""
from __future__ import annotations

from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from types import SimpleNamespace
from typing import Any

import pytest

from homeassistant.helpers import entity_registry as er  # noqa: E402
from homeassistant.helpers.update_coordinator import UpdateFailed  # noqa: E402

from custom_components.unihome.const import DOMAIN  # noqa: E402
from custom_components.unihome.ecosystems.router_wan import (  # noqa: E402
    ROUTER_WAN_SENSORS,
    RouterWanBinarySensor,
    RouterWanCoordinator,
    RouterWanSensor,
    async_adopt_upnp_router_entities,
    resolve_router_wan_host,
)


def _make_entry(
    entry_id: str = "uh_1",
    options: dict[str, Any] | None = None,
) -> Any:
    return SimpleNamespace(
        entry_id=entry_id,
        domain=DOMAIN,
        options=options or {},
        data={},
        state="loaded",
    )


def test_resolve_router_wan_host_fallback() -> None:
    assert resolve_router_wan_host(_make_entry(options={"router_wan": {"host": "192.168.31.1"}, "central_ssh": {"host": "10.0.0.1"}})) == "192.168.31.1"
    assert resolve_router_wan_host(_make_entry(options={"central_ssh": {"host": "192.168.31.2"}})) == "192.168.31.2"
    assert resolve_router_wan_host(_make_entry(options={})) == ""


async def test_router_wan_coordinator_executor_poll_and_rediscovery(
    hass: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exec_calls: list[str] = []

    async def _spy_exec(fn: Any, *args: Any) -> Any:
        exec_calls.append(getattr(fn, "__name__", str(fn)))
        return fn(*args)

    hass.async_add_executor_job = _spy_exec

    desc_calls: list[str] = []
    poll_calls: list[str] = []
    fail_old_poll = {"flag": False}

    class _FakeCore:
        @staticmethod
        def upnp_igd_discover(timeout_ms: int = 1500, target_host: str | None = None) -> list[str]:
            assert timeout_ms == 1500
            assert target_host == "192.168.31.1"
            return ["http://192.168.31.1:49152/rootDesc.xml"]

        @staticmethod
        def upnp_igd_fetch_description(location_url: str, timeout_ms: int = 3000) -> dict[str, Any]:
            desc_calls.append(location_url)
            port = "49152" if "49152" in location_url else "5351"
            return {
                "friendly_name": "Xiaomi Router BE6500",
                "manufacturer": "Xiaomi",
                "model_name": "RN06",
                "udn": "uuid:router-be6500",
                "wan_conn_service_type": "urn:schemas-upnp-org:service:WANIPConnection:1",
                "wan_conn_control_url": f"http://192.168.31.1:{port}/ctl/IPConn",
                "wan_cfg_control_url": f"http://192.168.31.1:{port}/ctl/CmnIfCfg",
            }

        @staticmethod
        def upnp_igd_poll_status(
            wan_conn_control_url: str,
            wan_conn_service_type: str,
            wan_cfg_control_url: str | None = None,
            timeout_ms: int = 3000,
        ) -> dict[str, Any]:
            poll_calls.append(wan_conn_control_url)
            if fail_old_poll["flag"] and ":5351/" in wan_conn_control_url:
                raise RuntimeError("connection refused")
            return {
                "connected": True,
                "connection_status": "Connected",
                "last_connection_error": "ERROR_NONE",
                "uptime_s": 12345,
                "external_ip": "203.0.113.8",
                "physical_link_status": "Up",
                "bytes_received": 987654321,
                "bytes_sent": 123456789,
            }

        @staticmethod
        def miwifi_fetch_init_info(host: str, timeout_ms: int = 2000) -> str:
            return json.dumps({"code": 0, "mac": "aa:bb:cc:dd:ee:ff", "routername": "MiWiFi"})

    monkeypatch.setattr(
        "custom_components.unihome.ecosystems.router_wan.get_native_core",
        lambda: _FakeCore,
    )

    entry = _make_entry(options={"router_wan": {"host": "192.168.31.1"}})
    coord = RouterWanCoordinator(hass, entry)
    assert coord.update_interval == timedelta(seconds=60)

    data1 = await coord._async_update_data()
    coord.data = data1
    assert data1["connected"] is True
    assert data1["external_ip"] == "203.0.113.8"
    assert desc_calls == ["http://192.168.31.1:5351/rootDesc.xml"]
    assert poll_calls == ["http://192.168.31.1:5351/ctl/IPConn"]
    assert "upnp_igd_fetch_description" in exec_calls
    assert "upnp_igd_poll_status" in exec_calls
    assert "miwifi_fetch_init_info" in exec_calls

    # Second refresh uses cached description without re-fetching XML.
    data2 = await coord._async_update_data()
    assert len(desc_calls) == 1
    assert len(poll_calls) == 2
    assert data2["uptime_s"] == 12345

    # Simulate router reboot onto port 49152: poll on 5351 fails -> automatic SSDP rediscovery.
    fail_old_poll["flag"] = True
    data3 = await coord._async_update_data()
    assert data3["connected"] is True
    assert coord.description is not None
    assert ":49152/" in coord.description["wan_conn_control_url"]
    assert poll_calls[-1] == "http://192.168.31.1:49152/ctl/IPConn"

    # Entities reflect coordinator data & HA metadata.
    bs = RouterWanBinarySensor(coord)
    assert bs.has_entity_name is True
    assert bs.unique_id == "router_wan_192.168.31.1_wan_status"
    assert bs.is_on is True
    assert ("unihome", "router_wan_192.168.31.1") in bs.device_info["identifiers"]
    assert ("mac", "aa:bb:cc:dd:ee:ff") in bs.device_info["connections"]

    sensors = {desc.key: RouterWanSensor(coord, desc) for desc in ROUTER_WAN_SENSORS}
    assert sensors["external_ip"].entity_description.entity_registry_enabled_default is True
    assert sensors["external_ip"].native_value == "203.0.113.8"
    assert sensors["uptime"].entity_description.entity_registry_enabled_default is False
    assert sensors["uptime"].native_value == 12345
    assert sensors["bytes_received"].entity_description.entity_registry_enabled_default is False
    assert sensors["bytes_received"].native_value == 987654321
    assert sensors["bytes_sent"].entity_description.entity_registry_enabled_default is False
    assert sensors["bytes_sent"].native_value == 123456789

    # Failure across both poll and rediscovery raises UpdateFailed.
    monkeypatch.setattr(_FakeCore, "upnp_igd_discover", staticmethod(lambda *_a: []))
    monkeypatch.setattr(
        _FakeCore,
        "upnp_igd_fetch_description",
        staticmethod(lambda *_a: (_ for _ in ()).throw(RuntimeError("unreachable"))),
    )
    monkeypatch.setattr(
        _FakeCore,
        "upnp_igd_poll_status",
        staticmethod(lambda *_a: (_ for _ in ()).throw(RuntimeError("offline"))),
    )
    with pytest.raises(UpdateFailed):
        await coord._async_update_data()


async def test_router_wan_real_native_http_igd_roundtrip(hass: Any) -> None:
    """Exercise real Rust upnp_igd_fetch_description & upnp_igd_poll_status via RouterWanCoordinator."""
    import asyncio

    if not hasattr(hass, "async_add_executor_job"):
        hass.async_add_executor_job = asyncio.to_thread
    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, *_a: Any) -> None:
            return

        def do_GET(self) -> None:
            if self.path == "/rootDesc.xml":
                xml = (
                    b'<?xml version="1.0"?><root><device>'
                    b"<friendlyName>Test IGD</friendlyName>"
                    b"<manufacturer>Xiaomi</manufacturer>"
                    b"<modelName>RA80</modelName>"
                    b"<UDN>uuid:test-igd-1</UDN>"
                    b"<deviceList><device><serviceList>"
                    b"<service><serviceType>urn:schemas-upnp-org:service:WANCommonInterfaceConfig:1</serviceType>"
                    b"<controlURL>/ctl/Cmn</controlURL></service>"
                    b"</serviceList><deviceList><device><serviceList>"
                    b"<service><serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType>"
                    b"<controlURL>/ctl/IPConn</controlURL></service>"
                    b"</serviceList></device></deviceList></device></deviceList>"
                    b"</device></root>"
                )
                self.send_response(200)
                self.send_header("Content-Type", "text/xml")
                self.send_header("Content-Length", str(len(xml)))
                self.end_headers()
                self.wfile.write(xml)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            if length:
                self.rfile.read(length)
            action = self.headers.get("SOAPAction", "")
            if "GetStatusInfo" in action:
                body = (
                    "<s:Envelope><s:Body><u:GetStatusInfoResponse>"
                    "<NewConnectionStatus>Connected</NewConnectionStatus>"
                    "<NewLastConnectionError>ERROR_NONE</NewLastConnectionError>"
                    "<NewUptime>420</NewUptime>"
                    "</u:GetStatusInfoResponse></s:Body></s:Envelope>"
                )
            elif "GetExternalIPAddress" in action:
                body = (
                    "<s:Envelope><s:Body><u:GetExternalIPAddressResponse>"
                    "<NewExternalIPAddress>198.51.100.2</NewExternalIPAddress>"
                    "</u:GetExternalIPAddressResponse></s:Body></s:Envelope>"
                )
            elif "GetCommonLinkProperties" in action:
                body = (
                    "<s:Envelope><s:Body><u:GetCommonLinkPropertiesResponse>"
                    "<NewPhysicalLinkStatus>Up</NewPhysicalLinkStatus>"
                    "</u:GetCommonLinkPropertiesResponse></s:Body></s:Envelope>"
                )
            elif "GetTotalBytesReceived" in action:
                body = (
                    "<s:Envelope><s:Body><u:GetTotalBytesReceivedResponse>"
                    "<NewTotalBytesReceived>1024</NewTotalBytesReceived>"
                    "</u:GetTotalBytesReceivedResponse></s:Body></s:Envelope>"
                )
            else:
                body = (
                    "<s:Envelope><s:Body><u:GetTotalBytesSentResponse>"
                    "<NewTotalBytesSent>2048</NewTotalBytesSent>"
                    "</u:GetTotalBytesSentResponse></s:Body></s:Envelope>"
                )
            raw = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/xml")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        entry = _make_entry(
            options={
                "router_wan": {
                    "host": "127.0.0.1",
                    "location_url": f"http://127.0.0.1:{port}/rootDesc.xml",
                }
            }
        )
        coord = RouterWanCoordinator(hass, entry)
        data = await coord._async_update_data()
        assert data["connected"] is True
        assert data["external_ip"] == "198.51.100.2"
        assert data["uptime_s"] == 420
        assert data["bytes_received"] == 1024
        assert data["bytes_sent"] == 2048
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2)


async def test_adopt_upnp_router_entities_preserves_entity_ids(hass: Any) -> None:
    ereg = er.async_get(hass)
    upnp_entry = SimpleNamespace(entry_id="upnp_1", domain="upnp", state="loaded")
    uh_entry = _make_entry(entry_id="uh_1", options={"router_wan": {"host": "192.168.31.1"}})
    hass.config_entries.entries["upnp_1"] = upnp_entry
    hass.config_entries.entries["uh_1"] = uh_entry

    e_wan = ereg.async_get_or_create(
        "binary_sensor",
        "upnp",
        "uuid:1_wan_status",
        config_entry=upnp_entry,
        suggested_object_id="miwifi_router_wan_status",
    )
    e_ip = ereg.async_get_or_create(
        "sensor",
        "upnp",
        "uuid:1_external_ip",
        config_entry=upnp_entry,
        suggested_object_id="miwifi_router_external_ip",
    )
    e_other = ereg.async_get_or_create(
        "sensor",
        "upnp",
        "uuid:1_packets_rx",
        config_entry=upnp_entry,
        suggested_object_id="miwifi_router_packets_received",
    )
    # Mark entities as loaded until upnp_1 is unloaded, matching HA Core entity_sources guard.
    ereg._loaded_sources = {e_wan.entity_id, e_ip.entity_id, e_other.entity_id}  # type: ignore[attr-defined]

    unloaded: list[str] = []

    async def _fake_unload(entry_id: str) -> bool:
        unloaded.append(entry_id)
        hass.config_entries.entries[entry_id].state = "not_loaded"
        ereg._loaded_sources.clear()  # type: ignore[attr-defined]
        return True

    hass.config_entries.async_unload = _fake_unload

    adopted = await async_adopt_upnp_router_entities(hass, uh_entry)
    assert unloaded == ["upnp_1"]
    assert adopted == [
        "binary_sensor.miwifi_router_wan_status",
        "sensor.miwifi_router_external_ip",
    ]
    assert ereg.async_get("binary_sensor.miwifi_router_wan_status").platform == DOMAIN
    assert ereg.async_get("binary_sensor.miwifi_router_wan_status").config_entry_id == "uh_1"
    assert ereg.async_get("binary_sensor.miwifi_router_wan_status").unique_id == "router_wan_192.168.31.1_wan_status"
    assert ereg.async_get("sensor.miwifi_router_external_ip").platform == DOMAIN
    assert ereg.async_get("sensor.miwifi_router_external_ip").unique_id == "router_wan_192.168.31.1_external_ip"
    # Unrelated UPnP entities remain untouched.
    assert ereg.async_get("sensor.miwifi_router_packets_received").platform == "upnp"


async def test_router_wan_coordinator_update_interval_scheduling(hass: Any) -> None:
    """Exercise real DataUpdateCoordinator _schedule_refresh/_unschedule_refresh via apply_options()."""
    entry = _make_entry(options={"router_wan": {"host": "192.168.31.1", "enabled": True, "scan_interval_s": 45}})
    coord = RouterWanCoordinator(hass, entry)
    assert coord.update_interval == timedelta(seconds=45)

    unsub = coord.async_add_listener(lambda: None)
    assert coord._unsub_refresh is not None

    # Disabling via apply_options must both clear update_interval AND unschedule the timer.
    entry.options = {"router_wan": {"host": "192.168.31.1", "enabled": False, "scan_interval_s": 45}}
    res_off = coord.apply_options()
    assert res_off["enabled"] is False
    assert coord.update_interval is None
    assert coord._unsub_refresh is None

    # Re-enabling reschedules the timer cleanly.
    entry.options = {"router_wan": {"host": "192.168.31.1", "enabled": True, "scan_interval_s": 30}}
    res_on = coord.apply_options()
    assert res_on["enabled"] is True
    assert coord.update_interval == timedelta(seconds=30)
    assert coord._unsub_refresh is not None

    unsub()
    await coord.async_shutdown()
    assert coord._unsub_refresh is None


async def test_router_wan_skips_cfg_soap_when_byte_counters_disabled(
    hass: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Skip WANCommonInterfaceConfig SOAP calls when both byte-counter sensors are disabled."""
    import asyncio

    if not hasattr(hass, "async_add_executor_job"):
        hass.async_add_executor_job = asyncio.to_thread

    seen_cfg_urls: list[str | None] = []

    class _FakeCore:
        @staticmethod
        def upnp_igd_discover(timeout_ms: int = 1500, target_host: str | None = None) -> list[str]:
            return ["http://192.168.31.1:5351/rootDesc.xml"]

        @staticmethod
        def upnp_igd_fetch_description(location_url: str, timeout_ms: int = 3000) -> dict[str, Any]:
            return {
                "friendly_name": "MiWiFi",
                "manufacturer": "Xiaomi",
                "model_name": "RD08",
                "udn": "uuid:router-1",
                "wan_conn_service_type": "urn:schemas-upnp-org:service:WANIPConnection:1",
                "wan_conn_control_url": "http://192.168.31.1:5351/ctl/IPConn",
                "wan_cfg_control_url": "http://192.168.31.1:5351/ctl/CmnIfCfg",
            }

        @staticmethod
        def upnp_igd_poll_status(
            wan_conn_control_url: str,
            wan_conn_service_type: str,
            wan_cfg_control_url: str | None = None,
            timeout_ms: int = 3000,
        ) -> dict[str, Any]:
            seen_cfg_urls.append(wan_cfg_control_url)
            return {"connected": True, "external_ip": "198.51.100.9"}

        @staticmethod
        def miwifi_fetch_init_info(host: str, timeout_ms: int = 2000) -> str:
            return "{}"

    monkeypatch.setattr(
        "custom_components.unihome.ecosystems.router_wan.get_native_core",
        lambda: _FakeCore,
    )

    ereg = er.async_get(hass)
    uh_entry = _make_entry(
        options={"router_wan": {"host": "192.168.31.1", "location": "http://192.168.31.1:5351/rootDesc.xml"}}
    )
    e_rx = ereg.async_get_or_create("sensor", DOMAIN, "router_wan_192.168.31.1_bytes_received", config_entry=uh_entry)
    e_tx = ereg.async_get_or_create("sensor", DOMAIN, "router_wan_192.168.31.1_bytes_sent", config_entry=uh_entry)
    e_rx.disabled_by = "integration"
    e_tx.disabled_by = "integration"

    coord = RouterWanCoordinator(hass, uh_entry)
    assert coord._location_url == "http://192.168.31.1:5351/rootDesc.xml"
    assert coord._wants_wan_cfg() is False
    await coord._async_update_data()
    assert seen_cfg_urls[-1] is None

    e_rx.disabled_by = None
    assert coord._wants_wan_cfg() is True
    await coord._async_update_data()
    assert seen_cfg_urls[-1] == "http://192.168.31.1:5351/ctl/CmnIfCfg"

