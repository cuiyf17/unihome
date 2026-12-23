# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_bridges_homekit_google_v2' == '__init__' else _il.import_module('.test_bridges_homekit_google_v2', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def test_supervisor_central_disconnect_notice_debounced_and_auto_dismissed(
    hass: Any,
    harness: Any,
) -> None:
    harness.store_mem["unihome.cloud_account"] = {
        "region": "cn",
        "devices": [],
        "bindkeys": {},
        "central": {"cn": "c", "cert_pem": "CERT", "key_pem": "KEY", "ca_pem": "CA"},
    }
    harness.account_kw = {"restore": None}
    harness.add(TransportKind.CENTRAL_MIPS, [light_info()])
    entry = await harness.setup(options={"central_hosts": [{"host": "192.0.2.40", "port": 8883}]})
    rt = entry.runtime_data
    t = harness.transports[TransportKind.CENTRAL_MIPS]
    clock = _Clock(0.0)
    rt.supervisor.watch.clock = clock

    clock.t = 0.0
    rt.supervisor._tick()
    t.health.connected = False
    clock.t = 1.0
    rt.supervisor._tick()
    clock.t = CENTRAL_DOWN_GRACE_S - 1.0
    rt.supervisor._tick()
    assert hass.data.get("_notifications", {}) == {}

    clock.t = CENTRAL_DOWN_GRACE_S + 2.0
    rt.supervisor._tick()
    nid = rt.supervisor._central_notice_id()
    assert nid in hass.data.get("_notifications", {})
    assert ISSUE_CENTRAL in rt.supervisor.issues.active

    # Reconnect automatically dismisses both repair issue and persistent notification.
    t.health.connected = True
    clock.t = CENTRAL_DOWN_GRACE_S + 5.0
    rt.supervisor._tick()
    assert nid not in hass.data.get("_notifications", {})
    assert ISSUE_CENTRAL not in rt.supervisor.issues.active
