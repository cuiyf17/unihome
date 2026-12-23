# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mesh' == '__init__' else _il.import_module('.mesh', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

XIAOMI_COMPANY_ID = 0x038F
XIAOMI_COMPANY_LE = XIAOMI_COMPANY_ID.to_bytes(2, "little")
# vendor opcodes: 0xC0|op, company id little endian
OP_MIOT_GET = b"\xc1" + XIAOMI_COMPANY_LE
OP_MIOT_SET = b"\xc3" + XIAOMI_COMPANY_LE
OP_MIOT_SET_UNACK = b"\xc4" + XIAOMI_COMPANY_LE
OP_MIOT_STATUS = b"\xc5" + XIAOMI_COMPANY_LE
OP_MIOT_ACTION_ACK = b"\xc6" + XIAOMI_COMPANY_LE
OP_MIOT_EVENT = b"\xc8" + XIAOMI_COMPANY_LE
OP_MIOT_ACTION = b"\xca" + XIAOMI_COMPANY_LE
OP_MIOT_EVENT_IND = b"\xcb" + XIAOMI_COMPANY_LE
OP_MIOT_INDICATION = b"\xce" + XIAOMI_COMPANY_LE
OP_MIOT_INDICATION_ACK = b"\xcf" + XIAOMI_COMPANY_LE
MIOT_TYPE_NUMBER = 0
MIOT_TYPE_BOOL = 1
MIOT_TYPE_FLOAT = 2
MIOT_TYPE_STRING = 3
OP_ONOFF_GET = b"\x82\x01"
OP_ONOFF_SET = b"\x82\x02"
OP_ONOFF_SET_UNACK = b"\x82\x03"
OP_ONOFF_STATUS = b"\x82\x04"
OP_LEVEL_GET = b"\x82\x05"
OP_LEVEL_SET = b"\x82\x06"
OP_LEVEL_STATUS = b"\x82\x08"
OP_LIGHTNESS_GET = b"\x82\x4b"
OP_LIGHTNESS_SET = b"\x82\x4c"
OP_LIGHTNESS_SET_UNACK = b"\x82\x4d"
OP_LIGHTNESS_STATUS = b"\x82\x4e"
OP_CTL_GET = b"\x82\x5d"
OP_CTL_SET_UNACK = b"\x82\x5f"
OP_CTL_STATUS = b"\x82\x60"
OP_CTL_TEMP_GET = b"\x82\x61"
OP_CTL_TEMP_SET = b"\x82\x64"
OP_CTL_TEMP_SET_UNACK = b"\x82\x65"
OP_CTL_TEMP_STATUS = b"\x82\x66"
OP_LIGHT_HSL_GET = b"\x82\x6d"
OP_LIGHT_HSL_SET = b"\x82\x76"
OP_LIGHT_HSL_SET_UNACK = b"\x82\x77"
OP_LIGHT_HSL_STATUS = b"\x82\x78"
SIG_MODEL_LIGHT_HSL_SERVER = 0x1307
SIG_MODEL_LIGHT_HSL_HUE_SERVER = 0x130A
SIG_MODEL_LIGHT_HSL_SAT_SERVER = 0x130B
MESH_GROUP_ADDR_MIN = 0xC000
MESH_GROUP_ADDR_MAX = 0xFEFF
PROXY_MSG_NETWORK = 0x00
PROXY_MSG_BEACON = 0x01
PROXY_MSG_CONFIG = 0x02
PROXY_MSG_PROV = 0x03
PROXY_CFG_SET_FILTER_TYPE = 0x00
PROXY_CFG_FILTER_STATUS = 0x03
PROXY_FILTER_WHITELIST = 0x00
PROXY_FILTER_BLACKLIST = 0x01
MAX_SEG_SESSIONS = 64
MAX_REPLAY = 1024
SEG_TIMEOUT_S = 15.0
_SEG_PARTIAL_ACK_AFTER_S = 1.2
_TX_SEG_CACHE_MAX = 16
_TX_SEG_TTL_S = 5.0
_COMPLETED_RX_ACK_CACHE_MAX = 128
_COMPLETED_RX_ACK_TTL_S = 30.0
PROXY_SAR_TIMEOUT_S = 20.0
_MAX_CIPHER_CACHE = 256
_IND_ACK_DEDUP_S = 0.8
_IND_ACK_CACHE_MAX = 32
_U16_BE = struct.Struct(">H")
_U32_BE = struct.Struct(">I")
_IH_BE = struct.Struct(">IH")
_BIH_BE = struct.Struct(">BIH")
_U16_LE = struct.Struct("<H")
_I16_LE = struct.Struct("<h")
_U32_LE = struct.Struct("<I")
_HH_LE = struct.Struct("<HH")
_HHH_LE = struct.Struct("<HHH")
_3HB_LE = struct.Struct("<HHHB")
_ST_PRIV_BLK = struct.Struct(">5xI7s")
_ST_NET_NONCE = struct.Struct(">BIH2xI")
_ST_ACC_NONCE = struct.Struct(">BIHHI")
_ST_NODE_ID = struct.Struct(">6x8sH")
_ST_BEACON_BODY = struct.Struct(">B8sI")
_ST_SEG_ACK = struct.Struct(">xHI")
_CCM_CACHE: dict[tuple[bytes, int], Any] = {}
def _get_ccm(key: bytes, tag_length: int) -> Any:
    ckey = (key, tag_length)
    ccm = _CCM_CACHE.get(ckey)
    if ccm is None:
        from cryptography.hazmat.primitives.ciphers.aead import AESCCM

        if len(_CCM_CACHE) >= _MAX_CIPHER_CACHE:
            _CCM_CACHE.pop(next(iter(_CCM_CACHE)))
        ccm = AESCCM(key, tag_length=tag_length)
        _CCM_CACHE[ckey] = ccm
    return ccm
