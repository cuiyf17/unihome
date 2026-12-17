"""P0-1: an expired cloud session starts HA's reauth with a QR code; local paths never stop."""
from __future__ import annotations

from dataclasses import dataclass

import pytest
from homeassistant.helpers import issue_registry as ir

from custom_components.unihome.core.cloud import LiveCloudApi, LoginError, is_auth_error
from custom_components.unihome.config_flow import UniHomeConfigFlow
from unihome.core.types import TransportKind
from unihome.transports.base import TransportError
from unihome.transports.cloud import AccountSnapshot, AuthError

from tests.helpers import wait_until
from tests.ha.conftest import light_info
from .conftest import DOMAIN, ApiCloudTransport, FakeSessionApi, cloud_plug, stored_account


@dataclass
class _Start:
    flow_id: str
    method: str
    url: str
    qr_image_url: str
    expires_in: float = 300.0


@dataclass
class _Status:
    flow_id: str
    method: str
    state: str
    error: str = ""


class QrLogin:
    last: QrLogin | None = None
    new_api: FakeSessionApi | None = None

    def __init__(self, region, store) -> None:
        self.region, self.store, self.state, self.n = region, store, "pending", 0
        QrLogin.last = self

    async def start(self, method="qr"):
        self.n += 1
        return _Start(f"f{self.n}", method, "https://account.example/qr-login",
                      "https://account.example/qr.png")

    async def poll(self, fid):
        return _Status(fid, "qr", self.state)

    def take_api(self, fid):
        QrLogin.new_api = FakeSessionApi("new")
        return QrLogin.new_api


async def _setup(harness):
    old = FakeSessionApi("old")

    async def sync(api, region):
        return AccountSnapshot(region=region, auth_style="legacy", user_id="4242",
                               devices=[cloud_plug()], homes=[])

    async def fetch_qr(url):
        return "data:image/png;base64,QUFB"

    harness.store_mem["unihome.cloud_account"] = stored_account(
        [{"did": "2001", "model": "fake.plug.v1", "name": "Cloud Plug", "protocol": "wifi"}])
    harness.store_mem["unihome.cloud_token"] = {"kind": "legacy", "note": "fake session"}
    harness.account_kw = {"login_factory": QrLogin, "sync": sync, "fetch_qr": fetch_qr,
                          "restore": lambda region, store: old}
    harness.add(TransportKind.XIAOMIHUB, [light_info()], state={("1001", 2, 1): True, ("1001", 2, 2): 50})
    harness.probe_open.add(("127.0.0.1", 1883))
    harness.add(TransportKind.CLOUD_HTTP, [cloud_plug()])
    harness.custom[TransportKind.CLOUD_HTTP] = lambda ctx, spec: ApiCloudTransport(
        ctx.bus, TransportKind.CLOUD_HTTP, spec["devices"], session=ctx.options["session"])
    entry = await harness.setup(mode="cloud")
    return entry, old


def flow_for(hass, entry) -> UniHomeConfigFlow:
    flow = UniHomeConfigFlow()
    flow.hass = hass
    flow.context = {"source": "reauth", "entry_id": entry.entry_id}
    return flow


def test_auth_error_is_found_through_wrapping():
    try:
        try:
            raise AuthError("session rejected")
        except AuthError as e:
            raise TransportError("get 1: all paths failed") from e
    except TransportError as wrapped:
        assert is_auth_error(wrapped)
    assert not is_auth_error(TransportError("timeout"))
    assert not is_auth_error(None)


