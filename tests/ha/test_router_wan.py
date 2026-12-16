"""Tests for P1-5 UPnP IGD router WAN coordinator, entities, and entity adoption."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sys
import threading
import types
from types import SimpleNamespace
from typing import Any

import pytest


def _ensure_router_wan_ha_stubs() -> None:
    """Populate minimal HA classes absent in tests/ha/stubs without affecting real HA."""
    import homeassistant.components.binary_sensor as ha_bs
    import homeassistant.components.sensor as ha_s
    import homeassistant.const as ha_const
    import homeassistant.helpers as ha_helpers
    import homeassistant.helpers.device_registry as ha_dr
    import homeassistant.helpers.entity_registry as ha_er

    if not hasattr(ha_bs.BinarySensorDeviceClass, "CONNECTIVITY"):
        ha_bs.BinarySensorDeviceClass.CONNECTIVITY = "connectivity"  # type: ignore[attr-defined]
    if not hasattr(ha_bs, "BinarySensorEntityDescription"):
        @dataclass(frozen=True)
        class BinarySensorEntityDescription:
            key: str
            translation_key: str | None = None
            device_class: Any = None
            entity_category: Any = None
            entity_registry_enabled_default: bool = True

        ha_bs.BinarySensorEntityDescription = BinarySensorEntityDescription  # type: ignore[attr-defined]

    if not hasattr(ha_s, "SensorEntityDescription"):
        @dataclass(frozen=True)
        class SensorEntityDescription:
            key: str
            translation_key: str | None = None
            icon: str | None = None
            native_unit_of_measurement: str | None = None
            device_class: Any = None
            state_class: Any = None
            entity_category: Any = None
            entity_registry_enabled_default: bool = True

        ha_s.SensorEntityDescription = SensorEntityDescription  # type: ignore[attr-defined]
    if not hasattr(ha_s.SensorDeviceClass, "DURATION"):
        ha_s.SensorDeviceClass.DURATION = "duration"  # type: ignore[attr-defined]
    if not hasattr(ha_s.SensorDeviceClass, "DATA_SIZE"):
        ha_s.SensorDeviceClass.DATA_SIZE = "data_size"  # type: ignore[attr-defined]
    if not hasattr(ha_const, "UnitOfTime"):
        class UnitOfTime:
            SECONDS = "s"

        ha_const.UnitOfTime = UnitOfTime  # type: ignore[attr-defined]
    if not hasattr(ha_const, "UnitOfInformation"):
        class UnitOfInformation:
            BYTES = "B"

        ha_const.UnitOfInformation = UnitOfInformation  # type: ignore[attr-defined]
    if not hasattr(ha_dr, "CONNECTION_NETWORK_MAC"):
        ha_dr.CONNECTION_NETWORK_MAC = "mac"  # type: ignore[attr-defined]

    if not hasattr(ha_er.EntityRegistry, "async_update_entity_platform"):
        def async_update_entity_platform(
            self: Any,
            entity_id: str,
            new_platform: str,
            *,
            new_config_entry_id: str | None = None,
            new_unique_id: str | None = None,
            **_kw: Any,
        ) -> Any:
            if entity_id in getattr(self, "_loaded_sources", set()):
                raise ValueError("Only entities that haven't been loaded can be migrated")
            ent = self.entities[entity_id]
            if new_unique_id is not None:
                ent.unique_id = new_unique_id
            if new_config_entry_id is not None:
                ent.config_entry_id = new_config_entry_id
            ent.platform = new_platform
            return ent

        ha_er.EntityRegistry.async_update_entity_platform = async_update_entity_platform  # type: ignore[attr-defined]

    if "homeassistant.helpers.update_coordinator" not in sys.modules:
        try:
            from homeassistant.helpers import update_coordinator as _uc  # noqa: F401
        except ImportError:
            uc_mod = types.ModuleType("homeassistant.helpers.update_coordinator")

            class UpdateFailed(Exception):
                pass

            class DataUpdateCoordinator:
                def __init__(
                    self,
                    hass: Any,
                    logger: Any,
                    *,
                    config_entry: Any = None,
                    name: str = "",
                    update_interval: timedelta | None = None,
                ) -> None:
                    self.hass = hass
                    self.logger = logger
                    self.config_entry = config_entry
                    self.name = name
                    self.update_interval = update_interval
                    self.data: Any = None
                    self.last_update_success = True

                async def async_refresh(self) -> None:
                    self.data = await self._async_update_data()

                async def _async_update_data(self) -> Any:
                    raise NotImplementedError

                def __class_getitem__(cls, _item: Any) -> Any:
                    return cls

            class CoordinatorEntity:
                def __init__(self, coordinator: Any, context: Any = None) -> None:
                    self.coordinator = coordinator
                    self.coordinator_context = context

                @property
                def available(self) -> bool:
                    return getattr(self.coordinator, "last_update_success", True)

                def __class_getitem__(cls, _item: Any) -> Any:
                    return cls

            uc_mod.UpdateFailed = UpdateFailed  # type: ignore[attr-defined]
            uc_mod.DataUpdateCoordinator = DataUpdateCoordinator  # type: ignore[attr-defined]
            uc_mod.CoordinatorEntity = CoordinatorEntity  # type: ignore[attr-defined]
            sys.modules["homeassistant.helpers.update_coordinator"] = uc_mod
            ha_helpers.update_coordinator = uc_mod  # type: ignore[attr-defined]


_ensure_router_wan_ha_stubs()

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
    assert coord.update_interval == timedelta(seconds=30)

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
