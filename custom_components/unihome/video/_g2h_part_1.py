from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'g2h' == '__init__' else _il.import_module('.g2h', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

_LOG = logging.getLogger(__name__)
_G2H_MODELS = G2H_MODELS
_G2H_PRO_MODELS = G2H_PRO_MODELS
_STRIP_MAC_SUFFIX_RE = re.compile(
    r"\s*[-–—(（]\s*(?:[0-9A-Fa-f]{2}[:\-]){5}[0-9A-Fa-f]{2}\s*[)）]?\s*$"
)
_RAW_G2H_NAME_RE = re.compile(
    r"^(?:camera-hub-g2h(?:pro)?(?:-[0-9a-f]{1,6})?|aqara\s+camera\s+hub\s+g2h(?:\s+pro)?(?:\s+pair)?|aqara\s+g2h(?:\s+pro)?(?:\s*\([0-9a-f]{4}\))?)$",
    re.IGNORECASE,
)
_HEX4_SUFFIX_RE = re.compile(r"g2h(?:\s*pro)?[-_\s(]+([0-9a-f]{4})\b", re.IGNORECASE)
_SLUG_MAC12_RE = re.compile(r"(?:^|_)((?:[0-9a-f]{2}_){5}[0-9a-f]{2}|[0-9a-f]{12})$", re.IGNORECASE)
_LUMI_ID_MAC_RE = re.compile(r"^lumi\d*\.([0-9a-f]{12})$", re.IGNORECASE)
_DIGEST_KV_RE = re.compile(r'(\w+)\s*=\s*(?:"([^"]*)"|([^\s,]+))')
_MD5_HEX_RE = re.compile(r"[0-9a-fA-F]{32}")
def _safe_port(value: Any, default: int = 554) -> int:
    with contextlib.suppress(TypeError, ValueError):
        port = int(value or 0)
        if 1 <= port <= 65535:
            return port
    return default
# Verified firmware offsets keyed by /tmp/out/camera.orig MD5.
_G2H_KNOWN_OFFSETS: dict[str, tuple[int, int, str]] = {
    "69a734d79cfc3b10c822878981fba18a": (0x32B7B0, 0x1754E4, "600d0725697d9f89e718e0f14b9405ce"),  # G2H fw 2.2.8
}
_G2H_TASK_BEFORE = b"gpio_task\x00"
_G2H_TASK_MIIO = b"miio_task\x00"
_G2H_TASK_RTSP = b"rtsp_task\x00"
_G2H_TASK_AFTER = b"aiot_task\x00"
_IRLED_ORIG_BODY = b"\x48\x38\xb5\x78\x44"
_IRLED_PATCH_PREFIX = b"\x00\x20\x70\x47\x78\x44"
_IRLED_TAIL_MARKER = b"\x20\x46\x01\x21\xbd\xe8\x38\x40"
_IRLED_TAIL_DELTA = 0x34
_IP_HOST_RE = re.compile(r"(?:\d{1,3}\.){3}\d{1,3}|[A-Za-z0-9.-]+\.local")
_EZVIZ_CH_RE = re.compile(r"^(/Streaming/Channels/\d+)01(\?.*)?$", re.I)
_EZVIZ_LEGACY_RE = re.compile(r"^(/h264/ch\d+/)main(/av_stream.*)$", re.I)
_DAHUA_CH_RE = re.compile(r"^(/cam/realmonitor\?.*?\bsubtype=)0(\b.*)$", re.I)
_ISAPI_CH_NUM_RE = re.compile(r"^/Streaming/Channels/(\d+)01(?:\?.*)?$", re.I)
def infer_rtsp_sub_path(path: str, brand: str = "") -> str:
    """Return paired H.264/lower-bitrate sub-stream RTSP path when known, else empty string."""
    p = str(path or "").strip()
    if not p:
        return ""
    core = _native_core()
    if core is not None:
        return str(core.infer_rtsp_sub_path(p) or "")
    if m := _EZVIZ_CH_RE.match(p):
        return f"{m.group(1)}02{m.group(2) or ''}"
    if m := _EZVIZ_LEGACY_RE.match(p):
        return f"{m.group(1)}sub{m.group(2)}"
    if m := _DAHUA_CH_RE.match(p):
        return f"{m.group(1)}1{m.group(2)}"
    low = p.lower()
    if low == "/stream1":
        return "/stream2"
    if low == "/live/ch0":
        return "/live/ch1"
    return ""
def ezviz_fallback_path(path: str) -> str:
    """Return legacy EZVIZ ``/h264/ch{N}/main/av_stream`` path for ISAPI ``/Streaming/Channels/{N}01``."""
    p = str(path or "").strip()
    if not p:
        return ""
    core = _native_core()
    if core is not None:
        return str(core.ezviz_fallback_path(p) or "")
    m = _ISAPI_CH_NUM_RE.match(p)
    return f"/h264/ch{m.group(1)}/main/av_stream" if m else ""
def slug_source_id(raw: str) -> str:
    """Return a stable lowercase identifier fragment for a video source."""
    return re.sub(r"[^a-z0-9_]+", "_", raw.lower()).strip("_") or "cam"
def find_g2h_patch_offsets(data: bytes) -> dict[str, Any]:
    """Locate and verify task-table and ``irled_proc`` patch offsets inside a G2H ``camera`` ELF."""
    core = _native_core()
    if core is not None:
        return dict(core.g2h_find_patch_offsets(bytes(data)))
    if len(data) < 4096 or data[:4] != b"\x7fELF" or data[4] != 1:
        raise ValueError("not a valid 32-bit ARM ELF G2H camera binary")

    task_off: int | None = None
    task_already_patched = False
    pos = 0
    while True:
        idx = data.find(_G2H_TASK_BEFORE, pos)
        if idx < 0:
            break
        win_start = idx + len(_G2H_TASK_BEFORE)
        win = data[win_start : win_start + 64]
        rel_miio = win.find(_G2H_TASK_MIIO)
        rel_rtsp = win.find(_G2H_TASK_RTSP)
        rel_slot = rel_miio if rel_miio >= 0 else rel_rtsp
        if rel_slot >= 0 and _G2H_TASK_AFTER in win[rel_slot + len(_G2H_TASK_MIIO) :]:
            if task_off is not None:
                raise ValueError("multiple G2H task-table candidates matched")
            task_off = win_start + rel_slot
            task_already_patched = rel_miio < 0
        pos = idx + 1

    if task_off is None:
        raise ValueError("G2H task-table signature (gpio_task -> miio_task -> aiot_task) not found")

    irled_off: int | None = None
    irled_already_patched = False
    pos = 0
    while True:
        idx = data.find(_IRLED_ORIG_BODY, pos)
        if idx < 0:
            break
        if idx >= 1:
            cand = idx - 1
            tail_idx = cand + _IRLED_TAIL_DELTA
            if data[tail_idx : tail_idx + len(_IRLED_TAIL_MARKER)] == _IRLED_TAIL_MARKER:
                if irled_off is not None:
                    raise ValueError("multiple irled_proc candidates matched")
                irled_off = cand
                irled_already_patched = False
        pos = idx + 1

    if irled_off is None:
        pos = 0
        while True:
            idx = data.find(_IRLED_PATCH_PREFIX, pos)
            if idx < 0:
                break
            tail_idx = idx + _IRLED_TAIL_DELTA
            if data[tail_idx : tail_idx + len(_IRLED_TAIL_MARKER)] == _IRLED_TAIL_MARKER:
                if irled_off is not None:
                    raise ValueError("multiple irled_proc candidates matched")
                irled_off = idx
                irled_already_patched = True
            pos = idx + 1

    if irled_off is None:
        raise ValueError("G2H irled_proc signature not found")

    return {
        "md5": hashlib.md5(data).hexdigest(),
        "task_offset": task_off,
        "irled_offset": irled_off,
        "task_patched": task_already_patched,
        "irled_patched": irled_already_patched,
    }
def patch_g2h_camera_binary(data: bytes) -> tuple[bytes, dict[str, Any]]:
    """Patch G2H ``camera`` ELF in memory to enable ``rtsp_task`` alongside HomeKit with no IR blink."""
    core = _native_core()
    if core is not None:
        res = core.g2h_patch_camera_binary(bytes(data))
        meta = {
            "md5": res["original_md5"],
            "patched_md5": res["patched_md5"],
            "task_offset": int(res["task_offset"]),
            "irled_offset": int(res["irled_offset"]),
            "task_patched": bool(res["task_already_patched"]),
            "irled_patched": bool(res["irled_already_patched"]),
        }
        return bytes(res["patched_binary"]), meta
    meta = find_g2h_patch_offsets(data)
    buf = bytearray(data)
    task_off = int(meta["task_offset"])
    irled_off = int(meta["irled_offset"])
    buf[task_off : task_off + 9] = b"rtsp_task"
    buf[irled_off : irled_off + 4] = b"\x00\x20\x70\x47"
    out = bytes(buf)
    meta["patched_md5"] = hashlib.md5(out).hexdigest()
    return out, meta
class _G2HTelnetClient:
    """Minimal asyncio Telnet shell client for rooted Aqara G2H BusyBox."""

    def __init__(self, host: str, port: int = 23, timeout: float = 8.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None

    async def __aenter__(self) -> _G2HTelnetClient:
        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port),
            timeout=self.timeout,
        )
        return self

    async def __aexit__(self, *_: Any) -> None:
        await safe_close_writer(self._writer)
        self._reader = None
        self._writer = None

    async def _read_until(self, markers: tuple[bytes, ...], *, timeout: float | None = None) -> bytes:
        assert self._reader is not None and self._writer is not None
        buf = bytearray()
        max_mlen = max(len(m) for m in markers)
        deadline = asyncio.get_running_loop().time() + (timeout or self.timeout)
        while True:
            left = deadline - asyncio.get_running_loop().time()
            if left <= 0:
                raise TimeoutError(f"telnet timeout waiting for {markers!r}")
            chunk = await asyncio.wait_for(self._reader.read(4096), timeout=left)
            if not chunk:
                raise ConnectionError("telnet connection closed")
            # Reply WONT/DONT to IAC negotiations inline so BusyBox login proceeds cleanly.
            if b"\xff" in chunk:
                cleaned = bytearray()
                i = 0
                n = len(chunk)
                while i < n:
                    b = chunk[i]
                    if b == 0xFF and i + 2 < n:
                        cmd, opt = chunk[i + 1], chunk[i + 2]
                        if cmd in (251, 252):
                            self._writer.write(bytes((255, 254, opt)))
                        elif cmd in (253, 254):
                            self._writer.write(bytes((255, 252, opt)))
                        i += 3
                        continue
                    cleaned.append(b)
                    i += 1
            else:
                cleaned = chunk
            if cleaned:
                prev_len = len(buf)
                buf.extend(cleaned)
                tail_start = max(0, prev_len - max_mlen + 1)
                for m in markers:
                    if buf.find(m, tail_start) >= 0:
                        return bytes(buf)

    async def login(self, user: str = "root", password: str = "") -> None:
        assert self._writer is not None
        banner = await self._read_until((b"login:", b"# ", b"$ "))
        if b"login:" in banner:
            self._writer.write((user or "root").encode() + b"\n")
            await self._writer.drain()
            nxt = await self._read_until((b"Password:", b"# ", b"$ ", b"Login incorrect"))
            if b"Login incorrect" in nxt:
                raise PermissionError("G2H telnet login rejected")
            if b"Password:" in nxt:
                self._writer.write(password.encode() + b"\n")
                await self._writer.drain()
                res = await self._read_until((b"# ", b"$ ", b"Login incorrect"))
                if b"Login incorrect" in res:
                    raise PermissionError("G2H telnet password rejected")
        self._writer.write(b"stty -echo\nprintf '\\n__UH_RDY__\\n'\n")
        await self._writer.drain()
        await self._read_until((b"\n__UH_RDY__\n", b"\n__UH_RDY__\r\n"), timeout=3.0)

    async def run(self, command: str, *, timeout: float = 12.0) -> str:
        assert self._writer is not None
        marker = f"__UH_EOF_{id(self)}_{int(asyncio.get_running_loop().time() * 1000)}__"
        self._writer.write(f"{command}\nprintf '\\n{marker}\\n'\n".encode())
        await self._writer.drain()
        raw = await self._read_until((marker.encode(),), timeout=timeout)
        text = raw.decode("utf-8", errors="ignore")
        idx = text.find(marker)
        if idx >= 0:
            text = text[:idx]
        return text.replace("\r\n", "\n").strip()
