"""SmartCore HAP Bridge Manager: zero-re-pairing HA/Homebridge takeover, SVG QR & rollback."""
from __future__ import annotations

import asyncio
from collections.abc import Mapping
from contextlib import suppress
import json
import logging
from pathlib import Path
import secrets
import shutil
import socket
import string
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .._util import run_blocking
from ..native import get_native_core
from ._common import atomic_write_json, read_json_file
from .hap_storage import parse_ha_homekit_storage, parse_homebridge_persist, resolve_storage_dir

_LOG = logging.getLogger(__name__)
_STORE_VERSION = 1
_STORE_KEY = "unihome.smartcore_hap"
_HAP_FORBIDDEN_PINS = frozenset({
    "000-00-000",
    "111-11-111",
    "222-22-222",
    "333-33-333",
    "444-44-444",
    "555-55-555",
    "666-66-666",
    "777-77-777",
    "888-88-888",
    "999-99-999",
    "123-45-678",
    "876-54-321",
})


def _random_pincode() -> str:
    while True:
        raw = f"{secrets.randbelow(100_000_000):08d}"
        pin = f"{raw[:3]}-{raw[3:5]}-{raw[5:]}"
        if pin not in _HAP_FORBIDDEN_PINS:
            return pin


def _random_setup_id() -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(4))


