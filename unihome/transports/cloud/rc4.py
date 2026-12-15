"""RC4 request signing for the legacy api.io.mi.com endpoints.

Scheme (as implemented by python-miio / hass-xiaomi-miot):

* ``nonce``        = b64(8 random bytes || big-endian uint32(unix_minutes))
* ``signed_nonce`` = b64(sha256(b64d(ssecurity) || b64d(nonce)))
* the stream cipher is RC4 keyed with b64d(signed_nonce), first 1024 bytes dropped
* ``signature``    = b64(sha1("METHOD&/path&k=v&...&signed_nonce"))
* request: add ``rc4_hash__`` (signature over the clear params), encrypt every
  value, then add ``signature`` (over the encrypted params), ``ssecurity`` and
  ``_nonce``. The response body is b64 of the RC4-encrypted JSON.
"""
from __future__ import annotations

import base64
import os
import time
from collections.abc import Callable, Mapping

from unihome.core.native import get_native_core

_DROP = 1024


class RC4:
    """RC4 stream cipher wrapper delegating keystream generation to Rust ``unihome_core``."""

    __slots__ = ("_key", "_offset")

    def __init__(self, key: bytes) -> None:
        if not key:
            raise ValueError("empty RC4 key")
        self._key = bytes(key)
        self._offset = 0

    def drop(self, n: int = _DROP) -> None:
        """Advance the keystream offset by *n* bytes."""
        self._offset += max(0, int(n))

    def crypt(self, data: bytes) -> bytes:
        raw = bytes(data)
        out = get_native_core().rc4_drop(self._key, self._offset, raw)
        self._offset += len(raw)
        return out


def _crypt_raw(key: bytes, data: bytes) -> bytes:
    return get_native_core().rc4_drop(bytes(key), _DROP, bytes(data))


def make_nonce(now: float | None = None, rand: Callable[[int], bytes] = os.urandom) -> str:
    minutes = int((time.time() if now is None else now) // 60)
    return base64.b64encode(rand(8) + minutes.to_bytes(4, "big")).decode()


def sign_nonce(ssecurity: str, nonce: str) -> str:
    return get_native_core().rc4_sign_nonce(str(ssecurity), str(nonce))


def encrypt(signed_nonce: str, text: str) -> str:
    return get_native_core().rc4_encrypt_b64(str(signed_nonce), str(text).encode("utf-8"))


def decrypt(signed_nonce: str, b64: str | bytes) -> bytes:
    raw_b64 = b64.encode("ascii") if isinstance(b64, str) else bytes(b64)
    return get_native_core().rc4_decrypt_b64(str(signed_nonce), raw_b64)


def signature(method: str, path: str, signed_nonce: str, params: Mapping[str, str]) -> str:
    """``path`` is the API path below ``/app``, e.g. ``/miotspec/prop/get``."""
    pairs = [(str(k), str(v)) for k, v in params.items()]
    return get_native_core().rc4_signature(str(method), str(path), str(signed_nonce), pairs)


def encrypt_params(
    method: str, path: str, ssecurity: str, nonce: str, params: Mapping[str, str]
) -> tuple[dict[str, str], str]:
    """Return (wire params, signed_nonce). signed_nonce is needed to decrypt the reply."""
    pairs = [(str(k), str(v)) for k, v in params.items()]
    out_pairs, sn = get_native_core().rc4_encrypt_params(
        str(method), str(path), str(ssecurity), str(nonce), pairs
    )
    return dict(out_pairs), sn
