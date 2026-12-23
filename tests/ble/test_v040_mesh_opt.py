# ruff: noqa: E402, F401, F811, F821, F822
"""Regression tests for v0.4.0 BLE, ESPHome Mesh, and Router SSH Proxy optimizations."""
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
import json
import struct
import threading
import time
from types import SimpleNamespace

import pytest

from unihome.ble import ad, mesh as meshmod
from unihome.ble.adapter import BleAdapter, MeshNode
from unihome.ble.router_ssh_proxy import (
    _ROUTER_STREAM_LUA,
    _ROUTER_TAP_LUA,
    TAP_VERSION,
    RouterBleProxyClient,
    RouterBleProxyConfig,
    _build_ensure_tap_sh,
    _build_stream_sh,
)
from unihome.ble.sources import (
    ATC_PVVX_UUID128,
    QINGPING_UUID128,
    SWITCHBOT_UUID128,
    BleakSource,
    HaBluetoothSource,
)
from unihome.core.bus import AVAILABILITY, PROP, AvailEvent, EventBus
from unihome.core.types import PropKey, PropValue, TransportKind
from unihome.transports.base import NotSupported
from unihome.transports.esphome_mesh import pool as poolmod
from unihome.transports.esphome_mesh.pool import (
    ActiveGattSession,
    DeviceProxyAffinity,
    EspHomeProxyPool,
    ProxyCandidate,
)
from unihome.transports.esphome_mesh.state import (
    SEQ_BLOCK_RESERVE,
    MeshDeviceSpec,
    MeshStateStore,
)
from unihome.transports.esphome_mesh.transport import (
    EspHomeMeshTransport,
    create_transport,
)
_load_split_part('_test_v040_mesh_opt_part_1', globals())
_load_split_part('_test_v040_mesh_opt_part_2', globals())


# ---- 6. router_ssh_proxy.py Lua filter, buffering & single SSH -------------


def _lua_ad_is_relevant_sim(ad_bytes: bytes) -> bool:
    """Exact Python mirror of _ROUTER_TAP_LUA ad_is_relevant() for unit verification."""
    n = len(ad_bytes)
    pos = 3 if n >= 3 and ad_bytes[0] == 2 and ad_bytes[1] == 0x01 else 0
    while pos < n:
        ln = ad_bytes[pos]
        pos += 1
        if ln == 0 or pos + ln > n:
            break
        ad_type = ad_bytes[pos]
        if ad_type in (0x2A, 0x2B):
            if ln >= 2:
                return True
        elif ad_type == 0x16:
            if ln >= 3:
                u16 = ad_bytes[pos + 1] | (ad_bytes[pos + 2] << 8)
                if u16 in (0xFE95, 0xFCD2, 0x1827, 0x1828, 0xFDCD, 0x181A, 0xFD3D, 0x181C, 0x181E):
                    return True
        elif ad_type == 0xFF:
            if ln >= 3 and (ad_bytes[pos + 1] | (ad_bytes[pos + 2] << 8)) == 0x0969:
                return True
        elif ad_type in (0x02, 0x03):
            end = pos + ln
            for idx in range(pos + 1, end - 1, 2):
                if (ad_bytes[idx] | (ad_bytes[idx + 1] << 8)) in (0x1827, 0x1828, 0xFE95):
                    return True
        pos += ln
    return False


