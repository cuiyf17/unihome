"""Haier uHome TCP 56800 local LAN binary frame codec & AES-128-CBC crypto."""

from __future__ import annotations

import binascii
from dataclasses import dataclass
import functools
import hashlib
import hmac
import os
import struct
from typing import Any

from unihome.core.native import NativeKernelUnavailableError, get_native_core
from unihome.net import jsonwire as _jsonwire

try:
    _hnc = get_native_core()
    _NATIVE_AES_CBC_ENCRYPT = getattr(_hnc, "aes_cbc_encrypt", None)
    _NATIVE_AES_CBC_DECRYPT = getattr(_hnc, "aes_cbc_decrypt", None)
except NativeKernelUnavailableError:
    _NATIVE_AES_CBC_ENCRYPT = None
    _NATIVE_AES_CBC_DECRYPT = None

UHOME_PORT = 56800
FRAME_MAGIC = b"\xaa\x55"
FRAME_VERSION = 1

MSG_HELLO = 0x01
MSG_HELLO_ACK = 0x02
MSG_STATUS_REQ = 0x03
MSG_STATUS_RSP = 0x04
MSG_SET_REQ = 0x05
MSG_SET_RSP = 0x06

_HDR_STRUCT = struct.Struct("!2sBBHH")  # magic(2), version(1), msg_type(1), seq(2), payload_len(2)
_HDR_LEN = _HDR_STRUCT.size
_U16_BE = struct.Struct("!H")
_IV_LEN = 16
_PAD_BYTES: tuple[bytes, ...] = (b"", *(bytes([i]) * i for i in range(1, 17)))


class HaierProtocolError(ValueError):
    """Malformed or corrupted uHome LAN frame."""


@dataclass(frozen=True, slots=True)
class UHomeFrame:
    """Decoded uHome TCP frame."""

    version: int
    msg_type: int
    seq: int
    encrypted: bool
    payload: bytes


def crc16_ccitt(data: bytes | bytearray | memoryview) -> int:
    """Compute CRC-16/CCITT-FALSE over *data*."""
    return binascii.crc_hqx(data, 0xFFFF)


def derive_aes_key(key: str | bytes | None) -> bytes | None:
    """Derive a 16-byte AES-128 key from hex, bytes, or passphrase (None = plaintext)."""
    if not key:
        return None
    if isinstance(key, bytes):
        if len(key) == 16:
            return key
        return hashlib.sha256(key).digest()[:16]
    text = key.strip()
    if len(text) == 32:
        try:
            return bytes.fromhex(text)
        except ValueError:
            pass
    return hashlib.sha256(text.encode("utf-8")).digest()[:16]


@functools.lru_cache(maxsize=32)
def _aes_algorithm(aes_key: bytes) -> Any:
    from cryptography.hazmat.primitives.ciphers import algorithms

    return algorithms.AES(aes_key)


def _encrypt_payload(plain: bytes, aes_key: bytes, iv: bytes | None) -> bytes:
    iv_bytes = iv if iv is not None else os.urandom(_IV_LEN)
    if len(iv_bytes) != _IV_LEN:
        raise HaierProtocolError(f"invalid AES IV length: {len(iv_bytes)}")
    if _NATIVE_AES_CBC_ENCRYPT is not None and len(aes_key) == 16:
        try:
            return bytes(iv_bytes) + _NATIVE_AES_CBC_ENCRYPT(aes_key, iv_bytes, plain, True)
        except Exception as err:
            raise HaierProtocolError(f"AES encrypt failed: {err}") from err
    from cryptography.hazmat.primitives.ciphers import Cipher, modes

    pad_len = 16 - (len(plain) & 15)
    padded = plain + _PAD_BYTES[pad_len]
    enc = Cipher(_aes_algorithm(aes_key), modes.CBC(iv_bytes)).encryptor()
    return iv_bytes + enc.update(padded) + enc.finalize()