# ---- crypto primitives ------------------------------------------------------

class _RustEcbEncryptor:
    """Zero-allocation ECB encryptor adapter backed by Rust ``unihome_core.aes_ecb``."""

    __slots__ = ("_key",)

    def __init__(self, key: bytes) -> None:
        self._key = bytes(key)

    def update(self, block: bytes | bytearray | memoryview) -> bytes:
        return _pc.aes_ecb(self._key, bytes(block))
def _ecb_encryptor(key: bytes) -> _RustEcbEncryptor:
    return _RustEcbEncryptor(key)
def aes_ecb(key: bytes, block: bytes) -> bytes:
    return _pc.aes_ecb(key, block)
def aes_cmac(key: bytes, msg: bytes, *, _aes_alg: Any = None) -> bytes:
    return _pc.aes_cmac(key, msg, _aes_alg=_aes_alg)
def s1(m: bytes) -> bytes:
    return _pc.s1(m)
def k1(n: bytes, salt: bytes, p: bytes) -> bytes:
    return _pc.k1(n, salt, p)
def k2(net_key: bytes, p: bytes = b"\x00") -> tuple[int, bytes, bytes]:
    """Return ``(nid, encryption_key, privacy_key)``."""
    return _pc.k2(net_key, p)
def k3(net_key: bytes) -> bytes:
    """8 byte Network ID."""
    return _pc.k3(net_key)
def k4(app_key: bytes) -> int:
    """6 bit AID."""
    return _pc.k4(app_key)
def beacon_key(net_key: bytes) -> bytes:
    return _pc.derive_beacon_key(net_key)
def identity_key(net_key: bytes) -> bytes:
    return _pc.derive_identity_key(net_key)
def match_proxy_adv_addr(
    service_data: bytes,
    network_id: bytes,
    *,
    identity_key: bytes = b"",
    known_addresses: Iterable[int] | None = None,
) -> tuple[bool, int | None]:
    """Match 0x1828 service data by Network ID (0x00) or Node Identity (0x01)."""
    if not service_data or len(network_id) != 8:
        return False, None
    id_type = service_data[0]
    if id_type == 0x00 and len(service_data) >= 9:
        return hmac.compare_digest(service_data[1:9], network_id), None
    if id_type == 0x01 and len(service_data) >= 17 and len(identity_key) == 16 and known_addresses:
        adv_hash = service_data[1:9]
        adv_rand = service_data[9:17]
        for addr in known_addresses:
            plain = _ST_NODE_ID.pack(adv_rand, addr & 0xFFFF)
            calc = aes_ecb(identity_key, plain)[8:16]
            if hmac.compare_digest(calc, adv_hash):
                return True, addr
    return False, None
def match_proxy_adv(
    service_data: bytes,
    network_id: bytes,
    *,
    identity_key: bytes = b"",
    known_addresses: Iterable[int] | None = None,
) -> bool:
    """True when 0x1828 service data advertises our Network ID (0x00) or Node Identity (0x01)."""
    return match_proxy_adv_addr(
        service_data,
        network_id,
        identity_key=identity_key,
        known_addresses=known_addresses,
    )[0]