async def _read_rtsp_reply(reader: asyncio.StreamReader) -> str:
    buf = bytearray()
    content_len: int | None = None
    header_end = -1
    while len(buf) < 16384:
        chunk = await reader.read(4096)
        if not chunk:
            break
        buf.extend(chunk)
        if header_end < 0:
            header_end = buf.find(b"\r\n\r\n")
            if header_end >= 0:
                hdr_text = bytes(buf[:header_end]).decode("utf-8", errors="ignore")
                for ln in hdr_text.splitlines()[1:]:
                    if ln.lower().startswith("content-length:"):
                        with contextlib.suppress(ValueError):
                            content_len = max(0, int(ln.split(":", 1)[1].strip()))
                        break
                if content_len is None:
                    break
        if header_end >= 0 and content_len is not None and len(buf) >= header_end + 4 + content_len:
            break
    return bytes(buf).decode("utf-8", errors="ignore")
async def _send_rtsp_once(host: str, port: int, raw_req: bytes, timeout: float) -> str:
    writer: asyncio.StreamWriter | None = None
    try:
        async with asyncio.timeout(timeout):
            reader, writer = await asyncio.open_connection(host, port)
            writer.write(raw_req)
            await writer.drain()
            return await _read_rtsp_reply(reader)
    finally:
        await safe_close_writer(writer)
