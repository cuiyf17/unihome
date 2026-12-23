# ruff: noqa: E402, F401, F811, F821, F822
"""Plan and (explicitly gated) enable shell access on a gateway or router.

Rooting a device is a user action with real risk, so this module is built
around a hard safety gate:

* :meth:`RootManager.plan` is pure and does no I/O - it returns the exact
  command plan for a device so a human can read it first.
* :meth:`RootManager.enable` defaults to ``dry_run=True`` and returns the plan
  without running anything. A real run requires BOTH ``dry_run=False`` and
  ``confirm == "I-UNDERSTAND"``; otherwise it is a no-op that echoes the plan.
* Nothing here is called on startup. The transport never roots a device by
  itself; a caller must drive this deliberately.

The command plans encode the *shape* of each vendor's rooting flow (protocol
facts derived clean-room from AlexxIT/XiaomiGateway3). They are
intentionally declarative data, not an exploit kit.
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
import base64
import hashlib
import hmac
import json
import logging
import re
import shlex
import socket
import threading
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from unihome.core.device_classify import AQARA_CAMERA_HUB_MODELS
from unihome.core.types import DeviceInfo
from unihome.net.engine import kill_process
from unihome.net.jsonwire import loads
from unihome.transports._common import normalize_ip

from .shell import ShellResult, ShellRunner

_LOG = logging.getLogger(__name__)

CONFIRM_TOKEN = "I-UNDERSTAND"

TOKEN_PLACEHOLDER = "<token>"
_TOKEN_RE = re.compile(r"[0-9a-fA-F]{32}")
_PROC_NAME_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}")
MOSQUITTO_LAUNCH_CMD = "mosquitto -d"
MGL03_TELNET_CMD = (
    "passwd -d $USER; riu_w 101e 53 3012 || echo enable > /sys/class/tty/tty/enable; telnetd"
)


def miio_system_command_password(did: str, mac: str, key: str) -> str:
    """Compute Xiaomi Gateway 3 `system_command` HMAC-SHA256 password from (did, mac, 16-char key)."""
    secret = hashlib.sha256(f"{did}{mac}{key}".encode()).hexdigest()
    dig = hmac.new(secret.encode(), msg=key.encode(), digestmod=hashlib.sha256).digest()
    return base64.b64encode(dig)[-16:].decode()
OPENMIIO_LAUNCH_CMD = (
    "/data/openmiio_agent miio mqtt cache central z3 --zigbee.tcp=8888 >/var/log/openmiio.log 2>&1 &"
)
Z3GATEWAY_LAUNCH_CMD = "/data/bin/Z3GatewayHost_MQTT -p /dev/ttyS2 -n 1 -b 115200 -d"
_MIIO_UDP_LOCK = threading.Lock()
_MIIO_UDP_ID = (int(time.time()) % 100_000_000) + 100


def _next_miio_udp_id() -> int:
    global _MIIO_UDP_ID
    with _MIIO_UDP_LOCK:
        _MIIO_UDP_ID = (_MIIO_UDP_ID % 2_000_000_000) + 1
        return _MIIO_UDP_ID
_PUBKEY_RE = re.compile(
    r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com)"
    r" [A-Za-z0-9+/]+={0,3}( [A-Za-z0-9._@+-]{1,64})?"
)


def validate_ip(ip: str) -> str:
    """Return ``ip`` normalised if it is an IPv4/IPv6 literal, else raise ValueError."""
    if not isinstance(ip, str):
        raise ValueError("ip must be a string")
    norm = normalize_ip(ip)
    if norm is None:
        raise ValueError(f"invalid ip: {ip!r}")
    return norm


def validate_token(token: str) -> str:
    """A miIO token is exactly 32 hex characters; anything else is refused."""
    if not isinstance(token, str) or not _TOKEN_RE.fullmatch(token):
        raise ValueError("bad token: expected 32 hex characters")
    return token


def validate_pubkey(pubkey: str) -> str:
    """Accept a single-line OpenSSH public key; refuse anything else."""
    key = (pubkey or "").strip()
    if not _PUBKEY_RE.fullmatch(key):
        raise ValueError("bad public key: expected one OpenSSH public key line")
    return key


def guard_daemon_launch(
    process_name: str,
    launch_cmd: str,
    *,
    extra_names: Sequence[str] = (),
) -> str:
    """Guard *launch_cmd* with pidof/pgrep checks to avoid duplicate daemons."""
    names = [process_name, *extra_names]
    for name in names:
        if not isinstance(name, str) or not _PROC_NAME_RE.fullmatch(name):
            raise ValueError(f"bad process name: {name!r}")
    if not isinstance(launch_cmd, str) or not launch_cmd.strip():
        raise ValueError("launch_cmd must be non-empty")
    checks = [f"pidof {shlex.quote(n)} >/dev/null 2>&1" for n in names]
    checks.extend(f"pgrep -x {shlex.quote(n)} >/dev/null 2>&1" for n in names)
    bracket = f"[{process_name[0]}]{process_name[1:]}" if len(process_name) > 1 else process_name
    checks.append(f"pgrep -f {shlex.quote(bracket)} >/dev/null 2>&1")
    return f"({' || '.join(checks)}) || ({launch_cmd.strip()})"


class HostRunner(Protocol):
    """Runs one argv list on THIS host (never through a shell)."""

    async def run_argv(self, argv: Sequence[str], *, timeout: float = 30.0) -> ShellResult: ...


def _send_miio_udp_sync(ip: str, token: str, method: str, params_raw: str, timeout: float) -> ShellResult:
    from unihome.transports.miio_lan.protocol import (
        HELLO,
        PORT,
        Codec,
        decode_json,
        encode_request,
        parse_hello_reply,
    )

    try:
        params = loads(params_raw) if params_raw.strip() else []
    except ValueError:
        params = [params_raw]
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(max(1.0, min(float(timeout), 10.0)))
    try:
        sock.connect((ip, PORT))
        sock.send(HELLO)
        hello_data = sock.recv(4096)
        hello = parse_hello_reply(hello_data)
        if hello is None:
            return ShellResult(stdout="", stderr="miio UDP 54321: invalid hello reply", exit_code=1)
        codec = Codec(token)
        req = codec.pack(hello.did, hello.stamp, encode_request(_next_miio_udp_id(), method, params))
        sock.send(req)
        resp_data = sock.recv(65535)
        _did, _stamp, plain = codec.unpack(resp_data)
        reply = decode_json(plain)
        if isinstance(reply, dict) and "error" in reply:
            return ShellResult(stdout="", stderr=str(reply["error"]), exit_code=1)
        return ShellResult(stdout=json.dumps(reply, ensure_ascii=False), stderr="", exit_code=0)
    except (TimeoutError, OSError, ValueError) as exc:
        return ShellResult(stdout="", stderr=f"miio UDP 54321 failed: {exc}", exit_code=1)
    finally:
        sock.close()


class LocalExecRunner:
    """Default :class:`HostRunner`: runs miIO commands natively via UDP 54321, else subprocess."""

    __slots__ = ()

    async def run_argv(self, argv: Sequence[str], *, timeout: float = 30.0) -> ShellResult:
        if (
            len(argv) == 9
            and argv[0] == "miiocli"
            and argv[1] == "miotdevice"
            and argv[2] == "--ip"
            and argv[4] == "--token"
            and argv[6] == "raw_command"
        ):
            return await asyncio.to_thread(
                _send_miio_udp_sync, argv[3], argv[5], argv[7], argv[8], timeout
            )
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError:
            return ShellResult(stdout="", stderr=f"{argv[0]}: not found", exit_code=127)
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError:
            await kill_process(proc, terminate_timeout=0.0)
            return ShellResult(stdout="", stderr="timed out", exit_code=124)
        except BaseException:
            await kill_process(proc, terminate_timeout=0.0)
            raise
        return ShellResult(
            stdout=out.decode("utf-8", "replace").strip(),
            stderr=err.decode("utf-8", "replace").strip(),
            exit_code=proc.returncode,
        )


@dataclass(frozen=True, slots=True)
class RootStep:
    """One step of a rooting plan.

    ``where == "device"``: ``command`` is a shell string run on the device shell.
    ``where == "host"``: ``argv`` runs on this host via exec (no shell);
    ``command`` is only its human-readable (redacted) form.
    """

    description: str
    command: str = ""          # empty = a manual/user step, not auto-runnable
    manual: bool = False       # user must do this physically / in the app
    where: Literal["host", "device"] = "device"
    argv: tuple[str, ...] = ()


@dataclass(slots=True)
class RootPlan:
    model_class: str
    method: str                # "telnet" | "ssh" | "manual"
    steps: list[RootStep] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    reaches_hub: bool = False  # router acting as central hub after root
    blockers: list[str] = field(default_factory=list)  # why a real run is refused

    @property
    def auto_runnable(self) -> bool:
        return self.method in ("telnet", "ssh") and any(
            (s.command or s.argv) and not s.manual for s in self.steps
        )


@dataclass(slots=True)
class RootResult:
    plan: RootPlan
    executed: bool
    results: list[ShellResult] = field(default_factory=list)
    message: str = ""


@dataclass(slots=True)
class MqttRecoveryResult:
    """Outcome of checking/restoring a rooted gateway's local MQTT broker."""

    status: Literal[
        "recovered",
        "already_listening",
        "service_running_port_unreachable",
        "permission_denied",
        "shell_unreachable",
        "unsupported_model",
        "start_failed",
    ]
    ok: bool
    reason: str = ""
    hint: str = ""
    method: str = ""
    reopened_shell: bool = False
    started_daemon: bool = False
    listeners: tuple[str, ...] = ()


