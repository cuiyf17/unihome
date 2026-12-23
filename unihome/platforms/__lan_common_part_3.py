# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if '_lan_common' == '__init__' else _il.import_module('._lan_common', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def light_spec_doc(
    *,
    urn: str,
    vendor_tag: str,
    description: str,
    has_brightness: bool = True,
    ct_range: tuple[int, int, int] | None = (2700, 6500, 1),
    has_rgb: bool = False,
    extra_light_props: Sequence[dict[str, Any]] = (),
    extra_services: Sequence[dict[str, Any]] = (),
) -> dict[str, Any]:
    """Build a standard MIoT-shaped ``light`` SPEC_DOC for local LAN lamps and bulbs."""
    light_props: list[dict[str, Any]] = [
        spec_prop(1, "on", "00000006", "bool", RW, vendor_tag, description="Switch Status"),
    ]
    if has_brightness:
        light_props.append(
            spec_prop(
                2,
                "brightness",
                "0000000D",
                "uint8",
                RW,
                vendor_tag,
                description="Brightness",
                unit="percentage",
                **{"value-range": [1, 100, 1]},
            )
        )
    if ct_range is not None:
        ct_min, ct_max, ct_step = ct_range
        light_props.append(
            spec_prop(
                3,
                "color-temperature",
                "0000000F",
                "uint32",
                RW,
                vendor_tag,
                description="Color Temperature",
                unit="kelvin",
                **{"value-range": [ct_min, ct_max, ct_step]},
            )
        )
    if has_rgb:
        light_props.append(
            spec_prop(
                4,
                "color",
                "0000000E",
                "uint32",
                RW,
                vendor_tag,
                description="Color",
                unit="rgb",
                **{"value-range": [0, 0xFFFFFF, 1]},
            )
        )
    light_props.extend(extra_light_props)
    return {
        "type": urn,
        "description": description,
        "services": [
            {
                "iid": 1,
                "type": f"urn:miot-spec-v2:service:device-information:00007801:{vendor_tag}:1",
                "description": "Device Information",
                "properties": [],
            },
            {
                "iid": 2,
                "type": f"urn:miot-spec-v2:service:light:00007802:{vendor_tag}:1",
                "description": "Light",
                "properties": light_props,
            },
            *extra_services,
        ],
    }
def plug_spec_doc(
    *,
    urn: str,
    vendor_tag: str,
    description: str,
    has_power_meter: bool = True,
    extra_switch_props: Sequence[dict[str, Any]] = (),
    extra_services: Sequence[dict[str, Any]] = (),
) -> dict[str, Any]:
    """Build a standard MIoT-shaped ``outlet``/``switch`` SPEC_DOC with optional power meter."""
    switch_props: list[dict[str, Any]] = [
        spec_prop(1, "on", "00000006", "bool", RW, vendor_tag, description="Switch Status"),
        *extra_switch_props,
    ]
    services: list[dict[str, Any]] = [
        {
            "iid": 1,
            "type": f"urn:miot-spec-v2:service:device-information:00007801:{vendor_tag}:1",
            "description": "Device Information",
            "properties": [],
        },
        {
            "iid": 2,
            "type": f"urn:miot-spec-v2:service:switch:0000780C:{vendor_tag}:1",
            "description": "Switch",
            "properties": switch_props,
        },
    ]
    if has_power_meter:
        services.append(
            {
                "iid": 3,
                "type": f"urn:miot-spec-v2:service:power-consumption:0000780E:{vendor_tag}:1",
                "description": "Power Consumption",
                "properties": [
                    spec_prop(
                        1,
                        "power-consumption",
                        "0000000A",
                        "float",
                        RO,
                        vendor_tag,
                        description="Power Consumption",
                        unit="kWh",
                        **{"value-range": [0.0, 100000.0, 0.001]},
                    ),
                    spec_prop(
                        2,
                        "electric-power",
                        "00000066",
                        "float",
                        RO,
                        vendor_tag,
                        description="Electric Power",
                        unit="watt",
                        **{"value-range": [0.0, 10000.0, 0.1]},
                    ),
                    spec_prop(
                        3,
                        "voltage",
                        "00000064",
                        "float",
                        RO,
                        vendor_tag,
                        description="Voltage",
                        unit="volt",
                        **{"value-range": [0.0, 500.0, 0.1]},
                    ),
                    spec_prop(
                        4,
                        "electric-current",
                        "00000065",
                        "float",
                        RO,
                        vendor_tag,
                        description="Electric Current",
                        unit="ampere",
                        **{"value-range": [0.0, 100.0, 0.001]},
                    ),
                ],
            }
        )
    services.extend(extra_services)
    return {
        "type": urn,
        "description": description,
        "services": services,
    }
