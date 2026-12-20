"""Loopback TCP server tests for Aqara G2H Telnet hotpatch, GPIO, and RTSP Digest fallback."""
from __future__ import annotations

import asyncio
import base64
import gzip
import hashlib
import re
from typing import Any

import pytest

import custom_components.unihome.video.g2h as g2h_mod
from custom_components.unihome.video.g2h import (
    _G2H_KNOWN_OFFSETS,
    _G2HTelnetClient,
    _build_digest_auth_header,
    _send_rtsp_once,
    async_enable_g2h_ram_rtsp,
    async_get_g2h_ir_led,
    async_probe_rtsp,
    async_restore_g2h_ram_binary,
    async_set_g2h_ir_led,
    build_rtsp_url,
)


def _make_synthetic_g2h_elf() -> bytes:
    """Build a synthetic 32-bit ARM ELF image containing G2H miio_task and IR-LED signatures."""
    buf = bytearray(b"\x7fELF\x01\x01\x01" + b"\x00" * 8192)
    task_seq = b"gpio_task\x00\x00\x00miio_task\x00\x00\x00aiot_task\x00"
    buf[0x1200 : 0x1200 + len(task_seq)] = task_seq
    ir_body = b"\x13\x48\x38\xb5\x78\x44"
    buf[0x1800 : 0x1800 + len(ir_body)] = ir_body
    tail = b"\x20\x46\x01\x21\xbd\xe8\x38\x40"
    buf[0x1800 + 0x34 : 0x1800 + 0x34 + len(tail)] = tail
    return bytes(buf)


class _LoopbackTelnetServer:
    """Minimal BusyBox Telnet TCP server supporting IAC negotiation, login, and command dispatch."""

    def __init__(
        self,
        handler: Any,
        *,
        require_password: bool = True,
        expected_user: str = "root",
        expected_password: str = "g2hpw",
        send_iac: bool = True,
        reject_login: bool = False,
    ) -> None:
        self.handler = handler
        self.require_password = require_password
        self.expected_user = expected_user
        self.expected_password = expected_password
        self.send_iac = send_iac
        self.reject_login = reject_login
        self.iac_replies: list[bytes] = []
        self.commands: list[str] = []
        self._server: asyncio.AbstractServer | None = None
        self.port: int = 0

    async def __aenter__(self) -> _LoopbackTelnetServer:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = int(self._server.sockets[0].getsockname()[1])
        return self

    async def __aexit__(self, *_: Any) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _read_line_clean(self, reader: asyncio.StreamReader) -> str:
        buf = bytearray()
        while True:
            ch = await reader.read(1)
            if not ch:
                return buf.decode("utf-8", errors="ignore").strip()
            if ch == b"\xff":
                opt = await reader.readexactly(2)
                self.iac_replies.append(b"\xff" + opt)
                continue
            if ch == b"\n":
                return buf.decode("utf-8", errors="ignore").rstrip("\r")
            buf.extend(ch)

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            if self.send_iac:
                # IAC WILL ECHO (251, 1), IAC DO NAWS (253, 31)
                writer.write(bytes((255, 251, 1, 255, 253, 31)))
            writer.write(b"Aqara-G2H login: ")
            await writer.drain()
            user = await self._read_line_clean(reader)
            if self.reject_login and not self.require_password:
                writer.write(b"Login incorrect\r\n")
                await writer.drain()
                return
            if self.require_password:
                writer.write(b"Password: ")
                await writer.drain()
                pw = await self._read_line_clean(reader)
                if self.reject_login or user != self.expected_user or pw != self.expected_password:
                    writer.write(b"Login incorrect\r\n")
                    await writer.drain()
                    return
            writer.write(b"~ # ")
            await writer.drain()

            while True:
                line = await self._read_line_clean(reader)
                if not line:
                    if reader.at_eof():
                        break
                    continue
                if line.startswith("stty -echo"):
                    continue
                m_rdy = re.match(r"printf '\\n(__UH_RDY__)\\n'", line)
                if m_rdy:
                    writer.write(b"\r\n__UH_RDY__\r\n")
                    await writer.drain()
                    continue
                m_eof = re.match(r"printf '\\n(__UH_EOF_[^']+)\\n'", line)
                if m_eof:
                    marker = m_eof.group(1)
                    writer.write(f"\n{marker}\n".encode())
                    await writer.drain()
                    continue
                self.commands.append(line)
                out = self.handler(line)
                if out:
                    writer.write(out.encode("utf-8") + b"\r\n")
                    await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionResetError, BrokenPipeError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass


