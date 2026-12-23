# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_r20_daemon_discovery' == '__init__' else _il.import_module('.test_r20_daemon_discovery', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

BASE = "unihome/t"
@pytest.fixture
async def broker():
    b = FakeBroker()
    await b.start()
    yield b
    await b.stop()
def _disc(broker, topic: str) -> dict[str, Any]:
    return json.loads(broker.retained[topic])
class _RichFakeHub:
    """In-memory HubLike supporting EntityDesc/dict entities, props, and actions."""

    def __init__(self, bus: EventBus) -> None:
        self.bus = bus
        self.started = False
        self.devices: list[DeviceInfo] = []
        self.entities_map: dict[str, list[Any]] = {}
        self.specs_map: dict[str, Any] = {}
        self.props: dict[PropKey, Any] = {}
        self.set_calls: list[list[PropValue]] = []
        self.action_calls: list[ActionCall] = []
        self.force_write_code: int | None = None

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.started = False

    async def list_devices(self) -> list[DeviceInfo]:
        return list(self.devices)

    async def get_props(self, keys: Iterable[PropKey]) -> list[PropValue]:
        return [
            PropValue(k, self.props.get(k), 0 if k in self.props else -4001, source=TransportKind.MIIO_LAN)
            for k in keys
        ]

    async def set_props(self, values: Iterable[PropValue]) -> list[PropValue]:
        vals = list(values)
        self.set_calls.append(vals)
        if self.force_write_code is not None:
            return [PropValue(v.key, v.value, code=self.force_write_code, source=TransportKind.MIIO_LAN) for v in vals]
        out: list[PropValue] = []
        for v in vals:
            ok = v.key in self.props
            if ok:
                self.props[v.key] = v.value
                self.bus.publish(busmod.PROP, PropValue(v.key, v.value, source=TransportKind.MIIO_LAN))
            out.append(PropValue(v.key, v.value, 0 if ok else -4001, source=TransportKind.MIIO_LAN))
        return out

    async def call_action(self, call: ActionCall) -> dict[str, Any]:
        self.action_calls.append(call)
        return {"code": 0, "out": []}

    def entities_for(self, dev: DeviceInfo) -> list[Any]:
        return list(self.entities_map.get(dev.did, ()))

    def spec_for(self, did: str) -> Any:
        return self.specs_map.get(did)

    def push(self, key: PropKey, value: Any) -> None:
        self.props[key] = value
        self.bus.publish(busmod.PROP, PropValue(key, value, source=TransportKind.MIIO_LAN))
def _make_ac_spec():
    return parse_spec(
        {
            "type": "urn:miot-spec-v2:device:air-conditioner:0000A004:test-ac1:1",
            "description": "Test AC",
            "services": [
                {
                    "iid": 2,
                    "type": "urn:miot-spec-v2:service:air-conditioner:0000780F:test-ac1:1",
                    "description": "Air Conditioner",
                    "properties": [
                        {
                            "iid": 1,
                            "type": "urn:miot-spec-v2:property:on:00000006:test-ac1:1",
                            "description": "Switch Status",
                            "format": "bool",
                            "access": ["read", "write", "notify"],
                        },
                        {
                            "iid": 2,
                            "type": "urn:miot-spec-v2:property:mode:00000008:test-ac1:1",
                            "description": "Mode",
                            "format": "uint8",
                            "access": ["read", "write", "notify"],
                            "value-list": [
                                {"value": 0, "description": "Auto"},
                                {"value": 1, "description": "Cool"},
                                {"value": 2, "description": "Dry"},
                                {"value": 3, "description": "Heat"},
                                {"value": 4, "description": "Fan"},
                            ],
                        },
                        {
                            "iid": 3,
                            "type": "urn:miot-spec-v2:property:target-temperature:00000021:test-ac1:1",
                            "description": "Target Temperature",
                            "format": "float",
                            "access": ["read", "write", "notify"],
                            "unit": "celsius",
                            "value-range": [16.0, 30.0, 0.5],
                        },
                    ],
                },
                {
                    "iid": 3,
                    "type": "urn:miot-spec-v2:service:fan-control:00007809:test-ac1:1",
                    "description": "Fan Control",
                    "properties": [
                        {
                            "iid": 1,
                            "type": "urn:miot-spec-v2:property:fan-level:00000016:test-ac1:1",
                            "description": "Fan Level",
                            "format": "uint8",
                            "access": ["read", "write", "notify"],
                            "value-list": [
                                {"value": 0, "description": "Auto"},
                                {"value": 1, "description": "Low"},
                                {"value": 2, "description": "Medium"},
                                {"value": 3, "description": "High"},
                            ],
                        },
                        {
                            "iid": 2,
                            "type": "urn:miot-spec-v2:property:vertical-swing:00000018:test-ac1:1",
                            "description": "Vertical Swing",
                            "format": "bool",
                            "access": ["read", "write", "notify"],
                        },
                    ],
                },
                {
                    "iid": 4,
                    "type": "urn:miot-spec-v2:service:environment:0000780A:test-ac1:1",
                    "description": "Environment",
                    "properties": [
                        {
                            "iid": 1,
                            "type": "urn:miot-spec-v2:property:temperature:00000020:test-ac1:1",
                            "description": "Temperature",
                            "format": "float",
                            "access": ["read", "notify"],
                            "unit": "celsius",
                        },
                        {
                            "iid": 2,
                            "type": "urn:miot-spec-v2:property:relative-humidity:0000000C:test-ac1:1",
                            "description": "Relative Humidity",
                            "format": "uint8",
                            "access": ["read", "notify"],
                            "unit": "percentage",
                        },
                    ],
                },
            ],
        }
    )
