// Ecosystems view styles and shared form/card UI primitives.
import { arcDraftKey, areClipUrlsFresh, bannerHtml, bumpClipCacheVersion, busyCall, COMMON_STATE_ZH, copyText, detailsBox, detailsCss, dotPill, draftOr, esc as _esc, fieldHtml, fmtClipBytes, fmtClipDuration, fmtClipEventType, fmtClipTime, fmtFloat, fmtIsoFinishTime, fmtOptionLabel, fmtScaledValUnit, fmtUnit, fmtUptime, getClipCacheVersion, handleRouterBleAction, hasValState, isClipUrlFresh, isZhLang, lazyDraft, loadingMarkup, NO_AUTO, openCameraArchive, openMoreInfo, opt, pickLocale, safeClipUrl, safeHrefUrl, safeImgSrc, safeSvgImg, startHaWebRtc, stopAllHaWebRtc, stopHaWebRtc, swRow, syncHaWebRtcVideo, useCss } from "./view-utils.js";
import { ECO_STATE_ZH, L, MB_DOMAINS, PROTO_ICONS, PROTO_ORDER, ecoPillCls, fmtEcoState, loc } from "./ecosystems-view-i18n.js";

export const ECO_CSS = `
.eco-page{font-variant-numeric:tabular-nums;min-inline-size:0;max-inline-size:100%}
.eco-page .card,.eco-cam-card,.eco-node-card,.eco-page .banner,.eco-page .row,.eco-page .name,.eco-page .fg-fs,.eco-page .form-grid,.eco-page .field{min-inline-size:0;min-width:0;max-inline-size:100%}
.eco-page .fg-fs{inline-size:100%}
.eco-page .card,.eco-page .sub-card,.eco-page .btn,.eco-page .pill,.eco-page .chip{box-shadow:none}
.eco-page .card{background:var(--uh-s1);border:1px solid var(--uh-div)}
.eco-page .sub-card{background:var(--uh-s2);border:1px solid color-mix(in oklab,var(--uh-div) 72%,transparent)}
.eco-page .card:hover,.eco-page .btn:hover:not([disabled]){box-shadow:none;transform:none}
.eco-page .card:hover{border-color:color-mix(in oklab,var(--uh-pri) 38%,var(--uh-div))}
.eco-page .pill{border:1px solid var(--uh-div);max-inline-size:100%;overflow:hidden;text-overflow:ellipsis}
.eco-page .pill.ok .dot{box-shadow:none}
.eco-page .chip{border:1px solid var(--uh-div);background:var(--uh-s0);color:var(--uh-sec)}
.eco-page .chip.on{background:color-mix(in oklab,var(--uh-pri) 12%,var(--uh-s1));color:var(--uh-pri);border-color:color-mix(in oklab,var(--uh-pri) 42%,var(--uh-div))}
.eco-page .banner{border:1px solid var(--uh-div);align-items:flex-start}
.eco-page .banner.ok{border-color:color-mix(in oklab,var(--uh-ok) 28%,var(--uh-div))}
.eco-page .banner.err{border-color:color-mix(in oklab,var(--uh-err) 28%,var(--uh-div))}
.eco-page .banner.warn{border-color:color-mix(in oklab,var(--uh-warn) 28%,var(--uh-div))}
.eco-page .banner>div{flex:1 1 0%;min-width:0;overflow-wrap:anywhere;word-break:normal;line-height:1.45}
.eco-err-msg{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:3;line-clamp:3;overflow:hidden;min-width:0;max-inline-size:100%;overflow-wrap:anywhere;word-break:normal;line-height:1.45}
.eco-page .row .name{flex:1 1 180px;min-width:0}
.eco-page .proto-grid>.card{background:color-mix(in oklab,var(--uh-s2) 34%,var(--uh-s1));border:1px solid var(--uh-div);padding:16px 18px}
.eco-page .proto-grid>.card.is-off{opacity:.78;background:color-mix(in oklab,var(--uh-s2) 55%,var(--uh-s1))}
.eco-page .tog-row{display:flex;align-items:center;gap:10px;width:100%;max-inline-size:100%}
.eco-page .tog-row .sw{flex:0 0 40px;inline-size:40px;min-inline-size:40px;max-inline-size:40px;block-size:22px;margin:0}
.eco-page .tog-row>span{flex:1;min-inline-size:0;white-space:normal;word-break:break-word;line-height:1.4}
.eco-page a.btn{text-decoration:none}
.eco-page a.btn.pri{color:#fff}
.eco-page .kv-rows .kv{display:flex;align-items:center;justify-content:space-between;padding:8px 0;gap:10px;min-inline-size:0}
.eco-page .kv-rows .kv>span:first-child{flex:0 1 auto;min-inline-size:0;max-inline-size:48%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.eco-page .kv-rows .kv>span:last-child{flex:1 1 auto;min-inline-size:0;display:flex;align-items:center;justify-content:flex-end;gap:8px;flex-wrap:nowrap;text-align:right}
.eco-page .kv-rows .kv>span:last-child>.num{min-inline-size:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.eco-page .kv-rows .kv select{flex:0 1 auto;min-inline-size:0;width:auto;max-inline-size:min(100%,196px);min-height:32px;padding:4px 10px;font-size:13px;overflow:hidden;text-overflow:ellipsis}
.eco-page .meta-line{gap:4px 10px;font-variant-numeric:tabular-nums}
.eco-page .gd{grid-template-columns:repeat(auto-fill,minmax(min(268px,100%),1fr))}
.eco-page .proto-grid{grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr));align-items:stretch;gap:14px}
.eco-page .proto-grid:has(details[open]){align-items:start}
.eco-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(260px,100%),1fr));gap:10px}
.eco-cam-grid{grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr));align-items:stretch;gap:14px}
.eco-cam-grid:has(details[open],video){align-items:start}
.eco-node-grid{grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));align-items:stretch;gap:14px}
.eco-node-grid:has(details[open]){align-items:start}
.eco-proto-card,.eco-cam-card,.eco-node-card{display:flex;flex-direction:column;height:100%}
.eco-proto-card{gap:10px}
.eco-cam-card{gap:6px}
.eco-proto-card>h2,.eco-cam-card>h2,.eco-node-card>h2{flex-wrap:nowrap;gap:8px}
.eco-hd-title{flex:1 1 auto;min-inline-size:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.eco-hd-ctl{display:inline-flex;align-items:center;gap:6px;flex:none;margin-inline-start:auto}
.eco-proto-body{flex:1 1 auto;display:flex;flex-direction:column;gap:8px;min-inline-size:0}
.eco-proto-summary{padding:8px 10px;border-radius:10px;background:color-mix(in oklab,var(--uh-s2) 55%,transparent);border:1px solid var(--uh-div);display:flex;flex-direction:column;gap:6px}
.eco-card-bottom{margin-top:auto;display:flex;flex-direction:column;gap:8px;padding-top:4px}
.eco-cam-card .card-foot,.eco-node-card .card-foot{margin-top:auto}
.eco-card-bottom .card-foot{margin-top:0}
.eco-node-card .card-foot{gap:6px;flex-wrap:wrap}
.eco-node-card .card-foot .btn.sm{padding:5px 9px;font-size:12.5px;gap:4px;min-height:30px;white-space:nowrap}
.eco-node-metrics{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;margin:8px 0}
.eco-nm{display:flex;align-items:center;justify-content:space-between;gap:6px;padding:6px 10px;border-radius:9px;background:color-mix(in oklab,var(--uh-s2) 55%,transparent);border:1px solid color-mix(in oklab,var(--uh-div) 75%,transparent);font-size:12.5px;min-inline-size:0}
.eco-nm>span:first-child{color:var(--uh-sec);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-inline-size:0}
.eco-nm>.num{font-weight:600;white-space:nowrap;flex:none}
.cam-stat-chips{display:flex;flex-wrap:wrap;gap:6px;margin:4px 0 2px}
.cam-stat-chip{display:inline-flex;align-items:center;gap:5px;padding:4px 9px;border-radius:8px;background:color-mix(in oklab,var(--uh-s2) 60%,transparent);border:1px solid var(--uh-div);font-size:12px;min-inline-size:0}
.cam-stat-chip>span:first-child{color:var(--uh-sec)}
.cam-stat-chip>b{font-weight:600;font-variant-numeric:tabular-nums}
.cam-stream{display:grid;grid-template-columns:minmax(0,1fr);gap:4px;padding:8px 0;border-top:1px solid var(--uh-div)}
.cam-stream:first-child{border-top:0}
.cam-stream-top{display:flex;align-items:center;gap:8px;min-inline-size:0}
.cam-stream-name{flex:1;min-inline-size:0;font-size:13px;font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cam-stream-id{display:block;min-inline-size:0;font-size:11.5px;color:var(--uh-sec);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mb-qr{display:flex;align-items:center;gap:16px;flex-wrap:wrap;padding:12px;border-radius:12px;background:color-mix(in oklab,var(--uh-s2) 38%,var(--uh-s1));border:1px solid var(--uh-div)}
.mb-qr-svg{width:136px;height:136px;padding:6px;border-radius:10px;background:#fff;border:1px solid var(--uh-div);flex:none;display:flex;align-items:center;justify-content:center}
.mb-qr-svg img,.mb-qr-svg svg{width:100%;height:100%;display:block}
.eco-strip{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:8px;margin-bottom:12px}
.eco-strip-item{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:8px 10px;border-radius:10px;background:var(--uh-s2);border:1px solid var(--uh-div);font-size:12.5px;min-inline-size:0}
.eco-meter{height:6px;border-radius:999px;background:var(--uh-s2);overflow:hidden;border:1px solid var(--uh-div);margin:6px 0}
.eco-meter>i{display:block;height:100%;background:var(--uh-pri);border-radius:999px}
.eco-meter.warn>i{background:var(--uh-warn)}
.eco-meter.err>i{background:var(--uh-err)}
.cur-tabs{display:flex;gap:4px;overflow-x:auto;border-bottom:1px solid var(--uh-div);margin:8px 0 12px;scrollbar-width:none}
.cur-tabs::-webkit-scrollbar{display:none}
.cur-tabs [role="tab"]{position:relative;flex:none;background:none;border:0;color:var(--uh-sec);font:inherit;font-size:13.5px;font-weight:500;padding:8px 14px;cursor:pointer;white-space:nowrap}
.cur-tabs [role="tab"]:focus-visible{outline:2px solid var(--uh-pri);outline-offset:-2px;border-radius:6px}
.cur-tabs [role="tab"][aria-selected="true"]{color:var(--uh-pri);font-weight:600}
.cur-tabs [role="tab"][aria-selected="true"]::after{content:"";position:absolute;inset:auto 10px 0;border-block-end:2.5px solid var(--uh-pri);border-radius:2px}
.cur-tabpanel[hidden]{display:none}
.cur-substeps-wrap{margin:4px 0 12px}
.cur-substeps{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;list-style:none;padding:0;margin:0}
.cur-step-btn{width:100%;display:flex;align-items:center;gap:10px;padding:9px 11px;border-radius:11px;border:1px solid var(--uh-div);background:var(--uh-s2);color:inherit;font:inherit;text-align:left;cursor:pointer;transition:border-color .15s,background .15s}
.cur-step-btn:hover{border-color:var(--upb)}
.cur-step-btn[aria-current="step"]{border-color:var(--uh-pri);background:var(--us)}
.cur-step-num{flex:none;width:24px;height:24px;border-radius:999px;display:inline-flex;align-items:center;justify-content:center;font-size:12px;font-weight:700;background:var(--um);color:var(--uh-sec)}
.cur-step-btn[aria-current="step"] .cur-step-num{background:var(--uh-pri);color:#fff}
.cur-step-btn.done .cur-step-num{background:color-mix(in oklab,var(--uh-pri) 18%,transparent);color:var(--uh-pri)}
.cur-step-txt{min-inline-size:0;display:grid;gap:2px}
.cur-step-txt b{font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.cur-step-txt small{font-size:11.5px;color:var(--uh-sec);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.cur-seg{display:inline-flex;flex-wrap:wrap;gap:4px;padding:3px;border-radius:10px;background:var(--uh-s2);border:1px solid var(--uh-div)}
.cur-seg .btn.sm{border:0;min-height:28px}
.eco-page .eco-details-body{padding:12px 14px 14px}
.cur-drawer-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:8px 10px;border-radius:9px;background:color-mix(in oklab,var(--uh-s2) 60%,transparent);border:1px solid color-mix(in oklab,var(--uh-div) 75%,transparent);margin-bottom:10px}
.cur-create-row{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) auto;gap:10px 12px;align-items:end}
.cur-assign-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(370px,100%),1fr));gap:8px}
.cur-assign-item{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:9px 11px;border-radius:10px;border:1px solid var(--uh-div);background:var(--uh-s1);min-inline-size:0}
.cur-assign-info{flex:1 1 0%;min-inline-size:0;display:grid;gap:3px}
.cur-assign-top{display:flex;align-items:center;gap:6px;min-inline-size:0}
.cur-assign-top b{font-size:13px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-inline-size:0}
.cur-assign-top .pill{flex:none}
.cur-eid{display:block;font-size:11.5px;color:var(--uh-sec);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-inline-size:0}
.cur-assign-act{display:flex;align-items:center;gap:6px;flex:none}
.cur-assign-act select{width:104px;min-width:92px;min-height:30px;padding:3px 8px;font-size:12.5px}
.cur-ha-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(290px,100%),1fr));gap:10px;margin:10px 0;align-items:stretch}
.cur-ha-card{display:grid;grid-template-rows:auto 1fr auto;gap:10px;padding:12px 14px;border-radius:12px;border:1px solid var(--uh-div);background:var(--uh-s0);height:100%}
.cur-ha-card.dirty{border-color:color-mix(in oklab,var(--uh-warn) 55%,var(--uh-div))}
.cur-ha-head{display:grid;gap:5px;min-inline-size:0}
.cur-ha-flags{display:flex;flex-wrap:wrap;gap:4px}
.cur-eco-rows{display:grid;gap:4px;align-content:start}
.cur-eco-row{display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;padding:4px 9px;border-radius:7px;border:1px solid color-mix(in oklab,var(--uh-div) 70%,transparent);background:var(--uh-s1);color:inherit;font:inherit;font-size:12px;cursor:pointer;min-inline-size:0;transition:border-color .15s,background .15s}
.cur-eco-row:hover{border-color:var(--uh-pri);background:var(--us)}
.cur-eco-row.is-custom{border-color:color-mix(in oklab,var(--uh-pri) 35%,var(--uh-div));background:color-mix(in oklab,var(--us) 55%,var(--uh-s1))}
.cur-eco-row>span{color:var(--uh-sec);flex:none}
.cur-eco-row>b{font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-inline-size:0;text-align:right}
.cur-ha-foot{display:flex;align-items:center;gap:6px;padding-top:8px;border-top:1px solid color-mix(in oklab,var(--uh-div) 65%,transparent);flex-wrap:wrap}
.cur-ha-foot .danger-ghost{margin-inline-start:0}
.cur-sheet-list{display:grid;gap:6px;margin:8px 0;max-height:300px;overflow-y:auto;scrollbar-gutter:stable;overscroll-behavior:contain}
.cur-sheet-row{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;padding:8px 11px;border-radius:9px;border:1px solid var(--uh-div);background:var(--uh-s0);font-size:12.5px}
.cur-rm-grid{display:grid;gap:8px;margin:10px 0;container-type:inline-size}
.cur-rm-card{display:grid;grid-template-columns:minmax(150px,1fr) auto minmax(220px,1.5fr);gap:8px 12px;align-items:center;min-height:74px;padding:10px 12px;border-radius:11px;border:1px solid var(--uh-div);background:var(--uh-s0)}
.cur-rm-card.dirty{border-color:color-mix(in oklab,var(--uh-pri) 55%,var(--uh-div))}
.cur-rm-src{min-inline-size:0;display:grid;gap:4px}
.cur-rm-title{display:flex;flex-wrap:wrap;align-items:center;gap:6px}
.cur-rm-arrow{display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;border-radius:999px;background:var(--uh-s2);border:1px solid var(--uh-div);font-weight:700;color:var(--uh-sec)}
.cur-rm-arrow.changed{background:var(--us);border-color:var(--uh-pri);color:var(--uh-pri)}
.cur-rm-dst{min-inline-size:0;display:grid;gap:5px}
.cur-rm-input-row{display:flex;flex-wrap:wrap;align-items:center;gap:6px}
.cur-rm-input-row input[type="text"]{flex:1 1 150px;min-width:120px;padding:5px 9px;font-size:13px;border:1px solid var(--uh-div);border-radius:8px;background:var(--uh-s1);color:inherit}
.cur-rm-preview{display:flex;flex-wrap:wrap;align-items:center;gap:6px;font-size:11.5px;color:var(--uh-sec)}
.cur-rm-preview .btn.sm{min-height:24px;padding:2px 8px;font-size:11.5px}
.cur-toolbar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:10px 0}
.cur-toolbar .search{flex:1 1 200px;min-width:160px}
.cur-toolbar select{width:auto;min-width:120px}
.cur-pol-top{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:10px 12px;align-items:end;margin-bottom:10px}
.cur-pol-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:6px 14px;margin:8px 0}
.cur-kpi-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:8px;margin:8px 0 12px}
.cur-kpi{padding:10px 12px;border-radius:10px;border:1px solid var(--uh-div);background:var(--uh-s2);display:grid;gap:4px}
.cur-kpi small{font-size:12px;color:var(--uh-sec)}
.cur-kpi b{font-size:17px;font-variant-numeric:tabular-nums}
.cur-foot{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-top:12px;padding-top:10px;border-top:1px solid var(--uh-div)}
.cur-foot-note{font-size:12.5px;color:var(--uh-sec)}
.table-wrapper{overflow:auto;scrollbar-gutter:stable;overscroll-behavior:contain;border:1px solid var(--uh-div);border-radius:10px;background:var(--uh-s0);container-type:inline-size}
.cur-table{width:100%;border-collapse:collapse;font-size:12.5px}
.cur-table-ents{table-layout:fixed;width:100%}
.cur-table-ents td,.cur-table-ents th{overflow:hidden}
.cur-cell-ent{display:grid;gap:2px;min-inline-size:0}
.cur-cell-ent b{display:block;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cur-code-trunc{display:inline-block;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;vertical-align:middle}
.cur-cell-type,.cur-cell-reason{display:flex;flex-wrap:wrap;align-items:center;gap:4px;min-inline-size:0}
.cur-table th{position:sticky;top:0;background:var(--uh-s2);text-align:left;padding:8px 10px;font-weight:600;border-bottom:1px solid var(--uh-div);white-space:nowrap;z-index:1}
.cur-table td{padding:7px 10px;border-bottom:1px solid color-mix(in oklab,var(--uh-div) 65%,transparent);vertical-align:middle}
.cur-table tr:last-child td{border-bottom:0}
.cur-table input[type="text"]{min-width:110px;padding:4px 8px;font-size:12.5px;border:1px solid var(--uh-div);border-radius:7px;background:var(--uh-s1);color:inherit}
.cur-crit{background:color-mix(in oklab,var(--uh-err) 14%,transparent);color:var(--uh-err);border-color:color-mix(in oklab,var(--uh-err) 40%,transparent)}
@container (max-width:600px){
  .cur-rm-card{grid-template-columns:minmax(0,1fr)}
  .cur-rm-arrow{display:none}
}
@container (max-width:560px){
  .cur-table-ents{table-layout:auto}
  .cur-table-ents colgroup{display:none}
  .cur-table thead{display:none}
  .cur-table tbody,.cur-table tr,.cur-table td{display:block;width:100%;box-sizing:border-box}
  .cur-table tr{padding:8px 10px;border-bottom:1px solid var(--uh-div)}
  .cur-table td{border:0;padding:4px 0;display:flex;align-items:center;justify-content:space-between;gap:8px}
  .cur-table td::before{content:attr(data-label);font-weight:600;color:var(--uh-sec);flex:none}
}
@media (max-width:720px){.cur-substeps{grid-template-columns:minmax(0,1fr)}}
@media (max-width:640px){.cur-create-row,.cur-pol-top{grid-template-columns:minmax(0,1fr)}.cur-foot{flex-direction:column;align-items:stretch}.cur-foot .acts{justify-content:flex-end;flex-wrap:wrap}.cur-assign-item{flex-wrap:wrap}.cur-assign-act{width:100%;justify-content:flex-end}}
.mb6{margin-bottom:6px}.mb8{margin-bottom:8px}.mb10{margin-bottom:10px}.mb12{margin-bottom:12px}.mt6{margin-top:6px}.mt8{margin-top:8px}.mt10{margin-top:10px}.mt12{margin-top:12px}.my6{margin:6px 0}.my8{margin:8px 0}.my10{margin:10px 0}.eco-note{margin:0 0 10px;font-size:13px}.eco-sub-hdr{font-weight:600;font-size:13px;margin-bottom:6px}
.cam-arc-row{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;padding:7px 10px;border-radius:10px;background:color-mix(in oklab,var(--uh-s2) 48%,transparent);border:1px solid var(--uh-div);margin-top:4px;font-size:12.5px}
.cam-arc-meta{color:var(--uh-sec);font-size:12px;font-variant-numeric:tabular-nums}
.arc-tabs{display:inline-flex;gap:4px;background:var(--uh-s2);padding:3px;border-radius:10px;border:1px solid var(--uh-div)}
.arc-tabs [role="tab"]{border:0;background:transparent;color:var(--uh-sec);font:inherit;font-size:12.5px;font-weight:600;padding:5px 12px;border-radius:8px;cursor:pointer;white-space:nowrap}
.arc-tabs [role="tab"][aria-selected="true"]{background:var(--uh-s1);color:var(--uh-fg);box-shadow:0 1px 2px rgba(0,0,0,.08)}
.arc-dev-list{display:grid;gap:8px;margin:8px 0}
.arc-dev-card{padding:10px;border-radius:10px;border:1px solid var(--uh-div);background:color-mix(in oklab,var(--uh-s2) 32%,var(--uh-s1));display:flex;flex-direction:column;gap:8px}
.arc-dev-top{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px}
.arc-ov-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.arc-clip-list{display:grid;gap:8px;max-height:420px;overflow:auto;margin-top:10px}
.arc-clip-row{display:flex;align-items:center;gap:10px;padding:8px 10px;border-radius:10px;border:1px solid var(--uh-div);background:color-mix(in oklab,var(--uh-s2) 24%,var(--uh-s1))}
.arc-clip-thumb{width:112px;height:63px;object-fit:cover;border-radius:8px;background:var(--uh-s1);flex:none}
${detailsCss("eco-details")}
@media (max-width:640px){.eco-page .gd,.eco-cam-grid,.eco-node-grid,.eco-page .proto-grid,.eco-page .form-grid,.arc-ov-grid{grid-template-columns:minmax(0,1fr)}.eco-page .arc-clip-row{flex-wrap:wrap}.eco-page .card>h2{flex-wrap:wrap;row-gap:6px}.eco-page .card:is(.eco-proto-card,.eco-cam-card,.eco-node-card)>h2{flex-wrap:nowrap}.eco-page .card>h2 .acts{width:100%;flex-wrap:wrap;justify-content:flex-start;gap:6px}.eco-page .row{flex-wrap:wrap;gap:8px}.eco-page .row .acts{width:100%;flex-wrap:wrap;justify-content:flex-start;gap:6px}.eco-page .btn,.eco-page .pill{white-space:nowrap}.eco-page code{overflow-wrap:anywhere}}
`;

