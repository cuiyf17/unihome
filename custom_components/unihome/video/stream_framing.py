"""Zero-fallback Rust media framing helpers (Annex-B NALU splitter, stateful framer, H.264 RTP)."""

from __future__ import annotations

from typing import Any

from unihome.core.native import get_native_core

_NATIVE_CACHE: Any | None = None


def _native() -> Any:
    global _NATIVE_CACHE
    if _NATIVE_CACHE is None:
        _NATIVE_CACHE = get_native_core()
    return _NATIVE_CACHE


def AnnexBFramer() -> Any:
    """Return a stateful Rust ``AnnexBFramer`` instance."""
    return _native().AnnexBFramer()


def split_annexb_nalus(stream: bytes | bytearray | memoryview) -> list[bytes]:
    """Extract H.264/H.265 NALUs from an Annex-B stream using Rust (GIL-free)."""
    raw = stream if isinstance(stream, (bytes, bytearray)) else bytes(stream)
    return _native().split_annexb_nalus(raw)


def packetize_h264_rtp_with_seq(
    nalu: bytes | bytearray | memoryview,
    mtu: int = 1200,
    pt: int = 96,
    ssrc: int = 0x12345678,
    seq_start: int = 1,
    ts: int = 0,
    marker_on_last: bool = True,
) -> tuple[list[bytes], int]:
    """Packetize one H.264 NALU into RFC 6184 RTP packets via Rust, returning ``(packets, next_seq)``."""
    pkts, next_seq = _native().packetize_h264_rtp(
        nalu if isinstance(nalu, (bytes, bytearray)) else bytes(nalu),
        int(mtu),
        int(pt),
        int(seq_start) & 0xFFFF,
        int(ts) & 0xFFFFFFFF,
        int(ssrc) & 0xFFFFFFFF,
        bool(marker_on_last),
    )
    return pkts, int(next_seq)


def packetize_h264_rtp(
    nalu: bytes | bytearray | memoryview,
    mtu: int = 1200,
    pt: int = 96,
    ssrc: int = 0x12345678,
    seq_start: int = 1,
    ts: int = 0,
    marker_on_last: bool = True,
) -> list[bytes]:
    """Packetize one H.264 NALU into RFC 6184 RTP packets via Rust."""
    pkts, _next_seq = packetize_h264_rtp_with_seq(
        nalu,
        mtu=mtu,
        pt=pt,
        ssrc=ssrc,
        seq_start=seq_start,
        ts=ts,
        marker_on_last=marker_on_last,
    )
    return pkts


__all__ = ["AnnexBFramer", "packetize_h264_rtp", "packetize_h264_rtp_with_seq", "split_annexb_nalus"]
