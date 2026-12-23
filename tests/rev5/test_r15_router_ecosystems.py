# ruff: noqa: E402, F401, F811, F821, F822
"""Regression tests for R15 Lane 3 (router, core hub/spec/values, platforms, AI, blocking I/O)."""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


import asyncio
from collections.abc import Mapping
import datetime as dt
import ssl
import sys
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_ROOT / "tests" / "ha" / "stubs"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tests.platforms.conftest import FAKE_PASSWORD, HUB_IP, FakeLanHub  # noqa: E402
from tests.router.fakes import FakeTransport  # noqa: E402
from tests.zhong1.fake_gateway import FakeGateway, FakeUnit  # noqa: E402
from unihome.ai.catalog import Catalog, build_catalog, device_from_spec  # noqa: E402
from unihome.ai.executor import Executor  # noqa: E402
from unihome.ai.rules import RuleBook, RuleEngine  # noqa: E402
from unihome.core.bus import AVAILABILITY, DEVICES, PROP, AvailEvent, DevicesEvent, EventBus  # noqa: E402
from unihome.core.customizes import store as customizes_store  # noqa: E402
from unihome.core.entities import Platform as EntityPlatform, build_entities  # noqa: E402
from unihome.core.hub import Hub  # noqa: E402
from unihome.core.spec import SpecLoader, parse_spec  # noqa: E402
from unihome.core.types import DeviceInfo, PropKey, PropValue, TransportKind as K  # noqa: E402
from unihome.core.values import SpecValueError, coerce_value  # noqa: E402
from unihome.platforms.aqara import AqaraLanConfig, AqaraLanTransport, LumiLanConverter  # noqa: E402
from unihome.platforms.aqara.catalog import build_catalog as build_aqara_catalog, lan_model_index  # noqa: E402
from unihome.platforms.esphome import EspHomeManager, EspHomeNodeSpec  # noqa: E402
from unihome.platforms.haier import (  # noqa: E402
    HaierLanClient,
    HaierLanConfig,
    HaierLanTransport,
    HaierPlatform,
)
from unihome.platforms.haier.profiles import LHPA200_PROFILE, profile_spec_doc  # noqa: E402
from unihome.platforms.haier.protocol import (  # noqa: E402
    MSG_HELLO,
    MSG_HELLO_ACK,
    MSG_SET_REQ,
    MSG_SET_RSP,
    MSG_STATUS_REQ,
    MSG_STATUS_RSP,
    decode_json_payload,
    pack_frame,
    unpack_frame,
)
from unihome.platforms.zhonghong import (  # noqa: E402
    ZhongHongConfig,
    ZhongHongTransport,
)
from unihome.platforms.zhonghong import converter as zh_conv  # noqa: E402
from unihome.platforms.zhonghong import protocol as zh_proto  # noqa: E402
from unihome.platforms.zhonghong.transport import CODE_NO_DATA  # noqa: E402
from unihome.router import RouterConfig, TransportRouter  # noqa: E402
_load_split_part('_test_r15_router_ecosystems_part_1', globals())
_load_split_part('_test_r15_router_ecosystems_part_2', globals())


async def test_blocking_io_offloads_ssl_and_diagnostics_and_mqtt(tmp_path: Path) -> None:
    # 1. ecosystems._http_get_probe uses ssl_util.get_default_context() when present
    from custom_components.unihome import ecosystems as eco

    fake_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ssl_mod = SimpleNamespace(get_default_context=lambda: fake_ctx)
    util_mod = SimpleNamespace(ssl=ssl_mod)
    got_ssl: list[Any] = []

    class _FakeWriter:
        def write(self, data: bytes) -> None:
            pass

        async def drain(self) -> None:
            pass

        def close(self) -> None:
            pass

        async def wait_closed(self) -> None:
            pass

    class _FakeReader:
        async def read(self, n: int) -> bytes:
            return b"HTTP/1.1 200 OK\r\n\r\nok"

    async def fake_open(host: str, port: int, *, ssl: Any = None):
        got_ssl.append(ssl)
        return _FakeReader(), _FakeWriter()

    with patch.dict(sys.modules, {"homeassistant.util": util_mod, "homeassistant.util.ssl": ssl_mod}), \
         patch("asyncio.open_connection", side_effect=fake_open):
        res = await eco._http_get_probe("https://example.local:8443/state")
        assert res["reachable"] is True and got_ssl == [fake_ctx]

    # 2. diagnostics skips executor I/O under .rodata, and offloads _customizes when fallback cache is cold
    from custom_components.unihome.diagnostics import async_get_device_diagnostics

    customizes_store.clear_shipped_cache()
    assert customizes_store._shipped.cache_info().currsize == 0
    exec_calls: list[Any] = []

    async def fake_exec(fn: Any, *args: Any) -> Any:
        exec_calls.append(fn)
        return fn(*args)

    spec = parse_spec({
        "type": "urn:miot-spec-v2:device:light:0000A001:x-y:1",
        "services": [],
    })
    info = DeviceInfo(did="1001", model="fake.light.v1", name="Lamp")
    rt = SimpleNamespace(
        hub=SimpleNamespace(
            device=lambda d: info if d == "1001" else None,
            spec_for=lambda d: spec,
            sources=lambda d: set(),
            spec_errors={},
            state=lambda d: {},
        ),
        manager=SimpleNamespace(by_device={}, entity_rows=lambda d: []),
        route=lambda d: {},
        path_metrics=lambda d: {},
    )
    hass = SimpleNamespace(async_add_executor_job=fake_exec)
    entry = SimpleNamespace(runtime_data=rt)
    dev = SimpleNamespace(identifiers={("unihome", "1001")})
    diag = await async_get_device_diagnostics(hass, entry, dev)
    assert len(exec_calls) == 0 and "customizes" in diag

    with patch.object(customizes_store, "_use_rodata", return_value=False):
        customizes_store.clear_shipped_cache()
        diag = await async_get_device_diagnostics(hass, entry, dev)
        assert len(exec_calls) == 1 and "customizes" in diag

    # 3. daemon/mqtt.py offloads _make_ssl via asyncio.to_thread
    from unihome.daemon.mqtt import MqttClient
    from unihome.net import mqtt as net_mqtt

    client = MqttClient("127.0.0.1", tls=True)
    threads_called: list[str] = []

    async def spy_to_thread(fn: Any, *args: Any, **kwargs: Any) -> Any:
        threads_called.append(fn.__name__)
        return fn(*args, **kwargs)

    async def noop_connect(self: Any) -> None:
        return None

    with patch("unihome.daemon.mqtt.asyncio.to_thread", side_effect=spy_to_thread), \
         patch.object(net_mqtt.MqttClient, "_connect_once", noop_connect):
        await client._connect_once()
    assert threads_called == ["_make_ssl"]
