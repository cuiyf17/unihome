"""Frontend tests for SmartCore sub-console, ecosystems integration, and panel bindings."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FE = ROOT / "custom_components" / "unihome" / "frontend"
SHIM = Path(__file__).resolve().parent / "dom_shim.mjs"


def test_smartcore_static_hygiene_and_panel_contracts():
    sc_src = "\n".join(p.read_text(encoding="utf-8") for p in sorted(FE.glob("smartcore-*.js")))
    eco_src = "\n".join(p.read_text(encoding="utf-8") for p in sorted(FE.glob("ecosystems-view*.js")))
    panel_src = (FE / "unihome-panel.js").read_text(encoding="utf-8")
    mdi_src = (FE / "mdi-icons.js").read_text(encoding="utf-8")
    mdi_names = set(re.findall(r'"([a-z0-9-]+)":"M', mdi_src))

    assert '"memory"' not in sc_src
    assert '"hub"' in sc_src and "hub" in mdi_names
    assert "in oklch" not in sc_src
    assert "style=" not in sc_src
    assert "@media (forced-colors:active)" in sc_src
    assert ".sc-field.span2{grid-column:1/-1}" in sc_src
    assert "var(--uh-" in sc_src
    backdrop_rule = re.search(r"dialog\.sc-dlg::backdrop\{([^}]*)\}", sc_src)
    assert backdrop_rule is not None
    assert "overflow:" not in backdrop_rule.group(1)
    assert "overscroll-behavior:" not in backdrop_rule.group(1)

    assert "export async function handleAction" in sc_src
    assert "handleSmartCoreAction" not in eco_src
    assert 'fn.startsWith("sc_")' not in eco_src
    assert "s.lazyDraft.smartcore.g_key" in eco_src

    assert '["submit",' in panel_src
    assert 'method!=="dialog"' in panel_src


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_smartcore_frontend_behavior_and_dom():
    script = r"""
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";

const fe = process.argv[1];
const P = await import(pathToFileURL(`${fe}/unihome-panel.js`));
const SC = await import(pathToFileURL(`${fe}/smartcore-view.js`));
const Eco = await import(pathToFileURL(`${fe}/ecosystems-view.js`));

assert.equal(typeof SC.handleAction, "function");
assert.equal(SC.handleSmartCoreAction, SC.handleAction);