def _make_fan_spec():
    return parse_spec(
        {
            "type": "urn:miot-spec-v2:device:fan:0000A005:test-fan1:1",
            "description": "Test Fan",
            "services": [
                {
                    "iid": 2,
                    "type": "urn:miot-spec-v2:service:fan:00007808:test-fan1:1",
                    "description": "Fan",
                    "properties": [
                        {
                            "iid": 1,
                            "type": "urn:miot-spec-v2:property:on:00000006:test-fan1:1",
                            "description": "Switch Status",
                            "format": "bool",
                            "access": ["read", "write", "notify"],
                        },
                        {
                            "iid": 2,
                            "type": "urn:miot-spec-v2:property:stepless-fan-level:00000027:test-fan1:1",
                            "description": "Speed",
                            "format": "uint8",
                            "access": ["read", "write", "notify"],
                            "value-range": [1, 100, 1],
                        },
                        {
                            "iid": 3,
                            "type": "urn:miot-spec-v2:property:horizontal-swing:00000017:test-fan1:1",
                            "description": "Horizontal Swing",
                            "format": "bool",
                            "access": ["read", "write", "notify"],
                        },
                        {
                            "iid": 4,
                            "type": "urn:miot-spec-v2:property:mode:00000008:test-fan1:1",
                            "description": "Mode",
                            "format": "uint8",
                            "access": ["read", "write", "notify"],
                            "value-list": [
                                {"value": 0, "description": "Straight Wind"},
                                {"value": 1, "description": "Natural Wind"},
                                {"value": 2, "description": "Sleep"},
                            ],
                        },
                    ],
                }
            ],
        }
    )
def _make_cover_spec():
    return parse_spec(
        {
            "type": "urn:miot-spec-v2:device:curtain:0000A00C:test-curtain1:1",
            "description": "Test Curtain",
            "services": [
                {
                    "iid": 2,
                    "type": "urn:miot-spec-v2:service:curtain:00007816:test-curtain1:1",
                    "description": "Curtain",
                    "properties": [
                        {
                            "iid": 1,
                            "type": "urn:miot-spec-v2:property:motor-control:00000038:test-curtain1:1",
                            "description": "Motor Control",
                            "format": "uint8",
                            "access": ["write"],
                            "value-list": [
                                {"value": 0, "description": "Pause"},
                                {"value": 1, "description": "Open"},
                                {"value": 2, "description": "Close"},
                            ],
                        },
                        {
                            "iid": 2,
                            "type": "urn:miot-spec-v2:property:target-position:0000003A:test-curtain1:1",
                            "description": "Target Position",
                            "format": "uint8",
                            "access": ["read", "write", "notify"],
                            "value-range": [0, 100, 1],
                        },
                        {
                            "iid": 3,
                            "type": "urn:miot-spec-v2:property:current-position:00000039:test-curtain1:1",
                            "description": "Current Position",
                            "format": "uint8",
                            "access": ["read", "notify"],
                            "value-range": [0, 100, 1],
                        },
                        {
                            "iid": 4,
                            "type": "urn:miot-spec-v2:property:status:00000007:test-curtain1:1",
                            "description": "Status",
                            "format": "uint8",
                            "access": ["read", "notify"],
                            "value-list": [
                                {"value": 0, "description": "Stopped"},
                                {"value": 1, "description": "Opening"},
                                {"value": 2, "description": "Closing"},
                            ],
                        },
                    ],
                }
            ],
        }
    )
