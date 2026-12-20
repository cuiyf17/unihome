"""Constants for the UniHome Home Assistant integration."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ._bootstrap import ensure_core_importable

ensure_core_importable()

# one region list for the login form, the settings check and the cloud client (data only)
try:
    from unihome.core.codes import CLOUD_REGIONS
except ImportError:
    CLOUD_REGIONS = ("cn", "de", "sg", "us", "ru", "i2")

DOMAIN = "unihome"

# Opt-in behaviours that can be enabled from ``configuration.yaml`` under the
# ``unihome.features`` key. All default to off so the stock integration keeps
# its existing behaviour unless the user asks for a change.
DEFAULT_FEATURES: dict[str, bool] = {
    "primary_labels": False,           # tag primary entities with the unihome_primary label
    "fridge_card": False,              # render fridges as a card with their temperatures
    "ai_direct_label": False,          # allow AI to skip its risk gate for devices labelled ai_direct
    "feature_settings_as_config": False,  # expose feature-settings entities as entity_category=config
}
YAML_OPTIONS_KEY = "yaml_options"

CONF_MODE = "mode"
MODE_CLOUD = "cloud"
MODE_LOCAL = "local"

PANEL_URL_PATH = "unihome"
PANEL_ELEMENT = "unihome-panel"
PANEL_STATIC_URL = "/unihome_static"
PANEL_ICON = "mdi:home-automation"   # docs/ui.md
PANEL_TITLE = "UniHome"
PANEL_HIDEABLE_TABS: tuple[str, ...] = ("energy", "ecosystems", "migrate", "ai")
MESH_GATEWAY_MODEL_TOKENS: tuple[str, ...] = (
    ".router.",
    "router.rd08",
    "router.be",
    ".gateway.",
    ".wifispeaker.",
    ".soundbox.",
    "xiaomi.hub.",
)

SERVICE_SEND_COMMAND = "send_command"
SERVICE_CALL_ACTION = "call_action"
SERVICE_SET_PROPERTY = "set_property"
SERVICE_GET_PROPERTY = "get_property"
SERVICE_REQUEST_API = "request_api"
SERVICE_GET_TOKEN = "get_token"
SERVICE_GET_BINDKEY = "get_bindkey"
SERVICE_RENEW_DEVICES = "renew_devices"
SERVICE_REFRESH_SPEC = "refresh_spec"
SERVICE_INTELLIGENT_SPEAKER = "intelligent_speaker"
SERVICE_XIAOAI_SPEAK = "xiaoai_speak"
SERVICE_GATEWAY_CONTROL = "gateway_control"
SERVICE_MIGRATE_TAKEOVER = "migrate_takeover"
SERVICE_MIGRATE_RESTORE = "migrate_restore"
SERVICE_AI_COMMAND = "ai_command"
SERVICE_OPTIMIZE_MEMORY = "optimize_memory"
SERVICES = (SERVICE_SEND_COMMAND, SERVICE_CALL_ACTION, SERVICE_SET_PROPERTY,
            SERVICE_GET_PROPERTY, SERVICE_REQUEST_API, SERVICE_GET_TOKEN, SERVICE_GET_BINDKEY,
            SERVICE_RENEW_DEVICES, SERVICE_REFRESH_SPEC, SERVICE_INTELLIGENT_SPEAKER,
            SERVICE_XIAOAI_SPEAK, SERVICE_GATEWAY_CONTROL, SERVICE_MIGRATE_TAKEOVER,
            SERVICE_MIGRATE_RESTORE, SERVICE_AI_COMMAND, SERVICE_OPTIMIZE_MEMORY)

# request_api: only these Xiaomi cloud API paths (exact) or prefixes (ending in "/")
CLOUD_API_ALLOW: tuple[str, ...] = (
    "/home/device_list",
    "/home/device_list_page",
    "/v2/home/device_list_page",
    "/homeroom/gethome",
    "/v2/homeroom/gethome",
    "/v2/homeroom/gethome_merged",
    "/home/profile",
    "/miotspec/prop/get",
    "/miotspec/prop/set",
    "/miotspec/action",
    "/user/get_user_device_data",
    "/v2/user/get_user_device_data",
    "/scene/list",
    "/appgateway/miot/appsceneservice/AppSceneService/GetSceneList",
    "/appgateway/miot/appsceneservice/AppSceneService/RunScene",
    "/home/rpc/",
)

# gwroot lane: real root runs need this exact word typed by the user
ROOT_CONFIRM_WORD = "I-UNDERSTAND"

PLATFORMS: tuple[str, ...] = (
    "switch",
    "light",
    "sensor",
    "binary_sensor",
    "climate",
    "fan",
    "cover",
    "number",
    "select",
    "button",
    "lock",
    "vacuum",
    "humidifier",
    "event",
    "media_player",
    "water_heater",
    "text",
    "time",
    "notify",
    "alarm_control_panel",
    "device_tracker",
    "scene",
    "remote",
    "update",
    "camera",
)
# Forwarded only while AI features are turned on (zero extra entities otherwise).
AI_PLATFORM = "conversation"
AI_STT_PLATFORM = "stt"
AI_TTS_PLATFORM = "tts"
AI_TASK_PLATFORM = "ai_task"

TRANSPORT_KINDS: tuple[str, ...] = (
    "xiaomihub",
    "gateway_root",
    "central_mips",
    "miio_lan",
    "cloud_mqtt",
    "cloud_http",
)

LOG_LEVELS: tuple[str, ...] = ("debug", "info", "warning", "error")

# Every setting has a default. Stored in ConfigEntry.options, edited only in the panel.
DEFAULT_OPTIONS: dict[str, Any] = {
    # enabled: None = auto (turns on when its source is found), True/False = forced
    "transports": {k: {"enabled": None} for k in TRANSPORT_KINDS},
    "cloud_region": "cn",
    "poll_interval": 60,
    "poll_only_if_no_local": False,
    "xiaomihub": {"host": "", "mqtt_port": 0},   # empty host / 0 port = auto
    "central_hosts": [],                        # filled by HA zeroconf discovery (browse only)
    "central_pins": {},                         # TOFU leaf-cert pins {hub_key: {ca_pem, sha256, ...}}
    "central_ssh": {                            # optional SSH fast-link to hardware central hub
        "enabled": False,
        "host": "",
        "port": 22,
        "user": "root",
        "key_path": "",
        "password": "",
        "mode": "ssh_tunnel",
        "remote_port": 0,
        "lan_port": 18889,
        "plaintext": True,
    },
    "gateways": [],                             # rooted gateways, filled by the root wizard
    "ble_ssh_proxies": [],                      # SSH coexisting BLE proxy routers (zero-flash PTY tap)
    "ble_local_radio": False,                   # scan with this host's own BLE adapter (bleak)
    "ble_auto_discover_join": True,             # auto-discover new BLE/Mesh broadcasts & join to Xiaomi/HA
    "ble_mesh_reset_self_heal": True,           # auto re-provision accidentally reset BLE Mesh switches & restore state
    "ble_bindkeys": {},                         # MAC -> hex key (secret, never echoed)
    "hide_non_standard": True,                  # vendor-namespace entities start disabled
    "auto_enable_switch_flex_mode": False,      # auto-apply flex switch mode to relay/wall switches
    "auto_assign_ble_mesh_room": True,          # auto-assign room to new roomless BLE/Mesh devices
    "log_level": "warning",
    "pins": {},                                 # did -> router path name (panel "Switch path")
    "device_homes": {},                         # did -> home name override for non-Xiaomi / multi-home devices
    "light_groups": {},                         # gid -> local multi-light/switch group definition
    "ha_entity_cards": {},                      # entity_id -> user-pinned external HA entity card
    # Import filters + home picker, see core/filters.py (edited in the panel only)
    "filters": {},
    # Per-entity display options {unique_id: {...}}, see core/display.py
    "display": {},
    # Link statistics: per-device diagnostic sensors (last seen, path, latency,
    # failed requests, RSSI where known). Off by default: 4-5 extra entities per device.
    "link_stats": False,
    # router tuning, RouterConfig field overrides (panel "Routing"; only non-default values)
    "router": {},
    # Aqara hubs (panel "Local hubs"); detected ones land in aqara_hubs, see ecosystems/aqara.py
    "aqara": {"enabled": None, "hosts": [], "lan_password": ""},
    "aqara_hubs": [],                           # filled by HA zeroconf discovery (browse only)
    "esphome": {"enabled": True, "yaml_dir": "", "idle_ttl_s": 120, "persistent": True, "proxies": []},
    "sgcc": {
        "enabled": False,
        "account": "",
        "password": "",
        "tariff_override": "",
        "daily_budget": 2,
        "fresh_hours": 8,
    },
    "haier": {"enabled": False, "devices": []},
    "gree": {"enabled": False, "devices": []},
    "midea": {"enabled": False, "devices": []},
    "daikin": {"enabled": False, "devices": []},
    "broadlink": {"enabled": False, "devices": []},
    "tuya": {"enabled": False, "devices": []},
    "homeconnect": {"enabled": False, "devices": []},
    "tplink": {"enabled": False, "devices": []},
    "shelly": {"enabled": False, "devices": []},
    "yeelight": {"enabled": False, "devices": []},
    "wiz": {"enabled": False, "devices": []},
    "hue": {"enabled": False, "devices": []},
    "customizes": {},                           # per-model user customizes rules (device_customizes)
    "ecosystems": {},                           # zero-overhead protocol hub config (Thread/Zigbee/Matter/etc.)
    "video": {                                  # on-demand lossless WebRTC camera & lock-video subsystem
        "enabled": True,
        "idle_ttl_s": 45,
        "sources": {},
        "lock_cameras": {},
        "archive": {
            "enabled": False,
            "storage_dir": "",
            "max_mb": 2048,
            "max_days": 30,
            "max_files": 0,
            "devices": [],
            "poll_interval_s": 300,
            "save_thumbnail": True,
        },
    },
    "platforms": {},                            # raw build_stack platform options (plugins)
    "smartcore": {},                            # SmartCore HAP / Matter / Gemini options
    "router_wan": {"enabled": False, "host": "", "scan_interval_s": 60},
    # AI control (unihome/ai): off by default; endpoint empty = browse loopback only for one;
    # "allowed" = device ids the user allowed for AI (default none); api_key is a secret.
    "ai": {
        "enabled": False,
        "base_url": "",
        "api_key": "",
        "protocol": "auto",
        "model": "",
        "temperature": 0.0,
        "max_tokens": 0,
        "history_turns": 6,
        "strip_emoji": False,
        "allowed": [],
        "actions_enabled": True,                # the one switch that stops every AI action
        "steward": False,                       # "AI 管家" mode
        "steward_interval_s": 900,
        "catalog_max_devices": 60,              # prompt budget: listed devices
        "catalog_max_chars": 24000,             # prompt budget: total characters
        "catalog_max_chars_per_device": 0,      # 0 = no per-device cap
        "catalog_max_props_per_device": 16,     # properties included per device
        "catalog_sensors_first": False,         # keep unit-bearing sensors before writable props
    },
    "ai_rules": [],                             # approved/pending local rules, see ai/rules.py
    "features": dict(DEFAULT_FEATURES),          # opt-in advanced features (also settable in YAML)
    "panel": {"hidden_tabs": []},               # optional top nav tabs hidden in UI
    "system_optimizer": {
        "auto_trim_enabled": True,
        "trim_interval_hours": 6,
    },
}

# changing only these keys does not rebuild the stack (applied live)
CONF_CENTRAL_CLIENT_ID = "central_client_id"   # persistent hub client id
LIVE_KEYS = frozenset({
    "pins", "device_homes", "light_groups", "ha_entity_cards", "central_pins", "filters", "display", "esphome", "sgcc", "customizes", "ecosystems", CONF_CENTRAL_CLIENT_ID,
    "ai", "ai_rules", "panel", "log_level", "ble_ssh_proxies", "ble_auto_discover_join", "ble_mesh_reset_self_heal",
    "auto_enable_switch_flex_mode", "auto_assign_ble_mesh_room", "video", "smartcore",
    "router_wan", "auto_import_xh", "system_optimizer",
})
SECRET_SETTING_KEYS = ("ble_bindkeys", "aqara_lan_password", "central_ssh_password", "sgcc_password", "haier_key",
                       "ai_api_key")

LOG_BUFFER = 500
PUSH_COALESCE_S = 0.25


_SCALAR_TYPES = frozenset({str, int, bool, float, type(None)})


def fast_copy(v: Any) -> Any:
    """Copy nested JSON-like containers (dict/list/set) without copy.deepcopy overhead."""
    if type(v) in _SCALAR_TYPES:
        return v
    if isinstance(v, dict):
        return {k: fast_copy(val) for k, val in v.items()}
    if isinstance(v, list):
        return [fast_copy(x) for x in v]
    if isinstance(v, set):
        return set(v)
    return v


def _merge_options(out: dict[str, Any], options: Mapping[str, Any]) -> None:
    for k, v in options.items():
        if isinstance(out.get(k), dict) and isinstance(v, dict):
            if k == "transports":
                for kind, tv in v.items():
                    if isinstance(tv, dict):
                        out[k].setdefault(kind, {}).update(fast_copy(tv))
            else:
                out[k].update(fast_copy(v))
        else:
            out[k] = fast_copy(v)


def merged_options(
    options: dict[str, Any] | None,
    overrides: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Defaults deep-merged with stored options and optional YAML *overrides*."""
    out = fast_copy(DEFAULT_OPTIONS)
    options = dict(options or {})
    legacy = options.pop("bindkeys", None)       # alias of ble_bindkeys
    if isinstance(legacy, dict) and not options.get("ble_bindkeys"):
        options["ble_bindkeys"] = legacy
    _merge_options(out, options)
    if overrides:
        _merge_options(out, overrides)
    return out


