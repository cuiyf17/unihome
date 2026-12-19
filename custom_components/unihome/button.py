"""Button platform: MIoT actions without input."""
from __future__ import annotations

import logging

from homeassistant.components.button import ButtonEntity

from ._platform_helpers import make_platform_setup
from .entity import UniHomeEntity

_LOG = logging.getLogger(__name__)


class UniHomeButton(UniHomeEntity, ButtonEntity):
    __slots__ = ()

    async def async_press(self) -> None:
        raw = self.desc_opts.get("action_params") if "action_params" in self.desc_opts else self.desc_opts.get("params")
        if isinstance(raw, str) and ("{{" in raw or "{%" in raw) and getattr(self, "hass", None) is not None:
            from homeassistant.exceptions import TemplateError
            from homeassistant.helpers.template import Template

            try:
                raw = Template(raw, self.hass).async_render({"did": self.did, "attrs": {}}, parse_result=True)
            except TemplateError:
                _LOG.debug("button action_params template failed for %s", self.did)
                raw = None
        params = tuple(raw) if isinstance(raw, (list, tuple)) else (() if raw is None else (raw,))
        await self.async_run_action("press", params)


async_setup_entry = make_platform_setup("button", UniHomeButton, esphome=True)
