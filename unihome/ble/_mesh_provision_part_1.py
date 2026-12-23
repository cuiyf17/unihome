# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mesh_provision' == '__init__' else _il.import_module('.mesh_provision', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

_UNSET = object()
BleakClient: Any = _UNSET
BleakScanner: Any = _UNSET
def _ensure_bleak() -> tuple[Any, Any]:
    """Import bleak lazily so module import does not pull CoreBluetooth/bleak eagerly."""
    global BleakClient, BleakScanner
    if BleakClient is _UNSET or BleakScanner is _UNSET:
        try:
            from bleak import BleakClient as _BleakClient, BleakScanner as _BleakScanner
        except Exception:  # pragma: no cover - optional fallback transport
            _BleakClient = None
            _BleakScanner = None
        if BleakClient is _UNSET:
            BleakClient = _BleakClient
        if BleakScanner is _UNSET:
            BleakScanner = _BleakScanner
    return BleakClient, BleakScanner
_LOG = logging.getLogger(__name__)
MI_SERVICE_UUID = "0000fe95-0000-1000-8000-00805f9b34fb"
MI_CONTROL_UUID = "00000010-0000-1000-8000-00805f9b34fb"
MI_SECURE_AUTH_UUID = "00000016-0000-1000-8000-00805f9b34fb"
CCCD_UUID = "00002902-0000-1000-8000-00805f9b34fb"
# Control Point (0x0010) 4-byte little-endian opcodes
CTRL_START_REG = 0x00000040
CTRL_PROV_SUCCESS = 0x00000041
CTRL_PROV_FAILED = 0x00000042
CTRL_START_BIND = 0x00000043
# Xiaomi Reliable Data Transfer (RDT) control frames (sn == 0)
RDT_CMD = 0x00
RDT_ACK = 0x01
RDT_CMD_SINGLE = 0x02
RDT_ACK_SINGLE = 0x03
RDT_ACK_SUCCESS = 0x00
RDT_ACK_READY = 0x01
RDT_ACK_BUSY = 0x02
RDT_ACK_TIMEOUT = 0x03
RDT_ACK_CANCEL = 0x04
RDT_ACK_LOST = 0x05
# RDT payload data types
RDT_TYPE_DEV_CERT = 0x01
RDT_TYPE_PUBKEY = 0x03
RDT_TYPE_DEV_SIGN = 0x04
RDT_TYPE_CLOUD_CERT = 0x07
RDT_TYPE_SERVER_SIGN = 0x08
RDT_TYPE_SIGN = RDT_TYPE_SERVER_SIGN
RDT_TYPE_PROV_DATA = 0x09
# Provisioning TLV tags
TLV_DEVICE_KEY = 0x01
TLV_NET_INFO = 0x02
TLV_APP_KEY = 0x03
TLV_MODEL_BIND = 0x04
_MAX_RDT_PAYLOAD = 2048
_MAX_RDT_FRAMES = 128
_GATT_WRITE_PACE_S = 0.015
_MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}$")
_MIIO_LOCAL_PORT = 54322
_ST_U16 = struct.Struct("<H")
_ST_U32 = struct.Struct("<I")
_ST_RDT_CMD = struct.Struct("<HBBH")
_ST_RDT_ACK = struct.Struct("<HBB")
_ST_BB = struct.Struct("<BB")
_ST_HBIH = struct.Struct("<HBIH")
_ST_BBHH = struct.Struct("<BBHH")
_ST_HHHH = struct.Struct("<HHHH")
_LUA_RPC_BRIDGE = (
    'local n=require("nixio");'
    f'local s=assert(n.connect("127.0.0.1",{_MIIO_LOCAL_PORT}));'
    's:setopt("socket","rcvtimeo",15);'
    'local buf="";'
    'local function next_obj() '
    'local d,ins,esc,st=0,false,false,nil;'
    'while true do '
    'for i=1,#buf do '
    'local b=buf:byte(i);'
    'if st then '
    'if ins then '
    'if esc then esc=false elseif b==92 then esc=true elseif b==34 then ins=false end '
    'else '
    'if b==34 then ins=true elseif b==123 then d=d+1 elseif b==125 then '
    'd=d-1;if d==0 then local o=buf:sub(st,i);buf=buf:sub(i+1);return o end '
    'end '
    'end '
    'elseif b==123 then st=i;d=1 end '
    'end;'
    'local c=s:recv(4096);if not c or #c==0 then return nil end;buf=buf..c '
    'end '
    'end;'
    'while true do '
    'local l=io.read("*l");if not l then break end;'
    'assert(s:send(l));'
    'local o=next_obj();if not o then os.exit(1) end;'
    'io.write(o.."\\n");io.flush() '
    'end'
)
def _mac_to_int(mac: str) -> int:
    return int(mac.replace(":", ""), 16)