export const eb = (fn, label, { cls = "", ic = "", attrs = "", dis = false } = {}) =>
  `<button type="button" class="btn sm${cls ? ` ${cls}` : ""}" data-a="lazy" data-mod="ecosystems" data-fn="${fn}"${attrs ? ` ${attrs}` : ""}${dis ? " disabled" : ""}>${ic}${label}</button>`;
export const bi = (esc, bind, val, { type = "", ph = "", cls = "", attrs = NO_AUTO, extra = "" } = {}) =>
  `<input${type ? ` type="${type}"` : ""} data-bind="lazy.ecosystems.${bind}" value="${esc(val)}"${ph ? ` placeholder="${esc(ph)}"` : ""}${cls ? ` class="${cls}"` : ""}${attrs ? ` ${attrs}` : ""}${extra}>`;
export const bf = (esc, label, bind, val, o = {}) => fieldHtml(esc(label), bi(esc, bind, val, o), o.fCls || "");
export const bs = (esc, label, bind, cur, pairs, { fCls = "", attrs = "" } = {}) =>
  fieldHtml(esc(label), `<select data-bind="lazy.ecosystems.${bind}"${attrs ? ` ${attrs}` : ""}>${pairs.map(([v, l]) => opt(v, l, cur === v, false, esc)).join("")}</select>`, fCls);
