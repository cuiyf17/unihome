"""Tests for optional rooted-gateway local MQTT broker auto-recovery (Issue #130)."""
from __future__ import annotations

import logging
from types import SimpleNamespace

from unihome.core.bus import AVAILABILITY, DEVICES, EventBus
from unihome.core.types import DeviceInfo, TransportKind
from unihome.transports.gateway_root import create_transport
from unihome.transports.gateway_root import mqtt_bridge as mb_mod
from unihome.transports.gateway_root.mqtt_bridge import (
    GatewayRootConfig,
    GatewayRootTransport,
    MqttBridge,
    _is_connection_refused,
)
from unihome.transports.gateway_root.root import (
    MOSQUITTO_LAUNCH_CMD,
    MqttRecoveryResult,
    RootManager,
    _classify_mqtt_probe,
    _mqtt_probe_command,
    guard_daemon_launch,
)
from unihome.transports.gateway_root.shell import ShellResult

from .conftest import FAKE_TOKEN, FakeHostRunner, FakeMqttClient

GR = TransportKind.GATEWAY_ROOT


class _ScriptedRunner:
    """ShellRunner with optional connect failures and queued command results."""

    def __init__(
        self,
        *,
        connect_errors: list[BaseException] | None = None,
        run_results: list[ShellResult] | None = None,
        default: ShellResult | None = None,
    ) -> None:
        self.connect_errors = list(connect_errors or ())
        self.run_results = list(run_results or ())
        self.default = default or ShellResult(stdout="", exit_code=0)
        self.connect_calls = 0
        self.ran: list[str] = []
        self.closed = False

    async def connect(self) -> None:
        self.connect_calls += 1
        if self.connect_errors:
            raise self.connect_errors.pop(0)

    async def run(self, command: str, *, timeout: float = 15.0) -> ShellResult:
        self.ran.append(command)
        if self.run_results:
            return self.run_results.pop(0)
        return self.default

    async def close(self) -> None:
        self.closed = True


class _RefusingMqttClient(FakeMqttClient):
    def __init__(self, fail_errors: list[BaseException] | None = None) -> None:
        super().__init__()
        self.fail_errors = list(fail_errors or ())
        self.connects = 0
        self.close_cb = None

    def on_close(self, cb) -> None:
        self.close_cb = cb

    async def connect(self) -> None:
        self.connects += 1
        if self.fail_errors:
            raise self.fail_errors.pop(0)
        await super().connect()


def test_classify_mqtt_probe_cases() -> None:
    pub, lo, run, lst = _classify_mqtt_probe(
        "__LISTEN__\ntcp 0 0 0.0.0.0:1883 0.0.0.0:* LISTEN\n__PROC__\n1234\n",
        1883,
    )
    assert (pub, lo, run) == (True, False, True)
    assert lst == ("0.0.0.0:1883",)

    pub, lo, run, lst = _classify_mqtt_probe(
        "__LISTEN__\ntcp 0 0 127.0.0.1:1883 0.0.0.0:* LISTEN\n__PROC__\n999\n",
        1883,
    )
    assert (pub, lo, run) == (False, True, True)
    assert lst == ("127.0.0.1:1883",)

    pub, lo, run, lst = _classify_mqtt_probe(
        "__LISTEN__\ntcp 0 0 ::1:1883 :::* LISTEN\n__PROC__\n\n",
        1883,
    )
    assert (pub, lo, run) == (False, True, False)

    pub, lo, run, lst = _classify_mqtt_probe("__LISTEN__\n__PROC__\n", 1883)
    assert (pub, lo, run, lst) == (False, False, False, ())

    pub, lo, run, lst = _classify_mqtt_probe("garbage output", 1883)
    assert (pub, lo, run, lst) == (False, False, False, ())


def test_daemon_startup_steps_reuses_mqtt_startup_step() -> None:
    mgr = RootManager()
    mqtt_step = mgr.mqtt_startup_step()
    assert mqtt_step.command == guard_daemon_launch("mosquitto", MOSQUITTO_LAUNCH_CMD)
    steps = mgr.daemon_startup_steps("multimode_gw1")
    assert steps[0].command == mqtt_step.command
    assert len(steps) == 2


