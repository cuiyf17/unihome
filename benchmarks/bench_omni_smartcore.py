#!/usr/bin/env python3
"""Benchmark SmartCore HAP + Matter + Gemini Home (prints JSON; pass --save or --out to write a file)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import resource
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components"))
sys.path.insert(0, str(ROOT))

from bench.common import loopback_only  # noqa: E402
from unihome.core.native import get_native_core  # noqa: E402

DEFAULT_OUT = ROOT / "benchmarks" / "omni_smartcore_results.json"
_COMPARE_KEYS = (
    "hap_150_devices_register_ms",
    "matter_150_devices_register_ms",
    "matter_pairing_qr_ms",
    "omni_150_dispatch_ms",
    "gemini_compact_compression_pct",
    "gemini_fast_intent_us",
    "rss_after_mb",
    "rss_delta_mb",
)


def _rss_mb() -> float:
    raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return raw / (1024 * 1024) if sys.platform == "darwin" else raw / 1024.0


def _run_bench() -> dict:
    nat = get_native_core()
    rooms = ["客厅", "主卧", "次卧", "书房", "厨房", "餐厅", "阳台", "走廊", "卫生间", "玄关"]
    devs = [
        {
            "entity_id": f"{'climate' if i % 5 == 1 else 'light'}.bench_{i}",
            "did": f"{20000 + i}",
            "name": f"Device {i}",
            "room": rooms[i % len(rooms)],
            "domain": "climate" if i % 5 == 1 else "light",
            "aliases": [f"Alias {i}"],
            "state": "cool" if i % 5 == 1 else "on",
            "attributes": {
                "brightness": 200,
                "entity_picture": "/api/camera_proxy/verbose_padding_" + ("x" * 64),
                "supported_features": 63,
                "temperature": 25.0,
            },
            "ranges": {"min_temp": 16, "max_temp": 30},
            "fast_path": True,
            "updated_at_ms": 1000,
            "revision": 0,
        }
        for i in range(150)
    ]

    with tempfile.TemporaryDirectory() as tmp:
        rss_start = _rss_mb()
        sb = nat.OmniSwitchboard(1500)
        hap = nat.HapBridgeServer(
            json.dumps({
                "bridge_name": "Bench HAP",
                "bind_ip": "127.0.0.1",
                "port": 0,
                "mac": "02:AA:BB:CC:DD:99",
                "pincode": "123-45-678",
                "setup_id": "BNCH",
                "category": 2,
                "config_version": 1,
                "import_state": None,
            }),
            sb,
        )
        matter = nat.MatterBridgeServer(
            json.dumps({
                "listen_port": 0,
                "vendor_id": 65521,
                "product_id": 32768,
                "vendor_name": "UniHome",
                "product_name": "Bench Matter",
                "node_label": "Bench Matter",
                "location": "CN",
                "discriminator": 3840,
                "passcode": 20202021,
                "pbkdf2_iterations": 1000,
                "storage_path": str(Path(tmp) / "fabrics.json"),
                "unique_id": "bench-matter",
                "hardware_version": 1,
                "hardware_version_string": "1.0",
                "software_version": 1,
                "software_version_string": "1.3.0",
                "auto_open_commissioning": True,
            }),
            sb,
        )
        gem = nat.GeminiEngine(json.dumps({"enabled": True, "local_fast_intent": True}), sb)

        devs_json = json.dumps(devs)
        t0 = time.perf_counter()
        hap.update_devices_json(devs_json)
        hap_update_ms = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        matter.set_devices_json(devs_json)
        matter_set_ms = (time.perf_counter() - t1) * 1000.0

        for d in devs:
            sb.update_state_json(json.dumps(d), "ha")
        gem.sync_graph()

        hap_port = hap.start()
        mat_port = matter.start()

        ctx_rep = gem.compile_compact_context(24000, None)
        t_fi0 = time.perf_counter()
        fi_out = json.loads(gem.process_command_json("关闭客厅所有灯", "zh", True))
        fast_intent_us = (time.perf_counter() - t_fi0) * 1_000_000.0

        t_qr0 = time.perf_counter()
        pairing = nat.matter_generate_pairing_py(20202021, 3840, 65521, 32768)
        qr_ms = (time.perf_counter() - t_qr0) * 1000.0

        t_disp0 = time.perf_counter()
        for j in range(150):
            sb.dispatch_command_json(
                json.dumps({
                    "id": 0,
                    "entity_id": devs[j]["entity_id"],
                    "did": devs[j]["did"],
                    "domain": devs[j]["domain"],
                    "service": "turn_on",
                    "params": {},
                    "origin": "matter",
                    "context_id": f"b{j}",
                    "fast_path": True,
                    "ts_ms": 9000 + j,
                })
            )
        dispatch_150_ms = (time.perf_counter() - t_disp0) * 1000.0

        rss_end = _rss_mb()
        results = {
            "core_version": nat.SMARTHOME_CORE_VERSION,
            "hap_150_devices_register_ms": round(hap_update_ms, 3),
            "matter_150_devices_register_ms": round(matter_set_ms, 3),
            "matter_pairing_qr_ms": round(qr_ms, 3),
            "matter_qr_code": pairing["qr_code"],
            "omni_150_dispatch_ms": round(dispatch_150_ms, 3),
            "gemini_compact_compression_pct": round(float(ctx_rep["compression_pct"]), 2),
            "gemini_compact_tokens": int(ctx_rep["token_estimate_compact"]),
            "gemini_verbose_tokens": int(ctx_rep["token_estimate_verbose_baseline"]),
            "gemini_fast_intent_us": round(fast_intent_us, 1),
            "gemini_fast_intent_hit": bool(fi_out["used_fast_intent"]),
            "dual_hap_matter_ports": {"hap": hap_port, "matter": mat_port},
            "rss_before_mb": round(rss_start, 2),
            "rss_after_mb": round(rss_end, 2),
            "rss_delta_mb": round(rss_end - rss_start, 2),
        }

        hap.stop()
        matter.stop()
        gem.stop()
        sb.shutdown()

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark SmartCore HAP + Matter + Gemini Home")
    parser.add_argument("--save", action="store_true", help=f"Write results to {DEFAULT_OUT}")
    parser.add_argument("--out", type=Path, help="Write JSON results to this file path")
    parser.add_argument("--compare", type=Path, help="Compare against baseline JSON")
    args = parser.parse_args()

    with loopback_only():
        results = _run_bench()

    out_path = args.out or (DEFAULT_OUT if args.save else None)
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    if args.compare and args.compare.is_file():
        base = json.loads(args.compare.read_text(encoding="utf-8"))
        deltas: dict[str, str] = {}
        for k in _COMPARE_KEYS:
            bval = float(base.get(k, 0) or 0)
            cval = float(results.get(k, 0) or 0)
            if bval > 0:
                pct = ((cval - bval) / bval) * 100.0
                deltas[k] = f"{bval:.2f} -> {cval:.2f} ({pct:+.1f}%)"
        results["deltas_vs_baseline"] = deltas

    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
