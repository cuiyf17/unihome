"""Hygiene tests guarding against hardcoded personal data, scattered model lists,
and drift between DRIVER_REGISTRY and NON_MIOT_DID_PREFIXES.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from custom_components.unihome.driver_registry import DRIVER_REGISTRY
from unihome.core.device_classify import (
    NON_MIOT_DID_PREFIXES,
    is_battery_p2p_model,
    is_camera_model,
    is_lumi_motion_model,
    is_lumi_presence_model,
    is_mains_occupancy_model,
    is_non_miot_did,
    is_zigbee_or_lumi_device,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCAN_ROOTS = (
    REPO_ROOT / "custom_components" / "unihome",
    REPO_ROOT / "unihome",
)
SKIP_DIRS = frozenset({"_lib", "_native", "__pycache__", "node_modules"})
TEXT_SUFFIXES = frozenset({
    ".py",
    ".js",
    ".mjs",
    ".ts",
    ".json",
    ".yaml",
    ".yml",
    ".html",
    ".css",
    ".sh",
    ".md",
    ".toml",
    ".cfg",
    ".ini",
    ".txt",
})

_PERSONAL_PATH_RE = re.compile(r"/Users/|/Volumes/")
_PERSONAL_IP_RE = re.compile(r"10\.10\.0\.|192\.168\.1\.(?:[2-9]|\d{2,})\b")


def _iter_repo_files(*, suffixes: frozenset[str] = TEXT_SUFFIXES) -> list[Path]:
    files: list[Path] = []
    for base in SCAN_ROOTS:
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            rel_parts = path.relative_to(REPO_ROOT).parts
            if any(part in SKIP_DIRS for part in rel_parts):
                continue
            if path.suffix in suffixes:
                files.append(path)
    return files


def _docstring_node_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(
            node,
            (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
        ):
            if node.body and isinstance(node.body[0], ast.Expr):
                val = node.body[0].value
                if isinstance(val, ast.Constant) and isinstance(val.value, str):
                    ids.add(id(val))
    return ids


def _iter_code_string_literals(path: Path) -> list[tuple[int, str]]:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    doc_ids = _docstring_node_ids(tree)
    literals: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in doc_ids
        ):
            literals.append((node.lineno, node.value))
    return literals


def test_no_personal_paths() -> None:
    hits: list[str] = []
    for path in _iter_repo_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        rel = path.relative_to(REPO_ROOT).as_posix()
        for lineno, line in enumerate(text.splitlines(), 1):
            if _PERSONAL_PATH_RE.search(line):
                hits.append(f"{rel}:{lineno}: {line.strip()[:120]}")
    assert not hits, "Found personal filesystem path literals:\n" + "\n".join(hits)


def test_no_personal_lan_ips() -> None:
    """Allow RFC1918 default gateway probe 192.168.1.1 (e.g. video/go2rtc.py)."""
    hits: list[str] = []
    for path in _iter_repo_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        rel = path.relative_to(REPO_ROOT).as_posix()
        for lineno, line in enumerate(text.splitlines(), 1):
            if _PERSONAL_IP_RE.search(line):
                hits.append(f"{rel}:{lineno}: {line.strip()[:120]}")
    assert not hits, "Found personal LAN IP literals:\n" + "\n".join(hits)


@pytest.mark.parametrize(
    ("literal", "exact_only", "allowed_files", "allowed_prefixes"),
    [
        (
            "linp.sensor_occupy.hb01",
            False,
            frozenset({"unihome/core/device_classify.py"}),
            (),
        ),
        (
            "lumi.camera.gwagl02",
            False,
            frozenset({
                "unihome/core/device_classify.py",
                "unihome/platforms/aqara/catalog.py",
            }),
            (),
        ),
        (
            "lumi.motion.ac01",
            False,
            frozenset({
                "unihome/core/device_classify.py",
                "unihome/platforms/aqara/catalog.py",
            }),
            ("unihome/transports/gateway_root/converters/",),
        ),
        (
            "lumi.sensor_motion",
            True,
            frozenset({
                "unihome/core/device_classify.py",
                "unihome/platforms/aqara/catalog.py",
                "unihome/platforms/aqara/converters.py",
            }),
            ("unihome/transports/gateway_root/converters/",),
        ),
    ],
)
def test_no_scattered_model_literals(
    literal: str,
    exact_only: bool,
    allowed_files: frozenset[str],
    allowed_prefixes: tuple[str, ...],
) -> None:
    hits: list[str] = []
    for path in _iter_repo_files(suffixes=frozenset({".py"})):
        rel = path.relative_to(REPO_ROOT).as_posix()
        if rel in allowed_files or any(rel.startswith(p) for p in allowed_prefixes):
            continue
        for lineno, value in _iter_code_string_literals(path):
            matched = (value == literal) if exact_only else (literal in value)
            if matched:
                hits.append(f"{rel}:{lineno}: {value!r}")
    assert not hits, (
        f"Found scattered {literal!r} literal outside canonical modules:\n"
        + "\n".join(hits)
    )


def test_driver_registry_covered_in_non_miot_did_prefixes() -> None:
    expected = {f"{key}:" for key in DRIVER_REGISTRY} | {
        "esphome:",
        "panasonic:",
        "unihome:",
    }
    missing = sorted(expected - set(NON_MIOT_DID_PREFIXES))
    assert not missing, f"Missing prefixes in NON_MIOT_DID_PREFIXES: {missing}"
    assert "blt." not in NON_MIOT_DID_PREFIXES


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("linp.sensor_occupy.hb01", True),
        ("  LINP.SENSOR_OCCUPY.HB01  ", True),
        ("lumi.motion.ac01", True),
        ("yeelink.sensor_occupy.a", True),
        ("lumi.sensor_motion.aq2", False),
        ("lumi.light.ceil", False),
        ("", False),
        (None, False),
    ],
)
def test_is_mains_occupancy_model(model: str | None, expected: bool) -> None:
    assert is_mains_occupancy_model(model) is expected


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("lumi.sensor_motion", True),
        ("lumi.sensor_motion.aq2", True),
        ("LUMI.SENSOR_MOTION.V2", True),
        ("  lumi.motion.agl04  ", True),
        ("lumi.motion.ac01", False),
        ("LUMI.MOTION.AC01", False),
        ("linp.sensor_occupy.hb01", False),
        ("", False),
        (None, False),
    ],
)
def test_is_lumi_motion_model(model: str | None, expected: bool) -> None:
    assert is_lumi_motion_model(model) is expected


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("lumi.motion.ac01", True),
        ("  LUMI.MOTION.AC01  ", True),
        ("lumi.sensor_motion.aq2", False),
        ("lumi.motion.agl04", False),
        ("", False),
        (None, False),
    ],
)
def test_is_lumi_presence_model(model: str | None, expected: bool) -> None:
    assert is_lumi_presence_model(model) is expected


@pytest.mark.parametrize(
    ("model", "protocol", "did", "expected"),
    [
        ("", "zigbee", "", True),
        ("", "  ZIGBEE ", "", True),
        ("lumi.sensor_ht", "", "", True),
        ("AQARA.SWITCH.V1", "", "", True),
        ("", "", "lumi.158d0001234567", True),
        ("", "", "LUMI.abcdef", True),
        ("yeelink.light.ceiling1", "wifi", "12345678", False),
        ("", "", "", False),
        (None, None, None, False),
    ],
)
def test_is_zigbee_or_lumi_device(
    model: str | None,
    protocol: str | None,
    did: str | None,
    expected: bool,
) -> None:
    assert is_zigbee_or_lumi_device(model=model, protocol=protocol, did=did) is expected


@pytest.mark.parametrize(
    ("did", "expected"),
    [
        ("aqara:12345", True),
        ("  HOMECONNECT:abc ", True),
        ("esphome:node1", True),
        ("panasonic:ac1", True),
        ("unihome:demo", True),
        ("sgcc_energy:meter1", True),
        ("blt.3.1234567890ab", False),
        ("lumi.158d0001234567", False),
        ("1234567890", False),
        ("", False),
        (None, False),
    ],
)
def test_is_non_miot_did(did: str | None, expected: bool) -> None:
    assert is_non_miot_did(did) is expected


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("lumi.camera.gwagl02", True),
        ("  CHUANGMI.CAMERA.IPC019  ", True),
        ("loock.cateye.v06", True),
        ("mijia.doorbell.v3", True),
        ("xiaomi.camera.bw300", True),
        ("lumi.sensor_motion.aq2", False),
        ("yeelink.light.bslamp2", False),
        ("", False),
        (None, False),
    ],
)
def test_is_camera_model(model: str | None, expected: bool) -> None:
    assert is_camera_model(model) is expected


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("loock.cateye.v06", True),
        ("  XIAOMI.DOORBELL.V3  ", True),
        ("xiaomi.lock.pro", True),
        ("xiaomi.camera.bw400", True),
        ("ezviz.camera.cs-bc1c", True),
        ("lumi.camera.gwagl02", False),
        ("chuangmi.camera.ipc019", False),
        ("", False),
        (None, False),
    ],
)
def test_is_battery_p2p_model(model: str | None, expected: bool) -> None:
    assert is_battery_p2p_model(model) is expected
