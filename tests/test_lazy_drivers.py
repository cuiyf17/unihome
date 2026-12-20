"""Tests verifying zero-byte idle brand drivers & lazy optional subsystem loading."""
# ruff: noqa: E402

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

STUBS = Path(__file__).resolve().parent / "ha" / "stubs"
if str(STUBS) not in sys.path:
    sys.path.insert(0, str(STUBS))

from custom_components.unihome.driver_registry import (
    DRIVER_REGISTRY,
    async_get_driver,
    loaded_driver_keys,
    match_driver_fingerprint,
    unload_driver,
)

ROOT = Path(__file__).resolve().parent.parent
STUBS = ROOT / "tests" / "ha" / "stubs"


def test_cold_import_leaves_brand_drivers_unloaded() -> None:
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{STUBS}{os.pathsep}{ROOT}"
    code = (
        "import json, sys; "
        "import custom_components.unihome; "
        "from custom_components.unihome.driver_registry import loaded_driver_keys, dormant_driver_keys; "
        "print(json.dumps({'loaded': loaded_driver_keys(), 'dormant_n': len(dormant_driver_keys()), "
        "'tuya': 'unihome.platforms.tuya' in sys.modules, 'sgcc': 'custom_components.unihome.ecosystems.sgcc_hub' in sys.modules, "
        "'video': 'custom_components.unihome.video' in sys.modules}))"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=env, capture_output=True, text=True, check=True)
    import json

    res = json.loads(proc.stdout.strip().splitlines()[-1])
    assert res["loaded"] == []
    assert res["dormant_n"] == len(DRIVER_REGISTRY)
    assert res["tuya"] is False
    assert res["sgcc"] is False
    assert res["video"] is False


def test_fingerprint_and_async_driver_load_unload() -> None:
    assert match_driver_fingerprint(udp_port=6445) == "midea"
    assert match_driver_fingerprint(model="gree.ac.lan") == "gree"
    assert match_driver_fingerprint(mac="54:EF:44:11:22:33") == "aqara"
    assert match_driver_fingerprint(mdns_type="_hue._tcp.local.") == "hue"

    async def _run() -> None:
        mod = await async_get_driver(SimpleNamespace(), "zhonghong")
        assert mod is not None
        assert "zhonghong" in loaded_driver_keys()
        unload_driver("zhonghong")
        from custom_components.unihome.driver_registry import _LOADED_DRIVERS

        assert "zhonghong" not in _LOADED_DRIVERS
        assert "unihome.platforms.zhonghong" in sys.modules

    asyncio.run(_run())