def _make_vacuum_spec():
    return parse_spec(
        {
            "type": "urn:miot-spec-v2:device:vacuum:0000A006:test-vac1:1",
            "description": "Test Vacuum",
            "services": [
                {
                    "iid": 2,
                    "type": "urn:miot-spec-v2:service:vacuum:00007810:test-vac1:1",
                    "description": "Robot Cleaner",
                    "properties": [
                        {
                            "iid": 1,
                            "type": "urn:miot-spec-v2:property:status:00000007:test-vac1:1",
                            "description": "Status",
                            "format": "uint8",
                            "access": ["read", "notify"],
                            "value-list": [
                                {"value": 1, "description": "Idle"},
                                {"value": 2, "description": "Sweeping"},
                                {"value": 3, "description": "Paused"},
                                {"value": 4, "description": "Charging"},
                                {"value": 5, "description": "Go Charging"},
                                {"value": 6, "description": "Error"},
                            ],
                        },
                        {
                            "iid": 2,
                            "type": "urn:miot-spec-v2:property:fan-level:00000016:test-vac1:1",
                            "description": "Suction Level",
                            "format": "uint8",
                            "access": ["read", "write", "notify"],
                            "value-list": [
                                {"value": 0, "description": "Silent"},
                                {"value": 1, "description": "Standard"},
                                {"value": 2, "description": "Strong"},
                                {"value": 3, "description": "Turbo"},
                            ],
                        },
                    ],
                    "actions": [
                        {
                            "iid": 1,
                            "type": "urn:miot-spec-v2:action:start-sweep:00002804:test-vac1:1",
                            "description": "Start Sweep",
                            "in": [],
                            "out": [],
                        },
                        {
                            "iid": 2,
                            "type": "urn:miot-spec-v2:action:stop-sweeping:00002805:test-vac1:1",
                            "description": "Stop Sweeping",
                            "in": [],
                            "out": [],
                        },
                        {
                            "iid": 3,
                            "type": "urn:miot-spec-v2:action:pause-sweeping:0000280C:test-vac1:1",
                            "description": "Pause Sweeping",
                            "in": [],
                            "out": [],
                        },
                    ],
                },
                {
                    "iid": 3,
                    "type": "urn:miot-spec-v2:service:battery:00007805:test-vac1:1",
                    "description": "Battery",
                    "properties": [
                        {
                            "iid": 1,
                            "type": "urn:miot-spec-v2:property:battery-level:00000014:test-vac1:1",
                            "description": "Battery Level",
                            "format": "uint8",
                            "access": ["read", "notify"],
                            "unit": "percentage",
                        }
                    ],
                    "actions": [
                        {
                            "iid": 1,
                            "type": "urn:miot-spec-v2:action:start-charge:00002802:test-vac1:1",
                            "description": "Start Charge",
                            "in": [],
                            "out": [],
                        }
                    ],
                },
            ],
        }
    )
