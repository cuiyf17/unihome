from __future__ import annotations

import voluptuous as vol

DEVICE_TRIGGER_BASE_SCHEMA = vol.Schema(
    {
        vol.Required("platform"): "device",
        vol.Required("domain"): str,
        vol.Required("device_id"): str,
    },
    extra=vol.ALLOW_EXTRA,
)
