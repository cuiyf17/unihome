"""Regression tests for Round 3 slice R3_uh_fe_i18n and Hassbian 33590#367 Haier dishwasher."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

from unihome.core.entities import Platform, build_entities
from unihome.core.spec import parse_spec
from unihome.platforms.haier.profiles import profile_from_digital_model, profile_spec_doc

ROOT = Path(__file__).resolve().parents[2]
CC = ROOT / "custom_components" / "unihome"
FE = CC / "frontend"
SHIM = Path(__file__).resolve().parent / "dom_shim.mjs"


def _run_node(script: str) -> None:
    r = subprocess.run(
        ["node", "--import", str(SHIM), "--input-type=module", "-e", script, str(FE)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stderr + r.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_r3_frontend_security_lifecycle_webrtc_and_dishwasher() -> None:
    """Covers R3[73, 76, 77, 78, 95, 105] and Hassbian 33590#367 dishwasher card/dialog toggle."""
    script = r"""
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";

const fe = process.argv[1];
const { UniHomePanel } = await import(pathToFileURL(`${fe}/unihome-panel.js`).href);
const devMod = await import(pathToFileURL(`${fe}/device-view.js`).href);
const ecoMod = await import(pathToFileURL(`${fe}/ecosystems-view.js`).href);
const rootMod = await import(pathToFileURL(`${fe}/root-view.js`).href);
const cusMod = await import(pathToFileURL(`${fe}/customizes-view.js`).href);
const vuMod = await import(pathToFileURL(`${fe}/view-utils.js`).href);

// 1. R3[73]: disconnectedCallback / _dc / isConnected guards prevent detached rAF & render
{
  let rafCount = 0;
  const origRaf = globalThis.requestAnimationFrame;
  globalThis.requestAnimationFrame = () => ++rafCount;
  try {
    const p = new UniHomePanel();
    p.isConnected = true;
    p.connectedCallback();
    const afterConnectRaf = rafCount;
    assert.ok(afterConnectRaf >= 1);
    p.disconnectedCallback();
    assert.equal(p._dc, true);
    p.isConnected = false;
    p._render(1);
    p._renderDlg(1);
    p._paint();
    p._paintDlg();
    assert.equal(rafCount, afterConnectRaf, "detached panel must not schedule rAF");
  } finally {
    globalThis.requestAnimationFrame = origRaf;
  }

  // ecosystems-view.js startXmQrPoll stops if panel disconnects while ecoWs is in flight
  let pollResolve;
  let ecoRenderCalls = 0;
  const ecoDraft = { vid_xm_open: true };
  const ecoPanel = {
    isConnected: true,
    _dc: false,
    _zh: true,
    _s: {
      eco: { video: { sources: [], engine: {}, xiaomi_auth: {} }, cameras: [] },
      lazyDraft: { ecosystems: ecoDraft },
    },
    _busy: new Set(),
    _effLang: () => "zh-Hans",
    _ws: (_cmd, body) => {
      if (body.action === "xm_qr_start") {
        return Promise.resolve({
          ok: true,
          login_id: "lid_1",
          qr_image_url: "data:image/png;base64,AAAA",
          login_url: "https://account.xiaomi.com/qr",
          expires_in: 120,
        });
      }
      return new Promise((res) => { pollResolve = res; });
    },
    _render: () => { ecoRenderCalls++; },
    _toast: () => {},
  };
  await ecoMod.handleAction({ fn: "vid_xm_qr", panel: ecoPanel, WS: { ECOSYSTEM_ACTION: "unihome/ecosystem_action" } });
  assert.ok(ecoPanel._xmQrTimer);
  const origSetInterval = globalThis.setInterval;
  const origClearInterval = globalThis.clearInterval;
  // Trigger one interval tick directly via fake timers or wait? Wait 2.6s is slow; verify via interval callback capture
  clearInterval(ecoPanel._xmQrTimer);
  let capturedCb = null;
  let cleared = false;
  globalThis.setInterval = (cb) => { capturedCb = cb; return 99; };
  globalThis.clearInterval = (id) => { if (id === 99) cleared = true; };
  try {
    await ecoMod.handleAction({ fn: "vid_xm_qr", panel: ecoPanel, WS: { ECOSYSTEM_ACTION: "unihome/ecosystem_action" } });
    assert.equal(typeof capturedCb, "function");
    const tickProm = capturedCb();
    ecoPanel._dc = true;
    ecoPanel.isConnected = false;
    const rendersBefore = ecoRenderCalls;
    pollResolve({ status: "pending", expires_in: 55 });
    await tickProm;
    assert.equal(cleared, true, "xm_qr_poll must clearInterval after panel disconnects");
    assert.equal(ecoRenderCalls, rendersBefore, "xm_qr_poll must not re-render detached panel");
    assert.notEqual(ecoDraft.xm_expires_in, 55, "xm_qr_poll must not mutate draft after panel disconnects");
  } finally {
    globalThis.setInterval = origSetInterval;
    globalThis.clearInterval = origClearInterval;
  }
}

// 2. R3[76]: ecosystems-view.js devRow escapes dv.brand / dv.domain
{
  const ecoHtml = ecoMod.renderEcosystems({
    data: {
      protocols: {
        homekit: {
          enabled: true,
          devices: [{ name: "Lamp", brand: '<img src=x onerror=alert(1)>', domain: "homekit", model: "M1", entity_count: 2 }],
        },
      },
      counts: {},
    },
    busy: new Set(),
    icon: () => "",
    lang: "en",
    draft: {},
    ecoTab: "protocols",
    panel: { shadowRoot: { querySelector: () => null } },
  });
  assert.ok(!ecoHtml.includes("<img src=x onerror=alert(1)>"));
  assert.ok(ecoHtml.includes("&lt;img src=x onerror=alert(1)&gt;"));
}

// 3. R3[77]: Safe URL/QR allowlist across view-utils, root-view, ecosystems-view, device-view
{
  assert.equal(vuMod.safeHrefUrl("javascript:alert(1)"), "");
  assert.equal(vuMod.safeHrefUrl("vbscript:msgbox(1)"), "");
  assert.equal(vuMod.safeHrefUrl("data:text/html,<script>alert(1)</script>"), "");
  assert.equal(vuMod.safeHrefUrl("https://account.xiaomi.com/qr"), "https://account.xiaomi.com/qr");
  assert.equal(vuMod.safeImgSrc("javascript:alert(1)"), "");
  assert.equal(vuMod.safeImgSrc("//evil.example/a.png"), "");
  assert.equal(vuMod.safeImgSrc("/api/camera_proxy/camera.1"), "/api/camera_proxy/camera.1");
  assert.equal(vuMod.safeImgSrc("data:image/png;base64,AAAA"), "data:image/png;base64,AAAA");
  assert.equal(vuMod.safeImgSrc("data:text/html,xss"), "");

  const cloudHtml = rootMod.renderCloud({
    t: {
      cloud_status: "Status", logged_in: "In", not_logged_in: "Out", cloud_user: "User",
      cloud_region: "Reg", cloud_devices: "Devs", cloud_last_sync: "Sync", cloud_fills: "",
      cloud_relogin: "Relogin", cloud_login: "Login", cloud_oauth: "OAuth",
      cloud_open_link: "Open", cloud_scan: "Scan", cloud_waiting: "Wait", cancel: "Cancel",
      ago_s: "s", ago_m: "m", ago_h: "h", never: "Never", error: "Err",
      nav_import: "Import", state_connected: "OK",
    },
    s: {
      cloud: { state: "pending", method: "qr", url: "javascript:alert(1)", qr_image_url: "javascript:alert(2)", expires_in: 60, t0: Date.now() },
      status: { cloud: {} },
    },
    busy: false, opt: () => "", icon: () => "<svg/>", zh: false, panel: { shadowRoot: { querySelector: () => null } },
  });
  assert.ok(!cloudHtml.includes("javascript:alert"));

  let openedUrl = null;
  const origOpen = globalThis.open;
  globalThis.open = (u) => { openedUrl = u; return { closed: false, location: { replace(x) { openedUrl = x; } }, close() {} }; };
  try {
    await rootMod.handleRootAction({
      a: "cloud_start", ds: { method: "oauth" },
      panel: {
        _s: { status: { cloud: { region: "cn" } } },
        _busy: new Set(), _withBusy: (_k, fn) => fn(),
        _ws: async () => ({ flow_id: "f1", url: "javascript:alert(1)" }),
        _render: () => {}, _pc: () => {}, t: {},
      },
      WS: { CLOUD_START: "unihome/cloud_start" },
    });
    assert.equal(openedUrl, null, "root-view cloud_start must not window.open javascript: URL");

    const ecoPopupPanel = {
      _s: { eco: { lan_brands: {}, appliances: [], cameras: [], counts: {} }, lazyDraft: { ecosystems: {} } },
      _busy: new Set(), _effLang: () => "en", _render: () => {},
      _ws: async () => ({ ok: true, authorize_url: "javascript:alert(1)" }),
    };
    await ecoMod.handleAction({ fn: "hc_oauth_start", panel: ecoPopupPanel, WS: { ECOSYSTEM_ACTION: "unihome/ecosystem_action" } });
    assert.ok(!ecoPopupPanel._s.lazyDraft.ecosystems.hc_oauth_url);
    assert.equal(openedUrl, "about:blank");
  } finally {
    globalThis.open = origOpen;
  }

  const camHtml = devMod.renderDeviceDialog({
    dev: { did: "cam1", name: "Cam", online: true, entities: [{ entity_id: "camera.c1", platform: "camera", primary: true }] },
    panel: {
      _entState: () => ({ state: "idle", attributes: { entity_picture: 'javascript:alert(1)' } }),
      _pathLabel: (x) => x,
    },
    icon: () => "", sparkline: () => "", localityOf: () => "local", deviceType: () => "camera",
    deviceIcon: () => "camera-outline", KIND_ICONS: {}, lang: "en", tab: "control", draft: { cam_ts: "1" }, busy: new Set(),
  });
  assert.ok(!camHtml.includes("javascript:alert(1)"));
}

// 4. R3[78]: Slider min/max/step/unit XSS sanitization in view-utils, device-view, and unihome-panel
{
  const badSlider = vuMod.rangeSlider({ min: '30" onfocus="alert(1)', max: '75" onclick="alert(2)', step: '1" onmouseover="alert(3)', value: 40, pct: 20, unit: '°C', mode: "wh_temp" });
  assert.ok(!badSlider.includes("onfocus="));
  assert.ok(!badSlider.includes("onclick="));
  assert.ok(!badSlider.includes("onmouseover="));
  assert.ok(badSlider.includes('min="0" max="100" step="1"'));

  const whDlg = devMod.renderDeviceDialog({
    dev: { did: "wh1", name: "WH", online: true, entities: [{ entity_id: "water_heater.w1", platform: "water_heater", primary: true }] },
    panel: {
      _entState: () => ({
        state: "electric",
        attributes: { min_temp: '30" onfocus="alert(1)', max_temp: '75" x="', target_temp_step: '1" y="', temperature: 50 },
      }),
      _pathLabel: (x) => x,
    },
    icon: () => "", sparkline: () => "", localityOf: () => "local", deviceType: () => "water_heater",
    deviceIcon: () => "water-boiler", KIND_ICONS: {}, lang: "en", tab: "control", draft: {}, busy: new Set(),
  });
  assert.ok(!whDlg.includes("onfocus="));

  const p = new UniHomePanel();
  p._hass = {
    locale: { language: "en" },
    states: {
      "water_heater.w1": {
        state: "electric",
        attributes: { min_temp: '30" onfocus="alert(1)', max_temp: '75" x="', target_temp_step: '1" y="', temperature: 50 },
      },
    },
  };
  const cardHtml = p._devCard({
    did: "wh1", name: "WH", online: true,
    entities: [{ entity_id: "water_heater.w1", platform: "water_heater", primary: true }],
  });
  assert.ok(!cardHtml.includes("onfocus="));
}

// 5. R3[95]: Panel-scoped WebRTC tracking prevents panelA from closing panelB's stream
{
  const origRtc = globalThis.RTCPeerConnection;
  const origMedia = globalThis.MediaStream;
  const peers = [];
  globalThis.MediaStream = class { constructor() { this._t = []; } getTracks() { return this._t; } addTrack(t) { this._t.push(t); } };
  globalThis.RTCPeerConnection = class {
    constructor() { this.closed = false; this.iceConnectionState = "new"; this.connectionState = "new"; peers.push(this); }
    addTransceiver() { return { receiver: {} }; }
    async createOffer() { return { type: "offer", sdp: "v=0" }; }
    async setLocalDescription() {}
    close() { this.closed = true; }
  };
  try {
    const mkPanel = () => ({
      _effLang: () => "en",
      _ws: async () => ({ configuration: { iceServers: [] } }),
      _hass: { states: { "camera.c1": { state: "idle", attributes: {} } }, connection: { subscribeMessage: async () => () => {} } },
    });
    const panelA = mkPanel();
    const panelB = mkPanel();
    const vidA = { isConnected: true, srcObject: null, play: async () => {} };
    const vidB = { isConnected: true, srcObject: null, play: async () => {} };
    await vuMod.startHaWebRtc(panelA, "camera.c1", () => vidA, () => {}, "dlg:camera.c1");
    await vuMod.startHaWebRtc(panelB, "camera.c1", () => vidB, () => {}, "dlg:camera.c1");
    assert.equal(peers.length, 2);
    panelA._stopRtc();
    assert.equal(peers[0].closed, true, "panelA._stopRtc must close panelA stream");
    assert.equal(peers[1].closed, false, "panelA._stopRtc must NOT close panelB stream");
    panelB._stopRtc();
    assert.equal(peers[1].closed, true);
  } finally {
    globalThis.RTCPeerConnection = origRtc;
    globalThis.MediaStream = origMedia;
  }
}

// 6. R3[105]: customizes-view.js prototype-pollution guard
{
  let savedPayload = null;
  const basePanel = (draft) => ({
    _s: {
      customizes: { user: { "existing.model": { chunk_properties: 1 } }, loaded_models: [] },
      lazyDraft: { customizes: draft },
    },
    _busy: new Set(),
    _ws: async (cmd, payload) => {
      if (cmd === "unihome/customizes_set") savedPayload = payload;
      return { user: savedPayload?.customizes || {}, loaded_models: [] };
    },
    _render: () => {},
    _toast: () => {},
    t: { saved: "Saved" },
  });

  await assert.rejects(
    () => cusMod.handleAction({
      fn: "save", ds: {},
      panel: basePanel({ model: "__proto__", exclude: "a" }),
      WS: { CUSTOMIZES_SET: "unihome/customizes_set", CUSTOMIZES_GET: "unihome/customizes_get" },
    }),
    /invalid model key/i,
  );
  assert.equal(({}).polluted, undefined);

  await cusMod.handleAction({
    fn: "save", ds: {},
    panel: basePanel({ model: "yeelink.light.ceiling1", extra: '{"__proto__":{"polluted":true},"nested":{"constructor":"bad","ok":1},"chunk_properties":2}' }),
    WS: { CUSTOMIZES_SET: "unihome/customizes_set", CUSTOMIZES_GET: "unihome/customizes_get" },
  });
  assert.equal(({}).polluted, undefined);
  const rule = savedPayload.customizes["yeelink.light.ceiling1"];
  assert.equal(Object.getPrototypeOf(rule), Object.prototype);
  assert.equal(rule.polluted, undefined);
  assert.equal(rule.chunk_properties, 2);
  assert.equal(Object.hasOwn(rule.nested, "constructor"), false);
  assert.equal(rule.nested.ok, 1);
}

// 7. Hassbian 33590#367: Haier dishwasher picks writable switch entity, not status sensor
{
  const p = new UniHomePanel();
  p._hass = {
    locale: { language: "zh-Hans" },
    states: {
      "sensor.haier_dw_status": { state: "待机", attributes: {} },
      "switch.haier_dw_power": { state: "off", attributes: {} },
      "select.haier_dw_prog": { state: "智能洗", attributes: { options: ["智能洗", "节能洗"] } },
      "button.haier_dw_stop_alarm": { state: "unknown", attributes: {} },
    },
  };
  const dwDev = {
    did: "haier:aabbccddeeff",
    name: "海尔洗碗机",
    model: "haier-ddeeff",
    category: "dishwasher",
    urn: "urn:miot-spec-v2:device:dishwasher:0000A034:haier-ddeeff:1",
    online: true,
    entities: [
      { key: "mach_mode", name: "工作状态", platform: "sensor", entity_id: "sensor.haier_dw_status", primary: true },
      { key: "child_lock", name: "童锁", platform: "switch", entity_id: "switch.haier_dw_lock" },
      { key: "on_off_status", name: "电源开关", platform: "switch", entity_id: "switch.haier_dw_power" },
      { key: "running_mode_sel", name: "洗涤程序选择", platform: "select", entity_id: "select.haier_dw_prog" },
      { key: "stop_current_alarm", name: "洗碗机停止报警", platform: "button", entity_id: "button.haier_dw_stop_alarm" },
    ],
  };
  const card = p._devCard(dwDev);
  assert.ok(card.includes('data-domain="switch"'), `card must bind switch domain: ${card}`);
  assert.ok(card.includes('data-eid="switch.haier_dw_power"'), `card must bind power switch: ${card}`);
  assert.ok(!card.includes('data-eid="sensor.haier_dw_status"'), `card must NOT bind sensor: ${card}`);

  const dlg = devMod.renderDeviceDialog({
    dev: dwDev,
    panel: p,
    icon: () => "",
    sparkline: () => "",
    localityOf: () => "cloud",
    deviceType: () => "other",
    deviceIcon: () => "washing-machine",
    KIND_ICONS: {},
    lang: "zh-Hans",
    tab: "control",
    draft: {},
    busy: new Set(),
  });
  assert.ok(dlg.includes('data-a="svc" data-domain="switch" data-svc="turn_on" data-eid="switch.haier_dw_power"'));
}

console.log("R3_FE_OK");
"""
    _run_node(script)