def _norm_mac(mac: str) -> str:
    s = str(mac or "").strip().upper()
    if not _MAC_RE.fullmatch(s):
        raise ValueError(f"invalid BLE MAC address: {mac!r}")
    return s
def _parse_int_or_hex(val: Any, default: int) -> int:
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return default
        try:
            return int(s, 16)
        except ValueError:
            return default
    return default
def _zero_bytearray(buf: bytearray | None) -> None:
    if isinstance(buf, bytearray):
        for i in range(len(buf)):
            buf[i] = 0
        buf.clear()
def b64url_encode(raw: bytes) -> str:
    """Encode bytes using URL-safe Base64 (``-``/``_``) retaining ``=`` padding."""
    return base64.urlsafe_b64encode(raw).decode("ascii")
def b64url_decode(text: str) -> bytes:
    """Decode URL-safe or standard Base64, restoring omitted ``=`` padding."""
    cleaned = "".join(str(text or "").split())
    if not cleaned:
        raise ValueError("empty base64 string")
    norm = cleaned.replace("-", "+").replace("_", "/")
    pad = (-len(norm)) % 4
    if pad == 3:
        raise ValueError("invalid base64 length")
    norm += "=" * pad
    try:
        return base64.b64decode(norm, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"invalid base64 payload: {exc}") from exc
def split_dev_mesh_pub(raw_pub_blob: bytes) -> tuple[str, str, str]:
    """Split device RDT ``0x03`` blob into ``(dev_info, manu_cert_id, dev_mesh_pub)``."""
    if len(raw_pub_blob) <= 20:
        raise ValueError(f"dev_mesh_pub blob too short ({len(raw_pub_blob)}B <= 20B)")
    dev_info = raw_pub_blob[0:12].hex()
    manu_cert_id = raw_pub_blob[12:20][::-1].hex()
    dev_mesh_pub = b64url_encode(raw_pub_blob[20:])
    return dev_info, manu_cert_id, dev_mesh_pub
def rdt_encode_cmd(data_type: int, total_frames: int) -> bytes:
    """Encode an RDT transfer-start CMD packet (``sn=0, cmd=0, type, total_frames``)."""
    return _ST_RDT_CMD.pack(0, RDT_CMD, data_type & 0xFF, total_frames & 0xFFFF)
def rdt_encode_ack(ack_code: int, missing_sns: tuple[int, ...] | list[int] = ()) -> bytes:
    """Encode an RDT ACK packet (``sn=0, cmd=1, ack_code[, missing_sns...]``)."""
    hdr = _ST_RDT_ACK.pack(0, RDT_ACK, ack_code & 0xFF)
    if ack_code == RDT_ACK_LOST and missing_sns:
        return hdr + b"".join(_ST_U16.pack(int(s) & 0xFFFF) for s in missing_sns[:32])
    return hdr
def rdt_encode_seg(sn: int, chunk: bytes) -> bytes:
    """Encode a 1-based RDT data segment (``sn:u16le + payload``)."""
    return _ST_U16.pack(sn & 0xFFFF) + chunk
def pack_model_bind_list(elements: object, *, app_key_index: int = 0) -> bytes:
    """Serialize Mesh elements/models for TLV ``0x04`` (8 bytes ``<HHHH`` per model)."""
    if not isinstance(elements, list):
        return b""
    ak_idx = int(app_key_index) & 0x0FFF
    out = bytearray()
    for idx, elem in enumerate(elements[:16]):
        if not isinstance(elem, Mapping):
            continue
        models = elem.get("model_id")
        if not isinstance(models, list):
            continue
        seq = elem.get("num", idx)
        ele_num = (
            int(seq) & 0xFFFF
            if isinstance(seq, int) and not isinstance(seq, bool)
            else (idx & 0xFFFF)
        )
        for mid in models[:32]:
            if isinstance(mid, str):
                try:
                    mval = int(mid.strip(), 16)
                except ValueError:
                    continue
            elif isinstance(mid, int) and not isinstance(mid, bool):
                mval = mid
            else:
                continue
            entry = _ST_HHHH.pack(ele_num, (mval >> 16) & 0xFFFF, mval & 0xFFFF, ak_idx)
            if len(out) + len(entry) > 250:
                return bytes(out)
            out.extend(entry)
    return bytes(out)
def compute_provision_auth(static_oob: bytes) -> str:
    """Compute ``_sync.ble_mesh_provision_done`` ``auth`` hex string from 16-byte ``static_oob``."""
    if not isinstance(static_oob, (bytes, bytearray)) or len(static_oob) != 16:
        raise ValueError("static_oob must be 16 bytes")
    if _NATIVE_PROV_AUTH is not None:
        return _NATIVE_PROV_AUTH(static_oob)
    return hashlib.sha256(bytes(static_oob)).digest()[:16].hex()
