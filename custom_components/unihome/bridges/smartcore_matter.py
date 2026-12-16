"""SmartCore Matter 1.3 Dynamic Bridge Manager (Native HA Host + HAMH Migration + Google Home)."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from contextlib import suppress
import json
import logging
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .._util import run_blocking, update_entry_options
from ..native import get_native_core
from .hamh_migrator import (
    check_matter_port_conflict,
    matches_hamh_filter,
    scan_hamh_installations,
)
from .hap_storage import resolve_storage_dir

_LOG = logging.getLogger(__name__)
_STORE_VERSION = 1
_STORE_KEY = "unihome.smartcore_matter"


def _default_matter_cfg(hass: HomeAssistant) -> dict[str, Any]:
    fabrics_path = resolve_storage_dir(hass) / "unihome_smartcore_matter_fabrics.json"
    return {
        "enabled": False,
        "listen_port": 5540,
        "vendor_id": 0xFFF1,
        "product_id": 0x8000,
        "vendor_name": "UniHome",
        "product_name": "UniHome SmartCore Matter Bridge",
        "node_label": "UniHome SmartCore Bridge",
        "location": "CN",
        "discriminator": 3840,
        "passcode": 20202021,
        "pbkdf2_iterations": 1000,
        "storage_path": str(fabrics_path),
        "unique_id": "unihome-smartcore-matter",
        "hardware_version": 1,
        "hardware_version_string": "1.0",
        "software_version": 1,
        "software_version_string": "1.3.0",
        "auto_open_commissioning": True,
        "strip_global_ipv6": True,
        "mdns_interface": "",
        "filter": {
            "mode": "include",
            "domains": ["light", "switch", "climate", "cover", "fan"],
            "areas": [],
            "labels": [],
            "platforms": [],
            "include_entities": [],
            "include_patterns": [],
            "exclude_domains": [],
            "exclude_areas": [],
            "exclude_labels": [],
            "exclude_platforms": [],
            "exclude_entities": [],
            "exclude_patterns": [],
        },
        "feature_flags": {},
        "imported_from_hamh": None,
    }


class SmartCoreMatterManager:
    """Native Rust Matter Bridge supporting Google Home (Gemini Home), Apple Home, & HAMH migration."""

    __slots__ = (
        "_config",
        "_last_port_conflict",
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
        self._last_port_conflict: dict[str, Any] | None = None

    async def _async_load_store(self) -> dict[str, Any]:
        if self._config:
            return self._config
        defaults = _default_matter_cfg(self.hass)
        loaded = await self._store.async_load()
        if isinstance(loaded, dict):
            self._config = {**defaults, **loaded}
            if not self._config.get("storage_path"):
                self._config["storage_path"] = defaults["storage_path"]
        else:
            self._config = defaults
        return self._config

    async def _async_save_store(self) -> None:
        await self._store.async_save(self._config)

    async def async_scan_hamh(self, extra_paths: Iterable[str] = ()) -> list[dict[str, Any]]:
        cfg_dir = resolve_storage_dir(self.hass).parent
        return await run_blocking(
            self.hass,
            lambda: scan_hamh_installations(cfg_dir, extra_paths=extra_paths),
        )

    async def async_check_port(
        self,
        *,
        port: int | None = None,
        http_port: int = 8482,
        extra_paths: Iterable[str] = (),
    ) -> dict[str, Any]:
        await self._async_load_store()
        raw_port = port if port is not None else self._config.get("listen_port")
        target_port = int(5540 if raw_port is None else raw_port)
        cfg_dir = resolve_storage_dir(self.hass).parent

        def _probe() -> dict[str, Any]:
            installs = scan_hamh_installations(cfg_dir, extra_paths=extra_paths)
            return check_matter_port_conflict(
                port=target_port, http_port=http_port, installations=installs
            )

        res = await run_blocking(self.hass, _probe)
        self._last_port_conflict = res
        return res

    async def async_import_hamh(
        self,
        *,
        bridge_id: str = "",
        storage_path: str = "",
    ) -> dict[str, Any]:
        """Import bridge name, featureFlags, and filter rules from existing HAMH storage."""
        await self._async_load_store()
        extras = [storage_path] if storage_path.strip() else ()
        target_storage = Path(storage_path).expanduser().resolve() if storage_path.strip() else None
        installs = await self.async_scan_hamh(extras)
        ordered_installs = installs
        if target_storage is not None:
            matched_installs = [
                inst
                for inst in installs
                if inst.get("storage_path") and Path(str(inst["storage_path"])).resolve() == target_storage
            ]
            if matched_installs:
                ordered_installs = matched_installs
        selected_inst: dict[str, Any] | None = None
        selected_bridge: dict[str, Any] | None = None
        for inst in ordered_installs:
            for b in inst.get("bridges") or ():
                if not bridge_id or b.get("id") == bridge_id:
                    selected_inst = inst
                    selected_bridge = b
                    break
            if selected_bridge is not None:
                break
        if selected_bridge is None or selected_inst is None:
            return {"ok": False, "error": "hamh_bridge_not_found", "installs": installs}

        basic = selected_bridge.get("basic_information") or {}
        self._config["node_label"] = str(selected_bridge.get("name") or self._config["node_label"])
        self._config["product_name"] = str(basic.get("productName") or self._config["product_name"])
        self._config["listen_port"] = int(selected_bridge.get("port") or 5540)
        if selected_bridge.get("filter"):
            self._config["filter"] = dict(selected_bridge["filter"])
        if selected_bridge.get("feature_flags"):
            self._config["feature_flags"] = dict(selected_bridge["feature_flags"])
        self._config["strip_global_ipv6"] = bool(selected_inst.get("strip_global_ipv6", True))
        self._config["mdns_interface"] = str(selected_inst.get("mdns_interface") or "")
        self._config["imported_from_hamh"] = {
            "bridge_id": selected_bridge.get("id"),
            "bridge_name": selected_bridge.get("name"),
            "storage_path": selected_inst.get("storage_path"),
            "launchd_label": selected_inst.get("launchd_label"),
            "anchored_count": len(selected_bridge.get("anchored_entities") or ()),
        }
        await self._async_save_store()

        port_status = await self.async_check_port(
            port=self._config["listen_port"],
            http_port=int(selected_inst.get("http_port") or 8482),
            extra_paths=extras,
        )
        matched = self.filter_snapshots(self.omni.build_entity_snapshots())
        return {
            "ok": True,
            "imported_bridge": self._config["imported_from_hamh"],
            "filter": self._config["filter"],
            "matched_entity_count": len(matched),
            "port_conflict": port_status,
        }

    def filter_snapshots(self, snaps: list[dict[str, Any]]) -> list[dict[str, Any]]:
        flt = self._config.get("filter") or {}
        if not flt:
            return snaps
        return [s for s in snaps if matches_hamh_filter(s, flt)]

    async def async_update_filter(self, flt: Mapping[str, Any]) -> dict[str, Any]:
        await self._async_load_store()
        self._config["filter"] = dict(flt)
        await self._async_save_store()
        if self._server is not None:
            snaps = self.filter_snapshots(self.omni.build_entity_snapshots())
            self._server.set_devices_json(json.dumps(snaps))
        return {"ok": True, "filter": self._config["filter"]}

    async def async_ensure_started(self) -> dict[str, Any]:
        await self._async_load_store()
        if self._running:
            return {"ok": True, "already_running": True, **self.status()}
        return await self.async_start()

    async def async_start(self, overrides: Mapping[str, Any] | None = None) -> dict[str, Any]:
        await self._async_load_store()
        if overrides:
            for k in (
                "listen_port",
                "node_label",
                "location",
                "discriminator",
                "passcode",
                "strip_global_ipv6",
                "filter",
            ):
                if k in overrides and overrides[k] is not None:
                    self._config[k] = overrides[k]
        raw_port = self._config.get("listen_port")
        target_port = int(5540 if raw_port is None else raw_port)

        # Pre-flight port conflict check before attempting to bind UDP :5540
        if target_port > 0:
            conflict = await self.async_check_port(port=target_port)
            if conflict.get("conflict"):
                return {
                    "ok": False,
                    "error": "port_in_use",
                    "port_conflict": conflict,
                    **self.status(),
                }

        await self.async_stop()
        nat = self.omni._native or get_native_core()
        self.omni._ensure_listeners()

        rust_cfg = {
            k: self._config[k]
            for k in (
                "listen_port",
                "vendor_id",
                "product_id",
                "vendor_name",
                "product_name",
                "node_label",
                "location",
                "discriminator",
                "passcode",
                "pbkdf2_iterations",
                "storage_path",
                "unique_id",
                "hardware_version",
                "hardware_version_string",
                "software_version",
                "software_version_string",
                "auto_open_commissioning",
            )
        }
        srv = nat.MatterBridgeServer(json.dumps(rust_cfg), self.omni.switchboard)
        all_snaps = self.omni.build_entity_snapshots()
        filtered = self.filter_snapshots(all_snaps)
        if filtered:
            srv.set_devices_json(json.dumps(filtered))
        bound_port = await run_blocking(self.hass, srv.start)
        self._server = srv
        self._running = True
        self._config["enabled"] = True
        await self._async_save_store()

        sc = dict(self.omni.smartcore_options())
        sc_mat = dict(sc.get("matter") or {})
        sc_mat.update({"enabled": True, "listen_port": bound_port, "node_label": self._config["node_label"]})
        sc["matter"] = sc_mat
        with suppress(Exception):
            update_entry_options(self.hass, self.omni.rt.entry, smartcore=sc)

        await self._async_advertise_mdns(bound_port, dict(srv.pairing_info()))
        return {"ok": True, "port": bound_port, "bridged_count": len(filtered), **self.status()}

    async def _async_advertise_mdns(self, port: int, pairing: Mapping[str, Any]) -> None:
        with suppress(Exception):
            from homeassistant.components.zeroconf import AsyncServiceInfo, async_get_async_zeroconf

            azc = await async_get_async_zeroconf(self.hass)
            if azc is None or port <= 0:
                return
            vid = int(self._config.get("vendor_id") or 0xFFF1)
            pid = int(self._config.get("product_id") or 0x8000)
            disc = int(pairing.get("discriminator") or self._config.get("discriminator") or 3840)
            inst_id = f"{vid:04X}{pid:04X}{disc:04X}".upper()
            info = AsyncServiceInfo(
                "_matterc._udp.local.",
                f"{inst_id}._matterc._udp.local.",
                port=port,
                properties={
                    "VP": f"{vid}+{pid}",
                    "D": str(disc),
                    "CM": "1" if pairing.get("window_open") else "0",
                    "DN": str(self._config.get("node_label") or "UniHome"),
                },
                server=f"{inst_id.lower()}.local.",
            )
            await azc.async_register_service(info)
            self._mdns_handle = (azc, info)

    async def async_open_commissioning_window(
        self,
        *,
        timeout_secs: int = 300,
        passcode: int | None = None,
        discriminator: int | None = None,
    ) -> dict[str, Any]:
        await self._async_load_store()
        pin = int(passcode or self._config.get("passcode") or 20202021)
        disc = int(discriminator if discriminator is not None else self._config.get("discriminator") or 3840)
        if self._server is not None:
            bundle = dict(self._server.open_commissioning_window(int(timeout_secs), pin, disc))
            if self._running:
                await self._async_advertise_mdns(int(self._server.metrics()["listen_port"]), bundle)
            return {"ok": True, "pairing": bundle}
        nat = self.omni._native or get_native_core()
        bundle = dict(
            nat.matter_generate_pairing_py(
                pin, disc, int(self._config.get("vendor_id") or 0xFFF1), int(self._config.get("product_id") or 0x8000)
            )
        )
        return {"ok": True, "pairing": bundle}

    async def async_revoke_commissioning_window(self) -> dict[str, Any]:
        if self._server is not None:
            self._server.revoke_commissioning_window()
        return {"ok": True}

    def list_fabrics(self) -> list[dict[str, Any]]:
        if self._server is None:
            return []
        return [dict(x) for x in self._server.list_fabrics()]

    async def async_remove_fabric(self, fabric_index: int) -> dict[str, Any]:
        if self._server is None:
            return {"ok": False, "error": "not_running"}
        self._server.remove_fabric(int(fabric_index))
        return {"ok": True, "fabrics": self.list_fabrics()}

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

    def status(self) -> dict[str, Any]:
        pairing: dict[str, Any] = {}
        fabrics: list[dict[str, Any]] = []
        metrics: dict[str, Any] = {}
        if self._server is not None:
            pairing = dict(self._server.pairing_info())
            fabrics = [dict(x) for x in self._server.list_fabrics()]
            metrics = dict(self._server.metrics())
        else:
            with suppress(Exception):
                nat = self.omni._native or get_native_core()
                cfg = self._config or _default_matter_cfg(self.hass)
                pairing = dict(
                    nat.matter_generate_pairing_py(
                        int(cfg.get("passcode") or 20202021),
                        int(cfg.get("discriminator") or 3840),
                        int(cfg.get("vendor_id") or 0xFFF1),
                        int(cfg.get("product_id") or 0x8000),
                    )
                )
        return {
            "enabled": bool(self._config.get("enabled", False)),
            "running": self._running,
            "listen_port": int(metrics.get("listen_port") or self._config.get("listen_port") or 5540),
            "node_label": str(self._config.get("node_label") or "UniHome SmartCore Bridge"),
            "storage_path": str(self._config.get("storage_path") or ""),
            "strip_global_ipv6": bool(self._config.get("strip_global_ipv6", True)),
            "filter": dict(self._config.get("filter") or {}),
            "imported_from_hamh": self._config.get("imported_from_hamh"),
            "port_conflict": self._last_port_conflict,
            "pairing": pairing,
            "fabrics": fabrics,
            "metrics": metrics,
        }


__all__ = ["SmartCoreMatterManager"]
