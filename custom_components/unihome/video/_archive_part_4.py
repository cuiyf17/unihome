from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'archive' == '__init__' else _il.import_module('.archive', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _unlink_clip_group_sync(root: Path, did: str, stem: str) -> dict[str, Any]:
    d_dir = root / did
    mp4_path = d_dir / f"{stem}.mp4"
    jpg_path = d_dir / f"{stem}.jpg"
    json_path = d_dir / f"{stem}.json"

    sizes: dict[Path, tuple[bool, int]] = {}
    for p in (mp4_path, jpg_path, json_path):
        try:
            st = p.lstat()
        except FileNotFoundError:
            sizes[p] = (False, 0)
        except OSError as err:
            if p == mp4_path:
                _LOG.warning("failed to stat clip mp4 %s: %s", p, err)
                return {"mp4_deleted": False, "freed_bytes": 0, "errors": [str(err)]}
            _LOG.warning("failed to stat clip sidecar %s: %s", p, err)
            sizes[p] = (False, 0)
        else:
            if stat.S_ISREG(st.st_mode):
                sizes[p] = (True, int(st.st_size))
            else:
                if p == mp4_path:
                    return {"mp4_deleted": False, "freed_bytes": 0, "errors": ["not a regular file"]}
                sizes[p] = (False, 0)

    freed_bytes = 0
    errors: list[str] = []
    mp4_exists, mp4_sz = sizes[mp4_path]
    if mp4_exists:
        try:
            mp4_path.unlink()
            freed_bytes += mp4_sz
        except FileNotFoundError:
            pass
        except OSError as err:
            _LOG.warning("failed to unlink clip mp4 %s: %s", mp4_path, err)
            return {"mp4_deleted": False, "freed_bytes": 0, "errors": [str(err)]}

    for side_path in (jpg_path, json_path):
        side_exists, side_sz = sizes[side_path]
        if not side_exists:
            continue
        try:
            side_path.unlink()
            freed_bytes += side_sz
        except FileNotFoundError:
            pass
        except OSError as err:
            _LOG.warning("failed to unlink clip sidecar %s: %s", side_path, err)
            errors.append(str(err))

    if d_dir.is_dir() and not d_dir.is_symlink():
        with contextlib.suppress(OSError):
            if not any(d_dir.iterdir()):
                d_dir.rmdir()
    return {"mp4_deleted": True, "freed_bytes": freed_bytes, "errors": errors}
