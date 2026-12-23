# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_r15_router_ecosystems' == '__init__' else _il.import_module('.test_r15_router_ecosystems', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def test_ai_rules_deferred_at_boot_reindex_on_spec_and_steward_ensure_ready() -> None:
    from custom_components.unihome.ai.control import AiManager

    bus = EventBus()
    spec = parse_spec({
        "type": "urn:miot-spec-v2:device:light:0000A001:x-y:1",
        "services": [{
            "iid": 2,
            "type": "urn:miot-spec-v2:service:light:00007802:x-y:1",
            "properties": [
                {"iid": 1, "type": "urn:miot-spec-v2:property:on:00000006:x-y:1",
                 "format": "bool", "access": ["read", "write", "notify"]},
            ],
        }],
    })
    # Unit test: RuleBook.load() preserves status="enabled" when catalog is empty
    writes: list[Any] = []

    class _FakeHub:
        def __init__(self) -> None:
            self.spec_attached = False
            self.values: dict[PropKey, Any] = {}

        def cached(self, k: PropKey) -> Any:
            return PropValue(k, self.values[k]) if k in self.values else None

        async def set_props(self, did: str, values: dict[tuple[int, int], Any], *, clamp: bool = False) -> list[PropValue]:
            writes.append((did, values))
            return [PropValue(PropKey(did, s, p), v) for (s, p), v in values.items()]

        def catalog(self) -> Catalog:
            if not self.spec_attached:
                return build_catalog([])
            return build_catalog([device_from_spec("1001", "Lamp", spec)])

    fh = _FakeHub()
    ex = Executor(fh, cooldown_s=0, rate_per_min=100)
    engine = RuleEngine(ex, fh.catalog, read=lambda d, s, p: fh.values.get(PropKey(d, s, p)),
                        now_local=lambda: dt.datetime(2026, 12, 3, 12, 0, 0))
    book = RuleBook(engine, fh.catalog)
    stored_rule = [{
        "id": "r1",
        "name": "Auto",
        "text": "auto",
        "status": "enabled",
        "error": "",
        "triggers": [{"type": "state", "device": "1001", "prop": "light.on", "op": "changed"}],
        "conditions": [],
        "actions": [{"device": "1001", "prop": "light.on", "value": False}],
        "cooldown_s": 10,
        "max_per_hour": 10,
    }]
    book.load(stored_rule)
    assert book.get("r1")["status"] == "enabled"

    # Now spec arrives and book.reindex() indexes the rule
    fh.spec_attached = True
    book.reindex()
    fh.values[PropKey("1001", 2, 1)] = False
    engine._last[("1001", 2, 1)] = False
    engine.on_prop("1001", 2, 1, True)
    await engine.drain()
    assert writes == [("1001", {(2, 1): False})]

    # AiManager._steward_run calls ensure_ready() and Hub.on_spec triggers reindex
    hub = Hub(bus, SimpleNamespace(get_props=lambda k: [], set_props=lambda v: [], call_action=lambda c: {}), validate=False)
    hub.start()
    hub.merge_devices(K.XIAOMIHUB, [DeviceInfo(did="1001", model="x.light.1", name="Lamp")])
    entry = SimpleNamespace(
        entry_id="e1",
        options={
            "ai": {"enabled": True, "allowed": ["1001"], "steward": True},
            "ai_rules": stored_rule,
        },
    )
    rt = SimpleNamespace(
        hub=hub, bus=bus, entry=entry, language="en", excluded=set(),
        _reg_lookups=lambda: (None, None),
        _reg_name_and_room=lambda did, info, **_kw: (info.name or did, ""),
        panel_push=lambda *_a: None,
    )
    hass = SimpleNamespace(loop=asyncio.get_running_loop(), data={"unihome": {}})
    mgr = AiManager(hass, rt)
    mgr.start()
    try:
        assert mgr.book.get("r1")["status"] == "enabled"
        hub.set_spec("1001", spec)
        assert ("1001", 2, 1) in mgr.engine._watch

        ensure_called = []

        async def spy_ready() -> None:
            ensure_called.append(1)

        async def fake_run_once() -> dict[str, Any]:
            return {}

        mgr.ensure_ready = spy_ready  # type: ignore[method-assign]
        mgr.steward.run_once = fake_run_once  # type: ignore[method-assign]
        await mgr._steward_run()
        assert ensure_called == [1]
    finally:
        await mgr.async_stop()
        hub.stop()
