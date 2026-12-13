"""Rules: compile with the fake model, approve, run locally, loop guards; steward mode."""
from __future__ import annotations

import datetime as dt
import json

import pytest

from unihome.ai.client import ChatClient
from unihome.ai.executor import Executor
from unihome.ai.rules import (
    RuleBook,
    RuleEngine,
    RuleError,
    compile_rule,
    find_cycle,
    in_window,
    validate_rule,
)
from unihome.ai.service import AiService
from unihome.ai.steward import MIN_INTERVAL_S, Steward
from unihome.core.types import PropKey

from .conftest import Clock

HOT = {"name": "Fan when hot",
       "triggers": [{"type": "state", "device": "d2",
                     "prop": "temperature-humidity-sensor.temperature", "op": "gt", "value": 28}],
       "actions": [{"device": "d5", "prop": "fan.on", "value": True}],
       "cooldown_s": 60, "max_per_hour": 2}


class Env:
    def __init__(self, hub, *, now=None):
        self.hub = hub
        self.clock = Clock()
        self.now = now or dt.datetime(2026, 12, 3, 12, 0, 0)
        self.ex = Executor(hub, clock=self.clock, cooldown_s=0, rate_per_min=1000)
        self.engine = RuleEngine(self.ex, hub.catalog, read=self.read, clock=self.clock,
                                 now_local=lambda: self.now)
        self.book = RuleBook(self.engine, hub.catalog)

    def read(self, did, siid, piid):
        pv = self.hub.cached(PropKey(did, siid, piid))
        return pv.value if pv else None

    def push(self, did, siid, piid, value):
        self.hub.values[PropKey(did, siid, piid)] = value
        self.engine.on_prop(did, siid, piid, value)

    def add(self, body, text="rule"):
        from unihome.ai.rules import new_rule

        return self.book.add(new_rule(validate_rule(body, self.hub.catalog()), text))


@pytest.fixture
def env(hub):
    return Env(hub)


def test_validate_normalizes_to_device_ids(hub):
    body = validate_rule(HOT, hub.catalog())
    assert body["triggers"][0]["device"] == "1002"
    assert body["actions"] == [{"device": "1005", "prop": "fan.on", "value": True}]


@pytest.mark.parametrize("patch,why", [
    ({"actions": [{"device": "d4", "prop": "heater.on", "value": True}]}, "risky"),
    ({"actions": [{"device": "d3", "action": "lock.lock"}]}, "risky"),
    ({"actions": [{"device": "d3", "action": "lock.unlock"}]}, "not allowed"),
    ({"actions": [{"device": "d1", "method": "set_properties"}]}, "needs prop"),
    ({"actions": []}, "actions"),
    ({"triggers": []}, "triggers"),
    ({"triggers": [{"type": "cron", "expr": "* * * * *"}]}, "trigger type"),
    ({"triggers": [{"type": "time", "at": "25:00"}]}, "HH:MM"),
    ({"triggers": [{"type": "time", "at": "07:00", "days": [7]}]}, "days"),
    ({"triggers": [{"type": "interval", "minutes": 0}]}, "minutes"),
    ({"triggers": [{"type": "state", "device": "d9", "prop": "x", "op": "eq", "value": 1}]},
     "not allowed"),
    ({"triggers": [{"type": "state", "device": "d1", "prop": "light.on", "op": "gt",
                    "value": 1}]}, "not a number"),
    ({"triggers": [{"type": "state", "device": "d2",
                    "prop": "temperature-humidity-sensor.temperature", "op": "zz", "value": 1}]},
     "op must be"),
    ({"cooldown_s": 1}, "cooldown_s"),
    ({"max_per_hour": 500}, "max_per_hour"),
    ({"script": "x"}, "unknown keys"),
    ({"conditions": [{"type": "state", "device": "d1", "prop": "light.on", "op": "changed"}]},
     "changed"),
])
def test_validate_rejects(hub, patch, why):
    with pytest.raises(RuleError) as ei:
        validate_rule({**HOT, **patch}, hub.catalog())
    assert why in str(ei.value)


