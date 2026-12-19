"""Unit tests for Xiaomi Cloud vacuum map snapshots (core/vacuum_map.py & vacuum.py)."""
from __future__ import annotations

import base64
import json
import sys
import time
import zlib
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from custom_components.unihome.core.vacuum_map import (
    VacuumMapClient,
    VacuumMapError,
    VacuumMapSource,
    _decode_map,
    _fds_url,
    _retry_after,
    _signed_download,
    vacuum_map_cloud_scope,
)


def _encode_map(obj: Any) -> bytearray:
    raw = json.dumps(obj).encode("utf-8")
    return bytearray(base64.b64encode(zlib.compress(raw)))


class _FakeHass:
    async def async_add_executor_job(self, func, *args):
        return func(*args)


class _FakeApi:
    def __init__(self, region: str = "cn", user_id: str = "12345", responses: list[Any] | None = None) -> None:
        self.auth = SimpleNamespace(
            endpoints=SimpleNamespace(region=region),
            user_id=user_id,
        )
        self.responses = list(responses or [])
        self.calls: list[str] = []

    async def get_interim_file_url(self, obj_name: str) -> Any:
        self.calls.append(obj_name)
        if not self.responses:
            raise AssertionError("unexpected get_interim_file_url call")
        return self.responses.pop(0)


def _signed_resp(url: str, expires_time: float | int) -> dict[str, Any]:
    return {
        "code": 0,
        "result": {
            "url": url,
            "method": "GET",
            "expires_time": expires_time,
        },
    }


def test_fds_url_validation() -> None:
    good = "https://cnbj1-fusion.fds.api.xiaomi.com/bucket/map.bin?Expires=1&Signature=abc%2Bdef"
    parsed = _fds_url(good)
    assert str(parsed) == good

    for bad in (
        "",
        "http://cnbj1-fusion.fds.api.xiaomi.com/bucket/map.bin",
        "https://evil.example.com/bucket/map.bin",
        "https://cnbj1-fusion.fds.api.xiaomi.com/",
        "https://cnbj1-fusion.fds.api.xiaomi.com/bucket/map.bin#frag",
        "https://cnbj1-fusion.fds.api.xiaomi.com/bucket/map.bin\n",
        123,
    ):
        with pytest.raises(VacuumMapError):
            _fds_url(bad)


def test_signed_download_validation() -> None:
    now = time.time()
    good_url = "https://cnbj1.fds.api.xiaomi.com/m/obj"
    url, exp = _signed_download(_signed_resp(good_url, now + 120))
    assert str(url) == good_url
    assert exp > now

    # Epoch milliseconds
    _, exp_ms = _signed_download(_signed_resp(good_url, (now + 120) * 1000))
    assert exp_ms == pytest.approx(now + 120, abs=1.0)

    for bad in (
        {"code": -1, "result": {"url": good_url, "expires_time": now + 120}},
        {"code": True, "result": {"url": good_url, "expires_time": now + 120}},
        {"code": 0, "result": {"url": good_url, "method": "POST", "expires_time": now + 120}},
        _signed_resp(good_url, now - 10),
        _signed_resp(good_url, True),
        _signed_resp(good_url, float("nan")),
        _signed_resp(good_url, "bad"),
    ):
        with pytest.raises(VacuumMapError):
            _signed_download(bad)


def test_retry_after_parsing() -> None:
    assert _retry_after(None) is None
    assert _retry_after("") is None
    assert _retry_after("42") == 42.0
    assert _retry_after("not-a-date") is None
    parsed = _retry_after("Wed, 21 Oct 2030 07:28:00 GMT")
    assert parsed is not None and parsed > 0


def test_decode_map_validation() -> None:
    payload = {"width": 100, "height": 80, "rooms": [1, 2]}
    assert _decode_map(_encode_map(payload)) == payload

    # Non-dict JSON
    with pytest.raises(VacuumMapError):
        _decode_map(_encode_map([1, 2, 3]))
    # Trailing bytes after zlib stream
    bad_trail = bytearray(base64.b64encode(zlib.compress(b"{}") + b"junk"))
    with pytest.raises(VacuumMapError):
        _decode_map(bad_trail)
    # Invalid base64
    with pytest.raises(VacuumMapError):
        _decode_map(bytearray(b"!!!not-base64!!!"))