// Helper: rich shadowRoot + document mock supporting <dialog>, styles, focus, and events
function makeHarness({ showModalSupported = true, confirmResult = false, lang = "en" } = {}) {
  const listeners = new Map();
  const appended = [];
  const wsCalls = [];
  const toasts = [];
  let clipboardText = "";
  let mainHtml = "";
  let renderCount = 0;

  const focusedIds = [];
  const makeEl = (tag) => {
    const attrs = new Map();
    const elListeners = new Map();
    const clsSet = new Set();
    const node = {
      tagName: String(tag || "div").toUpperCase(),
      dataset: {},
      style: {},
      value: "",
      checked: false,
      returnValue: "",
      _innerHTML: "",
      children: [],
      removed: false,
      showModalCalled: false,
      setAttribute(k, v) {
        attrs.set(k, String(v));
        if (k === "id") this.id = String(v);
      },
      getAttribute(k) { return attrs.get(k) ?? null; },
      addEventListener(ev, fn) {
        if (!elListeners.has(ev)) elListeners.set(ev, []);
        elListeners.get(ev).push(fn);
      },
      dispatchEvent(ev) {
        for (const fn of elListeners.get(ev.type) || []) fn(ev);
      },
      appendChild(child) { this.children.push(child); return child; },
      remove() {
        this.removed = true;
        const idx = appended.indexOf(this);
        if (idx >= 0) appended.splice(idx, 1);
      },
      focus() { if (this.id) focusedIds.push(this.id); },
      classList: { add: (c) => clsSet.add(c), remove: (c) => clsSet.delete(c), contains: (c) => clsSet.has(c) },
      set className(v) { clsSet.clear(); for (const c of String(v).split(/\s+/).filter(Boolean)) clsSet.add(c); },
      get className() { return [...clsSet].join(" "); },
      set innerHTML(v) { this._innerHTML = String(v); },
      get innerHTML() { return this._innerHTML; },
      querySelectorAll: () => [],
      querySelector: () => null,
    };
    if (tag === "dialog" && showModalSupported) {
      node.showModal = function () { this.showModalCalled = true; };
      node.close = function (rv) {
        if (rv !== undefined) this.returnValue = rv;
        this.dispatchEvent({ type: "close" });
      };
    }
    return node;
  };

  const origDoc = globalThis.document;
  const origWin = globalThis.window;
  const origNav = globalThis.navigator;
  const origRaf = globalThis.requestAnimationFrame;

  globalThis.requestAnimationFrame = (fn) => { fn(); return 1; };
  globalThis.document = {
    createElement: (tag) => makeEl(tag),
  };
  globalThis.window = {
    confirmResultCalls: [],
    confirm(msg) {
      this.confirmResultCalls.push(msg);
      return confirmResult;
    },
    scrollTo() {},
  };
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: {
      clipboard: {
        writeText: async (txt) => { clipboardText = txt; },
      },
    },
  });

  const sr = {
    _inputs: new Map(),
    addEventListener(ev, fn) {
      if (!listeners.has(ev)) listeners.set(ev, []);
      listeners.get(ev).push(fn);
    },
    dispatchEvent(ev) {
      for (const fn of listeners.get(ev.type) || []) fn(ev);
    },
    appendChild(node) { appended.push(node); return node; },
    querySelector(sel) {
      if (sel === "style[data-uh-smartcore-css]") {
        return appended.find((n) => n.tagName === "STYLE" && n.getAttribute("data-uh-smartcore-css") === "1") || null;
      }
      if (sel === "dialog.sc-dlg") {
        return appended.find((n) => n.tagName === "DIALOG" && n.classList.contains("sc-dlg") && !n.removed) || null;
      }
      if (sel.startsWith("#sc-tab-")) {
        return this.getElementById(sel.slice(1));
      }
      return null;
    },
    getElementById(id) {
      if (this._inputs.has(id)) return this._inputs.get(id);
      if (mainHtml.includes(`id="${id}"`)) {
        const el = makeEl("button");
        el.id = id;
        return el;
      }
      return null;
    },
  };

  let wsHandler = async (cmd, payload) => {
    wsCalls.push([cmd, payload]);
    if (cmd === P.WS.SMARTCORE_STATUS) {
      return {
        runtime_running: false,
        switchboard: { fast_path_commands: 3, echo_suppressed: 1 },
        hap: { enabled: false, running: false, backups: {} },
        matter: { enabled: false, running: false, listen_port: 5540, fabrics: [], pairing: {} },
        gemini: { enabled: false, local_fast_intent: true, protocol: "auto", model: "gemini-2.5-flash", metrics: {} },
        legacy_hap: { homeassistant_homekit: [], homebridge: [] },
        hamh_installs: [],
        port_conflict: { conflict: false, port: 5540 },
      };
    }
    return { ok: true };
  };

  const panel = {
    shadowRoot: sr,
    _s: { lazyDraft: {} },
    _busy: new Set(),
    t: { saved: "Saved" },
    _effLang: () => lang,
    _toast: (m) => toasts.push(m),
    _ws: (cmd, payload) => wsHandler(cmd, payload),
    _render() {
      renderCount += 1;
      mainHtml = SC.renderSmartCoreCard({ busy: this._busy, esc: P.esc, icon: P.icon, lang: this._effLang(), panel: this });
    },
  };

  const cleanup = () => {
    globalThis.document = origDoc;
    globalThis.window = origWin;
    Object.defineProperty(globalThis, "navigator", { configurable: true, value: origNav });
    globalThis.requestAnimationFrame = origRaf;
  };

  return {
    panel,
    sr,
    appended,
    wsCalls,
    toasts,
    focusedIds,
    getClipboard: () => clipboardText,
    getMainHtml: () => mainHtml,
    getRenderCount: () => renderCount,
    setWsHandler: (fn) => { wsHandler = fn; },
    setLang: (l) => { lang = l; },
    cleanup,
  };
}

