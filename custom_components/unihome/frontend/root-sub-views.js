// Lazy-loaded root wizard, logs, import filters, keys, settings, and cloud views.
import { bannerHtml, copyText, esc as _esc, handleRouterBleAction, isZhLang, NO_AUTO, openCameraArchive, safeHrefUrl, safeImgSrc, useCss , groupBy } from "./view-utils.js";

const LOGS_CSS = `.logs{font-family:var(--code-font-family,monospace);font-size:12.5px;scrollbar-width:thin;scrollbar-color:color-mix(in oklab,var(--uh-sec) 40%,transparent) transparent;line-height:1.55;max-height:calc(100dvh - 300px);min-height:300px;overflow:auto;overflow-anchor:none;scrollbar-gutter:stable;overscroll-behavior:contain;padding:8px 0}.logs div{display:grid;grid-template-columns:auto auto 1fr;gap:10px;padding:1px 12px;white-space:pre-wrap;word-break:break-word}.logs div:hover{background:var(--um)}.logs .lv{font-weight:600;width:58px}.lv.INFO{color:var(--uh-pri)}.lv.DEBUG{color:var(--uh-sec)}.lv.WARNING{color:var(--uh-warn)}.lv.ERROR{color:var(--uh-err)}.log-diag{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-bottom:10px;font-size:12px}.log-diag .pill{font-size:11.5px}`;
export const SUB_CSS = `.qr{display:flex;align-items:center;flex-wrap:wrap;gap:20px}.qr img,.qr .ph{width:200px;height:200px;border-radius:12px;background:#fff;padding:8px;border:1px solid var(--uh-div);display:inline-flex;align-items:center;justify-content:center;color:var(--uh-sec)}.sticky-foot{position:sticky;bottom:calc(12px + env(safe-area-inset-bottom,0px));z-index:2;padding:12px 18px;border-radius:14px;background:color-mix(in oklab,var(--uh-s1) 94%,transparent);border:1px solid var(--upb);backdrop-filter:blur(12px);box-shadow:0 4px 16px light-dark(rgba(15,23,42,.08),rgba(0,0,0,.36))}.dirty{color:var(--uh-warn);font-size:13px}.kin{width:250px;font-family:var(--code-font-family,monospace);font-size:12.5px}.set{display:grid;grid-template-columns:minmax(0,1fr) minmax(150px,210px) 36px;gap:8px 12px;align-items:center;padding:11px 0;border-top:1px solid var(--uh-div)}.set:first-of-type{border-top:0}.set input[type=checkbox]{justify-self:end;display:block;margin-inline-start:auto;flex:none;appearance:none;position:relative;width:40px;height:22px;min-width:40px;min-height:0;padding:0;border-radius:999px;border:1.5px solid var(--uh-bdr);background:var(--um);cursor:pointer;transition:background .15s,border-color .15s}.set input[type=checkbox]::before{content:"";position:absolute;top:50%;left:2px;width:15px;height:15px;border-radius:50%;background:#fff;border:1px solid var(--uh-div);transform:translateY(-50%);transition:transform .15s}.set input[type=checkbox]:checked{background:var(--uh-pri);border-color:var(--uh-pri)}.set input[type=checkbox]:checked::before{transform:translate(18px,-50%);border-color:transparent}.set input[type=checkbox]:focus-visible{outline:2px solid var(--uh-pri);outline-offset:2px}.set b{font-weight:500;font-size:14px}.set small{display:block;font-size:12px;margin-top:2px;color:var(--uh-sec)}.set input:not([type=checkbox]),.set select{width:100%}.flt-sec{padding:14px 0;border-top:1px solid var(--uh-div)}.flt-sec:first-of-type{border-top:0;padding-top:4px}.flt-hd{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:10px}.flt-hd select{width:auto;min-height:32px;padding:4px 12px;font-size:12.5px;border-radius:999px;background:var(--uh-s2);border-color:var(--uh-div);font-weight:500}.chips label{position:relative;display:inline-flex;align-items:center;gap:5px;font-size:13px;font-weight:500;padding:6px 13px;min-height:34px;border-radius:999px;background:var(--uh-s2);border:1.5px solid var(--uh-div);color:var(--uh-pt);max-width:100%;overflow-wrap:anywhere;cursor:pointer;transition:background .15s,border-color .15s}.chips label:hover{border-color:var(--upb)}.chips label:is(.on,:has(:checked)){background:var(--us);border-color:var(--uh-pri);color:var(--uh-pri);font-weight:600}.chips label:is(.on,:has(:checked))::before{content:"✓";font-size:11.5px;font-weight:700}.chips label:has(:focus-visible){outline:2px solid var(--uh-pri);outline-offset:2px}.chips input{position:absolute;opacity:0;width:1px;height:1px;pointer-events:none}.btn{white-space:nowrap}.set.nav{display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px 16px}.set.nav>:first-child{flex:1 1 240px;min-inline-size:0}.rb-sec{margin-top:12px;padding-top:12px;border-top:1px solid var(--uh-div)}.rb-hdr{display:flex;align-items:center;gap:6px;font-weight:600;font-size:14px}.rb-rows{display:grid;gap:8px;margin-top:8px}.rb-row{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 12px;padding:10px 12px;border:1px solid var(--uh-div);border-radius:10px;background:var(--uh-s2)}.rb-row .name{flex:1 1 240px;min-inline-size:0}.rb-row .name small{display:block;font-size:12px;color:var(--uh-sec);margin-top:3px}.rb-pills{display:inline-flex;flex-wrap:wrap;gap:5px;margin-inline-start:6px;vertical-align:middle}.rb-togs{display:grid;gap:6px;margin-top:10px}.rb-acts{display:flex;flex-wrap:wrap;gap:6px}.mt8{margin-top:8px}.mt10{margin-top:10px}.set-tabs{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:14px}.set-pane[hidden]{display:none !important}.set-pane[data-pane="general"]{order:-1}.set-shortcuts{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}.set-opt-pills{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}@container(max-width:480px){.set{grid-template-columns:1fr auto}.set>:nth-child(2){grid-column:1/-1;grid-row:2}}@media(max-width:640px){.kform{flex-wrap:nowrap}.kin{flex:1;min-width:0;width:auto}}`;

