"""Clean-room Tuya LAN cryptographic primitives delegated to Rust ``unihome_core``."""
from __future__ import annotations

import contextlib
import hashlib
import hmac

from unihome.core.native import get_native_core

UDP_KEY: bytes = hashlib.md5(b"yGAdlopoPVldABfn").digest()
AES_BLOCK_SIZE = 16
GCM_IV_LEN = 12
GCM_TAG_LEN = 16
_PAD_BYTES: tuple[bytes, ...] = (b"", *(bytes([i]) * i for i in range(1, 17)))


class TuyaCryptoError(ValueError):
    """Invalid key, padding, authentication tag, or ciphertext length."""


def coerce_local_key(key: str | bytes | bytearray) -> bytes:
    """Normalize a 16-byte Tuya local key from bytes or string."""
    if isinstance(key, (bytes, bytearray)):
        raw = bytes(key)
    elif isinstance(key, str):
        raw = key.encode("utf-8")
        if len(raw) == 32:
            with contextlib.suppress(ValueError):
                raw = bytes.fromhex(key)
    else:
        raise TuyaCryptoError(f"unsupported local_key type: {type(key).__name__}")
    if len(raw) != AES_BLOCK_SIZE:
        raise TuyaCryptoError(f"Tuya local_key must be 16 bytes, got {len(raw)}")
    return raw


def pkcs7_pad(data: bytes, block_size: int = AES_BLOCK_SIZE) -> bytes:
    """Apply PKCS#7 padding for *block_size*."""
    pad_len = block_size - (len(data) % block_size)
    return data + _PAD_BYTES[pad_len]


def pkcs7_unpad(data: bytes, block_size: int = AES_BLOCK_SIZE, *, verify: bool = True) -> bytes:
    """Strip and validate PKCS#7 padding."""
    if not data or len(data) % block_size != 0:
        raise TuyaCryptoError(f"invalid padded length: {len(data)}")
    pad_len = data[-1]
    if pad_len < 1 or pad_len > block_size:
        raise TuyaCryptoError(f"invalid PKCS#7 padding length: {pad_len}")
    if verify and not hmac.compare_digest(data[-pad_len:], _PAD_BYTES[pad_len]):
        raise TuyaCryptoError("invalid PKCS#7 padding bytes")
    return data[:-pad_len]


def aes_ecb_encrypt(key: bytes, plain: bytes, *, pad: bool = True) -> bytes:
    """Encrypt *plain* using Rust AES-128-ECB."""
    try:
        return get_native_core().tuya_aes_ecb_encrypt(bytes(key), bytes(plain), bool(pad))
    except ValueError as exc:
        raise TuyaCryptoError(str(exc)) from exc


def aes_ecb_decrypt(key: bytes, ciphertext: bytes, *, unpad: bool = True) -> bytes:
    """Decrypt *ciphertext* using Rust AES-128-ECB."""
    try:
        return get_native_core().tuya_aes_ecb_decrypt(bytes(key), bytes(ciphertext), bool(unpad))
    except ValueError as exc:
        raise TuyaCryptoError(str(exc)) from exc


def aes_gcm_encrypt(
    key: bytes,
    plain: bytes,
    iv: bytes,
    *,
    aad: bytes = b"",
) -> tuple[bytes, bytes]:
    """Encrypt *plain* with Rust AES-128-GCM and return ``(ciphertext, tag)``."""
    try:
        return get_native_core().tuya_aes_gcm_encrypt(
            bytes(key), bytes(plain), bytes(iv), bytes(aad) if aad else None
        )
    except ValueError as exc:
        raise TuyaCryptoError(str(exc)) from exc


def aes_gcm_decrypt(
    key: bytes,
    ciphertext: bytes | bytearray | memoryview,
    iv: bytes | bytearray | memoryview,
    tag: bytes,
    *,
    aad: bytes | bytearray | memoryview = b"",
) -> bytes:
    """Decrypt *ciphertext* with Rust AES-128-GCM and verify *tag* and *aad*."""
    try:
        return get_native_core().tuya_aes_gcm_decrypt(
            bytes(key),
            bytes(ciphertext),
            bytes(iv),
            bytes(tag),
            bytes(aad) if aad else None,
        )
    except ValueError as exc:
        raise TuyaCryptoError(str(exc)) from exc


def hmac_sha256(key: bytes, data: bytes | bytearray | memoryview) -> bytes:
    """Compute 32-byte HMAC-SHA256 digest in Rust."""
    return get_native_core().tuya_hmac_sha256(bytes(key), bytes(data))


def crc32_u32(data: bytes | bytearray | memoryview) -> int:
    """Compute unsigned 32-bit CRC-32 checksum in Rust."""
    return int(get_native_core().tuya_crc32(bytes(data)))


def xor_bytes(a: bytes, b: bytes) -> bytes:
    """XOR two equal-length byte sequences."""
    n = len(a)
    if n != len(b):
        raise TuyaCryptoError(f"XOR length mismatch: {n} != {len(b)}")
    if n == 0:
        return b""
    return (int.from_bytes(a, "big") ^ int.from_bytes(b, "big")).to_bytes(n, "big")


def derive_session_key(
    local_key: bytes,
    client_nonce: bytes,
    device_nonce: bytes,
    *,
    version: str = "3.4",
) -> bytes:
    """Derive the 16-byte v3.4/v3.5 session key via Rust ``unihome_core``."""
    try:
        return get_native_core().tuya_derive_session_key(
            bytes(local_key), bytes(client_nonce), bytes(device_nonce), str(version)
        )
    except ValueError as exc:
        raise TuyaCryptoError(str(exc)) from exc