// 1. Auto-fetch smartcore_status once on render + lazy single-tabpanel + WAI-ARIA tablist
{
  const h = makeHarness({ lang: "en" });
  try {
    h.panel._render();
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(h.wsCalls.filter(([c]) => c === P.WS.SMARTCORE_STATUS).length, 1, "auto-loads status once");
    h.panel._render();
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(h.wsCalls.filter(([c]) => c === P.WS.SMARTCORE_STATUS).length, 1, "does not re-fetch once loaded");

    const hapHtml = h.getMainHtml();
    assert.match(hapHtml, /role="tablist"/);
    assert.match(hapHtml, /id="sc-tab-hap"[^>]*aria-selected="true"[^>]*aria-controls="sc-panel-hap"[^>]*tabindex="0"/);
    assert.match(hapHtml, /id="sc-tab-matter"[^>]*aria-selected="false"[^>]*aria-controls="sc-panel-matter"[^>]*tabindex="-1"/);
    assert.match(hapHtml, /id="sc-tab-gemini"[^>]*aria-selected="false"[^>]*aria-controls="sc-panel-gemini"[^>]*tabindex="-1"/);
    assert.equal((hapHtml.match(/role="tabpanel"/g) || []).length, 1, "only active tabpanel rendered");
    assert.match(hapHtml, /id="sc-panel-hap"/);
    assert.doesNotMatch(hapHtml, /id="sc-panel-matter"|id="sc-panel-gemini"|id="sc-gem-key"/);
    assert.doesNotMatch(hapHtml, /sc_hap_rollback_confirm/, "rollback hidden when hap.backups is empty");
    assert.doesNotMatch(hapHtml, /sc_hap_stop/, "stop hidden when hap not running");

    // Keyboard navigation on role="tablist": ArrowRight -> matter -> gemini -> ArrowLeft -> matter -> End -> gemini -> Home -> hap
    const makeTabEvt = (key, tab) => ({
      type: "keydown",
      key,
      preventDefault() { this.defaultPrevented = true; },
      target: { dataset: { fn: "sc_tab", tab }, closest: () => ({ dataset: { fn: "sc_tab", tab } }) },
    });
    h.sr.dispatchEvent(makeTabEvt("ArrowRight", "hap"));
    assert.equal(h.panel._s.lazyDraft.smartcore.tab, "matter");
    assert.match(h.getMainHtml(), /id="sc-panel-matter"/);
    assert.equal(h.focusedIds.at(-1), "sc-tab-matter");

    h.sr.dispatchEvent(makeTabEvt("End", "matter"));
    assert.equal(h.panel._s.lazyDraft.smartcore.tab, "gemini");
    assert.match(h.getMainHtml(), /id="sc-panel-gemini"/);
    assert.equal(h.focusedIds.at(-1), "sc-tab-gemini");

    h.sr.dispatchEvent(makeTabEvt("ArrowLeft", "gemini"));
    assert.equal(h.panel._s.lazyDraft.smartcore.tab, "matter");
    assert.equal(h.focusedIds.at(-1), "sc-tab-matter");

    h.sr.dispatchEvent(makeTabEvt("Home", "matter"));
    assert.equal(h.panel._s.lazyDraft.smartcore.tab, "hap");
    assert.equal(h.focusedIds.at(-1), "sc-tab-hap");
  } finally {
    h.cleanup();
  }
}