export function renderLogs({ t, s, ls, LEVELS, opt, esc = _esc, icon, panel }) {
  const fmtT = (ts) => {
    if (!ts) return "";
    const d = new Date(ts * 1000);
    return isNaN(d) ? esc(ts) : d.toTimeString().slice(0, 8);
  };
  const isZh = isZhLang(panel?._effLang?.() || "");
  const bkLv = String(s.logBackendLevel || "").toUpperCase();
  const cfgLv = String(s.logConfiguredLevel || "WARNING").toUpperCase();
  const selIdx = LEVELS.indexOf(String(s.logLevel || "").toUpperCase());
  const bkIdx = LEVELS.indexOf(bkLv);
  const captureBlocked = !!(bkLv && selIdx >= 0 && bkIdx > selIdx);
  const captureBtn = bkLv === "DEBUG"
    ? `<button class="btn sm" data-a="log_set_level" data-level="RESET">${esc(isZh ? `恢复默认 (${cfgLv})` : `Reset (${cfgLv})`)}</button>`
    : `<button class="btn sm pri" data-a="log_set_level" data-level="DEBUG">${esc(isZh ? "开启 DEBUG 采集" : "Capture DEBUG")}</button>`;
  const warnBanner = captureBlocked
    ? bannerHtml(
      icon,
      "warn",
      `<span>${esc(isZh
        ? `当前后端日志采集级别为 ${bkLv}，因此低于 ${bkLv} 的日志（含 DEBUG）不会被记录，下拉框仅作前端筛选。`
        : `Backend log capture is currently ${bkLv}; records below ${bkLv} (including DEBUG) are not emitted yet.`)}</span> <button class="btn sm pri" data-a="log_set_level" data-level="${esc(s.logLevel)}">${esc(isZh ? `一键开启后端 ${s.logLevel} 采集` : `Enable ${s.logLevel} Capture`)}</button>`,
      { style: "margin:0 0 10px" },
    )
    : "";
  const st = s.logBleStats && s.logBleStats.available ? s.logBleStats : null;
  const diagRow = `<div class="log-diag">
    <span class="pill ${bkLv === "DEBUG" ? "ok" : ""}">${esc(isZh ? "后端采集" : "Backend")}: <b>${esc(bkLv || "–")}</b></span>
    ${st ? `
      <span class="pill num">BLE ${esc(st.frames ?? 0)}</span>
      <span class="pill num">${esc(isZh ? "已发布" : "Pub")} ${esc(st.published ?? 0)}</span>
      <span class="pill num">Mesh ${esc(st.mesh_messages ?? 0)}</span>
      <span class="pill ${st.heard_devices > 0 ? "ok" : ""} num">${esc(isZh ? "已收推" : "Heard")} ${esc(st.heard_devices ?? 0)}</span>
      ${st.no_key > 0 ? `<span class="pill warn num">${esc(isZh ? "缺密钥" : "No key")} ${esc(st.no_key)}</span>` : ""}
      ${st.conflicts > 0 ? `<span class="pill warn num">${esc(isZh ? "代理槽冲突" : "Slot conflict")} ${esc(st.conflicts)}</span>` : ""}
    ` : ""}
  </div>`;
  return `${useCss(panel, "data-uh-logs-css", LOGS_CSS)}<div class="toolbar"><select data-bind="logLevel" title="${t.logs_level}">${LEVELS.map((l) => opt(l, l, s.logLevel === l)).join("")}</select>${captureBtn}<div class="search">${icon("magnify")}<input type="search" data-bind="logQ" placeholder="${t.logs_filter}" value="${esc(s.logQ)}"></div><button class="btn sm ${s.follow ? "pri" : ""}" data-a="log_follow">${icon("chevron-right", 16)}${t.logs_follow}</button><button class="btn sm" data-a="log_copy">${t.logs_copy}</button><button class="btn sm" data-a="log_reload">${icon("refresh", 16)}</button></div>${diagRow}${warnBanner}<div class="card p0"><div class="logs">${ls.length ? ls.map((l) => `<div><span class="muted">${fmtT(l.ts)}</span><span class="lv ${esc(l.level)}">${esc(l.level)}</span><span><span class="muted">${esc(l.logger || "")}</span> ${esc(l.msg)}</span></div>`).join("") : `<p class="empty">${t.logs_empty}</p>`}</div></div>`;
}

