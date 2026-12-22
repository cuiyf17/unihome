from __future__ import annotations

from unihome.ble import mesh as meshmod
from unihome.ble.adapter import BleAdapter, MeshNode
from unihome.core import bus as busmod
from unihome.core.bus import EventBus
from unihome.core.types import PropValue, TransportKind


def test_ble_adapter_suppresses_spurious_tiny_0x824e_on_confirmed_16bit_light() -> None:
    bus = EventBus()
    published: list[PropValue] = []
    bus.subscribe(busmod.PROP, published.append)
    adapter = BleAdapter(bus)

    std_node = MeshNode(
        did="mesh_std_1",
        address=0x0010,
        formats={(2, 2): "uint8"},
        model="yeelink.light.stripf",
    )
    msg_50 = meshmod.MeshMessage(0x0010, 0x0001, "lightness", {"lightness": 32768})
    assert adapter._publish_mesh(std_node, msg_50, TransportKind.BLE) == 1
    assert published[-1].value == 50

    msg_spur = meshmod.MeshMessage(0x0010, 0xC000, "lightness", {"lightness": 42})
    assert adapter._publish_mesh(std_node, msg_spur, TransportKind.BLE) == 0
    assert published[-1].value == 50

    msg_trans = meshmod.MeshMessage(
        0x0010, 0x0001, "lightness", {"lightness": 655, "target_lightness": 655, "remaining_time": 5}
    )
    assert adapter._publish_mesh(std_node, msg_trans, TransportKind.BLE) == 1
    assert published[-1].value == 1

    wy_node = MeshNode(
        did="mesh_wy_1",
        address=0x0020,
        formats={(2, 2): "uint8"},
        model="lemesh.light.wy0c15",
    )
    msg_wy = meshmod.MeshMessage(0x0020, 0xC000, "lightness", {"lightness": 42})
    assert adapter._publish_mesh(wy_node, msg_wy, TransportKind.BLE) == 1
    assert published[-1].value == 42