def derive_device_key(static_oob: bytes, *, seed: bytes | None = None) -> bytes:
    """Derive 16-byte Mesh ``device_key`` using ``miio_bt`` XOR-folded ``SHA-256(seed || static_oob)``."""
    if not isinstance(static_oob, (bytes, bytearray)) or len(static_oob) != 16:
        raise ValueError("static_oob must be 16 bytes")
    if seed is None:
        r = secrets.token_bytes(16)
    elif isinstance(seed, (bytes, bytearray)) and len(seed) == 16:
        r = bytes(seed)
    else:
        raise ValueError("seed must be 16 bytes")
    if _NATIVE_PROV_DEVKEY is not None:
        return _NATIVE_PROV_DEVKEY(static_oob, r)
    digest = hashlib.sha256(r + bytes(static_oob)).digest()
    return bytes(digest[i] ^ digest[31 - i] for i in range(16))
def compose_provision_tlv(
    *,
    device_key: bytes,
    net_key: bytes,
    net_key_index: int,
    flags: int,
    iv_index: int,
    pri_address: int,
    app_key: bytes = b"",
    app_key_index: int = 0,
    model_bind_bytes: bytes = b"",
) -> bytes:
    """Compose Xiaomi Mesh 1.0 plaintext provisioning TLV payload."""
    if len(device_key) != 16 or len(net_key) != 16:
        raise ValueError("device_key and net_key must be 16 bytes")
    if not (1 <= pri_address <= 0x7FFF):
        raise ValueError("pri_address must be within 1..0x7FFF")
    buf = bytearray()
    buf.extend(_ST_BB.pack(TLV_DEVICE_KEY, 16))
    buf.extend(device_key)
    buf.extend(_ST_BB.pack(TLV_NET_INFO, 25))
    buf.extend(net_key)
    buf.extend(_ST_HBIH.pack(net_key_index & 0x0FFF, flags & 0xFF, iv_index & 0xFFFFFFFF, pri_address & 0x7FFF))
    if len(app_key) == 16:
        buf.extend(_ST_BBHH.pack(TLV_APP_KEY, 20, net_key_index & 0x0FFF, app_key_index & 0x0FFF))
        buf.extend(app_key)
    if model_bind_bytes:
        trimmed = model_bind_bytes[:250]
        buf.extend(_ST_BB.pack(TLV_MODEL_BIND, len(trimmed)))
        buf.extend(trimmed)
    return bytes(buf)
def parse_provision_tlv(plaintext: bytes) -> dict[int, bytes]:
    """Parse provisioning TLV stream into ``{tag: value_bytes}``."""
    out: dict[int, bytes] = {}
    pos = 0
    n = len(plaintext)
    while pos + 2 <= n:
        tag = plaintext[pos]
        length = plaintext[pos + 1]
        pos += 2
        if pos + length > n:
            break
        out[tag] = plaintext[pos : pos + length]
        pos += length
    return out
def encrypt_provision_data(static_oob: bytes, plaintext: bytes) -> bytes:
    """Encrypt provisioning TLV with AES-128-CCM (``key=static_oob``, ``nonce=static_oob[:8]``, ``tag=4``)."""
    if len(static_oob) != 16:
        raise ValueError("static_oob must be 16 bytes")
    if _NATIVE_PROV_ENC is not None:
        return _NATIVE_PROV_ENC(static_oob, plaintext)
    from cryptography.hazmat.primitives.ciphers.aead import AESCCM

    return AESCCM(bytes(static_oob), tag_length=4).encrypt(bytes(static_oob[:8]), bytes(plaintext), b"")
def decrypt_provision_data(static_oob: bytes, ciphertext: bytes) -> bytes | None:
    """Decrypt provisioning TLV ciphertext (primarily for tests and self-checks)."""
    if len(static_oob) != 16 or len(ciphertext) < 4:
        return None
    if _NATIVE_PROV_DEC is not None:
        return _NATIVE_PROV_DEC(static_oob, ciphertext)
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESCCM

        return AESCCM(bytes(static_oob), tag_length=4).decrypt(bytes(static_oob[:8]), bytes(ciphertext), b"")
    except Exception:
        return None
