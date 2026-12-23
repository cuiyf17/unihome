"""Verification of unified ManagedBridge / EcosystemAdapter ABCs, scoped PEP 451 _bootstrap, and Wave-4 Rust state machines."""
from __future__ import annotations

import sys
from types import SimpleNamespace

from unihome.core.native import get_native_core
from unihome.net.mqtt import topic_matches
from custom_components.unihome.bridges.base import ManagedBridge
from custom_components.unihome.bridges.esphome import EspHomeHaBridge
from custom_components.unihome.bridges.omni_bridge import SmartCoreOmniManager
from custom_components.unihome.bridges.smartcore_hap import SmartCoreHapManager
from custom_components.unihome.bridges.smartcore_matter import SmartCoreMatterManager
from custom_components.unihome.bridges.xiaoai import XiaoAiManager
from custom_components.unihome.ecosystems.base import EcosystemAdapter
from custom_components.unihome.ecosystems.haier_cloud import HaierAccountManager
from custom_components.unihome.ecosystems.matter_bridge import MatterBridgeManager
from custom_components.unihome.ecosystems.panasonic_cloud import PanasonicAccountManager
from custom_components.unihome.ecosystems.sgcc_hub import SgccHub
from custom_components.unihome.ecosystems.sgcc_sensor import SgccSensorBridge


def test_unified_managed_bridge_and_ecosystem_adapter_hierarchy() -> None:
    for bridge_cls in (
        SmartCoreOmniManager,
        SmartCoreHapManager,
        SmartCoreMatterManager,
        EspHomeHaBridge,
        XiaoAiManager,
    ):
        assert issubclass(bridge_cls, ManagedBridge), bridge_cls.__name__

    for adapter_cls in (
        HaierAccountManager,
        PanasonicAccountManager,
        SgccHub,
        SgccSensorBridge,
        MatterBridgeManager,
    ):
        assert issubclass(adapter_cls, EcosystemAdapter), adapter_cls.__name__

    # Verify __slots__ preservation on slotted bridge subclasses (zero __dict__ bloat)
    omni = SmartCoreOmniManager(SimpleNamespace(states=SimpleNamespace(), bus=SimpleNamespace(), data={}), SimpleNamespace())
    assert not hasattr(omni, "__dict__")
    assert omni.bridge_id == "smartcore_omni"
    assert omni.bridge_health_summary() == {"bridge_id": "smartcore_omni", "running": False}

    hap = SmartCoreHapManager(None, omni)
    assert not hasattr(hap, "__dict__")
    assert hap.bridge_id == "smartcore_hap"
    assert hap.bridge_health_summary() == {"bridge_id": "smartcore_hap", "running": False}


def test_wave4_rust_state_machines_and_mqtt_topic_matching() -> None:
    nat = get_native_core()

    # 1. MiioSessionCore
    ms = nat.NativeMiioSession(100, 12, 60_000, 200, 5_000)
    assert ms.stamp_at(1_000) is None
    ms.calibrate_hello(555, 1_000, 10_000)
    assert ms.did() == 555
    assert ms.stamp_at(14_200) == 1_005
    assert ms.shrink_batch_on_overflow() == 6
    assert ms.batch_ranges(13) == [(0, 6), (6, 12), (12, 13)]

    # 2. MqttSessionStateCore & topic_matches
    assert topic_matches("unihome/+/prop/#", "unihome/dev1/prop/2/1") is True
    assert topic_matches("unihome/+/prop/#", "unihome/dev1/prop") is True
    assert topic_matches("unihome/+/prop", "unihome/dev1/prop/extra") is False

    mq = nat.NativeMqttSessionState(3, 32)
    assert [mq.alloc_packet_id() for _ in range(4)] == [1, 2, 3, None]
    assert mq.pending_outbound_ids() == [1, 2, 3]
    assert mq.ack_packet_id(2) is True
    assert mq.alloc_packet_id() == 4
    assert mq.accept_inbound_qos2(99) is True
    assert mq.accept_inbound_qos2(99) is False
    assert mq.release_inbound_qos2(99) is True
    assert mq.accept_inbound_qos2(99) is True

    # 3. RouteOrderCore
    ro = nat.NativeRouteOrderEngine(256)
    t1 = ro.record_optimistic_write("did42", "2.1", 0x1111, 10_000, 2_000)
    assert ro.is_latest_ticket("did42", t1) is True
    assert ro.should_suppress_readback("did42", "2.1", 0x2222, 10_500) is True
    assert ro.should_suppress_readback("did42", "2.1", 0x1111, 10_600) is False
    assert nat.rank_route_candidates_py([(0, 40.0, True, 50.0), (1, 10.0, False, 1.0), (2, 15.0, True, 5.0)]) == [2, 0, 1]
    assert not any(p.endswith("/_lib") for p in sys.path)