def climate_spec_doc(
    *,
    urn: str,
    vendor_tag: str,
    description: str,
    modes: Sequence[tuple[int, str]],
    fans: Sequence[tuple[int, str]],
    temp_min: float = 16.0,
    temp_max: float = 31.0,
    temp_step: float = 0.5,
    extra_ac_props: Sequence[dict[str, Any]] = (),
    extra_fan_props: Sequence[dict[str, Any]] = (),
    extra_env_props: Sequence[dict[str, Any]] = (),
    extra_services: Sequence[dict[str, Any]] = (),
) -> dict[str, Any]:
    """Build a standard MIoT-shaped ``air-conditioner`` SPEC_DOC."""
    ac_props: list[dict[str, Any]] = [
        spec_prop(1, "on", "00000006", "bool", RW, vendor_tag, description="Switch Status"),
        spec_prop(
            2,
            "mode",
            "00000008",
            "uint8",
            RW,
            vendor_tag,
            description="Mode",
            **{"value-list": [{"value": v, "description": t} for v, t in modes]},
        ),
        spec_prop(
            3,
            "target-temperature",
            "00000021",
            "float",
            RW,
            vendor_tag,
            description="Target Temperature",
            unit="celsius",
            **{"value-range": [temp_min, temp_max, temp_step]},
        ),
        *extra_ac_props,
    ]
    fan_props: list[dict[str, Any]] = [
        spec_prop(
            1,
            "fan-level",
            "00000016",
            "uint8",
            RW,
            vendor_tag,
            description="Fan Level",
            **{"value-list": [{"value": v, "description": t} for v, t in fans]},
        ),
        *extra_fan_props,
    ]
    env_props: list[dict[str, Any]] = [
        spec_prop(
            1,
            "temperature",
            "00000020",
            "float",
            RO,
            vendor_tag,
            description="Indoor Temperature",
            unit="celsius",
            **{"value-range": [-40, 100, 0.5]},
        ),
        *extra_env_props,
    ]
    return {
        "type": urn,
        "description": description,
        "services": [
            {
                "iid": 1,
                "type": f"urn:miot-spec-v2:service:device-information:00007801:{vendor_tag}:1",
                "description": "Device Information",
                "properties": [],
            },
            {
                "iid": 2,
                "type": f"urn:miot-spec-v2:service:air-conditioner:0000780F:{vendor_tag}:1",
                "description": "Air Conditioner",
                "properties": ac_props,
            },
            {
                "iid": 3,
                "type": f"urn:miot-spec-v2:service:fan-control:00007808:{vendor_tag}:1",
                "description": "Fan Control",
                "properties": fan_props,
            },
            {
                "iid": 4,
                "type": f"urn:miot-spec-v2:service:environment:0000780A:{vendor_tag}:1",
                "description": "Environment",
                "properties": env_props,
            },
            *extra_services,
        ],
    }
_MAC_STRIP_TABLE = str.maketrans("", "", ":-.")
def norm_mac_compact(raw: str | bytes | bytearray | None) -> str:
    """Return uppercase 12-hex ID without separators when hex, else cleaned uppercase."""
    if isinstance(raw, (bytes, bytearray)):
        return bytes(raw).hex().upper()
    s = str(raw or "").strip()
    return s.translate(_MAC_STRIP_TABLE).upper()