async def test_climate_discovery_state_and_commands(broker) -> None:
    hub_box: list[_RichFakeHub] = []

    async def factory(_cfg: Config) -> tuple[EventBus, _RichFakeHub]:
        bus = EventBus()
        hub = _RichFakeHub(bus)
        did = "ac.1"
        hub.devices = [DeviceInfo(did, "test.ac.v1", "Living Room AC", protocol="wifi", online=True)]
        hub.specs_map[did] = _make_ac_spec()
        hub.entities_map[did] = [
            EntityDesc(
                platform=Platform.CLIMATE,
                key="climate_2",
                name="Living Room AC",
                siid=2,
                unit="°C",
                props={
                    "on": PropRef(2, 1),
                    "mode": PropRef(2, 2),
                    "target_temperature": PropRef(2, 3),
                    "fan_level": PropRef(3, 1),
                    "swing": PropRef(3, 2),
                    "current_temperature": PropRef(4, 1),
                    "current_humidity": PropRef(4, 2),
                },
                options={
                    "temp_range": (16.0, 30.0, 0.5),
                    "hvac_modes": ["Auto", "Cool", "Dry", "Heat", "Fan"],
                    "fan_modes": ["Auto", "Low", "Medium", "High"],
                },
                primary=True,
            )
        ]
        hub.props = {
            PropKey(did, 2, 1): False,
            PropKey(did, 2, 2): 1,       # Cool, but on=False -> mode state must be "off"
            PropKey(did, 2, 3): 25.5,
            PropKey(did, 3, 1): 2,       # Medium
            PropKey(did, 3, 2): True,
            PropKey(did, 4, 1): 27.2,
            PropKey(did, 4, 2): 54,
        }
        hub_box.append(hub)
        return bus, hub

    d = Daemon(make_config(broker), stack_factory=factory)
    await d.start()
    try:
        cfg_topic = "homeassistant/climate/t_ac_1/climate_2/config"
        await until(lambda: cfg_topic in broker.retained)
        p = _disc(broker, cfg_topic)
        assert p["unique_id"] == "t_ac_1_climate_2"
        assert p["device"]["identifiers"] == ["unihome_ac.1"]
        assert p["availability_mode"] == "all"
        assert p["modes"] == ["off", "auto", "cool", "dry", "heat", "fan_only"]
        assert p["mode_state_topic"] == f"{BASE}/ac_1/climate_2/mode"
        assert p["mode_command_topic"] == f"{BASE}/ac_1/climate_2/mode/set"
        assert p["power_command_topic"] == f"{BASE}/ac_1/climate_2/power/set"
        assert p["temperature_state_topic"] == f"{BASE}/ac_1/climate_2/temperature"
        assert p["temperature_command_topic"] == f"{BASE}/ac_1/climate_2/temperature/set"
        assert p["min_temp"] == 16 and p["max_temp"] == 30 and p["temp_step"] == 0.5
        assert p["temperature_unit"] == "C"
        assert p["current_temperature_topic"] == f"{BASE}/ac_1/climate_2/current_temperature"
        assert p["current_humidity_topic"] == f"{BASE}/ac_1/climate_2/current_humidity"
        assert p["fan_mode_state_topic"] == f"{BASE}/ac_1/climate_2/fan_mode"
        assert p["fan_mode_command_topic"] == f"{BASE}/ac_1/climate_2/fan_mode/set"
        assert p["fan_modes"] == ["Auto", "Low", "Medium", "High"]
        assert p["swing_mode_state_topic"] == f"{BASE}/ac_1/climate_2/swing_mode"
        assert p["swing_mode_command_topic"] == f"{BASE}/ac_1/climate_2/swing_mode/set"

        # Initial state: on=False overrides mode=1 -> "off"
        await until(lambda: f"{BASE}/ac_1/climate_2/mode" in broker.retained)
        assert broker.retained[f"{BASE}/ac_1/climate_2/mode"] == b"off"
        assert broker.retained[f"{BASE}/ac_1/climate_2/temperature"] == b"25.5"
        assert broker.retained[f"{BASE}/ac_1/climate_2/current_temperature"] == b"27.2"
        assert broker.retained[f"{BASE}/ac_1/climate_2/current_humidity"] == b"54"
        assert broker.retained[f"{BASE}/ac_1/climate_2/fan_mode"] == b"Medium"
        assert broker.retained[f"{BASE}/ac_1/climate_2/swing_mode"] == b"on"

        hub = hub_box[0]
        # Turning on via device push restores cached mode ("cool")
        hub.push(PropKey("ac.1", 2, 1), True)
        await until(lambda: broker.retained[f"{BASE}/ac_1/climate_2/mode"] == b"cool")

        # Command: mode/set -> "heat" sets on=True and mode=3
        broker.inject(f"{BASE}/ac_1/climate_2/mode/set", "heat")
        await until(lambda: hub.props[PropKey("ac.1", 2, 2)] == 3)
        await until(lambda: broker.retained[f"{BASE}/ac_1/climate_2/mode"] == b"heat")

        # Command: mode/set -> "off" sets on=False
        broker.inject(f"{BASE}/ac_1/climate_2/mode/set", "off")
        await until(lambda: hub.props[PropKey("ac.1", 2, 1)] is False)
        await until(lambda: broker.retained[f"{BASE}/ac_1/climate_2/mode"] == b"off")

        # Command: power/set -> "ON" restores "heat"
        broker.inject(f"{BASE}/ac_1/climate_2/power/set", "ON")
        await until(lambda: hub.props[PropKey("ac.1", 2, 1)] is True)
        await until(lambda: broker.retained[f"{BASE}/ac_1/climate_2/mode"] == b"heat")

        # Command: temperature/set, fan_mode/set, swing_mode/set
        broker.inject(f"{BASE}/ac_1/climate_2/temperature/set", "22.5")
        await until(lambda: hub.props[PropKey("ac.1", 2, 3)] == 22.5)
        await until(lambda: broker.retained[f"{BASE}/ac_1/climate_2/temperature"] == b"22.5")

        broker.inject(f"{BASE}/ac_1/climate_2/fan_mode/set", "High")
        await until(lambda: hub.props[PropKey("ac.1", 3, 1)] == 3)
        await until(lambda: broker.retained[f"{BASE}/ac_1/climate_2/fan_mode"] == b"High")

        broker.inject(f"{BASE}/ac_1/climate_2/swing_mode/set", "off")
        await until(lambda: hub.props[PropKey("ac.1", 3, 2)] is False)
        await until(lambda: broker.retained[f"{BASE}/ac_1/climate_2/swing_mode"] == b"off")

        # Invalid commands rejected with invalid metric
        inv0 = d.metrics.counter_value("unihome_commands_total", {"result": "invalid"})
        broker.inject(f"{BASE}/ac_1/climate_2/mode/set", "warp_drive")
        broker.inject(f"{BASE}/ac_1/climate_2/temperature/set", "42")
        broker.inject(f"{BASE}/ac_1/climate_2/fan_mode/set", "Jet")
        await until(lambda: d.metrics.counter_value("unihome_commands_total", {"result": "invalid"}) == inv0 + 3)

        # Stale retained command redelivered on reconnect must be ignored
        broker.retained[f"{BASE}/ac_1/climate_2/mode/set"] = b"cool"
        n_conn = len(broker.connects)
        broker.drop_all()
        await until(lambda: len(broker.connects) == n_conn + 1 and d.mqtt.connected, timeout=6)
        await asyncio.sleep(0.15)
        assert hub.props[PropKey("ac.1", 2, 2)] == 3
    finally:
        await d.stop()
