"""Low-latency, zero-idle-overhead WebRTC video subsystem for UniHome."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .g2h import (
        async_enable_g2h_ram_rtsp,
        async_probe_rtsp,
        async_restore_g2h_ram_binary,
        build_g2h_busybox_patch_cmd,
        discover_local_video_candidates,
        find_g2h_patch_offsets,
        patch_g2h_camera_binary,
    )
    from .go2rtc import Go2RtcSupervisor, UniHomeWebRTCProvider, scrub_media_url
    from .manager import (
        DEFAULT_VIDEO_OPTIONS,
        VideoManager,
        normalize_video_options,
        redact_video_options,
    )
    from .xiaomi import (
        XiaomiVideoAuth,
        build_xiaomi_p2p_url,
        generate_x25519_keypair_hex,
        is_battery_p2p_model,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "async_enable_g2h_ram_rtsp": (".g2h", "async_enable_g2h_ram_rtsp"),
    "async_probe_rtsp": (".g2h", "async_probe_rtsp"),
    "async_restore_g2h_ram_binary": (".g2h", "async_restore_g2h_ram_binary"),
    "build_g2h_busybox_patch_cmd": (".g2h", "build_g2h_busybox_patch_cmd"),
    "discover_local_video_candidates": (".g2h", "discover_local_video_candidates"),
    "find_g2h_patch_offsets": (".g2h", "find_g2h_patch_offsets"),
    "patch_g2h_camera_binary": (".g2h", "patch_g2h_camera_binary"),
    "Go2RtcSupervisor": (".go2rtc", "Go2RtcSupervisor"),
    "UniHomeWebRTCProvider": (".go2rtc", "UniHomeWebRTCProvider"),
    "scrub_media_url": (".go2rtc", "scrub_media_url"),
    "DEFAULT_VIDEO_OPTIONS": (".manager", "DEFAULT_VIDEO_OPTIONS"),
    "VideoManager": (".manager", "VideoManager"),
    "normalize_video_options": (".manager", "normalize_video_options"),
    "redact_video_options": (".manager", "redact_video_options"),
    "XiaomiVideoAuth": (".xiaomi", "XiaomiVideoAuth"),
    "build_xiaomi_p2p_url": (".xiaomi", "build_xiaomi_p2p_url"),
    "generate_x25519_keypair_hex": (".xiaomi", "generate_x25519_keypair_hex"),
    "is_battery_p2p_model": (".xiaomi", "is_battery_p2p_model"),
}


def __getattr__(name: str) -> Any:
    hit = _LAZY_EXPORTS.get(name)
    if hit is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = hit
    if mod_name == ".g2h":
        from . import g2h as mod
    elif mod_name == ".go2rtc":
        from . import go2rtc as mod
    elif mod_name == ".manager":
        from . import manager as mod
    else:
        from . import xiaomi as mod
    val = getattr(mod, attr_name)
    globals()[name] = val
    return val


__all__ = [
    "DEFAULT_VIDEO_OPTIONS",
    "Go2RtcSupervisor",
    "UniHomeWebRTCProvider",
    "VideoManager",
    "XiaomiVideoAuth",
    "async_enable_g2h_ram_rtsp",
    "async_probe_rtsp",
    "async_restore_g2h_ram_binary",
    "build_g2h_busybox_patch_cmd",
    "build_xiaomi_p2p_url",
    "discover_local_video_candidates",
    "find_g2h_patch_offsets",
    "generate_x25519_keypair_hex",
    "is_battery_p2p_model",
    "normalize_video_options",
    "patch_g2h_camera_binary",
    "redact_video_options",
    "scrub_media_url",
]
