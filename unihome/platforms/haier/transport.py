# ruff: noqa: E402, F401, F811, F821, F822
"""Haier local LAN (uHome TCP 56800) client, probe helper, and UniHome transport."""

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
from collections.abc import Callable, Iterable, Mapping
import contextlib
from dataclasses import dataclass, field, replace
import hashlib
import inspect
import json
import logging
import time
from typing import Any

from unihome.core.bus import AVAILABILITY, DEVICES, PROP, AvailEvent, DevicesEvent, EventBus
from unihome.core.types import ActionCall, DeviceInfo, PropKey, PropValue, TransportKind
from unihome.core.values import safe_bool
from unihome.net.engine import clamp_rtt_spike, configure_tcp_socket, spawn_bg_task
from unihome.platforms._lan_common import norm_mac_compact
from unihome.transports.base import NotSupported, Transport, TransportError

from .cloud import HaierCloudWsSession, HaierCredentials
from .profiles import (
    HaierAttrSpec,
    HaierProfile,
    cloud_attr_index,
    decode_cloud_value,
    encode_cloud_value,
    is_lhpa200_digital_model,
    profile_for,
    profile_from_digital_model,
    profile_key_index,
    profile_spec_doc,
    register_profile,
)
from .protocol import (
    MSG_HELLO,
    MSG_HELLO_ACK,
    MSG_SET_REQ,
    MSG_SET_RSP,
    MSG_STATUS_REQ,
    MSG_STATUS_RSP,
    UHOME_PORT,
    HaierProtocolError,
    build_command_payload,
    build_hello_payload,
    build_status_payload,
    decode_json_payload,
    derive_aes_key,
    pack_frame,
    unpack_frame,
)
from .uss import (
    HaierUssSession,
    LocalKeyRotatedError,
    async_udiscovery_query,
    uss_read_status,
    uss_set_property,
)

_LOG = logging.getLogger(__name__)
MAX_RECV_BUF = 65536
_LOCK_DEBOUNCE_S = 5.0
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
_USS_WRITABLE_ATTRS = frozenset({"power", "target_temp", "mode", "dual_heater"})
_USS_NATIVE_ATTRS = frozenset(
    {
        "power",
        "mode",
        "target_temp",
        "current_temp",
        "ambient_temp",
        "heating",
        "work_status",
        "defrost",
        "power_w",
        "energy_kwh",
        "dual_heater",
        "odd_hot_water",
    }
)


_MIRROR_CLOUD_KEYS: dict[str, str] = {
    "windSpeedL": "windSpeedR",
    "windDirectionVerticalL": "windDirectionVerticalR",
    "windDirectionHorizontalL": "windDirectionHorizontalR",
}
_MIRROR_ATTR_KEYS: dict[str, str] = {
    "wind_speed_l": "wind_speed_r",
    "wind_direction_vertical_l": "wind_direction_vertical_r",
    "wind_direction_horizontal_l": "wind_direction_horizontal_r",
}
_VOLATILE_DM_KEYS = frozenset({"value", "timestamp", "ts", "updateTime", "update_time", "timeStamp"})
_DUAL_HEAT_VALUES = frozenset({"dual_heat", "fast_heat", "performance", "1", "true"})
_UHOME_FATAL_TOKENS = ("plaintext", "CRC16", "invalid frame", "encrypted frame", "unsupported frame", "unexpected haier")

_clean_haier_id = norm_mac_compact


def _clamp_spec_value(spec: HaierAttrSpec, value: Any) -> Any:
    if not isinstance(value, bool) and isinstance(value, (int, float)):
        fval = float(value)
        if spec.min_value is not None:
            fval = max(spec.min_value, fval)
        if spec.max_value is not None:
            fval = min(spec.max_value, fval)
        return fval
    return value


def _norm_mode_value(is_lhpa200: bool, attr_name: str, value: Any) -> Any:
    if is_lhpa200 and attr_name == "mode":
        return "dual_heat" if _is_dual_heat_value("mode", value) else "heat_pump"
    return value


def _is_dual_heat_value(attr_name: str, value: Any) -> bool:
    if attr_name == "dual_heater":
        if isinstance(value, str):
            b = safe_bool(value)
            return bool(b) if b is not None else False
        return bool(value)
    if attr_name == "mode":
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return int(value) == 1
        return str(value or "").strip().lower() in _DUAL_HEAT_VALUES
    return False


@dataclass(slots=True)
class HaierLanConfig:
    """Connection config for one Haier LAN appliance."""

    host: str
    port: int = UHOME_PORT
    mac: str = ""
    key: str = ""
    model: str = "LHPA200-1.0HU1"
    name: str = ""
    timeout: float = 3.0
    protocol: str = "auto"
    localkey_version: int | None = None
    dual_heater_lock: bool = False


