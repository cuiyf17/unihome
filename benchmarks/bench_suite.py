#!/usr/bin/env python3
"""Standalone benchmark suite for UniHome memory footprint and hot-path throughput.

Works without a live Home Assistant instance by putting ``tests/ha/stubs`` on ``sys.path``.
Supports saving JSON snapshots and comparing current Rust-Native runs against a baseline.
"""
from __future__ import annotations

import argparse
import gc
import importlib
import json
import os
import platform
import subprocess
import sys
import time
import tracemalloc
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
STUBS = ROOT / "tests" / "ha" / "stubs"

_BRAND_MODULES = frozenset({
    "aqara",
    "haier",
    "zhonghong",
    "gree",
    "midea",
    "daikin",
    "broadlink",
    "tuya",
    "homeconnect",
    "tplink",
    "shelly",
    "yeelight",
    "wiz",
    "hue",
    "panasonic",
})

_SAMPLE_MODELS = (
    "yeelink.light.ceiling1",
    "yeelink.light.lamp1",
    "yeelink.light.color1",
    "yeelink.light.strip1",
    "chuangmi.plug.m1",
    "chuangmi.plug.v3",
    "chuangmi.plug.212a01",
    "zhimi.airpurifier.m2",
    "zhimi.airpurifier.mc1",
    "zhimi.airpurifier.mb3",
    "zhimi.humidifier.ca1",
    "zhimi.humidifier.cb1",
    "zhimi.fan.za4",
    "zhimi.fan.sa1",
    "lumi.sensor_ht.v1",
    "lumi.sensor_motion.aq2",
    "lumi.sensor_magnet.aq2",
    "lumi.ctrl_neutral1.v1",
    "lumi.ctrl_neutral2.v1",
    "lumi.curtain.v1",
    "lumi.acpartner.mcn02",
    "lumi.gateway.mgl03",
    "lumi.camera.gwagl02",
    "roborock.vacuum.s5",
    "roborock.vacuum.a15",
    "dreame.vacuum.p2009",
    "viomi.vacuum.v7",
    "philips.light.bulb",
    "philips.light.ceiling",
    "philips.light.sread1",
    "dmaker.fan.p15",
    "dmaker.fan.1c",
    "linp.switch_b1.q3",
    "linp.sensor_occupy.hb01",
    "miaomiaoce.sensor_ht.t2",
    "cgllc.airm.cgdn1",
    "deerma.humidifier.jsq",
    "yunmi.waterpuri.lx11",
    "chunmi.cooker.normal2",
    "leshow.heater.bs1s",
    "babai.switch.bb101s",
    "giot.light.v5lcm",
    "bymiot.switch.v1",
    "zimi.powerstrip.v2",
    "cuco.plug.cp1",
    "cuco.plug.cp2",
    "gosund.plug.sp111",
    "opple.light.yr01",
    "090615.switch.ak01",
    "miot.switch.001",
)


def _setup_paths() -> None:
    for p in (str(STUBS), str(ROOT)):
        if p not in sys.path:
            sys.path.insert(0, p)


