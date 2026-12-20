"""Pure-stdlib shared device classification constants and helpers.

Single source of truth for model lists, DID prefixes, and sleepy/camera/Lumi
heuristics shared across ``unihome`` transports and ``custom_components.unihome``.
Keep this module free of heavy or internal package imports so it can be imported
safely from any layer without circular dependencies.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

MAINS_OCCUPANCY_MODELS: frozenset[str] = frozenset({
    "090615.sensor_occupy.mw",
    "090615.sensor_occupy.xw",
    "ainice.sensor_occupy.rd",
    "izq.sensor_occupy.24",
    "izq.sensor_occupy.24n",
    "linp.sensor_occupy.es4b",
    "linp.sensor_occupy.hb01",
    "lumi.motion.ac01",
    "lumi.sensor_occupy.acn01",
    "lumi.sensor_occupy.agl1",
    "rhj.sensor_occupy.l730a",
    "yeelink.sensor_occupy.a",
})

LUMI_MOTION_MODEL_PREFIXES: tuple[str, ...] = (
    "lumi.sensor_motion",
    "lumi.motion.",
)
LUMI_PRESENCE_MODELS: frozenset[str] = frozenset({"lumi.motion.ac01"})
ZIGBEE_LUMI_MODEL_PREFIXES: tuple[str, ...] = ("lumi.", "aqara.")

G2H_MODELS: frozenset[str] = frozenset({
    "lumi.camera.gwagl02",
    "lumi.camera.gwag03",
    "znsxj12lm",
})
G2H_PRO_MODELS: frozenset[str] = frozenset({
    "lumi.camera.agl001",
    "lumi.camera.gwpagl01",
    "znsxj15lm",
    "lumi.camera.g3",
    "znsxj13lm",
})
G2H_DEFAULT_MODEL: str = "lumi.camera.gwagl02"
G2H_PRO_DEFAULT_MODEL: str = "lumi.camera.agl001"
AQARA_CAMERA_HUB_MODELS: frozenset[str] = frozenset({
    "lumi.camera.gwag03",
    "lumi.camera.agl001",
    "lumi.camera.gwagl02",
    "lumi.camera.gwpagl01",
})

# Keep "blt." out of NON_MIOT_DID_PREFIXES: BLE devices are still MIoT devices.
NON_MIOT_DID_PREFIXES: tuple[str, ...] = (
    # Every key in custom_components.unihome.driver_registry.DRIVER_REGISTRY
    "aqara:",
    "haier:",
    "zhonghong:",
    "gree:",
    "midea:",
    "daikin:",
    "broadlink:",
    "tuya:",
    "homeconnect:",
    "tplink:",
    "shelly:",
    "yeelight:",
    "wiz:",
    "hue:",
    "xiaomi_miio:",
    "sgcc_energy:",
    "video_p2p:",
    "ai_control:",
    # Additional non-MIoT transport/integration prefixes
    "aux:",
    "esphome:",
    "panasonic:",
    "sgcc:",
    "unihome:",
)

APPLIANCE_DID_PREFIXES: tuple[str, ...] = ("homeconnect:", "haier:")

CAMERA_MODEL_TOKENS: tuple[str, ...] = (
    ".camera.",
    ".cateye.",
    "doorbell",
    "wbmcn",
    "bw300",
    "bw400",
    "bw500",
)

BATTERY_P2P_MODEL_TOKENS: tuple[str, ...] = (
    ".cateye.",
    "doorbell",
    ".lock.",
    "bw300",
    "bw400",
    "bw500",
    "cs-cb",
    "cs-bc",
    "cs-db",
    "cs-dp",
)

SLEEPY_MODEL_TOKENS: tuple[str, ...] = (
    ".lock.",
    "doorbell",
    "cateye",
    "sensor_magnet",
    ".magnet",
    "sensor_motion",
    ".motion.",
    "sensor_wleak",
    "water_leak",
    "wleak",
    "sensor_smoke",
    ".smoke",
    "sensor_ht",
    "thermometer",
    "hygrometer",
)

SLEEPY_URN_TOKENS: tuple[str, ...] = (
    ":lock:",
    ":video-doorbell:",
    ":doorbell:",
    ":cateye:",
    ":magnet-sensor:",
    ":motion-sensor:",
    ":water-leak:",
    ":water-leak-sensor:",
    ":submersion-sensor:",
    ":smoke-sensor:",
    ":temperature-humidity-sensor:",
)

ZIGBEE_SLEEPY_MODELS: tuple[str, ...] = (".lock.", "doorbell", "cateye")

WIFI_OVERRIDE_MODELS: frozenset[str] = frozenset({
    "jdjz.light.grf2",
    "xiaomi.light.bar2",
    "xiaomi.light.lamp34",
})
MESH_MODEL_PREFIXES: tuple[str, ...] = (
    "linp.sensor_occupy.",
    "lemesh.",
    "yeelink.light.mbulb",
)
VRF_SLOW_SYNC_MODEL_PREFIXES: tuple[str, ...] = ("090615.aircondition.",)


def is_mains_occupancy_model(model: str | None) -> bool:
    """Return True if *model* is a known mains-powered occupancy/presence sensor."""
    return bool(model) and str(model).strip().lower() in MAINS_OCCUPANCY_MODELS


def is_lumi_motion_model(model: str | None) -> bool:
    """True for Xiaomi/Aqara Zigbee PIR motion sensors affected by stuck-True MIoT 2.1 (ha_xiaomi_home #1167)."""
    m = (model or "").strip().lower()
    if not m or m in LUMI_PRESENCE_MODELS:
        return False
    return m.startswith(LUMI_MOTION_MODEL_PREFIXES)


def is_lumi_presence_model(model: str | None) -> bool:
    """Return True for Aqara/Lumi mmWave presence models (not PIR motion sensors)."""
    return bool(model) and str(model).strip().lower() in LUMI_PRESENCE_MODELS


def is_zigbee_or_lumi_device(
    model: str | None = "",
    protocol: str | None = "",
    did: str | None = "",
) -> bool:
    """Return True if a device identifies as Zigbee or Lumi/Aqara."""
    if (protocol or "").strip().lower() == "zigbee":
        return True
    m = (model or "").strip().lower()
    if m.startswith(ZIGBEE_LUMI_MODEL_PREFIXES):
        return True
    d = (did or "").strip().lower()
    return d.startswith("lumi.")


def is_non_miot_did(did: str | None) -> bool:
    """Return True if *did* uses a non-MIoT ecosystem/driver prefix."""
    d = (did or "").strip().lower()
    return bool(d) and d.startswith(NON_MIOT_DID_PREFIXES)


def is_camera_model(model: str | None) -> bool:
    """Return True if *model* matches known camera/cateye/doorbell tokens."""
    m = (model or "").strip().lower()
    return bool(m) and any(tok in m for tok in CAMERA_MODEL_TOKENS)


def is_battery_p2p_model(model: str | None) -> bool:
    """Return True if *model* matches known battery-powered P2P camera/lock tokens."""
    m = (model or "").strip().lower()
    return bool(m) and any(tok in m for tok in BATTERY_P2P_MODEL_TOKENS)


_ZIGBEE_SLEEPY_URNS: tuple[str, ...] = (":lock:", ":video-doorbell:", ":doorbell:", ":cateye:")


def is_sleepy_device_info(info: Any) -> bool:
    """Return True for sleepy/battery-powered devices based on device metadata alone."""
    if info is None:
        return False
    did = str(getattr(info, "did", "") or "")
    if did.startswith("blt."):
        return True
    extra = getattr(info, "extra", None)
    if isinstance(extra, Mapping) and (
        extra.get("sleepy") or extra.get("battery_powered") or extra.get("passive")
    ):
        return True
    model = str(getattr(info, "model", "") or "").strip().lower()
    if model in MAINS_OCCUPANCY_MODELS:
        return False
    proto = str(getattr(info, "protocol", "") or "").strip().lower()
    if proto in ("ble", "bt"):
        return True
    urn = str(getattr(info, "urn", "") or "").strip().lower()
    if proto == "zigbee":
        return (
            model.startswith("lock.")
            or any(tok in model for tok in ZIGBEE_SLEEPY_MODELS)
            or any(tok in urn for tok in _ZIGBEE_SLEEPY_URNS)
        )
    if (
        model.startswith("lock.")
        or any(tok in model for tok in SLEEPY_MODEL_TOKENS)
        or any(tok in model for tok in BATTERY_P2P_MODEL_TOKENS)
    ):
        return True
    if any(tok in urn for tok in SLEEPY_URN_TOKENS):
        return True
    return False


def is_sleepy_wifi_device_info(info: Any) -> bool:
    """Return True for sleepy/battery-powered Wi-Fi (non-BLE/Mesh/Zigbee) devices."""
    if not is_sleepy_device_info(info):
        return False
    did = str(getattr(info, "did", "") or "")
    proto = str(getattr(info, "protocol", "") or "").strip().lower()
    return not did.startswith("blt.") and proto not in ("ble", "bt", "mesh", "zigbee")


__all__ = [
    "APPLIANCE_DID_PREFIXES",
    "AQARA_CAMERA_HUB_MODELS",
    "BATTERY_P2P_MODEL_TOKENS",
    "CAMERA_MODEL_TOKENS",
    "G2H_DEFAULT_MODEL",
    "G2H_MODELS",
    "G2H_PRO_DEFAULT_MODEL",
    "G2H_PRO_MODELS",
    "LUMI_MOTION_MODEL_PREFIXES",
    "LUMI_PRESENCE_MODELS",
    "MAINS_OCCUPANCY_MODELS",
    "MESH_MODEL_PREFIXES",
    "NON_MIOT_DID_PREFIXES",
    "SLEEPY_MODEL_TOKENS",
    "SLEEPY_URN_TOKENS",
    "VRF_SLOW_SYNC_MODEL_PREFIXES",
    "WIFI_OVERRIDE_MODELS",
    "ZIGBEE_LUMI_MODEL_PREFIXES",
    "ZIGBEE_SLEEPY_MODELS",
    "is_battery_p2p_model",
    "is_camera_model",
    "is_lumi_motion_model",
    "is_lumi_presence_model",
    "is_mains_occupancy_model",
    "is_non_miot_did",
    "is_sleepy_device_info",
    "is_sleepy_wifi_device_info",
    "is_zigbee_or_lumi_device",
]
