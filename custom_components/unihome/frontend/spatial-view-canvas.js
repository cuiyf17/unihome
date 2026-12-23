// UniHome Spatial Studio Canvas & Styles (<= 800 lines, Firefox/WebView safe CSS)
export const STUDIO_CSS = `
:host{display:block;width:100%;box-sizing:border-box;color:var(--uh-fg,var(--primary-text-color,#0f172a));font-family:var(--paper-font-body1_-_font-family,system-ui,sans-serif)}
*,*::before,*::after{box-sizing:border-box}
.sp-wrap{display:grid;grid-template-columns:minmax(0,1fr) 360px;gap:16px;align-items:start;width:100%}
@media(max-width:1060px){.sp-wrap{grid-template-columns:1fr}}
.sp-side{display:grid;gap:14px;min-width:0}
.sp-card{background:var(--uh-card,var(--card-background-color,#ffffff));color:var(--uh-fg,var(--primary-text-color,#0f172a));border:1px solid var(--uh-bd,var(--divider-color,rgba(148,163,184,.26)));border-radius:16px;padding:16px;display:grid;gap:12px;box-shadow:var(--ha-card-box-shadow,0 1px 3px rgba(15,23,42,.05));min-width:0}
.sp-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.sp-tools{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.sp-chip{padding:6px 12px;border-radius:999px;border:1px solid var(--uh-bd,var(--divider-color,rgba(148,163,184,.34)));background:var(--uh-card,var(--card-background-color,#ffffff));color:var(--uh-fg,var(--primary-text-color,#0f172a));font-size:12px;font-weight:600;cursor:pointer;line-height:1.25;transition:background .15s,border-color .15s,color .15s}
.sp-chip:hover{border-color:var(--uh-pri,var(--primary-color,#0284c7))}
.sp-chip.on{background:var(--uh-pri,var(--primary-color,#0284c7));border-color:var(--uh-pri,var(--primary-color,#0284c7));color:#ffffff}
.sp-chip.pri{background:rgba(2,132,199,.1);border-color:rgba(2,132,199,.38);color:var(--uh-pri,var(--primary-color,#0284c7))}
.sp-stage{position:relative;width:100%;background:#0b1120;border-radius:14px;border:1px solid rgba(148,163,184,.28);overflow:hidden;touch-action:none;user-select:none}
.sp-stage img{position:absolute;inset:0;width:100%;height:100%;object-fit:fill;pointer-events:none;display:block}
.sp-stage canvas{position:absolute;inset:0;width:100%;height:100%;display:block;cursor:crosshair}
.sp-row{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.sp-fld{display:grid;gap:4px;font-size:12px;color:var(--uh-mut,var(--secondary-text-color,#475569))}
.sp-fld input,.sp-fld select,.sp-fld textarea{padding:7px 10px;border-radius:10px;border:1px solid var(--uh-bd,var(--divider-color,rgba(148,163,184,.36)));background:var(--uh-bg,var(--secondary-background-color,#f8fafc));color:var(--uh-fg,var(--primary-text-color,#0f172a));font-size:12px;width:100%}
.sp-list{display:grid;gap:6px;max-height:200px;overflow:auto}
.sp-item{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:7px 10px;border-radius:10px;background:var(--uh-bg,var(--secondary-background-color,rgba(148,163,184,.1)));font-size:12px}
.sp-muted{font-size:11px;color:var(--uh-mut,var(--secondary-text-color,#64748b))}
.sp-badge{padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;background:rgba(2,132,199,.14);color:var(--uh-pri,var(--primary-color,#0284c7))}
.sp-badge.ok{background:rgba(16,185,129,.16);color:#059669}
.sp-badge.warn{background:rgba(245,158,11,.18);color:#d97706}
.sp-vac{padding:10px;border-radius:12px;background:var(--uh-bg,var(--secondary-background-color,#f8fafc));border:1px dashed var(--uh-bd,var(--divider-color,rgba(148,163,184,.4)));display:grid;gap:8px}
.sp-scrub{display:flex;align-items:center;gap:10px;padding-top:4px;flex-wrap:wrap}
.sp-scrub input[type="range"]{flex:1;min-width:120px}
`;

export const ZONE_TYPES = [
  ["room_zones", "房间轮廓 (HA 区域)", "Rooms (HA Areas)", "#38bdf8"],
  ["include_zones", "有效检测区 (实体)", "Detect Zone", "#10b981"],
  ["stationary_zones", "家具静坐锁存区", "Furniture Hold", "#f59e0b"],
  ["entrance_zones", "出入口极速触发", "Entrance 0ms", "#a855f7"],
  ["exclude_zones", "软件干扰屏蔽区", "Exclude Mask", "#ef4444"],
  ["hw_detect_zones", "硬件 23 边形下发区", "ESPHome 23-Gon HW", "#14b8a6"],
];