const FCATS = ["rooms", "connection", "models", "devices"];

export function renderImport({ t, s, eq, opt, icon, esc = _esc, bn, panel }) {
  const f = s.flt;
  if (!f) return "";
  const d = f.draft;
  const ch = f.choices || {};
  const pv = f.preview || {};
  const dirty = !eq(d, f.saved);
  const chip = (bind, v, label, on) =>
    `<label class="${on ? "on" : ""}" title="${esc(v)}"><input type="checkbox" data-bind="${bind}" data-v="${esc(v)}" ${on ? "checked" : ""}>${esc(label)}</label>`;
  const homes = ch.homes || [];
  const selHomes = new Set(d.homes || []);
  const allDevs = ch.devices || [];
  const useHome = selHomes.size && allDevs.some((x) => x.home);
  const scoped = useHome ? allDevs.filter((x) => !x.home || selHomes.has(x.home)) : allDevs;
  const countMap = (key) => {
    const m = new Map();
    for (const x of scoped) if (x[key]) m.set(x[key], (m.get(x[key]) || 0) + 1);
    return [...m.entries()].sort((a, b) => a[0].localeCompare(b[0])).map(([value, count]) => ({ value, count }));
  };
  const devOpts = (selSet) => {
    const devs = useHome ? allDevs.filter((x) => !x.home || selHomes.has(x.home) || selSet.has(x.did)) : allDevs;
    const seen = new Set(devs.map((x) => x.did));
    return devs
      .map((x) => ({
        value: x.did,
        label: `${x.name}${x.room ? " · " + x.room : ""}${homes.length > 1 && x.home ? ` [${x.home}]` : ""}`,
      }))
      .concat([...selSet].filter((id) => !seen.has(id)).map((id) => ({ value: id, label: id })));
  };
  const cat = (c) => {
    const sel = new Set(d[c].items || []);
    let opts;
    if (c === "devices") {
      opts = devOpts(sel);
    } else {
      const base = useHome ? countMap(c === "rooms" ? "room" : c === "models" ? "model" : "connection") : ch[c] || [];
      const seen = new Set(base.map((x) => x.value));
      opts = base
        .concat([...sel].filter((v) => !seen.has(v)).map((v) => ({ value: v, count: 0 })))
        .map((x) => ({
          value: x.value,
          label: `${(c === "connection" && t["conn_" + x.value]) || (c === "models" && ch.model_names?.[x.value]) || x.value} (${x.count})`,
        }));
    }
    return `<div class="flt-sec"><div class="flt-hd"><b>${t["flt_" + c]}</b><select data-bind="flt.${c}.mode">${opt("exclude", t.flt_exclude, d[c].mode === "exclude")}${opt("include", t.flt_include, d[c].mode === "include")}</select></div><div class="chips">${opts.length ? opts.map((o) => chip(`flt.${c}.item`, o.value, o.label, sel.has(o.value))).join("") : `<span class="muted">–</span>`}</div></div>`;
  };
  const boSel = new Set(d.bridge_only || []);
  const boOpts = devOpts(boSel);
  const boChips = boOpts.length
    ? boOpts.map((o) => chip("flt.bridge_only", o.value, o.label, boSel.has(o.value))).join("")
    : `<span class="muted">–</span>`;
  return (
    useCss(panel, "data-uh-root-sub-css", SUB_CSS) +
    bn(t.flt_hint) +
    `<div class="card"><h2>${icon("home-automation")}${t.flt_homes}</h2><div class="chips">${homes.length ? homes.map((h) => chip("flt.home", h.value, `${h.value} (${h.count})`, (d.homes || []).includes(h.value))).join("") : `<span class="muted">${t.flt_no_homes}</span>`}</div><small class="muted">${t.flt_homes_hint}</small></div><div class="card mt"><h2>${icon("tune")}${t.flt_title}<span class="sp"></span><label class="muted">${t.flt_logic} <select data-bind="flt.logic">${opt("or", t.flt_or, d.logic === "or")}${opt("and", t.flt_and, d.logic === "and")}</select></label></h2>${FCATS.map(cat).join("")}</div><div class="card mt"><h2>${icon("lan-connect")}${esc(panel?._zh ? "仅桥接（不建 HA 实体）" : "Bridge Only (Skip HA Entities)")}</h2><small class="muted" style="display:block;margin-bottom:10px">${esc(panel?._zh ? "勾选后的设备不在 Home Assistant 创建 Python 实体与历史记录，但仍保留在 SmartCore 内核供 HomeKit / Matter / Gemini 毫秒级直控（大幅减少 HA 内存与数据库磨损）。" : "Checked devices skip Home Assistant Python entity & recorder creation while remaining available to HomeKit, Matter, and Gemini via SmartCore.")}</small><div class="chips">${boChips}</div></div><div class="card mt acts sticky-foot"><span class="num"><b>${pv.included ?? "–"}</b> / ${pv.total ?? "–"} ${t.flt_match}</span><span class="sp"></span>${dirty ? `<span class="dirty">● ${t.changed}</span><button class="btn" data-a="flt_discard">${t.cancel}</button>` : ""}<button class="btn pri" data-a="flt_save" ${dirty ? "" : "disabled"}>${t.save}</button></div>`
  );
}

