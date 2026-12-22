// Slide-over desktop device inspector drawer CSS + extracted Light-Group manager submodule.
import { fieldHtml } from "./view-utils.js";

export const DRAWER_STYLES = `
dialog.dev-dlg.centered-modal:not(.ios-sheet){
  margin:auto;
  width:min(94vw,600px);
  max-width:600px;
  border-radius:24px;
  box-shadow:0 24px 64px rgba(15,23,42,.22),0 4px 16px rgba(15,23,42,.08);
}
dialog.dev-dlg:not(.ios-sheet)::backdrop{
  background:rgba(15,23,42,.36);
  backdrop-filter:blur(8px) saturate(1.12);
  -webkit-backdrop-filter:blur(8px) saturate(1.12);
}
@media (min-width:860px){
  dialog.dev-dlg.side-drawer::backdrop,.dlg-scrim.side-mode{
    background:transparent !important;
    backdrop-filter:none !important;
    -webkit-backdrop-filter:none !important;
  }
  dialog.dev-dlg.side-drawer:not(.ios-sheet){
    margin:12px 12px 12px auto;
    width:min(560px,calc(100vw - 24px));
    max-width:560px;
    height:calc(100vh - 24px);
    height:calc(100dvh - 24px);
    max-height:calc(100vh - 24px);
    max-height:calc(100dvh - 24px);
    border-radius:22px;
    box-shadow:-14px 0 42px rgba(15,23,42,.15),-1px 0 0 rgba(15,23,42,.06);
  }
  dialog.dev-dlg.side-drawer[open]:not(.ios-sheet){
    animation:uhDrawerIn .2s cubic-bezier(.22,1,.36,1);
  }
}
@keyframes uhDrawerIn{from{opacity:0;transform:translateX(26px)}to{opacity:1;transform:none}}
`;

const _LG_MAP_CACHE = new WeakMap();
const _LG_CAND_CACHE = new WeakMap();
const _LIGHT_SW_RE = /灯|light|lamp|strip|bulb|downlight|ceiling|spot|night|筒灯|射灯|台灯|灯带|吸顶灯/i;
const _SKIP_SW_RE = /lock|led|indicator|wireless|flex|inching|童锁|指示灯|无线|凌动|夜视|补光/i;

export function lightModeCaps(attrs, domain, isZh) {
  const caps = [];
  if (domain === "switch") return [isZh ? "开关" : "Switch"];
  const ms = Array.isArray(attrs?.supported_color_modes) ? attrs.supported_color_modes : [];
  if (ms.some((m) => ["rgb", "hs", "xy", "rgbw", "rgbww"].includes(m))) caps.push(isZh ? "彩光" : "RGB");
  if (ms.includes("color_temp")) caps.push(isZh ? "色温" : "CCT");
  if (ms.some((m) => ["brightness", "color_temp", "white"].includes(m))) caps.push(isZh ? "调光" : "Dim");
  if (!caps.length) caps.push(isZh ? "开关" : "On/Off");
  return caps;
}

export function authorizedDevices(panel) {
  if (Array.isArray(panel?._devs)) return panel._devs;
  const raw = panel?._s?.devices;
  return Array.isArray(raw) ? raw.filter((d) => d && !d.excluded) : [];
}

export function buildLightGroupMemberMap(panel) {
  const devs = Array.isArray(panel?._devs) ? panel._devs : null;
  const v = panel?._3 ?? 0;
  const hit = panel && typeof panel === "object" ? _LG_MAP_CACHE.get(panel) : null;
  if (devs && hit && hit.devs === devs && hit.v === v) return hit.val;
  const byEid = new Map();
  for (const dev of authorizedDevices(panel)) {
    if (!dev || !dev.did) continue;
    if (dev.protocol === "light_group" || String(dev.did).startsWith("group.uh_")) continue;
    for (const ent of dev.entities || []) {
      const eid = String(ent?.entity_id || "").trim().toLowerCase();
      if (!eid || byEid.has(eid)) continue;
      byEid.set(eid, { dev, ent });
    }
  }
  if (devs && panel && typeof panel === "object") _LG_MAP_CACHE.set(panel, { devs, v, val: byEid });
  return byEid;
}

export function resolveLightGroupMember(panel, rawEid) {
  const eid = String(rawEid || "").trim().toLowerCase();
  if (!eid) return null;
  const hit = buildLightGroupMemberMap(panel).get(eid);
  return hit && hit.dev?.did ? hit : null;
}

