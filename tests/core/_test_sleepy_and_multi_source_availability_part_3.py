# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_sleepy_and_multi_source_availability' == '__init__' else _il.import_module('.test_sleepy_and_multi_source_availability', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

@pytest.mark.asyncio
async def test_hub_miio_lan_offline_cloud_http_only_skips_battery_spec_and_probes_mains() -> None:
    from unihome.core import hub as hub_mod

    orig_delay = hub_mod._LAN_VERIFY_REPROBE_DELAY_S
    hub_mod._LAN_VERIFY_REPROBE_DELAY_S = 0.0
    try:
        # Case A: device with battery-only spec + cloud_http-only -> NEVER probes cloud_http.
        bus_a = EventBus()

        class _MockCloudSpy:
            kind = TransportKind.CLOUD_HTTP

            def __init__(self, did: str) -> None:
                self.did = did
                self.health = SimpleNamespace(connected=True)
                self.probes = 0

            def can_reach(self, did: str) -> bool:
                return did == self.did

            def is_device_confirmed_online(self, _did: str) -> bool:
                return False

            async def probe_device_live(self, _did: str, _key: PropKey) -> bool | None:
                self.probes += 1
                return True

        class _MockMiioSpy:
            kind = TransportKind.MIIO_LAN

            def __init__(self) -> None:
                self.health = SimpleNamespace(connected=True)
                self.reprobes = 0

            def is_device_offline_authoritative(self, _did: str) -> bool:
                return True

            async def probe_device_now(self, did: str, *, timeout: float = 1.5, attempts: int = 2) -> bool:
                self.reprobes += 1
                bus_b.publish(topics.AVAILABILITY, topics.AvailEvent(did, True, self.kind, origin=self))
                return True

        bat_did = "990001"
        cloud_a = _MockCloudSpy(bat_did)
        miio_a = _MockMiioSpy()
        hub_a = Hub(bus_a, SimpleNamespace(transports=[cloud_a, miio_a]))  # type: ignore[arg-type]
        hub_a.start()
        try:
            hub_a._dev_specs[bat_did] = SimpleNamespace(
                services={2: SimpleNamespace(name="battery", properties={})},
                iter_props=lambda: (),
            )  # type: ignore[assignment]
            bus_a.publish(
                topics.DEVICES,
                topics.DevicesEvent(
                    TransportKind.CLOUD_HTTP,
                    [DeviceInfo(did=bat_did, model="vendor.feeder.bat1", protocol="wifi", online=True)],
                    origin=cloud_a,
                ),
            )
            bus_a.publish(
                topics.DEVICES,
                topics.DevicesEvent(
                    TransportKind.MIIO_LAN,
                    [DeviceInfo(did=bat_did, model="vendor.feeder.bat1", protocol="wifi", online=True)],
                    origin=miio_a,
                ),
            )
            bus_a.publish(topics.AVAILABILITY, topics.AvailEvent(bat_did, False, TransportKind.MIIO_LAN, origin=miio_a))
            assert bat_did not in hub_a._lan_verify_tasks
            assert cloud_a.probes == 0
            assert miio_a.reprobes == 0
            assert hub_a.device(bat_did).online is True
        finally:
            hub_a.stop()

        # Case B: non-battery mains device with cloud_http-only -> strict cloud probe runs & heals LAN.
        bus_b = EventBus()
        mains_did = "830287674"
        cloud_b = _MockCloudSpy(mains_did)
        miio_b = _MockMiioSpy()
        hub_b = Hub(bus_b, SimpleNamespace(transports=[cloud_b, miio_b]))  # type: ignore[arg-type]
        hub_b.start()
        try:
            bus_b.publish(
                topics.DEVICES,
                topics.DevicesEvent(
                    TransportKind.CLOUD_HTTP,
                    [DeviceInfo(did=mains_did, model="xiaomi.light.lamp34", protocol="wifi", online=True)],
                    origin=cloud_b,
                ),
            )
            bus_b.publish(
                topics.DEVICES,
                topics.DevicesEvent(
                    TransportKind.MIIO_LAN,
                    [DeviceInfo(did=mains_did, model="xiaomi.light.lamp34", protocol="wifi", online=True)],
                    origin=miio_b,
                ),
            )
            bus_b.publish(topics.AVAILABILITY, topics.AvailEvent(mains_did, False, TransportKind.MIIO_LAN, origin=miio_b))
            await hub_b._lan_verify_tasks[mains_did]
            assert cloud_b.probes == 1
            assert miio_b.reprobes == 1
            assert hub_b.device(mains_did).online is True
        finally:
            hub_b.stop()
    finally:
        hub_mod._LAN_VERIFY_REPROBE_DELAY_S = orig_delay
