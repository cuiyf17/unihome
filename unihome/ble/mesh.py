# ruff: noqa: E402, F401, F811, F821, F822
"""Bluetooth Mesh cryptography, passive/active PDUs, SAR, and Xiaomi vendor model.

* "Mesh 1.0": Xiaomi MiBeacon v5 frames with the mesh flag, handled by
  :mod:`unihome.ble.mibeacon` (``MiBeaconFrame.is_mesh``, ``mesh_info``).
* "Mesh 2.0": standard SIG Mesh. Derives keys (s1/k1/k2/k3/k4), verifies Secure
  Network Beacons, de-obfuscates and decrypts Network PDUs carried in ``0x2A``
  advertisements or ``0x1828`` GATT Proxy frames, decrypts the access layer
  (app key or device key, including segmented messages), builds segmented/unsegmented
  TX PDUs + GATT Proxy SAR chunks, correlates in-flight MIoT/SIG replies, and
  decodes Generic OnOff, Light Lightness, Light CTL, Light HSL, and Xiaomi vendor
  model (company id 0x038F, MIoT property/event/action messages).

Algorithms follow the public Bluetooth Mesh Profile 1.0.1 specification.
"""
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


import asyncio
import hmac
import logging
import struct
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from . import protocol_core as _pc
_load_split_part('_mesh_part_2', globals())

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.ciphers.aead import AESCCM
_load_split_part('_mesh_part_3', globals())
_load_split_part('_mesh_part_4', globals())


def build_segment_ack_pdu(
    *,
    net_key: bytes,
    iv_index: int,
    seq: int,
    src: int,
    dst: int,
    seq_zero: int,
    block_ack: int,
    obo: bool = False,
    ttl: int = 7,
    _k2: tuple[int, bytes, bytes] | None = None,
    _priv_enc: Any = None,
    _net_ccm: dict[int, AESCCM] | None = None,
    _pdu_codec: Any = None,
) -> bytes:
    """Build an encrypted SIG Mesh Lower Transport Segment Acknowledgment Network PDU (`CTL=1`)."""
    if not (1 <= src <= 0x7FFF) or not (1 <= dst <= 0x7FFF):
        return b""
    obo_seq_zero = ((1 if obo else 0) << 15) | ((seq_zero & 0x1FFF) << 2)
    lt_pdu = _ST_SEG_ACK.pack(obo_seq_zero, block_ack & 0xFFFFFFFF)
    return encrypt_network_pdu(
        net_key=net_key,
        iv_index=iv_index,
        ctl=True,
        ttl=ttl,
        seq=seq,
        src=src,
        dst=dst,
        transport_pdu=lt_pdu,
        is_proxy_config=False,
        _k2=_k2,
        _priv_enc=_priv_enc,
        _ccm=_net_ccm,
        _pdu_codec=_pdu_codec,
    )


def encode_miot_get(siid: int, piid: int) -> bytes:
    """Encode a Xiaomi vendor model ``0xC1038F`` MIoT Get Property payload."""
    return _pc.encode_miot_get_property(siid, piid)


def encode_miot_set(
    siid: int,
    piid: int,
    value: bytes,
    *,
    ack: bool = True,
    tid: int | None = None,
    miot_type: int | None = None,
) -> bytes:
    """Encode a Xiaomi vendor model ``0xC3038F``/``0xC4038F`` MIoT Set Property payload."""
    return _pc.encode_miot_set_property(
        siid,
        piid,
        value,
        ack=ack,
        tid=tid,
        miot_type=miot_type,
        pad_to_4=(miot_type is not None),
        omit_tail_when_no_tid=False,
    )


def rgb_to_hsl16(r: int, g: int, b: int) -> tuple[int, int, int]:
    """Convert 8-bit ``(r, g, b)`` into SIG Mesh ``(hue16, sat16, light16)``."""
    return _pc.rgb_to_hsl16(r, g, b)


def hsl16_to_rgb(hue16: int, sat16: int, light16: int) -> tuple[int, int, int]:
    """Convert SIG Mesh ``(hue16, sat16, light16)`` into 8-bit ``(r, g, b)``."""
    return _pc.hsl16_to_rgb(hue16, sat16, light16)


