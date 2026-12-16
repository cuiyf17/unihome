"""SmartCore Gemini Home Manager: Rust zero-GIL semantic graph & local fast-intent hub."""
from __future__ import annotations

import asyncio
from collections.abc import Mapping
from contextlib import suppress
import json
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .._util import iter_entity_entries, run_blocking
from ..bridges.hap_storage import extract_ha_assistant_metadata
from ..core.redact import resolve_masked_secret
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

    __slots__ = (
        "_config",
        "_engine",
        "_last_saved_json",
        "_last_sync_report",
        "_loaded",
        "_resolved_exposed",
        "_running",
        "_start_lock",
        "_store",
        "hass",
        "omni",
    )

    def __init__(self, hass: HomeAssistant, omni: Any) -> None:
        self.hass = hass
        self.omni = omni
        self._store: Store[dict[str, Any]] = Store(hass, _STORE_VERSION, _STORE_KEY, private=True)
        self._config: dict[str, Any] = _default_gemini_cfg()
        self._engine: Any = None
        self._last_sync_report: dict[str, Any] = {}
        self._running = False
        self._loaded = False
        self._resolved_exposed: list[str] | None = None
        self._start_lock: asyncio.Lock | None = None
        self._last_saved_json: str | None = None

    async def _async_load_store(self) -> dict[str, Any]:
        if self._loaded:
            return self._config
        loaded = await self._store.async_load()
        if isinstance(loaded, dict):
            self._config = {**_default_gemini_cfg(), **loaded}
            self._last_saved_json = json.dumps(self._config, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        self._loaded = True
        return self._config

    async def _async_save_store(self) -> None:
        serialized = json.dumps(self._config, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        if serialized == self._last_saved_json:
            return
        await self._store.async_save(self._config)
        self._last_saved_json = serialized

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
        if "api_key" in patch and patch.get("api_key") is not None:
            self._config["api_key"] = resolve_masked_secret(
                str(patch.get("api_key") or "").strip(),
                self._config.get("api_key", ""),
            )
        await self._async_save_store()

        self.omni.update_module_options(
            "gemini",
            {
                "enabled": bool(self._config.get("enabled", False)),
                "protocol": str(self._config.get("protocol") or "auto"),
                "base_url": str(self._config.get("base_url") or ""),
                "model": str(self._config.get("model") or "gemini-2.5-flash"),
                "local_fast_intent": bool(self._config.get("local_fast_intent", True)),
            },
        )

        if self._engine is not None:
            self._engine.update_config_json(json.dumps(self._config))
        if self._config.get("enabled"):
            if self._running:
                await self.async_sync_graph()
            else:
                await self.async_start()
        else:
            await self.async_stop()
        return self.status()

    async def async_start(self, *, sync_snapshots: bool = True) -> dict[str, Any]:
        if self._start_lock is None:
            self._start_lock = asyncio.Lock()
        async with self._start_lock:
            await self._async_load_store()
            if self._running:
                return self.status()
            self.omni.ensure_active()
            if sync_snapshots:
                self.omni.sync_all_to_switchboard("ha")
            eng = await run_blocking(self.hass, self._ensure_engine)
            eng.update_config_json(json.dumps(self._config))
            await run_blocking(self.hass, eng.start)
            await self.async_sync_graph(sync_snapshots=False)
            self._running = True
            return self.status()

    def _read_live_er_exposed(self) -> tuple[set[str], set[str], bool]:
        exposed: set[str] = set()
        explicit_disabled: set[str] = set()
        saw_er = False
        try:
            from homeassistant.helpers import entity_registry as er

            ent_reg = er.async_get(self.hass)
            for entry in iter_entity_entries(ent_reg):
                saw_er = True
                eid = str(getattr(entry, "entity_id", "") or "").strip()
                opts = getattr(entry, "options", None)
                if not eid or not isinstance(opts, Mapping):
                    continue
                for asst in ("conversation", "cloud.google_assistant"):
                    acfg = opts.get(asst)
                    if not isinstance(acfg, Mapping) or "should_expose" not in acfg:
                        continue
                    if acfg.get("should_expose") is True:
                        exposed.add(eid)
                    elif acfg.get("should_expose") is False:
                        explicit_disabled.add(eid)
        except Exception:
            pass
        return exposed, explicit_disabled, saw_er

    async def async_sync_graph(self, *, sync_snapshots: bool = True) -> dict[str, Any]:
        await self._async_load_store()
        pinned = self._config.get("exposed_entities")
        if pinned is not None:
            effective_exposed = list(pinned)
        else:
            er_exposed, er_disabled, _ = self._read_live_er_exposed()

            def _extract_disk() -> list[str]:
                meta = extract_ha_assistant_metadata(self.hass)
                ents = meta.get("entities") or {}
                return [
                    eid
                    for eid, info in ents.items()
                    if any(
                        a in (info.get("exposed_assistants") or ())
                        for a in ("conversation", "cloud.google_assistant")
                    )
                ]

            disk_exposed = await run_blocking(self.hass, _extract_disk)
            merged = sorted((er_exposed | set(disk_exposed)) - er_disabled)
            self._resolved_exposed = merged if merged else None
            effective_exposed = self._resolved_exposed

        if sync_snapshots:
            self.omni.sync_all_to_switchboard("ha")
        eng = await run_blocking(self.hass, self._ensure_engine)
        eng.update_config_json(json.dumps(self._config))
        count = await run_blocking(self.hass, eng.sync_graph)
        max_chars = int(self._config.get("max_context_chars") or 24000)
        rep = dict(
            await run_blocking(
                self.hass,
                eng.compile_compact_context,
                max_chars,
                effective_exposed,
            )
        )
        if count > 0 and int(rep.get("entity_count") or 0) == 0 and effective_exposed is not None:
            rep = dict(
                await run_blocking(
                    self.hass,
                    eng.compile_compact_context,
                    max_chars,
                    None,
                )
            )
        self._last_sync_report = {
            "compression_pct": float(rep.get("compression_pct") or 0.0),
            "token_estimate_compact": int(rep.get("token_estimate_compact") or 0),
            "token_estimate_verbose_baseline": int(rep.get("token_estimate_verbose_baseline") or 0),
            "entity_count": int(rep.get("entity_count") or 0),
        }
        return {
            "synced_devices": count,
            "compression_pct": self._last_sync_report["compression_pct"],
            "token_estimate_compact": self._last_sync_report["token_estimate_compact"],
            "token_estimate_verbose_baseline": self._last_sync_report["token_estimate_verbose_baseline"],
        }

    async def async_process_command(
        self,
        text: str,
        *,
        lang: str = "zh",
        skip_llm: bool = False,
    ) -> dict[str, Any]:
        await self._async_load_store()
        eng = await run_blocking(self.hass, self._ensure_engine)
        if not self._running:
            self.omni.ensure_active()
            self.omni.sync_all_to_switchboard("ha")
            await run_blocking(self.hass, eng.sync_graph)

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
        if self._last_sync_report:
            if not metrics.get("last_compression_pct"):
                metrics["last_compression_pct"] = self._last_sync_report.get("compression_pct", 0.0)
            if not metrics.get("graph_devices"):
                metrics["graph_devices"] = self._last_sync_report.get("entity_count", 0)
        exposed = (
            self._config.get("exposed_entities")
            if self._config.get("exposed_entities") is not None
            else self._resolved_exposed
        )
        return {
            "enabled": bool(self._config.get("enabled", False)),
            "running": self._running,
            "protocol": str(self._config.get("protocol") or "auto"),
            "base_url": str(self._config.get("base_url") or ""),
            "model": str(self._config.get("model") or "gemini-2.5-flash"),
            "local_fast_intent": bool(self._config.get("local_fast_intent", True)),
            "key_set": bool(self._config.get("api_key")),
            "exposed_count": len(exposed or ()),
            "metrics": metrics,
        }


__all__ = ["SmartCoreGeminiManager"]