@pytest.mark.asyncio
async def test_router_ssh_proxy_lua_filter_buffer_cap_and_single_ssh() -> None:
    # Verify Lua scripts contain expected filter, 64KB cap, 250ms poll & backpressure constructs
    assert "extract_hci_adv" in _ROUTER_TAP_LUA
    assert "0xFE95" in _ROUTER_TAP_LUA and "0xFCD2" in _ROUTER_TAP_LUA
    assert "0xFDCD" in _ROUTER_TAP_LUA and "0x181A" in _ROUTER_TAP_LUA and "0xFD3D" in _ROUTER_TAP_LUA
    assert "0x0969" in _ROUTER_TAP_LUA
    assert "p.poll(fds, 250)" in _ROUTER_TAP_LUA
    assert "fds[uart].events.IN = (to_pty.len < 65536)" in _ROUTER_TAP_LUA
    assert "OUT_CAP = 65536" in _ROUTER_STREAM_LUA
    assert 'arg[2] and ("TAP_READY " .. arg[2] .. "\\n") or "TAP_READY_STREAM\\n"' in _ROUTER_STREAM_LUA
    stream_sh = _build_stream_sh()
    assert len(stream_sh.encode("utf-8")) < 8192
    assert f"TAP_VER={TAP_VERSION}" in stream_sh and "TAP_NOT_READY" in stream_sh
    assert "TAP_READY" in _build_ensure_tap_sh()

    # Apple 4C00 dropped; FE95 / 2A / FCD2 / SwitchBot 0969 pass
    apple_ad = b"\x02\x01\x06\x05\xff\x4c\x00\x02\x15"
    fe95_ad = b"\x02\x01\x06\x05\x16\x95\xfe\x10\x20"
    mesh_2a_ad = b"\x0f\x2a" + b"\x68" + b"\x01" * 13
    fcd2_ad = b"\x05\x16\xd2\xfc\x40\x02"
    sb_ff_ad = b"\x05\xff\x69\x09\x01\x02"

    assert _lua_ad_is_relevant_sim(apple_ad) is False
    assert _lua_ad_is_relevant_sim(fe95_ad) is True
    assert _lua_ad_is_relevant_sim(mesh_2a_ad) is True
    assert _lua_ad_is_relevant_sim(fcd2_ad) is True
    assert _lua_ad_is_relevant_sim(sb_ff_ad) is True

    # Single SSH spawn_fn (no separate _ensure_tap_oneshot) and cancelled err_task is awaited cleanly
    spawns: list[list[str]] = []

    class _FakeStderr:
        async def read(self, _n: int) -> bytes:
            await asyncio.sleep(10)
            return b""

    class _FakeProc:
        def __init__(self) -> None:
            self.stdout = asyncio.StreamReader()
            self.stdout.feed_data(b"TAP_READY reused=1 pid=10 miio_bt=20\n")
            self.stderr = _FakeStderr()
            self.returncode = None

        def terminate(self) -> None:
            self.returncode = 0
            self.stdout.feed_eof()

        def kill(self) -> None:
            self.returncode = -9
            self.stdout.feed_eof()

        async def wait(self) -> int:
            return 0

    async def _fake_spawn(argv, _env):
        spawns.append(list(argv))
        return _FakeProc()

    cli = RouterBleProxyClient(RouterBleProxyConfig(host="10.0.0.38"), lambda _a, _p: None, spawn_fn=_fake_spawn)
    cli.start()
    await asyncio.sleep(0.05)
    assert cli.connected is True
    assert len(spawns) == 1
    assert len(spawns[0][-1].encode("utf-8")) < 8192
    await cli.stop(restore_router=False)

    # Legacy RSA fallback + TAP_NOT_READY -> _ensure_tap_oneshot() -> stream reconnect
    rsa_spawns: list[list[str]] = []
    ensured_calls = 0

    class _NegotiateProc:
        def __init__(self, stdout_lines: bytes, stderr_bytes: bytes = b"") -> None:
            self.stdout = asyncio.StreamReader()
            self.stdout.feed_data(stdout_lines)
            if not stderr_bytes:
                pass
            self.stderr = _FakeStderr()
            if stderr_bytes:
                buf = [stderr_bytes]

                async def _read_err(_n: int) -> bytes:
                    out, buf[0] = buf[0], b""
                    return out

                self.stderr.read = _read_err  # type: ignore[method-assign]
            self.returncode = None
            if not stdout_lines:
                self.stdout.feed_eof()

        def terminate(self) -> None:
            self.returncode = 0
            self.stdout.feed_eof()

        def kill(self) -> None:
            self.returncode = -9
            self.stdout.feed_eof()

        async def wait(self) -> int:
            return 0

    async def _negotiate_spawn(argv, _env):
        rsa_spawns.append(list(argv))
        idx = len(rsa_spawns)
        if idx == 1:
            return _NegotiateProc(b"", b"no matching host key type found. Their offer: ssh-rsa\r\n")
        if idx == 2:
            return _NegotiateProc(b"TAP_NOT_READY\n")
        return _NegotiateProc(b"TAP_READY reused=1 pid=10 miio_bt=20\n")

    cli2 = RouterBleProxyClient(RouterBleProxyConfig(host="10.0.0.38"), lambda _a, _p: None, spawn_fn=_negotiate_spawn)

    async def _fake_ensure() -> None:
        nonlocal ensured_calls
        ensured_calls += 1

    cli2._ensure_tap_oneshot = _fake_ensure  # type: ignore[method-assign]
    cli2.start()
    await asyncio.sleep(0.08)
    assert cli2.connected is True
    assert cli2._legacy_rsa is True
    assert ensured_calls == 1
    assert len(rsa_spawns) == 3
    assert "HostKeyAlgorithms=+ssh-rsa" not in rsa_spawns[0]
    assert "HostKeyAlgorithms=+ssh-rsa" in rsa_spawns[1]
    assert "HostKeyAlgorithms=+ssh-rsa" in rsa_spawns[2]
    await cli2.stop(restore_router=False)