// 2. Safe SVG QR rendering (XSS prevention) + HAP Stop/Rollback visibility + zh/en i18n
{
  const h = makeHarness({ lang: "zh-Hans" });
  try {
    const d = (h.panel._s.lazyDraft.smartcore = {
      _sc_loaded: true,
      tab: "hap",
      status: {
        runtime_running: true,
        hap: {
          running: true,
          bridge_name: "SmartCore HAP",
          port: 21065,
          setup_uri: "X-HM://0023",
          setup_qr_svg: '<script>alert("xss")</script>',
          backups: { hk_1: { source: "homeassistant_homekit" } },
          metrics: { active_sessions: 2 },
        },
        matter: {
          running: true,
          listen_port: 5540,
          pairing: {
            manual_code: "1234-567-8901",
            qr_code: "MT:TEST",
            qr_svg: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>',
          },
          fabrics: [{ fabric_index: 1, label: "Google", vendor_id: "0x6006" }],
        },
      },
    });
    h.panel._render();
    const hapHtml = h.getMainHtml();
    assert.doesNotMatch(hapHtml, /<script>alert/, "malicious setup_qr_svg rejected");
    assert.match(hapHtml, /sc_hap_stop/, "stop button shown when hap.running");
    assert.match(hapHtml, /sc_hap_rollback_confirm/, "rollback shown when backups non-empty");
    assert.match(hapHtml, /Tokio 运行中/);

    await SC.handleAction({ fn: "sc_tab", ds: { tab: "matter" }, panel: h.panel, WS: P.WS });
    const matHtml = h.getMainHtml();
    assert.match(matHtml, /<img src="data:image\/svg\+xml;charset=utf-8,[^"]+" alt="[^"]+" class="sc-qr-img">/);
    assert.doesNotMatch(matHtml, /<svg[^>]*viewBox="0 0 10 10"/, "raw SVG not injected into DOM");
  } finally {
    h.cleanup();
  }
}

// 3. Imperative ShadowRoot <dialog>: cancel vs confirm, survives main re-render, safe fallback when showModal missing
{
  const h = makeHarness({ showModalSupported: true, lang: "en" });
  try {
    h.panel._s.lazyDraft.smartcore = { _sc_loaded: true };
    h.wsCalls.length = 0;

    // Cancel homebridge takeover
    const pCancel = SC.handleAction({
      fn: "sc_hap_takeover_confirm",
      ds: { eid: "hb_1", src: "homebridge" },
      panel: h.panel,
      WS: P.WS,
    });
    const dlg1 = h.appended.find((n) => n.tagName === "DIALOG" && n.classList.contains("sc-dlg"));
    assert.ok(dlg1 && dlg1.showModalCalled, "imperative dialog appended to shadowRoot and showModal() called");
    assert.match(dlg1.innerHTML, /Homebridge/, "distinguishes Homebridge source");
    // Simulate status push re-render while modal is open — dlg1 remains in shadowRoot!
    h.panel._render();
    assert.equal(dlg1.removed, false, "dialog survives main re-renders");
    dlg1.close("cancel");
    await pCancel;
    assert.equal(dlg1.removed, true, "dialog removed on close");
    assert.equal(h.wsCalls.length, 0, "cancel does not call takeover WS");

    // Confirm HA HomeKit takeover
    const pOk = SC.handleAction({
      fn: "sc_hap_takeover_confirm",
      ds: { eid: "hk_1", src: "homeassistant_homekit" },
      panel: h.panel,
      WS: P.WS,
    });
    const dlg2 = h.appended.find((n) => n.tagName === "DIALOG" && n.classList.contains("sc-dlg"));
    assert.ok(dlg2);
    assert.match(dlg2.innerHTML, /HA HomeKit/, "distinguishes HA HomeKit source");
    dlg2.close("confirm");
    await pOk;
    assert.ok(h.wsCalls.some(([c, p]) => c === P.WS.SMARTCORE_HAP_ACTION && p.action === "takeover" && p.entry_id === "hk_1"));
    assert.equal(dlg2.removed, true);
  } finally {
    h.cleanup();
  }

  // Fallback when showModal is unavailable: MUST use window.confirm(), never return true silently
  const hNoModalFalse = makeHarness({ showModalSupported: false, confirmResult: false, lang: "en" });
  try {
    hNoModalFalse.panel._s.lazyDraft.smartcore = { _sc_loaded: true };
    await SC.handleAction({ fn: "sc_hap_rollback_confirm", ds: {}, panel: hNoModalFalse.panel, WS: P.WS });
    assert.equal(globalThis.window.confirmResultCalls.length, 1);
    assert.equal(hNoModalFalse.wsCalls.length, 0, "window.confirm(false) cancels rollback");
  } finally {
    hNoModalFalse.cleanup();
  }
  const hNoModalTrue = makeHarness({ showModalSupported: false, confirmResult: true, lang: "zh" });
  try {
    hNoModalTrue.panel._s.lazyDraft.smartcore = { _sc_loaded: true };
    await SC.handleAction({ fn: "sc_matter_rm_fabric_confirm", ds: { fidx: "2" }, panel: hNoModalTrue.panel, WS: P.WS });
    assert.equal(globalThis.window.confirmResultCalls.length, 1);
    assert.ok(hNoModalTrue.wsCalls.some(([c, p]) => c === P.WS.SMARTCORE_MATTER_ACTION && p.action === "remove_fabric" && p.fabric_index === 2));
  } finally {
    hNoModalTrue.cleanup();
  }
}

