"""Shared fakes for the AI lane: MIoT spec builders, a fake hub and a loopback OpenAI server.

Nothing here talks to a real AI service: the fake server binds to 127.0.0.1 on a free port.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any

import pytest
from aiohttp import web

from unihome.ai.catalog import build_catalog, device_from_spec
from unihome.core.spec import parse_spec
from unihome.core.types import PropKey, PropValue

NS = "urn:miot-spec-v2"


def _prop(iid: int, name: str, fmt: str, access=("read", "write", "notify"), **kw) -> dict:
    d = {"iid": iid, "type": f"{NS}:property:{name}:0000{iid:04X}:fake:1", "description": name,
         "format": fmt, "access": list(access)}
    if "range" in kw:
        d["value-range"] = list(kw["range"])
    if "values" in kw:
        d["value-list"] = [{"value": v, "description": t} for v, t in kw["values"]]
    if "unit" in kw:
        d["unit"] = kw["unit"]
    return d


def _svc(iid: int, name: str, props=(), actions=()) -> dict:
    return {"iid": iid, "type": f"{NS}:service:{name}:0000{iid:04X}:fake:1", "description": name,
            "properties": list(props), "actions": list(actions), "events": []}


def _action(iid: int, name: str, ins=()) -> dict:
    return {"iid": iid, "type": f"{NS}:action:{name}:0000{iid:04X}:fake:1", "description": name,
            "in": list(ins), "out": []}


def spec_doc(kind: str, services: list[dict]) -> dict:
    return {"type": f"{NS}:device:{kind}:0000A001:fake-{kind}:1", "description": kind,
            "services": [_svc(1, "device-information", [_prop(1, "model", "string", ("read",))]),
                         *services]}


LIGHT = spec_doc("light", [_svc(2, "light", [
    _prop(1, "on", "bool"),
    _prop(2, "brightness", "uint8", range=(1, 100, 1), unit="percentage"),
    _prop(3, "mode", "uint8", values=[(0, "Day"), (1, "Night"), (2, "Reading")]),
    _prop(4, "name-tag", "string"),
], [_action(1, "toggle"), _action(2, "factory-reset")])])

SENSOR = spec_doc("temperature-humidity-sensor", [_svc(2, "temperature-humidity-sensor", [
    _prop(1, "temperature", "float", ("read", "notify"), range=(-30, 100, 0.1), unit="celsius"),
])])

LOCK = spec_doc("lock", [_svc(2, "lock", [
    _prop(1, "lock-state", "uint8", values=[(0, "Locked"), (1, "Unlocked")]),
    _prop(2, "auto-lock", "bool"),
], [_action(1, "lock"), _action(2, "unlock"), _action(3, "open")])])

HEATER = spec_doc("heater", [_svc(2, "heater", [
    _prop(1, "on", "bool"),
    _prop(2, "target-temperature", "float", range=(16, 28, 0.5), unit="celsius"),
])])

FAN = spec_doc("fan", [_svc(2, "fan", [
    _prop(1, "on", "bool"),
    _prop(2, "fan-level", "uint8", values=[(1, "Level1"), (2, "Level2"), (3, "Level3")]),
])])

SPECS = {"light": LIGHT, "sensor": SENSOR, "lock": LOCK, "heater": HEATER, "fan": FAN}


class FakeHub:
    """Duck-typed hub: cached(), set_props(), action(), spec_for(), state(), device()."""

    def __init__(self) -> None:
        self.specs: dict[str, Any] = {}
        self.names: dict[str, str] = {}
        self.values: dict[PropKey, Any] = {}
        self.writes: list[tuple[str, dict]] = []
        self.actions: list[tuple[str, int, int, tuple]] = []
        self.refuse: set[str] = set()
        self.fail: set[str] = set()

    def add(self, did: str, kind: str, name: str, **state: Any) -> None:
        self.specs[did] = parse_spec(SPECS[kind])
        self.names[did] = name
        for (siid, piid), v in state.get("values", {}).items():
            self.values[PropKey(did, siid, piid)] = v

    def cached(self, key: PropKey) -> PropValue | None:
        if key in self.values:
            return PropValue(key, self.values[key])
        return None

    def state(self, did: str) -> dict:
        return {(k.siid, k.piid): v for k, v in self.values.items() if k.did == did}

    def spec_for(self, did: str) -> Any:
        return self.specs.get(did)

    async def set_props(self, did: str, values: dict) -> list[PropValue]:
        if did in self.fail:
            raise RuntimeError("transport down")
        self.writes.append((did, dict(values)))
        out = []
        for (siid, piid), v in values.items():
            k = PropKey(did, siid, piid)
            if did in self.refuse:
                out.append(PropValue(k, None, code=-4003))
            else:
                self.values[k] = v
                out.append(PropValue(k, v))
        return out

    async def action(self, did: str, siid: int, aiid: int, params=()) -> dict:
        self.actions.append((did, siid, aiid, tuple(params)))
        return {"code": 0}

    def ai_devices(self, dids=None):
        return [device_from_spec(d, self.names[d], self.specs[d], room="Study",
                                 state=self.state(d)) for d in (dids or self.specs)]

    def catalog(self, dids=None):
        return build_catalog(self.ai_devices(dids))


@pytest.fixture
def hub() -> FakeHub:
    h = FakeHub()
    h.add("1001", "light", "Desk Lamp", values={(2, 1): False, (2, 2): 40, (2, 3): 0})
    h.add("1002", "sensor", "Study Thermo", values={(2, 1): 23.5})
    h.add("1003", "lock", "Front Door", values={(2, 1): 0})
    h.add("1004", "heater", "Space Heater", values={(2, 1): False})
    h.add("1005", "fan", "Ceiling Fan", values={(2, 1): False, (2, 2): 1})
    return h


class FakeOpenAI:
    """Loopback OpenAI-compatible server. ``replies`` is a queue of handlers or texts."""

    def __init__(self) -> None:
        self.replies: list[Any] = []
        self.requests: list[dict] = []
        self.headers: list[dict] = []
        self.models = ["claude55sonnet", "gpt-fake"]
        self.base_url = ""
        self._runner: web.AppRunner | None = None

    def reply(self, content: Any) -> None:
        """Queue a chat reply: a dict (sent as JSON text), a str, or a callable(request)."""
        self.replies.append(content)

    async def _chat(self, request: web.Request) -> web.StreamResponse:
        body = await request.json()
        self.requests.append(body)
        self.headers.append(dict(request.headers))
        item = self.replies.pop(0) if self.replies else {"actions": [], "reply": "ok"}
        if callable(item):
            res = item(request)
            if asyncio.iscoroutine(res):
                res = await res
            if isinstance(res, web.StreamResponse):
                return res
            item = res
        text = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
        return web.json_response({"id": "x", "object": "chat.completion", "choices": [
            {"index": 0, "message": {"role": "assistant", "content": text},
             "finish_reason": "stop"}]})

    async def _models(self, request: web.Request) -> web.Response:
        self.headers.append(dict(request.headers))
        return web.json_response({"object": "list",
                                  "data": [{"id": m, "object": "model"} for m in self.models]})

    async def start(self) -> FakeOpenAI:
        app = web.Application()
        app.router.add_post("/v1/chat/completions", self._chat)
        app.router.add_get("/v1/models", self._models)
        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        self.base_url = f"http://127.0.0.1:{port}/v1"
        return self

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()


@pytest.fixture
async def fake_ai():
    srv = await FakeOpenAI().start()
    try:
        yield srv
    finally:
        await srv.stop()


@pytest.fixture
async def session():
    import aiohttp

    s = aiohttp.ClientSession()
    try:
        yield s
    finally:
        await s.close()


def status(code: int) -> Callable[[Any], web.Response]:
    return lambda _req: web.Response(status=code, text="err")


class Clock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, s: float) -> None:
        self.t += s
