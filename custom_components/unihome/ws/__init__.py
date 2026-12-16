"""HA WebSocket commands behind the UniHome panel. Shapes follow ``docs/ui.md``.

Every command is admin only (the panel itself is ``require_admin``). Inputs are re-validated in
the handler bodies as well as in the schemas; credentials, API keys, and private keys are masked
or omitted unless an explicit admin action requests pairing codes or migration backup export.
"""
from __future__ import annotations

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from ..const import DOMAIN
from .ai import AI_COMMANDS
from .smartcore import SMARTCORE_COMMANDS
from .xiaoai import XIAOAI_COMMANDS
from .common import (
    _activate_cloud_after_login, _fail, _LOG, _need_cloud_flow, _need_rt, _resolve_masked_secret,
    _runtime, _save_gateway_entry, make_ws_cmd, MAX_DID,
)
from .panel import (
    _filters_body, ws_customizes_get, ws_customizes_search, ws_customizes_set, ws_device_extended_detail,
    ws_device_home_set, ws_devices, ws_display_set, ws_filters_get, ws_filters_preview, ws_filters_set,
    ws_ha_entity_card_delete, ws_ha_entity_card_save, ws_light_group_delete, ws_light_group_save,
    ws_log_level_set, ws_logs, ws_path_set, ws_settings_get, ws_settings_set, ws_spec_refresh,
    ws_status, ws_subscribe,
)
from .cloud import (
    ws_cloud_import_xh, ws_cloud_login_poll, ws_cloud_login_start, ws_cloud_logout,
    ws_cloud_oauth_submit, ws_cloud_xh_accounts,
)
from .gateway import (
    ws_central_host_clear, ws_central_host_save, ws_central_ssh_clear, ws_central_ssh_probe,
    ws_central_ssh_save, ws_gateway_control, ws_root_attach, ws_root_detect, ws_root_execute,
    ws_root_plan,
)
from .ecosystems import (
    BRIDGE_COMMANDS, CSG_COMMANDS, ws_bridge_overview, ws_csg_qr_poll, ws_csg_qr_start,
    ws_csg_sms_login, ws_csg_sms_send, ws_ecosystem_action, ws_ecosystem_curate_apply,
    ws_ecosystem_curate_plan, ws_ecosystem_curate_rollback, ws_ecosystems, ws_esphome_action,
    ws_expose_apply, ws_haier_probe, ws_haier_save, ws_hasslife_status, ws_hasslife_test_login,
    ws_homekit_action, ws_room_mapping_get, ws_room_mapping_set, ws_router_wan_adopt,
    ws_router_wan_status, ws_sgcc_save, ws_sgcc_sms_login, ws_sgcc_sms_send, ws_sgcc_status, ws_sgcc_sync,
)
from .migration import (
    ws_migrate_switch_as_x, ws_migration_apply, ws_migration_backup, ws_migration_backups,
    ws_migration_delete, ws_migration_export, ws_migration_import, ws_migration_restore, ws_migration_scan,
)

