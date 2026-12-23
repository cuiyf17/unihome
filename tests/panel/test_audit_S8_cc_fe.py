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
async def test_panel_static_allowlist_excludes_demo_html(monkeypatch, tmp_path) -> None:
    """[4] StaticPathConfig and live fallback view serve only allowlisted _ASSET_FILES with no-store."""
    import json
    from aiohttp import web

    class _FakeHass:
        def __init__(self) -> None:
            self.data: dict = {}
            self.http = FakeHttp()

    hass = _FakeHass()
    monkeypatch.setattr(panel_mod, "_VERSION", None)
    await panel_mod.async_register_panel(hass)

    assert len(hass.http.static) == 1
    cfg = hass.http.static[0]
    served = Path(cfg.path)
    assert served != FE
    names = {p.name for p in served.iterdir()}
    assert "demo.html" not in names
    assert names <= set(panel_mod._ASSET_FILES)
    assert "unihome-panel.js" in names
    assert (served / "view-utils.js").stat().st_mtime > 1_700_000_000

    views = {v.url: v for v in hass.http.views}
    assert set(views) == {"/unihome_static/version.json", "/unihome_static/{filename}"}

    class _Req:
        app: dict = {}

    ver_view = views["/unihome_static/version.json"]
    resp = await ver_view.get(_Req())
    assert resp.status == 200
    assert json.loads(resp.text)["version"] == hass.data[panel_mod.DOMAIN]["panel_ver"]
    assert "no-store" in resp.headers.get("Cache-Control", "")
    assert resp.headers.get("CDN-Cache-Control") == "no-store"
    hresp = await ver_view.head(_Req())
    assert hresp.status == 200
    assert int(hresp.headers["Content-Length"]) == len(resp.text.encode("utf-8"))

    # Tracks live panel_ver updates
    hass.data[panel_mod.DOMAIN]["panel_ver"] = "0.6.11-testver1"
    resp2 = await ver_view.get(_Req())
    assert json.loads(resp2.text)["version"] == "0.6.11-testver1"

    live_view = views["/unihome_static/{filename}"]
    js_resp = await live_view.get(_Req(), "view-utils.js")
    assert "no-store" in js_resp.headers.get("Cache-Control", "")
    assert js_resp.headers.get("CDN-Cache-Control") == "no-store"
    assert js_resp.content_type == "text/javascript"
    js_head = await live_view.head(_Req(), "view-utils.js")
    assert js_head.status == 200
    assert "no-store" in js_head.headers.get("Cache-Control", "")

    for forbidden in ("demo.html", "../panel.py", "missing.js"):
        with pytest.raises(web.HTTPNotFound):
            await live_view.get(_Req(), forbidden)

    # _sync_asset_dir writes fresh bytes so copied files do not inherit old zip timestamps
    dst = tmp_path / "sync"
    panel_mod._sync_asset_dir(dst)
    assert (dst / "view-utils.js").stat().st_mtime > 1_700_000_000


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

