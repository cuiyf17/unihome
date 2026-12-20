"""Notify platform: MIoT actions whose inputs are text (speaker play-text, execute-text)."""
from __future__ import annotations

from homeassistant.components.notify import NotifyEntity, NotifyEntityFeature

from ._platform_helpers import make_platform_setup
from .bridges.xiaoai import async_try_mina_tts, prefers_mina_tts
from .entity import UniHomeEntity

MAX_MESSAGE = 1000


class UniHomeNotify(UniHomeEntity, NotifyEntity):
    __slots__ = ()

    def __init__(self, rt, info, desc, use_device_name=False) -> None:
        super().__init__(rt, info, desc, use_device_name)
        inputs = list(self.desc_opts.get("inputs") or [None])
        if len(inputs) > 1:
            self._attr_supported_features = NotifyEntityFeature.TITLE

    def _is_speaker_play_text(self) -> bool:
        ref = (getattr(self.desc, "actions", None) or {}).get("notify")
        if ref is None:
            return False
        hub = getattr(self.rt, "hub", None)
        spec = hub.spec_for(self.did) if hub is not None and callable(getattr(hub, "spec_for", None)) else None
        if spec is None or not callable(getattr(spec, "service", None)):
            return False
        svc = spec.service(ref.siid)
        if svc is None or getattr(svc, "name", "") != "intelligent-speaker":
            return False
        act = (getattr(svc, "actions", None) or {}).get(ref.aiid)
        return getattr(act, "name", "") == "play-text"

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        inputs = list(self.desc_opts.get("inputs") or [None])
        text = str(message)[:MAX_MESSAGE]
        params = [text]
        if len(inputs) > 1:
            params.append(str(title or "")[:MAX_MESSAGE])
        params += [""] * (len(inputs) - len(params))
        clean = text.strip()
        if clean and self._is_speaker_play_text():
            hass = getattr(self, "hass", None) or getattr(self.rt, "hass", None)
            hub = getattr(self.rt, "hub", None)
            info = hub.device(self.did) if hub is not None and callable(getattr(hub, "device", None)) else None
            model = str(getattr(info, "model", "") or "")
            if prefers_mina_tts(model):
                if await async_try_mina_tts(hass, self.rt, self.did, clean) is not None:
                    return
                await self.async_run_action("notify", params)
                return
            try:
                await self.async_run_action("notify", params)
                return
            except Exception:
                if await async_try_mina_tts(hass, self.rt, self.did, clean) is not None:
                    return
                raise
        await self.async_run_action("notify", params)


async_setup_entry = make_platform_setup("notify", UniHomeNotify)
