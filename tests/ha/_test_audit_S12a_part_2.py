# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_audit_S12a' == '__init__' else _il.import_module('.test_audit_S12a', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

# ---------------------------------------------------------------------------
# R1[216] — dead constants removed from esphome_mesh.transport
# ---------------------------------------------------------------------------


def test_r1_216_dead_constants_removed() -> None:
    for name in (
        "_SLEEPY_MESH_CATEGORIES",
        "_MAINS_MESH_SENSOR_MODELS",
        "_MAINS_MODEL_TOKENS",
        "_SLEEPY_MODEL_TOKENS",
    ):
        assert not hasattr(esphome_transport_mod, name)
