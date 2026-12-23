# ruff: noqa: E402, F401, F811, F821, F822
"""HA glue for UniHome AI control (core in ``unihome/ai``).

``AiManager`` lives on the runtime (``rt.ai``) and wires:

* the OpenAI-compatible client (HA's shared aiohttp session) to the endpoint in the settings,
  or to one found by browsing loopback only (127.0.0.1:8092, :11434, :1234 ``/v1/models``);
* the catalog of devices the user allowed for AI (``options["ai"]["allowed"]``, default none);
* the executor (through the core hub), the rule engine (bus prop events + a 30 s tick only
  while something needs it) and the optional steward;
* rules stored in ``options["ai_rules"]`` (a live key: no stack rebuild).

AI is off by default. With AI off, or with the "allow AI actions" switch off, nothing runs.
Prompts and replies are never stored or logged; the audit keeps actions and short reasons.
"""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


import asyncio
import dataclasses
import logging
import time
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant

from unihome.core import bus as topics
from unihome.core.types import PropKey, PropValue

from .._util import now_local, update_entry_options
from ..const import (
    AI_DIRECT_LABEL,
    DEFAULT_AI_CATALOG_BUDGETS,
    DEFAULT_FEATURES,
    DEFAULT_OPTIONS,
    DOMAIN,
    fast_copy,
)

if TYPE_CHECKING:
    from unihome.ai.catalog import Catalog
    from unihome.ai.client import AiError, ChatClient
    from unihome.ai.executor import Executor
    from unihome.ai.rules import RuleBook, RuleEngine, RuleError
    from unihome.ai.service import AiService
    from unihome.ai.speech import (
        SttClient,
        SttConfig,
        TaskConfig,
        TtsClient,
        TtsConfig,
    )
    from unihome.ai.steward import Steward

    from .pipeline import AiPipeline
    from .voice import AiVoice


def __getattr__(name: str) -> Any:
    if name == "AiError":
        from unihome.ai.client import AiError

        globals()["AiError"] = AiError
        return AiError
    if name == "RuleError":
        from unihome.ai.rules import RuleError

        globals()["RuleError"] = RuleError
        return RuleError
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

_LOG = logging.getLogger(__name__)

TICK_S = 30.0
CATALOG_TTL_S = 1.0
INJECT_DETECT = "ai_detect_candidates"     # hass.data[DOMAIN] key: loopback URLs for tests
INJECT_SESSION = "ai_session"              # hass.data[DOMAIN] key: aiohttp session for tests

PRIVACY = {
    "zh": "AI 请求会把允许 AI 控制的设备名称和状态发送到所配置的 AI 服务。",
    "en": "AI requests send the names and states of the devices you allowed for AI to the "
          "configured AI service.",
}


def ai_options(options: Mapping[str, Any] | None) -> dict[str, Any]:
    """Return merged AI configuration from entry options."""
    opts = options or {}
    if "ai" in opts:
        raw = opts["ai"]
        if not isinstance(raw, Mapping):
            return {}
        copied = fast_copy(raw if isinstance(raw, dict) else dict(raw))
        return {**fast_copy(DEFAULT_OPTIONS["ai"]), **copied}
    return fast_copy(DEFAULT_OPTIONS["ai"])


def _ai_cfg_from_rt(rt: Any) -> dict[str, Any]:
    opt_fn = getattr(rt, "option", None)
    if callable(opt_fn):
        ai_val = opt_fn("ai")
        if isinstance(ai_val, Mapping):
            return ai_options({"ai": ai_val})
    entry_opts = getattr(getattr(rt, "entry", None), "options", None)
    return ai_options(entry_opts if isinstance(entry_opts, Mapping) else None)


_load_split_part('_control_aimanager_1_1', globals())
_load_split_part('_control_aimanager_2_2', globals())
class AiManager(_AiManagerSplitMixin1, _AiManagerSplitMixin2):
    __slots__ = (
        "__dict__",
        "_allowed",
        "_allowed_set",
        "_book",
        "_cat",
        "_cat_at",
        "_cat_dirty",
        "_client",
        "_client_key",
        "_detect_lock",
        "_engine",
        "_executor",
        "_pipeline",
        "_risk_cache",
        "_service",
        "_spec_unsub",
        "_steward",
        "_stopped",
        "_stt_cfg",
        "_task_cfg",
        "_tasks",
        "_tick_handle",
        "_tts_cfg",
        "_unsub",
        "_voice",
        "agent_loaded",
        "cfg",
        "detected",
        "hass",
        "hub",
        "rt",
        "stt_loaded",
        "task_loaded",
        "tts_loaded",
    )
    def __init__(self, hass: HomeAssistant, rt: Any) -> None:
        self.hass = hass
        self.rt = rt
        self.hub = rt.hub
        self.cfg: dict[str, Any] = _ai_cfg_from_rt(rt)
        self._allowed: tuple[str, ...] = ()
        self._allowed_set: frozenset[str] = frozenset()
        self._sync_allowed()
        self.detected: dict[str, Any] | None = None
        self._detect_lock: asyncio.Lock | None = None
        self._client: ChatClient | None = None
        self._client_key: tuple | None = None
        self._cat: Catalog | None = None
        self._cat_at = 0.0
        self._cat_dirty = True
        self._risk_cache: dict[str, tuple[Any, str, str | None]] = {}
        self._executor: Executor | None = None
        self._service: AiService | None = None
        self._engine: RuleEngine | None = None
        self._book: RuleBook | None = None
        self._steward: Steward | None = None
        self._voice: AiVoice | None = None
        self._pipeline: AiPipeline | None = None
        self._unsub: Any = None
        self._spec_unsub: Any = None
        self._tick_handle: asyncio.TimerHandle | None = None
        self._tasks: set[asyncio.Task] = set()
        self._stopped = False
        self.agent_loaded = False          # conversation platform forwarded (only once AI is on)
        self.stt_loaded = False
        self.tts_loaded = False
        self.task_loaded = False
        self._stt_cfg: SttConfig | None = None
        self._tts_cfg: TtsConfig | None = None
        self._task_cfg: TaskConfig | None = None


def attach(hass: HomeAssistant, rt: Any) -> AiManager:
    mgr = AiManager(hass, rt)
    rt.ai = mgr
    mgr.start()
    return mgr


__all__ = ["PRIVACY", "AiError", "AiManager", "RuleError", "ai_options", "attach"]
