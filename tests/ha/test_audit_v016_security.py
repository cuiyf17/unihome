# ruff: noqa: E402, F401, F811, F821, F822
"""Regression tests for v0.1.6 audit findings: Priority #5, #6, #7 and Batch 2 rows #3-#4."""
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


import datetime
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Context, User
from homeassistant.exceptions import Unauthorized

import custom_components.unihome as integ
from custom_components.unihome.core import stack_adapter as sa
from custom_components.unihome.core.cloud import SNAPSHOT_KEY, TOKEN_KEY, CloudAccountManager
from custom_components.unihome.const import CONF_MODE, DEFAULT_OPTIONS, LIVE_KEYS, MODE_CLOUD, MODE_LOCAL
from unihome.account_providers import AccountProviders, PinningCertProvider, fingerprint
from unihome.core.bus import EventBus
from unihome.core.customizes.store import set_user_customizes
from unihome.core.types import DeviceInfo, TransportKind
from unihome.platforms.esphome.manager import EspHomeNodeSpec
from unihome.stack import ServiceRecord, StackParts, build_stack
from unihome.transports.cloud.account import AccountSnapshot, CentralCert
from tests.helpers import self_signed

from .conftest import DOMAIN, FAKE_TOKEN, MemStore, light_info, plug_info
_load_split_part('_test_audit_v016_security_part_1', globals())
_load_split_part('_test_audit_v016_security_part_2', globals())


async def test_panel_login_promotes_mode_local_without_transport_overrides_and_reloads(hass, harness, ws):
    class _QrMgr:
        methods = ("qr",)

        def __init__(self, _region, store):
            self._store = store

        async def start(self, m="qr"):
            return SimpleNamespace(flow_id="flow-qr2", method=m, url="https://example.invalid", qr_image_url="", expires_in=60.0)

        async def poll(self, fid):
            await self._store.save({"kind": "oauth", "access_token": "tok-qr2"})
            return SimpleNamespace(flow_id=fid, method="qr", state="done", error="")

        def take_api(self, _fid):
            return SimpleNamespace(style="oauth", close=lambda: None)

        async def close(self):
            pass

    async def _fake_sync(_api, region, **_kw):
        return AccountSnapshot(region=region, auth_style="oauth", user_id="12345", devices=[light_info()])

    harness.account_kw = {
        "login_factory": _QrMgr,
        "sync": _fake_sync,
        "restore": lambda _r, _ts, _t: SimpleNamespace(style="oauth", close=lambda: None),
    }
    harness.add(TransportKind.CLOUD_HTTP, [light_info()])
    entry = await harness.setup(mode=MODE_LOCAL)
    assert entry.data[CONF_MODE] == MODE_LOCAL
    assert TransportKind.CLOUD_HTTP not in harness.transports

    await ws("unihome/cloud_login_start", method="qr", region="cn")
    _, _, done = await ws("unihome/cloud_login_poll", flow_id="flow-qr2")
    assert done["state"] == "done"
    await hass.async_block_till_done()

    assert entry.data[CONF_MODE] == MODE_CLOUD
    assert hass.config_entries.reloads == 1
    assert TransportKind.CLOUD_HTTP in harness.transports


async def test_cloud_account_quarantine_skips_dedupe_renewal_and_activates_on_qr_login():
    cert_pem, key_pem = _client_key_and_cert()
    mem = {
        SNAPSHOT_KEY: {
            "region": "cn",
            "auth_style": "oauth",
            "user_id": "12345",
            "devices": [{"did": "w1", "model": "fake.plug.v1", "token": FAKE_TOKEN}],
            "bindkeys": {"w1": "00112233445566778899aabbccddeeff"},
            "central": {
                "cn": "mips.1.x.1",
                "cert_pem": cert_pem.decode(),
                "key_pem": key_pem.decode(),
                "ca_pem": "",
                "client_id": "9000001",
            },
        },
        TOKEN_KEY: {"kind": "oauth", "access_token": "tok"},
    }
    xh_entry = SimpleNamespace(
        entry_id="xh-1",
        domain="xiaomi_home",
        disabled_by=None,
        data={"virtual_did": "9000001"},
    )
    fake_hass = SimpleNamespace(
        config_entries=SimpleNamespace(
            async_entries=lambda dom=None: [xh_entry] if dom in (None, "xiaomi_home") else []
        )
    )
    sync_calls: list[str] = []

    class _FakeLoginMgr:
        methods = ("qr",)

        async def start(self, _method):
            return SimpleNamespace(flow_id="f1", url="https://example.invalid", qr_image_url="", expires_in=60)

        async def poll(self, _fid):
            return SimpleNamespace(state="done", method="qr", error="")

        def take_api(self, _fid):
            return SimpleNamespace(style="oauth", close=lambda: None)

    async def fake_sync(_api, region, **_kw):
        sync_calls.append(region)
        return AccountSnapshot(
            region=region,
            auth_style="oauth",
            user_id="12345",
            devices=[DeviceInfo(did="w1", model="fake.plug.v1", token=FAKE_TOKEN)],
            homes=[],
            miio_tokens={},
            ble_bindkeys={},
        )

    acc = CloudAccountManager(
        fake_hass,
        store_factory=lambda k: MemStore(mem, k),
        login_factory=lambda _r, _ts: _FakeLoginMgr(),
        sync=fake_sync,
        restore=lambda _r, _ts, _t: SimpleNamespace(style="oauth"),
        client_id="9000001",
    )
    await acc.async_load(auto_import=False, allow_session=False)
    assert acc.api is None
    assert acc.cloud() is None
    assert acc.central_cert() is not None  # preserved even with colliding xiaomi_home entry
    acc.start_cert_renewal()
    assert acc._renewer is None
    assert sync_calls == []

    # Completing QR login activates cloud session cleanly
    start_res = await acc.async_login_start("cn", "qr")
    poll_res = await acc.async_login_poll(start_res["flow_id"])
    assert poll_res["state"] == "done"
    assert acc.api is not None
    assert acc.cloud() is not None
    assert acc.logged_in is True
    await acc.async_close()