def test_mesh_decoder_ingest_beacon_clears_net_dedup_on_iv_bump(monkeypatch) -> None:
    import unihome.ble.mesh as bm

    dec = bm.MeshDecoder(net_key=bytes.fromhex("11" * 16), app_key=bytes.fromhex("22" * 16), iv_index=5)
    dec._raw_pdu_dedup[b"\x01" * 14] = (0x0010, 4)
    dec._net_dedup[(5, 1, 0x0010, b"x")] = None
    monkeypatch.setattr(bm, "verify_secure_beacon", lambda *_a, **_k: {"iv_index": 6, "iv_update": False})
    info = dec.ingest_beacon(b"\x00" * 22)
    assert info is not None and dec.iv_index == 6
    assert not dec._raw_pdu_dedup
    assert not dec._net_dedup


@pytest.mark.asyncio
async def test_seq_write_failure_does_not_advance_watermark_and_flush_retries(tmp_path, monkeypatch) -> None:
    import unihome.transports.esphome_mesh.state as st_mod
    from unihome.transports.esphome_mesh.state import MeshSeqUnavailableError

    state_file = tmp_path / "mesh_state.json"
    seed = MeshStateStore(state_file, net_key=NET_KEY, app_key=APP_KEY, seq=100)
    seed.save(fsync=True)
    assert json.loads(state_file.read_text(encoding="utf-8"))["seq"] == 100

    store = MeshStateStore(state_file, net_key=NET_KEY, app_key=APP_KEY)
    assert store.seq == 100
    assert store._persisted_seq == 100
    assert store._reserved_seq == 100

    fail_write = [True]
    orig_write = st_mod._atomic_write_bytes

    def _flaky_write(path, raw, *, mode=0o600, fsync=True):
        if fail_write[0] and path == state_file:
            raise OSError("simulated disk full")
        return orig_write(path, raw, mode=mode, fsync=fsync)

    monkeypatch.setattr(st_mod, "_atomic_write_bytes", _flaky_write)

    # Sustained failure while segment bound is exhausted MUST pause allocation and never issue unpersisted SEQ.
    with pytest.raises(MeshSeqUnavailableError):
        store.next_seq(1)
    await asyncio.sleep(0.05)

    assert json.loads(state_file.read_text(encoding="utf-8"))["seq"] == 100
    assert store.seq == 100
    assert store._persisted_seq == 100
    assert store._reserved_seq == 100
    assert store._seq_dirty is True
    assert store.seq_available is False
    assert "simulated disk full" in store.seq_unavailable_reason

    # Immediate flush() after failure must retry and persist the reserved block, resuming allocation.
    fail_write[0] = False
    await store.flush(fsync=True)

    assert json.loads(state_file.read_text(encoding="utf-8"))["seq"] == 100 + 1 + SEQ_BLOCK_RESERVE
    assert store._persisted_seq == 100 + 1 + SEQ_BLOCK_RESERVE
    assert store._reserved_seq == 100 + 1 + SEQ_BLOCK_RESERVE
    assert store._seq_dirty is False
    assert store.seq_available is True
    assert store.next_seq(1) == 100
    assert store.seq == 101

    # Another allocation larger than remaining segment while writes fail pauses safely without advancing watermarks.
    fail_write[0] = True
    with pytest.raises(MeshSeqUnavailableError):
        store.next_seq(4100)
    await asyncio.sleep(0.05)
    assert json.loads(state_file.read_text(encoding="utf-8"))["seq"] == 100 + 1 + SEQ_BLOCK_RESERVE
    assert store._reserved_seq == 100 + 1 + SEQ_BLOCK_RESERVE
    assert store._seq_dirty is True
    fail_write[0] = False
    await store.flush(fsync=True)
    assert json.loads(state_file.read_text(encoding="utf-8"))["seq"] == 101 + 4100 + SEQ_BLOCK_RESERVE
    assert store._seq_dirty is False
    assert store.next_seq(1) == 101