async def test_fan_discovery_state_and_commands(broker) -> None:
    hub_box: list[_RichFakeHub] = []

    async def factory(_cfg: Config) -> tuple[EventBus, _RichFakeHub]:
        bus = EventBus()
        hub = _RichFakeHub(bus)
        did = "fan.1"
        hub.devices = [DeviceInfo(did, "test.fan.v1", "Standing Fan", protocol="wifi", online=True)]
        hub.specs_map[did] = _make_fan_spec()
        hub.entities_map[did] = [
            EntityDesc(
                platform=Platform.FAN,
                key="fan_2",
                name="Standing Fan",
                siid=2,
                props={
                    "on": PropRef(2, 1),
                    "speed": PropRef(2, 2),
                    "swing": PropRef(2, 3),
                    "mode": PropRef(2, 4),
                },
                options={
                    "speed_range": (1, 100),
                    "modes": ["Straight Wind", "Natural Wind", "Sleep"],
                },
                primary=True,
            )
        ]
        hub.props = {
            PropKey(did, 2, 1): True,
            PropKey(did, 2, 2): 40,
            PropKey(did, 2, 3): False,
            PropKey(did, 2, 4): 0,
        }
        hub_box.append(hub)
        return bus, hub

    d = Daemon(make_config(broker), stack_factory=factory)
    await d.start()
    try:
        cfg_topic = "homeassistant/fan/t_fan_1/fan_2/config"
        await until(lambda: cfg_topic in broker.retained)
        p = _disc(broker, cfg_topic)
        assert p["state_topic"] == f"{BASE}/fan_1/fan_2/state"
        assert p["command_topic"] == f"{BASE}/fan_1/fan_2/set"
        assert p["percentage_state_topic"] == f"{BASE}/fan_1/fan_2/percentage"
        assert p["percentage_command_topic"] == f"{BASE}/fan_1/fan_2/percentage/set"
        assert p["oscillation_state_topic"] == f"{BASE}/fan_1/fan_2/oscillation"
        assert p["oscillation_command_topic"] == f"{BASE}/fan_1/fan_2/oscillation/set"
        assert p["payload_oscillation_on"] == "ON"
        assert p["payload_oscillation_off"] == "OFF"
        assert p["preset_mode_state_topic"] == f"{BASE}/fan_1/fan_2/preset_mode"
        assert p["preset_mode_command_topic"] == f"{BASE}/fan_1/fan_2/preset_mode/set"
        assert p["preset_modes"] == ["Straight Wind", "Natural Wind", "Sleep"]

        await until(lambda: f"{BASE}/fan_1/fan_2/percentage" in broker.retained)
        assert broker.retained[f"{BASE}/fan_1/fan_2/state"] == b"ON"
        assert broker.retained[f"{BASE}/fan_1/fan_2/percentage"] == b"40"
        assert broker.retained[f"{BASE}/fan_1/fan_2/oscillation"] == b"OFF"
        assert broker.retained[f"{BASE}/fan_1/fan_2/preset_mode"] == b"Straight Wind"

        hub = hub_box[0]
        # Set percentage -> updates speed & ensures on=True
        broker.inject(f"{BASE}/fan_1/fan_2/percentage/set", "75")
        await until(lambda: hub.props[PropKey("fan.1", 2, 2)] == 75)
        await until(lambda: broker.retained[f"{BASE}/fan_1/fan_2/percentage"] == b"75")

        # Set percentage 0 -> turns fan off, percentage state becomes 0
        broker.inject(f"{BASE}/fan_1/fan_2/percentage/set", "0")
        await until(lambda: hub.props[PropKey("fan.1", 2, 1)] is False)
        await until(lambda: broker.retained[f"{BASE}/fan_1/fan_2/state"] == b"OFF")
        await until(lambda: broker.retained[f"{BASE}/fan_1/fan_2/percentage"] == b"0")

        # Turn back ON -> percentage reflects cached speed 75
        broker.inject(f"{BASE}/fan_1/fan_2/set", "ON")
        await until(lambda: hub.props[PropKey("fan.1", 2, 1)] is True)
        await until(lambda: broker.retained[f"{BASE}/fan_1/fan_2/percentage"] == b"75")

        # Oscillation & preset mode
        broker.inject(f"{BASE}/fan_1/fan_2/oscillation/set", "ON")
        await until(lambda: hub.props[PropKey("fan.1", 2, 3)] is True)
        await until(lambda: broker.retained[f"{BASE}/fan_1/fan_2/oscillation"] == b"ON")

        broker.inject(f"{BASE}/fan_1/fan_2/preset_mode/set", "Natural Wind")
        await until(lambda: hub.props[PropKey("fan.1", 2, 4)] == 1)
        await until(lambda: broker.retained[f"{BASE}/fan_1/fan_2/preset_mode"] == b"Natural Wind")

        # Invalid percentage & preset rejected
        inv0 = d.metrics.counter_value("unihome_commands_total", {"result": "invalid"})
        broker.inject(f"{BASE}/fan_1/fan_2/percentage/set", "105")
        broker.inject(f"{BASE}/fan_1/fan_2/preset_mode/set", "Hurricane")
        await until(lambda: d.metrics.counter_value("unihome_commands_total", {"result": "invalid"}) == inv0 + 2)
    finally:
        await d.stop()