async def test_expired_session_reauth_with_qr_resumes_cloud_without_reload(hass, harness):
    entry, old = await _setup(harness)
    rt = entry.runtime_data
    cloud = harness.transports[TransportKind.CLOUD_HTTP]
    assert isinstance(cloud.api, LiveCloudApi)
    assert await rt.hub.get("2001", 2, 1) == 7

    old.dead = True
    try:
        await rt.hub.get("2001", 2, 1)
    except Exception as e:
        assert is_auth_error(e)
    else:
        raise AssertionError("the cloud read should fail")
    # reauth started once, repair issue raised, and the account knows
    assert hass.data["_reauth"] == [{"entry_id": entry.entry_id}]
    assert (DOMAIN, "login_expired") in ir.issues(hass)
    assert rt.account.summary()["needs_reauth"] is True
    with pytest.raises(TransportError) as err:
        await rt.hub.get("2001", 2, 1)
    assert is_auth_error(err.value)
    assert len(hass.data["_reauth"]) == 1
    # local paths keep going
    hub_t = harness.transports[TransportKind.XIAOMIHUB]
    await rt.async_set("1001", {(2, 1): False})
    assert hub_t.started and hub_t.state[("1001", 2, 1)] is False

    flow = flow_for(hass, entry)
    res = await flow.async_step_reauth({"mode": "cloud"})
    assert res["type"] == "form" and res["step_id"] == "reauth_confirm"
    assert res["description_placeholders"] == {"qr": "data:image/png;base64,QUFB",
                                               "url": "https://account.example/qr-login"}
    res = await flow.async_step_reauth_confirm({})
    assert res["errors"] == {"base": "scan_pending"}

    QrLogin.last.state = "done"
    res = await flow.async_step_reauth_confirm({})
    assert res == {"type": "abort", "reason": "reauth_successful"}
    new = QrLogin.new_api
    await wait_until(
        lambda: "/miotspec/prop/get" in new.calls and "2001" in rt.supervisor.reads.last_read,
        timeout=5.0,
    )
    await hass.async_block_till_done()

    assert hass.config_entries.reloads == 0
    assert entry.runtime_data is rt and hub_t.started
    assert (DOMAIN, "login_expired") not in ir.issues(hass)
    assert rt.account.summary()["needs_reauth"] is False
    assert old.closed
    assert "/home/device_list" in new.calls          # cloud transport resumed on the new session
    assert "/miotspec/prop/get" in new.calls         # and re-read the cloud device
    assert "2001" in rt.supervisor.reads.last_read
    assert await rt.hub.get("2001", 2, 1) == 7


async def test_expired_qr_shows_a_new_code(hass, harness):
    entry, old = await _setup(harness)
    flow = flow_for(hass, entry)
    await flow.async_step_reauth({})
    QrLogin.last.state = "expired"
    res = await flow.async_step_reauth_confirm({})
    assert res["errors"] == {"base": "qr_expired"} and res["step_id"] == "reauth_confirm"


async def test_reauth_without_running_entry_aborts(hass, harness):
    from homeassistant.config_entries import ConfigEntry

    entry = ConfigEntry(DOMAIN, data={"mode": "cloud"}, unique_id=DOMAIN)
    hass.config_entries.entries[entry.entry_id] = entry
    res = await flow_for(hass, entry).async_step_reauth({})
    assert res == {"type": "abort", "reason": "reauth_not_loaded"}


async def test_account_sync_auth_failure_also_reauths(hass, harness):
    entry, old = await _setup(harness)
    rt = entry.runtime_data

    async def bad_sync(api, region):
        raise AuthError("STS step returned no serviceToken")

    rt.account._sync = bad_sync
    with pytest.raises(LoginError, match="account sync failed") as sync_err:
        await rt.account.async_renew()
    assert isinstance(sync_err.value.__cause__, AuthError)
    assert hass.data["_reauth"] == [{"entry_id": entry.entry_id}]


async def test_oauth_reauth_uses_dedicated_reauth_oauth_step_without_qr(hass, harness):
    entry, _old = await _setup(harness)
    rt = entry.runtime_data
    rt.account.data["auth_style"] = "oauth"
    rt.account.methods = lambda _region: ("qr", "oauth")

    started: list[str] = []
    submitted: list[tuple[str, str]] = []
    state = {"val": "pending"}

    async def fake_start(region, method="qr"):
        started.append(method)
        return {"flow_id": f"oa-{len(started)}", "qr_image_url": "", "url": "https://oauth.example/login"}

    async def fake_poll(_fid):
        return {"state": state["val"]}

    async def fake_submit(fid, code_or_url):
        submitted.append((fid, code_or_url))
        if "OK" in code_or_url:
            return {"state": "done"}
        return {"state": "error"}

    rt.account.async_login_start = fake_start
    rt.account.async_login_poll = fake_poll
    rt.account.async_oauth_submit = fake_submit

    flow = flow_for(hass, entry)
    res = await flow.async_step_reauth({})
    assert res["type"] == "form" and res["step_id"] == "reauth_oauth"
    assert res["description_placeholders"] == {"url": "https://oauth.example/login"}
    assert "qr" not in res["description_placeholders"]
    assert started == ["oauth"]

    res = await flow.async_step_reauth_oauth({})
    assert res["type"] == "form" and res["step_id"] == "reauth_oauth"
    assert res["errors"] == {"base": "scan_pending"}

    res = await flow.async_step_reauth_oauth({"code_or_url": "bad"})
    assert res["type"] == "form" and res["step_id"] == "reauth_oauth"
    assert res["errors"] == {"base": "login_failed"}
    assert started == ["oauth", "oauth"]

    done = await flow.async_step_reauth_oauth({"code_or_url": "http://127.0.0.1/?code=OK"})
    assert done == {"type": "abort", "reason": "reauth_successful"}
    assert submitted[-1] == ("oa-2", "http://127.0.0.1/?code=OK")
    assert hass.config_entries.reloads == 0
