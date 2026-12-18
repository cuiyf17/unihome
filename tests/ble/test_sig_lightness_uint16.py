"""Regression tests for SIG Mesh Lightness scaling on 1..65535 uint16 bulbs (yeelink.light.mbulb3)."""
from __future__ import annotations

import struct
from types import SimpleNamespace

from unihome.ble import adapter as adapter_mod, mesh as meshmod
from unihome.ble.adapter import BleAdapter, MeshNode
from unihome.core import bus as busmod
from unihome.stack import Stack, _format_map_from_spec, _range_map_from_spec
from unihome.transports.esphome_mesh.state import MeshDeviceSpec, MeshRule, MeshStateStore
from unihome.transports.esphome_mesh.transport import (
    EspHomeMeshTransport,
    _encode_set_access,
    _resolve_rule_target,
)

NET = bytes.fromhex("7dd7364cd842ad18c17c2b820c84c3d6")
APP = bytes.fromhex("63964771734fbd76e3b40519d1d94a48")


class _PropRec:
    def __init__(self, bus: busmod.EventBus) -> None:
        self.props: list[busmod.PropValue] = []
        bus.subscribe(busmod.PROP, self.props.append)


def _mesh_pdu(access: bytes, seq: int, src: int = 0x37) -> bytes:
    return meshmod.build_unsegmented_access_pdu(
        net_key=NET,
        app_key=APP,
        iv_index=0,
        seq=seq,
        src=src,
        dst=0x0001,
        access=access,
    )


def test_sig_lightness_scale_helpers() -> None:
    fmt16 = {(2, 2): "uint16"}
    rng65535 = {(2, 2): (1.0, 65535.0)}
    rng100 = {(2, 2): (1.0, 100.0)}
    rng1000 = {(2, 2): (1.0, 1000.0)}

    # 1..65535 (yeelink.light.mbulb3) preserves raw u16 including dim values <= 100
    assert meshmod.sig_lightness_to_miot(32768, fmt16, rng65535) == 32768
    assert meshmod.sig_lightness_to_miot(50, fmt16, rng65535) == 50
    assert meshmod.sig_lightness_to_miot(32768, fmt16, None) == 32768
    assert meshmod.miot_to_sig_lightness(32768, fmt16, rng65535) == 32768
    assert meshmod.miot_to_sig_lightness(50, fmt16, rng65535) == 50

    # Standard 1..100% bulb scales percentage <-> 1..65535 (even if uint16 with explicit max 100)
    assert meshmod.sig_lightness_to_miot(32768, {(2, 2): "uint8"}, None) == 50
    assert meshmod.sig_lightness_to_miot(32768, fmt16, rng100) == 50
    assert meshmod.miot_to_sig_lightness(50, fmt16, rng100) == 32768

    # Custom 1..1000 range
    assert meshmod.sig_lightness_to_miot(65535, fmt16, rng1000) == 1000
    assert meshmod.miot_to_sig_lightness(500, fmt16, rng1000) == 32768


def test_ble_adapter_publishes_raw_u16_for_mbulb3() -> None:
    bus = busmod.EventBus()
    rec = _PropRec(bus)
    adapter = BleAdapter(bus)
    node_u16 = MeshNode(
        did="1003233046",
        address=0x37,
        formats={(2, 2): "uint16", (2, 3): "uint32"},
        ele_num=2,
        category="light",
        prop_ranges={(2, 2): (1.0, 65535.0)},
    )
    node_pct = MeshNode(
        did="pct_lamp",
        address=0x40,
        formats={(2, 2): "uint8", (2, 3): "uint16"},
        ele_num=2,
        category="light",
    )
    adapter.set_mesh(meshmod.MeshDecoder(NET, APP, own_address=1), [node_u16, node_pct])

    assert adapter.ingest_mesh_pdu(_mesh_pdu(meshmod.OP_LIGHTNESS_STATUS + struct.pack("<H", 32768), 1, 0x37)) == 1
    assert adapter.ingest_mesh_pdu(_mesh_pdu(meshmod.OP_CTL_STATUS + struct.pack("<HH", 100, 4000), 2, 0x37)) == 2
    assert (
        adapter.ingest_mesh_pdu(meshmod.build_unsegmented_access_pdu(
            net_key=NET,
            app_key=APP,
            iv_index=0,
            seq=3,
            src=0x37,
            dst=0x0001,
            access=meshmod.OP_LIGHT_HSL_STATUS + struct.pack("<HHH", 12345, 0, 0),
        ))
        == 2
    )
    assert adapter.ingest_mesh_pdu(_mesh_pdu(meshmod.OP_LIGHTNESS_STATUS + struct.pack("<H", 32768), 4, 0x40)) == 1

    u16_bri = [p.value for p in rec.props if p.key.did == "1003233046" and p.key.piid == 2]
    pct_bri = [p.value for p in rec.props if p.key.did == "pct_lamp" and p.key.piid == 2]
    assert u16_bri == [32768, 100, 12345]
    assert pct_bri == [50]
    assert adapter_mod is not None


