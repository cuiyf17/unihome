"""Ensure tests/tha3 can run standalone with Home Assistant test stubs when HA is absent."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

if importlib.util.find_spec("homeassistant") is None:
    _ha_stubs = str(Path(__file__).resolve().parents[1] / "ha" / "stubs")
    if _ha_stubs not in sys.path:
        sys.path.insert(0, _ha_stubs)
