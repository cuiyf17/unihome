# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mesh' == '__init__' else _il.import_module('.mesh', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def build_proxy_config_blacklist(
    *,
    net_key: bytes,
    iv_index: int,
    seq: int,
    src: int,
    mtu: int = 23,
) -> list[bytes]:
    """Build encrypted GATT Proxy Configuration Blacklist SAR chunks."""
    net_pdu = _build_proxy_set_filter_net_pdu(
        net_key=net_key,
        iv_index=iv_index,
        seq=seq,
        src=src,
        filter_type=PROXY_FILTER_BLACKLIST,
    )
    return sar_encode(PROXY_MSG_CONFIG, net_pdu, mtu=mtu)
