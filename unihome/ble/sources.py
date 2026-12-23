# ruff: noqa: E402, F401, F811, F821, F822
"""Advertisement sources. Every source feeds a :class:`~unihome.ble.adapter.BleAdapter`.

* :class:`BleakSource`: local radio through ``bleak`` (optional dependency,
  imported lazily; ``start`` raises :class:`SourceUnavailable` without it).
* :func:`parse_xiaomihub_state` / :func:`parse_xiaomihub_datagram`: decode what
  xiaomihub publishes (MQTT state documents and the scanner's UDP JSON).
* ESPHome Bluetooth proxy messages are decoded by :mod:`unihome.ble.ad` and
  fed through ``BleAdapter.ingest_esphome_message``; the API connection itself
  belongs to whoever owns the ESPHome socket.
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
import contextlib
import hashlib
import inspect
import logging
import re
import struct
import sys
import time
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

from unihome.net.engine import finish_cleanup
from unihome.net.jsonwire import loads, loads_object

from .ad import (
    AD_COMPLETE_NAME,
    AD_MANUFACTURER_DATA,
    AD_MESH_BEACON,
    AD_MESH_MESSAGE,
    AD_SERVICE_DATA_16,
    AD_SHORT_NAME,
    ATC_PVVX_UUID16,
    MFR_SWITCHBOT,
    QINGPING_UUID16,
    SWITCHBOT_UUID16,
    Advertisement,
    mac_from_int,
    uuid_to_u16,
)
from .bthome import BTHOME_UUID128_TO_16
from .mibeacon import FE95_UUID128, is_fe95_provisioned_raw, mac_str_from_be, mac_str_from_le, normalize_mac, try_normalize_mac

if TYPE_CHECKING:
    from .adapter import BleAdapter
_load_split_part('_sources_part_1', globals())
_load_split_part('_sources_part_2', globals())


def _extract_relevant_ad(
    raw: bytes | bytearray | memoryview,
    sdata: dict[int, bytes],
    mesh_msgs: list[bytes],
    mesh_bcns: list[bytes],
    name: str,
    mdata: dict[int, bytes] | None = None,
) -> str:
    """Single-pass LTV scan extracting relevant service data, mesh PDUs, and name."""
    n = len(raw)
    pos = 3 if n >= 3 and raw[0] == 2 and raw[1] == 0x01 else 0
    collect_msgs = not mesh_msgs
    collect_bcns = not mesh_bcns
    while pos < n:
        ln = raw[pos]
        pos += 1
        end = pos + ln
        if ln == 0 or end > n:
            break
        t = raw[pos]
        vpos = pos + 1
        vlen = ln - 1
        pos = end
        if t == 0x01:
            continue
        if t == AD_SERVICE_DATA_16:
            if vlen >= 2:
                u16 = raw[vpos] | (raw[vpos + 1] << 8)
                if u16 in _RELEVANT_UUID16 and u16 not in sdata:
                    sdata[u16] = bytes(raw[vpos + 2:end])
        elif t == AD_MANUFACTURER_DATA:
            if mdata is not None and vlen >= 2:
                cid = raw[vpos] | (raw[vpos + 1] << 8)
                if cid == MFR_SWITCHBOT and cid not in mdata:
                    mdata[cid] = bytes(raw[vpos + 2:end])
        elif t == AD_MESH_MESSAGE:
            if collect_msgs and vlen >= 14:
                mesh_msgs.append(bytes(raw[vpos:end]))
        elif t == AD_MESH_BEACON:
            if collect_bcns and vlen >= 2:
                mesh_bcns.append(bytes(raw[vpos:end]))
        elif t in (AD_COMPLETE_NAME, AD_SHORT_NAME) and not name and vlen > 0:
            name = bytes(raw[vpos:end]).decode("utf-8", "replace").strip("\x00 ")
    return name


def _extract_ha_address_type(service_info: Any) -> int:
    raw = getattr(service_info, "address_type", None)
    if raw is None:
        dev = getattr(service_info, "device", None)
        details = getattr(dev, "details", None)
        if isinstance(details, dict):
            raw = details.get("address_type")
    if isinstance(raw, bool):
        return 0
    if isinstance(raw, int):
        return raw if raw in (0, 1) else 0
    if isinstance(raw, str):
        s = raw.strip().lower()
        if s in ("random", "1"):
            return 1
        if s in ("public", "0"):
            return 0
    return 0


def _ha_info_has_mesh_proxy(service_info: Any) -> bool:
    svc = getattr(service_info, "service_data", None) or {}
    for k in svc:
        if _service_uuid16(k) in (0x1828, 0x1827):
            return True
    suuids = getattr(service_info, "service_uuids", None) or ()
    for u in suuids:
        if _service_uuid16(u) in (0x1828, 0x1827):
            return True
    return False


def _ha_bluetooth_available(hass: Any) -> bool:
    comps = getattr(getattr(hass, "config", None), "components", None)
    if comps:
        return "bluetooth" in comps or "homeassistant.components.bluetooth" in sys.modules
    return True


class HaBluetoothSource:
    """Subscribe passive BLE advertisements from Home Assistant's Bluetooth stack."""

    __slots__ = ("_addr_unsubs", "_last_err_ts", "_nodes_unsub", "_recent_fps", "_unsub", "adapter", "hass")

    def __init__(self, adapter: BleAdapter, hass: Any) -> None:
        self.adapter = adapter
        self.hass = hass
        self._unsub: Callable[[], None] | None = None
        self._nodes_unsub: Callable[[], None] | None = None
        self._addr_unsubs: dict[str, Callable[[], None]] = {}
        self._recent_fps: dict[tuple[str, str], tuple[Any, float]] = {}
        self._last_err_ts = -60.0

    def _sync_mesh_addresses(self, macs: Iterable[str] | None = None) -> None:
        """Subscribe per-MAC HA advertisement callbacks so raw ``0x2A`` Mesh frames bypass UUID filters."""
        if self.hass is None or self._unsub is None or not _ha_bluetooth_available(self.hass):
            return
        try:
            from homeassistant.components import bluetooth  # type: ignore[import-not-found]
        except Exception:
            return
        reg_adv = getattr(bluetooth, "async_register_advertisement_callback", None)
        if not callable(reg_adv):
            return
        if macs is None:
            mesh_macs_fn = getattr(self.adapter, "mesh_macs", None)
            raw_macs = mesh_macs_fn() if callable(mesh_macs_fn) else ()
        else:
            raw_macs = macs
        target: set[str] = set()
        for raw in raw_macs:
            nmac = try_normalize_mac(raw) if raw else ""
            if nmac:
                target.add(nmac.upper())
        for old_mac in [m for m in self._addr_unsubs if m not in target]:
            unsub = self._addr_unsubs.pop(old_mac, None)
            if callable(unsub):
                with contextlib.suppress(Exception):
                    unsub()
        for mac in sorted(target):
            if mac in self._addr_unsubs:
                continue
            try:
                self._addr_unsubs[mac] = reg_adv(self.hass, self._on_service_info, mac)
            except Exception as err:
                _LOG.debug("HA bluetooth address register %s skipped: %s", mac, err)

    @property
    def active(self) -> bool:
        return self._unsub is not None

    def _is_tracked_mac(self, norm_mac: str) -> bool:
        if not norm_mac:
            return False
        devs = getattr(self.adapter, "_devs", None)
        if isinstance(devs, dict) and norm_mac in devs:
            return True
        keys = getattr(self.adapter, "keys", None)
        lookup = getattr(keys, "lookup", None) if keys is not None else None
        if callable(lookup):
            try:
                return lookup(norm_mac) is not None
            except Exception:
                return False
        return False

    def _on_service_info(
        self,
        service_info: Any,
        _change: Any = None,
        *,
        bypass_dedup: bool = False,
    ) -> None:
        try:
            svc = getattr(service_info, "service_data", None) or {}
            sdata: dict[int, bytes] = {}
            for k, v in svc.items():
                u16 = _service_uuid16(k)
                if u16 is not None:
                    sdata[u16] = bytes(v)
            mfr = getattr(service_info, "manufacturer_data", None) or {}
            mdata: dict[int, bytes] = {MFR_SWITCHBOT: bytes(mfr[MFR_SWITCHBOT])} if MFR_SWITCHBOT in mfr else {}
            raw_msgs = getattr(service_info, "mesh_messages", None)
            raw_bcns = getattr(service_info, "mesh_beacons", None)
            mesh_msgs: list[bytes] = list(raw_msgs) if raw_msgs else []
            mesh_bcns: list[bytes] = list(raw_bcns) if raw_bcns else []
            name = str(getattr(service_info, "name", "") or "")
            raw = getattr(service_info, "raw", None)
            if raw is None:
                raw = getattr(getattr(service_info, "advertisement", None), "raw", None)
            if isinstance(raw, (bytes, bytearray, memoryview)) and raw:
                name = _extract_relevant_ad(raw, sdata, mesh_msgs, mesh_bcns, name, mdata)

            mac = str(getattr(service_info, "address", "") or "")
            norm_mac = try_normalize_mac(mac) if mac else ""

            if not sdata and not mdata and not mesh_msgs and not mesh_bcns:
                has_relevant_uuid = False
                svc_uuids = getattr(service_info, "service_uuids", None)
                if svc_uuids:
                    for u in svc_uuids:
                        if _service_uuid16(u) is not None:
                            has_relevant_uuid = True
                            break
                if not has_relevant_uuid and not self._is_tracked_mac(norm_mac):
                    return

            rssi = getattr(service_info, "rssi", -75)
            rssi_val = rssi if isinstance(rssi, int) and not isinstance(rssi, bool) else -75
            source_node = str(getattr(service_info, "source", "") or "")
            rx_mono = time.monotonic()

            if not sdata:
                s_fp: Any = ()
            elif len(sdata) == 1:
                s_fp = next(iter(sdata.items()))
            else:
                s_fp = frozenset(sdata.items())
            m_fp: Any = mdata.get(MFR_SWITCHBOT, b"") if mdata else b""
            if not mesh_msgs and not mesh_bcns and not m_fp:
                fp: Any = s_fp if isinstance(s_fp, tuple) and len(s_fp) == 2 else (s_fp, (), ())
            else:
                fp = (s_fp, tuple(mesh_msgs) if mesh_msgs else (), tuple(mesh_bcns) if mesh_bcns else (), m_fp)

            fp_key = (norm_mac, source_node)
            prev_hit = self._recent_fps.get(fp_key)
            if (
                not bypass_dedup
                and prev_hit is not None
                and prev_hit[0] == fp
                and (rx_mono - prev_hit[1]) < 0.1
            ):
                return
            if fp_key in self._recent_fps:
                del self._recent_fps[fp_key]
            elif len(self._recent_fps) >= 512:
                self._recent_fps.pop(next(iter(self._recent_fps)))
            self._recent_fps[fp_key] = (fp, rx_mono)

            addr_type = _extract_ha_address_type(service_info)
            adv = Advertisement(
                mac=norm_mac,
                rssi=rssi_val,
                address_type=addr_type,
                name=name,
                service_data=sdata,
                manufacturer_data=mdata,
                mesh_messages=mesh_msgs,
                mesh_beacons=mesh_bcns,
                source_node=source_node,
                rx_mono=rx_mono,
            )
            self.adapter.ingest_advertisement(adv, source_node=source_node)
        except Exception:  # a bluetooth callback must never raise into HA
            now = time.monotonic()
            if (now - self._last_err_ts) >= 60.0:
                self._last_err_ts = now
                _LOG.exception("HA bluetooth callback failed")

    def start(self) -> bool:
        """Register passive callback for MiBeacon + BTHome + Mesh frames; returns True if active."""
        if self._unsub is not None or self.hass is None:
            return self._unsub is not None
        if not _ha_bluetooth_available(self.hass):
            return False
        try:
            from homeassistant.components import bluetooth  # type: ignore[import-not-found]
        except Exception:
            return False
        unsubs: list[Callable[[], None]] = []

        matchers = [
            {"service_data_uuid": FE95_UUID128, "connectable": False},
            *({"service_data_uuid": u, "connectable": False} for u in BTHOME_UUID128_TO_16),
            {"service_data_uuid": QINGPING_UUID128, "connectable": False},
            {"service_data_uuid": ATC_PVVX_UUID128, "connectable": False},
            {"service_data_uuid": SWITCHBOT_UUID128, "connectable": False},
            {"manufacturer_id": MFR_SWITCHBOT, "connectable": False},
            {"service_data_uuid": MESH_PROXY_UUID128, "connectable": False},
            {"service_data_uuid": MESH_PROV_UUID128, "connectable": False},
            {"service_uuid": MESH_PROXY_UUID128, "connectable": False},
            {"service_uuid": MESH_PROV_UUID128, "connectable": False},
        ]
        for matcher in matchers:
            try:
                unsubs.append(
                    bluetooth.async_register_callback(
                        self.hass,
                        self._on_service_info,
                        matcher,
                        bluetooth.BluetoothScanningMode.PASSIVE,
                    )
                )
            except Exception as err:
                _LOG.debug("HA bluetooth register %s skipped: %s", matcher, err)
        if not unsubs:
            return False

        def _stop_all() -> None:
            for u in unsubs:
                with contextlib.suppress(Exception):
                    u()

        self._unsub = _stop_all
        add_nodes_l = getattr(self.adapter, "add_mesh_nodes_listener", None)
        if callable(add_nodes_l):
            self._nodes_unsub = add_nodes_l(self._sync_mesh_addresses)
        self._sync_mesh_addresses()

        self.replay_mesh_proxies()
        discovered_fn = getattr(bluetooth, "async_discovered_service_info", None)
        if callable(discovered_fn):
            try:
                for info in discovered_fn(self.hass, connectable=False) or ():
                    if _ha_info_has_mesh_proxy(info):
                        continue
                    svc = getattr(info, "service_data", None) or {}
                    mfr = getattr(info, "manufacturer_data", None) or {}
                    if MFR_SWITCHBOT in mfr or any(_service_uuid16(k) is not None for k in svc):
                        self._on_service_info(info, None)
            except Exception as err:
                _LOG.debug("HA bluetooth initial replay skipped: %s", err)
        return True

    def replay_mesh_proxies(self) -> int:
        """Re-ingest currently cached 0x1828/0x1827 advertisements from HA Bluetooth."""
        if self.hass is None or not _ha_bluetooth_available(self.hass):
            return 0
        try:
            from homeassistant.components import bluetooth
        except Exception:
            return 0
        discovered_fn = getattr(bluetooth, "async_discovered_service_info", None)
        if not callable(discovered_fn):
            return 0
        replayed = 0
        try:
            for info in discovered_fn(self.hass, connectable=False) or ():
                if _ha_info_has_mesh_proxy(info):
                    self._on_service_info(info, None, bypass_dedup=True)
                    replayed += 1
        except Exception as err:
            _LOG.debug("HA bluetooth mesh proxy replay skipped: %s", err)
        return replayed

    def stop(self) -> None:
        nodes_unsub, self._nodes_unsub = self._nodes_unsub, None
        if callable(nodes_unsub):
            with contextlib.suppress(Exception):
                nodes_unsub()
        for mac in list(self._addr_unsubs):
            u = self._addr_unsubs.pop(mac, None)
            if callable(u):
                with contextlib.suppress(Exception):
                    u()
        unsub, self._unsub = self._unsub, None
        if unsub is not None:
            unsub()


