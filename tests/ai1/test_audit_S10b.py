"""Audit regression tests for S10b AI fixes (R1[114], R1[185], R1[199])."""
from __future__ import annotations

import base64
import json

import aiohttp
import pytest
from aiohttp import web

from unihome.ai.client import AiReplyError, ChatClient
from unihome.ai.executor import Executor
from unihome.ai.rules import RuleBook, RuleEngine, new_rule, validate_rule
from unihome.ai.speech import SttClient
from unihome.core.types import PropKey

from .conftest import Clock


# ---------------------------------------------------------------------------
# R1[114]: RuleEngine.fire does not pollute _wrote when execution is skipped/fails
# ---------------------------------------------------------------------------


async def test_rule_engine_fire_does_not_pollute_wrote_when_disabled(hub) -> None:
    clock = Clock()
    ex = Executor(hub, clock=clock, cooldown_s=0, rate_per_min=1000)
    ex.enabled = False
    engine = RuleEngine(
        ex,
        hub.catalog,
        read=lambda d, s, p: (pv.value if (pv := hub.cached(PropKey(d, s, p))) else None),
        clock=clock,
    )
    book = RuleBook(engine, hub.catalog)
    rule = validate_rule(
        {
            "name": "Turn fan on",
            "triggers": [{"type": "state", "device": "d2", "prop": "temperature-humidity-sensor.temperature", "op": "gt", "value": 28}],
            "actions": [{"device": "d5", "prop": "fan.on", "value": True}],
            "cooldown_s": 60,
            "max_per_hour": 10,
        },
        hub.catalog(),
    )
    r = book.approve(book.add(new_rule(rule, "turn fan on"))["id"])
    res = await engine.fire(r["id"], why="test")
    assert res["ran"] is True
    assert res["done"] == []
    assert res["skipped"]
    assert engine._wrote == {}

    # When enabled and write succeeds, _wrote IS recorded.
    clock.advance(100)
    ex.enabled = True
    res2 = await engine.fire(r["id"], why="test2")
    assert len(res2["done"]) == 1
    assert any(v[1] == r["id"] for v in engine._wrote.values())


# ---------------------------------------------------------------------------
# R1[185]: ChatClient.generate_image SSRF guard on returned URL
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8123/api/states",
        "http://localhost:8123/api/",
        "http://10.0.0.1/secret.png",
        "http://[::1]:8123/secret.png",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://internal-service/img.png",
    ],
)
async def test_generate_image_blocks_ssrf_urls(bad_url: str) -> None:
    get_calls: list[str] = []

    class _FakeResp:
        def __init__(self, status: int, body: bytes, ctype: str = "application/json") -> None:
            self.status = status
            self._body = body
            self.headers = {"Content-Type": ctype}

        @property
        def content(self):
            body = self._body

            class _Reader:
                async def iter_chunked(self, _n: int):
                    yield body

            return _Reader()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

    class _FakeSession:
        def request(self, method: str, url: str, **_kw):
            if method == "GET":
                get_calls.append(url)
                return _FakeResp(200, b"PNG", "image/png")
            return _FakeResp(200, json.dumps({"data": [{"url": bad_url}]}).encode())

    client = ChatClient(_FakeSession(), "https://api.example.com/v1", api_key="k", model="dall-e-3")
    with pytest.raises(AiReplyError, match="non-public|invalid"):
        await client.generate_image("draw cat")
    assert get_calls == []


async def test_generate_image_allows_same_local_host_and_port() -> None:
    png_bytes = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
    )

    async def handle(req: web.Request) -> web.Response:
        if req.path == "/v1/images/generations":
            base = f"http://127.0.0.1:{req.url.port}"
            return web.json_response({"data": [{"url": f"{base}/img.png"}]})
        if req.path == "/img.png":
            return web.Response(body=png_bytes, content_type="image/png")
        return web.Response(status=404)

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", handle)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        async with aiohttp.ClientSession() as session:
            client = ChatClient(session, f"http://127.0.0.1:{port}/v1", model="dall-e-3")
            raw, mime, _ = await client.generate_image("draw dot")
            assert raw == png_bytes
            assert mime == "image/png"
    finally:
        await runner.cleanup()


# ---------------------------------------------------------------------------
# R1[199]: SttClient.transcribe handles {"text": null}
# ---------------------------------------------------------------------------


async def test_stt_transcribe_null_text_returns_empty_and_non_string_raises() -> None:
    payload = b'{"text": null}'

    class _FakeResp:
        status = 200
        headers = {"Content-Type": "application/json"}

        @property
        def content(self):
            data = payload

            class _Reader:
                async def iter_chunked(self, _n: int):
                    yield data

            return _Reader()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

    class _FakeSession:
        def request(self, *_args, **_kw):
            return _FakeResp()

    stt = SttClient(_FakeSession(), "http://127.0.0.1:9999/v1")
    assert await stt.transcribe(b"\x00" * 100) == ""

    payload = b'{"text": 123}'
    with pytest.raises(AiReplyError, match="string"):
        await stt.transcribe(b"\x00" * 100)
