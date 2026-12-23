// Lazy-loaded multi-protocol hub, ESPHome, appliances, Haier, cameras, and Matter/Google/SmartCore bridge view.
import { renderSmartCoreCard } from "./smartcore-view.js";
import { renderBrandSetupDrawer, renderProactiveDiagnosticsCard } from "./ecosystem-wizard.js";
import { arcDraftKey, areClipUrlsFresh, bannerHtml, bumpClipCacheVersion, busyCall, COMMON_STATE_ZH, copyText, detailsBox, detailsCss, dotPill, draftOr, esc as _esc, fieldHtml, fmtClipBytes, fmtClipDuration, fmtClipEventType, fmtClipTime, fmtFloat, fmtIsoFinishTime, fmtOptionLabel, fmtScaledValUnit, fmtUnit, fmtUptime, getClipCacheVersion, handleRouterBleAction, hasValState, isClipUrlFresh, isZhLang, lazyDraft, loadingMarkup, NO_AUTO, openCameraArchive, openMoreInfo, opt, pickLocale, safeClipUrl, safeHrefUrl, safeImgSrc, safeSvgImg, startHaWebRtc, stopAllHaWebRtc, stopHaWebRtc, swRow, syncHaWebRtcVideo, useCss } from "./view-utils.js";
import { ECO_STATE_ZH, L, MB_DOMAINS, PROTO_ICONS, PROTO_ORDER, ecoPillCls, fmtEcoState, loc } from "./ecosystems-view-i18n.js";
import { ECO_CSS, _cleanEcoLabel, bf, bi, bs, eb, ecoBox, fsBlock, renderEntityControl, renderEntityRow, renderHaCards, renderMetaLine, subBox } from "./ecosystems-view-ui.js";
import { buildUnifiedCameras, renderUnifiedCameras } from "./ecosystems-view-cameras.js";
import { LAN_BRAND_META, LAN_BRAND_ORDER, renderHaierSection, renderLanBrandsCard, renderPanasonicChinaSection, renderProtocolCard } from "./ecosystems-view-protocols.js";
import { renderBridgeCard, renderMeshPoolCard, renderRouterWanCard } from "./ecosystems-view-bridges.js";
import { UNHANDLED, handleEcoMediaAction } from "./ecosystems-view-actions-media.js";
import { handleEcoCuratorAction } from "./ecosystems-view-actions-curator.js";
import { handleChange, handleEcoDevicesAction } from "./ecosystems-view-actions-devices.js";

export { fmtEcoState, handleChange };

