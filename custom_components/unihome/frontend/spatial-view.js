// UniHome Spatial Floorplan & Radar Studio View (<= 800 lines, Firefox/WebView safe CSS)
import "./unihome-spatial-card.js";
import { STUDIO_CSS, ZONE_TYPES, _esc, drawStudioCanvas } from "./spatial-view-canvas.js";

export class UniHomeSpatialStudio extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._panel = null;
    this._ws = null;
    this._data = null;
    this._lang = "zh";
    this._mapId = "default";
    this._tool = "pan"; // pan | ruler | poly | pin | calibrate | radar_drag
    this._zoneType = "room_zones";
    this._selectedRadar = "";
    this._draftPts = [];
    this._rulerPts = [];
    this._calibPairs = [];
    this._calibResult = null;
    this._touchOffset = false;
    this._cursor = null;
    this._historyFrames = [];
    this._replayIdx = -1;
    this._unsub = null;
    this._built = false;
  }

  bindContext({ data, panel, lang, WS }) {
    this._data = data;
    this._panel = panel;
    this._lang = lang || "zh";
    this._ws = WS;
    const maps = data?.stream?.maps || {};
    if (!maps[this._mapId]) {
      this._mapId = maps.default ? "default" : Object.keys(maps)[0] || "default";
    }
    const radars = Object.keys(data?.stream?.radars || {});
    if (!this._selectedRadar && radars.length) this._selectedRadar = radars[0];
    this._ensureBuilt();
    this._startLiveStream();
    this._syncSidebar();
    this._drawCanvas();
  }

  disconnectedCallback() {
    if (this._ro) { this._ro.disconnect(); this._ro = null; }
    if (this._unsub) {
      try {
        this._unsub();
      } catch {
        // ignore
      }
      this._unsub = null;
    }
  }

  async _startLiveStream() {
    if (this._unsub || !this._panel?._hass?.connection?.subscribeMessage) return;
    try {
      this._unsub = await this._panel._hass.connection.subscribeMessage(
        (ev) => {
          const st = ev?.data || ev;
          if (st?.maps && this._data) {
            this._data = { ...this._data, stream: st };
            if (this._replayIdx < 0) this._drawCanvas();
          }
        },
        { type: "unihome/spatial_stream" }
      );
    } catch {
      // fallback to manual status refresh
    }
  }

  async _callWs(type, payload = {}) {
    if (!this._panel) return null;
    const res = await this._panel._ws(type, payload);
    if (res?.stream && this._data) {
      this._data = res;
      if (this._panel._s) this._panel._s.spatial = res;
      this._syncSidebar();
      this._drawCanvas();
    }
    return res;
  }

  _zh() {
    return String(this._lang || "zh").startsWith("zh");
  }

  _curMap() {
    return this._data?.stream?.maps?.[this._mapId] || { meta: {}, config: {}, zones: {}, tracks: [] };
  }

  _ensureBuilt() {
    if (this._built) return;
    this._built = true;
    this.shadowRoot.innerHTML = `
      <style>${STUDIO_CSS}</style>
      <div class="sp-wrap">
        <div class="sp-card">
          <div class="sp-bar">
            <div class="sp-tools" id="st-floors"></div>
            <div class="sp-tools">
              <button class="sp-chip" data-tool="pan" type="button">浏览</button>
              <button class="sp-chip" data-tool="ruler" type="button">标尺定标</button>
              <button class="sp-chip" data-tool="poly" type="button">绘制分区</button>
              <button class="sp-chip" data-tool="pin" type="button">放置设备</button>
              <button class="sp-chip" data-tool="radar_drag" type="button">摆放雷达</button>
              <button class="sp-chip" data-tool="calibrate" type="button">我在这里校准</button>
              <button class="sp-chip" id="st-touch" type="button" title="触屏防手指遮挡偏移手柄">触屏偏移</button>
            </div>
          </div>
          <div class="sp-stage" id="st-stage" style="aspect-ratio: 4 / 3;">
            <img id="st-img" alt="" hidden />
            <canvas id="st-cv"></canvas>
          </div>
          <div class="sp-scrub">
            <span class="sp-badge" id="st-live-badge">LIVE 10Hz</span>
            <input type="range" id="st-scrub" min="-1" max="0" value="-1" />
            <button class="sp-chip" id="st-hist-load" type="button">加载 48h 轨迹</button>
            <button class="sp-chip" id="st-poly-done" type="button" hidden>完成多边形</button>
            <button class="sp-chip" id="st-poly-cancel" type="button" hidden>取消</button>
          </div>
        </div>

        <div class="sp-side">
          <div class="sp-card">
            <div class="sp-bar">
              <b>户型底图与比例尺</b>
              <span class="sp-badge ok" id="st-kernel-badge">Rust spatial-core</span>
            </div>
            <div class="sp-row">
              <label class="sp-fld"><span>楼层名称</span><input id="st-fname" placeholder="1F 客厅层"/></label>
              <label class="sp-fld"><span>物理宽 × 高 (m)</span><input id="st-dim" placeholder="12.0 x 9.0"/></label>
            </div>
            <label class="sp-fld"><span>底图 URL (或上传 PNG/JPG/WebP/SVG)</span><input id="st-url" placeholder="/local/floorplan.png"/></label>
            <div class="sp-tools">
              <label class="sp-chip pri" style="cursor:pointer">上传户型图<input type="file" id="st-file" accept=".png,.jpg,.jpeg,.webp,.svg" hidden/></label>
              <button class="sp-chip" id="st-auto-svg" type="button">自动房间蓝图</button>
              <button class="sp-chip" id="st-map-save" type="button">保存户型</button>
              <button class="sp-chip" id="st-map-new" type="button">+ 新楼层</button>
            </div>
            <div class="sp-vac">
              <div class="sp-bar"><b>🤖 从扫地机器人建图 (SLAM)</b><span class="sp-muted">自动提取地图 + 比例尺 + 房间</span></div>
              <div class="sp-fld"><select id="st-vac-sel"></select></div>
              <div class="sp-row">
                <label class="sp-fld"><span>可选指定地图相机实体</span><input id="st-vac-cam" placeholder="camera.roborock_map"/></label>
                <div style="display:flex;align-items:end"><button class="sp-chip on" id="st-vac-build" type="button" style="width:100%">一键从扫地机生成户型</button></div>
              </div>
            </div>
          </div>

          <div class="sp-card">
            <div class="sp-bar"><b>雷达节点与五点校准</b><span class="sp-muted" id="st-rmse"></span></div>
            <label class="sp-fld"><span>发现的雷达候选 (一键纳管)</span><select id="st-cand"></select></label>
            <div class="sp-tools">
              <button class="sp-chip" id="st-adopt" type="button">纳管所选雷达</button>
              <button class="sp-chip" id="st-hwsync" type="button">下发 23 边形硬件区</button>
            </div>
            <div class="sp-list" id="st-radars"></div>
            <div class="sp-row">
              <label class="sp-fld"><span>安装高度 (m)</span><input id="st-mh" type="number" step="0.1" value="2.2"/></label>
              <label class="sp-fld"><span>俯仰角 / 旋转角 (°)</span><input id="st-rot" placeholder="0 / 180"/></label>
            </div>
            <div class="sp-tools">
              <button class="sp-chip" id="st-pose-save" type="button">更新位姿</button>
              <button class="sp-chip" id="st-calib-solve" type="button">求解最小二乘位姿</button>
            </div>
          </div>

          <div class="sp-card">
            <div class="sp-bar"><b>房间、防区与设备图钉</b></div>
            <div class="sp-row">
              <label class="sp-fld"><span>分区类型</span>
                <select id="st-ztype">${ZONE_TYPES.map(([k, zh, en]) => `<option value="${k}">${zh}</option>`).join("")}</select>
              </label>
              <label class="sp-fld"><span>名称 / 家具驻留预设</span><input id="st-zname" placeholder="主卧 / 沙发"/></label>
            </div>
            <div class="sp-row">
              <label class="sp-fld"><span>绑定 HA 区域 / 设备</span><select id="st-bind-target"></select></label>
              <label class="sp-fld"><span>静坐锁存延时 (秒)</span>
                <select id="st-hold-s">
                  <option value="300">书桌 300s (5m)</option>
                  <option value="600" selected>沙发 600s (10m)</option>
                  <option value="3600">床铺 3600s (1h)</option>
                </select>
              </label>
            </div>
            <div class="sp-list" id="st-zones"></div>
            <div class="sp-tools">
              <button class="sp-chip" id="st-copy-yaml" type="button">复制 Lovelace 卡片 YAML</button>
              <button class="sp-chip" id="st-rmm-imp" type="button">导入 RMM JSON</button>
              <button class="sp-chip" id="st-rmm-exp" type="button">导出快照</button>
            </div>
          </div>
        </div>
      </div>
    `;
    this._bindEvents();
  }

  _bindEvents() {
    const sr = this.shadowRoot;
    sr.querySelectorAll("[data-tool]").forEach((btn) => {
      btn.addEventListener("click", () => {
        this._tool = btn.dataset.tool;
        this._draftPts = [];
        this._rulerPts = [];
        this._syncSidebar();
        this._drawCanvas();
      });
    });
    sr.getElementById("st-touch")?.addEventListener("click", () => {
      this._touchOffset = !this._touchOffset;
      sr.getElementById("st-touch")?.classList.toggle("on", this._touchOffset);
    });
    sr.getElementById("st-floors")?.addEventListener("click", (e) => {
      const mid = e.target?.closest?.("[data-mid]")?.dataset?.mid;
      if (mid) {
        this._mapId = mid;
        this._replayIdx = -1;
        this._syncSidebar();
        this._drawCanvas();
      }
    });
    sr.getElementById("st-file")?.addEventListener("change", (e) => {
      const file = e.target?.files?.[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = async () => {
        await this._callWs(this._ws.SPATIAL_FLOORPLAN_UPLOAD, {
          map_id: this._mapId,
          filename: file.name,
          data_b64: String(reader.result || ""),
        });
      };
      reader.readAsDataURL(file);
    });
    sr.getElementById("st-img")?.addEventListener("load", (e) => {
      const im = e.target;
      if (im?.naturalWidth > 0 && im?.naturalHeight > 0) {
        const stg = sr.getElementById("st-stage");
        if (stg) stg.style.aspectRatio = `${(im.naturalWidth / im.naturalHeight).toFixed(4)} / 1`;
        this._drawCanvas();
      }
    });
    if (typeof ResizeObserver !== "undefined" && !this._ro) {
      const stg = sr.getElementById("st-stage");
      if (stg) {
        this._ro = new ResizeObserver(() => this._drawCanvas());
        this._ro.observe(stg);
      }
    }
    sr.getElementById("st-vac-build")?.addEventListener("click", async () => {
      const source_id = sr.getElementById("st-vac-sel")?.value || "";
      const map_entity_id = sr.getElementById("st-vac-cam")?.value?.trim() || "";
      const res = await this._callWs(this._ws.SPATIAL_IMPORT_VACUUM || "unihome/spatial_import_vacuum", {
        map_id: this._mapId,
        source_id,
        map_entity_id,
        replace_rooms: true,
      });
      if (res?.vacuum_import && this._panel?._toast) {
        const vi = res.vacuum_import;
        this._panel._toast(`已从扫地机生成户型 (${vi.width_m}m × ${vi.height_m}m · ${vi.imported_rooms} 个房间)`);
      }
    });
    sr.getElementById("st-auto-svg")?.addEventListener("click", async () => {
      await this._callWs(this._ws.SPATIAL_MAP_SAVE, {
        map_id: this._mapId,
        auto_seed_rooms: true,
        auto_generate_svg: true,
      });
    });
    sr.getElementById("st-map-save")?.addEventListener("click", async () => {
      const fname = sr.getElementById("st-fname")?.value?.trim() || this._mapId;
      const dimRaw = (sr.getElementById("st-dim")?.value || "12 x 9").split(/[x×,]/i);
      const width_m = Math.max(1, parseFloat(dimRaw[0]) || 12);
      const height_m = Math.max(1, parseFloat(dimRaw[1]) || 9);
      const image_url = sr.getElementById("st-url")?.value?.trim() || "";
      await this._callWs(this._ws.SPATIAL_MAP_SAVE, {
        map_id: this._mapId,
        meta: { floor_name: fname, width_m, height_m, aspect_ratio: Number((width_m / height_m).toFixed(4)), image_url },
      });
    });
    sr.getElementById("st-map-new")?.addEventListener("click", async () => {
      const idx = Object.keys(this._data?.stream?.maps || {}).length + 1;
      const mid = `floor_${idx}f`;
      this._mapId = mid;
      await this._callWs(this._ws.SPATIAL_MAP_SAVE, {
        map_id: mid,
        meta: { floor_name: `${idx}F`, width_m: 12, height_m: 9, aspect_ratio: 1.3333 },
        auto_generate_svg: true,
      });
    });
    sr.getElementById("st-adopt")?.addEventListener("click", async () => {
      const cid = sr.getElementById("st-cand")?.value;
      const cand = (this._data?.discovery?.radar_candidates || []).find((c) => c.id === cid);
      if (!cand) return;
      this._selectedRadar = cand.radar_name;
      await this._callWs(this._ws.SPATIAL_RADAR_SAVE, {
        radar_name: cand.radar_name,
        node: {
          map_group: this._mapId,
          layout: { origin_x: 50, origin_y: 12, rotation: 180, scale_x: 10, scale_y: 10, mount_height_m: 2.2, pitch_deg: 0 },
        },
        binding: cand,
      });
    });
    sr.getElementById("st-hwsync")?.addEventListener("click", async () => {
      if (!this._selectedRadar) return;
      const res = await this._callWs(this._ws.SPATIAL_HW_SYNC, { radar_name: this._selectedRadar });
      if (res && this._panel?._toast) {
        this._panel._toast(`已编译下发 (${(res.esphome_polygons || []).length} 组 23 边形 / 0x00C2)`);
      }
    });
    sr.getElementById("st-pose-save")?.addEventListener("click", async () => {
      if (!this._selectedRadar) return;
      const mh = parseFloat(sr.getElementById("st-mh")?.value) || 2.2;
      const parts = (sr.getElementById("st-rot")?.value || "0 / 0").split("/");
      const pitch_deg = parseFloat(parts[0]) || 0;
      const rotation = parseFloat(parts[1] ?? parts[0]) || 0;
      await this._callWs(this._ws.SPATIAL_RADAR_SAVE, {
        radar_name: this._selectedRadar,
        node: { map_group: this._mapId, layout: { mount_height_m: mh, pitch_deg, rotation } },
      });
    });
    sr.getElementById("st-calib-solve")?.addEventListener("click", async () => {
      if (!this._selectedRadar || this._calibPairs.length < 2) return;
      const res = await this._callWs(this._ws.SPATIAL_CALIBRATE, {
        mode: "pose",
        map_id: this._mapId,
        radar_name: this._selectedRadar,
        pairs: this._calibPairs,
        apply: true,
      });
      if (res?.calibration) {
        this._calibResult = res.calibration;
        this._calibPairs = [];
        this._syncSidebar();
      }
    });
    sr.getElementById("st-ztype")?.addEventListener("change", (e) => {
      this._zoneType = e.target.value;
      this._syncSidebar();
    });
    sr.getElementById("st-poly-done")?.addEventListener("click", () => this._commitPolygon());
    sr.getElementById("st-poly-cancel")?.addEventListener("click", () => {
      this._draftPts = [];
      this._syncSidebar();
      this._drawCanvas();
    });
    sr.getElementById("st-hist-load")?.addEventListener("click", async () => {
      const res = await this._callWs(this._ws.SPATIAL_HISTORY, { map_id: this._mapId, max_points: 600 });
      this._historyFrames = res?.frames || [];
      const sc = sr.getElementById("st-scrub");
      if (sc) {
        sc.max = String(Math.max(0, this._historyFrames.length - 1));
        sc.value = String(this._historyFrames.length ? this._historyFrames.length - 1 : -1);
      }
      this._replayIdx = this._historyFrames.length ? this._historyFrames.length - 1 : -1;
      this._drawCanvas();
    });
    sr.getElementById("st-scrub")?.addEventListener("input", (e) => {
      this._replayIdx = parseInt(e.target.value, 10);
      const b = sr.getElementById("st-live-badge");
      if (b) {
        if (this._replayIdx < 0 || !this._historyFrames[this._replayIdx]) {
          this._replayIdx = -1;
          b.textContent = "LIVE 10Hz";
        } else {
          const ts = new Date(this._historyFrames[this._replayIdx].ts * 1000).toLocaleTimeString();
          b.textContent = `REPLAY ${ts}`;
        }
      }
      this._drawCanvas();
    });
    sr.getElementById("st-copy-yaml")?.addEventListener("click", () => {
      const yaml = `type: custom:unihome-spatial-card\nmap_group: ${this._mapId}\nrenderer: kinematic\nshow_zones: true\nshow_radars: true\nshow_pins: true\n`;
      navigator.clipboard?.writeText?.(yaml);
      this._panel?._toast?.("已复制 Lovelace 卡片 YAML");
    });
    sr.getElementById("st-rmm-exp")?.addEventListener("click", async () => {
      const res = await this._callWs(this._ws.SPATIAL_EXPORT_RMM, {});
      if (res?.snapshot_json) {
        navigator.clipboard?.writeText?.(res.snapshot_json);
        this._panel?._toast?.("已复制空间快照 JSON 到剪贴板");
      }
    });
    sr.getElementById("st-rmm-imp")?.addEventListener("click", async () => {
      const raw = typeof window !== "undefined" && typeof window.prompt === "function" ? window.prompt("粘贴 RMM config JSON:") : "";
      if (raw && raw.trim()) {
        await this._callWs(this._ws.SPATIAL_IMPORT_RMM, { config_json: raw.trim(), target_map: this._mapId });
      }
    });
    sr.getElementById("st-radars")?.addEventListener("click", async (e) => {
      const btn = e.target?.closest?.("[data-ract]");
      if (!btn) return;
      const rn = btn.dataset.rn;
      if (btn.dataset.ract === "sel") {
        this._selectedRadar = rn;
        this._syncSidebar();
        this._drawCanvas();
      } else if (btn.dataset.ract === "del") {
        await this._callWs(this._ws.SPATIAL_RADAR_DELETE, { radar_name: rn });
      }
    });
    sr.getElementById("st-zones")?.addEventListener("click", async (e) => {
      const btn = e.target?.closest?.("[data-zdel]");
      if (!btn) return;
      const zid = btn.dataset.zdel;
      const zt = btn.dataset.zt;
      const isHw = zt.startsWith("hw_");
      const curList = isHw
        ? this._data?.stream?.radars?.[this._selectedRadar]?.[zt] || []
        : this._curMap().zones?.[zt] || [];
      const next = curList.filter((z) => (z.id || z.name) !== zid);
      await this._callWs(this._ws.SPATIAL_ZONE_SAVE, {
        map_id: this._mapId,
        zone_type: zt,
        zones: next,
        radar_name: isHw ? this._selectedRadar : null,
      });
    });

    const cv = sr.getElementById("st-cv");
    cv?.addEventListener("pointerdown", (e) => this._onCanvasPointer(e));
    cv?.addEventListener("pointermove", (e) => {
      const pt = this._eventToPct(e);
      this._cursor = pt;
      if (this._tool === "radar_drag" && e.buttons === 1 && this._selectedRadar) {
        const r = this._data?.stream?.radars?.[this._selectedRadar];
        if (r?.layout) {
          r.layout.origin_x = Number(pt[0].toFixed(2));
          r.layout.origin_y = Number(pt[1].toFixed(2));
          this._drawCanvas();
        }
      } else if (this._draftPts.length || this._rulerPts.length) {
        this._drawCanvas();
      }
    });
    cv?.addEventListener("pointerup", async () => {
      if (this._tool === "radar_drag" && this._selectedRadar && this._cursor) {
        const r = this._data?.stream?.radars?.[this._selectedRadar];
        if (r?.layout) {
          await this._callWs(this._ws.SPATIAL_RADAR_SAVE, {
            radar_name: this._selectedRadar,
            node: { layout: { origin_x: r.layout.origin_x, origin_y: r.layout.origin_y } },
          });
        }
      }
    });
  }

  _eventToPct(e) {
    const cv = this.shadowRoot.getElementById("st-cv");
    const rect = cv.getBoundingClientRect();
    const ox = ((e.clientX - rect.left) / Math.max(1, rect.width)) * 100;
    const oy = ((e.clientY - rect.top - (this._touchOffset ? 44 : 0)) / Math.max(1, rect.height)) * 100;
    return [Math.max(0, Math.min(100, ox)), Math.max(0, Math.min(100, oy))];
  }

  async _onCanvasPointer(e) {
    const pt = this._eventToPct(e);
    if (this._tool === "poly") {
      this._draftPts.push([Number(pt[0].toFixed(2)), Number(pt[1].toFixed(2))]);
      this._syncSidebar();
      this._drawCanvas();
      return;
    }
    if (this._tool === "ruler") {
      this._rulerPts.push(pt);
      if (this._rulerPts.length >= 2) {
        const [p1, p2] = this._rulerPts;
        this._rulerPts = [];
        const rawM = typeof window !== "undefined" && typeof window.prompt === "function" ? window.prompt("输入这两点之间的真实墙体长度 (米):", "4.2") : "4.2";
        const real_meters = parseFloat(rawM || "0");
        if (real_meters > 0.05) {
          await this._callWs(this._ws.SPATIAL_CALIBRATE, {
            mode: "ruler",
            map_id: this._mapId,
            x1: p1[0],
            y1: p1[1],
            x2: p2[0],
            y2: p2[1],
            real_meters,
            apply: true,
          });
        }
      }
      this._drawCanvas();
      return;
    }
    if (this._tool === "pin") {
      const sel = this.shadowRoot.getElementById("st-bind-target")?.value || "";
      const dev = (this._data?.discovery?.unihome_devices || []).find((d) => d.did === sel);
      const pins = [...(this._curMap().zones?.device_pins || [])];
      pins.push({
        id: `pin_${Date.now()}`,
        name: this.shadowRoot.getElementById("st-zname")?.value?.trim() || dev?.name || "设备",
        kind: "device",
        entity_id: dev?.did || sel || null,
        x: Number(pt[0].toFixed(2)),
        y: Number(pt[1].toFixed(2)),
      });
      await this._callWs(this._ws.SPATIAL_ZONE_SAVE, { map_id: this._mapId, zone_type: "device_pins", zones: pins });
      return;
    }
    if (this._tool === "calibrate" && this._selectedRadar) {
      const r = this._data?.stream?.radars?.[this._selectedRadar];
      const live = (r?.targets || r?.live_points)?.[0];
      const rx_mm = live ? Number(live.x ?? live.x_mm ?? 0) : (pt[0] - 50) * 100;
      const ry_mm = live ? Number(live.y ?? live.y_mm ?? 2000) : pt[1] * 100;
      this._calibPairs.push([rx_mm, ry_mm, Number(pt[0].toFixed(2)), Number(pt[1].toFixed(2))]);
      this._syncSidebar();
      this._drawCanvas();
    }
  }

  async _commitPolygon() {
    if (this._draftPts.length < 3) return;
    const sr = this.shadowRoot;
    const zt = this._zoneType;
    const isHw = zt.startsWith("hw_");
    const name = sr.getElementById("st-zname")?.value?.trim() || `${zt}_${Date.now() % 1000}`;
    const targetId = sr.getElementById("st-bind-target")?.value || "";
    const holdSecs = parseInt(sr.getElementById("st-hold-s")?.value || "600", 10);
    const color = (ZONE_TYPES.find((x) => x[0] === zt) || [])[3] || "#38bdf8";
    const curList = [
      ...(isHw ? this._data?.stream?.radars?.[this._selectedRadar]?.[zt] || [] : this._curMap().zones?.[zt] || []),
    ];
    if (zt === "room_zones") {
      const area = (this._data?.discovery?.areas || []).find((a) => a.area_id === targetId);
      curList.push({
        id: `room_${targetId || Date.now()}`,
        name: area?.name || name,
        area_id: targetId,
        color,
        door_ids: area?.door_entities || [],
        occupy_sensors: area?.occupy_dids || [],
        points: this._draftPts,
      });
    } else {
      curList.push({
        id: `z_${Date.now()}`,
        name,
        area_id: targetId,
        color,
        delay: zt === "stationary_zones" ? holdSecs : 0,
        points: this._draftPts,
      });
    }
    this._draftPts = [];
    await this._callWs(this._ws.SPATIAL_ZONE_SAVE, {
      map_id: this._mapId,
      zone_type: zt,
      zones: curList,
      radar_name: isHw ? this._selectedRadar : null,
    });
  }

  _syncSidebar() {
    if (!this._built || !this._data) return;
    const sr = this.shadowRoot;
    const maps = this._data.stream?.maps || {};
    const m = this._curMap();
    const meta = m.meta || {};

    sr.querySelectorAll("[data-tool]").forEach((b) => b.classList.toggle("on", b.dataset.tool === this._tool));
    sr.getElementById("st-poly-done").hidden = this._draftPts.length < 3;
    sr.getElementById("st-poly-cancel").hidden = this._draftPts.length === 0;

    const floorsEl = sr.getElementById("st-floors");
    if (floorsEl) {
      floorsEl.innerHTML = Object.entries(maps)
        .map(
          ([mid, md]) =>
            `<button type="button" class="sp-chip ${mid === this._mapId ? "on" : ""}" data-mid="${_esc(mid)}">${_esc(md?.meta?.title || md?.meta?.floor_name || mid)}</button>`
        )
        .join("");
    }
    const kb = sr.getElementById("st-kernel-badge");
    if (kb) kb.textContent = this._data.native_rust ? "Rust spatial-core" : "Python Fallback";

    const fnIn = sr.getElementById("st-fname");
    if (fnIn && document.activeElement !== fnIn) fnIn.value = meta.title || meta.floor_name || this._mapId;
    const dimIn = sr.getElementById("st-dim");
    if (dimIn && document.activeElement !== dimIn) dimIn.value = `${Number(meta.physical_width_m || meta.width_m || 12).toFixed(1)} x ${Number(meta.physical_height_m || meta.height_m || 9).toFixed(1)}`;
    const urlIn = sr.getElementById("st-url");
    if (urlIn && document.activeElement !== urlIn) urlIn.value = String((meta.bg_image || meta.image_url || "") || "").startsWith("data:") ? "" : String((meta.bg_image || meta.image_url || "") || "");

    const stageEl = sr.getElementById("st-stage");
    const imgEl = sr.getElementById("st-img");
    const ar = Number(meta.aspect_ratio || (meta.width_m && meta.height_m ? meta.width_m / meta.height_m : 1.3333));
    if (stageEl && ar > 0.2) stageEl.style.aspectRatio = `${ar.toFixed(4)} / 1`;
    if (imgEl) {
      if ((meta.bg_image || meta.image_url || "")) {
        if (imgEl.getAttribute("src") !== (meta.bg_image || meta.image_url || "")) imgEl.setAttribute("src", (meta.bg_image || meta.image_url || ""));
        imgEl.hidden = false;
      } else {
        imgEl.hidden = true;
      }
    }

    const vacs = this._data.discovery?.vacuum_candidates || [];
    const vacSel = sr.getElementById("st-vac-sel");
    if (vacSel) {
      vacSel.innerHTML = vacs.length
        ? vacs.map((v) => `<option value="${_esc(v.id)}">${_esc(v.name)} (${v.map_entity_id ? _esc(v.map_entity_id) : "无地图相机"}${v.has_calibration ? " · SLAM激光标定" : ""}${v.room_count ? ` · ${v.room_count}房间` : ""})</option>`).join("")
        : `<option value="">未自动发现扫地机 (可在下方直接填 camera.* 地图实体)</option>`;
    }
    const cands = this._data.discovery?.radar_candidates || [];
    const candSel = sr.getElementById("st-cand");
    if (candSel) {
      candSel.innerHTML = cands.length
        ? cands.map((c) => `<option value="${_esc(c.id)}">${_esc(c.radar_name)} (${_esc(c.kind)} · ${_esc(c.model)})</option>`).join("")
        : `<option value="">未发现待纳管雷达 (支持手动添加或 UDP :18888)</option>`;
    }

    const radars = this._data.stream?.radars || {};
    const rList = sr.getElementById("st-radars");
    if (rList) {
      rList.innerHTML = Object.entries(radars)
        .filter(([, r]) => (r.map_group || "default") === this._mapId)
        .map(
          ([rn, r]) => `
          <div class="sp-item">
            <div>
              <b>${_esc(rn)}</b>
              <div class="sp-muted">(${Number(r.layout?.origin_x ?? 50).toFixed(1)}%, ${Number(r.layout?.origin_y ?? 50).toFixed(1)}%) · ${Number(r.layout?.rotation ?? 0).toFixed(0)}°</div>
            </div>
            <div class="sp-tools">
              <button class="sp-chip ${rn === this._selectedRadar ? "on" : ""}" data-ract="sel" data-rn="${_esc(rn)}" type="button">选中</button>
              <button class="sp-chip" data-ract="del" data-rn="${_esc(rn)}" type="button">移除</button>
            </div>
          </div>`
        )
        .join("");
    }

    const rmseEl = sr.getElementById("st-rmse");
    if (rmseEl) {
      if (this._calibPairs.length) {
        rmseEl.textContent = `已采点 ${this._calibPairs.length} 个`;
      } else if (this._calibResult) {
        rmseEl.textContent = `RMSE ${(this._calibResult.rmse_m * 100).toFixed(1)} cm${this._calibResult.high_residual_warning ? " ⚠" : " ✓"}`;
      } else {
        rmseEl.textContent = "";
      }
    }

    const bindSel = sr.getElementById("st-bind-target");
    if (bindSel) {
      if (this._tool === "pin") {
        const devs = this._data.discovery?.unihome_devices || [];
        bindSel.innerHTML = devs.map((d) => `<option value="${_esc(d.did)}">${_esc(d.name)} (${_esc(d.room || d.model)})</option>`).join("");
      } else {
        const areas = this._data.discovery?.areas || [];
        bindSel.innerHTML = `<option value="">-- 可选绑定 HA 区域 --</option>` + areas.map((a) => `<option value="${_esc(a.area_id)}">${_esc(a.name)} (门磁:${(a.door_entities || []).length})</option>`).join("");
      }
    }

    const zList = sr.getElementById("st-zones");
    if (zList) {
      const rows = [];
      for (const [zt, zh] of ZONE_TYPES) {
        const arr = zt.startsWith("hw_") ? radars[this._selectedRadar]?.[zt] || [] : m.zones?.[zt] || [];
        for (const z of arr) {
          const zid = z.id || z.name;
          rows.push(`<div class="sp-item"><span><span class="sp-badge">${_esc(zh.split(" ")[0])}</span> ${_esc(z.name || zid)}</span><button class="sp-chip" data-zdel="${_esc(zid)}" data-zt="${_esc(zt)}" type="button">删除</button></div>`);
        }
      }
      for (const p of m.zones?.device_pins || []) {
        rows.push(`<div class="sp-item"><span><span class="sp-badge">图钉</span> ${_esc(p.name || p.label || "")}</span><button class="sp-chip" data-zdel="${_esc(p.id)}" data-zt="device_pins" type="button">删除</button></div>`);
      }
      zList.innerHTML = rows.join("") || `<div class="sp-muted">点击顶部「绘制分区」或「放置设备」在户型图上点选顶点</div>`;
    }
  }

  _drawCanvas() {
    drawStudioCanvas(this);
  }
}