export function formatMemberLabel(ref, st, eid, isZh, cleanEntName) {
  if (!ref) return st?.attributes?.friendly_name || eid;
  const devName = ref.dev?.name || "";
  const entClean = ref.ent && typeof cleanEntName === "function" ? cleanEntName(ref.ent, isZh, devName) : (ref.ent?.name || "");
  if (devName && entClean && entClean !== devName && !["照明开关", "电源开关", "开关", "Light", "light", "Switch", "switch"].includes(entClean)) {
    return `${devName} · ${entClean}`;
  }
  return devName || entClean || eid;
}

export function cloneLgDraft(src) {
  const out = {};
  if (!src || typeof src !== "object") return out;
  for (const [k, v] of Object.entries(src)) {
    if (k === "lg_return" || k === "rtc_eid" || k === "rtc_state" || k === "rtc_err") continue;
    out[k] = Array.isArray(v) ? [...v] : v;
  }
  return out;
}

export function lightGroupCandEid(dev, e) {
  const eid = String(e?.entity_id || "").trim().toLowerCase();
  if (!eid || e.disabled) return "";
  const dom = eid.startsWith("light.") ? "light" : (eid.startsWith("switch.") ? "switch" : "");
  if (!dom) return "";
  if (dom === "switch") {
    const nm = `${dev.name || ""} ${e.name || ""} ${dev.model || ""}`;
    if (!_LIGHT_SW_RE.test(nm) || _SKIP_SW_RE.test(`${e.key || ""} ${e.name || ""}`)) return "";
  }
  return eid;
}

export function collectLightGroupCandidates(panel, isZh = true, cleanEntName = null) {
  const devs = Array.isArray(panel?._devs) ? panel._devs : null;
  const v = panel?._3 ?? 0;
  const hit = panel && typeof panel === "object" ? _LG_CAND_CACHE.get(panel) : null;
  const slot = isZh ? "zh" : "en";
  if (devs && hit && hit.devs === devs && hit.v === v && hit[slot]) return hit[slot];
  const allDevs = devs || authorizedDevices(panel);
  const states = panel?._hass?.states || {};
  const seen = new Set();
  const out = [];
  for (const dev of allDevs) {
    if (!dev || String(dev.did || "").startsWith("group.") || dev.protocol === "light_group" || dev.protocol === "mesh_group") continue;
    for (const e of dev.entities || []) {
      const eid = lightGroupCandEid(dev, e);
      if (!eid || seen.has(eid)) continue;
      const dom = eid.startsWith("switch.") ? "switch" : "light";
      seen.add(eid);
      const st = states[eid];
      const attrs = st?.attributes || e.attributes || {};
      const entClean = typeof cleanEntName === "function" ? cleanEntName(e, isZh, dev.name) : (e.name || "");
      const dispName = dev.name && entClean && entClean !== dev.name && !["照明开关", "Light", "light"].includes(entClean)
        ? `${dev.name} · ${entClean}`
        : (dev.name || entClean || eid);
      out.push({
        entity_id: eid,
        did: dev.did || "",
        name: dispName,
        room: String(dev.room || "").trim(),
        home: String(dev.home || "").trim(),
        domain: dom,
        caps: lightModeCaps(attrs, dom, isZh),
      });
    }
  }
  out.sort((a, b) => (a.room || "\uffff").localeCompare(b.room || "\uffff", "zh-CN") || a.name.localeCompare(b.name, "zh-CN"));
  if (devs && panel && typeof panel === "object") {
    const rec = hit && hit.devs === devs && hit.v === v ? hit : { devs, v };
    rec[slot] = out;
    _LG_CAND_CACHE.set(panel, rec);
  }
  return out;
}