def test_r3_haier_dishwasher_power_and_unreadable_list_attrs() -> None:
    """Haier dishwasher powerStatus maps to MIoT :on: (primary switch) & unreadable/unwritable LIST skipped."""
    prof = profile_from_digital_model(
        "EYBW15266K-ALT",
        "海尔洗碗机",
        [
            {
                "name": "machMode",
                "desc": "工作状态",
                "readable": True,
                "writable": False,
                "valueRange": {"type": "LIST", "dataList": [{"data": "1", "desc": "待机"}, {"data": "2", "desc": "运行"}]},
            },
            {
                "name": "powerStatus",
                "desc": "电源开关",
                "readable": True,
                "writable": True,
                "valueRange": {"type": "LIST", "dataList": [{"data": "true"}, {"data": "false"}]},
            },
            {
                "name": "deadCmd",
                "desc": "无效占位",
                "readable": False,
                "writable": False,
                "valueRange": {"type": "LIST", "dataList": [{"data": "0", "desc": "无"}]},
            },
            {
                "name": "queryBigData",
                "desc": "洗碗机查询大数据",
                "readable": False,
                "writable": True,
                "valueRange": {"type": "LIST", "dataList": [{"data": "true"}]},
            },
            {
                "name": "stopCurrentAlarm",
                "desc": "洗碗机停止报警",
                "readable": False,
                "writable": True,
                "valueRange": {"type": "LIST", "dataList": [{"data": "true"}]},
            },
        ],
    )
    assert prof.category == "dishwasher"
    assert all(a.cloud_key != "deadCmd" for a in prof.attrs)
    ents = build_entities(parse_spec(profile_spec_doc(prof)), prof.model, hide_non_standard=True)
    prim = [e for e in ents if e.primary]
    assert len(prim) == 1
    assert prim[0].platform is Platform.SWITCH
    assert "电源开关" in prim[0].name
    btns = [e.name for e in ents if e.platform is Platform.BUTTON]
    assert any("洗碗机查询大数据" in n for n in btns)
    assert any("洗碗机停止报警" in n for n in btns)


