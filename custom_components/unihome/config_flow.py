"""Config flow: choose cloud or local; cloud shows the QR code next. Options flow covers SmartCore bridges and Gemini; all other settings live in the panel."""
from __future__ import annotations

import contextlib
import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, OptionsFlow

from ._bootstrap import ensure_core_importable
from .const import CONF_MODE, DOMAIN, MODE_CLOUD, MODE_LOCAL, PANEL_URL_PATH
from .core.login_flow import CloudLoginSteps
from .core.reauth import ReauthSteps
from .ecosystems.aqara import AQARA_SERVICES as _AQARA_SERVICES

ensure_core_importable()

_LOG = logging.getLogger(__name__)


def _mode_schema(default: str = MODE_CLOUD) -> vol.Schema:
    from homeassistant.helpers.selector import (
        SelectSelector,
        SelectSelectorConfig,
        SelectSelectorMode,
    )

    return vol.Schema({
        vol.Required(CONF_MODE, default=default): SelectSelector(SelectSelectorConfig(
            options=[MODE_CLOUD, MODE_LOCAL],
            mode=SelectSelectorMode.LIST,
            translation_key="mode",
        )),
        vol.Optional("enable_esphome", default=True): bool,
    })


def _is_standby_central_discovery(info: Any) -> bool:
    props = getattr(info, "properties", None) or {}
    if not isinstance(props, dict):
        return False
    raw_prof = props.get("profile") or props.get(b"profile")
    if not raw_prof:
        return False
    try:
        from unihome.transports.central_mips.mdns import decode_profile

        prof_s = raw_prof.decode("utf-8", "ignore") if isinstance(raw_prof, (bytes, bytearray)) else str(raw_prof)
        prof = decode_profile(prof_s)
        return bool(prof is not None and not prof.usable)
    except Exception:
        return False


def _zeroconf_host(info: Any) -> str:
    """Return the first non-link-local IPv6 host/address from zeroconf discovery info."""
    cands: list[Any] = [getattr(info, "host", None), getattr(info, "ip_address", None)]
    addrs = getattr(info, "ip_addresses", None)
    if addrs:
        cands.extend(addrs)
    for cand in cands:
        s = str(cand or "").strip()
        if s and not s.lstrip("[").lower().startswith("fe80:"):
            return s
    return ""


def _central_from_discovery(info: Any) -> dict[str, Any] | None:
    if _is_standby_central_discovery(info):
        return None
    host = _zeroconf_host(info)
    port = getattr(info, "port", None) or 8883
    if not host:
        return None
    return {"host": host, "port": int(port)}


def _aqara_from_discovery(info: Any) -> dict[str, Any] | None:
    stype = str(getattr(info, "type", "") or "")
    if stype not in _AQARA_SERVICES:
        return None
    from .ecosystems.aqara import hub_from_zeroconf

    host = _zeroconf_host(info)
    name = str(getattr(info, "name", "") or "").removesuffix("." + stype)
    return hub_from_zeroconf(stype, name, host, getattr(info, "port", None),
                             getattr(info, "properties", None))