export function renderLightGroupMembersControl(dev, panel, esc, icon, isZh, mode = "control", { s = {}, cleanEntName = null, iosGroup } = {}) {
  const isSettings = mode === "settings";
  const eids = Array.isArray(dev.light_group_entities) && dev.light_group_entities.length
    ? dev.light_group_entities
    : (dev.entities?.[0]?.attributes?.entity_id || []);
  if (!Array.isArray(eids) || !eids.length) return "";
  const states = panel?._hass?.states || {};
  const byEid = buildLightGroupMemberMap(panel);
  const rows = eids.map((rawEid) => {
    const eid = String(rawEid || "").trim().toLowerCase();
    const ref = byEid.get(eid) || null;
    const st = states[eid] || states[rawEid];
    const dom = eid.startsWith("switch.") ? "switch" : "light";
    const isOn = st?.state === "on";
    const unavail = !st || st.state === "unavailable" || (ref && ref.dev.online === false);
    const br = isOn && st?.attributes?.brightness != null ? ` ${Math.round((st.attributes.brightness / 255) * 100)}%` : "";
    const label = formatMemberLabel(ref, st, eid || rawEid, isZh, cleanEntName);
    const subParts = [];
    if (ref?.dev?.room) subParts.push(esc(ref.dev.room));
    if (!ref) subParts.push(`<span class="err">${esc(s.lg_member_unavail_tag || (isZh ? "未找到 / 无权限" : "Not found / No access"))}</span>`);
    if (!subParts.length || !ref || (ref.dev.entities || []).filter((e) => e.platform === "switch" || e.platform === "light").length > 1) {
      subParts.push(`<code>${esc(eid || rawEid)}</code>`);
    }
    const setLbl = s.lg_member_set || (isZh ? "设置" : "Settings");
    const setAria = `${setLbl}: ${label}`;
    return `<div class="ios-row lg-mem-row"><div class="ios-row-top lg-mem-top">
      <div class="ios-ic">${icon("lightbulb", 17, isOn ? "pri" : "muted")}</div>
      <div class="ios-info"><b>${esc(label)}</b><small>${subParts.join(" · ")}</small></div>
      <div class="lg-mem-acts">
        <span class="pill ${unavail ? "err" : (isOn ? "ok" : "")}">${esc(unavail ? (isZh ? "离线" : "Unavailable") : (isOn ? `${isZh ? "已开启" : "On"}${br}` : (isZh ? "已关闭" : "Off")))}</span>
        <button type="button" class="btn sm${isSettings ? " pri" : ""} lg-set-btn" data-a="lazy" data-mod="device" data-fn="lg_member_settings" data-eid="${esc(eid || rawEid)}" title="${esc(ref ? (s.lg_member_set_tip || setLbl) : (s.lg_member_missing || setLbl))}" aria-label="${esc(setAria)}">${icon("cog-outline", 14)}<span>${esc(setLbl)}</span></button>
        <button type="button" class="btn sm ${isOn ? "" : "pri"}" ${unavail ? "disabled" : ""} data-a="svc" data-domain="${dom}" data-svc="${isOn ? "turn_off" : "turn_on"}" data-eid="${esc(eid || rawEid)}">${esc(isOn ? (isZh ? "关闭" : "Off") : (isZh ? "开启" : "On"))}</button>
      </div>
    </div></div>`;
  }).join("");
  const hintRow = isSettings
    ? `<div class="ios-row hint"><small class="muted">${esc(isZh ? "点击成员右侧「设置」将进入该灯具的功能设置页，顶部提供一键返回当前灯组按钮。" : "Click Settings on a member to open its device settings with a 1-click return button at the top.")}</small></div>`
    : "";
  const heading = isSettings
    ? (isZh ? "成员灯具功能设置" : "Member Light Settings")
    : (isZh ? "组内成员灯具快捷控制" : "Member Lights");
  return iosGroup(
    icon("lightbulb", 15),
    `${heading} (${eids.length})`,
    `${hintRow}${rows}`,
    `<span style="flex:1"></span><button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="tab" data-tab="link">${icon("tune", 14)}${esc(isZh ? "管理成员" : "Edit Members")}</button>`,
  );
}