def _decrypt_payload(blob: bytes | bytearray | memoryview, aes_key: bytes) -> bytes:
    if len(blob) < _IV_LEN + 16:
        raise HaierProtocolError("encrypted payload too short")
    if _NATIVE_AES_CBC_DECRYPT is not None and len(aes_key) == 16:
        own_v = not isinstance(blob, memoryview)
        mv = memoryview(blob) if own_v else blob
        iv_v = None
        ct_v = None
        try:
            iv_v = mv[:_IV_LEN]
            ct_v = mv[_IV_LEN:]
            return _NATIVE_AES_CBC_DECRYPT(aes_key, iv_v, ct_v, True)
        except Exception as err:
            raise HaierProtocolError(f"AES decrypt/padding failed: {err}") from err
        finally:
            if ct_v is not None:
                ct_v.release()
            if iv_v is not None:
                iv_v.release()
            if own_v:
                mv.release()
    from cryptography.hazmat.primitives.ciphers import Cipher, modes

    own_view = not isinstance(blob, memoryview)
    view = memoryview(blob) if own_view else blob
    iv_view = None
    cipher_view = None
    try:
        iv_view = view[:_IV_LEN]
        cipher_view = view[_IV_LEN:]
        dec = Cipher(_aes_algorithm(aes_key), modes.CBC(iv_view)).decryptor()
        padded = dec.update(cipher_view) + dec.finalize()
    except ValueError as err:
        raise HaierProtocolError(f"AES decrypt/padding failed: {err}") from err
    finally:
        if cipher_view is not None:
            cipher_view.release()
        if iv_view is not None:
            iv_view.release()
        if own_view:
            view.release()
    if not padded or (len(padded) & 15):
        raise HaierProtocolError("AES decrypt/padding failed: invalid padded length")
    pad_len = padded[-1]
    if pad_len < 1 or pad_len > 16 or not hmac.compare_digest(padded[-pad_len:], _PAD_BYTES[pad_len]):
        raise HaierProtocolError("AES decrypt/padding failed: invalid padding bytes")
    return padded[:-pad_len]


def pack_frame(
    seq: int,
    msg_type: int,
    payload: bytes | dict[str, Any],
    *,
    aes_key: bytes | None = None,
    iv: bytes | None = None,
) -> bytes:
    """Encode a framed uHome packet: header + optional encrypted body + CRC16."""
    raw = (
        _jsonwire.dumps_bytes(payload, ensure_ascii=False)
        if isinstance(payload, dict)
        else payload
    )
    if aes_key is not None:
        flags_type = msg_type | 0x80
        body = _encrypt_payload(raw, aes_key, iv)
    else:
        flags_type = msg_type & 0x7F
        body = raw
    hdr = _HDR_STRUCT.pack(FRAME_MAGIC, FRAME_VERSION, flags_type, seq & 0xFFFF, len(body))
    crc = binascii.crc_hqx(body, binascii.crc_hqx(hdr, 0xFFFF))
    return hdr + body + _U16_BE.pack(crc)


def unpack_frame(
    buf: bytes | bytearray | memoryview,
    *,
    aes_key: bytes | None = None,
) -> tuple[UHomeFrame, int]:
    """Decode one frame from *buf*, returning ``(frame, bytes_consumed)``."""
    own_view = not isinstance(buf, memoryview)
    view = memoryview(buf) if own_view else buf
    body_view: memoryview | None = None
    try:
        if len(view) < _HDR_LEN + 2:
            raise HaierProtocolError("incomplete frame")
        magic, version, flags_type, seq, length = _HDR_STRUCT.unpack_from(view, 0)
        if magic != FRAME_MAGIC:
            raise HaierProtocolError(f"bad magic {magic!r}")
        if version != FRAME_VERSION:
            raise HaierProtocolError(f"unsupported frame version {version}")
        body_end = _HDR_LEN + length
        total = body_end + 2
        if len(view) < total:
            raise HaierProtocolError("truncated frame body")
        (got_crc,) = _U16_BE.unpack_from(view, body_end)
        if crc16_ccitt(view[:body_end]) != got_crc:
            raise HaierProtocolError("CRC16 mismatch")
        encrypted = bool(flags_type & 0x80)
        msg_type = flags_type & 0x7F
        body_view = view[_HDR_LEN:body_end]
        if encrypted:
            if aes_key is None:
                raise HaierProtocolError("encrypted frame received without key")
            body = _decrypt_payload(body_view, aes_key)
        elif aes_key is not None:
            # A device with a key never sends plaintext; accepting it would let anyone on the TCP
            # path downgrade or forge replies (same rule as encrypted BTHome frames).
            raise HaierProtocolError("plaintext frame rejected: a key is configured")
        else:
            body = bytes(body_view)
        return UHomeFrame(version=version, msg_type=msg_type, seq=seq, encrypted=encrypted, payload=body), total
    finally:
        if body_view is not None:
            body_view.release()
        if own_view:
            view.release()


def decode_json_payload(frame: UHomeFrame) -> dict[str, Any]:
    """Parse JSON body from a decoded :class:`UHomeFrame`."""
    try:
        obj = _jsonwire.loads(frame.payload)
    except ValueError as err:
        raise HaierProtocolError(f"invalid frame JSON: {err}") from err
    if not isinstance(obj, dict):
        raise HaierProtocolError("frame JSON must be an object")
    return obj


def build_hello_payload(mac: str = "") -> dict[str, Any]:
    return {"op": "hello", "proto": "uhome-lan", "mac": mac}


def build_status_payload(mac: str = "") -> dict[str, Any]:
    return {"op": "status", "mac": mac}


def build_command_payload(attrs: dict[str, Any], mac: str = "") -> dict[str, Any]:
    return {"op": "set", "mac": mac, "attrs": dict(attrs)}
