"""Shared helper for marking UniHome primary entities with a stable HA label."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOG = logging.getLogger(__name__)

PRIMARY_LABEL_ID = "unihome_primary"
PRIMARY_LABEL_NAME = "UniHome Primary"
PRIMARY_LABEL_DESCRIPTION = "Primary entity declared by the UniHome integration"


def ensure_primary_label(hass: HomeAssistant, entity_id: str) -> None:
    """Create the label when needed and attach it to one entity registry entry."""
    try:
        from homeassistant.helpers import entity_registry as er
        from homeassistant.helpers import label_registry as lr

        ent_reg = er.async_get(hass)
        entry = ent_reg.async_get(entity_id)
        if entry is None:
            return
        lreg = lr.async_get(hass)
        if lreg.async_get_label(PRIMARY_LABEL_ID) is None:
            lreg.async_create(
                PRIMARY_LABEL_NAME,
                icon="mdi:star",
                description=PRIMARY_LABEL_DESCRIPTION,
            )
        labels = set(entry.labels or ())
        if PRIMARY_LABEL_ID not in labels:
            labels.add(PRIMARY_LABEL_ID)
            ent_reg.async_update_entity(entity_id, labels=labels)
    except Exception:
        _LOG.debug(
            "cannot tag UniHome primary entity %s", entity_id, exc_info=True
        )