@dataclass(slots=True)
class _HaierDev:
    info: DeviceInfo
    cfg: HaierLanConfig
    attrs: dict[str, Any] = field(default_factory=dict)
    online: bool | None = None
    resolved_proto: str = ""
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    session: HaierUssSession | None = None
    json_client: HaierLanClient | None = None
    pending: dict[str, tuple[Any, float]] = field(default_factory=dict)
    timer: asyncio.TimerHandle | None = None


def _client_for_dev(dev: _HaierDev) -> HaierLanClient:
    return HaierLanClient(
        HaierLanConfig(
            host=dev.cfg.host,
            port=dev.cfg.port,
            mac=dev.cfg.mac,
            key=dev.cfg.key,
            model=dev.cfg.model,
            name=dev.cfg.name,
            timeout=dev.cfg.timeout,
            protocol=dev.resolved_proto or dev.cfg.protocol,
        )
    )


def _should_use_persistent_uss(cfg: HaierLanConfig, *, has_refresher: bool = False) -> bool:
    mode = (cfg.protocol or "auto").strip().lower()
    if mode == "uss":
        return True
    if mode != "auto" or (not (cfg.key or "").strip() and not has_refresher):
        return False
    return not (cfg.host.strip().lower() in _LOOPBACK_HOSTS and int(cfg.port) != UHOME_PORT)


def _prime_spec(loader: Any, prof: HaierProfile, *, overwrite: bool = False) -> Any:
    """Prime *loader* with the synthesized MIoT spec document for *prof* (no I/O)."""
    if loader is None:
        return None
    cached = getattr(loader, "cached", None)
    if not overwrite and callable(cached):
        existing = cached(prof.urn)
        if existing is not None:
            return existing
    doc = profile_spec_doc(prof)
    add = getattr(loader, "add", None)
    if overwrite and callable(add):
        return add(doc, model=prof.model)
    prime = getattr(loader, "prime", None)
    if callable(prime):
        prime(prof.urn, doc, model=prof.model)
        return cached(prof.urn) if callable(cached) else None
    if callable(add):
        return add(doc, model=prof.model)
    return None


