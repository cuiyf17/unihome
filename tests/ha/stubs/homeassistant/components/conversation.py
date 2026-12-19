"""Stand-in for homeassistant.components.conversation matching HA 2026.12."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components._base import Entity, IntFlag
from homeassistant.core import Context


class ConversationEntityFeature(IntFlag):
    CONTROL = 1


@dataclass(slots=True)
class ConversationInput:
    """User input matching HA 2026.12 signature (required fields have no defaults)."""

    text: str
    context: Context
    conversation_id: str | None
    device_id: str | None
    satellite_id: str | None
    language: str
    agent_id: str
    extra_system_prompt: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "context": self.context.as_dict() if hasattr(self.context, "as_dict") else {},
            "conversation_id": self.conversation_id,
            "device_id": self.device_id,
            "satellite_id": self.satellite_id,
            "language": self.language,
            "agent_id": self.agent_id,
            "extra_system_prompt": self.extra_system_prompt,
        }


@dataclass
class ConversationResult:
    response: Any
    conversation_id: str | None = None
    continue_conversation: bool = False


@dataclass
class ChatLog:
    """Minimal HA ChatLog stand-in."""

    hass: Any = None
    conversation_id: str | None = None


class ConversationEntity(Entity):
    @property
    def supported_languages(self) -> Any:
        raise NotImplementedError

    async def _async_handle_message(
        self, user_input: ConversationInput, chat_log: Any
    ) -> ConversationResult:
        raise NotImplementedError

    async def async_process(self, user_input: ConversationInput) -> ConversationResult:
        return await self._async_handle_message(
            user_input, ChatLog(conversation_id=user_input.conversation_id)
        )