async def test_compile_with_fake_model(hub, fake_ai, session):
    client = ChatClient(session, fake_ai.base_url, model="m", retry_delay=0)
    svc = AiService(client=lambda: client, catalog=hub.catalog, executor=Executor(hub))
    fake_ai.reply("Here is your rule:\n```json\n" + json.dumps(
        {**HOT, "reply": "Turns the fan on above 28 °C"}) + "\n```")
    rule = await compile_rule(svc, "超过 28 度开风扇", "zh")
    assert rule["status"] == "pending" and rule["summary"].startswith("Turns the fan")
    assert rule["text"] == "超过 28 度开风扇" and rule["actions"][0]["device"] == "1005"
    assert "rule written in plain words" in fake_ai.requests[0]["messages"][0]["content"]
    # a compiled rule that reaches a risky device is refused at compile time
    fake_ai.reply({**HOT, "actions": [{"device": "d4", "prop": "heater.on", "value": True}]})
    with pytest.raises(RuleError):
        await compile_rule(svc, "turn the heater on when cold", "en")


async def test_pending_rule_does_not_run_until_approved(env):
    rule = env.add(HOT)
    env.push("1002", 2, 1, 29.0)
    await env.engine.drain()
    assert env.hub.writes == []
    env.push("1002", 2, 1, 20.0)
    env.book.approve(rule["id"])
    env.push("1002", 2, 1, 29.5)
    await env.engine.drain()
    assert env.hub.writes == [("1005", {(2, 1): True})]
    assert env.ex.audit()[0]["source"] == f"rule:{rule['id']}"


async def test_threshold_fires_on_edge_only_and_cooldown(env):
    rule = env.book.approve(env.add(HOT)["id"])
    env.push("1002", 2, 1, 29.0)          # 23.5 -> 29: edge
    env.push("1002", 2, 1, 30.0)          # still above: no new edge
    await env.engine.drain()
    assert len(env.hub.writes) == 1
    env.push("1002", 2, 1, 20.0)
    env.clock.advance(10)
    env.push("1002", 2, 1, 29.0)          # edge again but inside the 60 s cooldown
    await env.engine.drain()
    assert len(env.hub.writes) == 1
    assert env.engine.stats(rule["id"])["skipped"] == "cooldown"
    for _ in range(3):
        env.clock.advance(61)
        env.push("1002", 2, 1, 20.0)
        env.push("1002", 2, 1, 29.0)
        await env.engine.drain()
    assert len(env.hub.writes) == 2      # max_per_hour = 2
    assert env.engine.stats(rule["id"])["skipped"] == "max runs per hour"


async def test_own_write_echo_never_triggers(env):
    toggle = {"name": "echo", "triggers": [{"type": "state", "device": "d5", "prop": "fan.on",
                                            "op": "changed"}],
              "actions": [{"device": "d1", "prop": "light.on", "value": True}]}
    other = {"name": "back", "triggers": [{"type": "state", "device": "d1", "prop": "light.on",
                                           "op": "changed"}],
             "actions": [{"device": "d1", "prop": "light.brightness", "value": 70}]}
    env.book.approve(env.add(toggle)["id"])
    env.book.approve(env.add(other)["id"])
    env.push("1005", 2, 1, True)
    await env.engine.drain()
    env.push("1001", 2, 1, True)          # the echo of rule 1's own write, 0 s later
    await env.engine.drain()
    assert env.hub.writes == [("1001", {(2, 1): True})]


