# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'build_release_zip' == '__init__' else _il.import_module('.build_release_zip', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _build_with_count(
    tag: str,
    out: Path,
    *,
    native_tags: tuple[str, ...] | None = None,
    extra_requirements: tuple[str, ...] = (),
) -> tuple[Path, int]:
    manifest = stamped_manifest(tag, extra_requirements=extra_requirements)
    entries = _entries(native_tags=native_tags)
    locale_keys = _locale_key_tables()
    transformed = [_transform_entry(p, name, manifest, locale_keys) for p, name in entries]
    return _write_zip_from_transformed(out, transformed), len(transformed)