def norm_mac_colon(raw: str | bytes | bytearray | None) -> str:
    """Return lowercase ``aa:bb:cc:dd:ee:ff`` when 12 hex digits, else stripped lower."""
    comp = norm_mac_compact(raw).lower()
    if len(comp) == 12 and all(c in "0123456789abcdef" for c in comp):
        return ":".join(comp[i : i + 2] for i in range(0, 12, 2))
    return comp
_BCAST_CACHE_TTL_S = 30.0
_BCAST_CACHE: tuple[float, list[str]] | None = None
def ipv4_broadcast_addrs() -> list[str]:
    """Return local IPv4 broadcast targets plus ``255.255.255.255`` without blocking DNS."""
    global _BCAST_CACHE
    now = time.monotonic()
    cached = _BCAST_CACHE
    if cached is not None and (now - cached[0]) < _BCAST_CACHE_TTL_S:
        return list(cached[1])
    found: list[str] = ["255.255.255.255"]
    seen: set[str] = {"255.255.255.255"}
    for probe in ("10.255.255.255", "172.16.255.255", "192.168.255.255", "1.1.1.1"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect((probe, 1))
                local_ip = sock.getsockname()[0]
            addr = ipaddress.IPv4Address(local_ip)
            if not addr.is_loopback and not addr.is_link_local:
                bcast = str(ipaddress.IPv4Network(f"{addr}/24", strict=False).broadcast_address)
                if bcast not in seen:
                    seen.add(bcast)
                    found.append(bcast)
        except OSError:
            continue
    _BCAST_CACHE = (now, found)
    return list(found)
def build_discovery_targets(hosts: Iterable[str] = ()) -> list[str]:
    """Return explicit hosts first (unicast) followed by deduplicated IPv4 broadcasts."""
    targets: list[str] = []
    seen: set[str] = set()
    for h in hosts:
        hs = str(h or "").strip()
        if hs and hs not in seen:
            seen.add(hs)
            targets.append(hs)
    for bcast in ipv4_broadcast_addrs():
        if bcast not in seen:
            seen.add(bcast)
            targets.append(bcast)
    return targets
class SimpleDatagramProtocol(asyncio.DatagramProtocol):
    """Slotted DatagramProtocol forwarding packets to a callback or collecting replies."""

    __slots__ = ("_on_datagram", "replies", "transport")

    def __init__(
        self,
        on_datagram: Callable[[bytes, tuple[Any, ...]], None] | None = None,
    ) -> None:
        self._on_datagram = on_datagram
        self.transport: asyncio.DatagramTransport | None = None
        self.replies: list[tuple[bytes, tuple[Any, ...]]] = []

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[Any, ...]) -> None:
        if self._on_datagram is not None:
            self._on_datagram(data, addr)
        else:
            self.replies.append((data, addr))
def encode_dns_name(name: str) -> bytes:
    """Encode a dotted DNS name into length-prefixed wire labels."""
    parts = [p.encode("utf-8") for p in name.strip(".").split(".") if p]
    return b"".join(bytes([len(p)]) + p for p in parts) + b"\x00"
