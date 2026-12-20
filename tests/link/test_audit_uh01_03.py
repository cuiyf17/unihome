"""Regression tests for UniHome audit items UH-01, UH-02, UH-03."""
from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from unihome.core.bus import EventBus
from unihome.core.types import DeviceInfo, PropKey, PropValue, TransportKind
from unihome.transports.base import TransportError
from unihome.transports.xiaomihub.link import codec as C
from unihome.transports.xiaomihub.link.client import LinkError
from unihome.transports.xiaomihub.link.config import LinkConfig
from unihome.transports.xiaomihub.link.transport import LinkedXiaomiHubTransport


def _make_linked() -> LinkedXiaomiHubTransport:
    tr = LinkedXiaomiHubTransport(EventBus(), link=LinkConfig())
    tr._active = "link"
    tr._devs = {
        "blt.3.test": DeviceInfo(
            did="blt.3.test",
            model="miaomiaoce.sensor_ht.t2",
            name="T",
            protocol="ble",
            extra={"ref": 1, "writable": True},
        )
    }
    tr._did_by_ref = {1: "blt.3.test"}
    return tr


def test_uh01_snapshot_clears_stale_cache() -> None:
    tr = _make_linked()
    tr._cache_set("blt.3.test", 2, 1, 25.0, 1.0)
    tr._virtual_cache_keys.add(("blt.3.test", 2, 2))
    tr._apply_snapshot({
        "bridge_online": True,
        "devices": [],
        "props": [],
    })
    assert ("blt.3.test", 2, 1) not in tr._cache
    assert ("blt.3.test", 2, 2) not in tr._virtual_cache_keys


@pytest.mark.asyncio
async def test_uh02_virtual_prop_served_from_cache() -> None:
    tr = _make_linked()
    tr._virtual_cache_keys.add(("blt.3.test", 2, 1))
    tr._cache_set("blt.3.test", 2, 1, 22.5, 10.0)
    fake_client = AsyncMock()
    fake_client.request = AsyncMock(return_value=[[42, 0]])
    tr._link = lambda: fake_client  # type: ignore[method-assign]

    res = await tr.get_props([PropKey("blt.3.test", 2, 1), PropKey("blt.3.test", 2, 2)])
    assert res[0].value == 22.5
    assert res[0].code == 0
    assert res[1].value == 42
    assert res[1].code == 0
    fake_client.request.assert_awaited_once()
    call_args = fake_client.request.call_args[0]
    assert call_args[0] == C.GET
    assert call_args[1] == [["blt.3.test", 2, 2]]


@pytest.mark.asyncio
async def test_uh03_set_timeout_does_not_fallback_to_mqtt() -> None:
    tr = _make_linked()
    fb = AsyncMock()
    fb.set_props = AsyncMock(return_value=[])
    tr._fallback_or_raise = lambda _exc=None: fb  # type: ignore[method-assign]
    fake_client = AsyncMock()
    err = LinkError("request timeout")
    err.__cause__ = TimeoutError()
    fake_client.request = AsyncMock(side_effect=err)
    tr._link = lambda: fake_client  # type: ignore[method-assign]

    with pytest.raises(TransportError, match="timeout"):
        await tr.set_props([PropValue(PropKey("blt.3.test", 2, 1), True, 0, 0.0, TransportKind.XIAOMIHUB)])
    fb.set_props.assert_not_awaited()