def _is_loopback_listener_addr(addr: str) -> bool:
    host = addr.rsplit(":", 1)[0].strip().strip("[]").lower()
    if host.startswith("::ffff:"):
        host = host[7:]
    if host in ("localhost", "::1"):
        return True
    if host.startswith("127."):
        return True
    return False


def _parse_openmiio_probe(stdout: str) -> tuple[bool, bool]:
    """Parse optional ``__OPENMIIO__`` probe section into ``(has_binary, is_running)``."""
    section = ""
    has_bin = False
    running = False
    for raw_line in (stdout or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line in ("__LISTEN__", "__PROC__", "__OPENMIIO__"):
            section = line
            continue
        if section == "__OPENMIIO__":
            for tok in line.split():
                if tok == "bin":
                    has_bin = True
                elif tok.isascii() and tok.isdigit():
                    running = True
    return has_bin, running


def _classify_mqtt_probe(stdout: str, port: int = 1883) -> tuple[bool, bool, bool, tuple[str, ...]]:
    """Parse ``__LISTEN__`` / ``__PROC__`` probe output.

    Returns ``(has_public_listener, has_loopback_only_listener, mosquitto_running, listeners)``.
    """
    section = ""
    listeners: list[str] = []
    public = False
    loopback = False
    mosquitto_running = False
    suffix = f":{int(port)}"
    for raw_line in (stdout or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line in ("__LISTEN__", "__PROC__", "__OPENMIIO__"):
            section = line
            continue
        if section == "__LISTEN__":
            parts = line.split()
            addr = next((p for p in parts if p.endswith(suffix)), "")
            if not addr:
                continue
            if addr not in listeners:
                listeners.append(addr)
            if _is_loopback_listener_addr(addr):
                loopback = True
            else:
                public = True
        elif section == "__PROC__":
            if any(tok.isascii() and tok.isdigit() for tok in line.split()):
                mosquitto_running = True
    has_loopback_only = (not public) and loopback
    return public, has_loopback_only, mosquitto_running, tuple(listeners)


def _mqtt_probe_command(port: int) -> str:
    p = int(port)
    return (
        "echo __LISTEN__; "
        f"(netstat -ltn 2>/dev/null || ss -ltn 2>/dev/null) | grep ':{p}' || true; "
        "echo __PROC__; "
        "(pidof mosquitto || pgrep -x mosquitto || pgrep -f '[m]osquitto' || true); "
        "echo __OPENMIIO__; "
        "([ -x /data/openmiio_agent ] && echo bin || true); "
        "(pidof openmiio_agent || pgrep -x openmiio_agent || pgrep -f '[o]penmiio_agent' || true)"
    )


def _redact_secret_text(text: str, secret: str | None = None, *, limit: int = 200) -> str:
    out = (text or "").strip()
    if secret and secret in out:
        out = out.replace(secret, TOKEN_PLACEHOLDER)
    return _TOKEN_RE.sub(TOKEN_PLACEHOLDER, out)[:limit]


def _miio_raw(ip: str, token: str, method: str, params: str) -> tuple[tuple[str, ...], str]:
    argv = ("miiocli", "miotdevice", "--ip", ip, "--token", token, "raw_command", method, params)
    shown = ("miiocli", "miotdevice", "--ip", ip, "--token",
             token if token.startswith("<") else TOKEN_PLACEHOLDER, "raw_command", method, params)
    return argv, shlex.join(shown)


def _key_step(dest_dir: str, pubkey: str | None) -> RootStep:
    path = f"{dest_dir}/authorized_keys"
    if pubkey is None:
        return RootStep(
            f"Add your OpenSSH public key to {path} (no key supplied, manual)", manual=True,
        )
    q = shlex.quote(pubkey)
    return RootStep(
        "Upload our public key to authorized_keys",
        command=(
            f"mkdir -p {shlex.quote(dest_dir)} && "
            f"(grep -qxF {q} {shlex.quote(path)} 2>/dev/null || echo {q} >> {shlex.quote(path)})"
        ),
    )


# model token -> device class. Matched as a case-insensitive substring of
# DeviceInfo.model so firmware suffixes do not matter.
_MODEL_CLASSES: dict[str, str] = {
    "gateway.mgl03": "multimode_gw1",     # Multimode Gateway (CN/EU) v1
    "gateway.mcn001": "multimode_gw2",    # Multimode Gateway 2 CN
    "gateway.mgl001": "multimode_gw2",    # Multimode Gateway 2 EU
    "gateway.aqcn02": "aqara_hub",        # Aqara Hub E1 etc.
    "gateway.aqcn03": "aqara_hub",
    "gateway.sacn01": "aqara_hub",
    "gateway.acn004": "aqara_hub",
    "gateway.agl002": "aqara_hub",
    "gateway.acn011": "aqara_hub",
    "gateway.agl010": "aqara_hub",
    "gateway.acn008": "aqara_hub",
    "gateway.agl011": "aqara_hub",
    "sacn01": "aqara_hub",
    "acn004": "aqara_hub",
    "agl002": "aqara_hub",
    "acn011": "aqara_hub",
    "agl010": "aqara_hub",
    "acn008": "aqara_hub",
    "agl011": "aqara_hub",
    "aqara.hub": "aqara_hub",
    "lumi.gateway": "aqara_hub",          # generic lumi gateway fallback
    **{m: "aqara_hub" for m in sorted(AQARA_CAMERA_HUB_MODELS)},
    "lumi.camera.": "aqara_hub",
    "lumi.aircondition.acn05": "aqara_hub",
    "rd08": "router_rd08",                # Xiaomi router (central hub role)
    "xiaomi.router": "router_rd08",
}


# Multimode gateway plans: method, shell started over miIO, step text, key dir, check text, warning.
_MULTIMODE_PLANS: dict[str, tuple[str, str, str, str, str, str]] = {
    "multimode_gw1": (
        "telnet", "/data/bin/busybox telnetd -l /bin/sh",
        "Open the local miIO developer channel and enable telnetd (runs on this host)",
        "/data/.ssh", "Verify the internal mosquitto is listening on 1883",
        "telnet is unauthenticated once enabled; keep it on the LAN only",
    ),
    "multimode_gw2": (
        "ssh", "/etc/init.d/dropbear start",
        "Enable dropbear ssh via the local miIO developer channel (runs on this host)",
        "/mnt/config/ssh", "Confirm internal mosquitto on 1883",
        "gateway 2 reverts dropbear on OTA; re-run after firmware updates",
    ),
}


_load_split_part('_root_rootmanager_1_1', globals())
class RootManager(_RootManagerSplitMixin1):
    """Produces a :class:`RootPlan` per device class and gates execution.

    Plans are always built here, server-side, from the device record; a caller
    can never hand in command strings. ``ip`` must be an IP literal and the
    token 32 hex characters; both are shell-quoted wherever they appear.
    """
    __slots__ = ()
