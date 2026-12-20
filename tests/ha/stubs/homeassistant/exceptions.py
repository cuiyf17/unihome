from __future__ import annotations

from typing import Any


class HomeAssistantError(Exception):
    pass


class ConfigEntryNotReady(HomeAssistantError):
    pass


class ServiceValidationError(HomeAssistantError):
    def __init__(
        self,
        *args: Any,
        translation_domain: str | None = None,
        translation_key: str | None = None,
        translation_placeholders: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(*args)
        self.translation_domain = translation_domain
        self.translation_key = translation_key
        self.translation_placeholders = translation_placeholders


class ServiceNotFound(HomeAssistantError):
    def __init__(self, domain: str, service: str) -> None:
        super().__init__(f"Service {domain}.{service} not found")
        self.domain = domain
        self.service = service


class Unauthorized(HomeAssistantError):
    def __init__(
        self,
        context=None,
        user_id: str | None = None,
        entity_id: str | None = None,
        config_entry_id: str | None = None,
        perm_category: str | None = None,
        permission: str | None = None,
    ) -> None:
        super().__init__(self.__class__.__name__)
        self.context = context
        if user_id is None and context is not None:
            user_id = context.user_id
        self.user_id = user_id
        self.entity_id = entity_id
        self.config_entry_id = config_entry_id
        self.perm_category = perm_category
        self.permission = permission