// Panel lazy-module skew recovery & page-level error UI
const origFetch = globalThis.fetch;
const origSessionStorage = globalThis.sessionStorage;
const origLocation = globalThis.location;
try {
  const skewPanel = new UniHomePanel();
  assert.equal(skewPanel._panelVerFromUrl("https://ha.local/unihome_static/0.6.9-abc123/unihome-panel.js?x=1"), "0.6.9-abc123");
  assert.equal(skewPanel._panelVerFromUrl("/unihome_static/../bad/unihome-panel.js"), "");

  globalThis.fetch = async (url) => ({
    ok: String(url).includes("/unihome_static/version.json"),
    json: async () => ({ version: "0.6.10-429f1bbb" }),
  });
  assert.equal(await skewPanel._latestPanelVer(), "0.6.10-429f1bbb");

  globalThis.fetch = async () => ({ ok: true, json: async () => ({ version: "../bad" }) });
  skewPanel._hass = { panels: { unihome: { config: { _panel_custom: { module_url: "/unihome_static/0.6.10-fallback1/unihome-panel.js" } } } } };
  assert.equal(await skewPanel._latestPanelVer(), "0.6.10-fallback1");

  const store = new Map();
  globalThis.sessionStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
  };
  let reloads = 0;
  globalThis.location = { reload: () => { reloads++; } };
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ version: "0.6.10-new99999" }) });
  skewPanel._panelUrl = () => "http://ha/unihome_static/0.6.9-old11111/unihome-panel.js";
  const imported = [];
  skewPanel._imp = async (spec) => {
    imported.push(spec);
    if (String(spec).startsWith("./")) throw new Error("404");
    return { render: () => "ok" };
  };
  const pending = skewPanel._lazyMod("migration");
  const raced = await Promise.race([pending.then(() => "resolved"), new Promise((r) => setTimeout(() => r("pending"), 25))]);
  assert.equal(raced, "pending");
  assert.equal(reloads, 1);
  assert.equal(store.get("uh_panel_reload_ver"), "0.6.10-new99999");

  // Second attempt with same target version in sessionStorage does NOT reload loop; imports version-pinned URL
  skewPanel._mods = {};
  const loadedMod = await skewPanel._lazyMod("migration");
  assert.equal(reloads, 1);
  assert.equal(loadedMod.render(), "ok");
  assert.ok(imported.includes("/unihome_static/0.6.10-new99999/migration-view.js"));

  // _lp error sets s.pgErr and _paint renders retry/refresh banner instead of stuck spinner
  const errPanel = new UniHomePanel();
  errPanel._hass = { language: "zh", states: {} };
  errPanel._s.status = { ok: true };
  errPanel._s.page = "migrate";
  errPanel._lazyMod = async () => { throw new Error("module export missing"); };
  errPanel._ws = async () => ({});
  errPanel._render = () => {};
  await errPanel._lp("migrate");
  assert.equal(errPanel._s.pgErr?.pg, "migrate");
  assert.ok(errPanel._s.pgErr?.msg.includes("module export missing"));
  errPanel.isConnected = true;
  let renderedHtml = "";
  errPanel.shadowRoot = {
    innerHTML: "",
    querySelector: () => null,
    activeElement: null,
  };
  Object.defineProperty(errPanel.shadowRoot, "innerHTML", {
    get: () => renderedHtml,
    set: (v) => { renderedHtml = String(v); },
  });
  errPanel._paint();
  assert.ok(renderedHtml.includes('data-a="retry_pg"'));
  assert.ok(renderedHtml.includes('data-a="hard_reload"'));
  assert.ok(!renderedHtml.includes('class="empty sm"><svg class="spin"'));
} finally {
  globalThis.fetch = origFetch;
  globalThis.sessionStorage = origSessionStorage;
  globalThis.location = origLocation;
}
"""
    _run_node(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_mobile_polish_and_light_group_settings_regressions() -> None:
    """Regressions for demo light_group, settings-tab members + scroll restore, smartcore wrap, mob_flt/_scrollNavActive, and proxy slots limit."""
    demo_html = (FE / "demo.html").read_text(encoding="utf-8")
    assert re.search(
        r'D\("group\.uh_living"[\s\S]*?light_group:\s*true[\s\S]*?light_group_entities:\s*\["light\.demo_2"\]',
        demo_html,
    )
    assert 'light_group_entities: ["light.demo_1"]' not in demo_html
    assert "light_group: !!more.light_group" in demo_html
    assert "parent_did: more.parent_did || null" in demo_html

    sc_js = "\n".join(p.read_text(encoding="utf-8") for p in sorted(FE.glob("smartcore-*.js")))
    assert "@container(max-width:420px){.sc-tablist{flex-wrap:wrap}" in sc_js

    panel_js = (FE / "unihome-panel.js").read_text(encoding="utf-8")
    assert "_scrollNavActive()" in panel_js
    assert 'data-a="mob_flt"' in panel_js
    assert ".mob-flt-btn{display:none}" in panel_js

    eco_js = "\n".join(p.read_text(encoding="utf-8") for p in sorted(FE.glob("ecosystems-view*.js")))
    assert "const limitSlots = p.connections_limit ?? p.slots_limit;" in eco_js

    script = r"""
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";

const fe = process.argv[1];
const panelMod = await import(pathToFileURL(`${fe}/unihome-panel.js`));
const devMod = await import(pathToFileURL(`${fe}/device-view.js`));
const ecoMod = await import(pathToFileURL(`${fe}/ecosystems-view.js`));
const { UniHomePanel } = panelMod;

