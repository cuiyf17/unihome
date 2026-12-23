# ruff: noqa: E402, F401, F811, F821, F822
"""Tests for Xiaomi BLE Mesh 1.0/2.0 Secure GATT 0xFE95 provisioner & 0x1827 discovery."""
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


import struct
import sys
from collections.abc import Callable
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest

import unihome.ble.mesh_provision as mp_mod
from unihome.ble.adapter import BleAdapter
from unihome.ble.mesh_provision import (
    CTRL_PROV_FAILED,
    CTRL_PROV_SUCCESS,
    CTRL_START_BIND,
    CTRL_START_REG,
    MI_CONTROL_UUID,
    MI_SECURE_AUTH_UUID,
    MI_SERVICE_UUID,
    RDT_ACK,
    RDT_ACK_LOST,
    RDT_ACK_READY,
    RDT_ACK_SINGLE,
    RDT_ACK_SUCCESS,
    RDT_CMD_SINGLE,
    RDT_TYPE_CLOUD_CERT,
    RDT_TYPE_DEV_CERT,
    RDT_TYPE_DEV_SIGN,
    RDT_TYPE_PROV_DATA,
    RDT_TYPE_PUBKEY,
    RDT_TYPE_SERVER_SIGN,
    TLV_APP_KEY,
    TLV_DEVICE_KEY,
    TLV_MODEL_BIND,
    TLV_NET_INFO,
    BleakGattSession,
    MibleRdtChannel,
    async_provision_mesh_secure,
    b64url_decode,
    b64url_encode,
    compose_provision_tlv,
    compute_provision_auth,
    decrypt_provision_data,
    derive_device_key,
    encrypt_provision_data,
    pack_model_bind_list,
    parse_provision_tlv,
    rdt_encode_ack,
    select_best_esphome_proxies,
    split_dev_mesh_pub,
)
from unihome.ble.mibeacon import FE95_UUID128, build_frame, parse_frame
from unihome.ble.sources import _CB_FILTER_UUID_STRS, BleakSource
from unihome.core.bus import EventBus
_load_split_part('_test_mesh_provision_part_1', globals())
_load_split_part('_test_mesh_provision_part_2', globals())


async def test_router_miio_cloud_rpc_accepts_non_dict_provision_done_result() -> None:
    import asyncio
    import json
    from unihome.ble.mesh_provision import RouterMiioCloudRpc
    from unihome.transports.central_mips.ssh_bridge import CentralSshConfig

    class _FakeWriter:
        def __init__(self, q: asyncio.Queue[bytes], responses: list[Any]) -> None:
            self._q = q
            self._responses = responses

        def is_closing(self) -> bool:
            return False

        def write(self, data: bytes) -> None:
            req = json.loads(data.decode("utf-8"))
            nxt = self._responses.pop(0)
            payload: dict[str, Any] = {"id": req["id"]}
            if isinstance(nxt, dict) and "__err__" in nxt:
                payload["error"] = nxt["__err__"]
            else:
                payload["result"] = nxt
            self._q.put_nowait((json.dumps(payload) + "\n").encode("utf-8"))

        async def drain(self) -> None:
            pass

        def write_eof(self) -> None:
            pass

    class _FakeReader:
        def __init__(self, q: asyncio.Queue[bytes]) -> None:
            self._q = q

        async def readline(self) -> bytes:
            return await self._q.get()

    responses: list[Any] = [
        ["ok"],
        "ok",
        0,
        None,
        {"__err__": {"code": -8, "message": "invalid auth"}},
    ]
    q: asyncio.Queue[bytes] = asyncio.Queue()
    proc = SimpleNamespace(
        returncode=None,
        stdin=_FakeWriter(q, responses),
        stdout=_FakeReader(q),
        stderr=None,
        terminate=lambda: None,
        kill=lambda: None,
    )

    async def _fake_wait() -> int:
        return 0

    proc.wait = _fake_wait

    rpc = RouterMiioCloudRpc(CentralSshConfig(host="198.51.100.2", user="root", password="x"))
    rpc._proc = proc  # inject in-memory subprocess bridge

    assert await rpc.call("_sync.ble_mesh_provision_done", {"result": 0}) == {"ok": True, "result": ["ok"]}
    assert await rpc.call("_sync.ble_mesh_provision_done", {"result": 0}) == {"ok": True, "result": "ok"}
    assert await rpc.call("_sync.ble_mesh_provision_done", {"result": 0}) == {"ok": True, "result": 0}

    with pytest.raises(RuntimeError, match="invalid result"):
        await rpc.call("_sync.ble_mesh_provision_done", {"result": 0})

    rpc._proc = proc
    with pytest.raises(RuntimeError, match="cloud error"):
        await rpc.call("_sync.ble_mesh_provision_done", {"result": 0})

    await rpc.close()