# Advanced options accepted from ``configuration.yaml``.  These are deliberately
# a small allowlist: the YAML block is an overlay for tuning, not a second place
# to store secrets or to overwrite every config-entry option.
_YAML_AI_LIMITS = {
    "catalog_max_devices": (1, 10000),
    "catalog_max_chars": (100, 10_000_000),
    "catalog_max_chars_per_device": (0, 10_000_000),
    "catalog_max_props_per_device": (1, 1024),
}


def normalize_yaml_options(raw: Any) -> dict[str, Any]:
    """Validate the ``unihome:`` YAML block down to the supported advanced keys."""
    if not isinstance(raw, Mapping):
        return {}
    out: dict[str, Any] = {}
    ai_raw = raw.get("ai")
    if isinstance(ai_raw, Mapping):
        ai: dict[str, Any] = {}
        for key, (lo, hi) in _YAML_AI_LIMITS.items():
            if key not in ai_raw or isinstance(ai_raw[key], bool):
                continue
            try:
                value = int(ai_raw[key])
            except (TypeError, ValueError):
                continue
            if lo <= value <= hi:
                ai[key] = value
        if isinstance(ai_raw.get("catalog_sensors_first"), bool):
            ai["catalog_sensors_first"] = ai_raw["catalog_sensors_first"]
        if ai:
            out["ai"] = ai
    features_raw = raw.get("features")
    if isinstance(features_raw, Mapping):
        features = {
            key: value
            for key, value in features_raw.items()
            if key in DEFAULT_FEATURES and isinstance(value, bool)
        }
        if features:
            out["features"] = features
    return out


