# ruff: noqa: E402
"""Settings labels of the panel in the eleven UI languages besides zh and en.

zh and en stay next to the fields in ``settings.py``. Every other language is one row of
:data:`TEXTS` here, in the order of :data:`IDS`. ``settings.py`` merges them into ``SCHEMA``.
A test keeps the ids, the numbers and the language list in step with the fields. Own translations.
"""
from __future__ import annotations

IDS = (
    "xiaomihub_enabled", "xiaomihub_enabled.help", "central_enabled",
    "central_enabled.help", "gateway_root_enabled", "gateway_root_enabled.help",
    "xiaomihub_host", "xiaomihub_host.help", "xiaomihub_port",
    "xiaomihub_port.help", "aqara_enabled", "aqara_enabled.help",
    "aqara_hosts", "aqara_hosts.help", "aqara_lan_password",
    "aqara_lan_password.help", "miio_lan_enabled", "cloud_mqtt_enabled",
    "cloud_http_enabled", "poll_interval", "poll_interval.help",
    "poll_only_if_no_local", "poll_only_if_no_local.help", "cloud_region",
    "ble_local_radio", "ble_local_radio.help", "router_attempt_timeout",
    "router_attempt_timeout.help", "router_prefer_push_reads", "router_prefer_push_reads.help",
    "router_hedge_reads", "router_hedge_reads.help", "router_hedge_to_cloud",
    "router_hedge_to_cloud.help", "router_breaker_failures", "router_breaker_failures.help",
    "router_breaker_cooldown", "router_breaker_cooldown.help", "hide_non_standard",
    "hide_non_standard.help", "log_level", "ai_enabled",
    "ai_enabled.help", "ai_base_url", "ai_base_url.help",
    "ai_api_key", "ai_api_key.help", "ai_model",
    "ai_model.help", "ai_actions_enabled", "ai_actions_enabled.help",
    "ai_steward", "ai_steward.help", "ai_steward_interval",
    "ai_steward_interval.help", "section.hubs", "section.paths",
    "section.cloud", "section.ble", "section.routing",
    "section.entities", "section.general", "section.ai",
    "opt.auto", "opt.on", "opt.off",
    "section.zhonghong", "zhonghong_enabled", "zhonghong_enabled.help",
    "zhonghong_transport", "zhonghong_transport.help", "zhonghong_host",
    "zhonghong_host.help", "zhonghong_port", "zhonghong_port.help",
    "zhonghong_gateway_addr", "zhonghong_gateway_addr.help", "opt.udp",
    "opt.tcp",
    "section.panel", "hide_energy_tab", "hide_energy_tab.help",
    "hide_ecosystems_tab", "hide_ecosystems_tab.help",
    "hide_migrate_tab", "hide_migrate_tab.help",
    "hide_ai_tab", "hide_ai_tab.help",
    "ai_protocol", "ai_protocol.help",
    "ai_temperature", "ai_temperature.help",
    "ai_max_tokens", "ai_max_tokens.help",
    "ai_history_turns", "ai_history_turns.help",
    "ai_strip_emoji", "ai_strip_emoji.help",
    "auto_enable_switch_flex_mode", "auto_enable_switch_flex_mode.help",
    "auto_assign_ble_mesh_room", "auto_assign_ble_mesh_room.help",
    "ble_auto_discover_join", "ble_auto_discover_join.help",
    "ble_mesh_reset_self_heal", "ble_mesh_reset_self_heal.help",
)

from ._settings_labels_a import _LABELS_A
from ._settings_labels_b import _LABELS_B

_BLOBS: dict[str, str] = {**_LABELS_A, **_LABELS_B}

LANGS = tuple(_BLOBS)
_TEXTS_CACHE: dict[str, dict[str, str]] | None = None


def clear_texts_cache() -> None:
    """Drop the cached materialized translations dict."""
    global _TEXTS_CACHE
    _TEXTS_CACHE = None


def _build_texts() -> dict[str, dict[str, str]]:
    global _TEXTS_CACHE
    if _TEXTS_CACHE is None:
        _TEXTS_CACHE = {
            lang: dict(zip(IDS, blob.split("\n"), strict=True))
            for lang, blob in _BLOBS.items()
        }
    return _TEXTS_CACHE


def __getattr__(name: str) -> object:
    if name == "TEXTS":
        return _build_texts()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"TEXTS"})