async def test_router_miio_cloud_rpc_cleans_askpass_on_spawn_error(tmp_path, monkeypatch) -> None:
    import asyncio

    from unihome.ble.mesh_provision import RouterMiioCloudRpc
    from unihome.transports.central_mips.ssh_bridge import CentralSshConfig

    monkeypatch.setenv("TMPDIR", str(tmp_path))

    async def _fail_spawn(*_a, **_kw):
        raise OSError("ssh missing")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fail_spawn)
    rpc = RouterMiioCloudRpc(CentralSshConfig(host="198.51.100.2", user="root", password="secret-pw"))
    with pytest.raises(OSError, match="ssh missing"):
        await rpc.call("_sync.ble_mesh_provision_done", {"result": 0})
    assert list(tmp_path.iterdir()) == []


async def test_esphome_gatt_session_overlapping_out_of_order_close_preserves_notify() -> None:
    import asyncio
    from unihome.ble.mesh_provision import MI_CONTROL_UUID, MI_SECURE_AUTH_UUID, MI_SERVICE_UUID, EspHomeGattSession

    orig_calls: list[tuple[str, int, int, bytes]] = []

    def _orig_notify(proxy_name: str, addr: int, handle: int, data: bytes) -> None:
        orig_calls.append((proxy_name, addr, handle, data))

    class _MultiClient:
        def __init__(self) -> None:
            self.connected = True
            self.connections_free = 3
            self.supports_remote_caching = False
            self._on_gatt_notify = _orig_notify

        async def ble_connect(self, _addr: int, **_kw: Any) -> int:
            return 247

        async def ble_get_services(self, _addr: int, **_kw: Any) -> list[Any]:
            return [
                SimpleNamespace(
                    uuid=MI_SERVICE_UUID,
                    characteristics=[
                        SimpleNamespace(uuid=MI_CONTROL_UUID, handle=0x0010, properties=0x08, descriptors=[]),
                        SimpleNamespace(uuid=MI_SECURE_AUTH_UUID, handle=0x0016, properties=0x04, descriptors=[]),
                    ],
                )
            ]

        async def ble_start_notify(self, *_a: Any, **_kw: Any) -> None:
            pass

        async def ble_disconnect(self, *_a: Any, **_kw: Any) -> None:
            pass

    client = _MultiClient()
    pool = SimpleNamespace(_clients={"p1": client}, _connect_lock=asyncio.Lock())
    mac_a = "AA:BB:CC:DD:EE:01"
    mac_b = "AA:BB:CC:DD:EE:02"
    sess_a = EspHomeGattSession(pool, "p1", mac_a)
    sess_b = EspHomeGattSession(pool, "p1", mac_b)

    await sess_a.connect()
    await sess_b.connect()
    a_rx: list[bytes] = []
    b_rx: list[bytes] = []
    await sess_a.start_notify(a_rx.append, lambda _d: None)
    await sess_b.start_notify(b_rx.append, lambda _d: None)

    # Close A BEFORE B — must not break B or proxy notify chain
    await sess_a.close()
    client._on_gatt_notify("p1", sess_b._addr_int, 0x0010, b"\x01\x02")
    client._on_gatt_notify("p1", 0x112233445566, 0x0020, b"\x99")
    assert b_rx == [b"\x01\x02"]
    assert orig_calls == [("p1", 0x112233445566, 0x0020, b"\x99")]

    # Close B — original _on_gatt_notify must be restored
    await sess_b.close()
    assert client._on_gatt_notify is _orig_notify
    client._on_gatt_notify("p1", 0x112233445566, 0x0020, b"\xaa")
    assert orig_calls[-1] == ("p1", 0x112233445566, 0x0020, b"\xaa")


async def test_router_miio_cloud_rpc_connect_lock_and_close_cleanup_on_cancel(tmp_path, monkeypatch) -> None:
    import asyncio
    import os
    import tempfile
    from unihome.ble.mesh_provision import RouterMiioCloudRpc
    from unihome.transports.central_mips.ssh_bridge import CentralSshConfig

    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    spawn_calls = 0

    class _SlowProc:
        def __init__(self) -> None:
            self.returncode = None
            self.stdin = SimpleNamespace(is_closing=lambda: False, write_eof=lambda: None)
            self.stdout = None
            self.stderr = None

        def terminate(self) -> None:
            self.returncode = 0

        def kill(self) -> None:
            self.returncode = -9

        async def wait(self) -> int:
            await asyncio.sleep(0.05)
            return 0

    async def _fake_exec(*_a: Any, **_kw: Any) -> _SlowProc:
        nonlocal spawn_calls
        spawn_calls += 1
        await asyncio.sleep(0.02)
        return _SlowProc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)
    rpc = RouterMiioCloudRpc(CentralSshConfig(host="198.51.100.2", user="root", password="secret-pw"))
    await asyncio.gather(rpc.connect(), rpc.connect())
    assert spawn_calls == 1
    ap = rpc._askpass_path
    assert ap is not None and os.path.exists(ap)

    close_task = asyncio.create_task(rpc.close())
    await asyncio.sleep(0.005)
    close_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await close_task
    assert not os.path.exists(ap) and not os.path.exists(ap + ".pw")