def rgb24_to_hsl16(rgb24: int) -> tuple[int, int, int]:
    """Convert packed 24-bit ``0xRRGGBB`` into SIG Mesh ``(hue16, sat16, light16)``."""
    return _pc.rgb24_to_hsl16(rgb24)


def hsl16_to_rgb24(hue16: int, sat16: int, light16: int) -> int:
    """Convert SIG Mesh ``(hue16, sat16, light16)`` into packed 24-bit ``0xRRGGBB``."""
    return _pc.hsl16_to_rgb24(hue16, sat16, light16)


def encode_hsl_set(lightness: int, hue: int, saturation: int, tid: int, *, ack: bool = True) -> bytes:
    """Encode SIG Mesh ``Light HSL Set`` (``0x8276``) or ``Light HSL Set Unacknowledged`` (``0x8277``)."""
    return _pc.encode_hsl_set(lightness, hue, saturation, tid, ack=ack)


def encode_miot_action(siid: int, aiid: int, tid: int, in_bytes: bytes = b"") -> bytes:
    """Encode a Xiaomi vendor model ``0xCA038F`` MIoT Action payload."""
    return _pc.encode_miot_action(siid, aiid, tid, in_bytes, tid_after=True)


@dataclass(slots=True)
class MeshMessage:
    """Decoded access message. ``kind`` is a short name; ``data`` carries kind specific fields."""

    src: int
    dst: int
    kind: str
    data: dict[str, Any] = field(default_factory=dict)
    ttl: int = 0