def test_is_connection_refused_chain() -> None:
    assert _is_connection_refused(ConnectionRefusedError("nope")) is True
    wrapped = RuntimeError("wrap")
    wrapped.__cause__ = ConnectionRefusedError("inner")
    assert _is_connection_refused(wrapped) is True
    assert _is_connection_refused(TimeoutError("slow")) is False


async def test_recover_starts_mosquitto_only_when_stopped() -> None:
    mgr = RootManager()
    dev = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", ip="10.0.0.20", token=FAKE_TOKEN)
    runner = _ScriptedRunner(
        run_results=[
            ShellResult(stdout="__LISTEN__\n__PROC__\n", exit_code=0),
            ShellResult(stdout="", exit_code=0),
            ShellResult(stdout="__LISTEN__\ntcp 0 0 0.0.0.0:1883 0.0.0.0:* LISTEN\n__PROC__\n456\n", exit_code=0),
        ]
    )
    res = await mgr.recover_mqtt_service(dev, runner=runner, settle_s=0.0)
    assert res.ok is True
    assert res.status == "recovered"
    assert res.started_daemon is True
    assert res.reopened_shell is False
    assert runner.closed is True
    assert runner.ran[0] == _mqtt_probe_command(1883)
    assert runner.ran[1] == mgr.mqtt_startup_step().command
    assert runner.ran[2] == _mqtt_probe_command(1883)


async def test_recover_skips_start_when_already_listening() -> None:
    mgr = RootManager()
    dev = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", ip="10.0.0.20", token=FAKE_TOKEN)
    runner = _ScriptedRunner(
        run_results=[
            ShellResult(stdout="__LISTEN__\ntcp 0 0 0.0.0.0:1883 0.0.0.0:* LISTEN\n__PROC__\n321\n", exit_code=0),
        ]
    )
    async def _ok_probe(h: str, p: int, t: float) -> bool:
        return True

    res = await mgr.recover_mqtt_service(dev, runner=runner, tcp_probe=_ok_probe, settle_s=0.0)
    assert res.ok is True
    assert res.status == "already_listening"
    assert res.started_daemon is False
    assert len(runner.ran) == 1


async def test_recover_public_listener_but_port_unreachable() -> None:
    mgr = RootManager()
    dev = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", ip="10.0.0.20", token=FAKE_TOKEN)
    runner = _ScriptedRunner(
        run_results=[
            ShellResult(stdout="__LISTEN__\ntcp 0 0 0.0.0.0:1883 0.0.0.0:* LISTEN\n__PROC__\n321\n", exit_code=0),
        ]
    )
    async def _bad_probe(h: str, p: int, t: float) -> bool:
        return False

    res = await mgr.recover_mqtt_service(dev, runner=runner, tcp_probe=_bad_probe, settle_s=0.0)
    assert res.ok is False
    assert res.status == "service_running_port_unreachable"
    assert res.started_daemon is False
    assert res.hint != ""
    assert len(runner.ran) == 1


async def test_recover_loopback_only_does_not_kill_or_duplicate() -> None:
    mgr = RootManager()
    dev = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", ip="10.0.0.20", token=FAKE_TOKEN)
    runner = _ScriptedRunner(
        run_results=[
            ShellResult(stdout="__LISTEN__\ntcp 0 0 127.0.0.1:1883 0.0.0.0:* LISTEN\n__PROC__\n88\n", exit_code=0),
        ]
    )
    res = await mgr.recover_mqtt_service(dev, runner=runner, settle_s=0.0)
    assert res.ok is False
    assert res.status == "service_running_port_unreachable"
    assert res.started_daemon is False
    assert "loopback" in res.reason
    assert len(runner.ran) == 1


