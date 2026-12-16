/* SmartCore Omni-Gateway frontend sub-console (HAP + Matter Bridge + Gemini Home).
 * Built with Modern Web Guidance: accessible role="tablist" with underline indicator,
 * native <dialog> showModal() destructive confirmations, semantic <form> inputs with
 * <label for>, aria-describedby, autocomplete="off", and aria-pressed secret toggle.
 */
import { esc as _esc } from "./view-utils.js";

const SC_CSS = `
.sc-card{margin-top:14px}
.sc-tablist{display:flex;gap:4px;border-bottom:1px solid var(--divider-color,rgba(127,127,127,.22));margin:8px 0 14px;overflow-x:auto}
.sc-tab{position:relative;background:none;border:0;color:var(--secondary-text-color,#6b7280);padding:9px 14px;font:inherit;font-size:13px;font-weight:600;cursor:pointer;flex:none;white-space:nowrap}
.sc-tab:focus-visible{outline:2px solid var(--primary-color,#0b57d0);outline-offset:-2px;border-radius:6px}
.sc-tab[aria-selected="true"]{color:var(--primary-color,#0b57d0)}
.sc-tab[aria-selected="true"]::after{content:"";position:absolute;inset:auto 0 0;border-block-end:3px solid var(--primary-color,#0b57d0)}
.sc-qr{display:flex;gap:14px;align-items:center;flex-wrap:wrap;padding:12px;border:1px solid var(--divider-color,rgba(127,127,127,.22));border-radius:10px;background:var(--card-background-color,#fff)}
.sc-qr svg{width:136px;height:136px;background:#fff;padding:6px;border-radius:8px;flex:none}
.sc-alert{padding:10px 12px;border-radius:8px;border:1px solid;margin:10px 0;font-size:13px}
.sc-alert.warn{background:rgba(245,158,11,.10);border-color:rgba(245,158,11,.45)}
.sc-alert.ok{background:rgba(16,185,129,.10);border-color:rgba(16,185,129,.4)}
.sc-alert.err{background:rgba(239,68,68,.10);border-color:rgba(239,68,68,.4)}
.sc-form{display:grid;gap:10px}
.sc-field{display:flex;flex-direction:column;gap:4px}
.sc-field label{font-size:12px;font-weight:600;color:var(--secondary-text-color,#6b7280)}
.sc-field input,.sc-field select{font:inherit;padding:8px 10px;border-radius:8px;border:1px solid var(--divider-color,rgba(127,127,127,.3));background:var(--card-background-color,transparent);color:inherit;min-height:38px;box-sizing:border-box}
.sc-field input:focus-visible,.sc-field select:focus-visible{outline:2px solid var(--primary-color,#0b57d0);outline-offset:1px}
.sc-hint{font-size:11.5px;color:var(--secondary-text-color,#6b7280)}
.sc-pwd-row{display:flex;gap:6px;align-items:center}
.sc-pwd-row input{flex:1}
dialog.sc-dlg{border:1px solid var(--divider-color,rgba(127,127,127,.3));border-radius:12px;padding:18px 20px;max-width:440px;width:calc(100% - 32px);background:var(--card-background-color,#fff);color:var(--primary-text-color,#111)}
dialog.sc-dlg:modal{overscroll-behavior:contain}
dialog.sc-dlg::backdrop{background:rgba(0,0,0,.48);overflow:hidden;overscroll-behavior:contain}
dialog.sc-dlg h3{margin:0 0 8px;font-size:16px}
dialog.sc-dlg .sc-dlg-acts{display:flex;justify-content:flex-end;gap:8px;margin-top:16px}
`;

function _ensureCss(panel) {
  const sr = panel?.shadowRoot;
  if (!sr || sr.querySelector("style[data-uh-smartcore-css]")) return;
  const st = document.createElement("style");
  st.setAttribute("data-uh-smartcore-css", "1");
  st.textContent = SC_CSS;
  sr.appendChild(st);
}

function _draft(panel) {
  if (!panel || typeof panel !== "object") return {};
  const s = (panel._s = panel._s || {});
  const ld = (s.lazyDraft = s.lazyDraft || {});
  return (ld.smartcore = ld.smartcore || {});
}

