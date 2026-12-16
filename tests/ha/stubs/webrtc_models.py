"""Minimal webrtc_models stub for isolated tests without HA's full runtime wheel."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class RTCIceCandidateInit:
    candidate: str = ""
    sdp_mid: str | None = None
    sdp_m_line_index: int | None = None