async def test_recover_reopens_closed_telnet_via_miio_token() -> None:
    mgr = RootManager()
    dev = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", ip="10.0.0.20", token=FAKE_TOKEN)
    runner = _ScriptedRunner(
        connect_errors=[ConnectionRefusedError("telnet closed")],
        run_results=[
            ShellResult(stdout="__LISTEN__\n__PROC__\n", exit_code=0),
            ShellResult(stdout="", exit_code=0),
            ShellResult(stdout="__LISTEN__\ntcp 0 0 :::1883 :::* LISTEN\n__PROC__\n777\n", exit_code=0),
        ],
    )
    host_runner = FakeHostRunner(ShellResult(stdout='{"result":["ok"]}', exit_code=0))
    res = await mgr.recover_mqtt_service(dev, runner=runner, host_runner=host_runner, settle_s=0.0)
    assert res.ok is True
    assert res.status == "recovered"
    assert res.reopened_shell is True
    assert res.started_daemon is True
    assert len(host_runner.ran) == 1
    assert "enable_telnet_service" in host_runner.ran[0]


async def test_recover_closed_telnet_falls_back_to_set_ip_info() -> None:
    mgr = RootManager()
    dev = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", ip="10.0.0.20", token=FAKE_TOKEN)
    runner = _ScriptedRunner(
        connect_errors=[ConnectionRefusedError("closed"), ConnectionRefusedError("still closed")],
        run_results=[
            ShellResult(stdout="__LISTEN__\n__PROC__\n", exit_code=0),
            ShellResult(stdout="", exit_code=0),
            ShellResult(stdout="__LISTEN__\ntcp 0 0 0.0.0.0:1883 0.0.0.0:* LISTEN\n__PROC__\n777\n", exit_code=0),
        ],
    )
    host_runner = FakeHostRunner(ShellResult(stdout='{"result":["ok"]}', exit_code=0))
    res = await mgr.recover_mqtt_service(dev, runner=runner, host_runner=host_runner, settle_s=0.0)
    assert res.ok is True
    assert res.reopened_shell is True
    assert len(host_runner.ran) == 2
    assert "enable_telnet_service" in host_runner.ran[0]
    assert "set_ip_info" in host_runner.ran[1]


async def test_recover_permission_and_unknown_and_start_failed() -> None:
    mgr = RootManager()
    dev_no_tok = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", ip="10.0.0.20", token=None)
    r_closed = _ScriptedRunner(connect_errors=[ConnectionRefusedError("closed")])
    res = await mgr.recover_mqtt_service(dev_no_tok, runner=r_closed, settle_s=0.0)
    assert res.status == "permission_denied" and res.ok is False

    r_auth = _ScriptedRunner(connect_errors=[PermissionError("bad login")])
    res2 = await mgr.recover_mqtt_service(dev_no_tok, runner=r_auth, settle_s=0.0)
    assert res2.status == "permission_denied" and res2.ok is False

    dev_unk = DeviceInfo(did="gw1", model="vendor.mystery", ip="10.0.0.20")
    res3 = await mgr.recover_mqtt_service(dev_unk, settle_s=0.0)
    assert res3.status == "unsupported_model" and res3.ok is False

    dev_tok = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", ip="10.0.0.20", token=FAKE_TOKEN)
    r_fail = _ScriptedRunner(
        run_results=[
            ShellResult(stdout="__LISTEN__\n__PROC__\n", exit_code=0),
            ShellResult(stdout="", stderr=f"cannot exec with {FAKE_TOKEN}", exit_code=127),
        ]
    )
    res4 = await mgr.recover_mqtt_service(dev_tok, runner=r_fail, settle_s=0.0)
    assert res4.status == "start_failed" and res4.ok is False
    assert FAKE_TOKEN not in res4.reason