export function _esc(v) {
  return String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function drawPillLabel(ctx, text, cx, cy, borderCol) {
  if (!text) return;
  ctx.save();
  ctx.font = "600 12px system-ui, -apple-system, sans-serif";
  const tw = ctx.measureText(text).width;
  const pw = tw + 16;
  const ph = 22;
  const rx = cx - pw / 2;
  const ry = cy - ph / 2;
  ctx.beginPath();
  if (typeof ctx.roundRect === "function") {
    ctx.roundRect(rx, ry, pw, ph, 11);
  } else {
    ctx.rect(rx, ry, pw, ph);
  }
  ctx.fillStyle = "rgba(15, 23, 42, 0.80)";
  ctx.fill();
  ctx.strokeStyle = borderCol || "rgba(148, 163, 184, 0.45)";
  ctx.lineWidth = 1.2;
  ctx.stroke();
  ctx.fillStyle = "#f8fafc";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(text, cx, cy);
  ctx.restore();
}

export function drawStudioCanvas(st) {
  if (!st._built) return;
  const stageEl = st.shadowRoot.getElementById("st-stage");
  const cv = st.shadowRoot.getElementById("st-cv");
  if (!stageEl || !cv) return;
  const rect = stageEl.getBoundingClientRect();
  const w = Math.max(360, Math.round(rect.width || 720));
  const h = Math.max(270, Math.round(rect.height || 540));
  const dpr = typeof window !== "undefined" ? Math.min(window.devicePixelRatio || 1, 2) : 1;
  if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
    cv.width = Math.round(w * dpr);
    cv.height = Math.round(h * dpr);
  }
  const ctx = cv.getContext("2d");
  if (!ctx) return;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);

  const m = st._curMap();
  const zones = m.zones || {};
  const radars = st._data?.stream?.radars || {};

  for (const [zt, , , defCol] of ZONE_TYPES) {
    const list = zt.startsWith("hw_") ? radars[st._selectedRadar]?.[zt] || [] : zones[zt] || [];
    for (const z of list) {
      const pts = z.points || [];
      if (pts.length < 3) continue;
      const col = z.color || defCol;
      ctx.save();
      ctx.beginPath();
      pts.forEach((p, idx) => {
        const px = (Number(p[0]) / 100) * w;
        const py = (Number(p[1]) / 100) * h;
        if (idx === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      });
      ctx.closePath();
      ctx.fillStyle = `${col}24`;
      ctx.fill();
      ctx.strokeStyle = col;
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.restore();
      const cx = (pts.reduce((a, p) => a + Number(p[0]), 0) / pts.length / 100) * w;
      const cy = (pts.reduce((a, p) => a + Number(p[1]), 0) / pts.length / 100) * h;
      drawPillLabel(ctx, String(z.name || z.id || ""), cx, cy, col);
    }
  }

  for (const p of zones.device_pins || []) {
    const px = (Number(p.x) / 100) * w;
    const py = (Number(p.y) / 100) * h;
    ctx.save();
    ctx.beginPath();
    ctx.arc(px, py, 6, 0, Math.PI * 2);
    ctx.fillStyle = "#fbbf24";
    ctx.fill();
    ctx.restore();
    drawPillLabel(ctx, String(p.name || p.label || ""), px, Math.max(14, py - 16), "#fbbf24");
  }

  for (const [rn, r] of Object.entries(radars)) {
    if ((r.map_group || "default") !== st._mapId) continue;
    const ox = (Number(r.layout?.origin_x ?? 50) / 100) * w;
    const oy = (Number(r.layout?.origin_y ?? 50) / 100) * h;
    const rot = ((Number(r.layout?.rotation || 0) - 90) * Math.PI) / 180;
    ctx.save();
    ctx.beginPath();
    ctx.moveTo(ox, oy);
    ctx.arc(ox, oy, Math.min(w, h) * 0.2, rot - Math.PI / 3, rot + Math.PI / 3);
    ctx.closePath();
    ctx.fillStyle = rn === st._selectedRadar ? "rgba(14,165,233,0.18)" : "rgba(148,163,184,0.10)";
    ctx.fill();
    ctx.beginPath();
    ctx.arc(ox, oy, 7, 0, Math.PI * 2);
    ctx.fillStyle = rn === st._selectedRadar ? "#38bdf8" : "#94a3b8";
    ctx.fill();
    ctx.restore();
    drawPillLabel(ctx, rn, ox, Math.min(h - 14, oy + 18), "#38bdf8");
  }

  const activeTracks =
    st._replayIdx >= 0 && st._historyFrames[st._replayIdx]
      ? st._historyFrames[st._replayIdx].tracks || []
      : m.tracks || m.targets || [];
  for (const t of activeTracks) {
    const px = (Number(t.x ?? t.map_x ?? 0) / 100) * w;
    const py = (Number(t.y ?? t.map_y ?? 0) / 100) * h;
    ctx.save();
    ctx.beginPath();
    ctx.arc(px, py, 9, 0, Math.PI * 2);
    ctx.fillStyle = t.fall === "fallen" || t.fall_state === "fallen" ? "#ef4444" : t.hold || t.stationary_hold ? "#f59e0b" : "#34d399";
    ctx.fill();
    ctx.fillStyle = "#064e3b";
    ctx.font = "700 10px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(String(t.id ?? "1").replace(/^target_/, ""), px, py);
    ctx.restore();
  }

  if (st._draftPts.length) {
    ctx.save();
    ctx.beginPath();
    st._draftPts.forEach((p, idx) => {
      const px = (p[0] / 100) * w;
      const py = (p[1] / 100) * h;
      if (idx === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    });
    if (st._cursor) ctx.lineTo((st._cursor[0] / 100) * w, (st._cursor[1] / 100) * h);
    ctx.strokeStyle = "#38bdf8";
    ctx.setLineDash([6, 4]);
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.restore();
  }

  if (st._rulerPts.length === 1 && st._cursor) {
    ctx.save();
    ctx.beginPath();
    ctx.moveTo((st._rulerPts[0][0] / 100) * w, (st._rulerPts[0][1] / 100) * h);
    ctx.lineTo((st._cursor[0] / 100) * w, (st._cursor[1] / 100) * h);
    ctx.strokeStyle = "#facc15";
    ctx.lineWidth = 2.5;
    ctx.stroke();
    ctx.restore();
  }

  for (const [, , mx, my] of st._calibPairs) {
    ctx.save();
    ctx.beginPath();
    ctx.arc((mx / 100) * w, (my / 100) * h, 6, 0, Math.PI * 2);
    ctx.strokeStyle = "#a855f7";
    ctx.lineWidth = 2.5;
    ctx.stroke();
    ctx.restore();
  }
}