@lru_cache(maxsize=64)
def _verify_secure_beacon_cached(
    beacon: bytes,
    bkey: bytes,
) -> tuple[bool, bool, int] | None:
    calc = aes_cmac(bkey, beacon[1:14])[:8]
    if not hmac.compare_digest(calc, beacon[14:22]):
        return None
    return (
        bool(beacon[1] & 1),
        bool(beacon[1] & 2),
        _U32_BE.unpack_from(beacon, 10)[0],
    )
def verify_secure_beacon(
    beacon: bytes,
    network_id: bytes,
    bkey: bytes,
) -> dict[str, Any] | None:
    """Check a Secure Network Beacon (type 1) and return flags and IV index."""
    res = _pc.verify_secure_network_beacon(beacon, network_id, bkey)
    if res is None:
        return None
    return {
        "key_refresh": res["key_refresh"],
        "iv_update": res["iv_update"],
        "iv_index": res["iv_index"],
    }
def build_secure_beacon(net_key: bytes, iv_index: int, flags: int = 0) -> bytes:
    body = _ST_BEACON_BODY.pack(flags, k3(net_key), iv_index & 0xFFFFFFFF)
    return b"\x01" + body + aes_cmac(beacon_key(net_key), body)[:8]
# ---- network layer ----------------------------------------------------------


def encrypt_network_pdu(
    *,
    net_key: bytes,
    iv_index: int,
    ctl: bool,
    ttl: int,
    seq: int,
    src: int,
    dst: int,
    transport_pdu: bytes,
    is_proxy_config: bool = False,
    _k2: tuple[int, bytes, bytes] | None = None,
    _priv_enc: Any = None,
    _ccm: dict[int, AESCCM] | None = None,
    _pdu_codec: Any = None,
) -> bytes:
    if _pdu_codec is not None:
        return _pdu_codec.encrypt_network_pdu(
            ctl, ttl, seq, src, dst, transport_pdu, is_proxy_config, iv_index
        )
    nid, enc, priv = _k2 if _k2 is not None else k2(net_key)
    ctl_ttl = (0x80 if ctl else 0) | (ttl & 0x7F)
    seq24 = seq & 0xFFFFFF
    src16 = src & 0xFFFF
    iv32 = iv_index & 0xFFFFFFFF
    if is_proxy_config:
        nonce = _ST_NET_NONCE.pack(0x03, seq24, src16, iv32)
        tag = 8
    else:
        nonce = _ST_NET_NONCE.pack(0x00, (ctl_ttl << 24) | seq24, src16, iv32)
        tag = 8 if ctl else 4
    aead = _ccm[tag] if _ccm is not None else _get_ccm(enc, tag)
    body = aead.encrypt(nonce, _U16_BE.pack(dst & 0xFFFF) + transport_pdu, b"")
    priv_in = _ST_PRIV_BLK.pack(iv32, body[:7])
    pecb = _priv_enc.update(priv_in) if _priv_enc is not None else aes_ecb(priv, priv_in)
    p_hi, p_lo = _IH_BE.unpack_from(pecb, 0)
    hdr_hi = ((ctl_ttl << 24) | seq24) ^ p_hi
    obf_src = src16 ^ p_lo
    return _BIH_BE.pack(((iv_index & 1) << 7) | nid, hdr_hi, obf_src) + body
@dataclass(frozen=True, slots=True)
class NetworkPdu:
    iv_index: int
    ctl: bool
    ttl: int
    seq: int
    src: int
    dst: int
    transport_pdu: bytes
def decrypt_network_pdu(
    pdu: bytes,
    net_key: bytes,
    iv_index: int,
    *,
    is_proxy_config: bool = False,
    _k2: tuple[int, bytes, bytes] | None = None,
    _priv_enc: Any = None,
    _ccm: dict[int, AESCCM] | None = None,
    _pdu_codec: Any = None,
) -> NetworkPdu | None:
    if len(pdu) < 14:
        return None
    if _pdu_codec is not None:
        hit = _pdu_codec.decrypt_network_pdu(pdu, is_proxy_config, iv_index)
        return NetworkPdu(*hit) if hit is not None else None
    nid, enc, priv = _k2 if _k2 is not None else k2(net_key)
    if pdu[0] & 0x7F != nid:
        return None
    ivi = pdu[0] >> 7
    if (iv_index & 1) == ivi:
        eff = iv_index
    elif iv_index > 0:
        eff = iv_index - 1
    else:
        return None
    iv32 = eff & 0xFFFFFFFF
    priv_in = _ST_PRIV_BLK.pack(iv32, pdu[7:14])
    pecb = _priv_enc.update(priv_in) if _priv_enc is not None else aes_ecb(priv, priv_in)
    obf_hi, obf_src = _IH_BE.unpack_from(pdu, 1)
    p_hi, p_lo = _IH_BE.unpack_from(pecb, 0)
    hdr_hi = obf_hi ^ p_hi
    ctl_ttl = (hdr_hi >> 24) & 0xFF
    seq = hdr_hi & 0xFFFFFF
    src = obf_src ^ p_lo
    ctl = bool(ctl_ttl & 0x80)
    tag = 8 if (is_proxy_config or ctl) else 4
    if len(pdu) < 9 + tag:
        return None
    nonce = (
        _ST_NET_NONCE.pack(0x03, seq, src, iv32)
        if is_proxy_config
        else _ST_NET_NONCE.pack(0x00, (ctl_ttl << 24) | seq, src, iv32)
    )
    aead = _ccm[tag] if _ccm is not None else _get_ccm(enc, tag)
    try:
        plain = aead.decrypt(nonce, pdu[7:], b"")
    except Exception:
        return None
    return NetworkPdu(
        iv_index=eff,
        ctl=ctl,
        ttl=ctl_ttl & 0x7F,
        seq=seq,
        src=src,
        dst=_U16_BE.unpack_from(plain, 0)[0],
        transport_pdu=plain[2:],
    )