def _run_subprocess(mode: str, env_overrides: dict[str, str] | None = None) -> dict[str, Any]:
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{STUBS}{os.pathsep}{ROOT}"
    if env_overrides:
        env.update(env_overrides)
    proc = subprocess.run(
        [sys.executable, __file__, "--worker", mode],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
    return json.loads(lines[-1])


def _worker_cold_import() -> dict[str, Any]:
    _setup_paths()
    import homeassistant
    import homeassistant.config_entries
    import homeassistant.core
    import homeassistant.exceptions  # noqa: F401

    gc.collect()
    tracemalloc.start()
    snap_before = tracemalloc.take_snapshot()
    t0 = time.perf_counter()
    import custom_components.unihome  # noqa: F401
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    snap_after = tracemalloc.take_snapshot()
    cur_b, peak_b = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    diff = snap_after.compare_to(snap_before, "filename")
    net_bytes = sum(max(0, s.size_diff) for s in diff)
    mods = sorted(
        m for m in sys.modules if m == "custom_components.unihome" or m.startswith(("custom_components.unihome.", "unihome.")) or m == "unihome"
    )
    loaded_brands = sorted(
        b for b in _BRAND_MODULES if f"unihome.platforms.{b}" in sys.modules
    )
    return {
        "cold_import_kb": round((net_bytes or cur_b) / 1024.0, 2),
        "cold_import_peak_kb": round(peak_b / 1024.0, 2),
        "cold_import_ms": round(elapsed_ms, 2),
        "loaded_modules_count": len(mods),
        "loaded_brand_drivers": loaded_brands,
    }


def _sample_spec_doc(idx: int, model: str) -> dict[str, Any]:
    return {
        "type": f"urn:miot-spec-v2:device:switch:0000A003:mock-{idx}:1",
        "description": f"Mock Device {model}",
        "services": [
            {
                "iid": 1,
                "type": "urn:miot-spec-v2:service:device-information:00007801:mock:1",
                "description": "Device Information",
                "properties": [
                    {"iid": 1, "type": "urn:miot-spec-v2:property:manufacturer:00000001:mock:1", "format": "string", "access": ["read"]},
                    {"iid": 2, "type": "urn:miot-spec-v2:property:model:00000002:mock:1", "format": "string", "access": ["read"]},
                ],
            },
            {
                "iid": 2,
                "type": "urn:miot-spec-v2:service:switch:0000780C:mock:1",
                "description": "Switch",
                "properties": [
                    {"iid": 1, "type": "urn:miot-spec-v2:property:on:00000006:mock:1", "format": "bool", "access": ["read", "write", "notify"]},
                    {"iid": 2, "type": "urn:miot-spec-v2:property:mode:00000008:mock:1", "format": "uint8", "access": ["read", "write", "notify"], "value-list": [{"value": 0, "description": "Standard"}, {"value": 1, "description": "Flex"}]},
                ],
            },
            {
                "iid": 3,
                "type": "urn:miot-spec-v2:service:power-consumption:0000780E:mock:1",
                "description": "Power",
                "properties": [
                    {"iid": 1, "type": "urn:miot-spec-v2:property:electric-power:00000066:mock:1", "format": "float", "access": ["read", "notify"], "value-range": [0, 5000, 0.1]},
                ],
            },
        ],
    }


def _worker_spec_mount_50() -> dict[str, Any]:
    _setup_paths()
    from unihome.core.customizes import catalog, miio2miot, product_names, spec_patch, store as cust_store
    from unihome.core.spec import SpecLoader

    # Pre-warm module imports outside measurement window so we measure the resident data footprint.
    spec_store_mod = None
    try:
        spec_store_mod = importlib.import_module("unihome.core.spec_store")
    except ImportError:
        spec_store_mod = None

    loader = SpecLoader(cache_dir=None, fetcher=None)
    store = spec_store_mod.get_spec_store() if spec_store_mod is not None else None
    use_compact = bool(store is not None and store.available)
    st_meta = store.stats() if use_compact and store is not None else {}

    gc.collect()
    tracemalloc.start()
    snap_before = tracemalloc.take_snapshot()

    bound_slots: list[tuple[str, str | None, tuple[tuple[int, int], ...], bool, int, str]] = []

    if use_compact:
        # All-in Rust path: .rodata CatalogEngine queries + Rust slot extraction + zero AST retention.
        assert store is not None
        patches = spec_patch.load_patches(shipped=True, lazy_shipped=True)
        for idx, model in enumerate(_SAMPLE_MODELS[:50]):
            urn = catalog.bundled_model_urn(model)
            mopts = store.customizes_model(model)
            eopts = store.customizes_entities(model)
            miio_map = miio2miot.for_model(model)
            pname = product_names.product_name(model)
            doc = _sample_spec_doc(idx, model)
            if urn:
                doc["type"] = urn
                doc = patches.apply(doc)
            slots = tuple((int(s[0]), int(s[1])) for s in store.extract_entity_slots(doc))
            bound_slots.append((model, urn, slots, bool(mopts) or bool(eopts), len(miio_map.rules) if miio_map else 0, pname))
        del patches
    else:
        # Baseline eager JSON path: same logical work & post-setup cache trim for fair parity.
        cust = cust_store.load_customizes()
        patches = spec_patch.load_patches(shipped=True, lazy_shipped=False)
        zh_names, _en_names = product_names.load_product_names()
        for idx, model in enumerate(_SAMPLE_MODELS[:50]):
            urn = catalog.bundled_model_urn(model)
            mopts = cust.model_options(model)
            eopts = cust.entity_options(model)
            miio_map = miio2miot.for_model(model)
            pname = zh_names.get(model, "")
            doc = _sample_spec_doc(idx, model)
            if urn:
                doc["type"] = urn
                doc = patches.apply(doc)
            spec = loader._parse(doc, urn=urn or doc["type"])
            slots = tuple(
                (int(siid), int(piid))
                for siid, svc in spec.services.items()
                for piid in svc.properties
            )
            bound_slots.append((model, urn, slots, bool(mopts) or bool(eopts), len(miio_map.rules) if miio_map else 0, pname))
        del cust, patches, zh_names, _en_names

    # Post-setup debounced trim equivalent: drop transient caches & keep slim slots only.
    loader.trim_caches()
    if hasattr(cust_store, "clear_shipped_cache"):
        cust_store.clear_shipped_cache()
    spec_patch.clear_cache()
    if store is not None:
        store.clear_cache()

    gc.collect()
    snap_after = tracemalloc.take_snapshot()
    cur_b, peak_b = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    diff = snap_after.compare_to(snap_before, "filename")
    net_bytes = sum(max(0, s.size_diff) for s in diff)
    # Keep live refs until measurement completes.
    _keep = len(bound_slots)
    return {
        "spec_mount_50_devices_kb": round(max(cur_b, net_bytes) / 1024.0, 2),
        "spec_mount_50_devices_peak_kb": round(peak_b / 1024.0, 2),
        "spec_mode": "rust-rodata" if use_compact else "json-eager",
        "spec_rodata_bytes": int(st_meta.get("rodata_bytes", 0)),
        "spec_cache_entries": int(store.stats().get("cached_entries", 0)) if use_compact and store is not None else 0,
        "bound_count": _keep,
    }


def _build_ble_storm_frames() -> tuple[list[Any], list[tuple[bytes, int, str]]]:
    from unihome.ble.adapter import BleKeyInfo
    from unihome.ble.mibeacon import build_frame

    infos = []
    for i in range(20):
        mac = f"A4:C1:38:10:{i // 256:02X}:{i % 256:02X}"
        key = bytes(((i * 17 + j) & 0xFF) for j in range(16))
        if key in (b"\x00" * 16, b"\xff" * 16):
            key = bytes(range(16))
        infos.append(BleKeyInfo(mac=mac, bindkey=key, did=f"blt.bench_{i}", model="miaomiaoce.sensor_ht.t2"))

    # 2,000 unique AES-CCM encrypted frames, each echoed across 5 proxies -> 10,000 frames total (80% duplicates).
    unique_frames: list[tuple[bytes, str]] = []
    obj_temp = b"\x04\x10\x02\xe8\x00"  # eid=0x1004 len=2 temp=23.2C
    for n in range(2000):
        dev_idx = n % 20
        info = infos[dev_idx]
        raw = build_frame(
            version=5,
            product_id=0x055B,
            frame_cnt=(n + 1) & 0xFF,
            ext_cnt=(n + 1) >> 8,
            mac=info.mac,
            objects=obj_temp,
            bindkey=info.bindkey,
        )
        unique_frames.append((raw, info.mac))

    storm: list[tuple[bytes, int, str]] = []
    for raw, _mac in unique_frames:
        for p in range(5):
            rssi = -52 - (p * 7)
            storm.append((raw, rssi, f"esp-proxy-{p}"))
    return infos, storm


def _worker_ble_storm() -> dict[str, Any]:
    _setup_paths()
    from unihome.ble.adapter import BleAdapter, BleSettings, CachedKeyProvider
    from unihome.core.bus import EventBus

    infos, storm = _build_ble_storm_frames()

    # Pass 1: pure timing without tracemalloc overhead.
    adapter = BleAdapter(
        EventBus(),
        CachedKeyProvider(infos),
        BleSettings(catalog=False, dedup_window=16),
    )
    gc.collect()
    t0 = time.perf_counter()
    for raw, rssi, node in storm:
        adapter.ingest_mibeacon(raw, rssi, source_node=node)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    # Pass 2: tracemalloc allocation block count on a fresh adapter.
    adapter2 = BleAdapter(
        EventBus(),
        CachedKeyProvider(infos),
        BleSettings(catalog=False, dedup_window=16),
    )
    gc.collect()
    tracemalloc.start()
    snap1 = tracemalloc.take_snapshot()
    for raw, rssi, node in storm:
        adapter2.ingest_mibeacon(raw, rssi, source_node=node)
    snap2 = tracemalloc.take_snapshot()
    tracemalloc.stop()
    diff = snap2.compare_to(snap1, "lineno")
    alloc_blocks = sum(max(0, s.count_diff) for s in diff)

    stats_d = dict(adapter.stats)
    ingested = int(stats_d.get("frames", 0))
    rejected = sum(int(stats_d.get(k, 0)) for k in ("bad_frame", "decrypt_failed", "no_key", "unknown_device", "duplicate"))
    return {
        "ble_storm_10k_ms": round(elapsed_ms, 2),
        "ble_alloc_blocks": alloc_blocks,
        "ble_stats": stats_d,
        "unified_metrics": {
            "ingested": ingested,
            "auth_ok": max(0, ingested - rejected),
            "unique_events": int(stats_d.get("published", 0)),
            "state_mutations": int(stats_d.get("published", 0)),
            "emitted_notifications": int(stats_d.get("published", 0)),
        },
    }


def _worker_miio_crypto() -> dict[str, Any]:
    _setup_paths()
    from unihome.transports.miio_lan.protocol import Codec

    token = bytes.fromhex("00112233445566778899aabbccddeeff")
    enc_codec = Codec(token)
    dec_codec = Codec(token)
    payload = b'{"id":1,"method":"get_prop","params":["power","bright","ct","rgb","temp_dec"]}' + (b"X" * 434)
    assert len(payload) == 512

    gc.collect()
    t0 = time.perf_counter()
    did = 0x12345678
    for i in range(5000):
        pkt = enc_codec.pack(did, i, payload)
        _did, _stamp, plain = dec_codec.unpack(pkt)
        if len(plain) != 512:
            raise AssertionError("length mismatch")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return {"miio_crypto_5k_ms": round(elapsed_ms, 2)}


def _worker_annexb() -> dict[str, Any]:
    _setup_paths()
    from custom_components.unihome.video.stream_framing import split_annexb_nalus
    from unihome.core.native import native_diagnostics

    acc_backend = str(native_diagnostics().get("backend") or "rust-native-abi3")

    stream = (
        b"\x00\x00\x00\x01\x67\x42\x00\x1e\x96\x54\x05\x01\xed\x08"
        b"\x00\x00\x00\x01\x68\xce\x3c\x80"
        b"\x00\x00\x01\x65" + (b"\xaa" * 2048)
        + b"\x00\x00\x01\x41" + (b"\xbb" * 1024)
        + b"\x00\x00\x00\x01\x41" + (b"\xcc" * 1024)
    )
    gc.collect()
    t0 = time.perf_counter()
    total_nalus = 0
    for _ in range(1000):
        total_nalus += len(split_annexb_nalus(stream))
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "annexb_nalu_1k_ms": round(elapsed_ms, 2),
        "annexb_total_nalus": total_nalus,
        "accel_backend": acc_backend,
    }