# Re-export WebSocket command handlers and helpers from subpackage modules.
__all__ = [
    "BRIDGE_COMMANDS",
    "COMMANDS",
    "MAX_DID",
    "SMARTCORE_COMMANDS",
    "_LOG",
    "_activate_cloud_after_login",
    "_fail",
    "_filters_body",
    "_need_cloud_flow",
    "_need_rt",
    "_resolve_masked_secret",
    "_runtime",
    "_save_gateway_entry",
    "async_register_commands",
    "make_ws_cmd",
    "ws_bridge_overview",
    "ws_central_host_clear",
    "ws_central_host_save",
    "ws_central_ssh_clear",
    "ws_central_ssh_probe",
    "ws_central_ssh_save",
    "ws_cloud_import_xh",
    "ws_cloud_login_poll",
    "ws_cloud_login_start",
    "ws_cloud_logout",
    "ws_cloud_oauth_submit",
    "ws_cloud_xh_accounts",
    "ws_csg_qr_poll",
    "ws_csg_qr_start",
    "ws_csg_sms_login",
    "ws_csg_sms_send",
    "ws_customizes_get",
    "ws_customizes_search",
    "ws_customizes_set",
    "ws_device_extended_detail",
    "ws_device_home_set",
    "ws_devices",
    "ws_display_set",
    "ws_ecosystem_action",
    "ws_ecosystem_curate_apply",
    "ws_ecosystem_curate_plan",
    "ws_ecosystem_curate_rollback",
    "ws_ecosystems",
    "ws_esphome_action",
    "ws_expose_apply",
    "ws_filters_get",
    "ws_filters_preview",
    "ws_filters_set",
    "ws_gateway_control",
    "ws_ha_entity_card_delete",
    "ws_ha_entity_card_save",
    "ws_haier_probe",
    "ws_haier_save",
    "ws_hasslife_status",
    "ws_hasslife_test_login",
    "ws_homekit_action",
    "ws_light_group_delete",
    "ws_light_group_save",
    "ws_log_level_set",
    "ws_logs",
    "ws_migrate_switch_as_x",
    "ws_migration_apply",
    "ws_migration_backup",
    "ws_migration_backups",
    "ws_migration_delete",
    "ws_migration_export",
    "ws_migration_import",
    "ws_migration_restore",
    "ws_migration_scan",
    "ws_path_set",
    "ws_room_mapping_get",
    "ws_room_mapping_set",
    "ws_root_attach",
    "ws_root_detect",
    "ws_root_execute",
    "ws_root_plan",
    "ws_router_wan_adopt",
    "ws_router_wan_status",
    "ws_settings_get",
    "ws_settings_set",
    "ws_sgcc_save",
    "ws_sgcc_sms_login",
    "ws_sgcc_sms_send",
    "ws_sgcc_status",
    "ws_sgcc_sync",
    "ws_spec_refresh",
    "ws_status",
    "ws_subscribe",
]

COMMANDS = (
    ws_devices,
    ws_device_extended_detail,
    ws_device_home_set,
    ws_ha_entity_card_save,
    ws_ha_entity_card_delete,
    ws_light_group_save,
    ws_light_group_delete,
    ws_status,
    ws_cloud_login_start,
    ws_cloud_login_poll,
    ws_cloud_oauth_submit,
    ws_cloud_xh_accounts,
    ws_cloud_logout,
    ws_cloud_import_xh,
    ws_root_detect,
    ws_root_attach,
    ws_root_plan,
    ws_root_execute,
    ws_settings_get,
    ws_settings_set,
    ws_logs,
    ws_log_level_set,
    ws_subscribe,
    ws_path_set,
    ws_filters_get,
    ws_filters_preview,
    ws_filters_set,
    ws_spec_refresh,
    ws_display_set,
    ws_gateway_control,
    ws_central_ssh_probe,
    ws_central_ssh_save,
    ws_central_ssh_clear,
    ws_central_host_save,
    ws_central_host_clear,
    ws_ecosystems,
    ws_ecosystem_action,
    ws_esphome_action,
    ws_sgcc_status,
    ws_sgcc_save,
    ws_sgcc_sync,
    ws_haier_probe,
    ws_haier_save,
    ws_customizes_get,
    ws_customizes_search,
    ws_customizes_set,
    ws_migration_scan,
    ws_migration_backups,
    ws_migration_backup,
    ws_migration_apply,
    ws_migration_restore,
    ws_migration_export,
    ws_migration_delete,
    ws_migration_import,
    ws_migrate_switch_as_x,
    ws_router_wan_status,
    ws_router_wan_adopt,
    ws_hasslife_test_login,
    ws_hasslife_status,
    *AI_COMMANDS,
    *XIAOAI_COMMANDS,
    *CSG_COMMANDS,
    *BRIDGE_COMMANDS,
    *SMARTCORE_COMMANDS,
)


@callback
def async_register_commands(hass: HomeAssistant) -> None:
    data = hass.data.setdefault(DOMAIN, {})
    if data.get("ws_registered"):
        return
    for cmd in COMMANDS:
        websocket_api.async_register_command(hass, cmd)
    data["ws_registered"] = True
