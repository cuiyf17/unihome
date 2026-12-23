# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'converters' == '__init__' else _il.import_module('.converters', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

# ------------------------------------------------------------------- media player


_MEDIA_STATES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("playing", re.compile(r"play|播放")),
    ("paused", re.compile(r"pause|暂停")),
    ("idle", re.compile(r"stop|idle|standby|停止|空闲")),
    ("off", re.compile(r"^off$|关")),
)