export function renderLightGroupFormBody({ draft, candidates, rooms, esc, icon, isZh, gid = "", showCancel = true, panel = null, s = {}, cleanEntName = null }) {
  const selectedList = (Array.isArray(draft.lg_selected) ? draft.lg_selected : []).map((x) => String(x || "").trim().toLowerCase()).filter(Boolean);
  const selected = new Set(selectedList);
  const filterRoom = String(draft.lg_filter_room || "");
  const allMode = !!draft.lg_all_mode;
  const syncOnOff = !!draft.lg_sync_on_off;
  const hideMembers = !!draft.lg_hide_members;
  const visible = filterRoom ? candidates.filter((c) => c.room === filterRoom) : candidates;
  const visibleSet = new Set(visible.map((c) => c.entity_id));
  const candByEid = new Map(candidates.map((c) => [c.entity_id, c]));
  const byEid = panel ? buildLightGroupMemberMap(panel) : new Map();
  const states = panel?._hass?.states || {};
  const roomCounts = new Map();
  for (const c of candidates) {
    if (c.room) roomCounts.set(c.room, (roomCounts.get(c.room) || 0) + 1);
  }
  const candRooms = [...roomCounts.keys()].sort((a, b) => a.localeCompare(b, "zh-CN"));
  const setLbl = s.lg_member_set || (isZh ? "设置" : "Settings");
  const unavailTag = s.lg_member_unavail_tag || (isZh ? "未找到 / 无权限" : "Not found / No access");
  const renderPickRow = (item, chk) => {
    const eid = item.entity_id;
    const ref = item.ref !== undefined ? item.ref : (byEid.get(eid) || null);
    const missing = panel && !ref;
    const setAria = `${setLbl}: ${item.name}`;
    const capsBadge = item.caps && item.caps.length ? `<span class="pill">${esc(item.caps.join("/"))}</span>` : "";
    const metaSub = `${item.room ? `${esc(item.room)} · ` : ""}${missing ? `<span class="err">${esc(unavailTag)}</span> · ` : ""}<code>${esc(eid)}</code>`;
    return `<div class="lg-pick-row ${chk ? "sel" : ""}">
      <div class="lg-pick" role="checkbox" aria-checked="${chk}" tabindex="0" data-a="lazy" data-mod="device" data-fn="lg_toggle_ent" data-eid="${esc(eid)}">
        <input type="checkbox" ${chk ? "checked" : ""} tabindex="-1" style="pointer-events:none">
        <span class="lg-meta"><b>${esc(item.name)}</b><small class="muted">${metaSub}</small></span>
        ${capsBadge}
      </div>
      ${chk ? `<button type="button" class="btn sm lg-set-btn" data-a="lazy" data-mod="device" data-fn="lg_member_settings" data-eid="${esc(eid)}" title="${esc(missing ? (s.lg_member_missing || setLbl) : (s.lg_member_set_tip || setLbl))}" aria-label="${esc(setAria)}">${icon("cog-outline", 14)}<span>${esc(setLbl)}</span></button>` : ""}
    </div>`;
  };
  const extraSelected = selectedList.filter((eid) => !visibleSet.has(eid)).map((eid) => {
    const cand = candByEid.get(eid);
    if (cand) return cand;
    const ref = byEid.get(eid) || null;
    const st = states[eid];
    const dom = eid.startsWith("switch.") ? "switch" : "light";
    return {
      entity_id: eid,
      did: ref?.dev?.did || "",
      name: formatMemberLabel(ref, st, eid, isZh, cleanEntName),
      room: String(ref?.dev?.room || "").trim(),
      caps: ref ? lightModeCaps(st?.attributes || ref.ent?.attributes || {}, dom, isZh) : [],
      ref,
    };
  });
  const extraSelHtml = extraSelected.length
    ? `<div class="lg-sel-extra"><small class="muted">${esc(s.lg_selected_other || (isZh ? "其他房间已选成员" : "Selected in other rooms"))} (${extraSelected.length})</small><div class="lg-list">${extraSelected.map((c) => renderPickRow(c, true)).join("")}</div></div>`
    : "";
  const listHtml = visible.length
    ? `<div class="lg-list">${visible.map((c) => renderPickRow(c, selected.has(c.entity_id))).join("")}</div>`
    : `<p class="muted" style="font-size:12.5px;margin:4px 0">${esc(isZh ? "当前筛选下暂无可选灯具或照明开关。" : "No lights or light switches match this filter.")}</p>`;

  const filterBtns = candRooms.length
    ? `<div class="lg-chips">
        <button type="button" class="mi-seg-btn ${!filterRoom ? "on" : ""}" data-a="lazy" data-mod="device" data-fn="lg_filter_room" data-room="">${esc(isZh ? "全部房间" : "All")} (${candidates.length})</button>
        ${candRooms.map((r) => `<button type="button" class="mi-seg-btn ${filterRoom === r ? "on" : ""}" data-a="lazy" data-mod="device" data-fn="lg_filter_room" data-room="${esc(r)}">${esc(r)} (${roomCounts.get(r) || 0})</button>`).join("")}
      </div>`
    : "";

  return `<div class="ios-row" style="display:grid;gap:10px">
    <div class="raw-grid">
      ${fieldHtml(esc(isZh ? "灯组名称" : "Group Name"), `<input type="text" data-bind="lazy.device.lg_name" value="${esc(draft.lg_name ?? "")}" placeholder="${esc(isZh ? "例如：书房射灯组" : "e.g. Study Spotlights")}">`)}
      ${fieldHtml(esc(isZh ? "所属房间" : "Room"), `<input type="text" list="uh-lg-rooms" data-bind="lazy.device.lg_room" value="${esc(draft.lg_room ?? "")}" placeholder="${esc(isZh ? "可选，支持自动推断" : "Optional")}" autocomplete="off"><datalist id="uh-lg-rooms">${rooms.map((r) => `<option value="${esc(r)}"></option>`).join("")}</datalist>`)}
    </div>
    <div class="ios-row-top" style="gap:10px">
      <div class="ios-info"><b>${esc(isZh ? "全部成员开启才显示灯组开启" : "Group On Only When All Lights On")}</b><small>${esc(isZh ? "关闭时任一灯亮起即同步显示开启" : "When off, any lit member marks the group On")}</small></div>
      <label><input type="checkbox" role="switch" class="sw" data-ch="dev_ctl" data-mode="lg_all_mode" ${allMode ? "checked" : ""}></label>
    </div>
    <div class="ios-row-top" style="gap:10px">
      <div class="ios-info"><b>${esc(isZh ? "保持共同开关（防灵动开关抖动失步）" : "Keep Joint On/Off Sync (Anti-Flex Bounce)")}</b><small>${esc(isZh ? "组内个别灯因灵动开关抖动或丢包导致开关不同步时，自动补发对齐一致状态" : "Auto-resync straggler lights if flex-switch bounce causes split on/off state")}</small></div>
      <label><input type="checkbox" role="switch" class="sw" data-ch="dev_ctl" data-mode="lg_sync_on_off" ${syncOnOff ? "checked" : ""}></label>
    </div>
    <div class="ios-row-top" style="gap:10px">
      <div class="ios-info"><b>${esc(isZh ? "在 HA 中仅暴露灯组（隐藏组内单灯）" : "Expose Only Light Group in HA (Hide Members)")}</b><small>${esc(isZh ? "在 Home Assistant 界面、语音助手与 HomeKit/Matter 桥接中自动隐藏组内单灯设备" : "Hide individual member lights in HA dashboards, Assist & bridges")}</small></div>
      <label><input type="checkbox" role="switch" class="sw" data-ch="dev_ctl" data-mode="lg_hide_members" ${hideMembers ? "checked" : ""}></label>
    </div>
    ${filterBtns}
    <div class="acts" style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:6px">
      <span class="muted" style="font-size:12px">${esc(isZh ? `已选 ${selected.size} 盏（至少选 2 项）` : `Selected ${selected.size} (min 2)`)}</span>
      <span style="display:flex;gap:6px">
        ${visible.length >= 2 ? `<button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="lg_room_sel_all" data-room="${esc(filterRoom)}">${esc(filterRoom ? `${isZh ? "全选" : "Select"} ${filterRoom}` : (isZh ? "全选当前列表" : "Select All"))}</button>` : ""}
        ${selected.size ? `<button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="lg_clear_sel">${esc(isZh ? "清空选择" : "Clear")}</button>` : ""}
      </span>
    </div>
    ${extraSelHtml}
    ${listHtml}
    <div class="acts" style="display:flex;gap:8px;flex-wrap:wrap">
      <button type="button" class="btn sm pri" ${selected.size < 2 || !String(draft.lg_name || "").trim() ? "disabled" : ""} data-a="lazy" data-mod="device" data-fn="lg_save" data-gid="${esc(gid)}">${icon("check", 14)}${esc(gid ? (isZh ? "保存灯组修改" : "Save Group") : (isZh ? "创建并启用灯组" : "Create Light Group"))}</button>
      ${gid ? `<button type="button" class="btn sm danger-ghost" data-a="lazy" data-mod="device" data-fn="lg_delete" data-gid="${esc(gid)}">${icon("delete-outline", 14)}${esc(isZh ? "解散灯组" : "Delete Group")}</button>` : ""}
      ${showCancel ? `<button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="lg_cancel">${esc(isZh ? "取消" : "Cancel")}</button>` : ""}
    </div>
  </div>`;
}
