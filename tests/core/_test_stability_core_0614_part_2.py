# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_stability_core_0614' == '__init__' else _il.import_module('.test_stability_core_0614', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def test_miio_lan_and_xiaomihub_devices_events_pass_origin() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    for rel in (
        "unihome/transports/miio_lan/transport.py",
        "unihome/transports/xiaomihub/transport.py",
    ):
        src = (root / rel).read_text(encoding="utf-8")
        assert "publish(DEVICES, (" not in src and "publish(busmod.DEVICES, (" not in src, rel

    bus = EventBus()
    router = TransportRouter([], bus)
    hub = Hub(bus, router)
    hub.start()
    try:
        origin = object()
        did = "123456"
        bus.publish(
            topics.DEVICES,
            topics.DevicesEvent(
                TransportKind.MIIO_LAN,
                [DeviceInfo(did=did, model="xiaomi.plug.test", name="Plug", online=True)],
                origin=origin,
            ),
        )
        assert hub.device(did).online is True
        bus.publish(
            topics.AVAILABILITY,
            topics.AvailEvent(did, False, TransportKind.MIIO_LAN, origin=origin),
        )
        assert hub.device(did).online is False
    finally:
        hub.stop()