export function renderEcosystems({ data, busy, esc = _esc, icon, lang, espDraft, draft, haierProbe, protoProbe, ecoTab, panel }) {
  const s = loc(lang);
  const isZh = isZhLang(lang);
  if (!data) {
    return loadingMarkup(icon, s.loading, esc);
  }
  const cssHtml = useCss(panel, "data-uh-ecosystems-css", ECO_CSS);
  const hd = draft || {};
  const counts = data.counts || {};
  const protos = data.protocols || {};
  const hasProtos = Object.keys(protos).length > 0;
  const tab = ecoTab || "";
  const show = (k) => !tab || tab === k;
  const protoTotal = (counts.thread || 0) + (counts.zigbee || 0) + (counts.aqara || 0) + (counts.matter || 0) + (counts.homekit || 0) + (counts.ble || 0) + (counts.lan_iot || 0);

  const tabBtn = (val, label, cnt) => `<button type="button" class="chip ${tab === val ? "on" : ""}" aria-pressed="${tab === val}" data-a="lazy" data-mod="ecosystems" data-fn="eco_tab" data-tab="${esc(val)}">${esc(label)}${cnt != null ? ` <span class="num">${esc(cnt)}</span>` : ""}</button>`;

  const lanBrandsCard = show("lan_brands") ? `${renderLanBrandsCard(data, hd, busy, s, esc, icon, isZh)}${renderRouterWanCard(data, hd, busy, s, esc, icon, isZh)}` : "";

  const protoCards = show("protocols") && hasProtos ? `
<article class="card">
  <h2>${icon("hub", 20)}<span>${esc(s.proto_title)}</span><span class="sp"></span><span class="pill pri num">${esc(protoTotal)} ${esc(s.devices)}</span></h2>
  <p class="muted" style="margin:0 0 12px;font-size:13px">${esc(s.proto_hint)}</p>
  <div class="grid g2 proto-grid">${PROTO_ORDER.filter((pid) => protos[pid]).map((pid) => renderProtocolCard(pid, protos[pid], s, { busy, draft: hd, protoProbe, esc, icon, isZh })).join("")}</div>
</article>` : "";

  const espCard = show("esphome") ? (() => {
    const esp = data.esphome || { enabled: true, yaml_dir: "", idle_ttl_s: 120, persistent: true, versions: {}, nodes: [] };
    const nodes = esp.nodes || [];
    const vers = esp.versions || {};
    const enabled = espDraft && espDraft.enabled !== undefined ? !!espDraft.enabled : (esp.enabled !== undefined ? !!esp.enabled : true);
    const yamlDir = espDraft && espDraft.yaml_dir !== undefined ? espDraft.yaml_dir : (esp.yaml_dir || "");
    const idleTtl = espDraft && espDraft.idle_ttl_s !== undefined ? espDraft.idle_ttl_s : (esp.idle_ttl_s || 120);
    const persistent = espDraft && espDraft.persistent !== undefined ? !!espDraft.persistent : (esp.persistent !== undefined ? !!esp.persistent : true);
    const coreBusy = busy && busy.has("esp_core");
    const nodeCards = enabled ? (nodes.length ? `<div class="grid eco-node-grid">${nodes.map((n) => {
      const isBusy = busy && busy.has(`esp:${n.node_id}`);
      const metricItems = Object.entries(n.metrics || {}).map(([k, m]) => {
        const label = s.metrics[k] || (m && m.name) || k;
        const raw = m && m.value !== undefined ? m.value : null;
        const rawUnit = (m && m.unit) || "";
        const scaled = hasValState(raw) ? fmtScaledValUnit(raw, rawUnit, { key: k, name: label, unit: rawUnit }, isZh) : null;
        const unit = scaled ? scaled.unit : (hasValState(raw) ? fmtUnit(rawUnit, isZh) : "");
        const val = k === "uptime" ? fmtUptime(raw, isZh) : `${raw == null || raw === "" ? "–" : (scaled ? scaled.val : fmtEcoState(raw, isZh))}${unit ? ` ${unit}` : ""}`;
        return { label, val };
      });
      if (!metricItems.length && (n.ha_entities || []).length) {
        for (const e of n.ha_entities.slice(0, 6)) {
          const scaled = hasValState(e.state) ? fmtScaledValUnit(e.state, e.unit, e, isZh) : null;
          const unit = scaled ? scaled.unit : (hasValState(e.state) ? fmtUnit(e.unit, isZh) : "");
          const val = `${scaled ? scaled.val : fmtEcoState(e.state, isZh)}${unit ? ` ${unit}` : ""}`;
          metricItems.push({ label: e.name || "–", val });
        }
      }
      const swList = n.switches || [];
      const sws = swList.map((sw) => {
        const actLbl = sw.state ? s.power_off : s.power_on;
        const shortName = String(sw.name || "").replace(/^[A-Z]\d+[a-z]?\.\s*/, "").trim();
        const btnLbl = swList.length > 1 && shortName ? `${shortName}·${actLbl}` : actLbl;
        return `<button type="button" class="btn sm ${sw.state ? "pri" : ""}" title="${esc(sw.name || "")}" data-a="lazy" data-mod="ecosystems" data-fn="esp_switch" data-node="${esc(n.node_id)}" data-ent="${esc(sw.name)}" data-next="${sw.state ? "0" : "1"}" ${isBusy ? "disabled" : ""}>${icon("power-socket-eu", 15)}${esc(btnLbl)}</button>`;
      }).join("");
      const roleSpec = n.mesh_role === "primary"
        ? { cls: "pri", lbl: isZh ? "主代理" : "Primary Proxy" }
        : (n.mesh_role === "secondary"
          ? { cls: "ok", lbl: isZh ? "备代理" : "Secondary Proxy" }
          : (n.mesh_role === "follower"
            ? { cls: "ok", lbl: isZh ? "备代理 · 协作" : "Backup Proxy" }
            : ((n.mesh_role === "standby" && n.connected) ? { cls: "", lbl: isZh ? "待命代理" : "Standby Proxy" } : null)));
      const meta = renderMetaLine([
        n.host ? `<code>${esc(n.host)}${n.port != null ? `:${esc(n.port)}` : ""}</code>` : "",
        n.esphome_version ? `<span class="num">v${esc(n.esphome_version)}</span>` : "",
        n.ble_proxy_capable ? `<span class="pill ok">${esc(s.esp_ble_proxy)}${n.ble_slots_free != null ? ` ${esc(n.ble_slots_free)}` : ""}</span>` : "",
        (n.ble_proxy_capable && roleSpec) ? `<span class="pill ${roleSpec.cls}">${esc(roleSpec.lbl)}</span>` : "",
        n.supports_mesh_service ? `<span class="pill ok">${esc(s.esp_mesh_adv)}</span>` : "",
        n.project ? esc(n.project) : "",
        n.ha_entity_count ? `<span class="num">${esc(n.ha_entity_count)} ${esc(s.entities)}</span>` : "",
      ]);
      const rows = metricItems.length >= 4
        ? `<div class="eco-node-metrics">${metricItems.map(({ label, val }) => `<div class="eco-nm"><span title="${esc(label)}">${esc(label)}</span><span class="num" title="${esc(val)}">${esc(val)}</span></div>`).join("")}</div>`
        : (metricItems.length
          ? `<div class="kv-rows">${metricItems.map(({ label, val }) => `<div class="kv"><span title="${esc(label)}">${esc(label)}</span><span class="num" title="${esc(val)}">${esc(val)}</span></div>`).join("")}</div>`
          : "");
      const nodeTitle = n.friendly_name || n.name || "–";
      return `<article class="card eco-node-card">
        <h2>${icon(n.ble_proxy_capable ? "access-point-network" : "power-socket-eu", 20)}<span class="eco-hd-title" title="${esc(nodeTitle)}">${esc(nodeTitle)}</span><span class="eco-hd-ctl"><span class="pill ${n.connected ? "ok" : ""}"><span class="dot" aria-hidden="true"></span>${esc(n.connected ? s.connected : s.idle)}</span></span></h2>
        ${meta}
        ${n.last_error ? bannerHtml(icon, "err", esc(n.last_error), { style: "margin:6px 0 8px", cls: "eco-err-msg", title: esc(n.last_error) }) : ""}
        ${rows}
        <div class="card-foot">
          ${eb(n.connected ? "esp_disconnect" : "esp_connect", esc(n.connected ? s.disconnect : s.connect), { cls: n.connected ? "" : "pri", ic: n.connected ? icon("lan-disconnect", 14) : (isBusy ? icon("refresh", 14, "spin") : icon("lan-connect", 14)), attrs: `data-node="${esc(n.node_id)}"`, dis: isBusy })}
          ${sws}
          ${n.yaml_path ? eb("esp_ota_update", esc(s.ota_update), { attrs: `data-node="${esc(n.node_id)}"`, dis: isBusy }) : ""}
          ${n.removable ? eb("esp_remove_node", esc(s.esp_remove), { cls: "danger-ghost", ic: icon("delete-outline", 14), attrs: `data-node="${esc(n.node_id)}" data-host="${esc(n.host || "")}"`, dis: isBusy }) : ""}
        </div>
      </article>`;
    }).join("")}</div>` : `<p class="muted">${esc(s.no_esp)}</p>`) : "";
    const scanCands = Array.isArray(hd.esp_scan_cands) ? hd.esp_scan_cands : null;
    const scanPanel = enabled ? ecoBox(icon, "plus", 15, esc(s.esp_add_title), `
        <div class="acts my8">${eb("esp_scan_nodes", esc(s.esp_scan), { cls: "pri", ic: coreBusy ? icon("refresh", 14, "spin") : icon("magnify", 14), dis: coreBusy })}</div>
        ${scanCands ? (scanCands.length ? `<div class="sub-card mb10"><div class="sub-card-body">
          <div class="eco-sub-hdr">${esc(s.esp_cand_title)} (${esc(scanCands.length)})</div>
          ${scanCands.map((c) => `<div class="row"><div class="name"><b>${esc(c.name || c.node_id || c.host)}</b>${c.ble_proxy_capable ? `<span class="pill ok">${esc(s.esp_ble_proxy)}</span>` : ""}${c.supports_mesh_service ? `<span class="pill ok">${esc(s.esp_mesh_adv)}</span>` : ""}<small><code>${esc(c.host)}:${esc(c.port ?? 6053)}</code>${c.mac ? ` · <code>${esc(c.mac)}</code>` : ""}${c.project ? ` · ${esc(c.project)}` : ""}</small></div>${c.already_added ? `<span class="pill ok">${esc(s.esp_added)}</span>` : eb("esp_add_cand", esc(s.esp_add_quick), { cls: "pri", ic: icon("plus", 14), attrs: `data-host="${esc(c.host)}" data-port="${esc(c.port ?? 6053)}" data-nid="${esc(c.node_id || "")}" data-name="${esc(c.name || "")}" data-mac="${esc(c.mac || "")}"` })}</div>`).join("")}
        </div></div>` : bannerHtml(icon, "", esc(s.probe_fail), { style: "margin-bottom:10px" })) : ""}
        <div class="form-grid">
          ${bf(esc, s.mp_host_ph, "esp_add_host", hd.esp_add_host || "", { ph: "10.0.0.60", attrs: `${NO_AUTO} inputmode="decimal"` })}
          ${bf(esc, s.haier_port, "esp_add_port", draftOr(hd, "esp_add_port", 6053), { type: "number", attrs: 'min="1" max="65535" inputmode="numeric"' })}
          ${bf(esc, s.mp_name_ph, "esp_add_name", hd.esp_add_name || "", { attrs: 'autocomplete="off"' })}
          ${bf(esc, s.mp_psk_ph, "esp_add_psk", hd.esp_add_psk || "", { type: "password", attrs: 'autocomplete="new-password"' })}
        </div>
        <div class="card-foot mt8">${eb("esp_add_node", esc(s.esp_add_btn), { cls: "pri", ic: icon("plus", 14), dis: coreBusy })}</div>`,
      { bind: "lazy.ecosystems.esp_add_open", open: !!(hd.esp_add_open || scanCands), style: "margin:12px 0" }) : "";
    const yamlFiles = Array.isArray(hd.esp_yaml_files) ? hd.esp_yaml_files : null;
    const yamlCur = String(hd.esp_yaml_file || "").trim();
    const yamlBusy = !!(busy && busy.has("esp_yaml"));
    const yamlV = hd.esp_yaml_val || null;
    const yamlTpls = isZh
      ? [["esp32_ble_mesh", "ESP32 蓝牙 Mesh 代理"], ["esp32_sensor", "ESP32 传感器"], ["esp8266_switch", "ESP8266 开关"]]
      : [["esp32_ble_mesh", "ESP32 BLE Mesh Proxy"], ["esp32_sensor", "ESP32 Sensor"], ["esp8266_switch", "ESP8266 Switch"]];
    const yamlPanel = enabled && yamlDir ? ecoBox(icon, "text-box-outline", 15, esc(s.esp_yaml_title), `
        <div class="acts my8">
          ${eb("esp_yaml_list", esc(s.esp_yaml_refresh), { cls: "pri", ic: icon("refresh", 14, yamlBusy ? "spin" : ""), dis: yamlBusy })}
        </div>
        <div class="form-grid mb8">
          ${bf(esc, s.esp_yaml_file, "esp_yaml_new_name", hd.esp_yaml_new_name || "", { ph: "living-sensor.yaml", attrs: NO_AUTO })}
          ${bs(esc, s.esp_yaml_tpl, "esp_yaml_tpl", draftOr(hd, "esp_yaml_tpl", "esp32_ble_mesh"), yamlTpls)}
        </div>
        <div class="acts mb8">
          ${eb("esp_yaml_create", esc(s.esp_yaml_create), { cls: "pri", ic: icon("plus", 14), dis: yamlBusy })}
        </div>
        ${hd.esp_yaml_err ? bannerHtml(icon, "err", esc(hd.esp_yaml_err), { style: "margin:0 0 8px" }) : ""}
        ${yamlFiles ? (yamlFiles.length ? `<div class="sub-card mb10"><div class="sub-card-body">
          ${yamlFiles.map((f) => `<div class="row"><div class="name"><b><code>${esc(f.filename)}</code></b>
            ${f.is_secret ? `<span class="pill warn">${esc(s.esp_yaml_secret)}</span>` : ""}
            ${f.is_include ? `<span class="pill">${esc(s.esp_yaml_inc)}</span>` : ""}
            ${f.has_ble_proxy ? `<span class="pill ok">${esc(s.esp_ble_proxy)}</span>` : ""}
            ${f.has_mesh_adv ? `<span class="pill ok">${esc(s.esp_mesh_adv)}</span>` : ""}
            <small>${f.friendly_name ? `${esc(f.friendly_name)} · ` : ""}${f.host ? `<code>${esc(f.host)}</code> · ` : ""}<span class="num">${esc(f.size ?? 0)} B</span></small></div>
            <span class="acts">
              ${!f.is_secret ? eb("esp_yaml_open", esc(s.esp_yaml_edit), { ic: icon("tune", 14), attrs: `data-file="${esc(f.filename)}"`, dis: yamlBusy }) : ""}
              ${!f.is_secret && !f.is_include ? eb("esp_yaml_validate", esc(s.esp_yaml_validate), { ic: icon("check", 14), attrs: `data-file="${esc(f.filename)}"`, dis: yamlBusy }) : ""}
              ${!f.is_secret && !f.is_include ? eb("esp_yaml_delete", "", { cls: "danger-ghost", ic: icon("delete-outline", 14), attrs: `data-file="${esc(f.filename)}"`, dis: yamlBusy }) : ""}
            </span></div>`).join("")}
        </div></div>` : `<p class="muted" style="margin:6px 0;font-size:12px">${esc(s.esp_yaml_none)}</p>`) : ""}
        ${yamlCur ? `<div class="sub-card"><div class="sub-card-body">
          <div class="eco-sub-hdr" style="display:flex;align-items:center;gap:8px"><code>${esc(yamlCur)}</code><span class="sp"></span>
            ${eb("esp_yaml_save", esc(s.save), { cls: "pri", ic: icon("check", 14), dis: yamlBusy })}
            ${eb("esp_yaml_validate", esc(s.esp_yaml_validate), { ic: icon("tune", 14), attrs: `data-file="${esc(yamlCur)}"`, dis: yamlBusy })}
            ${eb("esp_yaml_close", esc(s.esp_yaml_close), { dis: yamlBusy })}
          </div>
          <label class="field span2"><textarea class="mono" rows="16" spellcheck="false" data-bind="lazy.ecosystems.esp_yaml_content" style="width:100%;font-size:12px;line-height:1.45">${esc(hd.esp_yaml_content || "")}</textarea></label>
        </div></div>` : ""}
        ${yamlV ? bannerHtml(icon, yamlV.ok ? "ok" : "err", `${esc(yamlV.ok ? s.esp_yaml_valid_ok : (yamlV.error || s.esp_yaml_valid_fail))}${yamlV.output ? `<pre style="margin:6px 0 0;max-height:180px;overflow:auto">${esc(yamlV.output)}</pre>` : ""}`, { style: "margin-top:8px" }) : ""}`,
      { bind: "lazy.ecosystems.esp_yaml_open", open: !!(hd.esp_yaml_open || yamlFiles || yamlCur), style: "margin:12px 0" }) : "";
    const refreshBusy = !!(busy && busy.has("esp_refresh"));
    const upRes = hd.esp_upgrade_res || null;
    const upBanner = upRes ? bannerHtml(icon, upRes.ok ? "ok" : "err", esc(upRes.msg || ""), { style: "margin:0 0 12px" }) : "";
    return `
<article class="card ${tab ? "" : "mt"}">
  <h2>${icon("power-socket-eu", 20)}<span>${esc(s.esp_title)}</span>
    ${enabled
      ? `<span class="pill pri num">${counts.esphome_connected || 0} / ${counts.esphome || 0}</span>`
      : dotPill(esc(s.disabled_badge), "warn")}
    ${enabled && vers.cli_version ? `<span class="pill num">CLI ${esc(vers.cli_version)}</span>` : ""}
    ${enabled && vers.api_version ? `<span class="pill num">API ${esc(vers.api_version)}</span>` : ""}
    <span class="sp"></span>
    <span class="acts">
      ${enabled ? eb("esp_upgrade_core", esc(s.upgrade_core), { ic: coreBusy ? icon("refresh", 14, "spin") : "", dis: coreBusy }) : ""}
      ${eb("esp_refresh", esc(s.refresh), { ic: icon("refresh", 15, refreshBusy ? "spin" : ""), dis: refreshBusy })}
    </span>
  </h2>
  <p class="muted mb12" style="margin-top:0;font-size:13px">${esc(s.esp_hint)}</p>
  <div class="form-grid mb12">
    <div class="field span2">${swRow('data-bind="esp.enabled"', enabled, s.esp_enabled, esc)}</div>
    ${enabled ? `
    ${fieldHtml(esc(s.yaml_dir), `<input data-bind="esp.yaml_dir" value="${esc(yamlDir)}" placeholder="${esc(s.yaml_ph)}" ${NO_AUTO}>`)}
    ${fieldHtml(esc(s.idle_ttl), `<input type="number" data-bind="esp.idle_ttl_s" value="${esc(idleTtl)}" min="10" max="3600" inputmode="numeric">`)}
    <div class="field span2">${swRow('data-bind="esp.persistent"', persistent, s.persistent, esc)}</div>` : ""}
  </div>
  ${enabled ? `<p class="muted mb12" style="margin-top:0;font-size:12px">${esc(s.esp_arm_hint)}</p>` : `<p class="muted mb12" style="margin-top:0;font-size:13px">${esc(s.esp_disabled_hint)}</p>`}
  ${upBanner}
  <div class="card-foot" style="margin-bottom:${enabled ? "14px" : "0"}">
    <button type="button" class="btn sm pri" data-a="esp_save">${icon("check", 15)}${esc(s.save)}</button>
  </div>
  ${scanPanel}
  ${yamlPanel}
  ${nodeCards}
</article>${tab === "esphome" ? renderMeshPoolCard(data, hd, busy, s, esc, icon) : ""}`;
  })() : "";

  const appCard = show("appliances") ? (() => {
    const appSources = data.appliance_sources || {};
    const hcSrc = appSources.home_connect || {};
    const stSrc = appSources.smartthings || {};
    const haierSrc = appSources.haier || {};
    const haierCount = Number(haierSrc.count || (data.haier_lan || []).length || 0);
    const hcLanCnt = ((data.lan_brands?.brands?.homeconnect?.devices) || []).length;
    const srcPill = (src, count) => src.configured
      ? `<span class="pill ok num">${esc(s.app_ready)}${count ? ` (${count})` : ""}</span>`
      : `<span class="pill">${esc(s.app_via_ha)}</span>`;
    const appSourcesRow = `${bannerHtml(icon, "", esc(s.app_sources_hint), { style: "margin-bottom:10px" })}
    <div class="eco-grid mb12">
      <div class="sub-card" style="padding:10px 12px;display:flex;align-items:center;gap:8px;flex-wrap:wrap">
        <b>${esc(s.app_hc_name)}</b>${hcLanCnt > 0 ? `<span class="pill ok num">${esc(isZh ? `LAN 直连 (${hcLanCnt})` : `LAN Direct (${hcLanCnt})`)}</span>` : ""}${srcPill(hcSrc, hcSrc.count || 0)}<span class="sp"></span>
        <a class="btn sm" href="/config/integrations/dashboard/add?domain=home_connect" target="_top" rel="noopener noreferrer">${icon("plus", 14)}${esc(s.app_hc_add)}</a>
      </div>
      <div class="sub-card" style="padding:10px 12px;display:flex;align-items:center;gap:8px;flex-wrap:wrap">
        <b>${esc(s.app_st_name)}</b>${srcPill(stSrc, stSrc.count || 0)}<span class="sp"></span>
        <a class="btn sm" href="/config/integrations/dashboard/add?domain=smartthings" target="_top" rel="noopener noreferrer">${icon("plus", 14)}${esc(s.app_st_add)}</a>
      </div>
      <div class="sub-card" style="padding:10px 12px;display:flex;align-items:center;gap:8px;flex-wrap:wrap">
        <b>${esc(s.app_haier_name)}</b>${srcPill(haierSrc, haierCount)}<span class="sp"></span>
        <span class="muted" style="font-size:12px">${esc(s.app_haier_desc)}</span>
      </div>
    </div>`;

    const hcBusy = busy && busy.has("hc_lan");
    const hcOauthUrl = safeHrefUrl(hd.hc_oauth_url);
    const hcRes = hd.hc_res || null;
    const hcLanSec = ecoBox(icon, "lan-connect", 15, esc(s.hc_lan_title), `
        <div class="form-grid my10">
          ${bs(esc, s.hc_region, "hc_region", hd.hc_region || "cn", [["cn", "中国大陆 (api.home-connect.cn)"], ["eu", "Europe (EU)"], ["na", "North America (NA)"]])}
          ${bf(esc, s.hc_oauth_code, "hc_oauth_code", hd.hc_oauth_code || "", { fCls: "span2", ph: "hcauth://auth/prod?code=...", attrs: 'autocomplete="off"' })}
        </div>
        <div class="acts mb8">
          ${eb("hc_oauth_start", esc(s.hc_oauth_start), { ic: icon("lan-connect", 14), dis: hcBusy })}
          ${hcOauthUrl ? `<a class="btn sm pri" href="${esc(hcOauthUrl)}" target="_blank" rel="noopener noreferrer">${esc(s.hc_oauth_open)} ↗</a>` : ""}
          ${eb("hc_oauth_submit", esc(s.hc_oauth_submit), { cls: "pri", ic: icon("check", 14), dis: hcBusy || !hd.hc_oauth_code })}
        </div>
        <div class="form-grid mt8">
          ${fieldHtml(esc(s.hc_import_lbl), `<textarea rows="2" data-bind="lazy.ecosystems.hc_profile_raw" placeholder="{ ... } 或 Base64 .zip" spellcheck="false">${esc(hd.hc_profile_raw || "")}</textarea>`, "span2")}
        </div>
        <div class="acts mt8">
          ${eb("hc_import_profile", esc(s.hc_import_btn), { ic: icon("home-import-outline", 14), dis: hcBusy })}
          ${eb("eco_tab", `${esc(isZh ? "查看已配置的局域网直连设备" : "Manage Configured LAN Devices")}${hcLanCnt > 0 ? ` (${hcLanCnt})` : ""}`, { ic: icon("lan-connect", 14), attrs: 'data-tab="lan_brands"' })}
        </div>
        ${hcRes ? bannerHtml(icon, hcRes.ok ? "ok" : "err", `${esc(hcRes.msg || (hcRes.ok ? s.hc_oauth_ok : s.probe_fail))}${hcRes.ok && hcOauthUrl ? ` <a href="${esc(hcOauthUrl)}" target="_blank" rel="noopener noreferrer" style="text-decoration:underline;font-weight:600;margin-inline-start:6px">${esc(s.hc_oauth_open)} ↗</a>` : ""}`, { style: "margin-top:8px" }) : ""}`,
      { bind: "lazy.ecosystems.hc_open", open: !!hd.hc_open, pill: hcLanCnt > 0 ? `<span class="pill ok num">${hcLanCnt}</span>` : "", style: "margin-top:12px" });

    return `
<article class="card mt">
  <h2>${icon("home-automation", 20)}<span>${esc(s.appliances_title)}</span><span class="sp"></span><span class="pill pri num">${(data.appliances || []).length}</span></h2>
  ${appSourcesRow}
  ${renderHaCards(data.appliances || [], s.no_appliances, "home-automation", s, { esc, icon, isZh })}
  ${hcLanSec}
  ${renderPanasonicChinaSection(data, hd, busy, s, esc, icon, isZh)}
  ${renderHaierSection(data, hd, haierProbe, busy, s, esc, icon)}
</article>`;
  })() : "";

  const unifiedCams = buildUnifiedCameras(data);
  const camCard = show("cameras") ? (() => {
    const hkGuide = subBox(icon, false, `${icon("information-outline", 16)}<span>${esc(s.hk_guide_title)}</span>`, `<ul style="margin:0;padding-inline-start:18px;font-size:12.5px;display:grid;gap:6px">${(s.hk_guide_steps || []).map((step) => `<li>${esc(step)}</li>`).join("")}</ul>`, "", "margin-top:12px");
    const camGrid = renderUnifiedCameras(data, hd, busy, s, { esc, icon, isZh, rtcEid: hd.eco_rtc_eid || "", rtcSt: hd.eco_rtc_st || "", rtcErr: hd.eco_rtc_err || "", unified: unifiedCams, panel });
    return `
<article class="card mt">
  <h2>${icon("camera-outline", 20)}<span>${esc(s.cameras_title)}</span><span class="sp"></span><span class="pill pri num">${unifiedCams.length}</span></h2>
  ${camGrid}
  ${hkGuide}
</article>${!hasProtos && (data.ble || []).length ? `
<article class="card mt">
  <h2>${icon("bluetooth", 20)}<span>${esc(s.ble_title)}</span><span class="sp"></span><span class="pill pri num">${data.ble.length}</span></h2>
  ${renderHaCards(data.ble, s.no_ble, "bluetooth", s, { esc, icon, isZh })}
</article>` : ""}`;
  })() : "";

  const bridgeCard = show("bridge") ? `${renderSmartCoreCard({ busy, esc, icon, lang, panel })}${renderBridgeCard(data, hd, busy, s, esc, icon, tab, isZh)}` : "";

  return `${cssHtml}<div class="eco-page">${bannerHtml(icon, "", esc(s.zero_banner), { size: undefined })}
<div class="chips rooms">${tabBtn("", s.tab_all, null)}${tabBtn("lan_brands", s.tab_lan_brands, counts.lan_brands || 0)}${hasProtos ? tabBtn("protocols", s.tab_protocols, protoTotal) : ""}${tabBtn("esphome", s.tab_esphome, counts.esphome || 0)}${tabBtn("appliances", s.tab_appliances, counts.appliances || 0)}${tabBtn("cameras", s.tab_cameras, Math.max(counts.cameras || 0, unifiedCams.length))}${tabBtn("bridge", s.tab_bridge, null)}</div>
${(!tab || tab === "esphome" || tab === "bridge") ? renderProactiveDiagnosticsCard({ diag: hd.proactive_diag || data.proactive_diag || null, busy, esc, icon, lang, panel }) : ""}
${lanBrandsCard}
${protoCards}
${espCard}
${appCard}
${camCard}
${bridgeCard}${renderBrandSetupDrawer({ hd, brandOrder: LAN_BRAND_ORDER, brandMeta: LAN_BRAND_META, busy, esc, icon, lang, panel })}</div>`;
}


export async function handleAction({ fn, el, ds, panel, WS }) {
  const s = panel._s;
  const d = lazyDraft(panel, "ecosystems");
  const eco = (s.eco = s.eco || {});
  const locStr = loc(panel._effLang && panel._effLang());
  const ecoWs = (protocol, action, extra) => panel._ws(WS.ECOSYSTEM_ACTION, { protocol, action, ...extra });
  const espWs = (action, extra) => panel._ws(WS.ESPHOME_ACTION, { action, ...extra });
  const ctx = { fn, el, ds, panel, WS, s, d, eco, locStr, ecoWs, espWs };
  let res = await handleEcoMediaAction(ctx);
  if (res !== UNHANDLED) return res;
  res = await handleEcoCuratorAction(ctx);
  if (res !== UNHANDLED) return res;
  return handleEcoDevicesAction(ctx);
}