async def test_bridge_boot_reconnect_auto_recover_off_by_default(monkeypatch) -> None:
    bus = EventBus()
    client = _RefusingMqttClient([
        ConnectionRefusedError("1"),
        ConnectionRefusedError("2"),
        ConnectionRefusedError("3"),
        ConnectionRefusedError("4"),
    ])
    cfg = GatewayRootConfig(
        host="10.0.0.20",
        reconnect_min=0.01,
        reconnect_max=0.02,
        auto_recover_mqtt=False,
        recover_min_failures=2,
        recover_boot_grace_s=0.0,
    )
    bridge = MqttBridge(bus, client, cfg)
    called = 0

    async def _rec():
        nonlocal called
        called += 1
        return MqttRecoveryResult(status="recovered", ok=True, started_daemon=True)

    async def _noop_sleep(_d: float) -> None:
        return None

    bridge.mqtt_recover = _rec
    monkeypatch.setattr(mb_mod.asyncio, "sleep", _noop_sleep)
    await bridge._reconnect([], boot=True)
    assert bridge.connected is True
    assert called == 0


async def test_bridge_boot_auto_recover_after_grace_and_streak(monkeypatch) -> None:
    bus = EventBus()
    devs_events = []
    avail_events = []
    bus.subscribe(DEVICES, devs_events.append)
    bus.subscribe(AVAILABILITY, avail_events.append)

    now = [100.0]
    client = _RefusingMqttClient([
        ConnectionRefusedError("boot1"),
        TimeoutError("transient"),
        ConnectionRefusedError("r1"),
        ConnectionRefusedError("r2"),
    ])
    cfg = GatewayRootConfig(
        host="10.0.0.20",
        gateway_did="gw1",
        devices=[DeviceInfo(did="lumi.a", model="m", parent_did="gw1", online=False)],
        reconnect_min=0.01,
        reconnect_max=0.02,
        auto_recover_mqtt=True,
        recover_min_failures=2,
        recover_boot_grace_s=10.0,
    )
    bridge = MqttBridge(bus, client, cfg)
    bridge.clock = lambda: now[0]
    bridge._last_start_refused = True
    called = 0

    async def _rec():
        nonlocal called
        called += 1
        return MqttRecoveryResult(status="recovered", ok=True, started_daemon=True)

    bridge.mqtt_recover = _rec

    async def _adv_sleep(_d: float) -> None:
        now[0] += 6.0

    monkeypatch.setattr(mb_mod.asyncio, "sleep", _adv_sleep)
    await bridge._reconnect([], boot=True)
    # Timeout reset streak; r1 happened at +12s (streak=1), r2 at +18s (streak=2 >= 2 & >= 10s grace) -> recovered!
    assert called == 1
    assert bridge.connected is True
    assert bridge.recovery_status == "recovered"
    assert devs_events, "boot reconnect should emit devices"
    assert ("lumi.a", True, GR) in avail_events


async def test_bridge_recovery_cooldown_and_max_attempts_and_perm_stop(monkeypatch, caplog) -> None:
    bus = EventBus()
    now = [50.0]
    client = _RefusingMqttClient([ConnectionRefusedError("down")] * 8)
    cfg = GatewayRootConfig(
        host="10.0.0.20",
        reconnect_min=0.01,
        reconnect_max=0.02,
        auto_recover_mqtt=True,
        recover_min_failures=1,
        recover_boot_grace_s=0.0,
        recover_cooldown_s=30.0,
        recover_max_attempts=2,
    )
    bridge = MqttBridge(bus, client, cfg)
    bridge.clock = lambda: now[0]
    called = 0

    async def _fail_rec():
        nonlocal called
        called += 1
        return MqttRecoveryResult(status="start_failed", ok=False, reason="boom", hint="check")

    bridge.mqtt_recover = _fail_rec

    async def _adv_sleep(_d: float) -> None:
        now[0] += 10.0

    monkeypatch.setattr(mb_mod.asyncio, "sleep", _adv_sleep)
    caplog.set_level(logging.WARNING, logger=mb_mod._LOG.name)
    await bridge._reconnect([])
    assert called == 2  # bounded by cooldown and max_attempts=2
    assert bridge.connected is True
    assert bridge.recovery_attempts == 0  # cleared after broker reconnected
    assert bridge.recovery_status == "idle"

    # permission_denied immediately caps recovery attempts
    client2 = _RefusingMqttClient([ConnectionRefusedError("down")] * 5)
    bridge2 = MqttBridge(bus, client2, cfg)
    bridge2.clock = lambda: now[0]
    perm_calls = 0

    async def _perm_rec():
        nonlocal perm_calls
        perm_calls += 1
        return MqttRecoveryResult(status="permission_denied", ok=False, reason="auth", hint="reauth")

    bridge2.mqtt_recover = _perm_rec
    await bridge2._reconnect([])
    assert perm_calls == 1


