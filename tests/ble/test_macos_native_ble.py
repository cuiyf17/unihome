"""Tests for P0-1 macOS native CoreBluetooth scanner wiring."""
from __future__ import annotations

import asyncio
import os
import sys
import urllib.request  # noqa: F401
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_ROOT / "tests" / "ha" / "stubs"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from homeassistant.config_entries import ConfigEntry  # noqa: E402

import custom_components.unihome as integ  # noqa: E402
from tests.ble.test_mibeacon import KEY, MAC, TH, build_frame  # noqa: E402
from tests.ha.conftest import harness, hass, spec_loader  # noqa: F401, E402
from unihome.ble.adapter import BleAdapter, BleKeyInfo, CachedKeyProvider  # noqa: E402
from unihome.ble.sources import (  # noqa: E402
    BleakSource,
    NativeMacosBleSource,
    SourceUnavailable,
    has_native_macos_ble,
)
from unihome.core.bus import PROP, EventBus  # noqa: E402
from unihome.stack import Providers, StackParts, _ble_source_default, build_stack  # noqa: E402


class _FakeMacosScanner:
    """Pipe-backed test double matching ``unihome_core.MacosBleScanner``."""

    def __init__(self, *, timeout_ms: int = 5000, events: list[str] | None = None) -> None:
        self.timeout_ms = timeout_ms
        self.rfd, self.wfd = os.pipe()
        os.set_blocking(self.rfd, False)
        os.set_blocking(self.wfd, False)
        self.queue: list[tuple[Any, ...]] = []
        self.stopped = False
        self.events = events if events is not None else []
        self.drain_raises = False

    def wakeup_fd(self) -> int:
        return self.rfd

    def state(self) -> int:
        return 5

    def stats(self) -> dict[str, Any]:
        return {"state": 5, "scanning": not self.stopped, "matched_total": len(self.queue)}

    def push(self, item: tuple[Any, ...]) -> None:
        self.queue.append(item)
        os.write(self.wfd, b"\x01")

    def drain(self) -> list[tuple[Any, ...]]:
        if self.drain_raises:
            raise RuntimeError("drain boom")
        while True:
            try:
                chunk = os.read(self.rfd, 64)
                if not chunk:
                    break
            except BlockingIOError:
                break
        items = list(self.queue)
        self.queue.clear()
        return items

    def stop(self) -> None:
        self.events.append("scanner.stop")
        self.stopped = True
        for fd_attr in ("rfd", "wfd"):
            fd = getattr(self, fd_attr, -1)
            if fd >= 0:
                setattr(self, fd_attr, -1)
                os.close(fd)


def test_has_native_macos_ble_platform_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert has_native_macos_ble() is False

    monkeypatch.setattr(sys, "platform", "darwin")
    import unihome.core.native as nat

    monkeypatch.setattr(
        nat,
        "get_native_core",
        lambda: SimpleNamespace(has_macos_ble=lambda: True, MacosBleScanner=object),
    )
    assert has_native_macos_ble() is True

    monkeypatch.setattr(
        nat,
        "get_native_core",
        lambda: SimpleNamespace(has_macos_ble=lambda: False, MacosBleScanner=object),
    )
    assert has_native_macos_ble() is False

    monkeypatch.setattr(nat, "get_native_core", lambda: (_ for _ in ()).throw(RuntimeError("no core")))
    assert has_native_macos_ble() is False


def test_native_macos_source_has_zero_bleak_or_objc_imports(monkeypatch: pytest.MonkeyPatch) -> None:
    for blocked in ("bleak", "objc", "habluetooth", "homeassistant.components.bluetooth"):
        monkeypatch.setitem(sys.modules, blocked, None)
    adp = BleAdapter(EventBus())
    src = NativeMacosBleSource(adp, scanner_factory=lambda **_kw: _FakeMacosScanner())
    assert src.running is False


