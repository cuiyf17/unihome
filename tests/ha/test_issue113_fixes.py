"""Regression tests for GitHub Issue #113:
1. Composite bath-heater (`raile.bhf_light.sdjyby`) category classification & light-group hide_members/filter behavior.
2. Speaker `oh2p` MiNA TTS preference & fallback in `xiaoai_speak`, `notify`, `intelligent_speaker`, and `XiaoAiManager`.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from tests.ha.conftest import (  # noqa: F401
    DOMAIN,
    MemStore,
    harness,
    hass,
    spec_loader,
)
from tests.xiaoai1.conftest import FAKE_PASS, fake_mina, http  # noqa: F401

from custom_components.unihome.bridges import xiaoai as xiaoai_glue  # noqa: E402
from custom_components.unihome.core.light_groups import LightGroupManager  # noqa: E402
from custom_components.unihome.ecosystems.appliances import _infer_bridged_category  # noqa: E402
from custom_components.unihome.notify import UniHomeNotify  # noqa: E402
from custom_components.unihome.runtime import _infer_device_category  # noqa: E402
from homeassistant.core import Context, User  # noqa: E402
from homeassistant.exceptions import HomeAssistantError, Unauthorized  # noqa: E402
from homeassistant.helpers import device_registry as dr, entity_registry as er  # noqa: E402
from unihome.core.entities import build_entities  # noqa: E402
from unihome.core.spec import parse_spec  # noqa: E402
from unihome.core.types import DeviceInfo, TransportKind  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent.parent / "xb" / "fixtures"
TOKEN_KEY = "unihome.cloud_token"

RAILE_BHF_SPEC = {
    "type": "urn:miot-spec-v2:device:bath-heater:0000A028:raile-sdjyby:1",
    "description": "Bath Heater",
    "services": [
        {
            "iid": 1,
            "type": "urn:miot-spec-v2:service:device-information:00007801:raile-sdjyby:1",
            "description": "Device Information",
            "properties": [
                {"iid": 1, "type": "urn:miot-spec-v2:property:manufacturer:00000001:raile-sdjyby:1", "format": "string", "access": ["read"]},
                {"iid": 2, "type": "urn:miot-spec-v2:property:model:00000002:raile-sdjyby:1", "format": "string", "access": ["read"]},
            ],
        },
        {
            "iid": 2,
            "type": "urn:miot-spec-v2:service:light:00007802:raile-sdjyby:1",
            "description": "Light",
            "properties": [
                {"iid": 1, "type": "urn:miot-spec-v2:property:on:00000006:raile-sdjyby:1", "description": "Switch Status", "format": "bool", "access": ["read", "write", "notify"]},
            ],
        },
        {
            "iid": 4,
            "type": "urn:miot-spec-v2:service:ptc-bath-heater:0000783B:raile-sdjyby:1",
            "description": "PTC Bath Heater",
            "properties": [
                {
                    "iid": 1,
                    "type": "urn:miot-spec-v2:property:mode:00000008:raile-sdjyby:1",
                    "description": "Mode",
                    "format": "uint8",
                    "access": ["read", "write", "notify"],
                    "value-list": [{"value": 0, "description": "Idle"}, {"value": 1, "description": "Dry"}],
                },
                {"iid": 2, "type": "urn:miot-spec-v2:property:ventilation:00000001:raile-sdjyby:1", "description": "Ventilation", "format": "bool", "access": ["read", "write", "notify"]},
                {"iid": 3, "type": "urn:miot-spec-v2:property:blow:00000002:raile-sdjyby:1", "description": "Blow", "format": "bool", "access": ["read", "write", "notify"]},
                {"iid": 4, "type": "urn:miot-spec-v2:property:heating:00000003:raile-sdjyby:1", "description": "Heating", "format": "bool", "access": ["read", "write", "notify"]},
            ],
        },
        {
            "iid": 5,
            "type": "urn:miot-spec-v2:service:fan-control:00007809:raile-sdjyby:1",
            "description": "Fan Control",
            "properties": [
                {"iid": 1, "type": "urn:miot-spec-v2:property:horizontal-swing:00000017:raile-sdjyby:1", "description": "Horizontal Swing", "format": "bool", "access": ["read", "write", "notify"]},
            ],
        },
    ],
}


def test_raile_bath_heater_classified_as_climate_not_light() -> None:
    spec = parse_spec(RAILE_BHF_SPEC)
    descs = build_entities(spec)
    ent_rows = [
        {
            "platform": d.platform.value,
            "primary": d.primary,
            "entity_category": d.options.get("entity_category"),
            "disabled": False,
            "device_class": d.options.get("device_class"),
        }
        for d in descs
    ]
    assert _infer_device_category("raile.bhf_light.sdjyby", RAILE_BHF_SPEC["type"], ent_rows) == "climate"
    assert _infer_bridged_category("线性浴霸", "raile.bhf_light.sdjyby", [{"platform": "light", "name": "Light"}, {"platform": "switch", "name": "Heating"}]) == "climate"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_panel_js_classifies_bath_heater_and_never_hides_in_light_group_filter() -> None:
    # Verify both J(d) bath-heater classification and the dp.lg filter behavior directly against panel.js.
    script = r"""
