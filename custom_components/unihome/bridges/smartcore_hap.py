"""SmartCore HAP Bridge Manager: zero-re-pairing HA/Homebridge takeover, SVG QR & rollback."""
from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from contextlib import suppress
import fnmatch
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

from unihome.net.jsonwire import dumps_compact as _json_dumps, loads as _json_loads

from .._util import run_blocking
from ..native import get_native_core
from ._common import async_register_mdns_service, atomic_write_json, read_json_file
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


def _parse_client_permission(val: Any) -> int:
    """Normalize HA ``client_properties`` entries (`int` or ``{\"permissions\": int}``)."""
    if isinstance(val, Mapping):
        val = val.get("permissions", 1)
    if isinstance(val, bool):
        return int(val)
    try:
        return int(val)
    except (TypeError, ValueError):
        return 1


def _lower_set(vals: Any) -> frozenset[str]:
    if not isinstance(vals, Iterable) or isinstance(vals, (str, bytes, Mapping)):
        return frozenset()
    return frozenset(str(x).strip().lower() for x in vals if str(x).strip())


def _lower_globs(vals: Any) -> tuple[str, ...]:
    if not isinstance(vals, Iterable) or isinstance(vals, (str, bytes, Mapping)):
        return ()
    return tuple(str(x).strip().lower() for x in vals if str(x).strip())


def _filter_hap_snapshots(snaps: list[dict[str, Any]], flt: Any) -> list[dict[str, Any]]:
    """Apply an imported HA HomeKit filter (include/exclude domains, entities, globs)."""
    if not isinstance(flt, Mapping) or not flt:
        return snaps
    inc_entities = _lower_set(flt.get("include_entities"))
    inc_domains = _lower_set(flt.get("include_domains"))
    inc_globs = _lower_globs(flt.get("include_entity_globs"))
    exc_entities = _lower_set(flt.get("exclude_entities"))
    exc_domains = _lower_set(flt.get("exclude_domains"))
    exc_globs = _lower_globs(flt.get("exclude_entity_globs"))
    has_inc = bool(inc_entities or inc_domains or inc_globs)
    if not (has_inc or exc_entities or exc_domains or exc_globs):
        return snaps

    out: list[dict[str, Any]] = []
    for snap in snaps:
        eid = str(snap.get("entity_id") or "").strip().lower()
        if not eid:
            continue
        dom = str(snap.get("domain") or eid.partition(".")[0]).strip().lower()
        if (
            eid in exc_entities
            or dom in exc_domains
            or any(fnmatch.fnmatchcase(eid, g) for g in exc_globs)
        ):
            continue
        if has_inc and not (
            eid in inc_entities
            or dom in inc_domains
            or any(fnmatch.fnmatchcase(eid, g) for g in inc_globs)
        ):
            continue
        out.append(snap)
    return out