def _prewarm_pyc() -> None:
    import compileall

    for target in (ROOT / "unihome", ROOT / "custom_components" / "unihome", STUBS):
        if target.is_dir():
            compileall.compile_dir(str(target), quiet=1)


def run_suite() -> dict[str, Any]:
    _prewarm_pyc()
    results: dict[str, Any] = {
        "python": platform.python_version(),
        "platform": f"{sys.platform}-{platform.machine()}",
    }
    for mode in ("cold_import", "spec_mount_50", "ble_storm", "miio_crypto", "annexb"):
        results.update(_run_subprocess(mode))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="UniHome memory and microkernel benchmark suite")
    parser.add_argument("--save", type=Path, help="Write JSON results to this file")
    parser.add_argument("--compare", type=Path, help="Compare against baseline JSON")
    parser.add_argument("--worker", choices=("cold_import", "spec_mount_50", "ble_storm", "miio_crypto", "annexb"))
    args = parser.parse_args()

    if args.worker:
        fn = {
            "cold_import": _worker_cold_import,
            "spec_mount_50": _worker_spec_mount_50,
            "ble_storm": _worker_ble_storm,
            "miio_crypto": _worker_miio_crypto,
            "annexb": _worker_annexb,
        }[args.worker]
        print(json.dumps(fn(), ensure_ascii=False))
        return 0

    data = run_suite()
    if args.save:
        args.save.parent.mkdir(parents=True, exist_ok=True)
        args.save.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.compare and args.compare.is_file():
        base = json.loads(args.compare.read_text(encoding="utf-8"))
        deltas: dict[str, str] = {}
        for k in (
            "cold_import_kb",
            "loaded_modules_count",
            "spec_mount_50_devices_kb",
            "ble_storm_10k_ms",
            "ble_alloc_blocks",
            "miio_crypto_5k_ms",
            "annexb_nalu_1k_ms",
        ):
            bval = float(base.get(k, 0) or 0)
            cval = float(data.get(k, 0) or 0)
            if bval > 0:
                pct = ((cval - bval) / bval) * 100.0
                deltas[k] = f"{bval:.2f} -> {cval:.2f} ({pct:+.1f}%)"
        data["deltas_vs_baseline"] = deltas
    print(json.dumps(data, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
