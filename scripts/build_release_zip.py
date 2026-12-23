#!/usr/bin/env python3
# ruff: noqa: E402, F401, F811, F821, F822
"""Build a self-contained HACS release zip with ``custom_components/unihome`` at the zip root.

HACS (``zip_release`` in hacs.json) unpacks the zip into ``custom_components/unihome``.
To ensure offline, China-network, and ARM-box installations work without downloading source
archives from GitHub via pip, the pure-Python ``unihome`` core package is bundled inside
``_lib/unihome/`` and added to ``sys.path`` by ``_bootstrap.py``.

Usage: build_release_zip.py --tag v0.1.1 [--out dist/unihome.zip] [--native all|none|TAG,...]
                            [--split-dir dist] [--slim-universal] [--wheel-req REQ]
"""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


import argparse
import ast
import bisect
import gzip
import io
import json
import keyword
import re
import sys
import tokenize
import warnings
import zipfile
from collections.abc import Callable
from pathlib import Path
_load_split_part('_build_release_zip_part_1', globals())
_load_split_part('_build_release_zip_part_2', globals())
_load_split_part('_build_release_zip_part_3', globals())


def build(
    tag: str,
    out: Path,
    *,
    native_tags: tuple[str, ...] | None = None,
    extra_requirements: tuple[str, ...] = (),
) -> Path:
    return _build_with_count(
        tag,
        out,
        native_tags=native_tags,
        extra_requirements=extra_requirements,
    )[0]


def build_split_releases(
    tag: str,
    out_dir: Path,
    *,
    include_universal: bool = True,
    slim_universal: bool = False,
    wheel_requirement: str | None = None,
) -> list[Path]:
    """Build Marketplace `unihome.zip` and one offline per-arch zip per staged native binary."""
    manifest = stamped_manifest(tag)
    entries = _entries()
    locale_keys = _locale_key_tables()
    transformed = [_transform_entry(p, name, manifest, locale_keys) for p, name in entries]

    outputs: list[Path] = []
    if include_universal:
        if slim_universal:
            univ_manifest = stamped_manifest(
                tag,
                extra_requirements=(wheel_requirement,) if wheel_requirement else (),
            ).encode("utf-8")
            univ_items = [
                (
                    arcname,
                    univ_manifest if arcname == "manifest.json" else data,
                    ctype,
                )
                for arcname, data, ctype in transformed
                if not _is_native_binary_arcname(arcname)
            ]
            outputs.append(_write_zip_from_transformed(out_dir / "unihome.zip", univ_items))
        else:
            outputs.append(_write_zip_from_transformed(out_dir / "unihome.zip", transformed))

    tags = sorted(
        {
            _native_tag_from_filename(arcname.rsplit("/", 1)[-1])
            for arcname, _, _ in transformed
            if _is_native_binary_arcname(arcname)
        }
    )
    for native_tag in tags:
        arch_items = [
            item
            for item in transformed
            if not _is_native_binary_arcname(item[0])
            or _native_tag_from_filename(item[0].rsplit("/", 1)[-1]) == native_tag
        ]
        outputs.append(_write_zip_from_transformed(out_dir / split_zip_filename(native_tag), arch_items))
    return outputs


def _parse_native_arg(raw: str) -> tuple[str, ...] | None:
    cleaned = raw.strip()
    if cleaned.lower() in ("all", "*"):
        return None
    if cleaned.lower() in ("none", ""):
        return ()
    return tuple(part.strip() for part in cleaned.split(",") if part.strip())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tag", required=True, help="release tag, for example v0.1.1")
    ap.add_argument("--out", type=Path, default=ROOT / "dist" / "unihome.zip")
    ap.add_argument(
        "--native",
        default="all",
        help=(
            "native binaries to include: 'all', 'none' (unbundled zip requiring "
            "UNIHOME_NATIVE_DIR or a preinstalled unihome-core wheel, unlike "
            "--slim-universal with --wheel-req), or comma-separated arch tags"
        ),
    )
    ap.add_argument(
        "--split-dir",
        type=Path,
        default=None,
        help="directory for universal unihome.zip plus per-arch split zips",
    )
    ap.add_argument(
        "--slim-universal",
        action="store_true",
        help="omit bundled _native/*.abi3.so from unihome.zip (pairs with --wheel-req)",
    )
    ap.add_argument(
        "--wheel-req",
        default="",
        help="PEP 508 requirement added to unihome.zip manifest.json when --slim-universal is set",
    )
    args = ap.parse_args(argv)
    if args.split_dir is not None:
        outs = build_split_releases(
            args.tag,
            args.split_dir,
            slim_universal=args.slim_universal,
            wheel_requirement=args.wheel_req.strip() or None,
        )
        for out in outs:
            print(f"{out} ({out.stat().st_size} bytes)")
        return 0
    native_tags = _parse_native_arg(args.native)
    out, file_count = _build_with_count(args.tag, args.out, native_tags=native_tags)
    print(f"{out} ({out.stat().st_size} bytes, {file_count} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