export const subBox = (icon, open, sum, body, bind = "", style = "margin:6px 0 0") =>
  detailsBox("sub-card", bind, open, `${sum}<span class="sp"></span>${icon("chevron-down", 16, "chev")}`, body, style);
export const ecoBox = (icon, ic, icSz, title, body, { bind = "", open = false, pill = "", style = "" } = {}) =>
  detailsBox("eco-details", bind, open, `${icon(ic, icSz)}<span>${title}</span>${pill}<span class="sp"></span>${icon("chevron-down", 16, "chev")}`, body, style);

export function fsBlock(icon, iconName, titleHtml, bodyHtml, { extra = "", mt = 14, pt = 14, fs = 14, icSize = 16 } = {}) {
  return `<fieldset class="fg-fs" style="margin:${mt}px 0 0;padding-top:${pt}px;border-top:1px solid var(--uh-div)"><legend style="display:flex;align-items:center;gap:8px;width:100%;font-size:${fs}px;color:var(--primary-text-color)">${icon(iconName, icSize)}<span>${titleHtml}</span>${extra}</legend>${bodyHtml}</fieldset>`;
}

export function renderEntityControl(e, s, esc, icon, isZh) {
  if (!e || !e.entity_id) return "";
  if (e.domain === "light" || e.domain === "switch") {
    const isOn = e.state === "on";
    const actLbl = isOn ? s.turn_off : s.turn_on;
    return `<button type="button" class="tog ${isOn ? "on" : ""}" aria-pressed="${isOn}" title="${esc(actLbl)}" aria-label="${esc(`${e.name || ""} ${actLbl}`.trim())}" data-a="lazy" data-mod="ecosystems" data-fn="ent_toggle" data-domain="${esc(e.domain)}" data-eid="${esc(e.entity_id)}" data-on="${isOn ? "1" : "0"}"></button>`;
  }
  if (e.domain === "button") {
    return `<button type="button" class="btn sm" data-a="lazy" data-mod="ecosystems" data-fn="ent_press" data-eid="${esc(e.entity_id)}">${icon("gesture-tap-button", 14)}${esc(s.press_btn)}</button>`;
  }
  if (e.domain === "select" && Array.isArray(e.options) && e.options.length) {
    return `<select aria-label="${esc(e.name || "")}" data-ch="eco_ctl" data-mode="sel_opt" data-eid="${esc(e.entity_id)}">${e.options.map((v) => opt(v, fmtEcoState(v, isZh, e.option_labels), String(v) === String(e.state), false, esc)).join("")}</select>`;
  }
  if (e.domain === "media_player") {
    const isPlaying = e.state === "playing";
    const svc = isPlaying ? "media_pause" : "media_play";
    return `<button type="button" class="btn sm ${isPlaying ? "pri" : ""}" data-a="lazy" data-mod="ecosystems" data-fn="ent_media" data-eid="${esc(e.entity_id)}" data-svc="${esc(svc)}">${icon(isPlaying ? "pause" : "play", 14)}${esc(isPlaying ? s.media_pause : s.media_play)}</button>`;
  }
  return "";
}

