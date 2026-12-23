# ruff: noqa: E402, F401, F811, F821, F822
"""ZhongHong VRF gateway sessions over UDP (port 43708) or persistent TCP (port 9999).

ZhongHong gateways expose two local binary channels sharing the exact same frame layout:

* **UDP 43708** (``ZhongHongUdpClient``): active on every Keil-EWEB firmware, including
  local-only builds where TCP 9999 is disabled. Handshakes with ``0xB0`` (16-byte UID),
  ``query_bus`` and ``query_all`` (auto-adapting to gateway address ``0`` or ``1``), syncs
  all units with one 7-byte ``query_all`` datagram every ``poll_interval`` seconds
  (<1 ms RTT on LAN), and accepts unsolicited datagrams at any time.
* **TCP 9999** (``ZhongHongClient``): one persistent socket per gateway; asks for the bus
  list and all statuses once, then relies on pushes plus an idle ``probe_interval`` probe.

Both clients pace consecutive control writes by ``min_command_gap`` (100 ms) so multi-field
climate updates never overrun the gateway's 4800 bps indoor-unit bus queue, and back off
reconnects with :class:`unihome.net.backoff.Backoff`.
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
from collections import deque
from collections.abc import Callable
import contextlib
from dataclasses import dataclass
import time
from typing import Any

from unihome.net.backoff import Backoff, after_session, stable_after
from unihome.net.engine import cancel_task, cancel_tasks, configure_tcp_socket, finish_cleanup, safe_close_writer
from unihome.net.io_hub import get_io_hub, io_hub_enabled

from . import protocol as P
_load_split_part('_client_part_1', globals())
_load_split_part('_client_part_2', globals())
_load_split_part('_client_part_3', globals())