class HaierLanClient:
    """Async TCP client speaking Haier uSS v2 or uHome JSON LAN packets on port 56800."""

    def __init__(self, cfg: HaierLanConfig) -> None:
        self.cfg = cfg
        self._aes_key = derive_aes_key(cfg.key)
        self._seq = 0
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._recv_buf = bytearray()
        self._proto = ""
        self._resolved_mac = _clean_haier_id(cfg.mac)
        self._uss_attrs: dict[str, Any] = {}
        self._uss_fetched = False
        self._localkey_version = 0

    def _next_seq(self) -> int:
        self._seq = (self._seq + 1) & 0xFFFF
        return self._seq or 1

    def _protocol_order(self) -> tuple[str, ...]:
        mode = (self.cfg.protocol or "auto").strip().lower()
        if mode in ("uss", "uhome_json"):
            return (mode,)
        if not (self.cfg.key or "").strip():
            return ("uhome_json",)
        if self.cfg.host.strip().lower() in _LOOPBACK_HOSTS and self.cfg.port != UHOME_PORT:
            return ("uhome_json", "uss")
        return ("uss", "uhome_json")

    async def _connect_uhome_json(self) -> dict[str, Any]:
        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(self.cfg.host, self.cfg.port),
            timeout=self.cfg.timeout,
        )
        configure_tcp_socket(self._writer)
        try:
            hello = await self._exchange(
                MSG_HELLO, build_hello_payload(self.cfg.mac), expect=MSG_HELLO_ACK
            )
            self._proto = "uhome_json"
            return hello
        except BaseException:
            await self.close()
            raise

    async def _connect_uss(self) -> dict[str, Any]:
        mac = self._resolved_mac
        if not mac:
            uinfo = await async_udiscovery_query(
                self.cfg.host, timeout=min(float(self.cfg.timeout), 2.0)
            )
            if uinfo is not None and uinfo.device_id:
                mac = _clean_haier_id(uinfo.device_id)
                self._resolved_mac = mac
        attrs, kv = await uss_read_status(
            self.cfg.host,
            mac,
            self.cfg.key,
            port=self.cfg.port,
            timeout=self.cfg.timeout,
            model=self.cfg.model,
        )
        self._proto = "uss"
        self._uss_attrs = dict(attrs)
        self._uss_fetched = True
        self._localkey_version = kv
        return {
            "model": self.cfg.model,
            "mac": mac or self.cfg.mac,
            "protocol": "uss",
            "localkey_version": kv,
        }

    async def connect(self) -> dict[str, Any]:
        """Connect using configured or auto-detected Haier LAN protocol."""
        await self.close()
        order = self._protocol_order()
        last_err: Exception | None = None
        for idx, proto in enumerate(order):
            try:
                if proto == "uss":
                    return await self._connect_uss()
                return await self._connect_uhome_json()
            except LocalKeyRotatedError:
                raise
            except HaierProtocolError as err:
                if "localKey" in str(err) or "rejected handshake" in str(err):
                    raise
                last_err = err
            except TransportError as err:
                msg = str(err)
                if (
                    proto == "uhome_json"
                    and len(order) > 1
                    and idx == 0
                    and any(tok in msg for tok in _UHOME_FATAL_TOKENS)
                ):
                    raise
                last_err = err
            except TimeoutError as err:
                if proto == "uhome_json" and len(order) > 1 and idx == 0:
                    raise
                last_err = err
            except Exception as err:
                last_err = err
        assert last_err is not None
        raise last_err

    async def close(self) -> None:
        writer, self._writer = self._writer, None
        self._reader = None
        self._recv_buf.clear()
        self._uss_fetched = False
        if writer is not None:
            writer.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(writer.wait_closed(), timeout=1.0)

    async def get_status(self) -> dict[str, Any]:
        """Request current appliance attribute map."""
        if self._proto == "uss":
            if self._uss_fetched:
                self._uss_fetched = False
                return dict(self._uss_attrs)
            attrs, kv = await uss_read_status(
                self.cfg.host,
                self._resolved_mac or self.cfg.mac,
                self.cfg.key,
                port=self.cfg.port,
                timeout=self.cfg.timeout,
                model=self.cfg.model,
            )
            self._uss_attrs = dict(attrs)
            self._localkey_version = kv
            return dict(attrs)
        rsp = await self._exchange(MSG_STATUS_REQ, build_status_payload(self.cfg.mac), expect=MSG_STATUS_RSP)
        attrs = rsp.get("attrs")
        return dict(attrs) if isinstance(attrs, dict) else dict(rsp)

    async def set_property(self, attr: str, value: Any, *, profile: Any = None) -> dict[str, Any]:
        """Write a writable attribute and return updated appliance state."""
        prof = profile if profile is not None else profile_for(self.cfg.model)
        hit = profile_key_index(prof).get(attr)
        spec = hit[1] if hit is not None else None
        if spec is None or not spec.writable:
            raise NotSupported(f"haier attribute not writable: {attr}")
        value = _clamp_spec_value(spec, value)
        if self._proto == "uss":
            attrs, kv = await uss_set_property(
                self.cfg.host,
                self._resolved_mac or self.cfg.mac,
                self.cfg.key,
                attr,
                value,
                port=self.cfg.port,
                timeout=self.cfg.timeout,
                model=self.cfg.model,
            )
            self._uss_attrs.update(attrs)
            self._localkey_version = kv
            return {"ok": True, "attrs": dict(self._uss_attrs)}
        return await self._exchange(
            MSG_SET_REQ,
            build_command_payload({attr: value}, self.cfg.mac),
            expect=MSG_SET_RSP,
        )

    async def _exchange(self, msg_type: int, payload: dict[str, Any], *, expect: int) -> dict[str, Any]:
        if self._writer is None or self._reader is None:
            raise TransportError("haier LAN socket not connected")
        seq = self._next_seq()
        frame_bytes = pack_frame(seq, msg_type, payload, aes_key=self._aes_key)
        self._writer.write(frame_bytes)
        await asyncio.wait_for(self._writer.drain(), timeout=self.cfg.timeout)

        deadline = time.monotonic() + max(0.05, float(self.cfg.timeout))
        while True:
            if self._recv_buf:
                pos = 0
                clear_buf = False
                mv = memoryview(self._recv_buf)
                try:
                    while pos < len(mv):
                        sub = mv[pos:]
                        try:
                            frame, consumed = unpack_frame(sub, aes_key=self._aes_key)
                        except HaierProtocolError as err:
                            if "incomplete" in str(err) or "truncated" in str(err):
                                break
                            clear_buf = True
                            raise TransportError(str(err)) from err
                        finally:
                            sub.release()
                        pos += consumed
                        if frame.msg_type != expect:
                            clear_buf = True
                            raise TransportError(f"unexpected haier reply type 0x{frame.msg_type:02x}")
                        if frame.seq not in (0, seq):
                            continue
                        try:
                            return decode_json_payload(frame)
                        except HaierProtocolError as err:
                            clear_buf = True
                            raise TransportError(str(err)) from err
                finally:
                    mv.release()
                    if clear_buf:
                        self._recv_buf.clear()
                    elif pos:
                        del self._recv_buf[:pos]
                        if not self._recv_buf and self._recv_buf.__sizeof__() > 16384:
                            self._recv_buf = bytearray()
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError("haier response timed out")
            chunk = await asyncio.wait_for(self._reader.read(4096), timeout=rem)
            if not chunk:
                raise TransportError("haier peer closed TCP connection")
            self._recv_buf.extend(chunk)
            if len(self._recv_buf) > MAX_RECV_BUF:
                self._recv_buf.clear()
                raise TransportError("haier receive buffer exceeded limit")