def test_create_transport_passes_gateway_token_and_auto_recover() -> None:
    bus = EventBus()
    gw = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", ip="10.0.0.20", token=FAKE_TOKEN)
    providers = SimpleNamespace(tokens=SimpleNamespace(devices=lambda: [gw]))
    tr = create_transport(
        GR,
        bus,
        {"gateways": [{"host": "10.0.0.20", "auto_recover_mqtt": True}]},
        providers=providers,
    )
    assert tr.config.auto_recover_mqtt is True
    assert tr.config.gateway_token == FAKE_TOKEN
    assert tr.config.model_class == "multimode_gw1"
    assert FAKE_TOKEN not in repr(tr.config)
    snap = tr.recovery_snapshot()
    assert snap["enabled"] is True
    assert FAKE_TOKEN not in str(snap)


async def test_ws_gateway_control_auto_recover_and_manual_recover(monkeypatch) -> None:
    from custom_components.unihome import _canonical_stack_options
    from custom_components.unihome.const import DOMAIN
    from custom_components.unihome.runtime_domains.panel_status import PanelStatusMixin
    from custom_components.unihome.ws import gateway as gw_ws
    from custom_components.unihome.ws.common import _save_gateway_entry

    opts_a = {"gateways": [{"host": "10.0.0.20", "port": 1883, "model_class": "multimode_gw1", "auto_recover_mqtt": False}]}
    opts_b = {"gateways": [{"host": "10.0.0.20", "port": 1883, "model_class": "multimode_gw1", "auto_recover_mqtt": True}]}
    assert _canonical_stack_options(opts_a) == _canonical_stack_options(opts_b)

    bus = EventBus()
    client = _RefusingMqttClient()
    tr = GatewayRootTransport(
        bus,
        GatewayRootConfig(
            host="10.0.0.20",
            gateway_did="gw1",
            model_class="multimode_gw1",
            gateway_token=FAKE_TOKEN,
            devices=[DeviceInfo(did="gw1", model="lumi.gateway.mgl03", ip="10.0.0.20", token=FAKE_TOKEN)],
        ),
        mqtt_client=client,
    )
    saved: dict = {}

    class _FakeCE:
        def async_entries(self, _domain: str):
            return [entry]

        def async_update_entry(self, entry, **kw):
            entry.options = kw.get("options", entry.options)
            saved.update(entry.options)

    entry = SimpleNamespace(options=dict(opts_a), runtime_data=None)
    hass = SimpleNamespace(
        config_entries=_FakeCE(),
        data={
            DOMAIN: {
                "gateway_shell": lambda _host: _ScriptedRunner(
                    run_results=[
                        ShellResult(stdout="__LISTEN__\n__PROC__\n", exit_code=0),
                        ShellResult(stdout="", exit_code=0),
                        ShellResult(stdout="__LISTEN__\ntcp 0 0 0.0.0.0:1883 0.0.0.0:* LISTEN\n__PROC__\n12\n", exit_code=0),
                    ]
                )
            }
        },
    )
    rt = SimpleNamespace(
        entry=entry,
        stack=SimpleNamespace(transports=[tr]),
        hub=SimpleNamespace(device=lambda _d: None, devices={}),
        option=lambda k: entry.options.get(k),
    )
    entry.runtime_data = rt

    replies: list[tuple] = []
    conn = SimpleNamespace(
        send_result=lambda mid, res: replies.append(("ok", mid, res)),
        send_error=lambda mid, code, msg: replies.append(("err", mid, code, msg)),
    )

    # Toggle auto_recover_mqtt ON via WS
    fn = gw_ws.ws_gateway_control
    while hasattr(fn, "__wrapped__"):
        fn = fn.__wrapped__
    await fn(hass, conn, {"id": 1, "type": "unihome/gateway_control", "action": "set_auto_recover_mqtt", "gateway": "10.0.0.20", "enabled": True})
    assert replies[-1][0] == "ok"
    assert replies[-1][2]["auto_recover_mqtt"] is True
    assert tr.config.auto_recover_mqtt is True
    assert saved["gateways"][0]["auto_recover_mqtt"] is True

    # _save_gateway_entry preserves auto_recover_mqtt
    _save_gateway_entry(hass, rt, "10.0.0.20", {"host": "10.0.0.20", "port": 1883, "model_class": "multimode_gw1"})
    assert entry.options["gateways"][0]["auto_recover_mqtt"] is True

    # Manual recover_mqtt starts mosquitto and reconnects immediately
    async def _noop_sleep(_d: float) -> None:
        return None

    monkeypatch.setattr("unihome.transports.gateway_root.root.asyncio.sleep", _noop_sleep)
    await fn(hass, conn, {"id": 2, "type": "unihome/gateway_control", "action": "recover_mqtt", "gateway": "10.0.0.20"})
    assert replies[-1][0] == "ok"
    assert replies[-1][2]["ok"] is True
    assert replies[-1][2]["connected"] is True
    assert tr.bridge.connected is True

    # hubs_payload exposes secret-free mqtt_recovery
    class _FakePanel(PanelStatusMixin):
        pass

    fp = _FakePanel()
    fp.options = {"xiaomihub": {}, **entry.options}
    fp.account = None
    fp.hub = SimpleNamespace(devices={})
    fp.stack = SimpleNamespace(platforms=[], transports=[tr])
    fp.central_ssh_payload = lambda _o: {}
    payload = fp.hubs_payload([{"kind": "gateway_root", "built": True, "host": "10.0.0.20", "state": "connected", "devices": 1, "mqtt_recovery": tr.recovery_snapshot()}])
    gw_row = payload["gateways"][0]
    assert gw_row["auto_recover_mqtt"] is True
    assert gw_row["mqtt_recovery"]["status"] == "recovered"
    assert FAKE_TOKEN not in str(gw_row)


