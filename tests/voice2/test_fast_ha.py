"""Fast path through the real HA glue: the conversation agent, the service and the panel."""
from __future__ import annotations

from homeassistant.components.conversation import ConversationInput
from homeassistant.core import Context

from tests.voice2.conftest import (  # noqa: F401  (fixtures)
    ai_on,
    fake_ai,
    harness,
    hass,
    media,
    session,
    setup_home,
    spec_loader,
    ws,
)
from unihome.core.types import PropKey


def _agent(harness, entry):
    return next(e for e in harness.hass.config_entries.entities[entry.entry_id]
                if type(e).__name__ == "UniHomeConversationAgent")


async def _say(harness, entry, text, lang):
    res = await _agent(harness, entry).async_process(
        ConversationInput(
            text=text,
            context=Context(),
            conversation_id="c1",
            device_id=None,
            satellite_id=None,
            language=lang,
            agent_id="conversation.unihome_ai",
        )
    )
    return res.response.speech["plain"]["speech"]


def _no_endpoint(**kw):
    """AI on and allowed, but no model endpoint at all (nothing to call)."""
    return {"enabled": True, "allowed": ["1001", "1002"], **kw}


async def test_assist_simple_commands_need_no_model(harness, session, fake_ai):
    entry, rt = await setup_home(harness, session, fake_ai, ai=ai_on(fake_ai))
    detects: list[bool] = []

    async def spy(**kw):
        detects.append(True)

    rt.ai.async_detect = spy
    assert await _say(harness, entry, "turn on the desk lamp", "en") == "Okay, Desk Lamp is on."
    assert rt.hub.cached(PropKey("1001", 2, 1)).value is True
    assert await _say(harness, entry, "把 Desk Lamp 亮度调到 60", "zh-Hans") == "好的，Desk Lamp亮度已调到 60。"
    assert rt.hub.cached(PropKey("1001", 2, 2)).value == 60
    assert fake_ai.requests == [] and detects == []
    # anything else still goes to the model
    fake_ai.reply({"actions": [], "reply": "It is cosy."})
    assert await _say(harness, entry, "is the desk lamp cosy", "en") == "It is cosy."
    assert len(fake_ai.requests) == 1


async def test_fast_path_works_with_no_model_endpoint(harness, session, fake_ai):
    entry, rt = await setup_home(harness, session, None, ai=_no_endpoint())
    assert rt.ai.endpoint() == ("", "")
    out = await rt.ai.command("Kettle Plug on", lang="en", source="conversation")
    assert out["fast"] and out["done"] and out["error"] is None
    out = await rt.ai.command("tell me a story", lang="en", source="conversation")
    assert out["error"] == "ai_disabled" and out["fast"] is False


async def test_ai_off_by_default_the_fast_path_does_nothing(harness, session, fake_ai):
    entry, rt = await setup_home(harness, session, fake_ai,
                                 ai={"enabled": False, "allowed": ["1001"]})
    out = await rt.ai.command("turn on the desk lamp", lang="en", source="conversation")
    assert out["answer"] == "AI control is off." and out["done"] == []
    assert rt.hub.cached(PropKey("1001", 2, 1)).value is False
    assert fake_ai.requests == []


async def test_panel_preview_and_run_of_a_simple_command(harness, session, fake_ai, ws):
    entry, rt = await setup_home(harness, session, fake_ai, ai=ai_on(fake_ai))
    _c, _i, plan = await ws("unihome/ai_plan", text="set Desk Lamp brightness to 25%")
    assert plan["fast"] is True and plan["plan_id"] and fake_ai.requests == []
    _c, _i, res = await ws("unihome/ai_run", plan_id=plan["plan_id"], confirm=True)
    assert res["done"][0]["target"] == "light.brightness"
    assert rt.hub.cached(PropKey("1001", 2, 2)).value == 25


async def test_service_and_voice_speak_the_plain_answer(harness, session, fake_ai, media):
    media.states.set("media_player.ke_ting", "idle")
    media.states.set("tts.edge_tts", "unknown")
    entry, rt = await setup_home(harness, session, fake_ai, ai=ai_on(
        fake_ai, voice={"enabled": True, "targets": [
            {"kind": "media_player", "id": "media_player.ke_ting"}]}))
    out = await rt.ai.command("turn on desk lamp", lang="en", source="service")
    while rt.ai._tasks:
        import asyncio

        await asyncio.gather(*list(rt.ai._tasks))
    assert media.of("tts.speak")[0]["message"] == out["answer"] == "Okay, Desk Lamp is on."
    assert fake_ai.requests == []


async def test_not_allowed_device_is_not_reachable_even_by_name(harness, session, fake_ai):
    entry, rt = await setup_home(harness, session, fake_ai, ai=ai_on(fake_ai, allowed=["1002"]))
    fake_ai.reply({"actions": [], "reply": "no"})
    out = await rt.ai.command("turn on the desk lamp", lang="en", source="conversation")
    assert out["fast"] is False and len(fake_ai.requests) == 1
    assert rt.hub.cached(PropKey("1001", 2, 1)).value is False
