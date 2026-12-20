"""Regression tests for Hassbian #306 and #308 (v0.4.5 forum fixes)."""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_ROOT / "tests" / "ha" / "stubs"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from custom_components.unihome import _apply_live_options, _apply_log_level  # noqa: E402
from custom_components.unihome.core.stack_adapter import to_stack_options  # noqa: E402
from custom_components.unihome.runtime import LogBuffer, UniHomeRuntime  # noqa: E402
from custom_components.unihome.ws.ecosystems import _collect_proxies, ws_esphome_action  # noqa: E402
from tests.ha.conftest import hass, light_info  # noqa: E402,F401
from unihome.core.bus import PROP, EventBus  # noqa: E402
from unihome.core.spec import SpecLoader  # noqa: E402
from unihome.core.types import DeviceInfo, PropKey, PropValue, TransportKind  # noqa: E402
from unihome.transports.cloud.mqtt_transport import CloudMqttTransport  # noqa: E402
from unihome.transports.cloud.regions import CloudEndpoints  # noqa: E402
from unihome.transports.gateway_root import GatewayRootConfig, GatewayRootTransport, MqttBridge  # noqa: E402
from unihome.transports.gateway_root.converters import ble as ble_conv  # noqa: E402
from unihome.transports.miio_lan.transport import MiioLanTransport, _Dev, _PrioritySemaphore  # noqa: E402


class _FakeMqtt:
    def __init__(self) -> None:
        self.cb = None
        self.close_cb = None
        self.published: list[tuple[str, bytes]] = []
        self.subscribed: list[str] = []

    def on_message(self, cb) -> None:
        self.cb = cb

    def on_close(self, cb) -> None:
        self.close_cb = cb

    async def connect(self) -> None:
        pass

    async def subscribe(self, topics) -> None:
        self.subscribed.extend(topics)

    async def publish(self, topic: str, payload: bytes, *, qos: int = 0) -> None:
        self.published.append((topic, payload))

    async def disconnect(self) -> None:
        pass


# 1. LogBuffer uppercase levels + _apply_log_level syncing custom_components.unihome


