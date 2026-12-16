"""Coordinator wiring tests for P1-4 (expose_as_light), P1-5 (router_wan WS/diag), and P1-6 (hasslife)."""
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
    assert DEFAULT_OPTIONS["hasslife"]["enabled"] is False
    cmd_names = {getattr(c, "_ws_command", None) or c.__name__ for c in ws_pkg.COMMANDS}
    assert {
        "unihome/migrate_switch_as_x",
        "unihome/router_wan_status",
        "unihome/router_wan_adopt",
        "unihome/hasslife_test_login",
        "unihome/hasslife_status",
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


@pytest.mark.asyncio
async def test_hasslife_stays_dormant_when_disabled_and_diag_redacts() -> None:
    rt = rt_mod.UniHomeRuntime.__new__(rt_mod.UniHomeRuntime)
    rt._stopped = False
    rt.hass = object()
    rt._hasslife = None
    rt.entry = SimpleNamespace(options={"hasslife": {"enabled": False, "username": "u", "password": "secret"}})

    await rt.async_sync_hasslife()
    assert rt.attached_hasslife is None

    redacted = diagnostics.redact(
        {
            "entry": {
                "options": {
                    "hasslife": {
                        "enabled": False,
                        "username": "alice",
                        "password": "my_raw_password",
                        "password_sha1": "0123456789abcdef",
                    }
                }
            },
            "domain": DOMAIN,
        }
    )
    hl = redacted["entry"]["options"]["hasslife"]
    assert hl["password"] == diagnostics.REDACTED
    assert hl["password_sha1"] == diagnostics.REDACTED
    assert hl["username"] == "alice"