def decode_access(src: int, dst: int, access: bytes) -> MeshMessage | None:
    if not access:
        return None
    b0 = access[0]
    if b0 & 0xC0 == 0xC0 and len(access) >= 3:
        op, params = bytes(access[:3]), access[3:]
        if op[1:] != XIAOMI_COMPANY_LE:
            return MeshMessage(src, dst, "vendor", {"opcode": op.hex(), "params": params.hex()})
        if op in (OP_MIOT_STATUS, OP_MIOT_INDICATION) and len(params) >= 2:
            if len(params) == 8 and params[7] in (MIOT_TYPE_NUMBER, MIOT_TYPE_BOOL, MIOT_TYPE_FLOAT):
                raw_val = bytes(params[2:6])
                data: dict[str, Any] = {
                    "siid": params[0],
                    "piid": params[1],
                    "raw": raw_val,
                    "tid": params[6],
                    "miot_type": params[7],
                }
            elif len(params) == 7:
                data = {
                    "siid": params[0],
                    "piid": params[1],
                    "raw": bytes(params[2:6]),
                    "tid": params[6],
                }
            else:
                data = {"siid": params[0], "piid": params[1], "raw": bytes(params[2:])}
            if op == OP_MIOT_INDICATION:
                data["indication"] = True
                data["_raw_params"] = bytes(params[:8])
            return MeshMessage(src, dst, "miot_status", data)
        if op in (OP_MIOT_EVENT, OP_MIOT_EVENT_IND) and len(params) >= 2:
            return MeshMessage(
                src, dst, "miot_event",
                {"siid": params[0], "eiid": params[1], "raw": bytes(params[2:])},
            )
        if op == OP_MIOT_ACTION_ACK and len(params) >= 2:
            return MeshMessage(
                src, dst, "miot_action_ack",
                {"siid": params[0], "aiid": params[1], "raw": bytes(params[2:])},
            )
        return MeshMessage(src, dst, "vendor", {"opcode": op.hex(), "params": params.hex()})
    if b0 & 0xC0 == 0x80 and len(access) >= 2:
        op, p = bytes(access[:2]), access[2:]
        if op == OP_ONOFF_STATUS and len(p) >= 1:
            present_on = bool(p[0])
            data_on: dict[str, Any] = {"on": present_on}
            if len(p) >= 3:
                target_on = bool(p[1])
                rem = int(p[2])
                data_on["present_on"] = present_on
                data_on["target_on"] = target_on
                data_on["remaining_time"] = rem
                if (rem & 0x3F) > 0:
                    data_on["on"] = target_on
            return MeshMessage(src, dst, "onoff", data_on)
        if op == OP_LEVEL_STATUS and len(p) >= 2:
            return MeshMessage(src, dst, "level", {"level": _I16_LE.unpack_from(p, 0)[0]})
        if op == OP_LIGHTNESS_STATUS and len(p) >= 2:
            present_li = _U16_LE.unpack_from(p, 0)[0]
            data_li: dict[str, Any] = {"lightness": present_li}
            if len(p) >= 5:
                target_li = _U16_LE.unpack_from(p, 2)[0]
                rem = int(p[4])
                data_li["present_lightness"] = present_li
                data_li["target_lightness"] = target_li
                data_li["remaining_time"] = rem
                if (rem & 0x3F) > 0:
                    data_li["lightness"] = target_li
            return MeshMessage(src, dst, "lightness", data_li)
        if op == OP_CTL_STATUS and len(p) >= 4:
            li, t = _HH_LE.unpack_from(p, 0)
            data_ctl: dict[str, Any] = {"lightness": li, "temperature": t}
            if len(p) >= 9:
                t_li, t_temp = _HH_LE.unpack_from(p, 4)
                rem = int(p[8])
                data_ctl["present_lightness"] = li
                data_ctl["present_temperature"] = t
                data_ctl["target_lightness"] = t_li
                data_ctl["target_temperature"] = t_temp
                data_ctl["remaining_time"] = rem
                if (rem & 0x3F) > 0:
                    data_ctl["lightness"] = t_li
                    data_ctl["temperature"] = t_temp
            return MeshMessage(src, dst, "ctl", data_ctl)
        if op == OP_CTL_TEMP_STATUS and len(p) >= 2:
            present_t = _U16_LE.unpack_from(p, 0)[0]
            data_ct: dict[str, Any] = {"temperature": present_t}
            if len(p) >= 4:
                data_ct["delta_uv"] = _I16_LE.unpack_from(p, 2)[0]
            if len(p) >= 9:
                target_t = _U16_LE.unpack_from(p, 4)[0]
                target_duv = _I16_LE.unpack_from(p, 6)[0]
                rem = int(p[8])
                data_ct["present_temperature"] = present_t
                data_ct["target_temperature"] = target_t
                data_ct["remaining_time"] = rem
                if (rem & 0x3F) > 0:
                    data_ct["temperature"] = target_t
                    data_ct["delta_uv"] = target_duv
            return MeshMessage(src, dst, "ctl_temp", data_ct)
        if op == OP_LIGHT_HSL_STATUS and len(p) >= 6:
            li, hue, sat = _HHH_LE.unpack_from(p, 0)
            rgb24 = hsl16_to_rgb24(hue, sat, li)
            return MeshMessage(
                src,
                dst,
                "light_hsl",
                {"lightness": li, "hue": hue, "saturation": sat, "rgb": rgb24},
            )
        return MeshMessage(src, dst, "sig", {"opcode": op.hex(), "params": p.hex()})
    return MeshMessage(src, dst, "sig", {"opcode": f"{b0:02x}", "params": access[1:].hex()})


SIG_LIGHTNESS_PCT_MODELS: frozenset[str] = frozenset({
    "lemesh.light.wy0c09",
    "lemesh.light.wy0c15",
    "lemesh.light.wy0d02",
    "trzn.light.wy0a01",
})


def is_pct_sig_lightness_model(model: str) -> bool:
    """Return True for OEM BLE Mesh light models whose 0x824C/0x824E uses 0..100."""
    m = (model or "").strip().lower()
    return m in SIG_LIGHTNESS_PCT_MODELS


def sig_lightness_scale(
    formats: Mapping[tuple[int, int], str] | None,
    prop_ranges: Mapping[tuple[int, int], tuple[float, float]] | None = None,
    key: tuple[int, int] = (2, 2),
) -> tuple[float, float]:
    """Return the MIoT `(lo, hi)` scale for a SIG Light Lightness property."""
    if prop_ranges and key in prop_ranges:
        rng = prop_ranges[key]
        lo, hi = float(rng[0]), float(rng[1])
        if hi > lo:
            return (lo, hi)
    if formats and formats.get(key) == "uint16":
        return (1.0, 65535.0)
    return (1.0, 100.0)