async def test_recover_launches_openmiio_agent_when_stock_mosquitto_on_loopback() -> None:
    """On real lumi.gateway.mgl03 after power loss, stock /bin/mosquitto runs on 127.0.0.1:1883
    while /data/openmiio_agent is stopped. Recovery must start openmiio_agent instead of aborting."""
    mgr = RootManager()
    dev = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", ip="10.0.0.20", token=FAKE_TOKEN)
    runner = _ScriptedRunner(
        run_results=[
            ShellResult(
                stdout=(
                    "__LISTEN__\ntcp 0 0 127.0.0.1:1883 0.0.0.0:* LISTEN\n"
                    "__PROC__\n88\n"
                    "__OPENMIIO__\nbin\n"
                ),
                exit_code=0,
            ),
            ShellResult(stdout="", exit_code=0),
            ShellResult(
                stdout=(
                    "__LISTEN__\ntcp 0 0 0.0.0.0:1883 0.0.0.0:* LISTEN\n"
                    "__PROC__\n512\n"
                    "__OPENMIIO__\nbin\n510\n"
                ),
                exit_code=0,
            ),
        ]
    )
    res = await mgr.recover_mqtt_service(dev, runner=runner, settle_s=0.0)
    assert res.ok is True
    assert res.status == "recovered"
    assert res.started_daemon is True
    assert "openmiio_agent" in res.reason
    assert runner.ran[1] == mgr.openmiio_startup_step().command