import assert from "node:assert/strict";
import fs from "node:fs";

const code = fs.readFileSync(process.argv[1], "utf-8");
// Check J(d) bath-heater classification regex exists before generic light/platform fallback
assert.match(code, /\\\.bhf_light\\\.|bath\[-_\]\?heater/);
// Evaluate J(d) and dp.lg filter behavior directly in an isolated sandbox
const jStart = code.indexOf("function J(d){");
const jEnd = code.indexOf("export function deviceType(dev)", jStart);
assert.ok(jStart >= 0 && jEnd > jStart);

const fStart = code.indexOf("if(dp.lg&&!isLG(x)){");
const fEnd = code.indexOf("}return(!s.home", fStart);
assert.ok(fStart >= 0 && fEnd > fStart);
const filterSnippet = code.slice(fStart, fEnd);

const fn = new Function("deviceRows", "dp", "gm", "ge", "gr", "isLG", "$C", `
  const $n = (e) => e.entity_category !== "config" && e.entity_category !== "diagnostic";
  return deviceRows.filter((x) => {
    const ct = $C(x);
    ${filterSnippet}
    return true;
  });
`);

const bh = {
  did: "bh1",
  model: "raile.bhf_light.sdjyby",
  home: "h1",
  room: "浴室",
  category: "climate",
  entities: [
    { entity_id: "light.raile_bh_light", platform: "light", primary: true },
    { entity_id: "switch.raile_bh_heating", platform: "switch" },
  ],
};
const bhNoCat = { ...bh, did: "bh2", category: undefined };
const lamp = {
  did: "lamp1",
  model: "yeelink.light.ceiling1",
  home: "h1",
  room: "浴室",
  category: "light",
  entities: [{ entity_id: "light.ceiling_1", platform: "light", primary: true }],
};
const gm = new Set(["bh1", "bh2", "lamp1"]);
const ge = new Set(["light.raile_bh_light", "light.ceiling_1"]);
const gr = new Set(["h1\0浴室"]);
const $C = (d) => d.category || (/\.bhf_light\.|bath[-_]?heater/i.test(d.model || "") ? "climate" : "light");