export function renderSmartCoreCard({ busy, esc = _esc, icon, lang, panel }) {
  _ensureCss(panel);
  const _icon = typeof icon === "function" ? icon : () => "";
  const d = _draft(panel);
  const isZh = String(lang || "zh").toLowerCase().startsWith("zh");
  const st = d.status || null;
  const tab = d.tab || "hap";
  const scBusy = !!(busy && busy.has("smartcore"));

  const t = {
    title: isZh ? "SmartCore 三合一原生内核网桥" : "SmartCore Native Omni-Gateway",
    sub: isZh
      ? "单 Rust 扩展直连：HomeKit 无损夺舍 + 纯原生 Matter Bridge + Gemini Home 语义中枢"
      : "Single Rust abi3 Core: Zero-Re-Pair HomeKit + Native Matter Bridge + Gemini Home",
    refresh: isZh ? "刷新状态" : "Refresh",
    t_hap: isZh ? "HomeKit 原生桥" : "HomeKit Bridge",
    t_matter: isZh ? "Matter / Google Home" : "Matter Bridge",
    t_gemini: isZh ? "Gemini Home 语义引擎" : "Gemini Home",
  };

  const hap = (st && st.hap) || {};
  const matter = (st && st.matter) || {};
  const gemini = (st && st.gemini) || {};
  const sb = (st && st.switchboard) || {};
  const legacyHap = st && st.legacy_hap ? st.legacy_hap : null;
  const hamhList = (st && Array.isArray(st.hamh_installs) && st.hamh_installs) || [];
  const portConflict = (matter && matter.port_conflict) || (st && st.port_conflict) || null;

  const hapPanel = (() => {
    const haItems = (legacyHap && legacyHap.homeassistant_homekit) || [];
    const hbItems = (legacyHap && legacyHap.homebridge) || [];
    const allLegacy = [...haItems, ...hbItems];
    const legacyHtml = allLegacy.length
      ? allLegacy
          .map(
            (b) => `<div class="row"><div class="name"><b>${esc(b.title || b.entry_id)}</b>
            <span class="pill">${esc(b.source === "homebridge" ? "Homebridge" : "HA HomeKit")}</span>
            <small><code>${esc(b.mac || "")}</code> · :${esc(b.port)} · ${esc(b.paired_count || 0)} ${isZh ? "已配对端" : "paired"} · ${esc(b.aid_count || 0)} AIDs</small></div>
            <button type="button" class="btn sm pri" data-a="lazy" data-mod="smartcore" data-fn="sc_hap_takeover_confirm" data-eid="${esc(b.entry_id)}" data-src="${esc(b.source)}" ${scBusy ? "disabled" : ""}>${isZh ? "一键无损夺舍" : "Lossless Takeover"}</button></div>`,
          )
          .join("")
      : `<p class="muted" style="font-size:12.5px">${isZh ? "点击“扫描存量桥接”检查本地 HA HomeKit 或 Homebridge 存档。" : "Click Scan Legacy Bridges to detect HA HomeKit or Homebridge persist/ state."}</p>`;

    const qrBlock = hap.setup_qr_svg
      ? `<div class="sc-qr mt8">${hap.setup_qr_svg}<div><b>${esc(hap.bridge_name || "SmartCore HAP")}</b><p class="muted" style="margin:4px 0"><code>${esc(hap.setup_uri || "")}</code></p><small>Port ${esc(hap.port || 0)} · Sessions ${esc(hap.metrics?.active_sessions || 0)} · 15ms Write Coalescing</small></div></div>`
      : "";

    return `
      <div class="acts mb8">
        <button type="button" class="btn sm" data-a="lazy" data-mod="smartcore" data-fn="sc_hap_scan" ${scBusy ? "disabled" : ""}>${_icon("magnify", 14)}${isZh ? "扫描存量桥接" : "Scan Legacy Bridges"}</button>
        <button type="button" class="btn sm pri" data-a="lazy" data-mod="smartcore" data-fn="sc_hap_create" ${scBusy ? "disabled" : ""}>${_icon("plus", 14)}${isZh ? "新建分桥" : "Create Bridge"}</button>
        ${hap.running ? `<button type="button" class="btn sm danger-ghost" data-a="lazy" data-mod="smartcore" data-fn="sc_hap_rollback_confirm" ${scBusy ? "disabled" : ""}>${isZh ? "一键回滚原桥" : "Rollback"}</button>` : ""}
      </div>
      ${legacyHtml}
      ${qrBlock}
    `;
  })();

  const matterPanel = (() => {
    const manualPath = d.hamh_path || "";
    const hamhHtml = hamhList.length
      ? hamhList
          .map((inst) =>
            (inst.bridges || [])
              .map(
                (b) => `<div class="sc-alert ok"><b>${isZh ? "发现旧版 home-assistant-matter-hub" : "Detected Legacy HAMH"}: ${esc(b.name)}</b>
                <div class="sc-hint">${esc(inst.launchd_label || inst.storage_path)} · ${esc(b.device_count || 0)} ${isZh ? "设备" : "devices"} · port ${esc(b.port)}</div>
                <div class="acts mt8"><button type="button" class="btn sm pri" data-a="lazy" data-mod="smartcore" data-fn="sc_matter_import_hamh" data-bid="${esc(b.id)}" data-path="${esc(inst.storage_path)}" ${scBusy ? "disabled" : ""}>${isZh ? "一键导入 HAMH 过滤规则与名称" : "Import HAMH Rules"}</button></div></div>`,
              )
              .join(""),
          )
          .join("")
      : "";

    const conflictHtml = portConflict?.conflict
      ? `<div class="sc-alert err" role="alert"><b>${isZh ? "端口 UDP :5540 占用冲突" : "UDP :5540 Port Conflict"}</b>
        <div>${esc(portConflict.message || "")}</div>
        ${portConflict.stop_command ? `<div class="mt8"><code>${esc(portConflict.stop_command)}</code> <button type="button" class="btn sm" data-a="lazy" data-mod="smartcore" data-fn="sc_copy_stop" data-cmd="${esc(portConflict.stop_command)}">${isZh ? "复制停用命令" : "Copy Stop Command"}</button></div>` : ""}
        <div class="acts mt8"><button type="button" class="btn sm pri" data-a="lazy" data-mod="smartcore" data-fn="sc_matter_start" ${scBusy ? "disabled" : ""}>${isZh ? "重新检测并接管 :5540" : "Recheck & Take Over :5540"}</button></div></div>`
      : "";

    const pairing = matter.pairing || {};
    const pairingHtml = pairing.qr_svg
      ? `<div class="sc-qr mt8">${pairing.qr_svg}<div><b>${isZh ? "Matter 1.3 配网码 (Google Home / Apple Home 通用)" : "Matter 1.3 Commissioning"}</b>
        <p style="margin:4px 0"><code>${esc(pairing.manual_code || "")}</code></p>
        <div class="sc-hint">${esc(pairing.qr_code || "")}</div>
        <div class="acts mt8"><button type="button" class="btn sm pri" data-a="lazy" data-mod="smartcore" data-fn="sc_matter_ecm" ${scBusy ? "disabled" : ""}>${isZh ? "开启多生态增配窗口 (ECM)" : "Open Multi-Admin Window"}</button></div></div></div>`
      : "";

    const fabrics = Array.isArray(matter.fabrics) ? matter.fabrics : [];
    const fabricsHtml = fabrics.length
      ? `<div class="mt8"><b>${isZh ? "已绑定生态 Fabrics" : "Bound Fabrics"} (${fabrics.length})</b>${fabrics
          .map(
            (f) => `<div class="row"><div class="name"><b>${esc(f.label || `Fabric #${f.fabric_index}`)}</b><small>Index ${esc(f.fabric_index)} · VID ${esc(f.vendor_id)}</small></div>
            <button type="button" class="btn sm danger-ghost" data-a="lazy" data-mod="smartcore" data-fn="sc_matter_rm_fabric_confirm" data-fidx="${esc(f.fabric_index)}" ${scBusy ? "disabled" : ""}>${isZh ? "移除 Fabric" : "Remove"}</button></div>`,
          )
          .join("")}</div>`
      : "";

    return `
      ${hamhHtml}
      ${conflictHtml}
      <form class="sc-form" id="sc-matter-form">
        <div class="form-grid">
          <div class="sc-field"><label for="sc-mat-port">${isZh ? "Matter UDP 端口" : "Matter UDP Port"}</label><input id="sc-mat-port" name="listen_port" type="text" inputmode="numeric" value="${esc(d.m_port ?? matter.listen_port ?? 5540)}" aria-describedby="sc-mat-port-h"><span id="sc-mat-port-h" class="sc-hint">${isZh ? "标准 Matter 端口 5540（IPv4/IPv6 双栈）" : "Standard Matter UDP port 5540"}</span></div>
          <div class="sc-field"><label for="sc-hamh-path">${isZh ? "手动指定 HAMH 数据目录（可选）" : "Manual HAMH Storage Path (optional)"}</label><input id="sc-hamh-path" name="hamh_path" type="text" autocomplete="off" autocorrect="off" autocapitalize="none" spellcheck="false" value="${esc(manualPath)}" placeholder="~/.home-assistant-matter-hub"></div>
        </div>
        <div class="acts">
          <button type="button" class="btn sm" data-a="lazy" data-mod="smartcore" data-fn="sc_matter_scan_hamh" ${scBusy ? "disabled" : ""}>${isZh ? "扫描 HAMH 存档" : "Scan HAMH"}</button>
          <button type="button" class="btn sm" data-a="lazy" data-mod="smartcore" data-fn="sc_matter_check_port" ${scBusy ? "disabled" : ""}>${isZh ? "检查 :5540 占用" : "Check :5540"}</button>
          ${matter.running
            ? `<button type="button" class="btn sm danger-ghost" data-a="lazy" data-mod="smartcore" data-fn="sc_matter_stop" ${scBusy ? "disabled" : ""}>${isZh ? "停止 Matter 桥" : "Stop Matter"}</button>`
            : `<button type="button" class="btn sm pri" data-a="lazy" data-mod="smartcore" data-fn="sc_matter_start" ${scBusy ? "disabled" : ""}>${isZh ? "启动 Rust Matter 网桥" : "Start Matter Bridge"}</button>`}
        </div>
      </form>
      ${pairingHtml}
      ${fabricsHtml}
    `;
  })();

  const geminiPanel = (() => {
    const showKey = !!d.g_show_key;
    const gMetrics = gemini.metrics || {};
    const fastTestRes = d.g_test_res || null;
    return `
      <form class="sc-form" id="sc-gemini-form">
        <div class="form-grid">
          <div class="sc-field"><label for="sc-gem-proto">${isZh ? "协议模式" : "Protocol"}</label><select id="sc-gem-proto" name="protocol"><option value="auto" ${(d.g_proto || gemini.protocol || "auto") === "auto" ? "selected" : ""}>auto</option><option value="gemini" ${(d.g_proto || gemini.protocol) === "gemini" ? "selected" : ""}>Google Gemini Native</option><option value="openai" ${(d.g_proto || gemini.protocol) === "openai" ? "selected" : ""}>OpenAI Compatible</option></select></div>
          <div class="sc-field"><label for="sc-gem-model">${isZh ? "模型" : "Model"}</label><input id="sc-gem-model" name="model" type="text" autocomplete="off" autocorrect="off" autocapitalize="none" spellcheck="false" value="${esc(d.g_model ?? gemini.model ?? "gemini-2.5-flash")}"></div>
          <div class="sc-field span2"><label for="sc-gem-url">${isZh ? "API Base URL" : "API Base URL"}</label><input id="sc-gem-url" name="base_url" type="url" autocomplete="off" autocorrect="off" autocapitalize="none" spellcheck="false" value="${esc(d.g_url ?? gemini.base_url ?? "https://generativelanguage.googleapis.com")}"></div>
          <div class="sc-field span2"><label for="sc-gem-key">${isZh ? "API Key" : "API Key"}</label><div class="sc-pwd-row"><input id="sc-gem-key" name="api_key" type="${showKey ? "text" : "password"}" autocomplete="off" placeholder="${gemini.key_set ? "***" : "AIza... / sk-..."}" value="${esc(d.g_key || "")}"><button type="button" class="btn sm" aria-pressed="${showKey}" data-a="lazy" data-mod="smartcore" data-fn="sc_gem_toggle_key">${isZh ? (showKey ? "隐藏" : "显示") : (showKey ? "Hide" : "Show")}</button></div></div>
        </div>
        <label class="tog-row"><input id="sc-gem-en" type="checkbox" role="switch" class="sw" ${gemini.enabled ? "checked" : ""}><span>${isZh ? "启用 SmartCore Gemini Home 原生对话代理" : "Enable SmartCore Gemini Home Conversation Agent"}</span></label>
        <label class="tog-row"><input id="sc-gem-fast" type="checkbox" role="switch" class="sw" ${gemini.local_fast_intent !== false ? "checked" : ""}><span>${isZh ? "开启本地 <0.5ms 快筛直通（零 Token 消耗）" : "Enable Local <0.5ms Fast-Intent Bypass"}</span></label>
        <div class="acts">
          <button type="button" class="btn sm pri" data-a="lazy" data-mod="smartcore" data-fn="sc_gem_save" ${scBusy ? "disabled" : ""}>${isZh ? "保存并应用" : "Save Gemini Config"}</button>
          <button type="button" class="btn sm" data-a="lazy" data-mod="smartcore" data-fn="sc_gem_sync" ${scBusy ? "disabled" : ""}>${isZh ? "同步 HA 设备与别名图" : "Sync HomeGraph"}</button>
        </div>
        <div class="sc-hint">${isZh ? "图谱设备" : "Graph Devices"}: ${esc(gMetrics.graph_devices || 0)} · ${isZh ? "Token 压缩率" : "Token Saved"}: ${esc((gMetrics.last_compression_pct || 0).toFixed(1))}% · ${isZh ? "快筛命中" : "Fast Hits"}: ${esc(gMetrics.fast_hits || 0)}</div>
        <div class="sc-field mt8"><label for="sc-gem-test">${isZh ? "测试本地快筛 / 指令" : "Test Fast-Intent / Command"}</label><div class="sc-pwd-row"><input id="sc-gem-test" name="test_text" type="text" placeholder="${isZh ? "关闭客厅所有灯" : "turn off all living room lights"}" value="${esc(d.g_test_txt || "")}"><button type="button" class="btn sm pri" data-a="lazy" data-mod="smartcore" data-fn="sc_gem_test" ${scBusy ? "disabled" : ""}>${isZh ? "本地测速" : "Test"}</button></div></div>
        ${fastTestRes ? `<div class="sc-alert ok">${esc(fastTestRes.answer || "")} <small>(${esc(fastTestRes.latency_us || 0)} us · fast=${esc(!!fastTestRes.used_fast_intent)})</small></div>` : ""}
      </form>
    `;
  })();

  const dlg = d.confirm_dlg || null;
  const dialogHtml = dlg
    ? `<dialog class="sc-dlg" id="sc-confirm-dlg" aria-labelledby="sc-dlg-title">
        <h3 id="sc-dlg-title">${esc(dlg.title)}</h3>
        <p>${esc(dlg.body)}</p>
        <form method="dialog" class="sc-dlg-acts">
          <button value="cancel" class="btn sm" autofocus>${isZh ? "取消" : "Cancel"}</button>
          <button value="confirm" class="btn sm pri">${esc(dlg.okLabel)}</button>
        </form>
      </dialog>`
    : "";

  return `
<article class="card sc-card">
  <h2>${_icon("memory", 20)}<span>${esc(t.title)}</span>
    <span class="pill ${st?.runtime_running ? "ok" : ""}">${st?.runtime_running ? "Tokio Active" : "Lazy Idle"}</span>
    <span class="pill num">FastPath ${esc(sb.fast_path_commands || 0)} · EchoGuard ${esc(sb.echo_suppressed || 0)}</span>
    <span class="sp"></span>
    <button type="button" class="btn sm" data-a="lazy" data-mod="smartcore" data-fn="sc_refresh" ${scBusy ? "disabled" : ""}>${_icon("refresh", 14, scBusy ? "spin" : "")}${esc(t.refresh)}</button>
  </h2>
  <p class="muted" style="margin:0 0 8px;font-size:12.5px">${esc(t.sub)}</p>
  <div class="sc-tablist" role="tablist" aria-label="SmartCore Gateways">
    <button type="button" role="tab" id="sc-tab-hap" class="sc-tab" aria-selected="${tab === "hap"}" data-a="lazy" data-mod="smartcore" data-fn="sc_tab" data-tab="hap">${esc(t.t_hap)}</button>
    <button type="button" role="tab" id="sc-tab-matter" class="sc-tab" aria-selected="${tab === "matter"}" data-a="lazy" data-mod="smartcore" data-fn="sc_tab" data-tab="matter">${esc(t.t_matter)}</button>
    <button type="button" role="tab" id="sc-tab-gemini" class="sc-tab" aria-selected="${tab === "gemini"}" data-a="lazy" data-mod="smartcore" data-fn="sc_tab" data-tab="gemini">${esc(t.t_gemini)}</button>
  </div>
  <div role="tabpanel" aria-labelledby="sc-tab-hap" ${tab === "hap" ? 'tabindex="0"' : "hidden"}>${hapPanel}</div>
  <div role="tabpanel" aria-labelledby="sc-tab-matter" ${tab === "matter" ? 'tabindex="0"' : "hidden"}>${matterPanel}</div>
  <div role="tabpanel" aria-labelledby="sc-tab-gemini" ${tab === "gemini" ? 'tabindex="0"' : "hidden"}>${geminiPanel}</div>
  ${dialogHtml}
</article>`;
}