class UniHomeOptionsFlow(OptionsFlow):
    """Settings live in the panel; supports closing unchanged OR jumping to SmartCore setup steps."""

    def __init__(self, entry: Any = None) -> None:
        self._entry = entry

    def _cur_entry(self) -> Any:
        return self._entry or getattr(self, "config_entry", None)

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> Any:
        entry = self._cur_entry()
        if user_input is not None:
            section = str(user_input.get("section") or "close")
            if section == "smartcore_hap":
                return await self.async_step_smartcore_hap()
            if section == "smartcore_matter":
                return await self.async_step_smartcore_matter()
            if section == "smartcore_gemini":
                return await self.async_step_smartcore_gemini()
            return self.async_create_entry(title="", data=dict(getattr(entry, "options", None) or {}))

        from homeassistant.helpers.selector import (
            SelectSelector,
            SelectSelectorConfig,
            SelectSelectorMode,
        )

        schema = vol.Schema({
            vol.Optional("section", default="close"): SelectSelector(
                SelectSelectorConfig(
                    options=["close", "smartcore_hap", "smartcore_matter", "smartcore_gemini"],
                    mode=SelectSelectorMode.LIST,
                    translation_key="smartcore_section",
                )
            )
        })
        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            description_placeholders={"panel": f"/{PANEL_URL_PATH}"},
        )

    async def async_step_smartcore_hap(self, user_input: dict[str, Any] | None = None) -> Any:
        entry = self._cur_entry()
        opts = dict(getattr(entry, "options", None) or {})
        sc = dict(opts.get("smartcore") or {})
        hap = dict(sc.get("hap") or {})
        if user_input is not None:
            hap["enabled"] = bool(user_input.get("enabled", False))
            hap["port"] = int(user_input.get("port") or 21064)
            hap["bridge_name"] = str(user_input.get("bridge_name") or "UniHome SmartCore Bridge").strip()
            sc["hap"] = hap
            opts["smartcore"] = sc
            return self.async_create_entry(title="", data=opts)
        schema = vol.Schema({
            vol.Optional("enabled", default=bool(hap.get("enabled", False))): bool,
            vol.Optional("bridge_name", default=str(hap.get("bridge_name") or "UniHome SmartCore Bridge")): str,
            vol.Optional("port", default=int(hap.get("port") or 21064)): int,
        })
        return self.async_show_form(step_id="smartcore_hap", data_schema=schema)

    async def async_step_smartcore_matter(self, user_input: dict[str, Any] | None = None) -> Any:
        entry = self._cur_entry()
        opts = dict(getattr(entry, "options", None) or {})
        sc = dict(opts.get("smartcore") or {})
        mat = dict(sc.get("matter") or {})
        if user_input is not None:
            mat["enabled"] = bool(user_input.get("enabled", False))
            mat["listen_port"] = int(user_input.get("listen_port") or 5540)
            mat["node_label"] = str(user_input.get("node_label") or "UniHome SmartCore Bridge").strip()
            mat["strip_global_ipv6"] = bool(user_input.get("strip_global_ipv6", True))
            sc["matter"] = mat
            opts["smartcore"] = sc
            return self.async_create_entry(title="", data=opts)
        schema = vol.Schema({
            vol.Optional("enabled", default=bool(mat.get("enabled", False))): bool,
            vol.Optional("node_label", default=str(mat.get("node_label") or "UniHome SmartCore Bridge")): str,
            vol.Optional("listen_port", default=int(mat.get("listen_port") or 5540)): int,
            vol.Optional("strip_global_ipv6", default=bool(mat.get("strip_global_ipv6", True))): bool,
        })
        return self.async_show_form(step_id="smartcore_matter", data_schema=schema)

    async def async_step_smartcore_gemini(self, user_input: dict[str, Any] | None = None) -> Any:
        entry = self._cur_entry()
        opts = dict(getattr(entry, "options", None) or {})
        sc = dict(opts.get("smartcore") or {})
        gem = dict(sc.get("gemini") or {})
        if user_input is not None:
            gem["enabled"] = bool(user_input.get("enabled", False))
            gem["protocol"] = str(user_input.get("protocol") or "auto").strip()
            gem["base_url"] = str(user_input.get("base_url") or "https://generativelanguage.googleapis.com").strip()
            gem["model"] = str(user_input.get("model") or "gemini-2.5-flash").strip()
            gem["local_fast_intent"] = bool(user_input.get("local_fast_intent", True))
            sc["gemini"] = gem
            opts["smartcore"] = sc
            return self.async_create_entry(title="", data=opts)
        schema = vol.Schema({
            vol.Optional("enabled", default=bool(gem.get("enabled", False))): bool,
            vol.Optional("protocol", default=str(gem.get("protocol") or "auto")): str,
            vol.Optional("base_url", default=str(gem.get("base_url") or "https://generativelanguage.googleapis.com")): str,
            vol.Optional("model", default=str(gem.get("model") or "gemini-2.5-flash")): str,
            vol.Optional("local_fast_intent", default=bool(gem.get("local_fast_intent", True))): bool,
        })
        return self.async_show_form(step_id="smartcore_gemini", data_schema=schema)


