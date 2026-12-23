# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'router_ssh_proxy' == '__init__' else _il.import_module('.router_ssh_proxy', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def probe_router_ble_ssh(
    config: RouterBleProxyConfig | Mapping[str, Any],
    *,
    runner: CmdRunner = _exec_ssh_cmd,
) -> RouterBleProbe:
    """Read-only SSH check of router BLE UART and Lua/posix capability."""
    cfg = config if isinstance(config, RouterBleProxyConfig) else RouterBleProxyConfig.from_dict(config)
    try:
        v = cfg.validated()
    except ValueError as err:
        return RouterBleProbe(reachable=False, host=cfg.host, error=str(err))
    try:
        rc, out, err, legacy = await _run_ssh_oneshot(v, _ROUTER_PROBE_SH, runner=runner)
    except TimeoutError:
        return RouterBleProbe(reachable=False, host=v.host, error="ssh timeout")
    except OSError as err:
        return RouterBleProbe(reachable=False, host=v.host, error=str(err))
    if rc != 0:
        msg = (err or out or f"ssh exited {rc}").strip().splitlines()[-1][:200]
        return RouterBleProbe(reachable=False, host=v.host, error=msg, legacy_rsa=legacy)
    probe = parse_router_ble_probe(v.host, out, legacy_rsa=legacy)
    if not probe.supported:
        reasons = []
        if not probe.tty_device:
            reasons.append("no BT UART tty detected")
        if not probe.has_lua_posix:
            reasons.append("lua posix/poll/openpty missing")
        if not probe.miio_rpc_ok:
            reasons.append("miio_client :54322 unreachable")
        probe.error = "; ".join(reasons)
    return probe