class SmartCoreHapManager:
    """Native Rust HAP R2 bridge & seamless HA HomeKit / Homebridge takeover manager."""

    __slots__ = (
        "_bridged_eids",
        "_bridge_meta",
        "_config",
        "_last_pairing_gen",
        "_last_saved_json",
        "_mdns_handle",
        "_poll_handle",
        "_poll_task",
        "_running",
        "_server",
        "_state_persist_path",
        "_store",
        "_trimmed_import_state",
        "hass",
        "omni",
    )

    def __init__(self, hass: HomeAssistant | None, omni: Any) -> None:
        self.hass = hass
        self.omni = omni
        self._store: Store[dict[str, Any]] | None = (
            Store(hass, _STORE_VERSION, _STORE_KEY, private=True) if hass is not None else None
        )
        self._config: dict[str, Any] = {}
        self._server: Any = None
        self._mdns_handle: Any = None
        self._poll_handle: asyncio.TimerHandle | None = None
        self._poll_task: asyncio.Task[Any] | None = None
        self._state_persist_path: Path | None = None
        self._last_pairing_gen: int = 0
        self._running = False
        self._bridged_eids: frozenset[str] | None = None
        self._bridge_meta: dict[str, Any] = {}
        self._last_saved_json: str | None = None
        self._trimmed_import_state = False

    async def _async_load_store(self, *, need_import_state: bool = False) -> dict[str, Any]:
        if self._config and not (need_import_state and self._trimmed_import_state):
            return self._config
        if self._store is None:
            self._config = {"enabled": False, "bridges": {}, "backups": {}}
            self._last_saved_json = None
            self._trimmed_import_state = False
            return self._config
        loaded = await self._store.async_load()
        if isinstance(loaded, dict):
            self._config = loaded
            self._last_saved_json = _json_dumps(self._config, sort_keys=True, ensure_ascii=False)
        else:
            self._config = {"enabled": False, "bridges": {}, "backups": {}}
            self._last_saved_json = None
        self._trimmed_import_state = False
        return self._config

    def _release_heavy_ram(self) -> None:
        active = self._config.get("active")
        if isinstance(active, dict) and active.get("import_state") is not None:
            self._config["active"] = {k: v for k, v in active.items() if k != "import_state"}
            self._trimmed_import_state = True
        self._bridge_meta.pop("setup_qr_svg", None)

    async def _async_save_store(self) -> None:
        if self._store is None:
            return
        to_save = self._config
        if self._trimmed_import_state and isinstance(self._config.get("active"), Mapping):
            disk = await self._store.async_load()
            if isinstance(disk, Mapping) and isinstance(disk.get("active"), Mapping) and "import_state" in disk["active"]:
                to_save = dict(self._config)
                active_copy = dict(self._config["active"])
                active_copy["import_state"] = disk["active"]["import_state"]
                to_save["active"] = active_copy
        serialized = _json_dumps(to_save, sort_keys=True, ensure_ascii=False)
        if serialized == self._last_saved_json:
            return
        await self._store.async_save(to_save)
        self._last_saved_json = serialized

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
                return None
            return items[0]

        target = await run_blocking(self.hass, _load_full)
        if target is None:
            if entry_id:
                return {"ok": False, "error": "entry_not_found", "entry_id": entry_id}
            return {"ok": False, "error": "no_legacy_bridge_found"}

        tid = str(target["entry_id"])

        def _backup_files() -> str:
            storage_dir = resolve_storage_dir(self.hass)
            backup_dir = storage_dir / "unihome_hap_backups" / tid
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

        raw_client_props = target.get("client_properties") or target.get("paired_clients_permission") or {}
        import_state = {
            "mac": target.get("mac") or "02:00:00:00:00:01",
            "config_version": int(target.get("config_version") or 1),
            "private_key_hex": target.get("private_key") or "",
            "public_key_hex": target.get("public_key") or "",
            "paired_clients": target.get("paired_clients") or {},
            "client_properties": {
                str(k): _parse_client_permission(v)
                for k, v in raw_client_props.items()
                if str(k).strip()
            }
            if isinstance(raw_client_props, Mapping)
            else {},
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
        bind_port = int(
            port_override if port_override is not None else target.get("port") or 21063
        )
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
            "filter": dict(target.get("filter") or {}) if isinstance(target.get("filter"), Mapping) else {},
            "takeover_entry_id": tid,
        }

        disabled_ha_entry = False
        prev_disabled_by: Any = None
        try:
            # Disable HA official homekit config entry cleanly so it releases its TCP port
            if source == "homeassistant_homekit" and getattr(self.hass, "config_entries", None) is not None:
                ce = self.hass.config_entries
                get_entry = getattr(ce, "async_get_entry", None)
                existing = get_entry(tid) if callable(get_entry) else None
                if existing is not None:
                    prev_disabled_by = getattr(existing, "disabled_by", None)
                if prev_disabled_by is None:
                    with suppress(Exception):
                        from homeassistant.config_entries import ConfigEntryDisabler

                        await ce.async_set_disabled_by(tid, ConfigEntryDisabler.USER)
                        disabled_ha_entry = True

            if port_override is None and hap_cfg["port"] > 0:
                await self._wait_port_free(int(hap_cfg["port"]), timeout_s=3.5)

            start_res = await self.async_start(hap_cfg)
        except Exception as err:
            _LOG.warning("SmartCore HAP takeover failed for %s: %s: %s", tid, type(err).__name__, err)
            if disabled_ha_entry:
                with suppress(Exception):
                    await self.hass.config_entries.async_set_disabled_by(tid, prev_disabled_by)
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
                    await self.hass.config_entries.async_set_disabled_by(tid, prev_disabled_by)
            self._config["enabled"] = False
            await self._async_save_store()
            return {
                "ok": False,
                "takeover_entry_id": tid,
                **start_res,
            }

        self._config["enabled"] = True
        self._config["active"] = hap_cfg
        self._trimmed_import_state = False
        await self._async_save_store()
        self._release_heavy_ram()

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
        if not bdir_str or not await run_blocking(self.hass, lambda: Path(bdir_str).is_dir()):
            return {"ok": False, "error": "backup_dir_missing", "running": self._running}
        source = str(binfo.get("source") or "homeassistant_homekit")

        # Export any newly paired clients from active Rust HAP before stopping
        exported_raw = ""
        if self._server is not None:
            with suppress(Exception):
                exported_raw = await run_blocking(self.hass, self._server.export_state_json)
        await self.async_stop()

        def _restore_files() -> None:
            storage_dir = resolve_storage_dir(self.hass)
            bdir = Path(bdir_str)
            if source == "homeassistant_homekit":
                for suf in ("state", "aids", "iids"):
                    bak = bdir / f"homekit.{tid}.{suf}"
                    if bak.is_file():
                        shutil.copy2(bak, storage_dir / bak.name)
                st_path = storage_dir / f"homekit.{tid}.state"
                if exported_raw and st_path.is_file():
                    try:
                        exp = _json_loads(exported_raw)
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
        res = await self.async_start(cfg, _fresh_bridge=True)
        if res.get("ok"):
            self._config["enabled"] = True
            self._config["active"] = cfg
            self._trimmed_import_state = False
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

    def matches_entity(self, snap: Mapping[str, Any]) -> bool:
        """Return True if *snap* matches the active HAP filter."""
        active = self._config.get("active")
        flt = active.get("filter") if isinstance(active, Mapping) else None
        if not isinstance(flt, Mapping) or not flt:
            return True
        return bool(_filter_hap_snapshots([dict(snap)], flt))

    async def _async_sync_srv_devices(
        self,
        srv: Any,
        flt: Any,
        snapshots: list[dict[str, Any]] | None = None,
    ) -> int:
        base_snaps = self.omni.build_entity_snapshots() if snapshots is None else snapshots
        snaps = _filter_hap_snapshots(base_snaps, flt)
        if flt:
            bridged = {str(s["entity_id"]) for s in snaps if s.get("entity_id")}
            if isinstance(flt, Mapping):
                bridged |= _lower_set(flt.get("include_entities")) - _lower_set(flt.get("exclude_entities"))
            self._bridged_eids = frozenset(bridged)
        else:
            self._bridged_eids = None
        self.omni.recompute_tracked_entities()
        if hasattr(srv, "sync_from_switchboard"):
            if snapshots is None and snaps:
                self.omni._push_snapshots_to_switchboard(self.omni.switchboard, snaps, "ha")
            eids = [str(s["entity_id"]) for s in snaps if s.get("entity_id")] if flt else None
            await run_blocking(self.hass, srv.sync_from_switchboard, eids)
            return len(snaps)
        await run_blocking(self.hass, srv.update_devices_json, _json_dumps(snaps, allow_nan=False, ensure_ascii=False))
        return len(snaps)

    def _resolve_state_persist_path(self, config: Mapping[str, Any]) -> Path | None:
        hass = self.hass
        if hass is None:
            return None
        cfg_obj = getattr(hass, "config", None)
        if cfg_obj is None:
            return None
        raw_dir = getattr(cfg_obj, "config_dir", None)
        if isinstance(raw_dir, str) and raw_dir.strip() == "/nonexistent-ha-config":
            return None
        tid = str(config.get("takeover_entry_id") or "").strip()
        if tid:
            safe_tid = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in tid)
            filename = f"unihome.smartcore_hap_state.{safe_tid}.json"
        else:
            filename = "unihome.smartcore_hap_state.json"
        path_fn = getattr(cfg_obj, "path", None)
        if callable(path_fn):
            with suppress(Exception):
                raw_path = path_fn(".storage", filename)
                if isinstance(raw_path, (str, Path)):
                    s = str(raw_path).strip()
                    if s and not s.startswith("/nonexistent-ha-config"):
                        return Path(s).expanduser()
        if isinstance(raw_dir, (str, Path)) and str(raw_dir).strip():
            return Path(raw_dir).expanduser() / ".storage" / filename
        return None

    async def _async_persist_dirty_state(self, srv: Any) -> bool:
        persisted = False
        persist_path = self._state_persist_path
        if persist_path is not None and hasattr(srv, "set_state_persist_path"):
            with suppress(Exception):
                await run_blocking(self.hass, srv.set_state_persist_path, str(persist_path))
                persisted = True
        cur_pgen = (
            int(srv.pairing_generation())
            if callable(getattr(srv, "pairing_generation", None))
            else self._last_pairing_gen
        )
        pairing_changed = cur_pgen != self._last_pairing_gen
        need_export = (persist_path is not None and not persisted) or (
            isinstance(self._config.get("active"), dict)
            and (persist_path is None or pairing_changed)
        )
        if need_export and callable(getattr(srv, "export_state_json", None)):
            raw = ""
            with suppress(Exception):
                raw = await run_blocking(self.hass, srv.export_state_json)
            if raw:
                exported = _json_loads(raw)
                if isinstance(exported, dict):
                    if persist_path is not None and not persisted:
                        with suppress(Exception):
                            await run_blocking(
                                self.hass, atomic_write_json, persist_path, exported, mode=0o600
                            )
                            persisted = True
                    if isinstance(self._config.get("active"), dict) and (
                        persist_path is None or pairing_changed
                    ):
                        self._config["active"]["import_state"] = exported
                        self._trimmed_import_state = False
                        await self._async_save_store()
                        self._release_heavy_ram()
                        persisted = True
        self._last_pairing_gen = cur_pgen
        return persisted

    async def async_poll_state_changes(self) -> dict[str, bool]:
        """Check native HAP server dirty flags, persist state, and refresh mDNS TXT ``sf``/``c#``."""
        srv = self._server
        if srv is None or not self._running:
            return {
                "state_dirty": False,
                "mdns_dirty": False,
                "persisted": False,
                "mdns_updated": False,
            }
        take_state = getattr(srv, "take_state_dirty", None)
        take_mdns = getattr(srv, "take_mdns_dirty", None)
        state_dirty = bool(take_state()) if callable(take_state) else False
        mdns_dirty = bool(take_mdns()) if callable(take_mdns) else False
        persisted = False
        mdns_updated = False
        if state_dirty:
            persisted = await self._async_persist_dirty_state(srv)
        if mdns_dirty and self._server is srv and self._running:
            await self._async_advertise_mdns(srv, int(self._bridge_meta.get("port") or 0))
            mdns_updated = True
        return {
            "state_dirty": state_dirty,
            "mdns_dirty": mdns_dirty,
            "persisted": persisted,
            "mdns_updated": mdns_updated,
        }

    def _schedule_state_poll(self) -> None:
        if self._poll_handle is not None or not self._running or self._server is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if loop.is_closed():
            return
        self._poll_handle = loop.call_later(2.0, self._on_state_poll_timer)

    def _on_state_poll_timer(self) -> None:
        self._poll_handle = None
        if not self._running or self._server is None:
            return
        if self._poll_task is not None and not self._poll_task.done():
            self._schedule_state_poll()
            return
        coro = self._async_state_poll_tick()
        create_t = getattr(self.hass, "async_create_task", None) if self.hass is not None else None
        if callable(create_t):
            self._poll_task = create_t(coro)
        else:
            self._poll_task = asyncio.create_task(coro)

    async def _async_state_poll_tick(self) -> None:
        try:
            await self.async_poll_state_changes()
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOG.debug("SmartCore HAP state poll failed", exc_info=True)
        finally:
            self._poll_task = None
            if self._running and self._server is not None:
                self._schedule_state_poll()

    def _cancel_state_poll(self) -> None:
        if self._poll_handle is not None:
            self._poll_handle.cancel()
            self._poll_handle = None
        if self._poll_task is not None and not self._poll_task.done():
            self._poll_task.cancel()
        self._poll_task = None

    async def async_refresh_devices(
        self,
        *,
        snapshots: list[dict[str, Any]] | None = None,
    ) -> int:
        """Re-apply active HAP filter against current HA states when running."""
        srv = self._server
        if srv is None or not self._running:
            return 0
        prev_cv = srv.metrics().get("config_version")
        active = self._config.get("active")
        flt = active.get("filter") if isinstance(active, Mapping) else None
        count = await self._async_sync_srv_devices(srv, flt, snapshots)
        new_cv = srv.metrics().get("config_version")
        poll_res = await self.async_poll_state_changes()
        if (
            new_cv != prev_cv
            and not poll_res.get("mdns_updated")
            and self._server is srv
            and self._running
        ):
            await self._async_advertise_mdns(srv, int(self._bridge_meta.get("port") or 0))
        return count

    async def async_ensure_started(
        self,
        *,
        snapshots: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        await self._async_load_store(need_import_state=True)
        if self._running:
            return {"ok": True, "already_running": True, **self.status()}
        cfg = self._config.get("active")
        if not isinstance(cfg, Mapping):
            return await self.async_create_bridge()
        was_enabled = bool(self._config.get("enabled"))
        res = await self.async_start(dict(cfg), snapshots=snapshots)
        if res.get("ok"):
            self._config["enabled"] = True
            await self._async_save_store()
            desired_port = res.get("port", cfg.get("port", 21065))
            desired_name = str(cfg.get("bridge_name") or "UniHome SmartCore Bridge")
            cur_hap_opt = self.omni.smartcore_options().get("hap") or {}
            if (
                not was_enabled
                or not bool(cur_hap_opt.get("enabled"))
                or cur_hap_opt.get("port") != desired_port
                or cur_hap_opt.get("bridge_name") != desired_name
            ):
                patch: dict[str, Any] = {
                    "enabled": True,
                    "port": desired_port,
                    "bridge_name": desired_name,
                }
                if cfg.get("takeover_entry_id"):
                    patch["takeover_entry_id"] = str(cfg["takeover_entry_id"])
                self.omni.update_module_options("hap", patch)
        return res

    async def async_start(
        self,
        config: Mapping[str, Any],
        *,
        snapshots: list[dict[str, Any]] | None = None,
        _fresh_bridge: bool = False,
    ) -> dict[str, Any]:
        await self.async_stop()
        effective_cfg = dict(config)
        persist_path = self._resolve_state_persist_path(effective_cfg)
        if effective_cfg.get("takeover_entry_id") and effective_cfg.get("import_state") is None:
            await self._async_load_store(need_import_state=True)
            disk_active = self._config.get("active")
            if isinstance(disk_active, Mapping) and disk_active.get("import_state") is not None:
                effective_cfg["import_state"] = disk_active["import_state"]
        if effective_cfg.get("import_state") is None and not _fresh_bridge and persist_path is not None:
            disk_state = await run_blocking(self.hass, read_json_file, persist_path, dict_only=True)
            if isinstance(disk_state, dict) and disk_state.get("private_key_hex"):
                exp_mac = str(effective_cfg.get("mac") or "").strip().lower()
                disk_mac = str(disk_state.get("mac") or "").strip().lower()
                if not exp_mac or not disk_mac or exp_mac == disk_mac:
                    effective_cfg["import_state"] = disk_state
        nat = self.omni._native or get_native_core()
        self.omni.ensure_active()
        srv = await run_blocking(self.hass, nat.HapBridgeServer, _json_dumps(effective_cfg, ensure_ascii=False), self.omni.switchboard)
        if persist_path is not None and callable(getattr(srv, "set_state_persist_path", None)):
            await run_blocking(self.hass, srv.set_state_persist_path, str(persist_path))
        await self._async_sync_srv_devices(srv, effective_cfg.get("filter"), snapshots)
        bound_port = await run_blocking(self.hass, srv.start)
        self._server = srv
        self._state_persist_path = persist_path
        self._last_pairing_gen = (
            int(srv.pairing_generation())
            if callable(getattr(srv, "pairing_generation", None))
            else 0
        )
        self._running = True
        self.omni.recompute_tracked_entities()
        self._bridge_meta = {
            "bridge_name": effective_cfg.get("bridge_name", "UniHome SmartCore Bridge"),
            "port": bound_port,
            "mac": effective_cfg.get("mac", ""),
            "takeover_entry_id": str(effective_cfg.get("takeover_entry_id") or ""),
            "setup_uri": srv.setup_uri(),
        }
        self._release_heavy_ram()
        await self._async_advertise_mdns(srv, bound_port)
        if callable(getattr(srv, "take_state_dirty", None)):
            srv.take_state_dirty()
        if callable(getattr(srv, "take_mdns_dirty", None)):
            srv.take_mdns_dirty()
        self._schedule_state_poll()
        return {"ok": True, "port": bound_port, **self.status()}

    async def _async_advertise_mdns(self, srv: Any, port: int) -> None:
        try:
            rec = _json_loads(srv.mdns_record_json(port))
            self.omni.mdns.set_records_json(_json_dumps([rec], ensure_ascii=False))
            handle = await async_register_mdns_service(
                self.hass,
                service_type="_hap._tcp.local.",
                service_name=f"{rec['instance_name']}._hap._tcp.local.",
                port=port,
                properties={str(k): str(v) for k, v in rec.get("txt") or ()},
                server=f"{rec['host_name']}.local.",
                prev_handle=self._mdns_handle,
            )
            self._mdns_handle = handle
        except ImportError:
            pass
        except Exception as err:
            _LOG.warning("SmartCore HAP mDNS advertise failed: %s", err)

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
        self._cancel_state_poll()
        if self._server is not None and self._running:
            with suppress(Exception):
                await self.async_poll_state_changes()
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
        self._state_persist_path = None
        self._last_pairing_gen = 0
        self._bridged_eids = None
        self.omni.recompute_tracked_entities()

    def status(self, *, include_qr: bool = True) -> dict[str, Any]:
        metrics = dict(self._server.metrics()) if self._server is not None else {}
        out: dict[str, Any] = {
            "enabled": bool(self._config.get("enabled", False)),
            "running": self._running,
            "bridge_name": self._bridge_meta.get("bridge_name") or (self._config.get("active") or {}).get("bridge_name", ""),
            "port": self._bridge_meta.get("port") or (self._config.get("active") or {}).get("port", 0),
            "takeover_entry_id": self._bridge_meta.get("takeover_entry_id") or (self._config.get("active") or {}).get("takeover_entry_id", ""),
            "backups": {
                k: {bk: bv for bk, bv in v.items() if bk != "backup_dir"}
                for k, v in (self._config.get("backups") or {}).items()
                if isinstance(v, Mapping)
            },
            "metrics": metrics,
        }
        if include_qr:
            out["setup_uri"] = self._bridge_meta.get("setup_uri", "")
            qr_svg = self._bridge_meta.get("setup_qr_svg", "")
            if not qr_svg and self._server is not None:
                with suppress(Exception):
                    qr_svg = str(self._server.setup_qr_svg() or "")
            out["setup_qr_svg"] = qr_svg
        return out


__all__ = ["SmartCoreHapManager"]
