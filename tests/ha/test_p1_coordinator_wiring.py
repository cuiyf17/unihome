"""Coordinator wiring tests for P1-4 (expose_as_light) and P1-5 (router_wan WS/diag)."""
from __future__ import annotations

import copy
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_ROOT / "tests" / "ha" / "stubs"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from custom_components.unihome import diagnostics, runtime as rt_mod, ws as ws_pkg  # noqa: E402
from custom_components.unihome.const import DEFAULT_OPTIONS, DOMAIN  # noqa: E402
from unihome.core.entities import EntityDesc, Platform, PropRef  # noqa: E402


def test_p1_defaults_and_ws_registration() -> None:
    assert DEFAULT_OPTIONS["router_wan"]["enabled"] is False
    cmd_names = {getattr(c, "_ws_command", None) or c.__name__ for c in ws_pkg.COMMANDS}
    assert {
        "unihome/migrate_switch_as_x",
        "unihome/router_wan_status",
        "unihome/router_wan_adopt",
    }.issubset(cmd_names)


@pytest.mark.asyncio
async def test_switch_expose_as_light_display_and_rebuild_diff() -> None:
    desc = EntityDesc(
        platform=Platform.SWITCH,
        key="switch_2_1",
        name="Bathroom Light",
        siid=2,
        primary=True,
        props={"on": PropRef(2, 1)},
    )
    did = "dev_sw"
    uid = f"{did}_{desc.key}"

    rt = rt_mod.UniHomeRuntime.__new__(rt_mod.UniHomeRuntime)
    rt.hass = None
    rt.entry = SimpleNamespace(options={"display": {uid: {"expose_as_light": True, "invert": True}}})
    rt.manager = SimpleNamespace(descs={did: [desc]}, objects={}, forget=lambda _did: [], async_add_device=AsyncMock(return_value=1))

    row = rt.display_row(did, desc)
    assert row == {"expose_as_light": True, "invert": True}

    out = rt.apply_display(did, [desc])
    assert len(out) == 1 and out[0] is not desc
    assert out[0].options["expose_as_light"] is True
    assert out[0].options["invert"] is True
    assert not (desc.options or {})

    # Rebuilding after toggling expose_as_light forgets old platform ("switch") in entity registry.
    light_desc = copy.copy(desc)
    light_desc.options = {"expose_as_light": True}
    rt.manager.descs = {did: [desc]}

    async def _add_light(_did: str) -> int:
        rt.manager.descs[_did] = [light_desc]
        return 1

    rt.manager.async_add_device = _add_light
    forgotten: list[tuple[str, dict[str, str]]] = []
    rt._forget_registry = lambda d, g: forgotten.append((d, g))  # type: ignore[method-assign]

    await rt._rebuild_entities(did)
    assert forgotten == [(did, {"switch_2_1": "switch"})]


def test_router_wan_stays_dormant_when_disabled_and_diag_redacts() -> None:
    rt = rt_mod.UniHomeRuntime.__new__(rt_mod.UniHomeRuntime)
    rt._stopped = False
    rt.hass = object()
    rt._router_wan = None
    rt.entry = SimpleNamespace(options={"router_wan": {"enabled": False, "host": "192.168.1.1"}})
    assert rt.attached_router_wan is None

    redacted = diagnostics.redact(
        {
            "entry": {
                "options": {
                    "ai_api_key": "sk-secret-key",
                }
            },
            "domain": DOMAIN,
        }
    )
    assert redacted["entry"]["options"]["ai_api_key"] == diagnostics.REDACTED


@pytest.mark.asyncio
async def test_router_wan_post_setup_hooks_instantiate_entities() -> None:
    from tests.ha.test_router_wan import _ensure_router_wan_ha_stubs

    _ensure_router_wan_ha_stubs()
    from custom_components.unihome import binary_sensor as bs_mod, sensor as sensor_mod

    coord = SimpleNamespace(
        device_key="192.168.1.202",
        data={"connected": True, "external_ip": "1.2.3.4", "uptime_s": 100, "bytes_received": 10, "bytes_sent": 20},
        device_info={},
        async_add_listener=lambda *a, **kw: (lambda: None),
    )
    rt = SimpleNamespace(async_ensure_router_wan=AsyncMock(return_value=coord))
    entry = SimpleNamespace(
        options={"router_wan": {"enabled": True, "host": "192.168.1.202"}},
        runtime_data=rt,
    )

    added_sensors: list[object] = []
    added_bins: list[object] = []
    await sensor_mod._post_setup_sensors(object(), entry, added_sensors.extend)
    await bs_mod._post_setup_router_wan(object(), entry, added_bins.extend)

    assert len(added_bins) == 1
    assert added_bins[0].unique_id == "router_wan_192.168.1.202_wan_status"
    assert len(added_sensors) == 4
    assert {s.unique_id for s in added_sensors} == {
        "router_wan_192.168.1.202_external_ip",
        "router_wan_192.168.1.202_uptime",
        "router_wan_192.168.1.202_bytes_received",
        "router_wan_192.168.1.202_bytes_sent",
    }