def test_vacuum_map_cloud_scope() -> None:
    api = _FakeApi(region="de", user_id="9988")
    assert vacuum_map_cloud_scope(api) == ("de", "9988")
    assert vacuum_map_cloud_scope(None) == ("", "")


async def test_client_caches_url_and_resigns_once_on_403(monkeypatch: pytest.MonkeyPatch) -> None:
    now = time.time()
    url1 = "https://cnbj1.fds.api.xiaomi.com/m/obj1"
    url2 = "https://cnbj1.fds.api.xiaomi.com/m/obj2"
    api = _FakeApi(responses=[_signed_resp(url1, now + 120), _signed_resp(url2, now + 120)])
    client = VacuumMapClient(_FakeHass())

    downloads: list[tuple[str, int, bytearray]] = [
        (url1, 200, _encode_map({"step": 1})),
        (url1, 403, bytearray()),
        (url2, 200, _encode_map({"step": 2})),
    ]

    async def _fake_dl(url):
        exp_url, st, body = downloads.pop(0)
        assert str(url) == exp_url
        return st, body

    monkeypatch.setattr(client, "_async_download", _fake_dl)

    assert await client.async_fetch(api, "map/obj") == {"step": 1}
    assert api.calls == ["map/obj"]

    # Second call reuses url1 -> gets 403 -> re-signs once -> succeeds with url2
    assert await client.async_fetch(api, "map/obj") == {"step": 2}
    assert api.calls == ["map/obj", "map/obj"]


async def test_client_invalidates_on_scope_change(monkeypatch: pytest.MonkeyPatch) -> None:
    now = time.time()
    url1 = "https://cnbj1.fds.api.xiaomi.com/m/obj1"
    api = _FakeApi(responses=[_signed_resp(url1, now + 120)])
    client = VacuumMapClient(_FakeHass())

    async def _fake_dl(url):
        api.auth.user_id = "other-user"
        return 200, _encode_map({"ok": True})

    monkeypatch.setattr(client, "_async_download", _fake_dl)
    with pytest.raises(VacuumMapError, match="scope changed"):
        await client.async_fetch(api, "map/obj")


async def test_source_backoff_and_retry_after(monkeypatch: pytest.MonkeyPatch) -> None:
    t_now = 100.0
    src = VacuumMapSource(_FakeHass(), clock=lambda: t_now)
    src.client.async_fetch = AsyncMock(side_effect=VacuumMapError("rate limited", retry_after=45.0))
    assert await src.fetch(_FakeApi(), "m", 10.0) is None
    assert src.failures == 1
    assert src.retry_at == 120.0
    assert src.rate_limit_until == 145.0

    src.client.async_fetch = AsyncMock(return_value={"map": 1})
    assert await src.fetch(_FakeApi(), "m", 10.0) == {"map": 1}
    assert src.failures == 0
    assert src.retry_at == 0.0


def test_vacuum_entity_map_config_and_unrecorded_attr() -> None:
    stubs = str(Path(__file__).resolve().parents[1] / "ha" / "stubs")
    added = stubs not in sys.path
    if added:
        sys.path.insert(0, stubs)
    try:
        from custom_components.unihome.vacuum import UniHomeVacuum

        assert "map_data" in UniHomeVacuum._unrecorded_attributes

        vac = UniHomeVacuum.__new__(UniHomeVacuum)
        vac.did = "123456"
        vac.desc = SimpleNamespace(
            options={
                "vacuum_map_type": "interim_file",
                "vacuum_map_name": "{{ uid }}/{{ did }}/map",
                "vacuum_map_template": "{{ {'w': map_obj.width} }}",
                "vacuum_map_interval": 15,
            }
        )
        vac.rt = SimpleNamespace(
            option=lambda k, d=None: {
                "models": {
                    "xiaomi.vacuum.ov42gl": {"vacuum_map_interval": 20},
                }
            }
            if k == "customizes"
            else d,
            hub=SimpleNamespace(device=lambda did: SimpleNamespace(model="xiaomi.vacuum.ov42gl")),
        )
        cfg = vac._resolve_map_config()
        assert cfg["vacuum_map_type"] == "interim_file"
        assert cfg["vacuum_map_interval"] == 20
        assert cfg["vacuum_map_name"] == "{{ uid }}/{{ did }}/map"
    finally:
        if added and stubs in sys.path:
            sys.path.remove(stubs)
