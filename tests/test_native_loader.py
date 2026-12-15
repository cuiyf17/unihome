"""Tests for platform/libc detection in ``unihome.core.native``."""

from __future__ import annotations

import os
import platform
from pathlib import Path

import pytest

from unihome.core import native as native_mod


def test_detect_linux_libc_prefers_ld_musl_over_generic_libc_ver(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Alpine/gcompat can report ('libc', '') from libc_ver(); ld-musl must win first."""
    lib_dir = tmp_path / "lib"
    lib_dir.mkdir()
    (lib_dir / "ld-musl-x86_64.so.1").write_bytes(b"")

    orig_path = native_mod.Path

    def _fake_path(p: str) -> Path:
        if p == "/lib":
            return lib_dir
        if p == "/lib64":
            return tmp_path / "lib64"
        return orig_path(p)

    monkeypatch.setattr(native_mod, "Path", _fake_path)
    monkeypatch.setattr(platform, "libc_ver", lambda: ("libc", ""))
    monkeypatch.setattr(os, "confstr", lambda _k: (_ for _ in ()).throw(ValueError("not glibc")))
    assert native_mod._detect_linux_libc() == "musl"


def test_detect_linux_libc_prefers_glibc_over_ld_musl_when_both_present(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """On glibc hosts that also have /lib/ld-musl-*.so* installed, glibc must win."""
    lib_dir = tmp_path / "lib"
    lib_dir.mkdir()
    (lib_dir / "ld-musl-x86_64.so.1").write_bytes(b"")

    orig_path = native_mod.Path

    def _fake_path(p: str) -> Path:
        if p == "/lib":
            return lib_dir
        if p == "/lib64":
            return tmp_path / "lib64"
        return orig_path(p)

    monkeypatch.setattr(native_mod, "Path", _fake_path)
    monkeypatch.setattr(platform, "libc_ver", lambda: ("glibc", "2.39"))
    assert native_mod._detect_linux_libc() == "gnu"

    monkeypatch.setattr(platform, "libc_ver", lambda: ("libc", ""))
    monkeypatch.setattr(os, "confstr", lambda _k: "glibc 2.39")
    assert native_mod._detect_linux_libc() == "gnu"


def test_detect_linux_libc_glibc_and_generic_libc_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(native_mod, "Path", lambda p: tmp_path / p.lstrip("/"))
    monkeypatch.setattr(platform, "libc_ver", lambda: ("glibc", "2.38"))
    assert native_mod._detect_linux_libc() == "gnu"

    monkeypatch.setattr(platform, "libc_ver", lambda: ("libc", ""))
    monkeypatch.setattr(os, "confstr", lambda _k: "glibc 2.38")
    assert native_mod._detect_linux_libc() == "gnu"

    def _no_confstr(_k: str) -> str:
        raise ValueError("not glibc")

    monkeypatch.setattr(os, "confstr", _no_confstr)
    assert native_mod._detect_linux_libc() == "musl"


def test_abi3_binary_name_normalizes_linux_arches(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    lib_dir = tmp_path / "lib"
    lib_dir.mkdir()
    (lib_dir / "ld-musl-armhf.so.1").write_bytes(b"")
    monkeypatch.setattr(
        native_mod, "Path", lambda p: lib_dir if p == "/lib" else tmp_path / p.lstrip("/")
    )
    monkeypatch.setattr(platform, "libc_ver", lambda: ("libc", ""))
    monkeypatch.setattr(os, "confstr", lambda _k: (_ for _ in ()).throw(ValueError("not glibc")))
    monkeypatch.setattr(native_mod.sys, "platform", "linux")

    for raw_arch, expected in (
        ("armv7l", "linux_armv7l_musl.abi3.so"),
        ("armv7hf", "linux_armv7l_musl.abi3.so"),
        ("armhf", "linux_armv7l_musl.abi3.so"),
        ("aarch64", "linux_aarch64_musl.abi3.so"),
        ("arm64", "linux_aarch64_musl.abi3.so"),
        ("x86_64", "linux_x86_64_musl.abi3.so"),
    ):
        monkeypatch.setattr(platform, "machine", lambda a=raw_arch: a)
        assert native_mod.abi3_binary_name() == expected