export function renderMetaLine(parts) {
  const xs = parts.filter(Boolean);
  return xs.length ? `<div class="meta-line">${xs.map((p) => `<span>${p}</span>`).join("")}</div>` : "";
}

export const _cleanEcoLabel = (name) => String(name || "").replace(/([\u4e00-\u9fff]{2,4})\1+/g, "$1");

export function renderEntityRow(e, s, esc, icon, isZh) {
  const ctl = renderEntityControl(e, s, esc, icon, isZh);
  const unit = hasValState(e.state) ? fmtUnit(e.unit, isZh) : "";
  const hideState = e.domain === "button" || e.domain === "switch" || e.domain === "light" || (e.domain === "select" && Array.isArray(e.options) && e.options.length);
  const valSpan = hideState ? "" : `<span class="num">${esc(fmtEcoState(e.state, isZh, e.option_labels, e.state_label))}${unit ? ` ${esc(unit)}` : ""}</span>`;
  const cleanName = _cleanEcoLabel(e.name || "");
  return `<div class="kv"><span title="${esc(cleanName)}">${esc(cleanName || "–")}</span><span class="acts">${valSpan}${ctl}</span></div>`;
}

export function renderHaCards(items, emptyMsg, iconName, s, { esc, icon, isZh }) {
  if (!items.length) return `<p class="muted" style="margin:6px 0">${esc(emptyMsg)}</p>`;
  return `<div class="grid gd">${items.map((d) => {
    const allEnts = Array.isArray(d.entities) ? d.entities : [];
    const headEnts = allEnts.slice(0, 8).map((e) => renderEntityRow(e, s, esc, icon, isZh)).join("");
    const tailEnts = allEnts.slice(8);
    const tailHtml = tailEnts.length
      ? subBox(icon, false, `<span>${esc(s.more_entities)} (${tailEnts.length})</span>`, `<div class="kv-rows">${tailEnts.map((e) => renderEntityRow(e, s, esc, icon, isZh)).join("")}</div>`)
      : "";
    const hero = d.hero || null;
    const heroLbl = (val, raw) => (val ? (isZh && /[\u4e00-\u9fff]/.test(String(val)) ? String(val) : fmtEcoState(raw || val, isZh)) : "");
    const heroState = hero ? heroLbl(hero.state, hero.state_raw) : "";
    const heroProg = hero ? heroLbl(hero.program, hero.program_raw) : "";
    const heroDoor = hero ? heroLbl(hero.door, hero.door_raw) : "";
    const heroPills = hero ? [
      heroState ? `<span class="pill ${["运行中", "running", "run"].includes(String(hero.state_raw || hero.state).toLowerCase()) ? "ok" : "pri"}">${esc(heroState)}</span>` : "",
      heroProg ? `<span class="pill">${esc(heroProg)}</span>` : "",
      hero.progress != null ? `<span class="pill num">${esc(hero.progress)}%</span>` : "",
      hero.finish_time ? `<span class="pill num">${esc(fmtIsoFinishTime(hero.finish_time, isZh) || hero.finish_time)}</span>` : "",
      heroDoor ? `<span class="pill">${esc(heroDoor)}</span>` : "",
    ].filter(Boolean).join("") : "";
    const heroBlock = heroPills ? `<div class="meta-line" style="margin:6px 0 4px">${heroPills}</div>${hero.progress != null ? `<div class="eco-meter"><i style="width:${Math.min(100, Math.max(0, Number(hero.progress) || 0))}%"></i></div>` : ""}` : "";
    const meta = renderMetaLine([
      d.manufacturer ? esc(d.manufacturer) : "",
      d.model ? `<code>${esc(d.model)}</code>` : "",
      d.entity_count ? `<span class="num">${esc(d.entity_count)} ${esc(s.entities)}</span>` : "",
    ]);
    return `<article class="card">
      <h2>${icon(iconName, 20)}<span>${esc(d.name || "–")}</span><span class="sp"></span><span class="pill pri">${esc(d.brand || d.domain || "–")}</span></h2>
      ${meta}
      ${heroBlock}
      ${headEnts ? `<div class="kv-rows">${headEnts}</div>` : ""}
      ${tailHtml}
    </article>`;
  }).join("")}</div>`;
}