// 4. Stale port_conflict clearing, free/warn feedback, and port clamping
{
  const h = makeHarness({ lang: "en" });
  try {
    h.panel._s.lazyDraft.smartcore = {
      _sc_loaded: true,
      tab: "matter",
      status: {
        port_conflict: { conflict: true, message: "Old conflict" },
        matter: { port_conflict: { conflict: true, message: "Old conflict" } },
      },
    };
    h.panel._render();
    assert.match(h.getMainHtml(), /Old conflict/);

    // Check port returns http_port_alive && !conflict -> warn banner
    h.setWsHandler(async (cmd, payload) => {
      h.wsCalls.push([cmd, payload]);
      if (payload.action === "check_port") {
        assert.equal(payload.port, 65535, "clamps port > 65535 to 65535");
        return { ok: true, conflict: false, http_port_alive: true, port: 65535, message: "HAMH HTTP alive" };
      }
      return { ok: true };
    });
    h.sr._inputs.set("sc-mat-port", { value: "99999" });
    await SC.handleAction({ fn: "sc_matter_check_port", ds: {}, panel: h.panel, WS: P.WS });
    assert.match(h.getMainHtml(), /sc-alert warn/);
    assert.doesNotMatch(h.getMainHtml(), /Old conflict/);

    // Check port returns free -> green ok banner + toast
    h.setWsHandler(async (cmd, payload) => {
      h.wsCalls.push([cmd, payload]);
      if (payload.action === "check_port") {
        assert.equal(payload.port, 1, "clamps port < 1 to 1");
        return { ok: true, conflict: false, http_port_alive: false, port: 1 };
      }
      return { ok: true };
    });
    h.sr._inputs.set("sc-mat-port", { value: "0" });
    await SC.handleAction({ fn: "sc_matter_check_port", ds: {}, panel: h.panel, WS: P.WS });
    assert.match(h.getMainHtml(), /sc-alert ok/);
    assert.match(h.toasts.at(-1), /free/);

    // Copy stop command
    await SC.handleAction({ fn: "sc_copy_stop", ds: { cmd: "ha addons stop hamh" }, panel: h.panel, WS: P.WS });
    assert.equal(h.getClipboard(), "ha addons stop hamh");
  } finally {
    h.cleanup();
  }
}

