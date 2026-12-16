"""WebSocket commands for SmartCore Omni-Gateway (HAP + Matter Bridge + Gemini Home)."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.core import HomeAssistant

from .common import _answer, make_ws_cmd


def _smartcore_mgr(rt: Any) -> Any:
    sc = getattr(rt, "smartcore", None)
    if sc is None:
        raise ValueError("smartcore manager unavailable")
    return sc


@make_ws_cmd("unihome/smartcore_status", pass_rt=True)
async def ws_smartcore_status(hass: HomeAssistant, connection: Any, msg: dict, rt: Any) -> None:
    """Return SmartCore status plus read-only legacy bridge & port probe info."""
    sc = _smartcore_mgr(rt)

    async def _work() -> dict[str, Any]:
        legacy_hap = await sc.hap.async_scan_legacy()
        hamh_installs = await sc.matter.async_scan_hamh()
        port_probe = await sc.matter.async_check_port()
        return {
            **sc.status(),
            "legacy_hap": legacy_hap,
            "hamh_installs": hamh_installs,
            "port_conflict": port_probe,
        }

    await _answer(connection, msg, _work, ((ValueError, "invalid_args"),))


@make_ws_cmd(
    "unihome/smartcore_hap_action",
    {
        vol.Required("action"): vol.In((
            "scan",
            "takeover",
            "rollback",
            "start",
            "stop",
            "create_bridge",
            "qr",
        )),
        vol.Optional("entry_id", default=""): str,
        vol.Optional("source", default="homeassistant_homekit"): vol.In((
            "homeassistant_homekit",
            "homebridge",
        )),
        vol.Optional("homebridge_dir", default=""): str,
        vol.Optional("bridge_name", default="UniHome SmartCore Bridge"): str,
        vol.Optional("port"): vol.Any(int, None),
        vol.Optional("pincode", default=""): str,
    },
    pass_rt=True,
)
async def ws_smartcore_hap_action(hass: HomeAssistant, connection: Any, msg: dict, rt: Any) -> None:
    """Control or migrate the SmartCore HAP bridge."""
    sc = _smartcore_mgr(rt)
    action = str(msg["action"])

    async def _work() -> dict[str, Any]:
        if action == "scan":
            return await sc.hap.async_scan_legacy(msg.get("homebridge_dir") or None)
        if action == "takeover":
            return await sc.hap.async_takeover(
                entry_id=(msg.get("entry_id") or "").strip() or None,
                source=str(msg.get("source") or "homeassistant_homekit"),
                homebridge_dir=(msg.get("homebridge_dir") or "").strip() or None,
                port_override=msg.get("port"),
            )
        if action == "rollback":
            return await sc.hap.async_rollback((msg.get("entry_id") or "").strip() or None)
        if action == "create_bridge":
            return await sc.hap.async_create_bridge(
                bridge_name=str(msg.get("bridge_name") or "UniHome SmartCore Bridge"),
                port=int(msg.get("port") or 21065),
                pincode=str(msg.get("pincode") or ""),
            )
        if action == "start":
            return await sc.hap.async_ensure_started()
        if action == "stop":
            await sc.hap.async_stop()
            return {"ok": True, **sc.hap.status()}
        if action == "qr":
            st = sc.hap.status()
            return {
                "ok": True,
                "setup_uri": st.get("setup_uri", ""),
                "setup_qr_svg": st.get("setup_qr_svg", ""),
            }
        raise ValueError(f"unsupported hap action {action}")

    await _answer(connection, msg, _work, ((ValueError, "invalid_args"),))


@make_ws_cmd(
    "unihome/smartcore_matter_action",
    {
        vol.Required("action"): vol.In((
            "scan_hamh",
            "import_hamh",
            "check_port",
            "start",
            "stop",
            "open_commissioning",
            "revoke_commissioning",
            "remove_fabric",
            "update_filter",
            "qr",
        )),
        vol.Optional("bridge_id", default=""): str,
        vol.Optional("storage_path", default=""): str,
        vol.Optional("port"): vol.Any(int, None),
        vol.Optional("http_port", default=8482): int,
        vol.Optional("timeout_secs", default=300): int,
        vol.Optional("passcode"): vol.Any(int, None),
        vol.Optional("discriminator"): vol.Any(int, None),
        vol.Optional("fabric_index"): vol.Any(int, None),
        vol.Optional("strip_global_ipv6"): vol.Any(bool, None),
        vol.Optional("node_label", default=""): str,
        vol.Optional("filter", default=dict): dict,
    },
    pass_rt=True,
)
async def ws_smartcore_matter_action(hass: HomeAssistant, connection: Any, msg: dict, rt: Any) -> None:
    """Configure, migrate from HAMH, or inspect SmartCore Matter Bridge."""
    sc = _smartcore_mgr(rt)
    action = str(msg["action"])

    async def _work() -> dict[str, Any]:
        extras = [str(msg["storage_path"])] if str(msg.get("storage_path") or "").strip() else ()
        if action == "scan_hamh":
            installs = await sc.matter.async_scan_hamh(extras)
            return {"ok": True, "installs": installs}
        if action == "import_hamh":
            return await sc.matter.async_import_hamh(
                bridge_id=str(msg.get("bridge_id") or "").strip(),
                storage_path=str(msg.get("storage_path") or "").strip(),
            )
        if action == "check_port":
            return await sc.matter.async_check_port(
                port=msg.get("port"),
                http_port=int(msg.get("http_port") or 8482),
                extra_paths=extras,
            )
        if action == "start":
            overrides: dict[str, Any] = {}
            if msg.get("port") is not None:
                overrides["listen_port"] = int(msg["port"])
            if str(msg.get("node_label") or "").strip():
                overrides["node_label"] = str(msg["node_label"]).strip()
            if msg.get("strip_global_ipv6") is not None:
                overrides["strip_global_ipv6"] = bool(msg["strip_global_ipv6"])
            if msg.get("passcode") is not None:
                overrides["passcode"] = int(msg["passcode"])
            if msg.get("discriminator") is not None:
                overrides["discriminator"] = int(msg["discriminator"])
            return await sc.matter.async_start(overrides or None)
        if action == "stop":
            await sc.matter.async_stop()
            return {"ok": True, **sc.matter.status()}
        if action == "open_commissioning":
            return await sc.matter.async_open_commissioning_window(
                timeout_secs=int(msg.get("timeout_secs") or 300),
                passcode=msg.get("passcode"),
                discriminator=msg.get("discriminator"),
            )
        if action == "revoke_commissioning":
            return await sc.matter.async_revoke_commissioning_window()
        if action == "remove_fabric":
            fidx = msg.get("fabric_index")
            if fidx is None:
                raise ValueError("fabric_index is required")
            return await sc.matter.async_remove_fabric(int(fidx))
        if action == "update_filter":
            raw_f = msg.get("filter")
            if not isinstance(raw_f, Mapping):
                raise ValueError("filter must be an object")
            return await sc.matter.async_update_filter(raw_f)
        if action == "qr":
            return {"ok": True, "pairing": sc.matter.status().get("pairing") or {}}
        raise ValueError(f"unsupported matter action {action}")

    await _answer(connection, msg, _work, ((ValueError, "invalid_args"),))


@make_ws_cmd(
    "unihome/smartcore_gemini_action",
    {
        vol.Required("action"): vol.In((
            "status",
            "save",
            "sync_graph",
            "test_fast_intent",
            "command",
        )),
        vol.Optional("config", default=dict): dict,
        vol.Optional("text", default=""): str,
        vol.Optional("lang", default="zh"): str,
    },
    pass_rt=True,
)
async def ws_smartcore_gemini_action(hass: HomeAssistant, connection: Any, msg: dict, rt: Any) -> None:
    """Configure and query the Rust SmartCore Gemini Home semantic hub."""
    sc = _smartcore_mgr(rt)
    action = str(msg["action"])

    async def _work() -> dict[str, Any]:
        if action == "status":
            return {"ok": True, **sc.gemini.status()}
        if action == "save":
            cfg = msg.get("config") or {}
            if not isinstance(cfg, Mapping):
                raise ValueError("config must be a mapping")
            res = await sc.gemini.async_save_config(cfg)
            return {"ok": True, **res}
        if action == "sync_graph":
            return {"ok": True, **(await sc.gemini.async_sync_graph())}
        if action == "test_fast_intent":
            txt = str(msg.get("text") or "").strip()
            if not txt:
                raise ValueError("text is required")
            res = await sc.gemini.async_process_command(
                txt, lang=str(msg.get("lang") or "zh"), skip_llm=True
            )
            return {"ok": True, **res}
        if action == "command":
            txt = str(msg.get("text") or "").strip()
            if not txt:
                raise ValueError("text is required")
            res = await sc.gemini.async_process_command(
                txt, lang=str(msg.get("lang") or "zh"), skip_llm=False
            )
            return {"ok": True, **res}
        raise ValueError(f"unsupported gemini action {action}")

    await _answer(connection, msg, _work, ((ValueError, "invalid_args"),))


SMARTCORE_COMMANDS = (
    ws_smartcore_status,
    ws_smartcore_hap_action,
    ws_smartcore_matter_action,
    ws_smartcore_gemini_action,
)

__all__ = [
    "SMARTCORE_COMMANDS",
    "ws_smartcore_gemini_action",
    "ws_smartcore_hap_action",
    "ws_smartcore_matter_action",
    "ws_smartcore_status",
]
