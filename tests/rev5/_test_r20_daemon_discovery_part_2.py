# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_r20_daemon_discovery' == '__init__' else _il.import_module('.test_r20_daemon_discovery', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def test_cover_discovery_state_and_commands(broker) -> None:
    hub_box: list[_RichFakeHub] = []

    async def factory(_cfg: Config) -> tuple[EventBus, _RichFakeHub]:
        bus = EventBus()
        hub = _RichFakeHub(bus)
        did = "curtain.1"
        hub.devices = [DeviceInfo(did, "test.curtain.v1", "Bedroom Curtain", protocol="zigbee", online=True)]
        hub.specs_map[did] = _make_cover_spec()
        hub.entities_map[did] = [
            EntityDesc(
                platform=Platform.COVER,
                key="cover_2",
                name="Bedroom Curtain",
                siid=2,
                device_class="curtain",
                props={
                    "motor": PropRef(2, 1),
                    "target_position": PropRef(2, 2),
                    "position": PropRef(2, 3),
                    "status": PropRef(2, 4),
                },
                options={
                    "motor_values": {"open": 1, "close": 2, "stop": 0},
                    "position_range": (0, 100),
                },
                primary=True,
            )
        ]
        hub.props = {
            PropKey(did, 2, 1): 0,
            PropKey(did, 2, 2): 0,
            PropKey(did, 2, 3): 0,
            PropKey(did, 2, 4): 0,  # Stopped at position 0 -> "closed"
        }
        hub_box.append(hub)
        return bus, hub

    d = Daemon(make_config(broker), stack_factory=factory)
    await d.start()
    try:
        cfg_topic = "homeassistant/cover/t_curtain_1/cover_2/config"
        await until(lambda: cfg_topic in broker.retained)
        p = _disc(broker, cfg_topic)
        assert p["device_class"] == "curtain"
        assert p["state_topic"] == f"{BASE}/curtain_1/cover_2/state"
        assert p["command_topic"] == f"{BASE}/curtain_1/cover_2/set"
        assert p["payload_open"] == "OPEN"
        assert p["payload_close"] == "CLOSE"
        assert p["payload_stop"] == "STOP"
        assert p["position_topic"] == f"{BASE}/curtain_1/cover_2/position"
        assert p["set_position_topic"] == f"{BASE}/curtain_1/cover_2/position/set"
        assert p["position_open"] == 100
        assert p["position_closed"] == 0

        await until(lambda: f"{BASE}/curtain_1/cover_2/state" in broker.retained)
        assert broker.retained[f"{BASE}/curtain_1/cover_2/position"] == b"0"
        assert broker.retained[f"{BASE}/curtain_1/cover_2/state"] == b"closed"

        hub = hub_box[0]
        # Device pushes status=Opening, then position=65 & status=Stopped -> "opening" then "open"
        hub.push(PropKey("curtain.1", 2, 4), 1)
        await until(lambda: broker.retained[f"{BASE}/curtain_1/cover_2/state"] == b"opening")
        hub.push(PropKey("curtain.1", 2, 3), 65)
        hub.push(PropKey("curtain.1", 2, 4), 0)
        await until(lambda: broker.retained[f"{BASE}/curtain_1/cover_2/position"] == b"65")
        await until(lambda: broker.retained[f"{BASE}/curtain_1/cover_2/state"] == b"open")

        # Commands OPEN / CLOSE / STOP / position
        broker.inject(f"{BASE}/curtain_1/cover_2/set", "OPEN")
        await until(lambda: hub.props[PropKey("curtain.1", 2, 1)] == 1)
        broker.inject(f"{BASE}/curtain_1/cover_2/set", "CLOSE")
        await until(lambda: hub.props[PropKey("curtain.1", 2, 1)] == 2)
        broker.inject(f"{BASE}/curtain_1/cover_2/set", "STOP")
        await until(lambda: hub.props[PropKey("curtain.1", 2, 1)] == 0)
        broker.inject(f"{BASE}/curtain_1/cover_2/position/set", "42")
        await until(lambda: hub.props[PropKey("curtain.1", 2, 2)] == 42)

        # Invalid cover command & out-of-range position
        inv0 = d.metrics.counter_value("unihome_commands_total", {"result": "invalid"})
        broker.inject(f"{BASE}/curtain_1/cover_2/set", "TILT")
        broker.inject(f"{BASE}/curtain_1/cover_2/position/set", "150")
        await until(lambda: d.metrics.counter_value("unihome_commands_total", {"result": "invalid"}) == inv0 + 2)
    finally:
        await d.stop()