// 5. Real UniHomePanel: data-bind retention across sc_gem_toggle_key & status push, form submit safety, Enter key, lazy dispatch, & tab switch key cleanup
{
  const sent = [];
  const panel = new P.UniHomePanel();
  panel._hass = {
    language: "zh-Hans",
    states: {},
    connection: {
      sendMessagePromise: async (m) => {
        sent.push(m);
        if (m.type === P.WS.SMARTCORE_STATUS) {
          return {
            runtime_running: false,
            hap: { running: false },
            matter: { running: false, listen_port: 5540 },
            gemini: { enabled: false, protocol: "auto", model: "gemini-2.5-flash", local_fast_intent: true, metrics: {} },
          };
        }
        if (m.type === P.WS.SMARTCORE_GEMINI_ACTION && m.action === "test_fast_intent") {
          return { ok: true, answer: `OK:${m.text}:${m.lang}`, used_fast_intent: true, latency_us: 120 };
        }
        return { ok: true };
      },
      subscribeMessage: async () => () => {},
    },
  };
  panel._mods = { ...panel._mods, smartcore: SC, ecosystems: Eco };

  // Bindings via _onInput & _onChange
  for (const [bind, val] of [
    ["lazy.smartcore.m_port", "5541"],
    ["lazy.smartcore.hamh_path", "/data/hamh"],
    ["lazy.smartcore.g_model", "gemini-2.5-pro"],
    ["lazy.smartcore.g_url", "https://api.example.invalid"],
    ["lazy.smartcore.g_key", "sk-secret-123"],
    ["lazy.smartcore.g_test_txt", "turn off lights"],
  ]) {
    panel._onInput({ target: { dataset: { bind }, value: val, type: "text", defaultValue: "" } });
  }
  panel._onChange({ target: { dataset: { bind: "lazy.smartcore.g_proto" }, value: "openai", type: "select-one" } });
  panel._onChange({ target: { dataset: { bind: "lazy.smartcore.g_en" }, checked: true, type: "checkbox" } });
  panel._onChange({ target: { dataset: { bind: "lazy.smartcore.g_fast" }, checked: false, type: "checkbox" } });

  const scDraft = panel._s.lazyDraft.smartcore;
  assert.equal(scDraft.m_port, "5541");
  assert.equal(scDraft.hamh_path, "/data/hamh");
  assert.equal(scDraft.g_proto, "openai");
  assert.equal(scDraft.g_model, "gemini-2.5-pro");
  assert.equal(scDraft.g_url, "https://api.example.invalid");
  assert.equal(scDraft.g_key, "sk-secret-123");
  assert.equal(scDraft.g_en, true);
  assert.equal(scDraft.g_fast, false);
  assert.equal(scDraft.g_test_txt, "turn off lights");

  // Dispatch via panel._act("lazy", ...) + toggle key + backend status push preserves draft
  await panel._act("lazy", { dataset: { mod: "smartcore", fn: "sc_tab", tab: "gemini" } });
  await panel._act("lazy", { dataset: { mod: "smartcore", fn: "sc_gem_toggle_key" } });
  panel._onPush({ event: "status", data: { counts: { devices: 1 } } });

  const gemHtml = SC.renderSmartCoreCard({ busy: panel._busy, esc: P.esc, icon: P.icon, lang: "zh", panel });
  assert.match(gemHtml, /data-bind="lazy\.smartcore\.g_key"/);
  assert.match(gemHtml, /value="sk-secret-123"/);
  assert.match(gemHtml, /type="text"[^>]*data-bind="lazy\.smartcore\.g_key"/);
  assert.match(gemHtml, /data-enter="lazy" data-mod="smartcore" data-fn="sc_gem_test"/);
  assert.match(gemHtml, /value="gemini-2\.5-pro"/);
  assert.match(gemHtml, /<option value="openai" selected>/);

  // Enter on #sc-gem-test triggers sc_gem_test with lang="zh"
  sent.length = 0;
  await panel._act("lazy", { dataset: { mod: "smartcore", fn: "sc_gem_test" } });
  const testMsg = sent.find((m) => m.type === P.WS.SMARTCORE_GEMINI_ACTION && m.action === "test_fast_intent");
  assert.ok(testMsg && testMsg.text === "turn off lights" && testMsg.lang === "zh");

  // sc_gem_save clears g_key and shows Saved toast
  sent.length = 0;
  await panel._act("lazy", { dataset: { mod: "smartcore", fn: "sc_gem_save" } });
  const saveMsg = sent.find((m) => m.type === P.WS.SMARTCORE_GEMINI_ACTION && m.action === "save");
  assert.ok(saveMsg && saveMsg.config.api_key === "sk-secret-123" && saveMsg.config.protocol === "openai" && saveMsg.config.enabled === true && saveMsg.config.local_fast_intent === false);
  assert.equal(panel._s.lazyDraft.smartcore.g_key, undefined, "g_key cleared after save");
  assert.equal(panel._s.toast, panel.t.saved);

  // Matter inputs carry data-bind="lazy.smartcore.*"
  await panel._act("lazy", { dataset: { mod: "smartcore", fn: "sc_tab", tab: "matter" } });
  const matHtml = SC.renderSmartCoreCard({ busy: panel._busy, esc: P.esc, icon: P.icon, lang: "en", panel });
  assert.match(matHtml, /data-bind="lazy\.smartcore\.m_port"/);
  assert.match(matHtml, /data-bind="lazy\.smartcore\.hamh_path"/);
  assert.match(matHtml, /value="5541"/);
  assert.match(matHtml, /value="\/data\/hamh"/);

  // Leaving bridge tab in ecosystems-view clears g_key & g_show_key
  panel._s.ecoTab = "bridge";
  panel._s.lazyDraft.smartcore.g_key = "temp-secret";
  panel._s.lazyDraft.smartcore.g_show_key = true;
  await panel._act("lazy", { dataset: { mod: "ecosystems", fn: "eco_tab", tab: "esphome" } });
  assert.equal(panel._s.lazyDraft.smartcore.g_key, undefined);
  assert.equal(panel._s.lazyDraft.smartcore.g_show_key, undefined);

  // Running Matter suppresses self-conflict error alert, shows active banner & compact imported HAMH row
  panel._s.lazyDraft.smartcore.status = {
    runtime_running: true,
    hap: { running: true, bridge_name: "HASS Bridge:21064", port: 21064, takeover_entry_id: "hk1", backups: { hk1: { source: "homeassistant_homekit" } }, metrics: { paired_clients_count: 3, accessory_count: 47 } },
    matter: { running: true, listen_port: 5540, node_label: "Zhonghong AC", imported_from_hamh: { bridge_id: "b1" }, fabrics: [], pairing: { manual_code: "34970112332", qr_code: "MT:TEST", qr_svg: '<?xml version="1.0" standalone="yes"?><svg xmlns="http://www.w3.org/2000/svg"></svg>' }, metrics: { bridged_devices: 6 } },
    legacy_hap: { homeassistant_homekit: [{ entry_id: "hk1", title: "HASS Bridge:21064", port: 21064, paired_count: 3, aid_count: 479, source: "homeassistant_homekit", disabled_by: "user" }], homebridge: [] },
    hamh_installs: [{ storage_path: "/tmp/hamh", bridges: [{ id: "b1", name: "Zhonghong AC", device_count: 6, port: 5540 }] }],
    port_conflict: { conflict: true, owned_by_smartcore: true, port: 5540, message: "should be hidden while running" },
  };
  await panel._act("lazy", { dataset: { mod: "smartcore", fn: "sc_tab", tab: "matter" } });
  const matRunHtml = SC.renderSmartCoreCard({ busy: panel._busy, esc: P.esc, icon: P.icon, lang: "zh-Hans", panel });
  assert.match(matRunHtml, /Rust Matter 1\.3 网桥运行中/);
  assert.match(matRunHtml, /6 桥接设备/);
  assert.match(matRunHtml, /<img src="data:image\/svg\+xml/i);
  assert.match(matRunHtml, /已导入 HAMH 规则/);
  assert.doesNotMatch(matRunHtml, /端口 UDP :5540 占用冲突/);
  await panel._act("lazy", { dataset: { mod: "smartcore", fn: "sc_tab", tab: "hap" } });
  const hapRunHtml = SC.renderSmartCoreCard({ busy: panel._busy, esc: P.esc, icon: P.icon, lang: "zh-Hans", panel });
  assert.match(hapRunHtml, /Rust HomeKit 原生桥运行中/);
  assert.match(hapRunHtml, /已接管/);
  assert.match(hapRunHtml, /开启按房间自动分桥/);

  // Opt-in per-room bridge toggle & sync WS actions
  const sentActions = [];
  panel._hass.connection.sendMessagePromise = async (payload) => {
    sentActions.push(payload);
    return { ok: true, hap: { running: true, room_bridges_enabled: true, bridges: [] }, bridges: [] };
  };
  const prevConfirm = globalThis.window.confirm;
  globalThis.window.confirm = () => true;
  try {
    await panel._act("lazy", { dataset: { mod: "smartcore", fn: "sc_hap_room_toggle", next: "1" } });
    assert.ok(sentActions.some((p) => p.type === P.WS.SMARTCORE_HAP_ACTION && p.action === "set_room_bridges" && p.enabled === true));
    await panel._act("lazy", { dataset: { mod: "smartcore", fn: "sc_hap_room_sync" } });
    assert.ok(sentActions.some((p) => p.type === P.WS.SMARTCORE_HAP_ACTION && p.action === "sync_room_bridges"));
  } finally {
    globalThis.window.confirm = prevConfirm;
  }

  // Error toast when WS returns { ok: false, error, detail }
  panel._hass.connection.sendMessagePromise = async () => ({ ok: false, error: "bad_gateway", detail: "boom" });
  await panel._act("lazy", { dataset: { mod: "smartcore", fn: "sc_hap_create" } });
  assert.equal(panel._s.toast, "bad_gateway: boom");

  // Submit listener prevents non-dialog form submission
  let normalPrevented = false;
  let dialogPrevented = false;
  panel.shadowRoot.addEventListener("submit", () => {});
  // Verify submit listener registered on panel.shadowRoot by checking source/behavior via a fresh panel with real listener capture
  const capListeners = {};
  const origAttach = HTMLElement.prototype.attachShadow;
  HTMLElement.prototype.attachShadow = function () {
    this.shadowRoot = {
      addEventListener(ev, fn) { capListeners[ev] = fn; },
      removeEventListener() {},
      querySelector() { return null; },
      querySelectorAll() { return []; },
      activeElement: null,
    };
    return this.shadowRoot;
  };
  try {
    const pSub = new P.UniHomePanel();
    assert.equal(typeof capListeners.submit, "function");
    capListeners.submit({ target: { method: "get" }, preventDefault() { normalPrevented = true; } });
    capListeners.submit({ target: { method: "dialog" }, preventDefault() { dialogPrevented = true; } });
    assert.equal(normalPrevented, true, "non-dialog submit prevented");
    assert.equal(dialogPrevented, false, "dialog submit allowed");
    pSub.disconnectedCallback();
  } finally {
    HTMLElement.prototype.attachShadow = origAttach;
  }

  panel.disconnectedCallback();
}

console.log(JSON.stringify({ ok: true }));
"""
    r = subprocess.run(
        ["node", "--import", str(SHIM), "--input-type=module", "-e", script, str(FE)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert r.returncode == 0, r.stderr + r.stdout
    assert json.loads(r.stdout.strip().splitlines()[-1]) == {"ok": True}