if (typeof customElements !== "undefined" && !customElements.get("unihome-spatial-studio")) {
  customElements.define("unihome-spatial-studio", UniHomeSpatialStudio);
}

export function render({ data, lang, panel }) {
  if (typeof queueMicrotask === "function" && panel?.shadowRoot) {
    queueMicrotask(() => {
      const el = panel.shadowRoot.querySelector("unihome-spatial-studio");
      if (el?.bindContext) {
        const wsMap = panel.constructor?.WS || {
          SPATIAL_STATUS: "unihome/spatial_status",
          SPATIAL_MAP_SAVE: "unihome/spatial_map_save",
          SPATIAL_MAP_DELETE: "unihome/spatial_map_delete",
          SPATIAL_FLOORPLAN_UPLOAD: "unihome/spatial_floorplan_upload",
          SPATIAL_RADAR_SAVE: "unihome/spatial_radar_save",
          SPATIAL_RADAR_DELETE: "unihome/spatial_radar_delete",
          SPATIAL_ZONE_SAVE: "unihome/spatial_zone_save",
          SPATIAL_CALIBRATE: "unihome/spatial_calibrate",
          SPATIAL_HW_SYNC: "unihome/spatial_hw_sync",
          SPATIAL_IMPORT_RMM: "unihome/spatial_import_rmm",
          SPATIAL_IMPORT_VACUUM: "unihome/spatial_import_vacuum",
          SPATIAL_EXPORT_RMM: "unihome/spatial_export_rmm",
          SPATIAL_HISTORY: "unihome/spatial_history",
        };
        el.bindContext({ data, panel, lang, WS: wsMap });
      }
    });
  }
  const isZh = String(lang || "zh").startsWith("zh");
  const mapCount = Object.keys(data?.stream?.maps || {}).length;
  const radarCount = Object.keys(data?.stream?.radars || {}).length;
  return `
    <div class="banner" style="margin-bottom:14px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap">
      <div><b>${isZh ? "空间雷达与全屋户型工作台" : "Spatial Radar & Floorplan Studio"}</b> · <span>${isZh ? `已纳管 ${mapCount} 张楼层户型 · ${radarCount} 台毫米波/存在传感器 · 支持扫地机 SLAM 一键建图 · 零 Recorder 写入` : `${mapCount} floorplans · ${radarCount} spatial sensors · Vacuum SLAM import · Zero Recorder bloat`}</span></div>
      <button class="btn sm" data-a="lazy" data-mod="spatial" data-fn="refresh">${isZh ? "刷新发现" : "Refresh"}</button>
    </div>
    <unihome-spatial-studio></unihome-spatial-studio>
  `;
}

export async function handleAction({ fn, panel, WS }) {
  if (fn === "refresh" && panel) {
    const res = await panel._ws(WS.SPATIAL_STATUS || "unihome/spatial_status");
    if (res && panel._s) {
      panel._s.spatial = res;
      panel._render();
    }
  }
}
