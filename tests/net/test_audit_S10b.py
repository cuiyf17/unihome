"""Audit regression tests for S10b net & mqtt fixes (R1[126], R1[186], R1[201], R2[33])."""
from __future__ import annotations

import asyncio
import logging

import pytest

import unihome.net.engine as net_engine
from unihome.net.engine import validate_host
from unihome.net.mqtt import MqttClient, MqttEncodeError


# ---------------------------------------------------------------------------
# R1[186]: validate_host restricts IPv6 zone ID charset
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("fe80::1%eth0", "fe80::1%eth0"),
        ("[fe80::1%en0]", "fe80::1%en0"),
        ("fe80::1%br-lan.1", "fe80::1%br-lan.1"),
        ("fe80::1%12", "fe80::1%12"),
    ],
)
def test_validate_host_accepts_safe_ipv6_zone_ids(raw: str, expected: str) -> None:
    assert validate_host(raw) == expected


@pytest.mark.parametrize(
    "bad",
    [
        "fe80::1%eth0;id",
        "[fe80::1%eth0;id]",
        "fe80::1%eth0\nfoo",
        "[fe80::1%eth0\nfoo]",
        "fe80::1%eth0 bar",
        "fe80::1%-eth0",
        "fe80::1%eth0$x",
    ],
)
def test_validate_host_rejects_unsafe_ipv6_zone_ids(bad: str) -> None:
    with pytest.raises(ValueError):
        validate_host(bad)


# ---------------------------------------------------------------------------
# R1[126]: MqttClient.publish QoS 1 raises MqttEncodeError immediately
# ---------------------------------------------------------------------------


async def test_mqtt_publish_qos1_encode_error_raises_immediately_without_polluting_inflight() -> None:
    client = MqttClient("127.0.0.1", 1883, client_id="test-c1", ack_timeout=5.0)
    bad_topic = "a" * 70_000
    with pytest.raises(MqttEncodeError):
        await asyncio.wait_for(client.publish(bad_topic, b"hi", qos=1), timeout=0.5)
    assert client._inflight == {}
    assert client._acks == {}


# ---------------------------------------------------------------------------
# R1[201]: MqttClient.subscribe_many warns on all MQTT 5.0 >= 0x80 refusal codes
# ---------------------------------------------------------------------------


async def test_mqtt_subscribe_many_warns_on_mqtt5_refusal_codes(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    client = MqttClient("127.0.0.1", 1883, client_id="test-c2")

    class _FakeSession:
        async def subscribe(self, _batch, _to):
            return [0x00, 0x87, 0x8F]

    client.session = _FakeSession()  # type: ignore[assignment]
    codes = await client.subscribe_many({"ok/topic": 0, "denied/topic": 1, "bad/topic": 0})
    assert codes == [0x00, 0x87, 0x8F]
    assert "denied/topic" in caplog.text
    assert "bad/topic" in caplog.text
    assert "ok/topic" not in caplog.text


# ---------------------------------------------------------------------------
# R2[33]: make_lazy_getattr removed once all callers switched to static imports
# ---------------------------------------------------------------------------


def test_make_lazy_getattr_removed() -> None:
    assert not hasattr(net_engine, "make_lazy_getattr")
    assert not hasattr(net_engine, "importlib")