def sig_lightness_uses_raw_u16(
    formats: Mapping[tuple[int, int], str] | None,
    prop_ranges: Mapping[tuple[int, int], tuple[float, float]] | None = None,
    key: tuple[int, int] = (2, 2),
) -> bool:
    """True when the MIoT spec uses raw 1..65535 lightness rather than 1..100%."""
    return sig_lightness_scale(formats, prop_ranges, key)[1] >= 65535.0


def sig_lightness_to_miot(
    lightness_u16: int,
    formats: Mapping[tuple[int, int], str] | None,
    prop_ranges: Mapping[tuple[int, int], tuple[float, float]] | None = None,
    key: tuple[int, int] = (2, 2),
    *,
    pct_scale: bool = False,
) -> int:
    """Convert raw SIG Mesh Lightness (`0..65535`) to the device's MIoT scale."""
    v = max(0, min(65535, int(lightness_u16)))
    _lo, hi = sig_lightness_scale(formats, prop_ranges, key)
    if hi >= 65535.0:
        return v
    if pct_scale and hi <= 100.0 and v <= 100:
        return v
    scaled = round(v * hi / 65535.0)
    if pct_scale and hi <= 100.0 and v > 0:
        return max(1, scaled)
    return scaled


def miot_to_sig_lightness(
    raw_bri: int,
    formats: Mapping[tuple[int, int], str] | None,
    prop_ranges: Mapping[tuple[int, int], tuple[float, float]] | None = None,
    key: tuple[int, int] = (2, 2),
    *,
    pct_scale: bool = False,
) -> int:
    """Convert a device MIoT brightness value to raw SIG Mesh Lightness (`0..65535`)."""
    val = int(raw_bri)
    _lo, hi = sig_lightness_scale(formats, prop_ranges, key)
    if hi >= 65535.0:
        return max(0, min(65535, val))
    clamped = max(0, min(round(hi), val))
    if pct_scale and hi <= 100.0:
        return clamped
    return 0 if clamped == 0 else max(1, min(65535, round(clamped * 65535.0 / hi)))


def mesh_values_match(
    reported: object,
    target: object,
    *,
    category: str = "",
    piid: int = 0,
) -> bool:
    """Return True when a reported Mesh property state satisfies a target write."""
    return _pc.mesh_values_match(reported, target, category=category, piid=piid)


# ---- MIoT wire values -------------------------------------------------------

def decode_miot_value(fmt: str, raw: bytes, *, miot_type: int | None = None) -> Any:
    """Decode little endian MIoT value bytes. Unknown ``fmt`` falls back on ``miot_type`` or length."""
    return _pc.decode_miot_value(fmt, raw, miot_type=miot_type, strict_len=True)


def encode_miot_value(fmt: str, value: Any) -> bytes:
    out = _pc.encode_miot_value(fmt, value, strict=True)
    assert out is not None
    return out


def encode_miot_typed_value(fmt: str, value: Any) -> tuple[bytes, int]:
    """Encode a MIoT value into ``(4B+ LE bytes, miot_type)`` for ``miot_payload_t``."""
    out = _pc.encode_miot_typed_value(fmt, value, strict_float=True)
    assert out is not None
    return out


# ---- in-flight TX correlator ------------------------------------------------