# ---- access / upper transport -----------------------------------------------

def _access_nonce(dev: bool, aszmic: int, seq: int, src: int, dst: int, iv_index: int) -> bytes:
    return _ST_ACC_NONCE.pack(
        2 if dev else 1,
        ((aszmic & 1) << 31) | (seq & 0xFFFFFF),
        src & 0xFFFF,
        dst & 0xFFFF,
        iv_index & 0xFFFFFFFF,
    )
def encrypt_access(
    key: bytes,
    *,
    dev: bool,
    iv_index: int,
    seq: int,
    src: int,
    dst: int,
    access: bytes,
    aszmic: int = 0,
    _ccm: AESCCM | None = None,
    _pdu_codec: Any = None,
) -> bytes:
    if _pdu_codec is not None:
        return _pdu_codec.encrypt_access(
            iv_index, seq, src, dst, access, aszmic, key if dev else None
        )
    aead = _ccm if _ccm is not None else _get_ccm(key, 8 if aszmic else 4)
    return aead.encrypt(_access_nonce(dev, aszmic, seq, src, dst, iv_index), access, b"")
def decrypt_access(
    key: bytes,
    *,
    dev: bool,
    iv_index: int,
    seq: int,
    src: int,
    dst: int,
    enc: bytes,
    aszmic: int = 0,
    _ccm: AESCCM | None = None,
    _pdu_codec: Any = None,
) -> bytes | None:
    tag = 8 if aszmic else 4
    if len(enc) < tag + 1:
        return None
    if _pdu_codec is not None:
        return _pdu_codec.decrypt_access(
            iv_index, seq, src, dst, enc, aszmic, key if dev else None
        )
    aead = _ccm if _ccm is not None else _get_ccm(key, tag)
    try:
        return aead.decrypt(_access_nonce(dev, aszmic, seq, src, dst, iv_index), enc, b"")
    except Exception:
        return None
def build_unsegmented_access_pdu(
    *,
    net_key: bytes,
    app_key: bytes | None,
    dev_key: bytes | None = None,
    iv_index: int,
    seq: int,
    src: int,
    dst: int,
    access: bytes,
    ttl: int = 5,
) -> bytes:
    """Build a full encrypted Network PDU carrying one unsegmented access message (test helper)."""
    dev = app_key is None
    key = dev_key if dev else app_key
    assert key is not None
    enc = encrypt_access(key, dev=dev, iv_index=iv_index, seq=seq, src=src, dst=dst, access=access)
    lt = bytes([0x00 if dev else 0x40 | k4(app_key)])  # SEG=0, AKF, AID
    return encrypt_network_pdu(
        net_key=net_key,
        iv_index=iv_index,
        ctl=False,
        ttl=ttl,
        seq=seq,
        src=src,
        dst=dst,
        transport_pdu=lt + enc,
    )