_ORIG_SEND_RTSP_ONCE = _send_rtsp_once
def _build_digest_auth_header(
    *,
    challenge: str,
    method: str,
    uri: str,
    username: str,
    password: str,
) -> str:
    core = _native_core()
    if core is not None:
        hdr = core.rtsp_build_auth_header(
            method,
            uri,
            username,
            password,
            challenge,
            "00000001",
            "unihome01",
        )
        if hdr:
            return str(hdr)
    params = {
        k.lower(): (v1 if v1 is not None and v1 != "" else (v2 or ""))
        for k, v1, v2 in _DIGEST_KV_RE.findall(challenge)
    }
    realm = params.get("realm", "")
    nonce = params.get("nonce", "")
    algo = params.get("algorithm", "MD5").upper()
    qop_opts = [q.strip().lower() for q in params.get("qop", "").split(",") if q.strip()]
    cnonce = "unihome01"
    nc = "00000001"
    ha1 = hashlib.md5(f"{username}:{realm}:{password}".encode()).hexdigest()
    if algo == "MD5-SESS":
        ha1 = hashlib.md5(f"{ha1}:{nonce}:{cnonce}".encode()).hexdigest()
    ha2 = hashlib.md5(f"{method}:{uri}".encode()).hexdigest()
    if "auth" in qop_opts:
        resp_hash = hashlib.md5(f"{ha1}:{nonce}:{nc}:{cnonce}:auth:{ha2}".encode()).hexdigest()
        parts = [
            f'username="{username}"',
            f'realm="{realm}"',
            f'nonce="{nonce}"',
            f'uri="{uri}"',
            f'response="{resp_hash}"',
            "qop=auth",
            f"nc={nc}",
            f'cnonce="{cnonce}"',
        ]
    else:
        resp_hash = hashlib.md5(f"{ha1}:{nonce}:{ha2}".encode()).hexdigest()
        parts = [
            f'username="{username}"',
            f'realm="{realm}"',
            f'nonce="{nonce}"',
            f'uri="{uri}"',
            f'response="{resp_hash}"',
        ]
    if params.get("opaque"):
        parts.append(f'opaque="{params["opaque"]}"')
    return "Digest " + ", ".join(parts)