async function _confirmModal(panel, dlgSpec) {
  const d = _draft(panel);
  d.confirm_dlg = dlgSpec;
  panel._render();
  const dlg = panel.shadowRoot?.getElementById("sc-confirm-dlg");
  if (!dlg || typeof dlg.showModal !== "function") {
    d.confirm_dlg = null;
    return true;
  }
  return await new Promise((resolve) => {
    dlg.addEventListener(
      "close",
      () => {
        const rv = dlg.returnValue;
        dlg.returnValue = "";
        d.confirm_dlg = null;
        panel._render();
        resolve(rv === "confirm");
      },
      { once: true },
    );
    dlg.showModal();
  });
}

export async function handleSmartCoreAction({ fn, ds, panel, WS }) {
  const d = _draft(panel);
  const busy = (panel._busy = panel._busy || new Set());
  const runBusy = async (work) => {
    busy.add("smartcore");
    panel._render();
    try {
      await work();
    } finally {
      busy.delete("smartcore");
      panel._render();
    }
  };
  const refresh = async () => {
    d.status = await panel._ws(WS.SMARTCORE_STATUS, {});
  };

  if (fn === "sc_tab") {
    d.tab = ds?.tab || "hap";
    return panel._render();
  }
  if (fn === "sc_gem_toggle_key") {
    d.g_show_key = !d.g_show_key;
    return panel._render();
  }
  if (fn === "sc_copy_stop" && ds?.cmd) {
    if (navigator?.clipboard?.writeText) await navigator.clipboard.writeText(ds.cmd);
    panel._toast?.(ds.cmd);
    return;
  }
  if (fn === "sc_refresh") return runBusy(refresh);
  if (fn === "sc_hap_scan") {
    return runBusy(async () => {
      const res = await panel._ws(WS.SMARTCORE_HAP_ACTION, { action: "scan" });
      d.status = { ...(d.status || {}), legacy_hap: res };
    });
  }
  if (fn === "sc_hap_takeover_confirm") {
    const ok = await _confirmModal(panel, {
      title: "确认无损夺舍原 HomeKit 桥",
      body: `将自动备份原存档并停用旧 HA HomeKit 条目 (${ds?.eid || ""})，由 SmartCore Rust HAP 原地接管同一端口与已配对客户端。`,
      okLabel: "确认夺舍",
    });
    if (!ok) return;
    return runBusy(async () => {
      await panel._ws(WS.SMARTCORE_HAP_ACTION, {
        action: "takeover",
        entry_id: ds?.eid || "",
        source: ds?.src || "homeassistant_homekit",
      });
      await refresh();
    });
  }
  if (fn === "sc_hap_rollback_confirm") {
    const ok = await _confirmModal(panel, {
      title: "确认回滚原 HA HomeKit 桥",
      body: "将停止 SmartCore Rust HAP 并将最新配对密钥同步回原 HA HomeKit。",
      okLabel: "确认回滚",
    });
    if (!ok) return;
    return runBusy(async () => {
      await panel._ws(WS.SMARTCORE_HAP_ACTION, { action: "rollback" });
      await refresh();
    });
  }
  if (fn === "sc_hap_create") {
    return runBusy(async () => {
      await panel._ws(WS.SMARTCORE_HAP_ACTION, { action: "create_bridge" });
      await refresh();
    });
  }
  if (fn === "sc_matter_scan_hamh") {
    const mp = panel.shadowRoot?.getElementById("sc-hamh-path")?.value || "";
    d.hamh_path = mp;
    return runBusy(async () => {
      const r = await panel._ws(WS.SMARTCORE_MATTER_ACTION, { action: "scan_hamh", storage_path: mp });
      d.status = { ...(d.status || {}), hamh_installs: r.installs || [] };
    });
  }
  if (fn === "sc_matter_import_hamh") {
    return runBusy(async () => {
      await panel._ws(WS.SMARTCORE_MATTER_ACTION, {
        action: "import_hamh",
        bridge_id: ds?.bid || "",
        storage_path: ds?.path || d.hamh_path || "",
      });
      await refresh();
    });
  }
  if (fn === "sc_matter_check_port") {
    const portVal = parseInt(panel.shadowRoot?.getElementById("sc-mat-port")?.value || "5540", 10) || 5540;
    d.m_port = portVal;
    return runBusy(async () => {
      const r = await panel._ws(WS.SMARTCORE_MATTER_ACTION, { action: "check_port", port: portVal });
      d.status = { ...(d.status || {}), port_conflict: r };
    });
  }
  if (fn === "sc_matter_start") {
    const portVal = parseInt(panel.shadowRoot?.getElementById("sc-mat-port")?.value || "5540", 10) || 5540;
    d.m_port = portVal;
    return runBusy(async () => {
      await panel._ws(WS.SMARTCORE_MATTER_ACTION, { action: "start", port: portVal });
      await refresh();
    });
  }
  if (fn === "sc_matter_stop") {
    return runBusy(async () => {
      await panel._ws(WS.SMARTCORE_MATTER_ACTION, { action: "stop" });
      await refresh();
    });
  }
  if (fn === "sc_matter_ecm") {
    return runBusy(async () => {
      await panel._ws(WS.SMARTCORE_MATTER_ACTION, { action: "open_commissioning" });
      await refresh();
    });
  }
  if (fn === "sc_matter_rm_fabric_confirm") {
    const fidx = parseInt(ds?.fidx || "0", 10);
    const ok = await _confirmModal(panel, {
      title: `移除 Fabric #${fidx}`,
      body: "移除后对应生态中枢需重新配网才能继续控制。",
      okLabel: "移除",
    });
    if (!ok) return;
    return runBusy(async () => {
      await panel._ws(WS.SMARTCORE_MATTER_ACTION, { action: "remove_fabric", fabric_index: fidx });
      await refresh();
    });
  }
  if (fn === "sc_gem_save") {
    const sr = panel.shadowRoot;
    const cfg = {
      enabled: !!sr?.getElementById("sc-gem-en")?.checked,
      local_fast_intent: !!sr?.getElementById("sc-gem-fast")?.checked,
      protocol: sr?.getElementById("sc-gem-proto")?.value || "auto",
      model: sr?.getElementById("sc-gem-model")?.value || "gemini-2.5-flash",
      base_url: sr?.getElementById("sc-gem-url")?.value || "",
    };
    const keyVal = sr?.getElementById("sc-gem-key")?.value || "";
    if (keyVal) cfg.api_key = keyVal;
    return runBusy(async () => {
      await panel._ws(WS.SMARTCORE_GEMINI_ACTION, { action: "save", config: cfg });
      await refresh();
    });
  }
  if (fn === "sc_gem_sync") {
    return runBusy(async () => {
      await panel._ws(WS.SMARTCORE_GEMINI_ACTION, { action: "sync_graph" });
      await refresh();
    });
  }
  if (fn === "sc_gem_test") {
    const txt = panel.shadowRoot?.getElementById("sc-gem-test")?.value || "";
    d.g_test_txt = txt;
    if (!txt.trim()) return;
    return runBusy(async () => {
      d.g_test_res = await panel._ws(WS.SMARTCORE_GEMINI_ACTION, { action: "test_fast_intent", text: txt });
    });
  }
}
