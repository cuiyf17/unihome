"""Zero-fallback Rust media framing helpers (Annex-B NALU splitter, stateful framer, H.264 RTP)."""

from __future__ import annotations

from typing import Any

from unihome.core.native import get_native_core

_NATIVE = get_native_core()
_ANNEXB_FRAMER_CLS = _NATIVE.AnnexBFramer
_SPLIT_ANNEXB_NALUS_FN = _NATIVE.split_annexb_nalus
_PACKETIZE_H264_RTP_FN = _NATIVE.packetize_h264_rtp


def AnnexBFramer() -> Any:
    """Return a stateful Rust ``AnnexBFramer`` instance."""
    return _ANNEXB_FRAMER_CLS()


def split_annexb_nalus(stream: bytes | bytearray | memoryview) -> list[bytes]:
    """Extract H.264/H.265 NALUs from an Annex-B stream using Rust (GIL-free)."""
    raw = stream if isinstance(stream, (bytes, bytearray)) else bytes(stream)
    return _SPLIT_ANNEXB_NALUS_FN(raw)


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
    pkts, _next_seq = _PACKETIZE_H264_RTP_FN(
        nalu if isinstance(nalu, (bytes, bytearray)) else bytes(nalu),
        int(mtu),
        int(pt),
        int(seq_start) & 0xFFFF,
        int(ts) & 0xFFFFFFFF,
        int(ssrc) & 0xFFFFFFFF,
        bool(marker_on_last),
    )
    return pkts


__all__ = ["AnnexBFramer", "packetize_h264_rtp", "split_annexb_nalus"]