async def test_native_macos_source_reader_drain_and_stop_ordering(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []
    fake_holder: list[_FakeMacosScanner] = []

    def _factory(**kw: Any) -> _FakeMacosScanner:
        sc = _FakeMacosScanner(timeout_ms=kw.get("timeout_ms", 5000), events=events)
        fake_holder.append(sc)
        return sc

    bus = EventBus()
    props: list[Any] = []
    bus.subscribe(PROP, props.append)
    adp = BleAdapter(bus, CachedKeyProvider([BleKeyInfo(mac=MAC, bindkey=KEY, did="ble_t1")]))
    src = NativeMacosBleSource(adp, timeout_ms=2500, scanner_factory=_factory)

    loop = asyncio.get_running_loop()
    orig_remove = loop.remove_reader

    def _spy_remove(fd: int) -> bool:
        events.append(f"remove_reader:{fd}")
        return orig_remove(fd)

    monkeypatch.setattr(loop, "remove_reader", _spy_remove)

    await src.start()
    sc = fake_holder[0]
    assert src.running is True
    assert sc.timeout_ms == 2500
    assert src.stats()["scanning"] is True

    # Push encrypted MiBeacon via wakeup pipe -> event loop reader triggers _drain()
    mac_u64 = int(MAC.replace(":", ""), 16)
    fe95 = build_frame(version=5, product_id=0x055B, frame_cnt=1, ext_cnt=1, mac=MAC, objects=TH, bindkey=KEY)
    sc.push(("CB-UUID-1", mac_u64, -58, "MiTH", (), [(0xFE95, fe95)], [], []))

    for _ in range(50):
        if len(props) >= 2:
            break
        await asyncio.sleep(0.01)
    assert len(props) == 2

    # Push 0x1827 synthesized mesh beacon + BTHome + SwitchBot mfr + mac_u64=0 guard
    synth_beacon = b"\x00\x03\x8f\x0c\x61" + b"\x00" * 13
    sc.push(("CB-UUID-MESH", 0xAABBCCDDEE55, 127, "MeshNode", (0x1827,), [], [], [synth_beacon]))
    sc.push(("CB-UUID-ZERO", 0, -64, "", (0x1827,), [], [], []))
    assert src.replay_mesh_proxies() == 2
    cands = adp.unknown_candidates()
    assert any(c["mac"] == "AA:BB:CC:DD:EE:55" and c["pdid"] == 0x0C61 for c in cands)

    # Drain exception is absorbed cleanly without killing source
    sc.drain_raises = True
    assert src._drain() == 0
    sc.drain_raises = False

    rfd = sc.rfd
    await src.stop()
    assert src.running is False
    assert sc.stopped is True
    # remove_reader MUST happen before scanner.stop()
    assert events == [f"remove_reader:{rfd}", "scanner.stop"]
    # Idempotent stop
    await src.stop()


async def test_native_macos_source_invalid_fd_cleans_up() -> None:
    class _BadFdScanner:
        def wakeup_fd(self) -> int:
            return -1

        def stop(self) -> None:
            self.stopped = True

    bad = _BadFdScanner()
    src = NativeMacosBleSource(BleAdapter(EventBus()), scanner_factory=lambda **_kw: bad)
    with pytest.raises(SourceUnavailable, match="invalid wakeup_fd"):
        await src.start()
    assert bad.stopped is True


async def test_ble_source_default_prefers_native_macos_and_stack_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    import unihome.ble.sources as src_mod

    adp = BleAdapter(EventBus())
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(src_mod, "has_native_macos_ble", lambda: True)
    monkeypatch.setattr(src_mod, "has_bleak", lambda: False)
    chosen = _ble_source_default(adp)
    assert isinstance(chosen, NativeMacosBleSource)

    # Non-macOS falls back to BleakSource when available
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(src_mod, "has_bleak", lambda: True)
    assert isinstance(_ble_source_default(adp), BleakSource)

    # Native unavailable on darwin falls back to BleakSource
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(src_mod, "has_native_macos_ble", lambda: False)
    assert isinstance(_ble_source_default(adp), BleakSource)
    monkeypatch.setattr(src_mod, "has_bleak", lambda: False)
    assert _ble_source_default(adp) is None

    # build_stack integration with local_radio=True on darwin
    monkeypatch.setattr(src_mod, "has_native_macos_ble", lambda: True)
    st = await build_stack(
        {"ble": {"enabled": True, "local_radio": True}},
        EventBus(),
        Providers(probe=lambda *_a: asyncio.sleep(0, result=False), socket_present=lambda _p: False),
        parts=StackParts(
            ble_source_factory=lambda a: NativeMacosBleSource(a, scanner_factory=lambda **_kw: _FakeMacosScanner())
        ),
    )
    assert isinstance(st.ble_source, NativeMacosBleSource)
    await st.start()
    assert st.ble_source.running is True
    await st.stop()
    assert st.ble_source.running is False


async def test_ha_init_allows_native_macos_ble_without_bluetooth_component(
    hass: Any, harness: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import unihome.ble.sources as src_mod

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(src_mod, "has_native_macos_ble", lambda: True)
    monkeypatch.setitem(
        sys.modules,
        "webrtc_models",
        SimpleNamespace(RTCIceCandidateInit=type("RTCIceCandidateInit", (), {})),
    )

    hass.config.components = ()
    harness.install()
    hass.data[integ.DOMAIN].pop(integ.INJECT_STACK_PARTS, None)

    captured: dict[str, Any] = {}

    async def fake_build(factory: Any, options: Any, bus: Any, providers: Any, parts: Any = None, *, config_dir: Any = None) -> Any:
        captured["parts"] = parts
        ble = SimpleNamespace(ingest_advertisement=lambda adv: 1)
        return SimpleNamespace(
            hub=SimpleNamespace(
                devices={},
                device=lambda _d: None,
                spec_for=lambda _d: None,
                children=lambda _d: [],
                on_device=lambda _cb: (lambda: None),
                sources=lambda _d: set(),
            ),
            router=None,
            transports=[],
            ble=ble,
            start=lambda: None,
            stop=lambda: None,
        )

    monkeypatch.setattr(integ.sa, "build", fake_build)
    entry = ConfigEntry(
        integ.DOMAIN,
        data={"mode": "local"},
        options={"poll_interval": 0, "ble_local_radio": True},
        title="UniHome",
        unique_id=integ.DOMAIN,
    )
    hass.config_entries.entries[entry.entry_id] = entry
    ok = await integ.async_setup_entry(hass, entry)
    assert ok is True
    parts = captured["parts"]
    assert parts is not None and callable(parts.ble_source_factory)
    src = parts.ble_source_factory(BleAdapter(EventBus()))
    assert isinstance(src, NativeMacosBleSource)
    await integ.async_unload_entry(hass, entry)


async def test_native_macos_source_start_lock_prevents_concurrent_double_spawn() -> None:
    calls = 0

    def _slow_factory(**kw: Any) -> _FakeMacosScanner:
        nonlocal calls
        calls += 1
        import time

        time.sleep(0.03)
        return _FakeMacosScanner(timeout_ms=kw.get("timeout_ms", 5000))

    src = NativeMacosBleSource(BleAdapter(EventBus()), scanner_factory=_slow_factory)
    await asyncio.gather(src.start(), src.start())
    assert calls == 1
    assert src.running is True
    await src.stop()
    assert src.running is False


def test_corebluetooth_service_data_filter_and_ha_is_tracked_mac(monkeypatch: pytest.MonkeyPatch) -> None:
    import unihome.ble.sources as src_mod
    from unihome.ble.sources import HaBluetoothSource

    # _cb_target_uuids with mocked CoreBluetooth module on darwin
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(src_mod, "_CB_UUIDS", None)
    fake_cb = SimpleNamespace(
        CBUUID=SimpleNamespace(UUIDWithString_=lambda u: f"CBUUID<{u}>")
    )
    monkeypatch.setitem(sys.modules, "CoreBluetooth", fake_cb)
    uuids = src_mod._cb_target_uuids()
    assert uuids == tuple(f"CBUUID<{u}>" for u in src_mod._CB_FILTER_UUID_STRS)

    # _install_cb_service_data_filter._dispatch for both NSDictionary and dict callbacks
    received: list[Any] = []

    def _orig_cb(p: Any, a: Any, r: Any) -> str:
        received.append((p, a, r))
        return "ok"

    cb_map: dict[str, Any] = {"didDiscover": _orig_cb}
    fake_scanner = SimpleNamespace(_backend=SimpleNamespace(_manager=SimpleNamespace(callbacks=cb_map)))
    monkeypatch.setattr(src_mod, "_macos_autorelease_pool", lambda: None)
    src_mod._install_cb_service_data_filter(fake_scanner)
    filtered = cb_map["didDiscover"]
    assert getattr(filtered, "_uh_sd_filtered", False) is True

    class _NSDict:
        def __init__(self, d: dict[str, Any]) -> None:
            self._d = d

        def objectForKey_(self, k: Any) -> Any:
            return self._d.get(k)

    # NSDictionary path: empty dropped, unrelated dropped, FE95 & 1827 service UUID allowed
    assert filtered("p", _NSDict({}), -60) is None
    assert filtered("p", _NSDict({"kCBAdvDataServiceData": _NSDict({"CBUUID<FFFF>": b"\x01"})}), -60) is None
    assert filtered("p", _NSDict({"kCBAdvDataServiceData": _NSDict({"CBUUID<FE95>": b"\x01"})}), -60) == "ok"
    assert filtered("p", _NSDict({"kCBAdvDataServiceUUIDs": ["00001827-0000-1000-8000-00805f9b34fb"]}), -60) == "ok"

    # dict path: FCD2 allowed, unrelated dropped, 1828 allowed
    assert filtered("p", {}, -60) is None
    assert filtered("p", {"kCBAdvDataServiceData": {"FFFF": b"\x01"}}, -60) is None
    assert filtered("p", {"kCBAdvDataServiceData": {"0000fcd2-0000-1000-8000-00805f9b34fb": b"\x40"}}, -60) == "ok"
    assert filtered("p", {"kCBAdvDataServiceUUIDs": ["1828"]}, -60) == "ok"
    assert len(received) == 4

    # NativeMacosBleSource._resolve_factory error paths
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(SourceUnavailable, match="only supported on macOS"):
        NativeMacosBleSource(BleAdapter(EventBus()))._resolve_factory()

    monkeypatch.setattr(sys, "platform", "darwin")
    import unihome.core.native as nat

    monkeypatch.setattr(nat, "get_native_core", lambda: SimpleNamespace(has_macos_ble=lambda: False))
    with pytest.raises(SourceUnavailable, match="MacosBleScanner is unavailable"):
        NativeMacosBleSource(BleAdapter(EventBus()))._resolve_factory()

    # HaBluetoothSource._is_tracked_mac
    adp = BleAdapter(EventBus(), CachedKeyProvider([BleKeyInfo(mac=MAC, did="d1")]))
    ha_src = HaBluetoothSource(adp, hass=None)
    assert ha_src._is_tracked_mac("") is False
    assert ha_src._is_tracked_mac(MAC) is True
    assert ha_src._is_tracked_mac("11:22:33:44:55:66") is False
    adp._devs["11:22:33:44:55:66"] = object()  # type: ignore[assignment]
    assert ha_src._is_tracked_mac("11:22:33:44:55:66") is True
