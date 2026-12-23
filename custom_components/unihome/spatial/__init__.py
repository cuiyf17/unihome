"""Home Assistant Spatial Radar & Unified Floorplan integration package."""
from __future__ import annotations

from .manager import SpatialRadarManager, get_spatial_manager

__all__ = [
    "SpatialRadarManager",
    "get_spatial_manager",
]