class SmartCoreHapManager:
    """Native Rust HAP R2 bridge & seamless HA HomeKit / Homebridge takeover manager."""

    __slots__ = (
        "_bridge_meta",
        "_config",
        "_mdns_handle",
        "_running",
        "_server",
        "_store",
        "hass",
        "omni",
    )

    def __init__(self, hass: HomeAssistant, omni: Any) -> None:
        self.hass = hass
        self.omni = omni
        self._store: Store[dict[str, Any]] = Store(hass, _STORE_VERSION, _STORE_KEY, private=True)
        self._config: dict[str, Any] = {}
        self._server: Any = None
        self._mdns_handle: Any = None
        self._running = False
        self._bridge_meta: dict[str, Any] = {}

    async def _async_load_store(self) -> dict[str, Any]:
        if self._config:
            return self._config
        loaded = await self._store.async_load()
        if isinstance(loaded, dict):
            self._config = loaded
        else:
            self._config = {"enabled": False, "bridges": {}, "backups": {}}
        return self._config

    async def _async_save_store(self) -> None:
        await self._store.async_save(self._config)

    async def async_scan_legacy(self, homebridge_dir: str | None = None) -> dict[str, Any]:
        def _scan() -> dict[str, Any]:
            ha_bridges = parse_ha_homekit_storage(self.hass, include_secrets=False)
            hb_bridges = parse_homebridge_persist(homebridge_dir, include_secrets=False)
            return {
                "homeassistant_homekit": ha_bridges,
                "homebridge": hb_bridges,
                "total": len(ha_bridges) + len(hb_bridges),
            }

        return await run_blocking(self.hass, _scan)

    async def _wait_port_free(self, port: int, timeout_s: float = 3.0) -> bool:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("0.0.0.0", int(port)))
                return True
            except OSError:
                await asyncio.sleep(0.15)
            finally:
                with suppress(OSError):
                    sock.close()
        return False

    async def async_takeover(
        self,
        *,
        entry_id: str | None = None,
        source: str = "homeassistant_homekit",
        homebridge_dir: str | None = None,
        port_override: int | None = None,
    ) -> dict[str, Any]:
        """Losslessly import existing HA HomeKit / Homebridge state & start Rust HAP on same port."""
        await self._async_load_store()

        def _load_full() -> dict[str, Any] | None:
            if source == "homebridge":
                items = parse_homebridge_persist(homebridge_dir, include_secrets=True)
            else:
                items = parse_ha_homekit_storage(self.hass, include_secrets=True)
            if not items:
                return None
            if entry_id:
                for it in items:
                    if it.get("entry_id") == entry_id:
                        return it
            return items[0]

        target = await run_blocking(self.hass, _load_full)
        if target is None:
            return {"ok": False, "error": "no_legacy_bridge_found"}

        tid = str(target["entry_id"])
        storage_dir = resolve_storage_dir(self.hass)
        backup_dir = storage_dir / "unihome_hap_backups" / tid

        def _backup_files() -> str:
            backup_dir.mkdir(parents=True, exist_ok=True)
            if source == "homeassistant_homekit":
                for suf in ("state", "aids", "iids"):
                    src = storage_dir / f"homekit.{tid}.{suf}"
                    if src.is_file():
                        shutil.copy2(src, backup_dir / src.name)
            else:
                pdir = Path(str(target.get("persist_dir") or ""))
                if pdir.is_dir():
                    for f in pdir.glob("*.json"):
                        shutil.copy2(f, backup_dir / f.name)
            atomic_write_json(
                backup_dir / "takeover_meta.json",
                {"entry_id": tid, "source": source, "port": target.get("port"), "ts": int(time.time())},
                mode=0o600,
            )
            return str(backup_dir)

        bpath = await run_blocking(self.hass, _backup_files)
        self._config.setdefault("backups", {})[tid] = {
            "source": source,
            "backup_dir": bpath,
            "title": target.get("title"),
            "port": target.get("port"),
            "mac": target.get("mac"),
        }

        # Disable HA official homekit config entry cleanly so it releases its TCP port
        disabled_ha_entry = False
        if source == "homeassistant_homekit" and getattr(self.hass, "config_entries", None) is not None:
            ce = self.hass.config_entries
            with suppress(Exception):
                from homeassistant.config_entries import ConfigEntryDisabler

                await ce.async_set_disabled_by(tid, ConfigEntryDisabler.USER)
                disabled_ha_entry = True

        bind_port = int(port_override if port_override is not None else target.get("port") or 21063)
        if port_override is None and bind_port > 0:
            await self._wait_port_free(bind_port, timeout_s=2.5)

        import_state = {
            "mac": target.get("mac") or "02:00:00:00:00:01",
            "config_version": int(target.get("config_version") or 1),
            "private_key_hex": target.get("private_key") or "",
            "public_key_hex": target.get("public_key") or "",
            "paired_clients": target.get("paired_clients") or {},
            "client_properties": {
                str(k): int(v) for k, v in (target.get("client_properties") or {}).items()
            },
            "setup_id": target.get("setup_id") or _random_setup_id(),
            "pincode": target.get("pincode") or _random_pincode(),
            "aid_allocations": {
                str(k): int(v) for k, v in (target.get("aid_allocations") or {}).items()
            },
            "iid_allocations": {
                str(aid_k): {str(ik): int(iv) for ik, iv in imap.items()}
                for aid_k, imap in (target.get("iid_allocations") or {}).items()
                if isinstance(imap, Mapping)
            },
        }
        hap_cfg = {
            "bridge_name": str(target.get("title") or "UniHome SmartCore Bridge"),
            "bind_ip": "0.0.0.0",
            "port": bind_port,
            "mac": import_state["mac"],
            "pincode": import_state["pincode"],
            "setup_id": import_state["setup_id"],
            "category": 2,
            "config_version": import_state["config_version"],
            "import_state": import_state,
        }
        try:
            start_res = await self.async_start(hap_cfg)
        except Exception as err:
            if disabled_ha_entry:
                with suppress(Exception):
                    await self.hass.config_entries.async_set_disabled_by(tid, None)
            self._config["enabled"] = False
            await self._async_save_store()
            return {
                "ok": False,
                "error": type(err).__name__,
                "detail": str(err),
                "takeover_entry_id": tid,
            }

        if not start_res.get("ok"):
            if disabled_ha_entry:
                with suppress(Exception):
                    await self.hass.config_entries.async_set_disabled_by(tid, None)
            self._config["enabled"] = False
            await self._async_save_store()
            return {
                "ok": False,
                "takeover_entry_id": tid,
                **start_res,
            }

        self._config["enabled"] = True
        self._config["active"] = hap_cfg
        await self._async_save_store()

        self.omni.update_module_options(
            "hap",
            {
                "enabled": True,
                "port": start_res.get("port", bind_port),
                "takeover_entry_id": tid,
                "bridge_name": hap_cfg["bridge_name"],
            },
        )
        return {
            "ok": True,
            "takeover_entry_id": tid,
            "source": source,
            "backup_dir": bpath,
            "imported_paired_clients": len(import_state["paired_clients"]),
            "imported_aids": len(import_state["aid_allocations"]),
            **start_res,
        }

    async def async_rollback(self, entry_id: str | None = None) -> dict[str, Any]:
        """Stop Rust HAP, sync/restore original HA HomeKit files, and re-enable HA HomeKit entry."""
        await self._async_load_store()
        backups = self._config.get("backups") or {}
        tid = entry_id or (next(iter(backups), "") if backups else "")
        binfo = backups.get(tid) if tid else None
        if not tid or not isinstance(binfo, Mapping):
            return {"ok": False, "error": "no_backup_found", "running": self._running}
        bdir_str = str(binfo.get("backup_dir") or "")
        if not bdir_str or not Path(bdir_str).is_dir():
            return {"ok": False, "error": "backup_dir_missing", "running": self._running}
        source = str(binfo.get("source") or "homeassistant_homekit")

        # Export any newly paired clients from active Rust HAP before stopping
        exported_raw = ""
        if self._server is not None:
            with suppress(Exception):
                exported_raw = self._server.export_state_json()
        await self.async_stop()

        storage_dir = resolve_storage_dir(self.hass)

        def _restore_files() -> None:
            bdir = Path(bdir_str)
            if source == "homeassistant_homekit":
                for suf in ("state", "aids", "iids"):
                    bak = bdir / f"homekit.{tid}.{suf}"
                    if bak.is_file():
                        shutil.copy2(bak, storage_dir / bak.name)
                st_path = storage_dir / f"homekit.{tid}.state"
                if exported_raw and st_path.is_file():
                    try:
                        exp = json.loads(exported_raw)
                        cur_st = read_json_file(st_path, dict_only=True)
                        if cur_st and isinstance(exp.get("paired_clients"), dict):
                            target_st = cur_st["data"] if isinstance(cur_st.get("data"), dict) else cur_st
                            target_st["paired_clients"] = exp["paired_clients"]
                            target_st["config_version"] = int(
                                exp.get("config_version") or target_st.get("config_version") or 1
                            )
                            atomic_write_json(st_path, cur_st, mode=0o600)
                    except Exception:
                        pass

        await run_blocking(self.hass, _restore_files)

        if source != "homebridge" and getattr(self.hass, "config_entries", None) is not None:
            ce = self.hass.config_entries
            with suppress(Exception):
                await ce.async_set_disabled_by(tid, None)

        self._config["enabled"] = False
        await self._async_save_store()
        self.omni.update_module_options("hap", {"enabled": False})

        return {"ok": True, "rolled_back_entry_id": tid, "running": False}

    async def async_create_bridge(
        self,
        *,
        bridge_name: str = "UniHome SmartCore Bridge",
        port: int = 21065,
        pincode: str = "",
    ) -> dict[str, Any]:
        await self._async_load_store()
        pin = pincode.strip() or _random_pincode()
        sid = _random_setup_id()
        mac_bytes = [0x02, *(secrets.randbits(8) for _ in range(5))]
        cfg = {
            "bridge_name": bridge_name.strip() or "UniHome SmartCore Bridge",
            "bind_ip": "0.0.0.0",
            "port": int(port),
            "mac": ":".join(f"{b:02X}" for b in mac_bytes),
            "pincode": pin,
            "setup_id": sid,
            "category": 2,
            "config_version": 1,
            "import_state": None,
        }
        res = await self.async_start(cfg)
        if res.get("ok"):
            self._config["enabled"] = True
            self._config["active"] = cfg
            await self._async_save_store()
            self.omni.update_module_options(
                "hap",
                {
                    "enabled": True,
                    "port": res.get("port", cfg["port"]),
                    "bridge_name": cfg["bridge_name"],
                },
            )
        return res

    async def async_ensure_started(self) -> dict[str, Any]:
        await self._async_load_store()
        if self._running:
            return {"ok": True, "already_running": True, **self.status()}
        cfg = self._config.get("active")
        if not isinstance(cfg, Mapping):
            return await self.async_create_bridge()
        return await self.async_start(dict(cfg))

    async def async_start(self, config: Mapping[str, Any]) -> dict[str, Any]:
        await self.async_stop()
        nat = self.omni._native or get_native_core()
        self.omni.ensure_active()
        srv = await run_blocking(self.hass, nat.HapBridgeServer, json.dumps(dict(config)), self.omni.switchboard)
        snaps = self.omni.build_entity_snapshots()
        if snaps:
            await run_blocking(self.hass, srv.update_devices_json, json.dumps(snaps, allow_nan=False))
        bound_port = await run_blocking(self.hass, srv.start)
        self._server = srv
        self._running = True
        self._bridge_meta = {
            "bridge_name": config.get("bridge_name", "UniHome SmartCore Bridge"),
            "port": bound_port,
            "mac": config.get("mac", ""),
            "setup_uri": srv.setup_uri(),
            "setup_qr_svg": srv.setup_qr_svg(),
        }
        await self._async_advertise_mdns(srv, bound_port)
        return {"ok": True, "port": bound_port, **self.status()}

    async def _async_advertise_mdns(self, srv: Any, port: int) -> None:
        with suppress(Exception):
            rec = json.loads(srv.mdns_record_json(port))
            self.omni.mdns.set_records_json(json.dumps([rec]))
            from homeassistant.components.zeroconf import AsyncServiceInfo, async_get_async_zeroconf

            azc = await async_get_async_zeroconf(self.hass)
            if azc is not None and port > 0:
                parsed_addresses: list[str] = []
                with suppress(Exception):
                    from homeassistant.components.network import async_get_announce_addresses

                    parsed_addresses = [
                        str(a) for a in (await async_get_announce_addresses(self.hass) or ()) if a
                    ]
                props = {str(k): str(v) for k, v in rec.get("txt") or ()}
                info = AsyncServiceInfo(
                    "_hap._tcp.local.",
                    f"{rec['instance_name']}._hap._tcp.local.",
                    port=port,
                    properties=props,
                    server=f"{rec['host_name']}.local.",
                    parsed_addresses=parsed_addresses,
                )
                if self._mdns_handle is not None:
                    prev_azc, prev_info = self._mdns_handle
                    self._mdns_handle = None
                    with suppress(Exception):
                        await prev_azc.async_unregister_service(prev_info)
                await azc.async_register_service(info)
                self._mdns_handle = (azc, info)

    def update_camera_snapshot(self, entity_id: str, jpeg_bytes: bytes) -> None:
        if self._server is not None and jpeg_bytes:
            self._server.set_camera_snapshot(entity_id, jpeg_bytes)

    async def async_user_stop(self) -> None:
        """Stop HAP bridge on user request and persist ``enabled = False``."""
        await self._async_load_store()
        self._config["enabled"] = False
        await self._async_save_store()
        self.omni.update_module_options("hap", {"enabled": False})
        await self.async_stop()

    async def async_stop(self) -> None:
        if self._mdns_handle is not None:
            azc, info = self._mdns_handle
            self._mdns_handle = None
            with suppress(Exception):
                await azc.async_unregister_service(info)
        if self._server is not None:
            srv, self._server = self._server, None
            with suppress(Exception):
                await run_blocking(self.hass, srv.stop)
        self._running = False

    def status(self, *, include_qr: bool = True) -> dict[str, Any]:
        metrics = dict(self._server.metrics()) if self._server is not None else {}
        out: dict[str, Any] = {
            "enabled": bool(self._config.get("enabled", False)),
            "running": self._running,
            "bridge_name": self._bridge_meta.get("bridge_name") or (self._config.get("active") or {}).get("bridge_name", ""),
            "port": self._bridge_meta.get("port") or (self._config.get("active") or {}).get("port", 0),
            "backups": {
                k: {bk: bv for bk, bv in v.items() if bk != "backup_dir"}
                for k, v in (self._config.get("backups") or {}).items()
                if isinstance(v, Mapping)
            },
            "metrics": metrics,
        }
        if include_qr:
            out["setup_uri"] = self._bridge_meta.get("setup_uri", "")
            out["setup_qr_svg"] = self._bridge_meta.get("setup_qr_svg", "")
        return out


__all__ = ["SmartCoreHapManager"]