def test_ipv4_mapped_loopback_and_transport_idle_snapshot_schema() -> None:
    pub, lo, run, lst = _classify_mqtt_probe(
        "__LISTEN__\ntcp6 0 0 ::ffff:127.0.0.1:1883 :::* LISTEN\n__PROC__\n99\n",
        1883,
    )
    assert (pub, lo, run) == (False, True, True)
    assert lst == ("::ffff:127.0.0.1:1883",)

    bus = EventBus()
    tr = GatewayRootTransport(bus, GatewayRootConfig(host="10.0.0.20", auto_recover_mqtt=True))
    tr.bridge = SimpleNamespace()  # without recovery_snapshot method
    snap = tr.recovery_snapshot()
    assert snap == {"enabled": True, "status": "idle"}


async def test_telnet_shell_admin_default_password_fallback(monkeypatch) -> None:
    import asyncio as _aio
    from unihome.transports.gateway_root import shell as sh_mod
    from unihome.transports.gateway_root.shell import TelnetShell

    sent_lines: list[str] = []
    reader = _aio.StreamReader()

    class _FakeWriter:
        def get_extra_info(self, _name: str):
            return None

        def write(self, data: bytes) -> None:
            line = data.decode("utf-8", "replace").rstrip("\r\n")
            sent_lines.append(line)
            step = len(sent_lines)
            if step == 1:  # root
                reader.feed_data(b"Password: ")
            elif step == 2:  # ""
                reader.feed_data(b"Login incorrect\r\nmgl03 login: ")
            elif step == 3:  # admin
                reader.feed_data(b"Password: ")
            elif step == 4:  # ""
                reader.feed_data(b"Login incorrect\r\nmgl03 login: ")
            elif step == 5:  # admin
                reader.feed_data(b"Password: ")
            elif step == 6:  # admin
                reader.feed_data(b"~ $ ")
            elif "__uh_" in line:
                reader.feed_data(b"ok\r\n__uh_done__ 0\r\n~ $ ")

        async def drain(self) -> None:
            return None

        def close(self) -> None:
            return None

        async def wait_closed(self) -> None:
            return None

    async def _fake_open(_host: str, _port: int):
        reader.feed_data(b"mgl03 login: ")
        return reader, _FakeWriter()

    monkeypatch.setattr(sh_mod.asyncio, "open_connection", _fake_open)
    tsh = TelnetShell("127.0.0.1", port=2323)
    await tsh.connect()
    r = await tsh.run("echo ok")
    assert r.ok and "ok" in r.stdout
    await tsh.close()
    assert sent_lines[:6] == ["root", "", "admin", "", "admin", "admin"]


async def test_recover_multimode_gw2_falls_back_from_ssh_to_telnet(monkeypatch) -> None:
    from unihome.transports.gateway_root import shell as sh_mod

    mgr = RootManager()
    dev = DeviceInfo(did="gw2", model="lumi.gateway.mcn001", ip="10.0.0.21", token=FAKE_TOKEN)
    calls: list[str] = []

    class _DeadSsh:
        def __init__(self, ip: str, **_kw) -> None:
            self.ip = ip

        async def connect(self) -> None:
            calls.append("ssh")
            raise ConnectionRefusedError("ssh closed")

        async def close(self) -> None:
            return None

    telnet_runner = _ScriptedRunner(
        run_results=[
            ShellResult(stdout="__LISTEN__\ntcp 0 0 0.0.0.0:1883 0.0.0.0:* LISTEN\n__PROC__\n321\n", exit_code=0),
        ]
    )

    def _fake_telnet(ip: str, **_kw):
        calls.append("telnet")
        return telnet_runner

    monkeypatch.setattr(sh_mod, "SshShell", _DeadSsh)
    monkeypatch.setattr(sh_mod, "TelnetShell", _fake_telnet)
    res = await mgr.recover_mqtt_service(dev, tcp_probe=lambda _h, _p, _t: _async_true(), settle_s=0.0)
    assert res.ok is True
    assert res.status == "already_listening"
    assert res.method == "telnet"
    assert calls == ["ssh", "telnet"]


async def _async_true() -> bool:
    return True