class UniHomeConfigFlow(CloudLoginSteps, ReauthSteps, ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    def async_get_options_flow(config_entry: Any) -> UniHomeOptionsFlow:
        return UniHomeOptionsFlow(config_entry)

    def __init__(self) -> None:
        self._central: list[dict[str, Any]] = []
        self._aqara: list[dict[str, Any]] = []
        self._enable_esphome: bool = True

    async def async_remove(self) -> None:
        """Clean up active login or reauth flows if the config flow is closed early."""
        await self._login_finish()
        reauth_fid = getattr(self, "_reauth_login", None)
        if reauth_fid:
            self._reauth_login = None
            _entry, r_acc = self._reauth_account()
            cancel = getattr(r_acc, "async_login_cancel", None) if r_acc is not None else None
            if callable(cancel):
                with contextlib.suppress(Exception):
                    await cancel(reauth_fid)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> Any:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if not ensure_core_importable():
            return self.async_abort(reason="core_missing")
        if user_input is not None:
            mode = user_input.get(CONF_MODE)
            if mode not in (MODE_CLOUD, MODE_LOCAL):
                return self.async_show_form(step_id="user", data_schema=_mode_schema(),
                                            errors={"base": "invalid_mode"})
            self._enable_esphome = bool(user_input.get("enable_esphome", True))
            await self.async_set_unique_id(DOMAIN)
            self._abort_if_unique_id_configured()
            if mode == MODE_CLOUD:
                return await self.async_step_cloud_qr()     # inline QR step
            options: dict[str, Any] = {
                "transports": {
                    "cloud_http": {"enabled": False},
                    "cloud_mqtt": {"enabled": False},
                }
            }
            if self._central:
                options["central_hosts"] = self._central
            if self._aqara:
                options["aqara_hubs"] = self._aqara
            if not self._enable_esphome:
                options["esphome"] = {"enabled": False}
            return self.async_create_entry(title="UniHome", data={CONF_MODE: mode}, options=options)
        return self.async_show_form(
            step_id="user",
            data_schema=_mode_schema(),
            description_placeholders={"panel": f"/{PANEL_URL_PATH}"},
        )

    async def async_step_zeroconf(self, discovery_info: Any) -> Any:
        """``_miot-central._tcp`` or an Aqara service seen by HA's zeroconf browser.
        Browse only: we never advertise or contact the host."""
        if str(getattr(discovery_info, "type", "") or "") in _AQARA_SERVICES:
            return await self._aqara_discovered(discovery_info)
        if _is_standby_central_discovery(discovery_info):
            entries = self._async_current_entries()
            return self.async_abort(reason="already_configured" if entries else "no_host")
        central = _central_from_discovery(discovery_info)
        if central is None:
            return self.async_abort(reason="no_host")
        for entry in self._async_current_entries():
            hosts = list(entry.options.get("central_hosts") or [])
            already = any(
                isinstance(h, dict)
                and h.get("host") == central["host"]
                and int(h.get("port") or 8883) == central["port"]
                for h in hosts
            )
            if not already:
                hosts.append(central)
                self.hass.config_entries.async_update_entry(
                    entry, options={**entry.options, "central_hosts": hosts})
            return self.async_abort(reason="already_configured")
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        self._central = [central]
        self.context["title_placeholders"] = {"name": "Xiaomi central hub"}
        return await self.async_step_user()

    async def _aqara_discovered(self, discovery_info: Any) -> Any:
        hub = _aqara_from_discovery(discovery_info)
        if hub is None:
            return self.async_abort(reason="no_host")
        from .ecosystems.aqara import merge_hub

        for entry in self._async_current_entries():
            hubs = merge_hub(list(entry.options.get("aqara_hubs") or []), hub)
            if hubs is not None:            # new or changed hub: the reload adds it
                self.hass.config_entries.async_update_entry(
                    entry, options={**entry.options, "aqara_hubs": hubs})
            return self.async_abort(reason="already_configured")
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        self._aqara = [hub]
        self.context["title_placeholders"] = {"name": hub.get("name") or "Aqara hub"}
        return await self.async_step_user()