async def async_probe_rtsp(
    url: str,
    *,
    timeout: float = 2.5,
    method: str = "DESCRIBE",
) -> dict[str, Any]:
    """Send one lightweight async RTSP OPTIONS/DESCRIBE check with RFC 2617 Digest & Basic auth support."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if not host:
        return {"ok": False, "reachable": False, "status": 0, "error": "invalid_url"}
    port = int(parts.port or 554)
    clean_path = parts.path or "/"
    if parts.query:
        clean_path = f"{clean_path}?{parts.query}"
    req_url = f"rtsp://{host}:{port}{clean_path}"
    has_creds = parts.username is not None or parts.password is not None
    user = unquote(parts.username) if parts.username is not None else ""
    pw = unquote(parts.password) if parts.password is not None else ""

    def _fmt_req(cseq: int, auth_header: str = "") -> bytes:
        core = _native_core()
        if core is not None:
            extra: list[tuple[str, str]] = []
            if method == "DESCRIBE":
                extra.append(("Accept", "application/sdp"))
            if auth_header:
                extra.append(("Authorization", auth_header))
            return str(core.rtsp_build_request(method, req_url, cseq, extra)).encode()
        hdrs = [f"{method} {req_url} RTSP/1.0", f"CSeq: {cseq}", "User-Agent: UniHome/1.0"]
        if method == "DESCRIBE":
            hdrs.append("Accept: application/sdp")
        if auth_header:
            hdrs.append(f"Authorization: {auth_header}")
        return ("\r\n".join(hdrs) + "\r\n\r\n").encode()

    def _parse_rtsp_reply(raw_text: str) -> tuple[int, str, list[tuple[str, str]], str]:
        lines = raw_text.splitlines()
        first_line = lines[0] if lines else ""
        m = re.match(r"RTSP/\d\.\d\s+(\d{3})\s*(.*)", first_line)
        reason = m.group(2).strip() if m else ""
        core = _native_core()
        if core is not None:
            parsed = core.rtsp_parse_response(raw_text.encode("utf-8", errors="ignore"))
            status_code = int(parsed.get("status_code") or 0)
            headers = [(str(k), str(v)) for k, v in (parsed.get("headers") or ())]
            body = str(parsed.get("body") or "")
            return status_code, reason, headers, body
        if not m:
            return 0, "", [], ""
        head_body = re.split(r"\r?\n\r?\n", raw_text, maxsplit=1)
        head_text = head_body[0]
        body = head_body[1] if len(head_body) == 2 else ""
        headers = []
        for ln in head_text.splitlines()[1:]:
            if not ln.strip():
                break
            if ":" in ln:
                k, v = ln.split(":", 1)
                headers.append((k.strip(), v.strip()))
        return int(m.group(1)), reason, headers, body

    t_start = asyncio.get_running_loop().time()
    use_single_socket = _send_rtsp_once is _ORIG_SEND_RTSP_ONCE
    reader: asyncio.StreamReader | None = None
    writer: asyncio.StreamWriter | None = None
    try:
        try:
            if use_single_socket:
                async with asyncio.timeout(timeout):
                    reader, writer = await asyncio.open_connection(host, port)
                    writer.write(_fmt_req(1))
                    await writer.drain()
                    text = await _read_rtsp_reply(reader)
            else:
                text = await _send_rtsp_once(host, port, _fmt_req(1), timeout)
        except (OSError, TimeoutError) as err:
            return {"ok": False, "reachable": False, "status": 0, "error": str(err) or type(err).__name__}

        status, reason, headers, body = _parse_rtsp_reply(text)
        if status <= 0:
            first_line = text.splitlines()[0] if text else ""
            return {"ok": False, "reachable": bool(text), "status": 0, "error": first_line or "invalid_rtsp_reply"}

        if status == 401 and has_creds and (user or pw):
            www_headers = [v for k, v in headers if k.lower() == "www-authenticate"]
            digest_ch = next((h for h in www_headers if h.lower().startswith("digest ")), "")
            basic_ch = next((h for h in www_headers if h.lower().startswith("basic")), "")
            auth_hdr = ""
            if digest_ch:
                auth_hdr = _build_digest_auth_header(
                    challenge=digest_ch,
                    method=method,
                    uri=req_url,
                    username=user,
                    password=pw,
                )
            elif basic_ch or not www_headers:
                tok = base64.b64encode(f"{user}:{pw}".encode()).decode()
                auth_hdr = f"Basic {tok}"
            if auth_hdr:
                rem_timeout = max(0.8, timeout - (asyncio.get_running_loop().time() - t_start))
                req2 = _fmt_req(2, auth_hdr)
                text2 = ""
                if use_single_socket and writer is not None and reader is not None:
                    with contextlib.suppress(OSError, TimeoutError, ConnectionError, EOFError):
                        async with asyncio.timeout(rem_timeout):
                            writer.write(req2)
                            await writer.drain()
                            text2 = await _read_rtsp_reply(reader)
                if not text2:
                    rem_timeout = max(0.8, timeout - (asyncio.get_running_loop().time() - t_start))
                    with contextlib.suppress(OSError, TimeoutError):
                        text2 = await _send_rtsp_once(host, port, req2, rem_timeout)
                if text2:
                    st2, rsn2, hdrs2, body2 = _parse_rtsp_reply(text2)
                    if st2 > 0:
                        text = text2
                        status = st2
                        reason = rsn2
                        headers = hdrs2
                        body = body2

        server_hdr = next((v for k, v in headers if k.lower() == "server"), "")
        core = _native_core()
        if core is not None:
            codecs = list(core.rtsp_extract_sdp_codecs(body or text))
        else:
            codecs = sorted(set(re.findall(r"a=rtpmap:\d+\s+([A-Za-z0-9_-]+)/", body or text)))
        return {
            "ok": status == 200,
            "reachable": True,
            "status": status,
            "reason": reason,
            "codecs": codecs,
            "auth_required": status == 401,
            "server": server_hdr,
        }
    finally:
        if writer is not None:
            await safe_close_writer(writer)
def _octal_printf_payload(raw: bytes) -> str:
    return "".join(f"\\{b:03o}" for b in raw)
def _read_busybox_slice_cmd(path: str, offset: int, count: int, tmp: str) -> str:
    """Return a BusyBox command that base64-encodes ``path[offset : offset + count]`` without ``dd``."""
    return (
        f"tail -c +{int(offset) + 1} {path} > {tmp} && "
        f"truncate -s {int(count)} {tmp} && "
        f"busybox base64 {tmp}; rm -f {tmp}"
    )
def build_g2h_busybox_patch_cmd(
    task_off: int,
    irled_off: int,
    *,
    expected_md5: str = "",
) -> str:
    """Build a ``dd``-free BusyBox RAM patch command for ``/tmp/out/camera`` verified by size/MD5."""
    if int(task_off) < 0 or int(irled_off) < 0:
        raise ValueError("invalid or overlapping G2H binary patch offsets")
    core = _native_core()
    if core is not None:
        return str(core.g2h_build_busybox_patch_cmd(int(task_off), int(irled_off), expected_md5 or None))
    patches = sorted(((int(irled_off), b"\x00\x20\x70\x47"), (int(task_off), b"rtsp_task")), key=lambda x: x[0])
    (o1, b1), (o2, b2) = patches
    if o1 < 0 or o1 + len(b1) > o2:
        raise ValueError("invalid or overlapping G2H binary patch offsets")
    p1 = _octal_printf_payload(b1)
    p2 = _octal_printf_payload(b2)
    if expected_md5 and not _MD5_HEX_RE.fullmatch(expected_md5):
        raise ValueError("expected_md5 must be strictly 32 ASCII hex characters")
    md5_chk = f"[ \"$(md5sum /tmp/out/camera.uh | awk '{{print $1}}')\" = \"{expected_md5}\" ] && " if expected_md5 else ""
    return (
        "rm -f /tmp/out/camera.uh && "
        "cp -p /tmp/out/camera.orig /tmp/out/camera.uh && "
        f"truncate -s {o1} /tmp/out/camera.uh && "
        f"printf '{p1}' >> /tmp/out/camera.uh && "
        f"tail -c +{o1 + len(b1) + 1} /tmp/out/camera.orig >> /tmp/out/camera.uh && "
        f"truncate -s {o2} /tmp/out/camera.uh && "
        f"printf '{p2}' >> /tmp/out/camera.uh && "
        f"tail -c +{o2 + len(b2) + 1} /tmp/out/camera.orig >> /tmp/out/camera.uh && "
        f"{md5_chk}"
        "chmod +x /tmp/out/camera.uh && "
        "mv /tmp/out/camera.uh /tmp/out/camera && "
        "killall -9 camera"
    )
def _analyze_g2h_gz_b64(b64_gz: str) -> tuple[int, int, str]:
    gz_raw = base64.b64decode(b64_gz)
    core = _native_core()
    if core is not None:
        res = core.g2h_patch_camera_gz(gz_raw)
        return int(res["task_offset"]), int(res["irled_offset"]), str(res["patched_md5"])
    raw_bin = gzip.decompress(gz_raw)
    meta = find_g2h_patch_offsets(raw_bin)
    task_off = int(meta["task_offset"])
    irled_off = int(meta["irled_offset"])
    patches = sorted(
        ((irled_off, b"\x00\x20\x70\x47"), (task_off, b"rtsp_task")),
        key=lambda x: x[0],
    )
    (o1, b1), (o2, b2) = patches
    if o1 < 0 or o1 + len(b1) > o2 or o2 + len(b2) > len(raw_bin):
        raise ValueError("invalid or overlapping G2H binary patch offsets")
    mv = memoryview(raw_bin)
    h = hashlib.md5()
    h.update(mv[:o1])
    h.update(b1)
    h.update(mv[o1 + len(b1) : o2])
    h.update(b2)
    h.update(mv[o2 + len(b2) :])
    return task_off, irled_off, h.hexdigest()
