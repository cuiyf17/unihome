"""SmartCore Gemini Home Manager: Rust zero-GIL semantic graph & local fast-intent hub."""
from __future__ import annotations

from collections.abc import Mapping
from contextlib import suppress
import json
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .._util import run_blocking, update_entry_options
from ..bridges.hap_storage import extract_ha_assistant_metadata
from ..native import get_native_core

_LOG = logging.getLogger(__name__)
_STORE_VERSION = 1
_STORE_KEY = "unihome.smartcore_gemini"


def _default_gemini_cfg() -> dict[str, Any]:
    return {
        "enabled": False,
        "protocol": "auto",
        "api_key": "",
        "base_url": "https://generativelanguage.googleapis.com",
        "model": "gemini-2.5-flash",
        "local_fast_intent": True,
        "exposed_entities": None,
        "timeout_ms": 15000,
        "stream": False,
        "max_context_chars": 24000,
    }


class SmartCoreGeminiManager:
    """High-speed Rust Gemini Home semantic controller & HA Assist backend."""

    __slots__ = ("_config", "_engine", "_running", "_store", "hass", "omni")

    def __init__(self, hass: HomeAssistant, omni: Any) -> None:
        self.hass = hass
        self.omni = omni
        self._store: Store[dict[str, Any]] = Store(hass, _STORE_VERSION, _STORE_KEY, private=True)
        self._config: dict[str, Any] = _default_gemini_cfg()
        self._engine: Any = None
        self._running = False

    async def _async_load_store(self) -> dict[str, Any]:
        loaded = await self._store.async_load()
        if isinstance(loaded, dict):
            self._config = {**_default_gemini_cfg(), **loaded}
        return self._config

    def _ensure_engine(self) -> Any:
        if self._engine is None:
            nat = self.omni._native or get_native_core()
            self._engine = nat.GeminiEngine(json.dumps(self._config), self.omni.switchboard)
        return self._engine

    async def async_save_config(self, patch: Mapping[str, Any]) -> dict[str, Any]:
        await self._async_load_store()
        for k in (
            "enabled",
            "protocol",
            "base_url",
            "model",
            "local_fast_intent",
            "timeout_ms",
            "stream",
            "max_context_chars",
            "exposed_entities",
        ):
            if k in patch:
                self._config[k] = patch[k]
        if "api_key" in patch:
            raw_key = str(patch.get("api_key") or "").strip()
            if raw_key and raw_key != "***":
                self._config["api_key"] = raw_key
            elif patch.get("api_key") == "":
                self._config["api_key"] = ""
        await self._store.async_save(self._config)

        sc = dict(self.omni.smartcore_options())
        sc["gemini"] = {
            "enabled": bool(self._config.get("enabled", False)),
            "protocol": str(self._config.get("protocol") or "auto"),
            "base_url": str(self._config.get("base_url") or ""),
            "model": str(self._config.get("model") or "gemini-2.5-flash"),
            "local_fast_intent": bool(self._config.get("local_fast_intent", True)),
        }
        with suppress(Exception):
            update_entry_options(self.hass, self.omni.rt.entry, smartcore=sc)

        if self._engine is not None:
            self._engine.update_config_json(json.dumps(self._config))
        if self._config.get("enabled"):
            await self.async_start()
        else:
            await self.async_stop()
        return self.status()

    async def async_start(self) -> dict[str, Any]:
        await self._async_load_store()
        self.omni._ensure_listeners()
        self.omni.sync_all_to_switchboard("ha")
        eng = self._ensure_engine()
        eng.update_config_json(json.dumps(self._config))
        await run_blocking(self.hass, eng.start)
        await self.async_sync_graph()
        self._running = True
        return self.status()

    async def async_sync_graph(self) -> dict[str, Any]:
        def _extract() -> list[str] | None:
            meta = extract_ha_assistant_metadata(self.hass)
            ents = meta.get("entities") or {}
            exposed = [
                eid
                for eid, info in ents.items()
                if any(
                    a in (info.get("exposed_assistants") or ())
                    for a in ("conversation", "cloud.google_assistant")
                )
            ]
            return exposed if exposed else None

        exposed = await run_blocking(self.hass, _extract)
        if self._config.get("exposed_entities") is None and exposed is not None:
            self._config["exposed_entities"] = exposed
        self.omni.sync_all_to_switchboard("ha")
        eng = self._ensure_engine()
        eng.update_config_json(json.dumps(self._config))
        count = eng.sync_graph()
        rep = dict(eng.compile_compact_context(int(self._config.get("max_context_chars") or 24000), self._config.get("exposed_entities")))
        return {
            "synced_devices": count,
            "compression_pct": rep.get("compression_pct", 0.0),
            "token_estimate_compact": rep.get("token_estimate_compact", 0),
            "token_estimate_verbose_baseline": rep.get("token_estimate_verbose_baseline", 0),
        }

    async def async_process_command(
        self,
        text: str,
        *,
        lang: str = "zh",
        skip_llm: bool = False,
    ) -> dict[str, Any]:
        eng = self._ensure_engine()
        if not self._running:
            self.omni._ensure_listeners()
            self.omni.sync_all_to_switchboard("ha")
            eng.sync_graph()

        def _exec() -> dict[str, Any]:
            raw = eng.process_command_json(text, lang, bool(skip_llm))
            return dict(json.loads(raw))

        return await run_blocking(self.hass, _exec)

    async def async_stop(self) -> None:
        if self._engine is not None:
            with suppress(Exception):
                await run_blocking(self.hass, self._engine.stop)
        self._running = False

    def status(self) -> dict[str, Any]:
        metrics = dict(self._engine.metrics()) if self._engine is not None else {}
        return {
            "enabled": bool(self._config.get("enabled", False)),
            "running": self._running,
            "protocol": str(self._config.get("protocol") or "auto"),
            "base_url": str(self._config.get("base_url") or ""),
            "model": str(self._config.get("model") or "gemini-2.5-flash"),
            "local_fast_intent": bool(self._config.get("local_fast_intent", True)),
            "key_set": bool(self._config.get("api_key")),
            "exposed_count": len(self._config.get("exposed_entities") or ()),
            "metrics": metrics,
        }


__all__ = ["SmartCoreGeminiManager"]