def yaml_options(hass: Any) -> dict[str, Any]:
    """Advanced options pinned in ``configuration.yaml`` for this HA instance."""
    data = getattr(hass, "data", None)
    if not isinstance(data, Mapping):
        return {}
    raw = data.get(DOMAIN)
    if not isinstance(raw, Mapping):
        return {}
    value = raw.get(YAML_OPTIONS_KEY)
    return fast_copy(value) if isinstance(value, Mapping) else {}


def feature_flags(source: Any) -> dict[str, bool]:
    """Merged feature flags from a runtime, an options mapping, or an ``options['features']`` mapping."""
    raw: Any = None
    if isinstance(source, Mapping):
        raw = source.get("features")
    else:
        opt = getattr(source, "option", None)
        if callable(opt):
            try:
                raw = opt("features")
            except Exception:
                raw = None
        if not isinstance(raw, Mapping):
            opts = getattr(source, "options", None)
            if isinstance(opts, Mapping):
                raw = opts.get("features")
            else:
                entry = getattr(source, "entry", None)
                entry_opts = getattr(entry, "options", None)
                if isinstance(entry_opts, Mapping):
                    raw = entry_opts.get("features")
    out = dict(DEFAULT_FEATURES)
    if isinstance(raw, Mapping):
        for key, value in raw.items():
            if key in out and isinstance(value, bool):
                out[key] = value
    return out


def feature_enabled(source: Any, name: str) -> bool:
    """Whether the opt-in feature *name* is enabled for a runtime/options source."""
    return bool(feature_flags(source).get(name, False))


def hidden_tabs_from_options(stored: dict[str, Any] | None) -> list[str]:
    """Return ordered hideable top-nav tabs stored under ``options['panel']['hidden_tabs']``."""
    raw = (stored or {}).get("panel")
    tabs = raw.get("hidden_tabs") if isinstance(raw, dict) else ()
    if not isinstance(tabs, (list, tuple, set)):
        return []
    wanted = {str(t) for t in tabs}
    return [t for t in PANEL_HIDEABLE_TABS if t in wanted]