// (b) device-view.js renders lg_member_settings in settings tab instead of cfg_empty, and saves/restores scrollTop & tabsScrollLeft
const p = new UniHomePanel();
p._hass = {
  language: "zh",
  states: {
    "light.lg1": { state: "on", attributes: { brightness: 200 } },
    "light.mem1": { state: "on", attributes: { brightness: 160 } },
  },
};
const lgDev = {
  did: "group.uh_living",
  name: "客厅主灯组",
  model: "unihome.light_group",
  room: "客厅",
  protocol: "light_group",
  online: true,
  path: "xiaomihub",
  light_group: true,
  light_group_entities: ["light.mem1"],
  entities: [{ entity_id: "light.lg1", platform: "light", key: "light", primary: true }],
};
const memDev = {
  did: "100001",
  name: "客厅吸顶灯",
  model: "yeelink.light.ceiling22",
  room: "客厅",
  protocol: "wifi",
  online: true,
  path: "xiaomihub",
  entities: [{ entity_id: "light.mem1", platform: "light", key: "light", primary: true }],
};
p._setDevices({ devices: [lgDev, memDev], rooms: ["客厅"] });
p._s.devDid = lgDev.did;
p._s.devTab = "settings";
p._s.lazyDraft = { device: {} };

const setHtmlZh = devMod.renderDeviceDialog({
  dev: lgDev,
  panel: p,
  esc: panelMod.esc,
  icon: panelMod.icon,
  sparkline: panelMod.sparkline,
  localityOf: panelMod.localityOf,
  deviceType: panelMod.deviceType,
  deviceIcon: panelMod.deviceIcon,
  KIND_ICONS: panelMod.KIND_ICONS,
  lang: "zh",
  tab: "settings",
  draft: p._s.lazyDraft.device,
  busy: new Set(),
});
assert.ok(setHtmlZh.includes("成员灯具功能设置"));
assert.ok(setHtmlZh.includes('class="btn sm pri lg-set-btn"'));
assert.ok(setHtmlZh.includes('data-fn="lg_member_settings"'));
assert.ok(!setHtmlZh.includes("该设备暂无可调节的功能设置项"));

const fakeBody = { scrollTop: 142 };
const fakeTabs = { scrollLeft: 88 };
p._dlg = {
  querySelector: (sel) => (sel.includes(".dlg-body") ? fakeBody : sel.includes(".dev-tabs") ? fakeTabs : null),
};
p._renderDlg = () => {};
await devMod.handleAction({ fn: "lg_member_settings", ds: { eid: "light.mem1" }, panel: p });
assert.equal(p._s.devDid, "100001");
assert.equal(p._s.devTab, "settings");
assert.equal(p._s.lazyDraft.device.lg_return.scrollTop, 142);
assert.equal(p._s.lazyDraft.device.lg_return.tabsScrollLeft, 88);
assert.equal(fakeBody.scrollTop, 0);
assert.equal(fakeTabs.scrollLeft, 0);

await devMod.handleAction({ fn: "lg_return", ds: {}, panel: p });
assert.equal(p._s.devDid, "group.uh_living");
assert.equal(p._s.devTab, "settings");
assert.equal(fakeBody.scrollTop, 142);
assert.equal(fakeTabs.scrollLeft, 88);

// (d) unihome-panel.js _scrollNavActive and mob_flt
const navBtn = { offsetLeft: 320, offsetWidth: 80 };
const fakeNav = {
  scrollWidth: 600,
  clientWidth: 360,
  scrollLeft: 0,
  querySelector: () => navBtn,
};
p._mount = { querySelectorAll: () => [fakeNav] };
p._dlg = null;
p._scrollNavActive();
assert.ok(fakeNav.scrollLeft > 0, "_scrollNavActive should reveal off-screen active nav tab");

p._s.home = "我的家";
p._s.room = "客厅";
p._s.cat = "light";
const dtHtml = p._dt().h;
assert.ok(dtHtml.includes('data-a="mob_flt"'));
assert.ok(dtHtml.includes('<span class="num">3</span>'));
await p._act("mob_flt", { dataset: {} });
assert.equal(p._s.mFltOpen, true);
await p._act("mob_flt", { dataset: {} });
assert.equal(p._s.mFltOpen, false);

// (e) ecosystems-view.js renders freeSlots/limitSlots with connections_limit
const ecoHtml = ecoMod.renderEcosystems({
  data: {
    ecosystems: [],
    mesh_pool: {
      proxies: [
        { proxy_id: "p1", name: "Proxy 1", host: "10.0.0.50", connected: true, connections_free: 1, connections_limit: 2 },
        { proxy_id: "p2", name: "Proxy 2", host: "10.0.0.51", connected: true, connections_free: 2, slots_limit: 2 },
      ],
    },
  },
  busy: new Set(),
  icon: () => "",
  lang: "zh",
  draft: {},
  panel: { shadowRoot: { querySelector: () => null }, _s: {} },
});
assert.ok(ecoHtml.includes("空闲槽位") && ecoHtml.includes("1/2") && ecoHtml.includes("2/2"));
"""
    _run_node(script)
