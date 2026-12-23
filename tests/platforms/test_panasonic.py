# ruff: noqa: E402, F401, F811, F821, F822
"""Comprehensive tests for Panasonic platform (Mainland China Cloud + Overseas ECHONET Lite & TaiSEIA 101)."""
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
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

import aiohttp

from custom_components.unihome.ecosystems.aqara import platform_options
from custom_components.unihome.ecosystems.lan_brands import (
    LAN_BRANDS,
    async_handle_lan_brands_action,
    async_scan_lan_brands,
    build_lan_brands_summary,
    extract_ha_brand_hints,
)
from custom_components.unihome.ecosystems.panasonic_cloud import panasonic_manager
from unihome.core.bus import PROP, EventBus
from unihome.core.entities import Platform as EntityPlatform, build_entities
from unihome.core.spec import SpecLoader, parse_spec
from unihome.core.types import PropKey, PropValue
from unihome.platforms.panasonic import (
    ALL_PANASONIC_MODELS,
    AUTH_ERROR_CODES,
    CHINA_PROTOCOLS,
    ECHONET_PORT,
    PANASONIC_MANUFACTURER_CODE,
    PSMARTCLOUD_CERT_SHA256,
    TAISEIA_PORT,
    EchonetDiscoveryInfo,
    PanasonicChinaCloudTransport,
    PanasonicChinaCredentials,
    PanasonicChinaSession,
    PanasonicCloudDeviceConfig,
    PanasonicLanConfig,
    PanasonicLanTransport,
    TaiseiaClient,
    TaiseiaDiscoveryInfo,
    async_discover_echonet,
    async_discover_panasonic,
    async_discover_taiseia,
    decode_eoj_state,
    decode_frame,
    decode_taiseia_state,
    detect_device_subtype,
    encode_eoj_command,
    encode_frame,
    encode_taiseia_commands,
    entry_platform_options,
    filter_invalid_sentinels,
    make_did,
    make_pdu,
    parse_all_states,
    parse_pdu_hex,
    probe_panasonic_lan,
    resolve_protocol,
    spec_doc_for,
    triple_md5_password,
)
from unihome.platforms.panasonic.echonet import (
    DEOJ_NODE_PROFILE,
    ESV_GET,
    ESV_GET_RES,
    ESV_SET_RES,
    ESV_SETC,
)
from unihome.platforms.registry import default_registry
_load_split_part('_test_panasonic_part_1', globals())
_load_split_part('_test_panasonic_part_2', globals())


def test_ecosystems_view_renders_panasonic_zh_and_en() -> None:
    js = f"""
import {{ renderEcosystems }} from '{_ECO_VIEW.as_uri()}';
const payload = {{
  data: {{
    counts: {{ lan_brands: 1 }},
    lan_brands: {{
      total_configured: 1,
      brands: {{ panasonic: {{ devices: [{{ host: "10.0.0.61", port: 3610, name: "Living AC" }}] }} }},
      discovered: [
        {{ brand: "panasonic", host: "10.0.0.62", port: 57223, name: "CZ-T006", ready_zero_key: true, configured: false }}
      ],
      ha_hints: []
    }},
    panasonic_account: {{
      logged_in: true,
      account_hint: "138****00",
      cloud_devices: [{{ device_id: "AA_0820_01", name: "Yuba", subtype: "YUBA_54BA1C" }}]
    }},
    esphome: {{ enabled: false, nodes: [] }},
    protocols: {{}},
    appliances: [],
    cameras: []
  }},
  busy: new Set(),
  icon: (n) => `<i data-icon="${{n}}"></i>`,
  lang: "__LANG__",
  draft: {{ lb_brand: "panasonic", lb_host: "10.0.0.61" }},
}};
console.log(renderEcosystems(payload));
"""
    for lang, needle in (("zh", "松下智能家电（中国大陆云端"), ("en", "Panasonic Smart China Cloud")):
        out = subprocess.run(
            ["node", "--input-type=module", "-e", js.replace("__LANG__", lang)],
            check=True,
            capture_output=True,
            text=True,
        )
        assert needle in out.stdout
        assert 'data-fn="panasonic_login"' in out.stdout
        assert "10.0.0.61" in out.stdout


