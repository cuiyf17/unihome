"""Shared networking primitives for UniHome transports and platforms."""
from __future__ import annotations

from .backoff import JITTER_STYLES, Backoff, after_session, capped_doubling, extended_delay, stable_after
from .engine import (
    ReconnectingRunner,
    cancel_task,
    cancel_tasks,
    chunked,
    configure_tcp_socket,
    finish_cleanup,
    kill_process,
    read_bounded_response,
    record_connected,
    record_error,
    record_rtt,
    safe_close_writer,
    spawn_bg_task,
    tcp_probe,
)

__all__ = [
    "JITTER_STYLES",
    "Backoff",
    "ReconnectingRunner",
    "after_session",
    "cancel_task",
    "cancel_tasks",
    "capped_doubling",
    "chunked",
    "configure_tcp_socket",
    "extended_delay",
    "finish_cleanup",
    "kill_process",
    "read_bounded_response",
    "record_connected",
    "record_error",
    "record_rtt",
    "safe_close_writer",
    "spawn_bg_task",
    "stable_after",
    "tcp_probe",
]