def hub_node_id(did: str) -> str:
    """xiaomihub's anonymised node id for a device id (``xh_`` + 10 hex of sha1)."""
    return "xh_" + hashlib.sha1(did.strip().encode()).hexdigest()[:10]


def parse_xiaomihub_state(
    topic: str, payload: bytes | str, topic_prefix: str = "xiaomihub",
) -> tuple[str, int | None, list[tuple[int, bytes]]] | None:
    """Parse ``<prefix>/<node_id>/state``. Returns ``(node_id, rssi, [(eid, data)])`` or None."""
    parts = topic.split("/")
    if len(parts) != 3 or parts[0] != topic_prefix or parts[2] != "state" or not parts[1].startswith("xh_"):
        return None
    doc = loads_object(payload, lossy=False)
    if doc is None:
        return None
    objs: list[tuple[int, bytes]] = []
    for k, v in doc.items():
        m = _EID_KEY.match(k)
        if m and isinstance(v, str):
            try:
                objs.append((int(m.group(1), 16), bytes.fromhex(v)))
            except ValueError:
                continue
    rssi = doc.get("rssi")
    return parts[1], rssi if isinstance(rssi, int) and not isinstance(rssi, bool) else None, objs


def parse_xiaomihub_datagram(data: bytes | bytearray | memoryview | str) -> Advertisement | None:
    """Parse XiaomiHub binary ``0x95 0x01`` or legacy JSON ``{"m": mac, "p": product_id, "r": rssi, "d": fe95_hex}``."""
    if isinstance(data, (bytes, bytearray, memoryview)):
        mv = data if isinstance(data, memoryview) else memoryview(data)
        if len(mv) >= 2 and mv[0] == 0x95 and mv[1] == 0x01:
            if len(mv) < 16 or len(mv) > 11 + 256:
                return None
            _magic, _ver, rssi_b, _pdid = _XHUB_BIN_HDR.unpack_from(mv, 0)
            mac_b = bytes(mv[5:11])
            raw_fe95 = bytes(mv[11:])
            if any(mac_b):
                mac = mac_str_from_be(mac_b)
            elif len(raw_fe95) >= 11 and (raw_fe95[0] & 0x10):
                mac = mac_str_from_le(raw_fe95[5:11])
            else:
                return None
            return Advertisement(mac=mac, rssi=int(rssi_b), service_data={0xFE95: raw_fe95})
        text_src = bytes(mv)
    else:
        text_src = data
    try:
        doc = loads(text_src if isinstance(text_src, str) else text_src.decode("utf-8"))
        if not isinstance(doc, dict):
            return None
        mac = normalize_mac(str(doc["m"]))
        raw = bytes.fromhex(str(doc["d"]))
        rssi = int(doc.get("r", -75))
    except (ValueError, KeyError, TypeError, OverflowError):   # OverflowError: "r": Infinity
        return None
    return Advertisement(mac=mac, rssi=rssi, service_data={0xFE95: raw})