class MibleRdtChannel:
    """Xiaomi Mijia Reliable Data Transfer (RDT) framing over GATT ``0x0016``."""

    __slots__ = (
        "dmtu",
        "_tx_type",
        "_tx_segs",
        "_tx_active",
        "_rx_type",
        "_rx_total",
        "_rx_parts",
        "_rx_bytes",
        "_rx_active",
    )

    def __init__(self, dmtu: int = 18) -> None:
        self.dmtu: int = max(18, min(240, int(dmtu)))
        self._tx_type: int = 0
        self._tx_segs: list[bytes] = []
        self._tx_active: bool = False
        self._rx_type: int = 0
        self._rx_total: int = 0
        self._rx_parts: dict[int, bytes] = {}
        self._rx_bytes: int = 0
        self._rx_active: bool = False

    def _reset_rx(self) -> None:
        self._rx_type = 0
        self._rx_total = 0
        self._rx_parts.clear()
        self._rx_bytes = 0
        self._rx_active = False

    def reset(self) -> None:
        self._tx_type = 0
        self._tx_segs.clear()
        self._tx_active = False
        self._reset_rx()

    def start_send(self, data_type: int, payload: bytes) -> list[bytes]:
        """Begin an outbound RDT transfer; returns the initial CMD frame."""
        if not payload or len(payload) > _MAX_RDT_PAYLOAD:
            return []
        dmtu = self.dmtu
        segs = [payload[i : i + dmtu] for i in range(0, len(payload), dmtu)]
        if len(segs) > _MAX_RDT_FRAMES:
            return []
        self._tx_type = data_type & 0xFF
        self._tx_segs = segs
        self._tx_active = True
        return [rdt_encode_cmd(self._tx_type, len(segs))]

    def feed(self, pkt: bytes) -> tuple[list[bytes], tuple[int, bytes] | None, bool, str]:
        """Process one incoming ``0x0016`` notification.

        Returns ``(tx_packets, completed_rx_or_None, tx_completed, error_msg)``.
        """
        if len(pkt) < 3:
            return [], None, False, ""
        sn = _ST_U16.unpack_from(pkt, 0)[0]
        if sn == 0:
            if len(pkt) < 4:
                return [], None, False, ""
            cmd = pkt[2]
            sub = pkt[3]
            if cmd == RDT_CMD and len(pkt) >= 6:
                total = _ST_U16.unpack_from(pkt, 4)[0]
                if not (1 <= total <= _MAX_RDT_FRAMES):
                    return [rdt_encode_ack(RDT_ACK_CANCEL)], None, False, f"invalid rdt frame count {total}"
                self._rx_type = sub
                self._rx_total = total
                self._rx_parts.clear()
                self._rx_bytes = 0
                self._rx_active = True
                return [rdt_encode_ack(RDT_ACK_READY)], None, False, ""
            if cmd == RDT_CMD_SINGLE and len(pkt) >= 5:
                return [_ST_RDT_ACK.pack(0, RDT_ACK_SINGLE, 0)], (sub, pkt[4:]), False, ""
            if cmd == RDT_ACK and self._tx_active:
                if sub == RDT_ACK_READY:
                    return [rdt_encode_seg(i + 1, seg) for i, seg in enumerate(self._tx_segs)], None, False, ""
                if sub == RDT_ACK_SUCCESS:
                    self._tx_active = False
                    self._tx_segs.clear()
                    return [], None, True, ""
                if sub == RDT_ACK_LOST:
                    retrans = [
                        rdt_encode_seg(miss, self._tx_segs[miss - 1])
                        for off in range(4, len(pkt) - 1, 2)
                        if 1 <= (miss := _ST_U16.unpack_from(pkt, off)[0]) <= len(self._tx_segs)
                    ]
                    return retrans, None, False, ""
                self._tx_active = False
                self._tx_segs.clear()
                return [], None, False, f"rdt tx rejected ack={sub}"
            if cmd == RDT_ACK_SINGLE and self._tx_active:
                self._tx_active = False
                self._tx_segs.clear()
                if sub == 0:
                    return [], None, True, ""
                return [], None, False, f"rdt single tx rejected ack={sub}"
            return [], None, False, ""

        if not self._rx_active or not (1 <= sn <= self._rx_total):
            return [], None, False, ""
        part = pkt[2:]
        prev = self._rx_parts.get(sn)
        next_bytes = self._rx_bytes + len(part) - (len(prev) if prev is not None else 0)
        if next_bytes > _MAX_RDT_PAYLOAD:
            self._reset_rx()
            return [rdt_encode_ack(RDT_ACK_CANCEL)], None, False, "rdt rx payload exceeds limit"
        self._rx_parts[sn] = part
        self._rx_bytes = next_bytes
        if len(self._rx_parts) < self._rx_total:
            return [], None, False, ""
        full = b"".join(self._rx_parts[i] for i in range(1, self._rx_total + 1))
        rtype = self._rx_type
        self._reset_rx()
        return [rdt_encode_ack(RDT_ACK_SUCCESS)], (rtype, full), False, ""