async def probe_haier_lan(
    host: str,
    *,
    port: int = UHOME_PORT,
    mac: str = "",
    key: str = "",
    model: str = "LHPA200-1.0HU1",
    timeout: float = 3.0,
    protocol: str = "auto",
) -> dict[str, Any]:
    """Read-only probe of a Haier uHome/uSS LAN endpoint."""
    cfg = HaierLanConfig(
        host=host.strip(),
        port=int(port),
        mac=mac.strip(),
        key=key,
        model=model,
        timeout=timeout,
        protocol=protocol,
    )
    client = HaierLanClient(cfg)
    try:
        hello = await client.connect()
        status = await client.get_status()
        resolved_model = str(hello.get("model") or model)
        out: dict[str, Any] = {
            "reachable": True,
            "host": cfg.host,
            "port": cfg.port,
            "mac": str(hello.get("mac") or cfg.mac),
            "model": resolved_model,
            "protocol": str(hello.get("protocol") or client._proto or "uhome_json"),
            "attrs": status,
            "error": "",
        }
        if "localkey_version" in hello:
            out["localkey_version"] = hello["localkey_version"]
        return out
    except Exception as err:
        return {
            "reachable": False,
            "host": cfg.host,
            "port": cfg.port,
            "mac": cfg.mac,
            "model": cfg.model,
            "protocol": "",
            "attrs": {},
            "error": str(err) or type(err).__name__,
        }
    finally:
        await client.close()


_load_split_part('_transport_haierlantransport_1_1', globals())
_load_split_part('_transport_haierlantransport_2_2', globals())
class HaierLanTransport(_HaierLanTransportSplitMixin1, _HaierLanTransportSplitMixin2, Transport):
    """UniHome local LAN transport for Haier appliances on TCP 56800."""
    kind = TransportKind.MIIO_LAN
    read_batch = 64
    def __init__(
        self,
        bus: EventBus,
        configs: Iterable[HaierLanConfig] = (),
        *,
        spec_loader: Any = None,
        confirm_window: float = 8.0,
        keepalive_s: float = 9.0,
        key_refresher: Callable[[str], Any] | None = None,
        cloud_bridge: Callable[[], Any] | None = None,
        persist: Callable[[str, Any], Any] | None = None,
        on_creds_updated: Callable[[HaierCredentials], Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(bus)
        self._spec_loader = spec_loader
        self._confirm_window = float(confirm_window)
        self._keepalive_s = float(keepalive_s)
        self._key_refresher = key_refresher
        self._cloud_bridge = cloud_bridge
        self._persist = persist
        self._on_creds_updated = on_creds_updated
        self._cloud_ws: HaierCloudWsSession | None = None
        self._cloud_online: dict[str, bool] = {}
        self._lock_enforce_at: dict[str, float] = {}
        self._enforce_tasks: set[asyncio.Task[Any]] = set()
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._profiles: dict[str, HaierProfile] = {}
        self._last_dm_sig: dict[str, bytes] = {}
        self._clock = clock
        self._devs: dict[str, _HaierDev] = {}
        self._by_cloud_id: dict[str, _HaierDev] = {}
        self._last_op_rtt_ms: dict[str, float] = {}
        self._rtt_spike_pending: bool = False
        first_cfg: HaierLanConfig | None = None
        for cfg in configs:
            if first_cfg is None:
                first_cfg = cfg
            did = f"haier:{cfg.mac or cfg.host}"
            prof = profile_for(cfg.model)
            self._profiles[did] = prof
            info = DeviceInfo(
                did=did,
                model=cfg.model,
                name=cfg.name or prof.title,
                urn=prof.urn,
                ip=cfg.host,
                mac=cfg.mac,
                protocol="haier_lan",
                extra={"manufacturer": "Haier"},
            )
            dev = _HaierDev(info=info, cfg=cfg)
            if "dual_heater_lock" in profile_key_index(prof):
                dev.attrs["dual_heater_lock"] = bool(cfg.dual_heater_lock)
            self._devs[did] = dev
            for cid in (
                norm_mac_compact(cfg.mac or ""),
                norm_mac_compact(did.removeprefix("haier:")),
            ):
                if cid:
                    self._by_cloud_id.setdefault(cid, dev)
        if first_cfg is not None:
            self.health.instance_id = f"haier:{first_cfg.host}:{first_cfg.port}"
        self._started = False