class _LoopbackRtspServer:
    """Minimal loopback RTSP TCP server supporting stateful activation and Digest auth."""

    def __init__(self, *, active: bool = True, require_digest: bool = False) -> None:
        self.active = active
        self.require_digest = require_digest
        self.requests: list[str] = []
        self._server: asyncio.AbstractServer | None = None
        self.port: int = 0

    async def __aenter__(self) -> _LoopbackRtspServer:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = int(self._server.sockets[0].getsockname()[1])
        return self

    async def __aexit__(self, *_: Any) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                buf = bytearray()
                while b"\r\n\r\n" not in buf:
                    chunk = await reader.read(4096)
                    if not chunk:
                        return
                    buf.extend(chunk)
                req = buf.decode("utf-8", errors="ignore")
                self.requests.append(req)
                first = req.splitlines()[0]
                method = first.split()[0]
                cseq_m = re.search(r"CSeq:\s*(\d+)", req, re.IGNORECASE)
                cseq = cseq_m.group(1) if cseq_m else "1"
                if not self.active:
                    writer.write(f"RTSP/1.0 503 Service Unavailable\r\nCSeq: {cseq}\r\n\r\n".encode())
                    await writer.drain()
                    return
                if self.require_digest and "Authorization: Digest " not in req:
                    writer.write(
                        f'RTSP/1.0 401 Unauthorized\r\nCSeq: {cseq}\r\n'
                        f'WWW-Authenticate: Digest realm="g2h", nonce="nonce123", qop="auth", opaque="op9"\r\n\r\n'.encode()
                    )
                    await writer.drain()
                    continue
                if method == "DESCRIBE":
                    sdp = "v=0\r\na=rtpmap:96 H264/90000\r\na=rtpmap:8 PCMA/8000\r\n"
                    writer.write(
                        (
                            f"RTSP/1.0 200 OK\r\nCSeq: {cseq}\r\nServer: G2H-RTSP/1.0\r\n"
                            f"Content-Type: application/sdp\r\nContent-Length: {len(sdp)}\r\n\r\n{sdp}"
                        ).encode()
                    )
                else:
                    writer.write(
                        f"RTSP/1.0 200 OK\r\nCSeq: {cseq}\r\nPublic: OPTIONS, DESCRIBE, SETUP, PLAY\r\n\r\n".encode()
                    )
                await writer.drain()
        except (ConnectionResetError, BrokenPipeError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass


def _redirect_g2h_ports(
    monkeypatch: pytest.MonkeyPatch,
    *,
    telnet_port: int | None = None,
    rtsp_port: int | None = None,
) -> None:
    orig_open = asyncio.open_connection

    async def _wrapped_open(host: Any = None, port: Any = None, **kwargs: Any):
        if telnet_port is not None and int(port or 0) == 23:
            return await orig_open("127.0.0.1", telnet_port, **kwargs)
        if rtsp_port is not None and int(port or 0) == 554:
            return await orig_open("127.0.0.1", rtsp_port, **kwargs)
        return await orig_open(host, port, **kwargs)

    monkeypatch.setattr(asyncio, "open_connection", _wrapped_open)


async def test_telnet_client_iac_login_run_and_errors() -> None:
    def _on_cmd(cmd: str) -> str:
        if cmd == "uname -a":
            return "Linux g2h 4.9.37\r\narmv7l"
        return ""

    async with _LoopbackTelnetServer(_on_cmd, expected_user="root", expected_password="pw1") as srv:
        async with _G2HTelnetClient("127.0.0.1", port=srv.port, timeout=2.0) as cli:
            await cli.login(user="root", password="pw1")
            out = await cli.run("uname -a", timeout=2.0)
            assert out == "Linux g2h 4.9.37\narmv7l"
        # Server received IAC DONT ECHO (255,254,1) and IAC WONT NAWS (255,252,31)
        joined_iac = b"".join(srv.iac_replies)
        assert bytes((255, 254, 1)) in joined_iac
        assert bytes((255, 252, 31)) in joined_iac

    # Rejected password raises PermissionError
    async with _LoopbackTelnetServer(_on_cmd, expected_user="root", expected_password="pw1") as srv:
        async with _G2HTelnetClient("127.0.0.1", port=srv.port, timeout=2.0) as cli:
            with pytest.raises(PermissionError, match="password rejected"):
                await cli.login(user="root", password="wrong")

    # Rejected username (no password prompt) raises PermissionError
    async with _LoopbackTelnetServer(_on_cmd, require_password=False, reject_login=True) as srv:
        async with _G2HTelnetClient("127.0.0.1", port=srv.port, timeout=2.0) as cli:
            with pytest.raises(PermissionError, match="login rejected"):
                await cli.login(user="bad", password="")


async def test_telnet_client_read_until_timeout_and_eof() -> None:
    async def _silent_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await asyncio.sleep(0.3)
        writer.close()

    server = await asyncio.start_server(_silent_handler, "127.0.0.1", 0)
    port = int(server.sockets[0].getsockname()[1])
    try:
        async with _G2HTelnetClient("127.0.0.1", port=port, timeout=0.05) as cli:
            with pytest.raises(TimeoutError):
                await cli._read_until((b"login:",), timeout=0.05)
    finally:
        server.close()
        await server.wait_closed()

    async def _eof_handler(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.close()
        await writer.wait_closed()

    server2 = await asyncio.start_server(_eof_handler, "127.0.0.1", 0)
    port2 = int(server2.sockets[0].getsockname()[1])
    try:
        async with _G2HTelnetClient("127.0.0.1", port=port2, timeout=1.0) as cli:
            with pytest.raises(ConnectionError, match="closed"):
                await cli._read_until((b"login:",), timeout=1.0)
    finally:
        server2.close()
        await server2.wait_closed()


async def test_rtsp_send_once_and_digest_python_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(g2h_mod, "_native_core", lambda: None)

    hdr_qop = _build_digest_auth_header(
        challenge='Digest realm="r1", nonce="n1", qop="auth", algorithm="MD5-SESS", opaque="op1"',
        method="DESCRIBE",
        uri="rtsp://127.0.0.1:554/14",
        username="u1",
        password="p1",
    )
    assert 'username="u1"' in hdr_qop
    assert "qop=auth" in hdr_qop
    assert 'opaque="op1"' in hdr_qop
    ha1 = hashlib.md5(b"u1:r1:p1").hexdigest()
    ha1_sess = hashlib.md5(f"{ha1}:n1:unihome01".encode()).hexdigest()
    ha2 = hashlib.md5(b"DESCRIBE:rtsp://127.0.0.1:554/14").hexdigest()
    expected_resp = hashlib.md5(f"{ha1_sess}:n1:00000001:unihome01:auth:{ha2}".encode()).hexdigest()
    assert f'response="{expected_resp}"' in hdr_qop

    hdr_basic_digest = _build_digest_auth_header(
        challenge='Digest realm="r2", nonce="n2"',
        method="OPTIONS",
        uri="rtsp://127.0.0.1:554/14",
        username="u2",
        password="p2",
    )
    assert "qop=" not in hdr_basic_digest
    ha1_2 = hashlib.md5(b"u2:r2:p2").hexdigest()
    ha2_2 = hashlib.md5(b"OPTIONS:rtsp://127.0.0.1:554/14").hexdigest()
    expected_2 = hashlib.md5(f"{ha1_2}:n2:{ha2_2}".encode()).hexdigest()
    assert f'response="{expected_2}"' in hdr_basic_digest

    async with _LoopbackRtspServer(active=True, require_digest=True) as rtsp:
        raw = await _send_rtsp_once(
            "127.0.0.1",
            rtsp.port,
            f"OPTIONS rtsp://127.0.0.1:{rtsp.port}/14 RTSP/1.0\r\nCSeq: 1\r\n\r\n".encode(),
            2.0,
        )
        assert "401 Unauthorized" in raw

        url = build_rtsp_url(
            host="127.0.0.1",
            port=rtsp.port,
            path="/14",
            username="u@1",
            password="p@ss:123#%",
        )
        probe = await async_probe_rtsp(url, timeout=2.0, method="DESCRIBE")
        assert probe["ok"] is True
        assert probe["status"] == 200
        assert "H264" in probe["codecs"]
        assert "PCMA" in probe["codecs"]


async def test_enable_g2h_ram_rtsp_already_active_and_tmpfs_abort(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="host is required"):
        await async_enable_g2h_ram_rtsp("")

    async with _LoopbackRtspServer(active=True) as rtsp:
        _redirect_g2h_ports(monkeypatch, rtsp_port=rtsp.port)
        res = await async_enable_g2h_ram_rtsp("127.0.0.1", channel="/14")
        assert res["ok"] is True
        assert res["already_active"] is True
        assert res["codecs"] == ["H264", "PCMA"]
        assert res["flash_written"] is False

    # tmpfs check failure aborts before patching
    def _bad_tmpfs(cmd: str) -> str:
        if "df /tmp/out" in cmd:
            return "/dev/mtdblock5 4096 2048 2048 50% /tmp/out"
        return ""

    async with (
        _LoopbackRtspServer(active=False) as rtsp,
        _LoopbackTelnetServer(_bad_tmpfs, require_password=False) as telnet,
    ):
        _redirect_g2h_ports(monkeypatch, telnet_port=telnet.port, rtsp_port=rtsp.port)
        with pytest.raises(RuntimeError, match="tmpfs layout check failed"):
            await async_enable_g2h_ram_rtsp("127.0.0.1")


async def test_enable_g2h_ram_rtsp_known_offsets_and_gzip_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    raw_elf = _make_synthetic_g2h_elf()
    orig_md5 = hashlib.md5(raw_elf).hexdigest()
    gz_b64 = base64.b64encode(gzip.compress(raw_elf)).decode("ascii")

    async def _fast_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)

    # First run: unknown MD5 -> gzip+base64 fallback -> patch -> RTSP becomes active -> GPIO62 restored
    rtsp_srv_box: list[_LoopbackRtspServer] = []
    ir_restored = {"done": False}

    def _telnet_gzip_handler(cmd: str) -> str:
        if "df /tmp/out" in cmd:
            return "tmpfs 32768 4096 28672 13% /tmp/out\nBIN_OK"
        if "md5sum /tmp/out/camera.orig" in cmd:
            return orig_md5
        if "busybox gzip -c /tmp/out/camera.orig" in cmd:
            return gz_b64
        if "cat /sys/class/gpio/gpio62/value" in cmd:
            return "1"
        if "killall -9 camera" in cmd:
            rtsp_srv_box[0].active = True
            return ""
        if "echo 1 > /sys/class/gpio/gpio62/value" in cmd:
            ir_restored["done"] = True
            return ""
        if "ps w | grep" in cmd:
            return "101 root 0:05 camera -M\n102 root 0:01 ha_master"
        return ""

    try:
        async with (
            _LoopbackRtspServer(active=False) as rtsp,
            _LoopbackTelnetServer(_telnet_gzip_handler, require_password=False) as telnet,
        ):
            rtsp_srv_box.append(rtsp)
            _redirect_g2h_ports(monkeypatch, telnet_port=telnet.port, rtsp_port=rtsp.port)
            res = await async_enable_g2h_ram_rtsp("127.0.0.1", channel="14")
            assert res["ok"] is True
            assert res["already_active"] is False
            assert res["orig_md5"] == orig_md5
            assert res["homekit_intact"] is True
            assert res["flash_written"] is False
            assert "H264" in res["codecs"]
            assert ir_restored["done"] is True
            assert orig_md5 in _G2H_KNOWN_OFFSETS

        # Second run: known MD5 fast-path -> slice check succeeds without gzip dump
        task_off, irled_off, _ = _G2H_KNOWN_OFFSETS[orig_md5]
        s1_b64 = base64.b64encode(raw_elf[task_off - 16 : task_off - 16 + 48]).decode("ascii")
        s2_b64 = base64.b64encode(raw_elf[irled_off : irled_off + 64]).decode("ascii")
        rtsp_srv_box.clear()
        gzip_called = {"flag": False}

        def _telnet_known_handler(cmd: str) -> str:
            if "df /tmp/out" in cmd:
                return "tmpfs 32768 4096 28672 13% /tmp/out\nBIN_OK"
            if "md5sum /tmp/out/camera.orig" in cmd:
                return orig_md5
            if "__SEP__" in cmd:
                return f"{s1_b64}__SEP__{s2_b64}"
            if "busybox gzip" in cmd:
                gzip_called["flag"] = True
                return gz_b64
            if "cat /sys/class/gpio/gpio62/value" in cmd:
                return "0"
            if "killall -9 camera" in cmd:
                rtsp_srv_box[0].active = True
                return ""
            if "ps w | grep" in cmd:
                return "101 root 0:05 camera -M\n103 root 0:01 proxy_server"
            return ""

        async with (
            _LoopbackRtspServer(active=False) as rtsp2,
            _LoopbackTelnetServer(_telnet_known_handler, require_password=False) as telnet2,
        ):
            rtsp_srv_box.append(rtsp2)
            _redirect_g2h_ports(monkeypatch, telnet_port=telnet2.port, rtsp_port=rtsp2.port)
            res2 = await async_enable_g2h_ram_rtsp("127.0.0.1", channel="14")
            assert res2["ok"] is True
            assert res2["homekit_intact"] is True
            assert gzip_called["flag"] is False
    finally:
        _G2H_KNOWN_OFFSETS.pop(orig_md5, None)


async def test_g2h_ir_led_gpio_and_restore_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    gpio_state = {"ir": "0", "cut": "1"}
    backup_exists = {"present": True}

    def _gpio_handler(cmd: str) -> str:
        if "echo 1 > /sys/class/gpio/gpio62/value" in cmd:
            gpio_state["ir"] = "1"
        elif "echo 0 > /sys/class/gpio/gpio62/value" in cmd:
            gpio_state["ir"] = "0"
        if "echo ir=" in cmd:
            return f"ir={gpio_state['ir']} cut={gpio_state['cut']}"
        if "camera.restore" in cmd:
            return "RESTORED" if backup_exists["present"] else "NO_BACKUP"
        if "ps w | grep" in cmd:
            return "101 root 0:05 camera -M\n102 root 0:01 ha_master"
        return ""

    async def _fast_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)

    async with _LoopbackTelnetServer(_gpio_handler, require_password=False) as telnet:
        _redirect_g2h_ports(monkeypatch, telnet_port=telnet.port)

        r_get = await async_get_g2h_ir_led("127.0.0.1")
        assert r_get == {"ok": True, "host": "127.0.0.1", "ir_on": False, "night_mode": True}

        r_set_on = await async_set_g2h_ir_led("127.0.0.1", True)
        assert r_set_on == {"ok": True, "host": "127.0.0.1", "ir_on": True, "night_mode": True}

        r_set_off = await async_set_g2h_ir_led("127.0.0.1", False)
        assert r_set_off == {"ok": True, "host": "127.0.0.1", "ir_on": False, "night_mode": True}

        r_rest = await async_restore_g2h_ram_binary("127.0.0.1")
        assert r_rest == {"ok": True, "restored": True, "homekit_intact": True}

        backup_exists["present"] = False
        r_nobak = await async_restore_g2h_ram_binary("127.0.0.1")
        assert r_nobak == {"ok": True, "restored": False, "homekit_intact": True}

    with pytest.raises(ValueError):
        await async_get_g2h_ir_led("")
    with pytest.raises(ValueError):
        await async_set_g2h_ir_led("", True)
    with pytest.raises(ValueError):
        await async_restore_g2h_ram_binary("")
