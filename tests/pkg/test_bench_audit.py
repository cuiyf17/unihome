"""Audit regression tests for bench/, benchmarks/, and third_party docs."""
from __future__ import annotations

import asyncio
import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_count_loop_ticks_restores_run_once_on_exit_and_error():
    from bench.common import count_loop_ticks

    loop = asyncio.new_event_loop()
    try:
        orig = loop._run_once  # type: ignore[attr-defined]
        with count_loop_ticks(loop) as ticks:
            assert loop._run_once is not orig  # type: ignore[attr-defined]
            loop.run_until_complete(asyncio.sleep(0))
            assert ticks[0] >= 1
        assert loop._run_once == orig  # type: ignore[attr-defined]
        assert "_run_once" not in loop.__dict__

        with pytest.raises(RuntimeError), count_loop_ticks(loop):
            raise RuntimeError("boom")
        assert loop._run_once == orig  # type: ignore[attr-defined]
        assert "_run_once" not in loop.__dict__
    finally:
        loop.close()


def test_loopback_only_guards_sendmsg_and_restores():
    from bench.common import loopback_only

    if not hasattr(socket.socket, "sendmsg"):
        pytest.skip("socket.sendmsg not supported")
    before = socket.socket.sendmsg
    with loopback_only():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            with pytest.raises(AssertionError):
                s.sendmsg([b"x"], (), 0, ("10.0.0.2", 54321))
        finally:
            s.close()
    assert socket.socket.sendmsg is before


def test_sink_broker_empty_report_is_strict_json():
    from bench import sink_broker

    sink_broker.STATS.reset()
    rep = sink_broker._report()
    assert rep["lat_ms"] == {"n": 0, "p50": None, "p90": None, "p99": None, "max": None}
    encoded = json.dumps(rep, allow_nan=False)
    assert "null" in encoded


def test_bench_main_excludes_proposals_from_default_groups():
    from bench.__main__ import ALL_GROUPS, GROUPS

    assert "proposals" not in GROUPS
    assert "proposals" in ALL_GROUPS


def test_ha_load_and_scale_have_no_kirocrew_scratch_and_prewarm_pyc():
    ha_load_src = (ROOT / "bench" / "ha_load.py").read_text(encoding="utf-8")
    assert "KIROCREW_SCRATCH" not in ha_load_src
    assert "_ = setup_s =" not in ha_load_src
    assert 'TemporaryDirectory(prefix="ha_load_")' in ha_load_src

    scale_src = (ROOT / "bench" / "scale.py").read_text(encoding="utf-8")
    assert "KIROCREW_SCRATCH" not in scale_src
    assert "compileall.compile_dir" in scale_src

    child_src = (ROOT / "bench" / "_child.py").read_text(encoding="utf-8")
    assert "loopback_only()" in child_src


def test_bench_suite_removes_force_pure_python_and_prewarms():
    suite_src = (ROOT / "benchmarks" / "bench_suite.py").read_text(encoding="utf-8")
    assert "FORCE_PURE_PYTHON" not in suite_src
    assert "compileall.compile_dir" in suite_src
    assert "retained_docs" not in suite_src


def test_bench_omni_smartcore_cli_flags_and_no_unrequested_write():
    tracked = ROOT / "benchmarks" / "omni_smartcore_results.json"
    before_bytes = tracked.read_bytes()

    help_proc = subprocess.run(
        [sys.executable, str(ROOT / "benchmarks" / "bench_omni_smartcore.py"), "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert help_proc.returncode == 0, help_proc.stderr
    for flag in ("--save", "--out", "--compare"):
        assert flag in help_proc.stdout
    assert tracked.read_bytes() == before_bytes


def test_third_party_xg3_notice_and_miio2miot_docs_paths():
    notice = (ROOT / "third_party" / "xg3" / "NOTICE.md").read_text(encoding="utf-8")
    assert "xg3_devices.json.gz" in notice
    assert "offline reference" in notice
    port_doc = (ROOT / "scripts" / "port_miot_miio2miot.py").read_text(encoding="utf-8")
    assert "unihome/core/customizes/data/miio2miot.json" in port_doc
    assert "third_party/miot/miio2miot.json" not in port_doc