def test_panasonic_cloud_converter_all_models_roundtrip() -> None:
    from unihome.core.types import DeviceInfo, PropKey, PropValue
    from unihome.platforms.panasonic.converter import (
        CONVERTERS,
        MODEL_AC_CLOUD,
        MODEL_DRYER_CLOUD,
        MODEL_ERV_CLOUD,
        MODEL_FRIDGE_CLOUD,
        MODEL_HUMIDIFIER_CLOUD,
        MODEL_KNOB_CLOUD,
        MODEL_PURIFIER_CLOUD,
        MODEL_WASHER_CLOUD,
        MODEL_YUBA_CLOUD,
    )

    def _pvs(model: str, payload: dict, *, subtype: str = "") -> dict[tuple[int, int], object]:
        dev = DeviceInfo(did=f"panasonic:{model}", model=model, name=model, extra={"subtype": subtype})
        pvs, _ = CONVERTERS[model].decode(payload, device=dev)
        return {(pv.key.siid, pv.key.piid): pv.value for pv in pvs}

    def _enc(model: str, kv: dict[tuple[int, int], object], *, subtype: str = "") -> dict:
        dev = DeviceInfo(did=f"panasonic:{model}", model=model, name=model, extra={"subtype": subtype})
        vals = [PropValue(PropKey(dev.did, s, p), v) for (s, p), v in kv.items()]
        return CONVERTERS[model].encode_set(dev.did, vals, device=dev)

    # AC split & ducted (including windSet)
    assert _pvs(MODEL_AC_CLOUD, {"runStatus": 48, "runMode": 67, "setTemperature": 47, "windSet": 52, "inhaleTemperature": 50, "outsideTemperature": 16, "insideHumidity": 55, "nanoe": 1}, subtype="AC_SPLIT_0900") == {
        (2, 1): True, (2, 2): 4, (2, 3): 23.5, (3, 1): 3, (4, 1): 25.0, (4, 3): 8.0, (4, 2): 55.0, (5, 1): True,
    }
    assert _enc(MODEL_AC_CLOUD, {(2, 1): False, (2, 2): 4, (2, 3): 23.5, (3, 1): 3, (5, 1): True}, subtype="AC_SPLIT_0900") == {
        "runStatus": 49, "runMode": 67, "setTemperature": 47, "windSet": 52, "nanoe": 1,
    }
    assert _pvs(MODEL_AC_CLOUD, {"runStatus": 1, "runMode": 3, "setTemperature": 52, "windSet": 10}, subtype="AC_DUCTED_0900") == {
        (2, 1): True, (2, 2): 1, (2, 3): 26.0, (3, 1): 0,
    }
    assert _enc(MODEL_AC_CLOUD, {(2, 1): True, (2, 2): 1, (2, 3): 26.0, (3, 1): 0}, subtype="AC_DUCTED_0900") == {
        "runStatus": 1, "runMode": 3, "setTemperature": 52, "windSet": 10,
    }

    # ERV & Purifier
    assert _pvs(MODEL_ERV_CLOUD, {"runSta": 1, "airVo": 3, "runM": 2, "raPMC": 18, "raHumC": 48.5, "raTeC": 22.0}) == {
        (2, 1): True, (2, 2): 3, (2, 3): 2, (4, 1): 18, (4, 2): 48.5, (4, 3): 22.0,
    }
    assert _enc(MODEL_ERV_CLOUD, {(2, 1): True, (2, 2): 4, (2, 3): 1}) == {"runSta": 1, "airVo": 4, "runM": 1}
    assert _pvs(MODEL_PURIFIER_CLOUD, {"runningStatus": 1, "airVolume": 2, "runningMode": 5, "PM25Cur": 12}) == {
        (2, 1): True, (2, 2): 2, (2, 3): 5, (4, 1): 12,
    }

    # Humidifier
    assert _pvs(MODEL_HUMIDIFIER_CLOUD, {"runSta": 1, "humidSet": 4, "windVoSet": 3, "raHumC": 51}) == {
        (2, 1): True, (2, 2): 50, (2, 3): 3, (4, 1): 51.0,
    }
    assert _enc(MODEL_HUMIDIFIER_CLOUD, {(2, 1): True, (2, 2): 55, (2, 3): 2}) == {"runSta": 1, "humidSet": 5, "windVoSet": 2}

    # Fridge
    assert _pvs(MODEL_FRIDGE_CLOUD, {"PCTempSet": 4, "FCTempSet": -18, "PCTempCur": 5, "FCTempCur": -17}) == {
        (2, 1): 4.0, (2, 2): -18.0, (2, 3): 5.0, (2, 4): -17.0,
    }
    assert _enc(MODEL_FRIDGE_CLOUD, {(2, 1): 3.0, (2, 2): -20.0}) == {"PCTempSet": 3, "FCTempSet": -20}

    # Yuba (default & YUBA_54BA1C)
    assert _pvs(MODEL_YUBA_CLOUD, {"runM": 32, "warmTempset": 36, "lightSet": 1}) == {
        (2, 1): False, (2, 2): 32, (2, 3): 36.0, (3, 1): True,
    }
    assert _enc(MODEL_YUBA_CLOUD, {(2, 1): True, (2, 3): 38, (3, 1): False}, subtype="YUBA_54BA1C") == {
        "runM": 37, "warmTempset": 38, "lightSet": 0,
    }
    assert _enc(MODEL_YUBA_CLOUD, {(2, 1): False, (2, 2): 38}) == {"runM": 38}

    # Washer, Dryer, Knob
    assert _pvs(MODEL_WASHER_CLOUD, {"powerStatus": 1, "runingStage": 2, "remainTimeInMin": 45}) == {
        (2, 1): True, (2, 2): 2, (2, 3): 45,
    }
    assert _enc(MODEL_DRYER_CLOUD, {(2, 1): False}) == {"powerStatus": 0}
    assert _pvs(MODEL_KNOB_CLOUD, {"findStatus": 1, "electricity": 88}) == {(2, 1): True, (2, 2): 88}
    assert _enc(MODEL_KNOB_CLOUD, {(2, 1): True}) == {"findStatus": 1}

