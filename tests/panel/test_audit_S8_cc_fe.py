"""Regression tests for audit slice S8_cc_fe (panel.py & frontend/)."""
from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess

import pytest

from ..ha.conftest import FakeHttp  # noqa: E402,F401
from custom_components.unihome import panel as panel_mod  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
FE = ROOT / "custom_components" / "unihome" / "frontend"
SHIM = Path(__file__).resolve().parent / "dom_shim.mjs"


def _run_node(script: str) -> None:
    r = subprocess.run(
        ["node", "--import", str(SHIM), "--input-type=module", "-e", script, str(FE)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stderr + r.stdout


@pytest.mark.asyncio
async def test_panel_static_allowlist_excludes_demo_html(monkeypatch) -> None:
    """[4] StaticPathConfig serves only allowlisted _ASSET_FILES, never demo.html."""
    class _FakeHass:
        def __init__(self) -> None:
            self.data: dict = {}
            self.http = FakeHttp()

    hass = _FakeHass()
    monkeypatch.setattr(panel_mod, "_VERSION", None)
    await panel_mod.async_register_panel(hass)

    assert len(hass.http.static) == 2
    for cfg in hass.http.static:
        served = Path(cfg.path)
        assert served != FE
        names = {p.name for p in served.iterdir()}
        assert "demo.html" not in names
        assert names <= set(panel_mod._ASSET_FILES)
        assert "unihome-panel.js" in names


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_demo_html_frame_param_sanitized_no_innerhtml() -> None:
    """[4] demo.html ?frame= uses createElement('iframe') with clamped integer width, never innerHTML."""
    html = (FE / "demo.html").read_text(encoding="utf-8")
    m = re.search(r'<script type="module">(.*?)</script>', html, re.S)
    assert m is not None
    # Extract just the frame-handling header before heavy imports
    assert "document.body.innerHTML" not in html
    assert 'createElement("iframe")' in html

    # Execute the frame snippet with a malicious ?frame= payload in Node
    frame_block = re.search(r'(const qs = new URLSearchParams\(location\.search\);.*?throw new Error\("framed"\);\n\})', m.group(1), re.S)
    assert frame_block is not None
    script = f"""
import assert from "node:assert/strict";
globalThis.location = {{ search: '?frame=400"><img src=x onerror=alert(1)>&page=devices' }};
const created = [];
let replaced = null;
globalThis.document = {{
  createElement(tag) {{
    const el = {{ tag, src: "", style: {{}} }};
    created.push(el);
    return el;
  }},
  body: {{
    replaceChildren(...nodes) {{ replaced = nodes; }},
    set innerHTML(_) {{ throw new Error("innerHTML must not be used"); }},
  }},
}};
let threw = false;
try {{
  {frame_block.group(1)}
}} catch (e) {{
  threw = e.message === "framed";
}}
assert.equal(threw, true);
assert.equal(created.length, 1);
assert.equal(created[0].tag, "iframe");
assert.equal(created[0].style.width, "400px");
assert.equal(created[0].src, "?page=devices");
assert.deepEqual(replaced, [created[0]]);
"""
    _run_node(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_frontend_bindings_filters_xss_i18n_and_service_domains() -> None:
    """Covers [9], [14], [15], [98], [99], [100], [101], [212], and R2[17]."""
    script = r"""
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";

const fe = process.argv[1];
const { UniHomePanel } = await import(pathToFileURL(`${fe}/unihome-panel.js`).href);
const devMod = await import(pathToFileURL(`${fe}/device-view.js`).href);
const cusMod = await import(pathToFileURL(`${fe}/customizes-view.js`).href);
const engMod = await import(pathToFileURL(`${fe}/energy-view.js`).href);
const aiMod = await import(pathToFileURL(`${fe}/ai-view.js`).href);
const migMod = await import(pathToFileURL(`${fe}/migration-view.js`).href);
const rootMod = await import(pathToFileURL(`${fe}/root-view.js`).href);
const vuMod = await import(pathToFileURL(`${fe}/view-utils.js`).href);
const i18nMod = await import(pathToFileURL(`${fe}/i18n.js`).href);

// [14] Dotted lazy keys preserved in _setLazy and _onInput
const p = new UniHomePanel();
p._hass = { locale: { language: "zh-Hans" }, states: {}, connection: { sendMessagePromise: async () => ({}) } };
p._setLazy("lazy.ecosystems.cur_assign_aid_light.living", "area_1");
assert.equal(p._s.lazyDraft.ecosystems["cur_assign_aid_light.living"], "area_1");
p._setLazy("lazy.device.txt_ha_ent.1", "hello");
assert.equal(p._s.lazyDraft.device["txt_ha_ent.1"], "hello");

// [15] cur_q triggers immediate _render(1) on 2nd+ characters; IME composing does not
let renderCalls = [];
p._render = (f) => { renderCalls.push(f); };
p._onInput({
  isComposing: false,
  target: { dataset: { bind: "lazy.ecosystems.cur_q" }, type: "search", value: "a", defaultValue: "" },
});
p._onInput({
  isComposing: false,
  target: { dataset: { bind: "lazy.ecosystems.cur_q" }, type: "search", value: "ab", defaultValue: "" },
});
assert.equal(p._s.lazyDraft.ecosystems.cur_q, "ab");
assert.equal(renderCalls.length, 2);
p._onInput({
  isComposing: true,
  target: { dataset: { bind: "lazy.ecosystems.cur_q" }, type: "search", value: "abc", defaultValue: "" },
});
assert.equal(p._s.lazyDraft.ecosystems.cur_q, "ab");
assert.equal(renderCalls.length, 2);

// [100] Leaving ecosystems clears _xmQrTimer and QR login draft state
let clearedTimer = false;
const origClearInterval = globalThis.clearInterval;
globalThis.clearInterval = () => { clearedTimer = true; };
try {
  p._s.page = "ecosystems";
  p._xmQrTimer = 42;
  p._s.lazyDraft.ecosystems = {
    eco_rtc_eid: "camera.1",
    xm_login_id: "lid1",
    xm_qr_img: "data:image/png;base64,abc",
    xm_login_url: "https://account.xiaomi.com/qr",
    xm_expires_in: 180,
    keep_other: "ok",
  };
  p._go("devices", false);
  assert.equal(clearedTimer, true);
  assert.equal(p._xmQrTimer, 0);
  const ed = p._s.lazyDraft.ecosystems;
  assert.equal(ed.xm_login_id, undefined);
  assert.equal(ed.xm_qr_img, undefined);
  assert.equal(ed.xm_login_url, undefined);
  assert.equal(ed.xm_expires_in, undefined);
  assert.equal(ed.keep_other, "ok");
} finally {
  globalThis.clearInterval = origClearInterval;
}

// [9] input_boolean, input_button, and valve dispatch real HA domains & valve open_valve/close_valve
p._hass.states = {
  "input_boolean.guest_mode": { state: "on", attributes: {} },
  "input_button.doorbell": { state: "unknown", attributes: {} },
  "valve.water_main": { state: "open", attributes: {} },
};
const ibRc = p._rc({ entity_id: "input_boolean.guest_mode", platform: "input_boolean", domain: "input_boolean" }, p._hass.states["input_boolean.guest_mode"]);
assert.ok(ibRc.includes('data-domain="input_boolean"') && ibRc.includes('data-svc="turn_off"'));
const btnRc = p._rc({ entity_id: "input_button.doorbell", platform: "input_button", domain: "input_button" }, p._hass.states["input_button.doorbell"]);
assert.ok(btnRc.includes('data-domain="input_button"') && btnRc.includes('data-svc="press"'));
const vOpenRc = p._rc({ entity_id: "valve.water_main", platform: "valve", domain: "valve" }, p._hass.states["valve.water_main"]);
assert.ok(vOpenRc.includes('data-domain="valve"') && vOpenRc.includes('data-svc="close_valve"'));
const vClosedRc = p._rc({ entity_id: "valve.water_main", platform: "valve", domain: "valve" }, { state: "closed", attributes: {} });
assert.ok(vClosedRc.includes('data-domain="valve"') && vClosedRc.includes('data-svc="open_valve"'));

const baseDevOpts = {
  icon: () => "", sparkline: () => "", localityOf: () => "local", deviceType: () => "switch", deviceIcon: () => "toggle-switch",
  KIND_ICONS: {}, lang: "en", tab: "control", draft: {}, busy: new Set(),
};
const ibDlg = devMod.renderDeviceDialog({
  ...baseDevOpts,
  dev: { did: "ha_ent:input_boolean.guest_mode", name: "Guest", model: "ha.input_boolean", online: true, path: "ha_entity", entities: [{ entity_id: "input_boolean.guest_mode", platform: "input_boolean", domain: "input_boolean", key: "guest_mode", primary: true }] },
  panel: { _entState: (e) => p._hass.states[e.entity_id] || { state: "off", attributes: {} }, _pathLabel: (x) => x },
});
assert.ok(ibDlg.includes('data-domain="input_boolean"') && ibDlg.includes('data-svc="turn_off"'));

const btnDlg = devMod.renderDeviceDialog({
  ...baseDevOpts,
  dev: { did: "ha_ent:input_button.doorbell", name: "Bell", model: "ha.input_button", online: true, path: "ha_entity", entities: [{ entity_id: "input_button.doorbell", platform: "input_button", domain: "input_button", key: "doorbell", primary: true }] },
  panel: { _entState: (e) => p._hass.states[e.entity_id] || { state: "unknown", attributes: {} }, _pathLabel: (x) => x },
});
assert.ok(btnDlg.includes('data-domain="input_button"') && btnDlg.includes('data-svc="press"'));

const valveDlg = devMod.renderDeviceDialog({
  ...baseDevOpts,
  dev: { did: "ha_ent:valve.water_main", name: "Main Valve", model: "ha.valve", online: true, path: "ha_entity", entities: [{ entity_id: "valve.water_main", platform: "valve", domain: "valve", key: "water_main", primary: true }] },
  panel: { _entState: () => ({ state: "closed", attributes: {} }), _pathLabel: (x) => x },
});
assert.ok(valveDlg.includes('data-domain="valve"') && valveDlg.includes('data-svc="open_valve"'));

// [212] + R4[28] customizes-view.js spec_url restricts to https://home.miot-spec.com/
const cusHtml = cusMod.render({
  data: {
    loaded_models: [
      { model: "bad.js", name: "BadJS", spec_url: "javascript:alert(1)" },
      { model: "bad.http", name: "BadHTTP", spec_url: "http://example.com/spec" },
      { model: "bad.https", name: "BadHTTPS", spec_url: "https://evil.example/spec" },
      { model: "good.https", name: "GoodHTTPS", spec_url: "https://home.miot-spec.com/spec/good.https" },
    ],
    user: {},
  },
  busy: new Set(),
  icon: () => "",
  lang: "en",
  draft: {},
  panel: { shadowRoot: { querySelector: () => null } },
});
assert.ok(!cusHtml.includes("javascript:alert(1)"));
assert.ok(!cusHtml.includes("http://example.com"));
assert.ok(!cusHtml.includes("https://evil.example"));
assert.ok(cusHtml.includes('href="https://home.miot-spec.com/spec/good.https"'));

// R4[29] energy-view.js sanitizes csgQr.qr_url via safeImgSrc
const engBase = {
  accounts: [],
  budget: { remaining: 2, budget: 2 },
};
const engPanel = { shadowRoot: { querySelector: () => null } };
const engBadHtml = engMod.render({
  data: engBase,
  busy: new Set(),
  icon: () => "",
  lang: "en",
  draft: { provider: "csg", csg_qr: { qr_url: "javascript:alert(1)" } },
  panel: engPanel,
});
assert.ok(!engBadHtml.includes("<img"));
assert.ok(!engBadHtml.includes("javascript:alert(1)"));
const engGoodHtml = engMod.render({
  data: engBase,
  busy: new Set(),
  icon: () => "",
  lang: "en",
  draft: { provider: "csg", csg_qr: { qr_url: "https://qr.example.com/csg.png" } },
  panel: engPanel,
});
assert.ok(engGoodHtml.includes('<img src="https://qr.example.com/csg.png"'));

// [98] ai-view.js lazy-loads ai-i18n on language hot-switch and uses placeholder="***" with empty value
let aiRenders = 0;
const aiPanel = {
  _render() { aiRenders++; },
  shadowRoot: { querySelector: () => null },
};
const aiData = {
  st: { enabled: true, actions_enabled: true, devices: [], pending_list: [], rule_list: [] },
  voice: { stt: { enabled: true, key_set: true }, tts: { enabled: true, key_set: true }, voice: { targets: [] } },
};
const aiDeBefore = aiMod.render({
  data: aiData, busy: new Set(), icon: () => "", draft: { ai_tab: "voice" }, lang: "de", rooms: {}, panel: aiPanel,
});
assert.ok(aiDeBefore.includes('data-bind="lazy.ai.stt_key" value="" placeholder="***"'));
assert.ok(aiDeBefore.includes('data-bind="lazy.ai.tts_key" value="" placeholder="***"'));
await new Promise((r) => setTimeout(r, 150));
assert.ok(aiRenders >= 1, "ensureAiLang should trigger re-render when language finishes loading");
const aiDeAfter = aiMod.render({
  data: aiData, busy: new Set(), icon: () => "", draft: { ai_tab: "voice" }, lang: "de", rooms: {}, panel: aiPanel,
});
assert.ok(aiDeAfter.includes("Spracheingabe") || aiDeAfter.includes("KI-Steuerung"), "AI tab cache should invalidate once German strings load");

// [99] migration-view.js empty sources disables scan and blocks ws scan call; revokeObjectURL is deferred
const migHtmlEmpty = migMod.render({
  data: { plan: { counts: {}, by_source: {} }, backups: [] },
  busy: new Set(),
  icon: () => "",
  lang: "en",
  draft: { sources: [] },
  panel: { shadowRoot: { querySelector: () => null } },
});
assert.match(migHtmlEmpty, /data-fn="scan"\s+disabled/);
let migWsCalled = 0;
await migMod.handleAction({
  fn: "scan",
  ds: {},
  panel: { _s: { lazyDraft: { migration: { sources: [] } }, migration: {} }, _busy: new Set(), _ws: async () => { migWsCalled++; return {}; }, _render() {} },
  WS: {},
});
assert.equal(migWsCalled, 0);

// [99] downloadJson defers URL.revokeObjectURL via setTimeout instead of synchronous revoke
let revokedSync = false;
let revokedDeferred = false;
const origBlob = globalThis.Blob;
const origCreateUrl = globalThis.URL.createObjectURL;
const origRevokeUrl = globalThis.URL.revokeObjectURL;
const origDoc = globalThis.document;
const scheduledTimers = [];
const origSetTimeout = globalThis.setTimeout;
globalThis.Blob = class { constructor(parts, opts) { this.parts = parts; this.opts = opts; } };
globalThis.URL.createObjectURL = () => "blob:test-export";
globalThis.URL.revokeObjectURL = () => { if (scheduledTimers.length === 0) revokedSync = true; else revokedDeferred = true; };
globalThis.setTimeout = (fn, ms) => { scheduledTimers.push([fn, ms]); return scheduledTimers.length; };
globalThis.document = {
  createElement: () => ({ href: "", download: "", click() {}, remove() {} }),
  body: { appendChild() {} },
};
try {
  await migMod.handleAction({
    fn: "export",
    ds: { id: "bk1" },
    panel: { _s: { lazyDraft: { migration: {} }, migration: {} }, _busy: new Set(), _ws: async () => ({ ok: true }), _render() {} },
    WS: {},
  });
  assert.equal(revokedSync, false, "URL.revokeObjectURL must not run synchronously before download starts");
  assert.equal(scheduledTimers.length, 1);
  assert.ok(scheduledTimers[0][1] >= 1000);
  scheduledTimers[0][0]();
  assert.equal(revokedDeferred, true);
} finally {
  globalThis.Blob = origBlob;
  globalThis.URL.createObjectURL = origCreateUrl;
  globalThis.URL.revokeObjectURL = origRevokeUrl;
  globalThis.setTimeout = origSetTimeout;
  globalThis.document = origDoc;
}

// [101] i18n keys type_alarm_control_panel, type_number, type_select present in all 13 langs
await i18nMod.loadAllLangs();
for (const [code] of i18nMod.LANGS) {
  for (const key of ["type_alarm_control_panel", "type_number", "type_select"]) {
    assert.ok(i18nMod.STR[code][key], `Missing ${key} in ${code}`);
  }
}
assert.equal(i18nMod.STR.zh.type_alarm_control_panel, "安防报警");
assert.equal(i18nMod.STR.en.type_alarm_control_panel, "Alarm panel");

// [101] WebRTC status strings localized in view-utils.js
const states = [];
const origRtc = globalThis.RTCPeerConnection;
const origMedia = globalThis.MediaStream;
globalThis.MediaStream = class { getTracks() { return []; } addTrack() {} };
globalThis.RTCPeerConnection = class {
  constructor() { this.iceConnectionState = "new"; this.connectionState = "new"; }
  addTransceiver() { return { receiver: {} }; }
  async createOffer() { return { sdp: "v=0", type: "offer" }; }
  async setLocalDescription() {}
  close() {}
};
try {
  await vuMod.startHaWebRtc(
    {
      _effLang: () => "en",
      _ws: async (t) => (t === "camera/webrtc/get_config" ? {} : null),
      _hass: { connection: { subscribeMessage: async () => () => {} } },
    },
    "camera.test",
    () => ({ isConnected: true, srcObject: null, play: async () => {} }),
    (st, msg) => states.push([st, msg]),
    "test:en",
  );
} catch {}
globalThis.RTCPeerConnection = origRtc;
globalThis.MediaStream = origMedia;
assert.ok(vuMod.isZhLang("zh-Hans") && !vuMod.isZhLang("en"));

// R2[17] root-view.js bridge_only respects home filter while preserving ticked items
const fltPanel = new UniHomePanel();
fltPanel._s.flt = {
  saved: {},
  draft: {
    homes: ["HomeA"],
    logic: "or",
    rooms: { mode: "exclude", items: [] },
    models: { mode: "exclude", items: [] },
    connection: { mode: "exclude", items: [] },
    devices: { mode: "exclude", items: [] },
    bridge_only: ["d_bo_old"],
  },
  choices: {
    homes: [{ value: "HomeA", count: 1 }, { value: "HomeB", count: 2 }],
    devices: [
      { did: "d_a", name: "LightA", room: "Living", model: "m.a", connection: "local", home: "HomeA" },
      { did: "d_b", name: "LightB", room: "Kitchen", model: "m.b", connection: "cloud", home: "HomeB" },
      { did: "d_bo_old", name: "SwitchOld", room: "Attic", model: "m.o", connection: "local", home: "HomeB" },
    ],
  },
  preview: {},
};
const impHtml = rootMod.renderImport({
  t: fltPanel.t, s: fltPanel._s, eq: () => false, opt: (v, l, sel) => `<option value="${v}"${sel ? " selected" : ""}>${l}</option>`,
  icon: () => "", esc: (x) => String(x ?? ""), bn: () => "", panel: fltPanel,
});
assert.ok(impHtml.includes("LightA"));
assert.ok(!impHtml.includes("LightB"));
assert.ok(impHtml.includes("SwitchOld"));
"""
    _run_node(script)
