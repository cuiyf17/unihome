"""Edge-case coverage for sgcc.smcrypto curve arithmetic and sgcc.budget persistence."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from unihome.platforms.sgcc import budget, smcrypto as sm

P, N, G = sm._P, sm._N, sm._G


def _ref_add(a, b):
    """Plain affine reference addition used to check the Jacobian code paths."""
    if a is None:
        return b
    if b is None:
        return a
    (x1, y1), (x2, y2) = a, b
    if x1 == x2 and (y1 + y2) % P == 0:
        return None
    if a == b:
        lam = (3 * x1 * x1 + sm._A) * pow(2 * y1, -1, P) % P
    else:
        lam = (y2 - y1) * pow(x2 - x1, -1, P) % P
    x3 = (lam * lam - x1 - x2) % P
    return x3, (lam * (x1 - x3) - y1) % P


def _ref_mul(k, pt):
    out = None
    add = pt
    while k:
        if k & 1:
            out = _ref_add(out, add)
        add = _ref_add(add, add)
        k >>= 1
    return out


def test_jacobian_special_cases() -> None:
    assert sm._jdbl(None) is None
    assert sm._jdbl((5, 0, 1)) is None
    g = (G[0], G[1], 1)
    assert sm._jadd(None, g) == g
    assert sm._jadd(g, None) == g
    doubled = sm._jadd(g, g)
    assert sm._to_affine(doubled) == _ref_add(G, G)
    neg = (G[0], P - G[1], 1)
    assert sm._jadd(g, neg) is None
    assert sm._jadd_affine(None, G[0], G[1]) == (G[0], G[1], 1)
    assert sm._to_affine(sm._jadd_affine(g, G[0], G[1])) == _ref_add(G, G)
    assert sm._jadd_affine(g, G[0], P - G[1]) is None
    assert sm._to_affine(None) is None


def test_scalar_multiplication_matches_reference() -> None:
    assert sm._mul(0, G) is None
    assert sm._mul(5, None) is None
    assert sm._mul(1, G) == G
    pub = _ref_mul(0x1234567, G)
    for k in (2, 3, 15, 16, 17, 255, 0xDEADBEEF, N - 1, N + 5):
        assert sm._mul(k, pub) == _ref_mul(k, pub)
    # the generator table path, and an oversized scalar that skips it
    for k in (2, 0xABCDEF, N - 2):
        assert sm._mul(k, G) == _ref_mul(k, G)
    big = (1 << 300) + 12345
    assert sm._mul(big, G) == _ref_mul(big, G)
    # group order times a point is the point at infinity
    assert sm._mul(N, pub) is None
    assert sm._mul(N, G) is None


def test_public_key_parsing() -> None:
    priv = 0x5EED
    hex_key = sm.sm2_public_from_private(priv)
    assert sm.parse_public_key(hex_key) == sm.parse_public_key(hex_key[2:])
    with pytest.raises(ValueError, match="length"):
        sm.parse_public_key("")
    with pytest.raises(ValueError, match="length"):
        sm.parse_public_key("04" + "00" * 10)
    with pytest.raises(ValueError, match="not on curve"):
        sm.parse_public_key("04" + "11" * 64)


def test_sm2_roundtrip_and_failure_modes() -> None:
    priv = 0xC0FFEE
    pub = sm.sm2_public_from_private(priv)
    msg = b"hello 95598"
    raw = sm.sm2_encrypt_raw(msg, pub)
    assert sm.sm2_decrypt_raw(raw, priv) == msg
    assert sm.sm2_encrypt_site("abc", pub).startswith("04")
    tampered = raw[:-1] + bytes([raw[-1] ^ 1])
    with pytest.raises(ValueError, match="MAC check"):
        sm.sm2_decrypt_raw(tampered, priv)
    # a ciphertext whose C1 is the point at infinity cannot be decrypted
    with pytest.raises(ValueError, match="invalid SM2 point"):
        sm.sm2_decrypt_raw(bytes(64) + raw[64:], priv)


def test_sm2_encrypt_retries_on_all_zero_kdf(monkeypatch: pytest.MonkeyPatch) -> None:
    pub = sm.sm2_public_from_private(7)
    calls = {"n": 0}
    real = sm._kdf

    def fake_kdf(z: bytes, klen: int) -> bytes:
        calls["n"] += 1
        return bytes(klen) if calls["n"] == 1 else real(z, klen)

    monkeypatch.setattr(sm, "_kdf", fake_kdf)
    blob = sm.sm2_encrypt_raw(b"hello", pub)
    assert calls["n"] == 2
    assert sm.sm2_decrypt_raw(blob, 7) == b"hello"
    # a caller-supplied nonce that yields an all-zero keystream is rejected
    calls["n"] = 0
    monkeypatch.setattr(sm, "_kdf", lambda z, klen: bytes(klen))
    with pytest.raises(ValueError, match="all zeroes"):
        sm.sm2_encrypt_raw(b"x", pub, k=3)


def test_sm4_helpers() -> None:
    with pytest.raises(ValueError, match="too short"):
        sm.sm4_encrypt_b64("x", "short")
    key = sm.random_key(32)
    assert len(key) == 32 and set(key) <= set("0123456789abcdef")
    assert sm.sm4_decrypt_b64(sm.sm4_encrypt_b64("héllo", key), key) == "héllo"
    assert sm.sm3_hex("abc") == sm.sm3_hex(b"abc")


def test_budget_state_machine(tmp_path: Path) -> None:
    today = "2026-12-03"
    assert budget._normalize("junk", today) == {"date": today, "count": 0}
    assert budget._normalize({"date": today, "count": -1}, today)["count"] == 0
    assert budget._normalize({"date": "old", "count": 2}, today)["count"] == 0
    assert budget._normalize({"date": today, "count": 2}, today)["count"] == 2
    ok, st = budget.consume({"date": today, "count": 2}, today, budget=2)
    assert (ok, st["count"]) == (False, 2)
    ok, st = budget.consume(None, today, budget=-5)
    assert ok is False


def test_budget_persistence_and_status(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "budget.json"
    assert budget.load_state(path) == {}
    path.parent.mkdir()
    path.write_text("{oops", encoding="utf-8")
    assert budget.load_state(path) == {}
    now = time.mktime((2026, 12, 3, 12, 0, 0, 0, 0, -1))
    assert budget.try_consume(path, now, budget=2) == (True, 1, 2)
    assert budget.try_consume(path, now, budget=2) == (True, 2, 2)
    assert budget.try_consume(path, now, budget=2) == (False, 2, 2)
    assert json.loads(path.read_text(encoding="utf-8"))["count"] == 2
    status = budget.budget_status(path, now, budget=2)
    assert status == {"date": "2026-12-03", "used": 2, "budget": 2, "remaining": 0}
    assert budget.budget_status(path, now + 86400 * 2)["used"] == 0
    assert isinstance(budget._today(), str)
