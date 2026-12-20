"""ChatClient against the loopback fake OpenAI server: JSON extraction, retries, errors."""
from __future__ import annotations

import asyncio
import logging

import pytest
from aiohttp import web

from unihome.ai.client import (
    AiAuthError,
    AiConfigError,
    AiError,
    AiHttpError,
    AiRateLimited,
    AiReplyError,
    AiTimeout,
    ChatClient,
    _is_openai_reasoning_or_new_model,
    detect_endpoint,
    extract_json,
    is_loopback_url,
    normalize_base_url,
)
from unihome.ai.presets import PROVIDER_PRESETS

from .conftest import status

KEY = "sk-fake-not-a-real-key-0000"


def test_extract_plain_fenced_and_prose():
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json('```json\n{"a": 2}\n```') == {"a": 2}
    assert extract_json('Sure! Here is the plan:\n```\n{"a": 3}\n```\nDone.') == {"a": 3}
    assert extract_json('I will do it. {"actions": [], "reply": "ok"} Hope that helps') == {
        "actions": [], "reply": "ok"}
    # a broken brace first, then the real object
    assert extract_json('note {not json} then {"b": [1, {"c": 2}]}') == {"b": [1, {"c": 2}]}


@pytest.mark.parametrize("bad", ["", "no json here", "[1, 2, 3]", '{"a": ', None, 5])
def test_extract_rejects(bad):
    with pytest.raises(AiReplyError):
        extract_json(bad)


def test_extract_caps_size_and_tries():
    with pytest.raises(AiReplyError):
        extract_json("{" * 40_000)
    # many opening braces: bounded work, no crash
    with pytest.raises(AiReplyError):
        extract_json("{x " * 5000)


def test_base_url_rules():
    assert normalize_base_url("http://127.0.0.1:8092/v1/") == "http://127.0.0.1:8092/v1"
    for bad in ("", "ftp://x/v1", "http://u:p@127.0.0.1/v1", "http://127.0.0.1/v1?x=1",
                "http://127.0.0.1:99999/v1", None, "http:// 1/v1", "x" * 400):
        with pytest.raises(AiConfigError):
            normalize_base_url(bad)
    assert is_loopback_url("http://127.0.0.1:8092/v1")
    assert is_loopback_url("http://[::1]:1234/v1")
    assert is_loopback_url("http://localhost:1234/v1")
    assert not is_loopback_url("http://192.0.2.5:8092/v1")
    assert not is_loopback_url("http://example.com/v1")


async def test_chat_json_and_key_header(fake_ai, session):
    fake_ai.reply("Here you go:\n```json\n{\"actions\": [], \"reply\": \"hi\"}\n```")
    c = ChatClient(session, fake_ai.base_url, api_key=KEY, model="claude55sonnet")
    assert await c.chat_json([{"role": "user", "content": "hi"}]) == {"actions": [], "reply": "hi"}
    req = fake_ai.requests[0]
    assert req["model"] == "claude55sonnet" and req["stream"] is False
    assert fake_ai.headers[0]["Authorization"] == f"Bearer {KEY}"
    assert KEY not in repr(c)


async def test_no_key_no_auth_header(fake_ai, session):
    c = ChatClient(session, fake_ai.base_url, model="m")
    await c.chat([{"role": "user", "content": "x"}])
    assert "Authorization" not in fake_ai.headers[0]


async def test_models(fake_ai, session):
    c = ChatClient(session, fake_ai.base_url)
    assert await c.models() == ["claude55sonnet", "gpt-fake"]


async def test_no_model_is_config_error(fake_ai, session):
    with pytest.raises(AiConfigError):
        await ChatClient(session, fake_ai.base_url).chat([])


async def test_retry_once_on_5xx_then_ok(fake_ai, session):
    fake_ai.reply(status(502))
    fake_ai.reply({"actions": [], "reply": "after retry"})
    c = ChatClient(session, fake_ai.base_url, model="m", retry_delay=0)
    assert (await c.chat_json([]))["reply"] == "after retry"
    assert len(fake_ai.requests) == 2


async def test_two_5xx_raise_http_error(fake_ai, session):
    fake_ai.reply(status(500))
    fake_ai.reply(status(503))
    c = ChatClient(session, fake_ai.base_url, model="m", retry_delay=0)
    with pytest.raises(AiHttpError) as ei:
        await c.chat([])
    assert ei.value.status == 503 and len(fake_ai.requests) == 2


@pytest.mark.parametrize("code,exc", [(401, AiAuthError), (403, AiAuthError),
                                      (429, AiRateLimited), (400, AiHttpError)])
async def test_4xx_not_retried(fake_ai, session, code, exc):
    fake_ai.reply(status(code))
    c = ChatClient(session, fake_ai.base_url, model="m", retry_delay=0)
    with pytest.raises(exc):
        await c.chat([])
    assert len(fake_ai.requests) == 1