_DNS_HDR = struct.Struct("!HHHHHH")
_DNS_Q_TAIL = struct.Struct("!HH")
_DNS_RR = struct.Struct("!HHIH")
_DNS_SRV = struct.Struct("!HHH")
class SingleWaiterDatagramProtocol(asyncio.DatagramProtocol):
    """Slotted DatagramProtocol supporting single request/response waiter and push callback."""

    __slots__ = ("_on_push", "_waiter", "transport")

    def __init__(self, on_push: Callable[[bytes, tuple[Any, ...]], None] | None = None) -> None:
        self._on_push = on_push
        self._waiter: asyncio.Future[bytes] | None = None
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def set_waiter(self, fut: asyncio.Future[bytes] | None) -> None:
        self._waiter = fut

    def datagram_received(self, data: bytes, addr: tuple[Any, ...]) -> None:
        w = self._waiter
        if w is not None and not w.done():
            w.set_result(data)
            self._waiter = None
            return
        if self._on_push is not None:
            self._on_push(data, addr)

    def error_received(self, exc: Exception) -> None:
        w = self._waiter
        if w is not None and not w.done():
            w.set_exception(exc)
            self._waiter = None

    def connection_lost(self, exc: Exception | None) -> None:
        w = self._waiter
        if w is not None and not w.done():
            w.set_exception(exc or ConnectionError("UDP socket closed"))
            self._waiter = None
async def udp_broadcast_collect(
    packets: Iterable[bytes],
    *,
    port: int,
    hosts: Iterable[str] = (),
    timeout: float = 1.5,
    bind_port: int = 0,
    create_datagram_endpoint: Callable[..., Any] | None = None,
) -> list[tuple[bytes, tuple[Any, ...]]]:
    """Broadcast/unicast UDP *packets* to targets on *port* and collect ``(data, addr)`` replies."""
    loop = asyncio.get_running_loop()
    endpoint_factory = create_datagram_endpoint or loop.create_datagram_endpoint
    proto = SimpleDatagramProtocol()
    transport = None
    try:
        transport, _ = await endpoint_factory(
            lambda: proto,
            local_addr=("0.0.0.0", bind_port),
            allow_broadcast=True,
        )
        targets = build_discovery_targets(hosts)
        pkt_list = tuple(packets)
        for tgt in targets:
            for pkt in pkt_list:
                with contextlib.suppress(OSError):
                    transport.sendto(pkt, (tgt, port))
        await asyncio.sleep(max(0.05, float(timeout)))
    except OSError:
        return []
    finally:
        if transport is not None:
            transport.close()
    return proto.replies
def parse_mdns_service_packet(
    pkt: bytes,
    service_type: str,
    *,
    sender_ip: str = "",
    default_port: int = 80,
) -> tuple[str, int, dict[str, str], str]:
    """Parse raw mDNS DNS-SD packet, returning ``(instance, port, txt_dict, host_ip)``."""
    if len(pkt) < 12:
        return ("", default_port, {}, sender_ip)
    _tid, _flags, qdcount, ancount, nscount, arcount = _DNS_HDR.unpack_from(pkt, 0)
    pos = 12
    for _ in range(qdcount):
        _, pos = decode_dns_name(pkt, pos)
        if pos + 4 > len(pkt):
            return ("", default_port, {}, sender_ip)
        pos += 4

    svc_low = service_type.strip().lower().rstrip(".") + "."
    instance = ""
    srv_target = ""
    port = default_port
    host_ip = sender_ip
    txt: dict[str, str] = {}

    for _ in range(ancount + nscount + arcount):
        if pos >= len(pkt):
            break
        rr_name, pos = decode_dns_name(pkt, pos)
        if pos + 10 > len(pkt):
            break
        rtype, _rclass, _ttl, rdlen = _DNS_RR.unpack_from(pkt, pos)
        pos += 10
        end = pos + rdlen
        if end > len(pkt):
            break
        rr_low = rr_name.lower()
        if rtype == 12 and rr_low == svc_low:
            ptr_name, _ = decode_dns_name(pkt, pos)
            if ptr_name:
                instance = ptr_name
        elif rtype == 33:
            if rdlen >= 6 and (not instance or rr_low == instance.lower()):
                _prio, _weight, p = _DNS_SRV.unpack_from(pkt, pos)
                tgt, _ = decode_dns_name(pkt, pos + 6)
                port = p or default_port
                if tgt:
                    srv_target = tgt
                if not instance and rr_low.endswith(svc_low):
                    instance = rr_name
        elif rtype == 16 and (not instance or rr_low == instance.lower() or rr_low.endswith(svc_low)):
            cur = pos
            while cur < end:
                sln = pkt[cur]
                cur += 1
                if cur + sln > end:
                    break
                entry = pkt[cur : cur + sln].decode("utf-8", errors="replace")
                cur += sln
                if "=" in entry:
                    k, v = entry.split("=", 1)
                    txt[k.strip()] = v.strip()
        elif rtype == 1 and rdlen == 4:
            if not srv_target or rr_low == srv_target.lower() or not host_ip:
                host_ip = socket.inet_ntoa(pkt[pos:end])
        pos = end
    return (instance, port, txt, host_ip)
