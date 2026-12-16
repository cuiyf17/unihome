"""Conversation agents: ``UniHome AI`` and native Rust ``SmartCore Gemini Home``."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.components import conversation
from homeassistant.const import MATCH_ALL
from homeassistant.helpers import intent

from .ai.entity_base import (
    _UniHomeAiEntityMixin,
    build_context_note,
    conversation_id_for,
    record_assistant,
)
from .const import DOMAIN

MAX_TEXT = 500


class _BaseUniHomeConversationAgent(_UniHomeAiEntityMixin, conversation.ConversationEntity):
    """Shared ``ConversationEntity`` dispatch & response assembly for UniHome agents."""

    _attr_supported_features = conversation.ConversationEntityFeature.CONTROL

    @property
    def supported_languages(self) -> Any:
        return MATCH_ALL

    async def async_process(self, user_input: conversation.ConversationInput) -> conversation.ConversationResult:
        if getattr(self, "hass", None) is not None:
            return await super().async_process(user_input)
        return await self._async_handle_message(user_input, None)

    def _finish_result(
        self,
        chat_log: Any,
        *,
        lang: str,
        answer: str,
        conversation_id: str | None,
        continue_conversation: bool,
    ) -> conversation.ConversationResult:
        record_assistant(
            chat_log,
            getattr(self, "entity_id", None) or self._attr_unique_id,
            answer,
        )
        response = intent.IntentResponse(language=lang)
        response.async_set_speech(answer)
        return conversation.ConversationResult(
            response=response,
            conversation_id=conversation_id,
            continue_conversation=continue_conversation,
        )


class UniHomeConversationAgent(_BaseUniHomeConversationAgent):
    _attr_name = "UniHome AI"
    _unique_suffix = "_ai_agent"

    async def _async_handle_message(
        self,
        user_input: conversation.ConversationInput,
        chat_log: Any,
    ) -> conversation.ConversationResult:
        lang = str(getattr(user_input, "language", None) or "en")
        text = str(getattr(user_input, "text", "") or "")[:MAX_TEXT]
        conversation_id = getattr(user_input, "conversation_id", None)
        cid_for_log = conversation_id or conversation_id_for(chat_log) or None
        ai = self._ai()
        zh = lang.lower().startswith("zh")
        cont = False
        if ai is None:
            answer = "UniHome 尚未就绪。" if zh else "UniHome is not ready."
        elif not text.strip():
            answer = "请说出要做什么。" if zh else "Please say what to do."
        else:
            try:
                note = build_context_note(getattr(self, "hass", None), user_input)
                out = await ai.command(
                    text,
                    lang=lang,
                    source="conversation",
                    conversation_id=cid_for_log if isinstance(cid_for_log, str) else None,
                    context_note=note,
                )
                answer = out.get("answer") or ""
                if not out.get("error"):
                    cont = bool(out.get("pending_confirm")) or answer.rstrip().endswith(("?", "\uff1f"))
            except Exception as e:     # never let Assist see a traceback
                answer = (f"AI 出错了({type(e).__name__})。" if zh
                          else f"AI failed ({type(e).__name__}).")
        return self._finish_result(
            chat_log,
            lang=lang,
            answer=answer,
            conversation_id=conversation_id,
            continue_conversation=cont,
        )


class SmartCoreGeminiConversationAgent(_BaseUniHomeConversationAgent):
    """High-speed Rust SmartCore Gemini Home Conversation Agent."""

    _attr_has_entity_name = True
    _attr_translation_key = "smartcore_gemini"
    _unique_suffix = "_smartcore_gemini_agent"

    def _gemini(self) -> Any:
        rt = getattr(self._entry, "runtime_data", None)
        if rt is None:
            return None
        sc = getattr(rt, "smartcore", None)
        return getattr(sc, "gemini", None) if sc is not None else None

    async def _async_handle_message(
        self,
        user_input: conversation.ConversationInput,
        chat_log: Any,
    ) -> conversation.ConversationResult:
        lang = str(getattr(user_input, "language", None) or "zh")
        text = str(getattr(user_input, "text", "") or "")[:MAX_TEXT]
        conversation_id = getattr(user_input, "conversation_id", None)
        zh = lang.lower().startswith("zh")
        gem = self._gemini()
        cont = False
        if gem is None:
            answer = "SmartCore Gemini Home 尚未就绪。" if zh else "SmartCore Gemini Home is not ready."
        elif not text.strip():
            answer = "请说出要控制什么设备。" if zh else "Please say which device to control."
        else:
            try:
                res = await gem.async_process_command(text, lang=lang)
                answer = str(res.get("answer") or "")
                cont = bool(res.get("needs_confirm")) or answer.rstrip().endswith(("?", "\uff1f"))
            except Exception as e:
                answer = (
                    f"SmartCore Gemini 执行失败 ({type(e).__name__})。"
                    if zh
                    else f"SmartCore Gemini failed ({type(e).__name__})."
                )
        return self._finish_result(
            chat_log,
            lang=lang,
            answer=answer,
            conversation_id=conversation_id,
            continue_conversation=cont,
        )


def add_missing_conversation_agents(
    hass: Any,
    entry: Any,
    *,
    add_ai: bool = False,
    add_gemini: bool = False,
) -> bool:
    """Add requested conversation agent entities if ``conversation`` platform is already set up."""
    data = getattr(hass, "data", None)
    if not isinstance(data, Mapping):
        return False
    platforms = (data.get(DOMAIN) or {}).get("_conv_platforms")
    if not isinstance(platforms, Mapping):
        return False
    eid = str(getattr(entry, "entry_id", "") or "")
    slot = platforms.get(eid)
    if not isinstance(slot, Mapping):
        return False
    adder = slot.get("adder")
    added = slot.get("added")
    if not callable(adder) or not isinstance(added, set):
        return False
    new_entities: list[Any] = []
    if add_ai and "ai" not in added:
        new_entities.append(UniHomeConversationAgent(entry))
        added.add("ai")
    if add_gemini and "gemini" not in added:
        new_entities.append(SmartCoreGeminiConversationAgent(entry))
        added.add("gemini")
    if new_entities:
        adder(new_entities)
    return True


async def async_setup_entry(hass: Any, entry: Any, async_add_entities: Any) -> None:
    """Register active UniHome / SmartCore Gemini conversation entities."""
    rt = getattr(entry, "runtime_data", None)
    opts = getattr(entry, "options", None) or {}
    ai = getattr(rt, "_ai", None) if rt is not None else None
    ai_on = bool(
        (ai is not None and type(ai) is not object and getattr(ai, "enabled", False))
        or (isinstance(opts.get("ai"), Mapping) and opts["ai"].get("enabled"))
    )
    sc = opts.get("smartcore") if isinstance(opts.get("smartcore"), Mapping) else {}
    sc_gem = sc.get("gemini") if isinstance(sc.get("gemini"), Mapping) else {}
    sc_attached = getattr(rt, "_smartcore", None) if rt is not None else None
    gem_attached = getattr(sc_attached, "_gemini", None) if sc_attached is not None else None
    gem_on = bool(
        sc_gem.get("enabled")
        or (
            gem_attached is not None
            and gem_attached.status().get("enabled")
        )
    )
    entities: list[Any] = []
    added: set[str] = set()
    if ai_on or not gem_on:
        entities.append(UniHomeConversationAgent(entry))
        added.add("ai")
    if gem_on:
        entities.append(SmartCoreGeminiConversationAgent(entry))
        added.add("gemini")
    data = getattr(hass, "data", None)
    eid = str(getattr(entry, "entry_id", "") or "")
    if isinstance(data, dict) and eid:
        data.setdefault(DOMAIN, {}).setdefault("_conv_platforms", {})[eid] = {
            "adder": async_add_entities,
            "added": added,
        }
    async_add_entities(entities)
