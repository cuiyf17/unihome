# ruff: noqa: E402, F401, F811, F821, F822
"""On-demand Unix-socket go2rtc supervisor and HA CameraWebRTCProvider."""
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
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
import contextlib
from dataclasses import dataclass
import inspect
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import shutil
import socket
import sys
import tempfile
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlencode

from homeassistant.components.camera import (
    CameraWebRTCProvider,
    WebRTCAnswer as HAWebRTCAnswer,
    WebRTCCandidate as HAWebRTCCandidate,
    WebRTCError,
    WebRTCSendMessage,
)
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from webrtc_models import RTCIceCandidateInit

from .._util import run_blocking
from ..native import try_native_core as _native_core
from unihome.net.engine import kill_process, read_bounded_response

if TYPE_CHECKING:
    import aiohttp
    from homeassistant.components.camera import Camera
_load_split_part('_go2rtc_part_2', globals())
_load_split_part('_go2rtc_part_3', globals())


_load_split_part('_go2rtc_unihomewebrtcprovider_1_1', globals())
class UniHomeWebRTCProvider(_UniHomeWebRTCProviderSplitMixin1, CameraWebRTCProvider):
    """Home Assistant CameraWebRTCProvider delegating only live sessions to on-demand go2rtc."""
    def __init__(
        self,
        hass: HomeAssistant,
        supervisor: Go2RtcSupervisor,
        *,
        resolve_stream: Callable[..., Awaitable[list[str]]],
        on_close: Callable[[Camera], Awaitable[None]],
        get_image: Callable[[Camera, int | None, int | None], Awaitable[bytes | None]] | None = None,
        get_stream_codecs: Callable[[Camera], tuple[str, ...]] | None = None,
    ) -> None:
        self._hass = hass
        self._supervisor = supervisor
        self._resolve_stream = resolve_stream
        self._resolve_accepts_offer = len(inspect.signature(resolve_stream).parameters) >= 2
        self._on_close = on_close
        self._get_image = get_image
        self._get_stream_codecs = get_stream_codecs
        self._sessions: dict[str, _ActiveSession] = {}
        self._inflight_sessions: set[str] = set()
        self._inflight_candidates: dict[str, list[Any]] = {}
        self._inflight_streams: dict[str, str] = {}
        self._aborted_sessions: set[str] = set()
        self._opened_streams: set[str] = set()
        self._stream_gen: dict[str, int] = {}
        self._stream_cleaned_gen: dict[str, int] = {}
        self._pending_teardowns: dict[str, int] = {}
        self._teardown_tasks: set[asyncio.Task[None]] = set()