def build_mdns_ptr_query(service_type: str) -> bytes:
    """Build a standard mDNS PTR query packet for *service_type*."""
    return (
        _DNS_HDR.pack(0, 0, 1, 0, 0, 0)
        + encode_dns_name(service_type)
        + _DNS_Q_TAIL.pack(12, 1)
    )
def decode_dns_name(pkt: bytes, offset: int) -> tuple[str, int]:
    """Decode a DNS name (with compression pointer support) starting at *offset*."""
    labels: list[str] = []
    orig_next = -1
    cur = offset
    seen_jumps = 0
    pkt_len = len(pkt)
    while cur < pkt_len:
        ln = pkt[cur]
        if ln == 0:
            cur += 1
            break
        if (ln & 0xC0) == 0xC0:
            if cur + 1 >= pkt_len:
                raise ValueError("truncated DNS pointer")
            ptr = ((ln & 0x3F) << 8) | pkt[cur + 1]
            if orig_next < 0:
                orig_next = cur + 2
            seen_jumps += 1
            if seen_jumps > 20 or ptr >= pkt_len:
                raise ValueError("DNS pointer loop")
            cur = ptr
            continue
        cur += 1
        if cur + ln > pkt_len:
            raise ValueError("truncated DNS label")
        labels.append(pkt[cur : cur + ln].decode("utf-8", errors="replace"))
        cur += ln
    return (f"{'.'.join(labels)}." if labels else ""), (orig_next if orig_next >= 0 else cur)
async def mdns_browse_ptr(
    service_type: str,
    timeout: float = 1.5,
    *,
    parse_packet: Callable[[bytes, str], Iterable[_T]] | None = None,
    key_fn: Callable[[_T], str] | None = None,
    sort_key: Callable[[_T], Any] | None = None,
    create_datagram_endpoint: Callable[..., Any] | None = None,
) -> list[Any]:
    """Send a browse-only UDP mDNS PTR query and collect replies for *timeout* seconds."""
    loop = asyncio.get_running_loop()
    endpoint_factory = create_datagram_endpoint or loop.create_datagram_endpoint
    found: dict[str, _T] = {}
    raw_replies: list[tuple[bytes, str]] = []

    def _on_datagram(data: bytes, addr: tuple[Any, ...]) -> None:
        sender = str(addr[0]) if addr else ""
        if parse_packet is None:
            raw_replies.append((data, sender))
            return
        for rec in parse_packet(data, sender):
            key = key_fn(rec) if key_fn is not None else str(len(found))
            found[key] = rec

    transport = None
    try:
        transport, _ = await endpoint_factory(
            lambda: SimpleDatagramProtocol(_on_datagram),
            local_addr=("0.0.0.0", 0),
            allow_broadcast=True,
        )
        pkt = build_mdns_ptr_query(service_type)
        for tgt in (MDNS_ADDR, *ipv4_broadcast_addrs()):
            with contextlib.suppress(OSError):
                transport.sendto(pkt, (tgt, MDNS_PORT))
        await asyncio.sleep(max(0.05, float(timeout)))
    except OSError:
        return []
    finally:
        if transport is not None:
            transport.close()
    if parse_packet is None:
        return raw_replies
    vals = list(found.values())
    return sorted(vals, key=sort_key) if sort_key is not None else vals