async def test_issue132_mgl03_set_ip_info_json_dict_and_probe_on_ack_timeout() -> None:
    """On mgl03 fw 1.4.6_0043..1.5.4, enable_telnet_service fails (-9999) and set_ip_info
    uses JSON dict {"ssid": "\"\"", "pswd": "1; ...; telnetd"} which may also return -9999
    after spawning telnetd. Recovery must still probe :23 and launch openmiio_agent."""
    import json as _json
    from unihome.transports.gateway_root.root import MGL03_TELNET_CMD, miio_system_command_password

    mgr = RootManager()
    dev = DeviceInfo(
        did="321654987",
        model="lumi.gateway.mgl03",
        ip="10.0.0.20",
        mac="54:ef:44:11:22:33",
        token=FAKE_TOKEN,
        extra={"miot_key": "0123456789abcdef"},
    )
    runner = _ScriptedRunner(
        connect_errors=[ConnectionRefusedError("initial closed")],
        run_results=[
            ShellResult(
                stdout="__LISTEN__\ntcp 0 0 127.0.0.1:1883 0.0.0.0:* LISTEN\n__PROC__\n88\n__OPENMIIO__\nbin\n",
                exit_code=0,
            ),
            ShellResult(stdout="", exit_code=0),
            ShellResult(
                stdout="__LISTEN__\ntcp 0 0 0.0.0.0:1883 0.0.0.0:* LISTEN\n__PROC__\n512\n__OPENMIIO__\nbin\n510\n",
                exit_code=0,
            ),
        ],
    )

    class _RealisticMiioRunner:
        def __init__(self) -> None:
            self.calls: list[tuple[str, ...]] = []

        async def run_argv(self, argv, *, timeout: float = 30.0) -> ShellResult:
            self.calls.append(tuple(argv))
            # Both enable_telnet_service and set_ip_info return -9999 ack timeout on mgl03
            return ShellResult(stdout="", stderr="{'code': -9999, 'message': 'user ack timeout'}", exit_code=1)

    hr = _RealisticMiioRunner()
    res = await mgr.recover_mqtt_service(dev, runner=runner, host_runner=hr, settle_s=0.0)
    assert res.ok is True
    assert res.status == "recovered"
    assert res.reopened_shell is True
    assert res.started_daemon is True
    assert len(hr.calls) == 2
    assert hr.calls[0][-2] == "enable_telnet_service"
    assert hr.calls[1][-2] == "set_ip_info"
    payload = _json.loads(hr.calls[1][-1])
    assert payload == {"ssid": '""', "pswd": f"1; {MGL03_TELNET_CMD}"}
    assert len(miio_system_command_password("321654987", "54:EF:44:11:22:33", "0123456789abcdef")) == 16


async def test_issue132_power_outage_timeout_to_refused_resets_backoff(monkeypatch) -> None:
    """After long power outage (many TimeoutErrors), first ConnectionRefusedError resets backoff."""
    bus = EventBus()
    sleeps: list[float] = []
    client = _RefusingMqttClient(
        [TimeoutError("power off")] * 12
        + [ConnectionRefusedError("boot1"), ConnectionRefusedError("boot2")]
    )
    cfg = GatewayRootConfig(
        host="10.0.0.20",
        reconnect_min=1.0,
        reconnect_max=60.0,
        auto_recover_mqtt=True,
        recover_min_failures=2,
        recover_boot_grace_s=0.0,
    )
    bridge = MqttBridge(bus, client, cfg)
    now = [100.0]
    bridge.clock = lambda: now[0]

    async def _rec():
        return MqttRecoveryResult(status="recovered", ok=True, started_daemon=True)

    async def _rec_sleep(d: float) -> None:
        sleeps.append(d)
        now[0] += d

    bridge.mqtt_recover = _rec
    monkeypatch.setattr(mb_mod.asyncio, "sleep", _rec_sleep)
    await bridge._reconnect([])
    assert bridge.connected is True
    # Sleep between boot1 (first ConnectionRefusedError) and boot2 must reset to <= 2s, not >= 60s
    assert sleeps[-1] <= 2.5