def test_r3_strings_and_all_13_translations_complete() -> None:
    """R3[55, 56, 60, 99, 102]: router_wan entities, options.error, and full non-en/zh translations."""
    strings = json.loads((CC / "strings.json").read_text(encoding="utf-8"))
    assert {"invalid_port", "invalid_protocol", "invalid_name", "invalid_url", "invalid_model"} <= set(strings["options"]["error"])
    assert "router_wan_status" in strings["entity"]["binary_sensor"]
    assert {
        "router_wan_external_ip",
        "router_wan_uptime",
        "router_wan_bytes_received",
        "router_wan_bytes_sent",
    } <= set(strings["entity"]["sensor"])
    assert "code_or_url" in strings["config"]["step"]["reauth_confirm"]["data"]
    reauth_oauth = strings["config"]["step"]["reauth_oauth"]
    assert "code_or_url" in reauth_oauth["data"]
    assert "{url}" in reauth_oauth["description"]
    assert "{qr}" not in reauth_oauth["description"]

    def flat(d, p=""):
        out = {}
        for k, v in d.items():
            kp = f"{p}.{k}" if p else k
            if isinstance(v, dict):
                out.update(flat(v, kp))
            else:
                out[kp] = v
        return out

    en_flat = flat(strings)
    for fp in sorted((CC / "translations").glob("*.json")):
        if fp.stem == "en":
            continue
        tr = json.loads(fp.read_text(encoding="utf-8"))
        tr_flat = flat(tr)
        same_long = [
            k
            for k, v in en_flat.items()
            if len(v) > 15 and k != "entity.conversation.smartcore_gemini.name" and tr_flat.get(k) == v
        ]
        assert not same_long, f"{fp.name} still has untranslated English strings: {same_long}"