@pytest.mark.asyncio
async def test_meta_and_seq_files_are_separated_to_reduce_disk_wear(tmp_path, monkeypatch) -> None:
    import unihome.transports.esphome_mesh.state as st_mod
    from unihome.transports.esphome_mesh.state import MeshDeviceSpec, MeshRule

    state_file = tmp_path / "mesh_state.json"
    store = MeshStateStore(
        state_file,
        net_key=NET_KEY,
        app_key=APP_KEY,
        seq=500,
        devices={"d1": MeshDeviceSpec(did="d1", mac=MAC1, pri_address=0x0010)},
    )
    await store.flush(fsync=True)
    assert state_file.exists()
    assert store.meta_path is not None and store.meta_path.exists()

    writes: list[tuple[str, bool]] = []
    orig_write = st_mod._atomic_write_bytes

    def _rec_write(path, raw, *, mode=0o600, fsync=True):
        writes.append((path.name, bool(fsync)))
        return orig_write(path, raw, mode=mode, fsync=fsync)

    monkeypatch.setattr(st_mod, "_atomic_write_bytes", _rec_write)

    # Updating proxy health seeds, runtime stats, and learned rules only writes .meta.json (fsync=False)
    assert store.update_proxy_health_seeds({"p1": {"rtt_ms": 12.5, "ema_rssi": -55.0, "success_rate": 0.99}}, schedule=False)
    assert store.update_runtime_stats({"tx_ok": 42}, schedule=False)
    store.record_learned_rule("d1", MeshRule(siid=2, piid=1, fmt="bool", notify="C5"))
    # Jitter within epsilon is ignored cleanly
    assert store.update_proxy_health_seeds({"p1": {"rtt_ms": 13.0, "ema_rssi": -55.5, "success_rate": 0.99}}, schedule=False) is False
    await store.flush(fsync=True)

    assert writes
    assert all(name == store.meta_path.name and fsync is False for name, fsync in writes)

    reloaded = MeshStateStore(state_file, net_key=NET_KEY, app_key=APP_KEY)
    assert reloaded.seq == 500
    assert reloaded.proxy_health_seeds["p1"]["rtt_ms"] == 12.5
    assert reloaded.runtime_stats == {"tx_ok": 42}
    assert (2, 1) in reloaded.devices["d1"].learned_rules
