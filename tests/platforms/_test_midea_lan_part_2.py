# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_midea_lan' == '__init__' else _il.import_module('.test_midea_lan', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

@pytest.mark.asyncio
async def test_midea_v2_ac_transport_poll_write_and_readback() -> None:
    server, port, ac_state, _cc, _frames, server_writers = await _start_fake_midea_server(
        device_type=DeviceType.AIR_CONDITIONER,
        version=2,
        device_id=445566,
    )
    tr: MideaTransport | None = None
    try:
        probe = await probe_midea_lan("127.0.0.1", port=port, device_id=445566)
        assert probe["reachable"] is True
        assert probe["version"] == 2
        assert probe["state"]["target_temperature"] == 24.5

        bus = EventBus()
        specs = SpecLoader(fetcher=None)
        cfg = MideaConfig(host="127.0.0.1", port=port, device_id=445566, device_type=0xAC)
        tr = MideaTransport(bus, cfg, spec_loader=specs, poll_interval=5.0, readback_delay=0.05)

        devs: list = []
        props_seen: list[PropValue] = []
        bus.subscribe(DEVICES, devs.append)
        bus.subscribe(PROP, props_seen.append)

        await tr.start()
        did = f"{DID_PREFIX}445566"
        assert len(devs) == 1
        assert tr.can_reach(did)

        vals = await tr.get_props([PropKey(did, *TARGET_TEMP), PropKey(did, *INDOOR_TEMP), PropKey(did, *OUTDOOR_TEMP)])
        assert [v.value for v in vals] == [24.5, 26.2, 30.4]

        await tr.set_props(
            [
                PropValue(PropKey(did, *TARGET_TEMP), 21.5),
                PropValue(PropKey(did, *ECO), True),
                PropValue(PropKey(did, *FAN_LEVEL), ACFanSpeed.HIGH),
            ]
        )
        # Wait for 0.05s readback poll to verify confirmed state on the fake AC
        await asyncio.sleep(0.12)
        assert ac_state["target_temp"] == 21.5
        assert ac_state["eco"] is True
        assert ac_state["fan_speed"] == ACFanSpeed.HIGH

        snap = tr.snapshot()
        assert snap["devices"][0]["online"] is True
        assert snap["devices"][0]["version"] == 2
    finally:
        if tr is not None:
            await tr.stop()
        for w in list(server_writers):
            w.close()
        server.close()
        await server.wait_closed()