def test_esphome_mesh_preserves_uint16_and_encodes_raw_u16() -> None:
    bus = busmod.EventBus()
    adapter = BleAdapter(bus)
    state = MeshStateStore(net_key=NET, app_key=APP, iv_index=0, unicast_address=1)
    dev = MeshDeviceSpec(
        did="1003233046",
        mac="DC:ED:83:6D:33:34",
        pri_address=55,
        ele_num=2,
        pdid=1771,
        model="yeelink.light.mbulb3",
        category="light",
        learned_proto="sig",
        # Simulate stale uint8 learned rule while spec formats/ranges say 1..65535 uint16.
        learned_rules={(2, 2): MeshRule(siid=2, piid=2, fmt="uint8", index=0, notify="824E")},
        formats={(2, 2): "uint16", (2, 3): "uint32"},
        prop_ranges={(2, 2): (1.0, 65535.0)},
    )
    state.register_device(dev)
    tr = EspHomeMeshTransport(bus=bus, state=state, adapter=adapter)

    # _resolve_rule_target & _encode_set_access must ignore stale uint8 rule and keep raw 50 & 32768.
    _, notify, fmt, _ = _resolve_rule_target(dev, 2, 2, for_set=True)
    assert notify == "824E" and fmt == "uint16"
    _, access_mid, _ = _encode_set_access(dev, 2, 2, 32768, tid=1)
    _, access_dim, _ = _encode_set_access(dev, 2, 2, 50, tid=2)
    assert struct.unpack("<H", access_mid[2:4])[0] == 32768
    assert struct.unpack("<H", access_dim[2:4])[0] == 50

    # _learn_from_message heals stale uint8 rule to uint16 rather than clobbering formats[(2, 2)].
    msg = meshmod.MeshMessage(src=55, dst=1, kind="ctl", data={"lightness": 32768, "temperature": 4000})
    tr._learn_from_message(msg, "proxy1")
    assert dev.learned_rules[(2, 2)].fmt == "uint16"
    assert dev.formats[(2, 2)] == "uint16"

    # _extract_reply_value returns raw u16 instead of 1..100
    assert tr._extract_reply_value(dev, 2, 2, msg) == 32768
    msg_l = meshmod.MeshMessage(src=55, dst=1, kind="lightness", data={"lightness": 100})
    assert tr._extract_reply_value(dev, 2, 2, msg_l) == 100
    assert meshmod.mesh_values_match(32768, 32768, category="light", piid=2) is True


def test_stack_backfills_prop_ranges_and_heals_stale_uint8_rule(tmp_path) -> None:
    meta_path = tmp_path / "mesh_seq.json"
    state = MeshStateStore(meta_path, net_key=NET, app_key=APP, iv_index=0, unicast_address=1)
    dev = MeshDeviceSpec(
        did="1003233046",
        pri_address=55,
        category="light",
        learned_proto="sig",
        learned_rules={(2, 2): MeshRule(siid=2, piid=2, fmt="uint8", index=0, notify="824E")},
        formats={(2, 2): "uint8"},
    )
    state.register_device(dev)

    spec = SimpleNamespace(
        type="urn:miot-spec-v2:device:light:0000A001:yeelink-mbulb3:1:0000C802",
        services=[
            SimpleNamespace(
                siid=2,
                properties=[
                    SimpleNamespace(
                        piid=2,
                        format="uint16",
                        value_range=SimpleNamespace(min=1, max=65535, step=1),
                    )
                ],
            )
        ],
    )
    assert _format_map_from_spec(spec) == {(2, 2): "uint16"}
    assert _range_map_from_spec(spec) == {(2, 2): (1.0, 65535.0)}

    stack = Stack.__new__(Stack)
    stack.ble = SimpleNamespace(_mesh_nodes={55: MeshNode(did="1003233046", address=55)})
    stack.hub = SimpleNamespace(spec_for=lambda did: spec if did == "1003233046" else None)
    stack.transports = [
        SimpleNamespace(kind=SimpleNamespace(name="ESPHOME_MESH"), state=state),
    ]
    # Compare by enum identity as used in Stack
    from unihome.core.types import TransportKind

    stack.transports[0].kind = TransportKind.ESPHOME_MESH
    stack._backfill_esphome_mesh_formats(stack.transports[0])

    assert dev.formats[(2, 2)] == "uint16"
    assert dev.prop_ranges[(2, 2)] == (1.0, 65535.0)
    assert dev.learned_rules[(2, 2)].fmt == "uint16"
    assert stack.ble._mesh_nodes[55].prop_ranges[(2, 2)] == (1.0, 65535.0)