class TxCorrelator:
    """Match in-flight TX requests ``(dst_unicast, siid, piid)`` to Mesh replies."""

    __slots__ = ("_waiters",)

    def __init__(self) -> None:
        self._waiters: list[tuple[int, int, int, asyncio.Future[MeshMessage]]] = []

    def register(self, dst_unicast: int, siid: int = 0, piid: int = 0) -> asyncio.Future[MeshMessage]:
        """Register a waiter for ``(dst_unicast, siid, piid)``; caller owns timeout/cancel."""
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[MeshMessage] = loop.create_future()
        entry = (int(dst_unicast), int(siid), int(piid), fut)
        self._waiters.append(entry)

        def _cleanup(_f: asyncio.Future[MeshMessage]) -> None:
            if entry in self._waiters:
                self._waiters.remove(entry)

        fut.add_done_callback(_cleanup)
        return fut

    def resolve(self, msg: MeshMessage) -> bool:
        """Resolve matching in-flight waiters from an incoming decoded :class:`MeshMessage`."""
        if not self._waiters:
            return False
        if msg.kind == "miot_status":
            siid = int(msg.data.get("siid", -1))
            piid = int(msg.data.get("piid", -1))
            targets = ((msg.src, siid, piid), (msg.src, 0, 0))
        elif msg.kind == "miot_action_ack":
            siid = int(msg.data.get("siid", -1))
            aiid = int(msg.data.get("aiid", -1))
            targets = ((msg.src, siid, aiid), (msg.src, 0, 0))
        elif msg.kind == "onoff":
            targets = ((msg.src, 2, 1), (msg.src, 0, 0))
        elif msg.kind == "lightness":
            targets = ((msg.src, 2, 2), (msg.src, 0, 0))
        elif msg.kind == "ctl_temp":
            targets = ((msg.src, 2, 3), (msg.src - 1, 2, 3), (msg.src + 1, 2, 3), (msg.src, 0, 0))
        elif msg.kind == "ctl":
            targets = (
                (msg.src, 2, 2),
                (msg.src, 2, 3),
                (msg.src - 1, 2, 3),
                (msg.src + 1, 2, 3),
                (msg.src, 0, 0),
            )
        elif msg.kind == "light_hsl":
            targets = ((msg.src, 2, 4), (msg.src, 2, 2), (msg.src, 0, 0))
        else:
            return False

        matched = False
        remaining: list[tuple[int, int, int, asyncio.Future[MeshMessage]]] = []
        for entry in self._waiters:
            dst, w_siid, w_piid, fut = entry
            if fut.done():
                continue
            hit = (dst, w_siid, w_piid) in targets or (
                msg.kind == "onoff" and dst == msg.src and w_piid == 1
            )
            if hit:
                fut.set_result(msg)
                matched = True
            else:
                remaining.append(entry)
        self._waiters = remaining
        return matched

    def cancel_all(self) -> None:
        for _dst, _s, _p, fut in self._waiters:
            if not fut.done():
                fut.cancel()
        self._waiters.clear()


# ---- stateful decoder -------------------------------------------------------

@dataclass(slots=True)
class _Seg:
    src: int
    dst: int
    iv_index: int
    seq_auth: int
    akf: bool
    aid: int
    aszmic: int
    seg_n: int
    ttl: int
    created_at: float = field(default_factory=time.monotonic)
    parts: dict[int, bytes] = field(default_factory=dict)
    raw_pdus: list[bytes] = field(default_factory=list)
    partial_ack_sent: bool = False


@dataclass(slots=True)
class _TxSegSession:
    segments: tuple[bytes, ...]
    created_at: float = field(default_factory=time.monotonic)
    retries: int = 0