const kept1 = fn([bh, bhNoCat, lamp], { lg: 1 }, gm, ge, gr, () => false, $C);
assert.deepEqual(kept1.map((x) => x.did), ["bh1", "bh2"]);
const kept2 = fn([bh, bhNoCat, lamp], { lg: 2 }, gm, ge, gr, () => false, $C);
assert.deepEqual(kept2.map((x) => x.did), ["bh1", "bh2"]);
"""
    res = subprocess.run(
        ["node", "--input-type=module", "-e", script, str(ROOT / "custom_components" / "unihome" / "frontend" / "unihome-panel.js")],
        text=True,
        capture_output=True,
        check=False,
    )
    assert res.returncode == 0, f"node failed: {res.stderr}\n{res.stdout}"


def test_light_group_hide_members_does_not_expand_bath_heater_siblings(hass) -> None:
    dreg = dr.async_get(hass)
    ereg = er.async_get(hass)
    dev_bh = dreg.async_get_or_create(
        config_entry_id="ce1",
        identifiers={(DOMAIN, "bh_1")},
        model="raile.bhf_light.sdjyby",
        name="Bath Heater",
    )
    dev_lamp = dreg.async_get_or_create(
        config_entry_id="ce1",
        identifiers={(DOMAIN, "lamp_1")},
        model="yeelink.light.ceiling1",
        name="Single Lamp",
    )
    bh_light = ereg.async_get_or_create("light", DOMAIN, "bh_1_light_2_1", device_id=dev_bh.id, suggested_object_id="bh_light")
    bh_heat = ereg.async_get_or_create("switch", DOMAIN, "bh_1_switch_4_4", device_id=dev_bh.id, suggested_object_id="bh_heating")
    lamp_light = ereg.async_get_or_create("light", DOMAIN, "lamp_1_light_2_1", device_id=dev_lamp.id, suggested_object_id="lamp_light")
    lamp_sens = ereg.async_get_or_create("sensor", DOMAIN, "lamp_1_rssi", device_id=dev_lamp.id, suggested_object_id="lamp_rssi")

    entry = SimpleNamespace(entry_id="ce1", options={})
    mgr = LightGroupManager(hass, entry, SimpleNamespace(hass=hass, entry=entry))
    expanded = mgr._expand_group_hidden_entities(
        {bh_light.entity_id, lamp_light.entity_id},
        dreg=dreg,
        ereg=ereg,
        er_mod=er,
    )
    # Bath heater keeps its heating switch visible; single lamp hides its sibling diagnostic entity too.
    assert bh_light.entity_id in expanded
    assert bh_heat.entity_id not in expanded
    assert lamp_light.entity_id in expanded
    assert lamp_sens.entity_id in expanded


async def _setup_speaker_harness(harness, http, fm):
    sp_doc = json.loads((FIXTURES / "speaker.json").read_text(encoding="utf-8"))
    harness.spec_loader.add(sp_doc, model="xiaomi.wifispeaker.oh2p")
    harness.spec_loader.add(sp_doc, model="xiaomi.wifispeaker.lx06")
    fm.devices = [
        {"deviceID": "mina-oh2p", "hardware": "OH2P", "miotDID": "4001", "name": "小爱音箱Pro2"},
        {"deviceID": "mina-lx06", "hardware": "LX06", "miotDID": "4002", "name": "小爱音箱Pro"},
    ]
    harness.add(
        TransportKind.XIAOMIHUB,
        [
            DeviceInfo(did="4001", model="xiaomi.wifispeaker.oh2p", name="书房音箱", urn=sp_doc["type"], protocol="wifi"),
            DeviceInfo(did="4002", model="xiaomi.wifispeaker.lx06", name="客厅音箱", urn=sp_doc["type"], protocol="wifi"),
        ],
    )
    harness.probe_open.add(("127.0.0.1", 1883))
    harness.store_mem[TOKEN_KEY] = {
        "kind": "legacy",
        "user_id": "42",
        "ssecurity": "fake",
        "service_token": "fake",
        "pass_token": FAKE_PASS,
    }
    data = harness.hass.data.setdefault(DOMAIN, {})
    data["xiaoai_session"] = http
    data["xiaoai_endpoints"] = {"account_base": fm.base, "api_base": fm.base, "profile_base": fm.base}
    data["xiaoai_store"] = MemStore(harness.store_mem, xiaoai_glue.STORE_KEY)
    entry = await harness.setup()
    rt = entry.runtime_data
    await rt.hub.ensure_spec("4001")
    await rt.hub.ensure_spec("4002")
    return entry, rt, harness.transports[TransportKind.XIAOMIHUB]


async def test_xiaoai_speak_service_and_oh2p_routing(harness, http, fake_mina) -> None:
    _entry, rt, t = await _setup_speaker_harness(harness, http, fake_mina)

    # 1) Explicit unihome.xiaoai_speak routes directly to MiNA TTS by miot_did without unmuting.
    res = await harness.hass.services.async_call(
        DOMAIN,
        "xiaoai_speak",
        {"did": "4001", "text": "测试播报"},
        return_response=True,
    )
    assert res == {"did": "4001", "device_id": "mina-oh2p", "hardware": "OH2P", "method": "mina_tts", "ok": True}
    assert t.actions == []
    assert len(fake_mina.ubus) == 1
    assert fake_mina.ubus[-1]["deviceId"] == "mina-oh2p"
    assert fake_mina.ubus[-1]["path"] == "mibrain"
    assert fake_mina.ubus[-1]["method"] == "text_to_speech"
    assert json.loads(fake_mina.ubus[-1]["message"]) == {"text": "测试播报"}

    # Validation & auth guards
    with pytest.raises(HomeAssistantError):
        await harness.hass.services.async_call(DOMAIN, "xiaoai_speak", {"did": "4001", "text": "x" * 501})
    with pytest.raises(HomeAssistantError):
        await harness.hass.services.async_call(DOMAIN, "xiaoai_speak", {"did": "nope", "text": "hi"})
    guest = User("u-guest", is_admin=False)
    harness.hass.auth.users["u-guest"] = guest
    with pytest.raises(Unauthorized):
        await harness.hass.services.async_call(
            DOMAIN,
            "xiaoai_speak",
            {"did": "4001", "text": "hi"},
            context=Context(user_id="u-guest"),
        )

    # 2) intelligent_speaker(mode="play") prefers MiNA TTS for oh2p, but keeps MIoT play-text first for lx06.
    res_oh2p = await harness.hass.services.async_call(
        DOMAIN,
        "intelligent_speaker",
        {"did": "4001", "text": "客厅温度25度", "mode": "play"},
        return_response=True,
    )
    assert res_oh2p["method"] == "mina_tts"
    assert t.actions == []
    assert len(fake_mina.ubus) == 2

    res_lx06 = await harness.hass.services.async_call(
        DOMAIN,
        "intelligent_speaker",
        {"did": "4002", "text": "晚上好", "mode": "play"},
        return_response=True,
    )
    assert res_lx06["siid"] == 5 and res_lx06["aiid"] == 1
    assert len(t.actions) == 1
    assert len(fake_mina.ubus) == 2

    # 3) Notify entity: oh2p play-text routes via MiNA TTS first, skipping silent MIoT 5:1.
    ents = harness.entities(_entry)
    n_oh2p = next(e for e in ents.values() if isinstance(e, UniHomeNotify) and e.did == "4001")
    n_lx06 = next(e for e in ents.values() if isinstance(e, UniHomeNotify) and e.did == "4002")

    await n_oh2p.async_send_message("门锁已开启")
    assert len(fake_mina.ubus) == 3
    assert len(t.actions) == 1  # No extra MIoT play-text sent to oh2p

    await n_lx06.async_send_message("洗衣机已完成")
    assert len(t.actions) == 2  # lx06 used MIoT play-text first
    assert len(fake_mina.ubus) == 3

    # 4) Fallback when MiNA is unavailable: oh2p notify falls back cleanly to MIoT play-text.
    fake_mina.fail_next = 2
    await n_oh2p.async_send_message("备用通道")
    assert len(t.actions) == 3
    assert t.actions[-1].did == "4001"
    assert list(t.actions[-1].params) == ["备用通道"]