def test_log_buffer_uppercase_and_apply_log_level() -> None:
    buf = LogBuffer(size=10)
    rec = logging.LogRecord(
        name="custom_components.unihome.runtime",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )
    buf.emit(rec)
    assert len(buf.records) == 1
    assert buf.records[0]["level"] == "INFO"

    lg_core = logging.getLogger("unihome")
    lg_cc = logging.getLogger("custom_components.unihome")
    old_core, old_cc = lg_core.level, lg_cc.level
    try:
        _apply_log_level("debug")
        assert lg_core.level == logging.DEBUG
        assert lg_cc.level == logging.DEBUG
        _apply_log_level("warning", preserve_more_verbose=True)
        assert lg_core.level == logging.DEBUG
        assert lg_cc.level == logging.DEBUG
        _apply_log_level("warning")
        assert lg_core.level == logging.WARNING
        assert lg_cc.level == logging.WARNING

        import json
        manifest = json.loads((_ROOT / "custom_components" / "unihome" / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["loggers"] == ["unihome"]
        rest_keys = [k for k in manifest if k not in ("domain", "name")]
        assert rest_keys == sorted(rest_keys)
    finally:
        lg_core.setLevel(old_core)
        lg_cc.setLevel(old_cc)


@pytest.mark.asyncio
async def test_live_options_update_applies_log_level(hass: Any) -> None:
    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt.applied_options = {"log_level": "warning"}
    entry = SimpleNamespace(options={"log_level": "debug"}, runtime_data=rt)
    lg_core = logging.getLogger("unihome")
    lg_cc = logging.getLogger("custom_components.unihome")
    old_core, old_cc = lg_core.level, lg_cc.level
    try:
        await _apply_live_options(hass, entry)
        assert lg_core.level == logging.DEBUG
        assert lg_cc.level == logging.DEBUG
    finally:
        lg_core.setLevel(old_core)
        lg_cc.setLevel(old_cc)


# 2. gateway_root command_ack does NOT mark prop_pushed; MiBeacon v5 without model decodes via objects.py


@pytest.mark.asyncio
async def test_gateway_root_command_ack_does_not_mark_prop_pushed_and_mibeacon_no_model() -> None:
    bus = EventBus()
    gw = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", protocol="wifi", online=True)
    hb01 = DeviceInfo(did="1161972700", model="linp.sensor_occupy.hb01", protocol="ble_mesh", online=True)
    mqtt = _FakeMqtt()
    cfg = GatewayRootConfig(host="10.0.0.10", gateway_did="gw1", devices=[gw, hb01])
    bridge = MqttBridge(bus, mqtt, cfg)
    gw_tr = GatewayRootTransport(bus, cfg, bridge=bridge)
    await gw_tr.start()
    try:
        # Simulate command_ack poll reply for hb01 -> must NOT mark prop_pushed!
        req_id = 4242
        bridge.pending_miio_ids.add(req_id)
        bridge.pending_miio_reads.add(req_id)
        mqtt.cb(
            "miio/command_ack",
            json.dumps({
                "id": req_id,
                "result": [{"did": "1161972700", "siid": 2, "piid": 1, "code": 0, "value": 1}],
            }).encode(),
        )
        assert "1161972700" in bridge.heard
        assert "1161972700" not in bridge.prop_pushed
        assert gw_tr.has_push("1161972700") is False

        # Genuine push report -> DOES mark prop_pushed!
        mqtt.cb(
            "miio/report",
            json.dumps({
                "method": "properties_changed",
                "params": [{"did": "1161972700", "siid": 2, "piid": 1, "value": 0}],
            }).encode(),
        )
        assert "1161972700" in bridge.prop_pushed
        assert gw_tr.has_push("1161972700") is True

        # MiBeacon v5 no-one duration 0x484F without model falls back to unihome.ble.objects.decode_object
        props, _events = ble_conv.decode_ble_event(
            {
                "method": "_async.ble_event",
                "params": {
                    "dev": {"did": "blt.3.linp"},
                    "evt": [{"eid": 0x484F, "edata": "0500"}],
                },
            },
            model=None,
        )
        assert any(pv.key.did == "blt.3.linp" and pv.origin == "ble_virtual" for pv in props)
    finally:
        await gw_tr.stop()


# 3. CloudMqttTransport list/scalar payloads + verified push gating vs MiioLanTransport verified push


@pytest.mark.asyncio
async def test_cloud_mqtt_and_miio_lan_verified_push_and_poll(hass: Any) -> None:
    class _Client:
        def __init__(self, *a, on_message=None, on_connect=None, on_disconnect=None, **kw) -> None:
            self.connected = True
            self.on_message = on_message
            self.on_connect = on_connect
            self.on_disconnect = on_disconnect
            self.subs: dict[str, int] = {}

        def add_subscription(self, topic: str, qos: int = 1) -> None:
            self.subs[topic] = qos

        async def subscribe_many(self, subs) -> None:
            self.subs.update(subs)

        async def start(self) -> None:
            if self.on_connect:
                self.on_connect()

        async def stop(self) -> None:
            self.connected = False

    ep = CloudEndpoints.for_region("cn").with_overrides(mqtt_tls=False)
    oauth = SimpleNamespace(endpoints=ep, device_id="ha.1234", client_id="c1", access_token=lambda **_kw: "tok")
    bus = EventBus()
    props_seen: list[PropValue] = []
    bus.subscribe(PROP, props_seen.append)

    cm = CloudMqttTransport(bus, oauth, endpoints=ep, initial_dids=["w1", "w2"], client_factory=_Client)
    cm.health.connected = True
    cm._watched.update({"w1", "w2"})

    # Keep has_push True (legacy contract), but has_verified_push stays False until real push arrives
    assert cm.has_push("w1") is True
    assert cm.has_verified_push("w1") is False

    # Top-level list payload on properties_changed must decode properly & verify push for w1
    cm._on_message(
        "device/w1/up/properties_changed",
        json.dumps([{"siid": 2, "piid": 1, "value": True}]).encode(),
        0,
        False,
    )
    assert any(p.key == PropKey("w1", 2, 1) and p.value is True for p in props_seen)
    assert cm.has_verified_push("w1") is True
    assert cm.has_verified_push("w2") is False

    # MiioLan root device: subscribed alone does NOT satisfy has_verified_push until _on_uplink delivers for dev
    ml = MiioLanTransport(bus, [], subscribe=True)
    dev_silent = _Dev(
        info=DeviceInfo(did="wifi_silent", model="yeelink.bhf_light.v13", ip="10.0.0.88", token="0" * 32),
        addr=("10.0.0.88", 54321),
        codec=SimpleNamespace(pack=lambda *_a: b""),
        sem=_PrioritySemaphore(1),
        online=True,
        subscribed=True,
    )
    ml._devs["wifi_silent"] = dev_silent
    assert ml.has_push("wifi_silent") is True
    assert ml.has_verified_push("wifi_silent") is False

    ml._on_uplink(dev_silent, 1, {"method": "properties_changed", "params": [{"did": "wifi_silent", "siid": 2, "piid": 1, "value": False}]})
    assert dev_silent.uplink_seen is True
    assert ml.has_verified_push("wifi_silent") is True

    # Reset back to silent & verify runtime.async_poll_once polls w2 (cloud_mqtt unverified) and wifi_silent
    dev_silent.uplink_seen = False
    refreshed: list[str] = []

    async def _fake_refresh(did: str) -> None:
        refreshed.append(did)

    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt.hass = hass
    rt.entry = SimpleNamespace(options={})
    rt.excluded = set()
    rt.last_seen = {}
    rt._poll_backoff = {}
    rt._poll_interval = 30
    rt.option = lambda _k, default=False: default
    rt.hub = SimpleNamespace(
        devices={
            "w1": light_info(did="w1"),
            "w2": light_info(did="w2"),
            "wifi_silent": DeviceInfo(did="wifi_silent", model="yeelink.bhf_light.v13", protocol="wifi", ip="10.0.0.88"),
        },
        sources_view=lambda d: {"miio_lan": object()} if d == "wifi_silent" else {"cloud_mqtt": object(), "cloud_http": object()},
        refresh=_fake_refresh,
        spec_for=lambda _d: None,
    )
    rt.stack = SimpleNamespace(transports=[cm, ml], router=SimpleNamespace(has_recent_push=lambda _d: False))
    rt.notify = lambda *_a, **_k: None

    await rt.async_poll_once()
    assert "w1" not in refreshed
    assert "w2" in refreshed
    assert "wifi_silent" in refreshed


# 4. yeelink.bhf_light.v13 hints.miot_type override + _has_pending_local_boot pre-registration check


@pytest.mark.asyncio
async def test_bhf_light_v13_hints_miot_type_and_boot_wait() -> None:
    seen_urns: list[str] = []

    class _Fetcher:
        async def fetch_instance(self, urn: str) -> dict[str, Any]:
            seen_urns.append(urn)
            return {"type": urn, "description": "Bath Heater v1", "services": []}

        async def fetch_index(self) -> list[dict[str, Any]]:
            return []

    loader = SpecLoader(fetcher=_Fetcher())
    urn = await loader.urn_for_model("yeelink.bhf_light.v13")
    assert urn == "urn:miot-spec-v2:device:bath-heater:0000A028:yeelink-v13:1"
    spec = await loader.resolve("urn:miot-spec-v2:device:bath-heater:0000A028:yeelink-v13:2", "yeelink.bhf_light.v13")
    assert spec.type == "urn:miot-spec-v2:device:bath-heater:0000A028:yeelink-v13:1"
    assert seen_urns == ["urn:miot-spec-v2:device:bath-heater:0000A028:yeelink-v13:1"]

    # _has_pending_local_boot waits when miio_lan hasn't added the device to _devs yet
    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt._started_at = 1e12  # monotonic clock way below started_at? Use actual monotonic()
    import time as _t

    rt._started_at = _t.monotonic()
    ml_stub = SimpleNamespace(kind=TransportKind.MIIO_LAN, _devs={}, _children={}, _excluded=set())
    rt.stack = SimpleNamespace(router=SimpleNamespace(transports=[ml_stub]))
    rt.hub = SimpleNamespace(
        device=lambda d: DeviceInfo(did=d, model="yeelink.bhf_light.v13", protocol="wifi", ip="10.0.0.88", token="1" * 32)
    )
    assert rt._has_pending_local_boot("bhf13") is True


# 5. ESPHome BLE Mesh proxy pool dict handling + enable_proxy action + stack_adapter user override


@pytest.mark.asyncio
async def test_esphome_pool_dict_and_enable_proxy_ws(hass: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    added_rows: list[dict[str, Any]] = []
    started = 0

    class _Pool:
        connected = False
        proxies = {
            "bt-proxy": {
                "proxy_id": "bt-proxy",
                "node_id": "bt-proxy",
                "name": "Bluetooth Proxy",
                "host": "10.10.10.189",
                "port": 6053,
                "connected": True,
                "supports_adv_tx": True,
            }
        }

        def add_proxy(self, row: dict[str, Any]) -> None:
            added_rows.append(dict(row))
            self.proxies[row["proxy_id"]]["connected"] = True
            self.connected = True

        async def start(self) -> None:
            nonlocal started
            started += 1
            self.connected = True

        def snapshot(self) -> dict[str, Any]:
            return {"connected": self.connected, "proxy_count": len(self.proxies), "proxies": list(self.proxies.values())}

    pool = _Pool()
    entry_esp = SimpleNamespace(
        entry_id="ha_esp_1",
        domain="esphome",
        title="Bluetooth Proxy",
        data={"host": "10.10.10.189", "port": 6053, "device_name": "bt-proxy", "noise_psk": "secret_psk_base64="},
        source="user",
        disabled_by=None,
    )
    uh_entry = SimpleNamespace(entry_id="uh_1", domain="unihome", options={"esphome": {"enabled": True}})
    rt = SimpleNamespace(
        entry=uh_entry,
        options=uh_entry.options,
        option=lambda k, d=None: uh_entry.options.get(k, d),
        esphome=SimpleNamespace(snapshot_all=lambda: []),
        mesh_pool=pool,
        stack=SimpleNamespace(transports=[]),
    )
    uh_entry.runtime_data = rt
    monkeypatch.setattr(
        hass.config_entries,
        "async_entries",
        lambda dom=None: [entry_esp] if dom == "esphome" else ([uh_entry] if dom == "unihome" else []),
    )
    monkeypatch.setattr(
        hass.config_entries,
        "async_update_entry",
        lambda e, options=None: setattr(e, "options", options or {}),
    )

    # _collect_proxies must preserve dict rows from pool.proxies instead of getattr()-ing them
    rows = _collect_proxies(hass, rt)
    assert len(rows) == 1
    assert rows[0]["proxy_id"] == "bt-proxy"
    assert rows[0]["connected"] is True
    assert rows[0]["supports_adv_tx"] is True

    # WS enable_proxy inherits HA noise_psk & stores into esp_opt["proxies"] without exposing secret in result
    sent: list[dict[str, Any]] = []
    conn = SimpleNamespace(
        user=SimpleNamespace(is_admin=True),
        tasks=[],
        send_result=lambda _mid, res: sent.append(res),
        send_error=lambda _mid, code, msg: pytest.fail(f"unexpected WS error {code}: {msg}"),
    )
    ws_esphome_action(
        hass,
        conn,
        {"id": 1, "type": "unihome/esphome_action", "action": "enable_proxy", "proxy_id": "bt-proxy"},
    )
    await asyncio.gather(*conn.tasks)
    assert len(sent) == 1
    assert sent[0]["ok"] is True
    assert sent[0]["proxy"]["has_noise_psk"] is True
    assert "noise_psk" not in sent[0]["proxy"]
    assert added_rows and added_rows[0]["noise_psk"] == "secret_psk_base64="
    assert uh_entry.options["esphome"]["proxies"][0]["enabled"] is True

    # stack_adapter must preserve explicit user-enabled proxies even if official_active is flagged
    st_opts = to_stack_options({
        "esphome": {
            "enabled": True,
            "proxies": [{"proxy_id": "bt-proxy", "host": "10.10.10.189", "port": 6053, "official_active": True}],
        }
    })
    assert len(st_opts["transports"]["esphome_mesh"]["options"]["proxies"]) == 1