def test_cycle_refused_at_approve(env):
    a = {"name": "a", "triggers": [{"type": "state", "device": "d1", "prop": "light.on",
                                    "op": "changed"}],
         "actions": [{"device": "d5", "prop": "fan.on", "value": True}]}
    b = {"name": "b", "triggers": [{"type": "state", "device": "d5", "prop": "fan.on",
                                    "op": "changed"}],
         "actions": [{"device": "d1", "prop": "light.on", "value": False}]}
    env.book.approve(env.add(a)["id"])
    rb = env.add(b)
    with pytest.raises(RuleError) as ei:
        env.book.approve(rb["id"])
    assert "loop" in str(ei.value)
    self_loop = {"name": "s", "triggers": [{"type": "state", "device": "d1",
                                            "prop": "light.brightness", "op": "lt", "value": 50}],
                 "actions": [{"device": "d1", "prop": "light.brightness", "value": 30}]}
    with pytest.raises(RuleError):
        env.book.approve(env.add(self_loop)["id"])
    assert find_cycle([]) is None


async def test_two_rules_fighting_over_one_value(env):
    on = {"name": "on", "triggers": [{"type": "interval", "minutes": 1}],
          "actions": [{"device": "d1", "prop": "light.on", "value": True}]}
    off = {"name": "off", "triggers": [{"type": "interval", "minutes": 1}],
           "actions": [{"device": "d1", "prop": "light.on", "value": False}]}
    r1 = env.book.approve(env.add(on)["id"])
    r2 = env.book.approve(env.add(off)["id"])
    env.engine.tick()                     # arms interval timers
    env.clock.advance(61)
    env.engine.tick()
    await env.engine.drain()
    assert len(env.hub.writes) == 1
    skipped = [env.engine.stats(r["id"])["skipped"] for r in (r1, r2)]
    assert any(s.startswith("conflict with rule") for s in skipped)


async def test_time_trigger_once_per_day_with_days_and_window(env):
    body = {"name": "morning", "triggers": [{"type": "time", "at": "07:30", "days": [3]}],
            "conditions": [{"type": "time", "after": "07:00", "before": "08:00"},
                           {"type": "state", "device": "d1", "prop": "light.on", "op": "eq",
                            "value": False}],
            "actions": [{"device": "d1", "prop": "light.mode", "value": "Reading"}]}
    env.book.approve(env.add(body)["id"])
    env.now = dt.datetime(2026, 12, 3, 7, 29, 50)     # Thursday = 3
    env.engine.tick()
    env.now = dt.datetime(2026, 12, 3, 7, 30, 20)
    env.engine.tick()
    env.engine.tick()
    await env.engine.drain()
    assert env.hub.writes == [("1001", {(2, 3): 2})]
    env.now = dt.datetime(2026, 12, 4, 7, 30, 5)      # Friday: not in days
    env.engine.tick()
    await env.engine.drain()
    assert len(env.hub.writes) == 1


def test_in_window_wraps_midnight():
    assert in_window(23 * 60, "22:00", "06:00") and in_window(60, "22:00", "06:00")
    assert not in_window(12 * 60, "22:00", "06:00")


async def test_stored_rule_disabled_when_device_no_longer_allowed(env):
    rule = env.book.approve(env.add(HOT)["id"])
    stored = env.book.to_store()
    env2 = Env(env.hub)
    env2.hub = env.hub
    env2.book._catalog = lambda: env.hub.catalog(["1002"])        # fan 1005 not allowed now
    env2.engine._catalog = env2.book._catalog
    env2.book.load(stored)
    r = env2.book.get(rule["id"])
    assert r["status"] == "disabled" and "not allowed" in r["error"]


async def test_disallowed_at_run_time_skips(env):
    rule = env.book.approve(env.add(HOT)["id"])
    env.engine._catalog = lambda: env.hub.catalog(["1002"])
    res = await env.engine.fire(rule["id"])
    assert not res["ran"] and "no longer valid" in res["why"]


async def test_kill_switch_stops_rules(env):
    rule = env.book.approve(env.add(HOT)["id"])
    env.ex.enabled = False
    res = await env.engine.fire(rule["id"])
    assert res["ran"] and res["done"] == [] and env.hub.writes == []


def test_book_crud(env):
    r = env.add(HOT)
    assert env.book.rows()[0]["status"] == "pending"
    env.book.approve(r["id"])
    env.book.disable(r["id"])
    assert env.book.get(r["id"])["status"] == "disabled"
    env.book.delete(r["id"])
    with pytest.raises(KeyError):
        env.book.get(r["id"])


