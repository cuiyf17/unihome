"""Helpers for UniHome feature flags and the ``unihome_primary`` entity label."""
from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

PRIMARY_LABEL = "unihome_primary"
PRIMARY_LABEL_NAME = "UniHome Primary"

_LOG = logging.getLogger(__name__)


def feature_enabled(rt: Any, flag: str) -> bool:
    """Return True when ``rt.option('features')[flag]`` is truthy."""
    opt_fn = getattr(rt, "option", None)
    if not callable(opt_fn):
        return False
    try:
        features = opt_fn("features")
    except Exception:
        return False
    return isinstance(features, Mapping) and bool(features.get(flag))


def ensure_primary_label(hass: Any) -> str | None:
    """Ensure ``unihome_primary`` exists in HA's label registry; safe no-op if unavailable."""
    if hass is None:
        return None
    try:
        from homeassistant.helpers import label_registry as lr

        lreg = lr.async_get(hass)
        if lreg is None:
            return None
        get_label = getattr(lreg, "async_get_label", None)
        if callable(get_label):
            existing = get_label(PRIMARY_LABEL)
            if existing is not None:
                return str(getattr(existing, "label_id", PRIMARY_LABEL))
        get_by_name = getattr(lreg, "async_get_label_by_name", None)
        if callable(get_by_name):
            existing = get_by_name(PRIMARY_LABEL_NAME)
            if existing is not None:
                return str(getattr(existing, "label_id", PRIMARY_LABEL))
        labels_map = getattr(lreg, "labels", None)
        if isinstance(labels_map, Mapping):
            if PRIMARY_LABEL in labels_map:
                return PRIMARY_LABEL
            for lid, entry in labels_map.items():
                name = str(getattr(entry, "name", "") or "").strip().lower()
                if name in (PRIMARY_LABEL, PRIMARY_LABEL_NAME.lower()):
                    return str(lid)
        create = getattr(lreg, "async_create", None)
        if callable(create):
            created = create(
                PRIMARY_LABEL_NAME,
                description="Primary control entity managed by UniHome",
            )
            return str(getattr(created, "label_id", PRIMARY_LABEL))
        return None
    except Exception:
        _LOG.debug("ensure_primary_label skipped", exc_info=True)
        return None


def apply_primary_label(hass: Any, entity_id: str | None) -> bool:
    """Tag *entity_id* with ``unihome_primary`` in HA's entity registry; safe no-op if absent."""
    if hass is None or not entity_id:
        return False
    try:
        from homeassistant.helpers import entity_registry as er

        ereg = er.async_get(hass)
        if ereg is None:
            return False
        get_ent = getattr(ereg, "async_get", None)
        upd_ent = getattr(ereg, "async_update_entity", None)
        if not callable(get_ent) or not callable(upd_ent):
            return False
        entry = get_ent(entity_id)
        if entry is None:
            return False
        label_id = ensure_primary_label(hass) or PRIMARY_LABEL
        existing_labels = set(getattr(entry, "labels", None) or ())
        if label_id in existing_labels:
            return False
        existing_labels.add(label_id)
        upd_ent(entity_id, labels=existing_labels)
        return True
    except Exception:
        _LOG.debug("apply_primary_label skipped for %s", entity_id, exc_info=True)
        return False


__all__ = [
    "PRIMARY_LABEL",
    "PRIMARY_LABEL_NAME",
    "apply_primary_label",
    "ensure_primary_label",
    "feature_enabled",
]
