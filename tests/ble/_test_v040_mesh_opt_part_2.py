# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_v040_mesh_opt' == '__init__' else _il.import_module('.test_v040_mesh_opt', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

# ---- 5. sources.py passive scan, throttling, 512 LRU & passive UUIDs -------


@pytest.mark.asyncio
async def test_sources_passive_mode_clear_throttle_and_passive_uuids() -> None:
    bus = EventBus()
    adp = BleAdapter(bus)

    # 1. scanning_mode="passive" passed & TypeError fallback works
    seen_kwargs: list[dict[str, object]] = []

    class _FakeScanner:
        def __init__(self, **kw) -> None:
            seen_kwargs.append(dict(kw))
            if "scanning_mode" in kw and len(seen_kwargs) == 1:
                raise TypeError("unexpected scanning_mode")
            self._backend = SimpleNamespace(seen_devices={})

        async def start(self) -> None:
            return None

        async def stop(self) -> None:
            return None

    src = BleakSource(adp, scanner_factory=_FakeScanner)
    await src.start()
    assert seen_kwargs[0]["scanning_mode"] == "passive"
    assert "scanning_mode" not in seen_kwargs[1]
    await src.stop()

    # 2. _clear_seen_devices throttled in _on_detect (every 100 ads or len > 64)
    class _PassScanner:
        def __init__(self, **kw) -> None:
            seen_kwargs.append(dict(kw))
            self._backend = SimpleNamespace(seen_devices={"d": 1})

        async def start(self) -> None:
            return None

        async def stop(self) -> None:
            return None

    src2 = BleakSource(adp, scanner_factory=_PassScanner)
    await src2.start()
    assert seen_kwargs[-1]["scanning_mode"] == "passive"
    dev = SimpleNamespace(address=MAC1, name="")
    adv = SimpleNamespace(service_data={}, service_uuids=[], rssi=-60)
    for _ in range(10):
        src2._on_detect(dev, adv)
    assert len(src2._scanner._backend.seen_devices) == 1
    for _ in range(90):
        src2._on_detect(dev, adv)
    assert len(src2._scanner._backend.seen_devices) == 0
    await src2.stop()

    # 3. BleakSource routes ATC/PVVX (0x181A) via passive BLE (not BTHome)
    props: list[PropValue] = []
    bus.subscribe(PROP, props.append)
    atc_payload = bytes.fromhex("a4c138112233") + struct.pack(">hBBH", 235, 50, 95, 2980) + b"\x07"
    src2._process_detect(
        SimpleNamespace(address="A4:C1:38:11:22:33", name="ATC"),
        SimpleNamespace(service_data={ATC_PVVX_UUID128: atc_payload}, service_uuids=[], rssi=-58),
    )
    assert adp.stats["bad_frame"] == 0
    assert any(p.key.siid == 2 and p.key.piid == 1 and p.value == 23.5 for p in props)

    # 4. HaBluetoothSource._recent_fps cap=512 (no eviction on existing key update) & new matchers
    import sys

    reg_matchers: list[dict[str, object]] = []
    fake_bt = SimpleNamespace(
        BluetoothScanningMode=SimpleNamespace(PASSIVE="passive"),
        async_register_callback=lambda _h, _cb, matcher, _mode: (reg_matchers.append(matcher) or (lambda: None)),
        async_discovered_service_info=lambda _h, **_kw: [],
    )
    fake_ha_comp = SimpleNamespace(bluetooth=fake_bt)
    prev_comp = sys.modules.get("homeassistant.components")
    prev_bt = sys.modules.get("homeassistant.components.bluetooth")
    sys.modules["homeassistant.components"] = fake_ha_comp
    sys.modules["homeassistant.components.bluetooth"] = fake_bt
    try:
        hsrc = HaBluetoothSource(adp, SimpleNamespace())
        assert hsrc.start() is True
        matcher_uuids = {m.get("service_data_uuid") for m in reg_matchers}
        assert {QINGPING_UUID128, ATC_PVVX_UUID128, SWITCHBOT_UUID128} <= matcher_uuids
        assert any(m.get("manufacturer_id") == 0x0969 for m in reg_matchers)

        for i in range(512):
            hsrc._recent_fps[(f"AA:BB:CC:00:{i >> 8:02X}:{i & 0xFF:02X}", "px1")] = ("old", float(i))
        first_key = ("AA:BB:CC:00:00:00", "px1")
        second_key = ("AA:BB:CC:00:00:01", "px1")
        hsrc._on_service_info(
            SimpleNamespace(
                address=first_key[0],
                source="px1",
                rssi=-60,
                service_data={0x181A: atc_payload},
            )
        )
        assert len(hsrc._recent_fps) == 512
        assert second_key in hsrc._recent_fps  # Updating existing key did NOT pop second_key
        hsrc.stop()
    finally:
        if prev_comp is None:
            sys.modules.pop("homeassistant.components", None)
        else:
            sys.modules["homeassistant.components"] = prev_comp
        if prev_bt is None:
            sys.modules.pop("homeassistant.components.bluetooth", None)
        else:
            sys.modules["homeassistant.components.bluetooth"] = prev_bt