# ------------------------------------------------------------------ steward

class FakeService:
    def __init__(self):
        self.calls = []

    async def command(self, text, **kw):
        self.calls.append(kw)
        return {"answer": "ok", "done": [], "pending_confirm": []}


async def test_steward_off_by_default_and_interval_floor():
    clk = Clock()
    svc = FakeService()
    st = Steward(svc, interval_s=10, clock=clk)
    assert not st.enabled and st.interval_s == MIN_INTERVAL_S
    clk.advance(10_000)
    assert await st.maybe_run() is None
    st.configure(enabled=True, interval_s=60)
    assert st.interval_s == MIN_INTERVAL_S
    assert await st.maybe_run() is not None
    assert svc.calls[0]["source"] == "steward" and svc.calls[0]["max_steps"] == 3
    clk.advance(299)
    assert await st.maybe_run() is None
    clk.advance(1)
    assert await st.maybe_run() is not None


async def test_steward_events_are_debounced():
    clk = Clock()
    svc = FakeService()
    st = Steward(svc, interval_s=3600, debounce_s=60, clock=clk)
    st.configure(enabled=True)
    st.note_event()
    clk.advance(30)
    assert not st.due()
    clk.advance(30)
    assert st.due()
    await st.run_once()
    st.note_event()
    clk.advance(120)                       # debounced, but only 2 min since the last run
    assert not st.due()
    clk.advance(200)
    assert st.due()


async def test_steward_with_real_service_never_runs_risky(hub, fake_ai, session):
    client = ChatClient(session, fake_ai.base_url, model="m", retry_delay=0)
    svc = AiService(client=lambda: client, catalog=hub.catalog,
                    executor=Executor(hub, cooldown_s=0))
    st = Steward(svc, clock=Clock())
    st.configure(enabled=True)
    fake_ai.reply({"actions": [{"device": "d4", "prop": "heater.on", "value": True},
                               {"device": "d1", "prop": "light.on", "value": False},
                               {"device": "d5", "prop": "fan.on", "value": False},
                               {"device": "d1", "prop": "light.brightness", "value": 10},
                               {"device": "d5", "prop": "fan.fan-level", "value": "Level2"}]})
    res = await st.run_once()
    assert all(w[0] != "1004" for w in hub.writes)
    assert len(res["plan"]["steps"]) == 3 and res["pending_confirm"]
    assert "home steward" in fake_ai.requests[0]["messages"][0]["content"]


async def test_steward_never_auto_runs_heater_or_essential_plug(hub, fake_ai, session):
    from unihome.core.spec import parse_spec

    from .conftest import _prop, _svc, spec_doc

    plug_doc = spec_doc("outlet", [_svc(2, "switch", [_prop(1, "on", "bool")])])
    hub.specs["2001"] = parse_spec(plug_doc)
    hub.names["2001"] = "加热器开关"
    hub.values[PropKey("2001", 2, 1)] = True
    hub.specs["2002"] = parse_spec(plug_doc)
    hub.names["2002"] = "冰箱插座"
    hub.values[PropKey("2002", 2, 1)] = True

    client = ChatClient(session, fake_ai.base_url, model="m", retry_delay=0)
    svc = AiService(client=lambda: client, catalog=lambda: hub.catalog(["2001", "2002"]),
                    executor=Executor(hub, cooldown_s=0))
    st = Steward(svc, clock=Clock())
    st.configure(enabled=True)
    fake_ai.reply({"actions": [
        {"device": "d1", "prop": "switch.on", "value": False},
        {"device": "d2", "prop": "switch.on", "value": False},
    ], "reply": "Turned off switches", "reason": "save energy"})

    res = await st.run_once()
    assert hub.writes == []
    assert len(res["pending_confirm"]) == 2
    assert 'Never touch devices with "risk"' in st.status()["prompt"]