_load_split_part('_mesh_meshdecoder_1_1', globals())
class MeshDecoder(_MeshDecoderSplitMixin1):
    """Mesh receiver and TX helper for one network.

    ``device_keys`` maps a node's primary unicast address to its device key;
    access messages sent with the device key (AKF=0) need it.
    """
    __slots__ = (
        "_ack_indications",
        "_app_ccm",
        "_beacon_key",
        "_completed_rx_acks",
        "_last_dedup_hit",
        "_net_ccm",
        "_net_dedup",
        "_net_k2",
        "_next_seq_cb",
        "_pdu_codec",
        "_pending_seg_acks",
        "_priv_enc",
        "_raw_pdu_ack_key",
        "_raw_pdu_dedup",
        "_recent_ind_acks",
        "_replay",
        "_segs",
        "_tx_segs",
        "aid",
        "app_key",
        "controller_addr",
        "device_keys",
        "identity_key",
        "iv_index",
        "iv_update",
        "net_key",
        "network_id",
        "own_address",
        "stats",
    )
    def __init__(
        self,
        net_key: bytes,
        app_key: bytes,
        *,
        iv_index: int = 0,
        iv_update: bool = False,
        device_keys: dict[int, bytes] | None = None,
        own_address: int = 0,
        controller_addr: int = 0,
        next_seq: Callable[[], int] | None = None,
        ack_indications: Callable[[], bool] | bool = True,
    ) -> None:
        if len(net_key) != 16 or len(app_key) != 16:
            raise ValueError("net_key and app_key must be 16 bytes")
        from cryptography.hazmat.primitives.ciphers.aead import AESCCM

        self.net_key, self.app_key = net_key, app_key
        self.iv_index = iv_index
        self.iv_update = bool(iv_update)
        self.device_keys = dict(device_keys or {})
        self.own_address = own_address
        self.controller_addr = int(controller_addr or own_address or 0)
        self._next_seq_cb = next_seq
        self._ack_indications = ack_indications
        self._pdu_codec = (
            _MESH_PDU_CODEC(net_key, app_key, iv_index, own_address or 1)
            if _MESH_PDU_CODEC is not None
            else None
        )
        if self._pdu_codec is not None:
            self.network_id = self._pdu_codec.network_id
            self.identity_key = identity_key(net_key)
            self.aid = self._pdu_codec.aid
            self._beacon_key = self._pdu_codec.beacon_key
            self._net_k2 = (
                self._pdu_codec.nid,
                self._pdu_codec.enc_key,
                self._pdu_codec.priv_key,
            )
            self._priv_enc = None
            self._net_ccm = None
            self._app_ccm = None
        else:
            self.network_id = k3(net_key)
            self.identity_key = identity_key(net_key)
            self.aid = k4(app_key)
            self._beacon_key = beacon_key(net_key)
            self._net_k2 = k2(net_key)
            self._priv_enc = _RustEcbEncryptor(self._net_k2[2])
            self._net_ccm = {
                4: AESCCM(self._net_k2[1], tag_length=4),
                8: AESCCM(self._net_k2[1], tag_length=8),
            }
            self._app_ccm = {
                4: AESCCM(app_key, tag_length=4),
                8: AESCCM(app_key, tag_length=8),
            }
        self._replay: dict[int, tuple[int, int, int]] = {}
        self._net_dedup: dict[tuple[int, int, int, bytes], None] = {}
        self._raw_pdu_dedup: dict[bytes, tuple[int, int]] = {}
        self._raw_pdu_ack_key: dict[bytes, tuple[int, int, int, int]] = {}
        self._completed_rx_acks: dict[tuple[int, int, int, int], tuple[bytes, float]] = {}
        self._last_dedup_hit: tuple[int, int] | None = None
        self._segs: dict[tuple[int, int], _Seg] = {}
        self._tx_segs: dict[tuple[int, int], _TxSegSession] = {}
        self._recent_ind_acks: dict[tuple[int, int, int], tuple[bytes, float]] = {}
        self._pending_seg_acks: deque[bytes] = deque(maxlen=64)
        self.stats = {"pdus": 0, "undecryptable": 0, "replayed": 0}


class ProxyAssembler:
    """Reassemble GATT Proxy PDUs (SAR header byte: 2 bit SAR, 6 bit message type)."""

    __slots__ = ("_buf", "_started_at", "_type")
    MAX = 1024

    def __init__(self) -> None:
        self._type = -1
        self._buf = bytearray()
        self._started_at = 0.0

    def reset(self) -> None:
        self._type = -1
        self._buf.clear()
        self._started_at = 0.0

    def feed(self, chunk: bytes) -> tuple[int, bytes] | None:
        """Return ``(message_type, payload)`` once a message is complete."""
        if not chunk:
            return None
        if self._type != -1 and self._started_at > 0.0 and (time.monotonic() - self._started_at) > PROXY_SAR_TIMEOUT_S:
            self.reset()
        b0 = chunk[0]
        sar, mtype = b0 >> 6, b0 & 0x3F
        if sar == 0:
            if self._type != -1:
                self.reset()
            return mtype, chunk[1:] if type(chunk) is bytes else bytes(chunk[1:])
        if sar == 1:
            body = memoryview(chunk)[1:]
            if len(body) > self.MAX:
                self.reset()
                return None
            self._type = mtype
            self._buf.clear()
            self._buf.extend(body)
            self._started_at = time.monotonic()
            return None
        if self._type != mtype or not self._buf:
            if self._type != -1:
                self.reset()
            return None
        self._buf.extend(memoryview(chunk)[1:])
        if len(self._buf) > self.MAX:
            self.reset()
            return None
        if sar == 3:
            out = bytes(self._buf)
            self.reset()
            return mtype, out
        return None
