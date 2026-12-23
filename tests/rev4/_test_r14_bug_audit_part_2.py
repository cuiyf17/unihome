# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_r14_bug_audit' == '__init__' else _il.import_module('.test_r14_bug_audit', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

# ------------------------------------------------------------------ 7. AI undo, check_value, confirm, catalog


async def test_ai_undo_retry_after_failure_and_one_sided_bounds_and_nan_catalog():
    from unihome.ai.catalog import AiAction, AiDevice, AiProp, Catalog, RISK_OPENER, build_catalog
    from unihome.ai.executor import Executor
    from unihome.ai.plan import StepError, check_value
    from unihome.ai.service import AiService

    # 7a) One-sided min / max bounds enforced in check_value
    p_min_only = AiProp(id="fan.speed", siid=2, piid=1, type="int", writable=True, min=1, max=None)
    p_max_only = AiProp(id="fan.limit", siid=2, piid=2, type="float", writable=True, min=None, max=50.0)
    with pytest.raises(StepError):
        check_value(p_min_only, 0)
    assert check_value(p_min_only, 5) == (5, 5)
    with pytest.raises(StepError):
        check_value(p_max_only, 55.0)
    assert check_value(p_max_only, -5.0) == (-5.0, -5.0)

    # 7b) Catalog omits NaN/Inf cached sensor values so cat.text is strict RFC 8259 JSON
    dev_nan = AiDevice(
        did="d_sensor",
        name="Room Sensor",
        kind="sensor",
        props=(
            AiProp(id="sensor.temp", siid=2, piid=1, type="float", value=float("nan")),
            AiProp(id="sensor.hum", siid=2, piid=2, type="float", value=45.5),
        ),
    )
    cat_nan = build_catalog([dev_nan])
    parsed = json.loads(
        cat_nan.text,
        parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"non-standard JSON token {c}")),
    )
    assert "value" not in parsed[0]["props"][0]
    assert parsed[0]["props"][1]["value"] == 45.5

    # 7c) Executor.undo keeps undone=False when undo fails or AI is disabled, allowing retry
    state: dict[tuple[str, int, int], Any] = {("lamp1", 2, 1): False}
    refuse_writes = False
    calls: list[tuple[str, Any]] = []

    class _FakeHub:
        def cached(self, key: PropKey) -> PropValue | None:
            if (key.did, key.siid, key.piid) in state:
                return PropValue(key, state[(key.did, key.siid, key.piid)], code=0)
            return None

        async def set_props(self, did: str, values: dict[tuple[int, int], Any]) -> list[PropValue]:
            calls.append((did, dict(values)))
            if refuse_writes:
                return [PropValue(PropKey(did, s, p), v, code=-4004) for (s, p), v in values.items()]
            for (s, p), v in values.items():
                state[(did, s, p)] = v
            return [PropValue(PropKey(did, s, p), v, code=0) for (s, p), v in values.items()]

        async def action(self, did: str, siid: int, aiid: int, params: tuple[Any, ...]) -> dict[str, Any]:
            calls.append((f"act:{did}", (siid, aiid, params)))
            return {"code": 0}

    now = [100.0]
    ex = Executor(_FakeHub(), clock=lambda: now[0], cooldown_s=2.0)
    dev_lamp = AiDevice(
        did="lamp1",
        name="Desk Lamp",
        kind="light",
        props=(AiProp(id="light.on", siid=2, piid=1, type="bool", writable=True, value=False),),
    )
    dev_gate = AiDevice(
        did="gate1",
        name="Garage",
        kind="opener",
        risk=RISK_OPENER,
        actions=(AiAction(id="opener.trigger", siid=2, aiid=1),),
    )
    cat = Catalog(devices={"d1": dev_lamp, "d2": dev_gate}, text="[]")
    svc = AiService(client=lambda: None, catalog=lambda: cat, executor=ex, clock=lambda: now[0])

    # Run fast-path on lamp1 (False -> True)
    cmd_res = await svc.command("turn on desk lamp", lang="en", source="panel")
    assert len(cmd_res["done"]) == 1 and state[("lamp1", 2, 1)] is True

    # Undo while AI actions are disabled -> skipped, row stays undoable!
    ex.enabled = False
    u1 = await ex.undo()
    assert not u1.done and len(u1.skipped) == 1
    assert ex.last_batch(undoable=True) == cmd_res["batch"]

    # Undo while device refuses write -> skipped, row STILL stays undoable!
    ex.enabled = True
    refuse_writes = True
    u2 = await ex.undo()
    assert not u2.done and len(u2.skipped) == 1
    assert ex.last_batch(undoable=True) == cmd_res["batch"]

    # Device recovers -> retry undo succeeds and restores False!
    refuse_writes = False
    u3 = await ex.undo()
    assert len(u3.done) == 1 and state[("lamp1", 2, 1)] is False
    assert ex.last_batch(undoable=True) is None

    # 7d) AiService.confirm deduplicates duplicate indices=[0, 0, 0]
    from unihome.ai.plan import Step

    calls.clear()
    pid = svc._store(
        [Step(did="gate1", alias="d2", name="Garage", kind="action", target="opener.trigger",
              siid=2, iid=1, risk=RISK_OPENER, needs_confirm=True)],
        "open garage",
    )
    conf_res = await svc.confirm(pid, indices=[0, 0, 0])
    assert len(conf_res["done"]) == 1 and conf_res["skipped"] == []
    assert calls == [("act:gate1", (2, 1, ()))]