def test_pct_scale_sig_lightness_models() -> None:
    fmt8 = {(2, 2): "uint8"}
    assert meshmod.is_pct_sig_lightness_model("lemesh.light.wy0c15") is True
    assert meshmod.is_pct_sig_lightness_model("trzn.light.wy0a01") is True
    assert meshmod.is_pct_sig_lightness_model("yeelink.light.stripf") is False
    assert meshmod.is_pct_sig_lightness_model("lemesh.light.rgba04") is False

    assert meshmod.miot_to_sig_lightness(25, fmt8, None, pct_scale=True) == 25
    assert meshmod.sig_lightness_to_miot(25, fmt8, None, pct_scale=True) == 25
    assert meshmod.miot_to_sig_lightness(25, fmt8, None, pct_scale=False) == 16384
    assert meshmod.sig_lightness_to_miot(32768, fmt8, None, pct_scale=False) == 50

    bus = busmod.EventBus()
    rec = _PropRec(bus)
    adapter = BleAdapter(bus)
    state = MeshStateStore(net_key=NET, app_key=APP, iv_index=0, unicast_address=1)
    dev_pct = MeshDeviceSpec(
        did="wy0c15_1",
        mac="D4:F0:EA:F2:50:12",
        pri_address=0x4E,
        ele_num=2,
        pdid=13525,
        model="lemesh.light.wy0c15",
        category="light",
        learned_proto="sig",
        learned_rules={(2, 2): MeshRule(siid=2, piid=2, fmt="uint8", index=0, notify="824E")},
        formats={(2, 2): "uint8", (2, 3): "uint16"},
    )
    dev_std = MeshDeviceSpec(
        did="stripf_1",
        mac="DC:ED:83:78:A1:B7",
        pri_address=0x92,
        ele_num=2,
        pdid=11901,
        model="yeelink.light.stripf",
        category="light",
        learned_proto="sig",
        learned_rules={(2, 2): MeshRule(siid=2, piid=2, fmt="uint8", index=0, notify="824E")},
        formats={(2, 2): "uint8", (2, 3): "uint16"},
    )
    state.register_device(dev_pct)
    state.register_device(dev_std)
    tr = EspHomeMeshTransport(bus=bus, state=state, adapter=adapter)

    _, acc_pct, _ = _encode_set_access(dev_pct, 2, 2, 25, tid=1)
    _, acc_std, _ = _encode_set_access(dev_std, 2, 2, 25, tid=2)
    assert struct.unpack("<H", acc_pct[2:4])[0] == 25
    assert struct.unpack("<H", acc_std[2:4])[0] == 16384

    assert adapter.ingest_mesh_pdu(_mesh_pdu(meshmod.OP_LIGHTNESS_STATUS + struct.pack("<H", 25), 1, 0x4E)) == 1
    assert adapter.ingest_mesh_pdu(_mesh_pdu(meshmod.OP_CTL_STATUS + struct.pack("<HH", 75, 4000), 2, 0x4E)) == 2
    assert (
        adapter.ingest_mesh_pdu(
            meshmod.build_unsegmented_access_pdu(
                net_key=NET,
                app_key=APP,
                iv_index=0,
                seq=3,
                src=0x4E,
                dst=0x0001,
                access=meshmod.OP_LIGHT_HSL_STATUS + struct.pack("<HHH", 50, 0, 0),
            )
        )
        == 2
    )
    assert adapter.ingest_mesh_pdu(_mesh_pdu(meshmod.OP_LIGHTNESS_STATUS + struct.pack("<H", 32768), 4, 0x92)) == 1

    pct_bri = [p.value for p in rec.props if p.key.did == "wy0c15_1" and p.key.piid == 2]
    std_bri = [p.value for p in rec.props if p.key.did == "stripf_1" and p.key.piid == 2]
    # 0x8278 HSL stays 16-bit (raw 50 -> 0%) while 0x824E/0x8260 decode 0..100 directly.
    assert pct_bri == [25, 75, 0]
    assert std_bri == [50]

    msg_pct = meshmod.MeshMessage(src=0x4E, dst=1, kind="lightness", data={"lightness": 25})
    assert tr._extract_reply_value(dev_pct, 2, 2, msg_pct) == 25

    grp_pdus = tr.build_group_command_pdus(0xC001, brightness_pct=50, pct_scale=True)
    assert len(grp_pdus) == 1
    net_grp = meshmod.decrypt_network_pdu(grp_pdus[0], NET, 0)
    assert net_grp is not None
    acc_grp = meshmod.decrypt_access(
        APP, dev=False, iv_index=0, seq=net_grp.seq, src=net_grp.src, dst=net_grp.dst, enc=net_grp.transport_pdu[1:]
    )
    assert acc_grp is not None and acc_grp.startswith(meshmod.OP_LIGHTNESS_SET_UNACK)
    assert struct.unpack("<H", acc_grp[2:4])[0] == 50