def build_access_pdus(
    *,
    net_key: bytes,
    app_key: bytes | None,
    dev_key: bytes | None = None,
    iv_index: int,
    seq: int,
    src: int,
    dst: int,
    access: bytes,
    ttl: int = 7,
    aszmic: int = 0,
    _k2: tuple[int, bytes, bytes] | None = None,
    _aid: int | None = None,
    _priv_enc: Any = None,
    _net_ccm: dict[int, AESCCM] | None = None,
    _app_ccm: dict[int, AESCCM] | None = None,
    _pdu_codec: Any = None,
) -> tuple[list[bytes], int]:
    """Encrypt an Access PDU into unsegmented or segmented Network PDUs.

    Payloads larger than 11 bytes (15B encrypted with 4B MIC) automatically use
    upper-transport segmented SAR framing (12B segments, up to 32 segments).
    Returns ``(network_pdus, seq_count_used)``.
    """
    if not access or not (1 <= dst <= 0xFFFF):
        return [], 0
    dev = False if is_group_address(dst) else app_key is None
    key = dev_key if dev else app_key
    if key is None or len(key) != 16:
        return [], 0
    tag = 8 if aszmic else 4
    est_len = len(access) + tag
    seg_count = 1 if est_len <= 15 else (est_len + 11) // 12
    if seg_count > 32:
        return [], 0
    access_ccm = _app_ccm[tag] if (not dev and _app_ccm is not None) else None
    enc = encrypt_access(
        key,
        dev=dev,
        iv_index=iv_index,
        seq=seq,
        src=src,
        dst=dst,
        access=access,
        aszmic=aszmic,
        _ccm=access_ccm,
        _pdu_codec=_pdu_codec,
    )
    if dev:
        akf_aid = 0x00
    else:
        aid = _aid if _aid is not None else k4(app_key)  # type: ignore[arg-type]
        akf_aid = 0x40 | (aid & 0x3F)

    if not aszmic and len(enc) <= 15:
        pdu = encrypt_network_pdu(
            net_key=net_key,
            iv_index=iv_index,
            ctl=False,
            ttl=ttl,
            seq=seq,
            src=src,
            dst=dst,
            transport_pdu=bytes([akf_aid]) + enc,
            _k2=_k2,
            _priv_enc=_priv_enc,
            _ccm=_net_ccm,
            _pdu_codec=_pdu_codec,
        )
        return [pdu], 1

    segs = [enc[i:i + 12] for i in range(0, len(enc), 12)]
    if len(segs) > 32:
        return [], 0
    seg_n = len(segs) - 1
    seq_zero = seq & 0x1FFF
    pdus: list[bytes] = []
    for seg_o, body in enumerate(segs):
        seg_seq = (seq + seg_o) & 0xFFFFFF
        hdr24 = ((aszmic & 1) << 23) | (seq_zero << 10) | ((seg_o & 0x1F) << 5) | (seg_n & 0x1F)
        lt = _U32_BE.pack(((0x80 | akf_aid) << 24) | hdr24) + body
        pdus.append(
            encrypt_network_pdu(
                net_key=net_key,
                iv_index=iv_index,
                ctl=False,
                ttl=ttl,
                seq=seg_seq,
                src=src,
                dst=dst,
                transport_pdu=lt,
                _k2=_k2,
                _priv_enc=_priv_enc,
                _ccm=_net_ccm,
                _pdu_codec=_pdu_codec,
            )
        )
    return pdus, len(segs)
def sar_encode(msg_type: int, payload: bytes, mtu: int = 23) -> list[bytes]:
    """Split a GATT Proxy PDU into SAR chunks sized for ``0x2ADD`` writes (20B at MTU 23)."""
    return _pc.sar_encode(msg_type, payload, mtu=mtu)
def is_group_address(addr: int) -> bool:
    """Return True if *addr* is a SIG Mesh group multicast address (``0xC000..0xFEFF``)."""
    return _pc.is_group_address(addr)
def parse_mesh_address(raw: object, *, allow_group: bool = False) -> int:
    """Parse a Mesh unicast (``0x0001..0x7FFF``) or group (``0xC000..0xFEFF``) address; return ``0`` if invalid."""
    return _pc.parse_mesh_address(raw, allow_group=allow_group)
def _build_proxy_set_filter_net_pdu(
    *,
    net_key: bytes,
    iv_index: int,
    seq: int,
    src: int,
    filter_type: int = PROXY_FILTER_BLACKLIST,
    _k2: tuple[int, bytes, bytes] | None = None,
    _priv_enc: Any = None,
    _net_ccm: dict[int, AESCCM] | None = None,
) -> bytes:
    cfg_pdu = bytes([PROXY_CFG_SET_FILTER_TYPE, filter_type & 0xFF])
    return encrypt_network_pdu(
        net_key=net_key,
        iv_index=iv_index,
        ctl=True,
        ttl=0,
        seq=seq,
        src=src,
        dst=0x0000,
        transport_pdu=cfg_pdu,
        is_proxy_config=True,
        _k2=_k2,
        _priv_enc=_priv_enc,
        _ccm=_net_ccm,
    )
