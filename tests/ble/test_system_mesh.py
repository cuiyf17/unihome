"""Synthetic metadata and lifecycle checks, no radios, no control packets."""

import pytest
from tests.ble.test_esphome_mesh_integration import APP, NET, MAC1
from unihome.core.bus import EventBus
from unihome.ble.mesh import MeshMessage
from unihome.transports.esphome_mesh.transport import EspHomeMeshTransport
from unihome.transports.esphome_mesh.state import MeshStateStore, MeshDeviceSpec, MeshRule


def build_store(tmp_path, n):
    p = tmp_path / "synthetic.json"
    devices = {}
    for i in range(n):
        did = str(800000000 + i)
        devices[did] = MeshDeviceSpec(
            did=did,
            mac=f"{i + 1:012x}",
            pri_address=i + 1,
            model="fake.light.demo",
            category="light",
            learned_proto="sig",
            learned_rules={
                (2, j): MeshRule(2, j, "bool" if j == 1 else "uint16", notify=op)
                for j, op in enumerate(["8204", "824E", "8260"], 1)
            },
        )
    s = MeshStateStore(p, devices=devices)
    s.save(fsync=True)
    s.save_meta()
    return s


@pytest.mark.parametrize("n", [100, 500, 800])
def test_own_metadata_roundtrip(tmp_path, n):
    s = build_store(tmp_path, n)
    read = MeshStateStore(s.path)
    n_rules = sum(len(d.learned_rules) for d in read.devices.values())
    print(
        "mesh metadata",
        n,
        s.meta_path.stat().st_size,
        "bytes",
        "loaded",
        len(read.devices),
        "rules",
        n_rules,
        "seq_corrupt",
        read.seq_corrupted,
    )
    assert n_rules == 3 * n


async def test_restart_needs_new_frame():
    d = "demo"
    state = MeshStateStore(
        net_key=NET,
        app_key=APP,
        devices={d: MeshDeviceSpec(did=d, mac=MAC1, pri_address=64, model="fake.switch.v1")},
    )
    tr = EspHomeMeshTransport(EventBus(), state)
    await tr.start()
    try:
        assert not tr.has_verified_push(d)
        tr._learn_from_message(
            MeshMessage(src=64, dst=state.unicast_address, kind="onoff", data={"on": True}),
            "offline",
        )
        assert tr.has_verified_push(d)
        await tr.stop()
        await tr.start()
        print(
            "restart no new frame",
            "verified",
            tr.has_verified_push(d),
            "online",
            tr.is_device_confirmed_online(d),
            "key",
            tr.has_pushed_key(d, 2, 1),
        )
        assert not tr.has_verified_push(d) and not tr.is_device_confirmed_online(d)
    finally:
        await tr.stop()


async def test_oversize_survives_seed_update(tmp_path):
    s = build_store(tmp_path, 500)
    before = s.meta_path.stat().st_size
    read = MeshStateStore(s.path)
    read.update_proxy_health_seeds({"proxy1": {"rtt_ms": 200}}, schedule=False)
    await read.flush()
    again = MeshStateStore(s.path)
    print(
        "health flush previous bytes",
        before,
        "current bytes",
        s.meta_path.stat().st_size,
        "devices",
        len(again.devices),
    )
    assert len(again.devices) == 500


async def test_mesh_health_write_volume(tmp_path, monkeypatch):
    from unihome.transports.esphome_mesh import state
    import json

    s = build_store(tmp_path, 100)
    writes = []
    actual = state._atomic_write_bytes

    def record(path, raw, **kwargs):
        actual(path, raw, **kwargs)
        writes.append((path, len(raw), kwargs["fsync"]))

    monkeypatch.setattr(state, "_atomic_write_bytes", record)
    for i in range(10):
        read = MeshStateStore(s.path)
        assert read.update_proxy_health_seeds(
            {"proxy1": {"rtt_ms": 50 + 200 * (i % 2)}}, schedule=False
        )
        await read.flush()
    assert all(p == s.meta_path and not fs for p, size, fs in writes)
    print(
        "10 changed RTT flushes",
        len(writes),
        "total metadata bytes",
        sum(w[1] for w in writes),
        "last keys",
        sorted(json.loads(s.meta_path.read_bytes())),
    )
    writes.clear()
    for _ in range(100):
        read.update_proxy_health_seeds({"proxy1": {"rtt_ms": 250}}, schedule=False)
        await read.flush()
    print("100 unchanged flushes", len(writes))
    assert not writes
