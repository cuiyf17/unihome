# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_app_parity_entities' == '__init__' else _il.import_module('.test_app_parity_entities', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def test_cloud_power_cost_generalized_to_any_stat_power_cost_key_model() -> None:
    cz = load_customizes()
    assert cz.model_options("cuco.plug.cp2").get("stat_power_cost_key") == "2.2"
    assert cz.model_options("xiaomi.plug.mcn003").get("stat_power_cost_key") == "3.1"

    bus = topics.EventBus()
    hub = Hub(bus, TransportRouter([], bus), validate=True)
    devs = [
        DeviceInfo(did="cp2", model="cuco.plug.cp2", name="CP2"),
        DeviceInfo(did="mcn", model="xiaomi.plug.mcn003", name="MCN"),
    ]
    hub.merge_devices(TransportKind.XIAOMIHUB, devs)
    stub_spec = parse_spec({
        "type": f"urn:{NS}:device:outlet:0000A002:fake:1",
        "services": [_s(2, "outlet", [_p(1, "on", "bool")])],
    })
    for did in ("cp2", "mcn"):
        hub.set_spec(did, stub_spec)

    rt = SimpleNamespace(
        hass=None,
        entry=SimpleNamespace(options={}),
        hub=hub,
        bus=bus,
        excluded=set(),
        option=lambda _k, default=None: default,
        localize=None,
        apply_display=lambda _did, d: d,
        has_gateway_root=lambda _did: False,
    )

    async def _localize(_did, descs):
        return descs

    rt.localize = _localize
    mgr = EntityManager(rt)

    cp2_descs = {d.key: d for d in await mgr._raw_descriptions("cp2")}
    mcn_descs = {d.key: d for d in await mgr._raw_descriptions("mcn")}
    assert {"power_cost_today", "power_cost_month"} <= set(cp2_descs)
    assert cp2_descs["power_cost_today"].options["stat_key"] == "2.2"
    assert {"power_cost_today", "power_cost_month"} <= set(mcn_descs)
    assert mcn_descs["power_cost_today"].options["stat_key"] == "3.1"
