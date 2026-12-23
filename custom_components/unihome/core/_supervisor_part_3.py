from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'supervisor' == '__init__' else _il.import_module('.supervisor', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def cert_renewal_error(t: Any) -> str:
    """Why the central hub client cert could not be renewed, or ``""``.

    Read from what the central transport exposes: ``cert_renew_error`` (text) or
    ``health.state == "cert_error"``."""
    err = getattr(t, "cert_renew_error", None)
    if isinstance(err, str) and err:
        return err[:200]
    if str(getattr(getattr(t, "health", None), "state", "") or "") == "cert_error":
        return str(getattr(t.health, "last_error", "") or "certificate error")[:200]
    return ""