export function renderKeys({ t, s, devs, deviceIcon, icon, esc = _esc, bn, zh, panel }) {
  const ble = devs.filter((d) => d.protocol === "ble" || d.protocol === "mesh" || d.protocol === "ble_mesh" || d.bindkey);
  return (
    useCss(panel, "data-uh-root-sub-css", SUB_CSS) +
    bn(t.keys_hint, "", "shield-key-outline") +
    `<div class="card"><h2>${icon("bluetooth")}${t.keys_title}<span class="sp"></span><span class="muted num">${ble.filter((d) => d.bindkey === "set").length} / ${ble.length}</span></h2>${
      ble.length
        ? ble
            .map((d) => {
              const has = d.bindkey === "set";
              const v = s.keyDraft[d.mac] || "";
              return `<div class="row">${icon(deviceIcon(d), 22, "muted")}<div class="name"><b>${esc(d.name || d.did)}</b><small title="${esc(d.model)}">${esc(d.model_name || d.model)} · ${t.mac} <code>${esc(d.mac || "–")}</code> · ${esc(t["conn_" + (d.protocol === "ble_mesh" ? "mesh" : d.protocol)] || d.protocol || "–")}</small></div>${
                has
                  ? `<span class="pill ok">${icon("key-variant", 14)}${t.key_set} · ${d.bindkey_source === "manual" ? t.key_source_manual : t.key_source_cloud}</span>`
                  : d.mac
                    ? `<div class="acts kform"><input class="kin" data-bind="key.${esc(d.mac)}" value="${esc(v)}" placeholder="${d.protocol === "ble" ? t.key_input : zh ? "网关自动解密 (可选)" : t.key_input}" maxlength="32" spellcheck="false" autocomplete="off"><button class="btn sm" data-a="key_save" data-mac="${esc(d.mac)}" ${/^[0-9a-fA-F]{32}$/.test(v) ? "" : "disabled"}>${t.save}</button></div>`
                    : `<span class="pill err">${t.key_missing}</span>`
              }</div>`;
            })
            .join("")
        : `<div class="empty">${icon("bluetooth", 40)}<p>${t.no_ble}</p></div>`
    }</div>`
  );
}