async def test_timeout_retried_once_then_raises(fake_ai, session):
    async def slow(_req):
        await asyncio.sleep(2)
        return {"actions": []}

    fake_ai.reply(slow)
    fake_ai.reply(slow)
    c = ChatClient(session, fake_ai.base_url, model="m", timeout=0.2, retry_delay=0)
    with pytest.raises(AiTimeout):
        await c.chat([])
    assert len(fake_ai.requests) == 2


async def test_huge_reply_refused(fake_ai, session):
    fake_ai.reply('{"reply": "' + "x" * 100_000 + '"}')
    c = ChatClient(session, fake_ai.base_url, model="m")
    with pytest.raises(AiReplyError):
        await c.chat([])


async def test_non_json_body_and_bad_shape(fake_ai, session):
    fake_ai.reply(lambda _r: web.Response(text="<html>proxy error</html>"))
    fake_ai.reply(lambda _r: web.json_response({"choices": []}))
    c = ChatClient(session, fake_ai.base_url, model="m")
    with pytest.raises(AiReplyError):
        await c.chat([])
    with pytest.raises(AiReplyError):
        await c.chat([])


async def test_unreachable_is_ai_error(session):
    c = ChatClient(session, "http://127.0.0.1:9/v1", model="m", retry_delay=0, timeout=2)
    with pytest.raises(AiError):
        await c.chat([])


async def test_logs_never_carry_key_or_prompt(fake_ai, session, caplog):
    caplog.set_level(logging.DEBUG)
    fake_ai.reply(status(500))
    fake_ai.reply(status(500))
    c = ChatClient(session, fake_ai.base_url, api_key=KEY, model="m", retry_delay=0)
    with pytest.raises(AiHttpError):
        await c.chat([{"role": "user", "content": "SECRET-PROMPT-TEXT"}])
    assert KEY not in caplog.text and "SECRET-PROMPT-TEXT" not in caplog.text


async def test_detect_endpoint_loopback_only(fake_ai, session):
    got = await detect_endpoint(session, ["http://192.0.2.1:8092/v1", "http://127.0.0.1:9/v1",
                                          fake_ai.base_url], timeout=2)
    assert got == {"base_url": fake_ai.base_url, "models": ["claude55sonnet", "gpt-fake"]}
    assert await detect_endpoint(session, ["http://example.com/v1"], timeout=1) is None


def test_updated_provider_presets():
    by_id = {p["id"]: p for p in PROVIDER_PRESETS}
    assert by_id["anthropic"]["default_model"] == "claude-sonnet-5-5"
    assert by_id["openai"]["default_model"] == "gpt-6-luna"
    assert by_id["openai"]["default_tts_model"] == "gpt-realtime-2.1-mini"
    assert "alloy" in {v for v, _ in by_id["openai"]["tts_voices"]}
    assert "marin" in {v for v, _ in by_id["openai"]["tts_voices"]}


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("gpt-6-luna", True),
        ("openai/gpt-6-luna", True),
        ("GPT-5-mini", True),
        ("openrouter/openai/o3-mini", True),
        ("o1-preview", True),
        ("o4-mini", True),
        ("gpt-4o-mini", False),
        ("deepseek-chat", False),
        ("claude-sonnet-5-5", False),
        ("", False),
    ],
)
def test_is_openai_reasoning_or_new_model(model, expected):
    assert _is_openai_reasoning_or_new_model(model) is expected


async def test_openai_new_model_params(fake_ai, session):
    c_new = ChatClient(session, fake_ai.base_url, model="gpt-6-luna", max_tokens=256)
    await c_new.chat([{"role": "user", "content": "hi"}])
    req_default = fake_ai.requests[-1]
    assert req_default["max_completion_tokens"] == 256
    assert "max_tokens" not in req_default
    assert "temperature" not in req_default

    await c_new.chat([{"role": "user", "content": "hi"}], temperature=1.0)
    req_temp_one = fake_ai.requests[-1]
    assert req_temp_one["max_completion_tokens"] == 256
    assert req_temp_one["temperature"] == 1.0

    c_prefixed = ChatClient(session, fake_ai.base_url, model="openai/gpt-6-luna", temperature=0.3, max_tokens=128)
    await c_prefixed.chat([{"role": "user", "content": "hi"}])
    req_prefixed = fake_ai.requests[-1]
    assert req_prefixed["max_completion_tokens"] == 128
    assert "max_tokens" not in req_prefixed
    assert "temperature" not in req_prefixed

    c_std = ChatClient(session, fake_ai.base_url, model="gpt-4o", temperature=0.2, max_tokens=128)
    await c_std.chat([{"role": "user", "content": "hi"}])
    req_std = fake_ai.requests[-1]
    assert req_std["max_tokens"] == 128
    assert "max_completion_tokens" not in req_std
    assert req_std["temperature"] == 0.2
