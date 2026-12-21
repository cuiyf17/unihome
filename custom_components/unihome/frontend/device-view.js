// Lazy-loaded device control and settings dialog view.
import { areClipUrlsFresh, bumpClipCacheVersion, COMMON_STATE_ZH, copyText, ensureStyle, esc as _esc, fieldHtml, fmtBytes, fmtClipBytes, fmtClipDuration, fmtClipEventType, fmtClipTime, fmtEventTime, fmtFloat, fmtIsoFinishTime, fmtLocalFullTime, fmtMs, fmtOptionLabel, fmtRelTime, fmtScaledValUnit, fmtStep, fmtUnit, fmtUptime, getClipCacheVersion, haFormatState, hasValState, isClipUrlFresh, isIsoTimestamp, isZhLang, lazyDraft, openCameraArchive, openMoreInfo, opt, pickLocale, rangeSlider, safeClipUrl, safeImgSrc, safeNum, setHaWebRtcMuted, sliderPct, startHaWebRtc, stopAllHaWebRtc, stopHaWebRtc, syncHaWebRtcVideo } from "./view-utils.js";

export { fmtBytes, fmtScaledValUnit, fmtUnit, fmtUptime };

const L = {
  zh: {
    tab_control: "设备控制",
    tab_settings: "功能设置",
    tab_sensors: "状态与日志",
    tab_link: "设备设置",
    close: "关闭",
    fav: "设为常用",
    online: "在线",
    offline: "离线",
    room_none: "未分配房间",
    power_on: "已开启",
    power_off: "已关闭",
    brightness: "亮度",
    color_temp: "色温",
    warm: "暖光",
    neutral: "自然",
    cool: "冷白",
    sc_day: "明亮日光",
    sc_warm: "温馨暖光",
    sc_read: "专注阅读",
    sc_night: "柔和夜灯",
    rgb_color: "彩光氛围",
    effect: "动态灯效",
    hvac_mode: "运行模式",
    target_temp: "目标温度",
    current_temp: "室内温度",
    water_temp: "当前水温",
    fan_mode: "风速档位",
    swing_mode: "扫风方向",
    hswing_mode: "左右扫风",
    preset_mode: "模式预设",
    position: "开合度",
    tilt: "叶片角度",
    open: "打开",
    stop: "暂停",
    close_cover: "关闭",
    fan_speed: "风速",
    oscillate: "自动摇头",
    direction: "风向",
    dir_forward: "正转",
    dir_reverse: "反转",
    humidity: "目标湿度",
    op_mode: "工作模式",
    dehumidifier: "除湿机",
    all_on: "全开",
    all_off: "全关",
    resn_slot: "预约",
    cam_stream: "原生详情",
    cam_webrtc_play: "实况直通 (WebRTC)",
    cam_webrtc_stop: "停止推流",
    cam_webrtc_connecting: "正在唤醒并建立 P2P/WebRTC 直通…",
    cam_webrtc_idle: "待机零占用（点击播放才唤醒建连）",
    cam_mute: "静音",
    cam_unmute: "开启声音",
    lock_cam_title: "门前关联猫眼/摄像头",
    lock_cam_bind: "关联门口摄像头",
    lock_cam_none: "不关联（或按同房间自动匹配）",
    cam_refresh: "刷新抓拍",
    cam_snap: "抓拍",
    cam_sleep: "休眠",
    cam_motion: "移动侦测",
    cam_ir: "红外夜视补光",
    cam_ptz: "云台控制",
    alarm_disarm: "撤防",
    alarm_home: "在家布防",
    alarm_away: "离家布防",
    alarm_night: "夜间布防",
    alarm_code: "安全码",
    alarm_disarmed: "已撤防",
    alarm_armed: "已布防",
    alarm_triggered: "告警触发",
    read_only: "只读",
    door_contact: "门磁",
    recent_unlock: "最近开锁",
    mp_prev: "上一曲",
    mp_next: "下一曲",
    mp_mute: "静音",
    mp_power: "电源",
    start: "开始清扫",
    pause: "暂停",
    locate: "寻找扫地机",
    dock: "返回回充",
    lock: "立即上锁",
    unlock: "远程解锁",
    locked: "门锁已安全上锁",
    unlocked: "门锁已开启",
    volume: "音量",
    play_pause: "播放/暂停",
    press: "执行",
    apply: "应用",
    speaker_title: "小爱语音与指令工坊",
    speaker_text: "输入播报内容或米家指令（如：打开客厅灯、播报天气）",
    speaker_play: "语音播报",
    speaker_exec: "静默指令",
    speaker_wake: "唤醒对话",
    speaker_silent: "静默回复",
    speaker_send: "发送指令",
    speaker_ok: "已发送到小爱音箱",
    speaker_copy_yaml: "复制 HA 仪表盘 YAML",
    speaker_yaml_copied: "已复制小爱播报 YAML（零后台开销原生方案）",
    other_ctl: "更多控制项",
    sched_title: "定时与预约",
    no_controls: "该设备为传感/联动设备，请查看「状态与日志」或「功能设置」。",
    paddles_hint: "轻触开关按键即可切换通断",
    cfg_title: "功能设置",
    cfg_hint: "设备业务功能、场景模式、延时预约与显示微调。",
    cfg_empty: "该设备暂无可调节的功能设置项。",
    dev_cfg_title: "硬件与设备设置",
    dev_cfg_hint: "通电默认状态、指示灯、童锁、按键模式、提示音、校准复位与系统维护。",
    miot_direct: "本地直连",
    enable_ent: "启用实体",
    enabled_ok: "已在家庭中枢中启用该实体",
    ha_more: "历史与实体详情",
    ha_hub: "家庭中枢",
    hidden_disabled: "已折叠未启用的扩展项",
    hidden_feat_disabled: "未启用的功能设置项",
    hidden_dev_disabled: "未启用的设备设置项",
    hidden_noise_disabled: "底层厂商调试项（非必要）",
    hidden_sens_disabled: "未启用的状态与诊断项",
    hidden_ctl_disabled: "未启用的控制项",
    disp_title: "显示与传感器微调",
    disp_bool: "开/关",
    disp_text: "文本描述",
    disp_both: "双实体",
    disp_dead_zone: "死区阈值",
    disp_reverse: "反转方向",
    disp_temp_sensor: "当前室温来源",
    disp_temp_self: "跟随设备自身（默认）",
    disp_temp_hint: "可绑定任意 HA 温度传感器作为空调当前室温；外部传感器不可用时自动回退。",
    tools_title: "规格与型号定制",
    spec_refresh: "刷新设备规格",
    customizes_btn: "型号定制规则",
    raw_title: "开发者：MIoT 原始属性与动作调试",
    raw_read: "读取",
    raw_write: "写入",
    raw_action: "调用动作",
    raw_siid: "服务 SIID",
    raw_piid: "属性 PIID / 动作 AIID",
    raw_val: "值或 JSON 参数（如 true、50 或 [1,\"hi\"]）",
    sens_empty: "暂无传感器或状态日志。",
    diag_title: "设备诊断数据",
    general_title: "通用设置（名称与位置）",
    dev_name: "设备名称",
    dev_room: "所在房间（位置管理）",
    dev_home: "所属家庭",
    home_auto: "自动（按房间匹配）",
    home_ambig_hint: "该房间存在于多个家庭，请选择所属家庭以移出「未归属」",
    save_general: "保存名称与房间",
    gen_saved: "已保存设备名称与房间位置",
    children_title: "下挂子设备",
    parent_gw: "所属上级网关",
    route_title: "本地/云端链路拓扑",
    path_select: "路由策略（自动选路 / 手动固定）",
    path_auto: "智能自动（本地低延迟优先）",
    path_cur: "当前主用",
    fallbacks: "降级备用",
    circuit_open: "熔断保护",
    info_title: "设备信息",
    did: "设备编号 (DID)",
    model: "设备型号",
    home: "所属家庭",
    urn: "规格标识 (URN)",
    fw: "固件版本",
    protocol: "接入协议",
    ip: "局域网地址",
    mac: "物理地址",
    bindkey: "蓝牙密钥",
    key_set: "已就绪",
    key_missing: "缺失（点击配置）",
    latency: "响应延迟",
    copy: "复制",
    copy_summary: "复制诊断摘要",
    ext_temp_badge: "外置室温",
    copied: "已复制",
    saved: "已生效",
    sent: "指令已下发",
    spec: "MIoT 规格",
    ms: "毫秒",
    lg_member_set: "设置",
    lg_member_set_tip: "打开该成员设备的完整设置",
    lg_member_missing: "未找到该成员对应的可访问设备，可能已移除或无权限",
    lg_member_unavail_tag: "设备不存在或无权限",
    lg_return_group: "返回原灯组",
    lg_return_editor: "返回灯组管理",
    lg_return_missing: "原灯组已不存在或无权限访问",
    lg_selected_other: "已选成员（当前筛选外或未在候选列表）",
    cur_state_title: "当前开关与运行状态",
    log_title: "状态变更日志",
    log_empty_24h: "近 24 小时暂无状态变更记录",
    log_empty_7d: "近 7 天暂无状态变更记录",
    log_refresh: "刷新日志",
    log_more: "展开更多",
    log_less: "收起",
    changed_at: "变更于",
  },
  en: {
    tab_control: "Control",
    tab_settings: "Feature Settings",
    tab_sensors: "Status & Logs",
    tab_link: "Device Settings",
    close: "Close",
    fav: "Favorite",
    online: "Online",
    offline: "Offline",
    room_none: "Unassigned",
    power_on: "On",
    power_off: "Off",
    brightness: "Brightness",
    color_temp: "Color Temp",
    warm: "Warm",
    neutral: "Neutral",
    cool: "Cool",
    sc_day: "Daylight",
    sc_warm: "Cozy",
    sc_read: "Reading",
    sc_night: "Night",
    rgb_color: "Color Mood",
    effect: "Effect",
    hvac_mode: "Mode",
    target_temp: "Target",
    current_temp: "Indoor",
    water_temp: "Water Temp",
    fan_mode: "Fan",
    swing_mode: "Swing",
    hswing_mode: "Horiz. Swing",
    preset_mode: "Preset",
    position: "Open Position",
    tilt: "Tilt",
    open: "Open",
    stop: "Pause",
    close_cover: "Close",
    fan_speed: "Fan Speed",
    oscillate: "Oscillate",
    direction: "Direction",
    dir_forward: "Forward",
    dir_reverse: "Reverse",
    humidity: "Target Humidity",
    op_mode: "Mode",
    dehumidifier: "Dehumidifier",
    all_on: "All On",
    all_off: "All Off",
    resn_slot: "Schedule",
    cam_stream: "Native Player",
    cam_webrtc_play: "Live WebRTC",
    cam_webrtc_stop: "Stop Stream",
    cam_webrtc_connecting: "Waking device & connecting WebRTC…",
    cam_webrtc_idle: "Zero idle overhead (connects on play)",
    cam_mute: "Mute",
    cam_unmute: "Unmute",
    lock_cam_title: "Paired Doorway Camera",
    lock_cam_bind: "Paired Camera",
    lock_cam_none: "None (auto-match room)",
    cam_refresh: "Refresh Snapshot",
    cam_snap: "Snapshot",
    cam_sleep: "Sleep",
    cam_motion: "Motion",
    cam_ir: "IR Night Light",
    cam_ptz: "PTZ",
    alarm_disarm: "Disarm",
    alarm_home: "Arm Home",
    alarm_away: "Arm Away",
    alarm_night: "Arm Night",
    alarm_code: "Code",
    alarm_disarmed: "Disarmed",
    alarm_armed: "Armed",
    alarm_triggered: "Triggered",
    read_only: "Read-only",
    door_contact: "Door",
    recent_unlock: "Last Unlock",
    mp_prev: "Previous",
    mp_next: "Next",
    mp_mute: "Mute",
    mp_power: "Power",
    start: "Clean",
    pause: "Pause",
    locate: "Locate",
    dock: "Dock",
    lock: "Lock",
    unlock: "Unlock",
    locked: "Locked securely",
    unlocked: "Unlocked",
    volume: "Volume",
    play_pause: "Play / Pause",
    press: "Trigger",
    apply: "Apply",
    speaker_title: "XiaoAI Voice & Command",
    speaker_text: "Speak text or run command (e.g. turn on living room light)",
    speaker_play: "Speak (TTS)",
    speaker_exec: "Silent Cmd",
    speaker_wake: "Wake Up",
    speaker_silent: "Silent reply",
    speaker_send: "Send",
    speaker_ok: "Sent to XiaoAI speaker",
    speaker_copy_yaml: "Copy HA Dashboard YAML",
    speaker_yaml_copied: "Copied XiaoAI TTS YAML (native zero-polling setup)",
    other_ctl: "Additional Controls",
    sched_title: "Schedules",
    no_controls: "Sensor or automation device. View Status & Logs or Settings.",
    paddles_hint: "Tap a switch paddle to toggle",
    cfg_title: "Function Settings",
    cfg_hint: "Feature modes, schedules, automation tuning, and display options.",
    cfg_empty: "No configurable function settings on this device.",
    dev_cfg_title: "Hardware & Device Settings",
    dev_cfg_hint: "Power-on state, LED indicator, child lock, switch mode, buzzer, calibration, and maintenance.",
    miot_direct: "MIoT Direct",
    enable_ent: "Enable in HA",
    enabled_ok: "Entity enabled in Home Assistant",
    ha_more: "HA History & Entity Details",
    ha_hub: "Home Assistant",
    hidden_disabled: "Disabled extended entities",
    hidden_feat_disabled: "Disabled feature settings",
    hidden_dev_disabled: "Disabled device settings",
    hidden_noise_disabled: "Low-level vendor debug items",
    hidden_sens_disabled: "Disabled status & diagnostics",
    hidden_ctl_disabled: "Disabled controls",
    disp_title: "Display & Sensor Tuning",
    disp_bool: "On/Off",
    disp_text: "Text label",
    disp_both: "Both",
    disp_dead_zone: "Dead zone",
    disp_reverse: "Reverse direction",
    disp_temp_sensor: "Room temperature sensor",
    disp_temp_self: "Device built-in (default)",
    disp_temp_hint: "Bind any HA temperature sensor for current temperature; falls back automatically if unavailable.",
    tools_title: "Spec & Model Customizes",
    spec_refresh: "Refresh MIoT Spec",
    customizes_btn: "Model Customizes",
    raw_title: "Developer: MIoT Raw Property / Action Debug",
    raw_read: "Get",
    raw_write: "Set",
    raw_action: "Call Action",
    raw_siid: "SIID",
    raw_piid: "PIID / AIID",
    raw_val: "Value or JSON params (e.g. true, 50, [1,\"hi\"])",
    sens_empty: "No sensors or status logs.",
    diag_title: "Diagnostics",
    general_title: "General (Name & Room)",
    dev_name: "Device Name",
    dev_room: "Room / Area",
    dev_home: "Home",
    home_auto: "Auto (match room)",
    home_ambig_hint: "Room exists in multiple homes; select a home to move out of Unassigned",
    save_general: "Save Name & Room",
    gen_saved: "Saved device name & room",
    children_title: "Child Devices",
    parent_gw: "Parent Gateway",
    route_title: "Routing Topology",
    path_select: "Path Policy (Auto / Pin)",
    path_auto: "Auto (lowest latency local path)",
    path_cur: "Active",
    fallbacks: "Fallbacks",
    circuit_open: "Circuit Open",
    info_title: "Device Info",
    did: "Device ID (DID)",
    model: "Model",
    home: "Home",
    urn: "MIoT URN",
    fw: "Firmware",
    protocol: "Protocol",
    ip: "LAN IP",
    mac: "MAC Address",
    bindkey: "BLE Bindkey",
    key_set: "Ready",
    key_missing: "Missing (configure)",
    latency: "Latency",
    copy: "Copy",
    copy_summary: "Copy summary",
    ext_temp_badge: "External sensor",
    copied: "Copied",
    saved: "Applied",
    sent: "Command sent",
    spec: "Spec",
    ms: "ms",
    lg_member_set: "Settings",
    lg_member_set_tip: "Open full device settings for this member",
    lg_member_missing: "Member device not found or not accessible",
    lg_member_unavail_tag: "Not found / No access",
    lg_return_group: "Back to Light Group",
    lg_return_editor: "Back to Group Manager",
    lg_return_missing: "Original light group no longer exists or is inaccessible",
    lg_selected_other: "Selected members (outside current filter or candidate list)",
    cur_state_title: "Current Switch & Operating State",
    log_title: "Activity Log",
    log_empty_24h: "No state changes in the last 24h",
    log_empty_7d: "No state changes in the last 7 days",
    log_refresh: "Refresh logs",
    log_more: "Show more",
    log_less: "Show less",
    changed_at: "Changed",
  },
};

const HVAC_ZH={off:"关闭",cool:"制冷",heat:"制热",dry:"除湿",fan_only:"送风",fan:"送风",auto:"自动",heat_cool:"冷暖"};
const FAN_ZH={auto:"自动",breeze:"微风",low:"低风","medium low":"中低",medium_low:"中低","medium-low":"中低",medium:"中风",mid:"中风",middle:"中风","medium high":"中高",medium_high:"中高","medium-high":"中高",high:"高风",basic:"标准","full speed":"强力",full_speed:"强力",quiet:"静音",silent:"静音",mute:"静音",turbo:"强力",strong:"强力",boost:"强力",full:"强力",sleep:"睡眠",natural:"自然风",gentle:"柔风",soft:"柔风",diffuse:"柔风"};
const PRESET_ZH={none:"常规",normal:"常规",standard:"标准",smart:"智能","clothes drying":"干衣",clothes_drying:"干衣",continuous:"连续",eco:"节能",away:"离家",boost:"强力",turbo:"强力",comfort:"舒适",home:"在家",sleep:"睡眠",activity:"活动",quiet:"静音",silent:"静音",auto:"自动",baby:"母婴",health:"健康","wind free":"无风感","anti direct":"防直吹",heater:"电辅热"};
const SWING_ZH={on:"开启",off:"关闭",vertical:"上下扫风",horizontal:"左右扫风",both:"立体扫风",auto:"自动扫风",all:"全向扫风",none:"定风"};
const CONN_ZH={conn_mesh:"蓝牙 Mesh 网关",conn_ble:"蓝牙直连 (BLE)",conn_zigbee:"Zigbee 网关",conn_wifi:"Wi-Fi 局域网",conn_zhonghong:"中弘中央空调网关",mesh:"蓝牙 Mesh",ble:"蓝牙 (BLE)",zigbee:"Zigbee",wifi:"Wi-Fi",lan:"局域网直连",cloud:"米家云端",zhonghong:"中弘中央空调网关",haier:"海尔本地直连",home_connect:"Home Connect 云端",homeconnect:"博西局域网",aqara:"绿米局域网",esphome:"ESPHome 本地直连",matter:"Matter",thread:"Thread",light_group:"本地联动灯组",ha_entity:"HA 现有实体"};
const ENT_ZH={switch:"开关","switch status":"电源开关",light:"照明开关","indicator light":"指示灯","physical controls locked":"童锁","child lock":"童锁","power-on state":"上电默认状态","default power-on state":"上电默认状态",firmware:"固件版本",battery:"电量","battery level":"电池电量",temperature:"温度","indoor temperature":"室内温度","target temperature":"目标温度","relative humidity":"相对湿度",humidity:"湿度",illumination:"光照度",illuminance:"光照度","motion detection":"人体移动","occupancy status":"存在状态","no motion duration":"无人持续时间",fault:"设备故障","device fault":"设备故障","air conditioner fault":"空调故障","air conditioner":"空调","working time":"运行时长","filter life level":"滤芯剩余寿命","fan level":"风速档位",mode:"运行模式","delay off":"延时关闭","flex switch":"凌动模式","wireless switch":"转无线开关","normal switch":"普通开关","inching switch":"点动开关","turn off indicator light":"关闭指示灯","night light":"夜灯开关","night light switch":"夜灯开关","color temperature":"色温",brightness:"亮度",volume:"音量",mute:"静音",smoke:"烟雾告警",gas:"燃气告警","water leak":"漏水检测",moisture:"浸水状态",door:"门磁状态",lock:"门锁状态",conductivity:"土壤电导率",formaldehyde:"甲醛浓度","idle time":"无人时长",power:"电源",remote:"遥控器",motion:"人体移动",led:"指示灯",sleep:"睡眠状态",supply:"供电","has someone duration":"有人持续时长","no one duration":"无人持续时长","customized property":"自定义属性","door open":"门状态","pause program":"暂停程序","resume program":"继续程序","start program":"启动程序","stop program":"停止程序","remaining time":"剩余时间","program progress":"程序进度","silence on demand":"按需静音",pair:"配对"};
const STATE_ZH={...COMMON_STATE_ZH,"no faults":"无故障","no fault":"无故障",detected:"检测到",clear:"未检测到",occupied:"有人",unoccupied:"无人",breeze:"微风",low:"低","medium low":"中低",medium_low:"中低",medium:"中","medium high":"中高",medium_high:"中高",high:"高",quiet:"静音",silent:"静音",strong:"强力",turbo:"强力",boost:"强力",eco:"节能",comfort:"舒适",standard:"标准",sleep:"睡眠",natural:"自然风",warm:"暖光",cool:"冷光",daylight:"日光",default:"默认",remember:"断电记忆","power off":"默认关闭","power on":"默认开启","always on":"常亮","always off":"常灭","normal switch":"普通开关","wireless switch":"无线开关","flex switch":"凌动开关","inching switch":"点动开关",leak:"漏水告警",overheat:"过热告警",enabled:"已启用",disabled:"已禁用",false:"关闭",true:"开启","not charging":"未充电","authorized always":"始终允许","authorized when in use":"使用时允许",...HVAC_ZH};
const EVENT_TYPE_ZH={click:"单击",single:"单击",single_click:"单击",press:"按压",short_press:"短按",double:"双击",double_click:"双击",double_press:"双击",hold:"长按",long_press:"长按",long_click:"长按",long_click_press:"长按",ring:"响铃",doorbell:"门铃",motion:"移动触发",detected:"检测到",cleared:"已恢复",opened:"已打开",closed:"已关闭",rotate:"旋转",shake:"摇一摇",flip:"翻转",locked:"已上锁",unlocked:"已解锁",alarm:"告警"};
const RAW_ENT_DOMAIN_ZH={light:"照明开关",switch:"电源开关",water_heater:"热水器",humidifier:"除湿/加湿",climate:"空调",camera:"摄像头",vacuum:"扫地机",media_player:"播放器",fan:"风扇",cover:"窗帘",lock:"门锁",remote:"遥控器"};
const YEELIGHT_SCENE_ZH={"bright-adjust":"亮度调节","bright-scene":"亮度情景","color-scene":"色彩情景","ct-adjust":"色温调节","ct-scene":"色温情景","delay-off":"延时关灯","delay-scene":"延时情景","smart-switch":"灵动开关",toggle:"开关切换"};
function connLabel(proto, isZh) {
  if (!proto) return "–";
  return isZh ? (CONN_ZH[String(proto).toLowerCase()] || CONN_ZH[proto] || String(proto)) : String(proto);
}
function fmtEventType(et, isZh) {
  const s = String(et ?? "").trim();
  if (!s) return "";
  if (!isZh) return s.replace(/[_-]+/g, " ");
  const k = s.toLowerCase().replace(/[-\s]+/g, "_");
  return EVENT_TYPE_ZH[k] || EVENT_TYPE_ZH[s.toLowerCase()] || fmtState(s, isZh);
}
function stripDevPrefix(raw, devName) {
  const dn = String(devName || "").trim();
  if (!dn || !raw) return raw;
  const dnLow = dn.toLowerCase();
  if (raw.toLowerCase().startsWith(dnLow)) {
    const rest = raw.slice(dn.length).replace(/^[\s\-·_:：]+/, "").trim();
    if (rest) return rest;
  }
  const m = raw.match(/^([^\s\-·_:：]{2,12})[\s\-·_:：]+(.+)$/);
  if (m && dnLow.endsWith(m[1].toLowerCase())) return m[2].trim();
  return raw;
}
function cleanEntName(e, isZh, devName) {
  let raw = String((e && (e.name || e.key)) || "").trim();
  if (!raw) return raw;
  const rawDomM = raw.match(/^(light|switch|water_heater|humidifier|climate|camera|vacuum|media_player|fan|cover|lock|remote)\.[a-z0-9_]+$/);
  if (rawDomM && isZh) return RAW_ENT_DOMAIN_ZH[rawDomM[1]] || raw;
  if (devName) raw = stripDevPrefix(raw, devName);
  if (!isZh) return raw;
  raw = raw.replace(/^[A-Z]\d+[a-z]?\.\s*/, "").replace(/^洗碗机\s+(?=[A-Za-z])/u, "")
    .replace(/^dishwasher\s+/i, "洗碗机").replace(/^washer\s+/i, "洗衣机").replace(/^dryer\s+/i, "烘干机").replace(/^oven\s+/i, "烤箱")
    .replace(/节目完成时间/g, "程序完成时间").replace(/节目进度/g, "程序进度").replace(/^相对开始$/g, "预约延时启动");
  const mBit = raw.match(/^(.{2,24}?)\s*[（(](?:bitmask|位掩码|极客版|geek\b|0\s*[:：]|default\b|默认|bit\s*\d+|byte\s*\[?\d+|字节\s*\[?\d+)[^）)]*[）)]/i);
  if (mBit) raw = mBit[1].trim();
  const stripped = raw.replace(/\s*[-:：]\s*(?:字节\s*\[?\d+|byte\s*\[?\d+|bit\s*\d+).*$/i, "")
    .replace(/\s+(?:字节\s*\[\d+\]|byte\s*\[\d+\]|bit\s*\d+\s*[-:：]|\d+\s*[:：]\S+\s+\d+\s*[:：]).*$/i, "")
    .replace(/(?:：按照bit.*|：同上.*|：0：无人.*|，累计\d+小时.*|，水泵暂停\d+分钟.*|，0表示关闭.*|-0恢复默认.*|\s+0-1分钟\s+1-3分钟.*|\s*1:电量低于.*|：?\s*0:普通状态.*)$/i, "").trim();
  if (stripped) raw = stripped;
  const svcClean = raw.replace(/^(?:BLE专用开关传感器|BLE专用自定义服务|自定义灯光内容|自定义水泵内容|自定义喂食器内容|自定义勿扰模式内容|自定义鱼缸内容|自定义服务|自定义功能|自定义设置|推送&自动化|默认状态|功能\s*\d*|自定义|标准|扩展功能|设置(?=.{3,}))[\s·_:：-]*/u, "").trim();
  if (svcClean && svcClean.length >= 2) raw = svcClean;
  raw = raw.replace(/遥控cmd\b/gi, "遥控指令").replace(/食谱id\b/gi, "食谱 ID")
    .replace(/PPC复合滤芯\s+\d+滤芯剩余寿命/g, "PPC复合滤芯剩余寿命").replace(/RO反渗透滤芯\s+\d+滤芯剩余寿命/g, "RO反渗透滤芯剩余寿命");
  const low = raw.toLowerCase();
  if (e?.platform === "binary_sensor" && low === "light") return "光照状态";
  if (ENT_ZH[low]) return ENT_ZH[low];
  if (/^yeelight-scene\s+/i.test(raw)) {
    const tail = raw.slice(15).trim();
    return YEELIGHT_SCENE_ZH[tail.toLowerCase()] || tail;
  }
  return /^ceiling fan\b/i.test(raw) ? raw.replace(/^ceiling fan\b/i, "吸顶风扇") : raw;
}
function fmtState(val, isZh, extraLabels = null, panel = null, eid = "") {
  let s = String(val ?? "");
  const n = Number(s);
  if (!isNaN(n) && s !== "" && s.includes(".") && Math.abs(n) >= 0.01 && Math.abs(n - Math.round(n * 1000) / 1000) < 2e-5) {
    s = String(Math.round(n * 1000) / 1000);
  }
  if (!isZh || !s) return fmtIsoFinishTime(s, false) || fmtOptionLabel(s, false) || s;
  const isoFinish = fmtIsoFinishTime(s, true);
  if (isoFinish) return isoFinish;
  const low = s.trim().toLowerCase();
  if (STATE_ZH[low]) return STATE_ZH[low];
  const optLbl = fmtOptionLabel(s, true, extraLabels);
  if (optLbl && optLbl !== s.trim() && /[\u4e00-\u9fff]/.test(optLbl)) return optLbl;
  const haLbl = panel && eid && !(s.trim() !== "" && !isNaN(Number(s))) ? haFormatState(panel, eid, s) : "";
  return haLbl || (optLbl && optLbl !== s.trim() ? optLbl : s);
}
const _normModeKey = (s) => s.trim().toLowerCase().replace(/[_-]+/g, " ").replace(/\s+/g, " ");
export const fmtHvacMode = (val, isZh) => {
  const s = String(val ?? "");
  return isZh && s ? (HVAC_ZH[s.trim().toLowerCase()] || fmtState(s, isZh)) : s;
};
export function fmtFanMode(val, isZh, panel = null, eid = "") {
  const s = String(val ?? "");
  if (!isZh || !s) return s;
  const low = s.trim().toLowerCase(), norm = _normModeKey(s);
  const m = FAN_ZH[low] || FAN_ZH[norm] || norm.match(/^level\s*(\d+)$/i);
  return typeof m === "string" ? m : m ? `${m[1]} 档` : fmtState(s, isZh, null, panel, eid);
}
export function fmtPresetMode(val, isZh, panel = null, eid = "") {
  const s = String(val ?? "");
  if (!isZh || !s) return s;
  const norm = _normModeKey(s);
  return PRESET_ZH[norm] || FAN_ZH[norm] || fmtState(s, isZh, null, panel, eid);
}
export function fmtSwingMode(val, isZh, panel = null, eid = "") {
  const s = String(val ?? "");
  return isZh && s ? (SWING_ZH[_normModeKey(s)] || fmtState(s, isZh, null, panel, eid)) : s;
}
export function fmtWhStatus(val, isZh) {
  const s = String(val ?? "").trim();
  if (!s) return "";
  const k = s.toLowerCase().replace(/[_-]+/g, " ");
  if (/^(heat|heating|加热)$/.test(k)) return isZh ? "加热中" : "Heating";
  if (/^(keep|keep warm|insulation|warm|保温)$/.test(k)) return isZh ? "保温中" : "Keep Warm";
  if (/^(closed|off|关闭|关机)$/.test(k)) return isZh ? "已关闭" : "Off";
  if (/^(reservation|appointment|预约)$/.test(k)) return isZh ? "预约中" : "Scheduled";
  if (k === "preheating") return isZh ? "预热中" : "Preheating";
  if (k === "sterilizing") return isZh ? "抑菌中" : "Sterilizing";
  return fmtState(s, isZh);
}
export function fmtWhMode(val, isZh) {
  const s = String(val ?? "").trim();
  if (!s) return "";
  const k = s.toLowerCase().replace(/[_-]+/g, " ");
  const zhMap = {
    off: "关闭", on: "开启", normal: "普通", eco: "节能", smart: "智能",
    heat: "速热", fast_heat: "速热", "fast heat": "速热", performance: "强力", high_demand: "强力",
    "high demand": "强力", vacation: "度假", electric: "电加热",
    heat_pump: "热泵（普通）", "heat pump": "热泵（普通）",
    dual_heat: "双源速热", "dual heat": "双源速热",
    dual_heater: "双源速热", "dual heater": "双源速热",
    gas: "燃气",
  };
  const enMap = {
    normal: "Normal",
    heat_pump: "Heat Pump", "heat pump": "Heat Pump",
    dual_heat: "Dual Heat", "dual heat": "Dual Heat",
    dual_heater: "Dual Heat", "dual heater": "Dual Heat",
  };
  if (isZh) return zhMap[k] || zhMap[s.toLowerCase()] || fmtState(s, isZh);
  if (enMap[k] || enMap[s.toLowerCase()]) return enMap[k] || enMap[s.toLowerCase()];
  if (/^[a-z0-9_ -]+$/.test(s)) return k.replace(/\b[a-z]/g, (c) => c.toUpperCase());
  return fmtState(s, isZh);
}
export function isFaultEnt(e) {
  if (!e) return false;
  const txt = `${e.key || ""} ${e.name || ""} ${e.device_class || ""}`.toLowerCase();
  return /\bfault\b|故障|error_code|fault_code/.test(txt);
}
const isHealthyFaultVal = (rawVal) => {
  const raw = String(rawVal ?? "").trim();
  const num = Number(raw);
  return raw === "0" || (!isNaN(num) && num === 0) || /^(no\s*faults?|none|normal|ok|clear|无故障|正常)$/i.test(raw);
};
export function isDiagNoiseEnt(se, val) {
  if (!se) return false;
  if (se.entity_category === "diagnostic" || se.entity_category === "config") return true;
  if (/work[_-]?time|working[_-]?time|on[_-]?count|switch[_-]?count|turn[_-]?on[_-]?count|power[_-]?on[_-]?times|boot[_-]?count|cycle[_-]?count|remote[_-]?list|mac[_-]?list|bound[_-]?remote|已工作时间|工作时长|工作时间|运行时长|开灯次数|开关次数|开机次数|遥控器列表|蓝牙遥控器/i.test(`${se.name || ""} ${se.key || ""}`)) return true;
  return typeof val === "string" && /^[0-9a-f]{2}(?::[0-9a-f]{2}){5}(?:\s*[,;]\s*[0-9a-f]{2}(?::[0-9a-f]{2}){5})*$/i.test(val.trim());
}
const COUNTDOWN_RE = /delay[_-]?(?:remain|left|off)?[_-]?time|countdown|remain(?:ing)?[_-]?time|延时剩余|剩余延时|倒计时|延时关/i;
export function isIdleCountdownEnt(se, val) {
  if (!se || !COUNTDOWN_RE.test(`${se.name || ""} ${se.key || ""}`)) return false;
  const n = Number(val);
  return val != null && val !== "" && !isNaN(n) && n <= 0;
}
export function renderFaultPill(rawVal, isZh, esc = _esc) {
  const raw = String(rawVal ?? "").trim();
  if (!raw || raw === "unknown" || raw === "unavailable") return "";
  const num = Number(raw);
  if (isHealthyFaultVal(raw)) {
    if (isZh) return `<span class="pill ok" title="无故障"><span class="dot" aria-hidden="true"></span>正常</span>`;
    const enTxt = raw === "0" || num === 0 ? "Normal" : raw;
    return `<span class="pill ok"><span class="dot" aria-hidden="true"></span>${esc(enTxt)}</span>`;
  }
  if (!isNaN(num) && num > 0) {
    return `<span class="pill warn"><span class="dot" aria-hidden="true"></span>${isZh ? `故障 (${esc(raw)})` : `Fault (${esc(raw)})`}</span>`;
  }
  return `<span class="pill warn"><span class="dot" aria-hidden="true"></span>${esc(fmtState(raw, isZh))}</span>`;
}
const LIGHT_SCENES = [
  ["day", "sc_day", 100, 5700, "brightness-6"],
  ["warm", "sc_warm", 75, 3000, "lightbulb"],
  ["read", "sc_read", 90, 4500, "text-box-outline"],
  ["night", "sc_night", 10, 2700, "lightbulb-outline"],
];
const RGB_SWATCHES = [
  [255, 200, 128],
  [255, 138, 76],
  [255, 102, 148],
  [168, 118, 255],
  [72, 168, 255],
  [56, 217, 169],
  [255, 255, 255],
];

export const STYLES = `
.dlg-scrim{position:fixed;inset:0;z-index:9998;background:light-dark(rgba(15,23,42,.38),rgba(2,6,23,.68));backdrop-filter:blur(4px);touch-action:none}
.dlg-scrim[hidden]{display:none !important}
dialog.dev-dlg{padding:0;border:1px solid color-mix(in oklab,var(--uh-div) 92%,transparent);border-radius:24px;background:#f4f6f9;background:var(--primary-background-color,var(--uh-s0,#f4f6f9));color:#1a202c;color:var(--primary-text-color,var(--uh-pt,#1a202c));width:min(94vw,544px);max-width:544px;height:fit-content;max-height:min(90vh,860px);max-height:min(90dvh,860px);box-shadow:0 8px 24px rgba(15,23,42,.14);margin:auto;overflow:hidden;overscroll-behavior:contain}
dialog.dev-dlg[open]{display:flex;flex-direction:column;opacity:1;transform:none;animation:uhDlgIn .18s cubic-bezier(.22,1,.36,1)}
dialog.dev-dlg[open]:empty{display:none !important}
dialog.dev-dlg[open]:not(:modal){position:fixed;inset:0;z-index:9999;margin:auto}
dialog.dev-dlg.ios-sheet[open]{position:fixed;top:auto;left:0;right:0;bottom:0;z-index:9999;width:100%;max-width:100%;height:85vh;height:85dvh;max-height:92vh;max-height:92dvh;margin:0;border-radius:24px 24px 0 0;border-bottom:0;box-shadow:none;display:flex !important;flex-direction:column !important;opacity:1 !important;transform:none !important;animation:none !important;visibility:visible !important;-webkit-transform:translateZ(0)}
dialog.dev-dlg.ios-sheet .dlg-grab{display:block;width:40px;height:4px;margin:10px auto 0}
@keyframes uhDlgIn{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}
dialog.dev-dlg:modal{overscroll-behavior:contain}
dialog.dev-dlg::backdrop{background:rgba(15,23,42,.38);backdrop-filter:blur(4px);overflow:hidden;overscroll-behavior:contain}
.dlg-shell{--dlg-acc:var(--uh-pri);display:flex;flex-direction:column;flex:1 1 auto;min-height:0;max-height:100%;width:100%;font-variant-numeric:tabular-nums}
.dlg-grab{display:none;width:36px;height:4px;border-radius:999px;background:color-mix(in oklab,var(--uh-sec) 30%,transparent);margin:8px auto -2px;flex:none}
.mi-topbar{display:flex;align-items:center;gap:12px;padding:15px 16px 12px;background:color-mix(in oklab,var(--uh-s1) 96%,var(--uh-s2));border-bottom:1px solid var(--uh-div);flex:none}
.dlg-shell.lit .mi-topbar{background:color-mix(in oklab,var(--dlg-acc) 6%,var(--uh-s1))}
.dlg-ic{width:44px;height:44px;border-radius:14px;display:flex;align-items:center;justify-content:center;background:color-mix(in oklab,var(--dlg-acc) 13%,transparent);color:var(--dlg-acc);border:1px solid color-mix(in oklab,var(--dlg-acc) 22%,transparent);flex:none;transition:background .2s,color .2s,border-color .2s}
.dlg-ic.act{background:var(--dlg-acc);color:#fff;border-color:transparent}
.dlg-hd-txt{flex:1;min-inline-size:0}
.dlg-hd-txt h1{font-size:17px;font-weight:650;margin:0;line-height:1.22;letter-spacing:-.015em;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dlg-sub{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:4px;font-size:11.5px;color:var(--uh-sec)}
.dlg-sub :is(.pill,.badge){align-self:center;display:inline-flex;align-items:center;min-height:22px;padding:2px 9px;border-radius:999px;font-size:11.5px;line-height:1.2}
.dlg-close,.dlg-fav{width:32px;height:32px;border-radius:50%;border:0;background:color-mix(in oklab,var(--uh-sec) 11%,transparent);color:var(--uh-sec);display:inline-flex;align-items:center;justify-content:center;cursor:pointer;flex:none;transition:background .15s,color .15s,transform .12s}
.dlg-close:hover,.dlg-fav:hover{background:color-mix(in oklab,var(--uh-sec) 20%,transparent);color:var(--primary-text-color,var(--uh-pt))}
.dlg-fav.on{background:color-mix(in oklab,var(--dlg-acc) 18%,transparent);color:var(--dlg-acc)}
.dev-tabs{display:flex;gap:2px;padding:0 12px;background:color-mix(in oklab,var(--uh-s1) 96%,var(--uh-s2));border-bottom:1px solid var(--uh-div);overflow-x:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch;flex:none;scrollbar-width:none}.dev-tabs::-webkit-scrollbar{display:none}
.dev-tabs [role="tab"]{position:relative;flex:none;display:inline-flex;align-items:center;gap:5px;background:none;border:0;color:var(--uh-sec);font:inherit;font-size:13px;font-weight:500;min-height:40px;padding:10px 11px;cursor:pointer;white-space:nowrap;transition:color .15s}
.dev-tabs [role="tab"]:hover{color:var(--primary-text-color,var(--uh-pt))}
.dev-tabs [role="tab"][aria-selected="true"]{color:var(--uh-pri);font-weight:600}
.dev-tabs [role="tab"][aria-selected="true"]::after{content:"";position:absolute;inset-inline:10px;bottom:0;border-block-end:2.5px solid currentColor;border-radius:2px}
.dev-tabs .tcnt{font-size:10.5px;padding:1px 6px;border-radius:999px;background:color-mix(in oklab,currentColor 12%,transparent)}
.dlg-body{flex:1 1 auto;min-height:0;overflow-y:auto;scrollbar-gutter:stable;-webkit-overflow-scrolling:touch;padding:15px 16px calc(22px + env(safe-area-inset-bottom,0px));display:flex;flex-direction:column;gap:12px;touch-action:pan-y;overscroll-behavior:contain}
.dlg-body>*{flex:none}
.dlg-foot{display:flex;justify-content:flex-end;align-items:center;gap:8px;padding:12px 16px calc(12px + env(safe-area-inset-bottom,0px));background:color-mix(in oklab,var(--uh-s1) 96%,var(--uh-s2));border-top:1px solid var(--uh-div);flex:none}
.prefs-rooms .ios-row{padding:8px 14px}
.lg-list{max-height:240px;overflow-y:auto;border:1px solid var(--uh-div);border-radius:12px;background:color-mix(in oklab,var(--uh-s0) 76%,var(--uh-s1))}
.lg-pick-row{display:flex;align-items:center;gap:6px;padding-inline-end:8px;border-bottom:1px solid color-mix(in oklab,var(--uh-div) 70%,transparent)}
.lg-pick-row:last-child{border-bottom:none}
.lg-pick{display:flex;align-items:center;gap:10px;padding:8px 12px;cursor:pointer;border-bottom:1px solid color-mix(in oklab,var(--uh-div) 70%,transparent);font-size:13px}
.lg-pick-row .lg-pick{flex:1;min-width:0;border-bottom:none}
.lg-pick:last-child{border-bottom:none}
.lg-pick:hover{background:color-mix(in oklab,var(--dlg-acc) 7%,transparent)}
.lg-pick input[type=checkbox]{width:17px;height:17px;accent-color:var(--dlg-acc);flex:none;cursor:pointer}
.lg-meta{flex:1;min-width:0;display:flex;flex-direction:column;gap:2px}
.lg-meta b{font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.lg-chips{display:flex;flex-wrap:wrap;gap:6px}
.lg-mem-acts{display:flex;align-items:center;gap:6px;flex:none}
.lg-set-btn{flex:none;white-space:nowrap}
.lg-sel-extra{display:grid;gap:6px}
.dlg-backbar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:8px 16px;background:color-mix(in oklab,var(--dlg-acc) 7%,var(--uh-s1));border-bottom:1px solid var(--uh-div);flex:none}
.dlg-back-btn{max-width:100%;min-width:0;display:inline-flex;align-items:center;gap:4px}
.dlg-back-btn span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.lg-back-ic{transform:scaleX(-1);flex:none}
:dir(rtl) .lg-back-ic{transform:none}
.dlg-back-eid{max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:11px}
@supports (container-type:scroll-state){
  .dlg-body{container-type:scroll-state}
  .dlg-body::before,.dlg-body::after{content:"";display:block;position:sticky;flex:none;height:10px;z-index:2;pointer-events:none;opacity:0;transition:opacity .2s}
  .dlg-body::before{top:-15px;margin:-15px -16px -10px;background:radial-gradient(farthest-side at 50% 0,rgba(15,23,42,.12),transparent)}
  .dlg-body::after{bottom:-22px;margin:-10px -16px -22px;background:radial-gradient(farthest-side at 50% 100%,rgba(15,23,42,.12),transparent)}
  @container scroll-state(scrollable:block-start){.dlg-body::before{opacity:1}}
  @container scroll-state(scrollable:block-end){.dlg-body::after{opacity:1}}
}
.mi-stage,.ios-group,.bento-tile,.dev-fold{background:color-mix(in oklab,var(--uh-s1) 96%,var(--uh-s2));border:1px solid color-mix(in oklab,var(--uh-div) 92%,transparent);overflow:hidden}
.mi-stage{position:relative;border-radius:20px;padding:18px;display:grid;gap:14px}
.mi-stage.lit{background:color-mix(in oklab,var(--orb-c,var(--dlg-acc)) 6%,var(--uh-s1));border-color:color-mix(in oklab,var(--orb-c,var(--dlg-acc)) 28%,var(--uh-div))}
.mi-stage-top{display:flex;align-items:center;gap:15px}
.mi-lamp-orb{width:68px;height:68px;border-radius:50%;display:flex;align-items:center;justify-content:center;background:color-mix(in oklab,var(--uh-sec) 10%,var(--uh-s1));color:var(--uh-sec);border:1px solid color-mix(in oklab,var(--uh-div) 92%,transparent);flex:none;transition:background .2s,color .2s,border-color .2s}
.mi-lamp-orb.on{background:color-mix(in oklab,var(--orb-c,var(--dlg-acc)) 16%,var(--uh-s1));color:color-mix(in oklab,var(--orb-c,var(--dlg-acc)) 80%,var(--primary-text-color,var(--uh-pt)));border-color:color-mix(in oklab,var(--orb-c,var(--dlg-acc)) 36%,var(--uh-div))}
.mi-stage-kpi{flex:1;min-inline-size:0}
.mi-stage-kpi .big{font-size:28px;font-weight:700;letter-spacing:-.025em;line-height:1.1}
.mi-stage-kpi .sub{font-size:12.5px;color:var(--uh-sec);margin-top:4px;display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.mi-pwr{width:46px;height:46px;border-radius:50%;border:1px solid var(--uh-div);background:var(--uh-s2);color:var(--uh-sec);font-size:18px;display:inline-flex;align-items:center;justify-content:center;cursor:pointer;flex:none;transition:background .15s,color .15s,border-color .15s}
.mi-pwr:hover:not([disabled]){border-color:color-mix(in oklab,var(--dlg-acc) 45%,var(--uh-div));color:var(--primary-text-color,var(--uh-pt))}
.mi-pwr.on{background:var(--dlg-acc);border-color:transparent;color:#fff;box-shadow:0 2px 8px color-mix(in oklab,var(--dlg-acc) 32%,transparent)}
.mi-scenes{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
.mi-scene{display:flex;flex-direction:column;align-items:center;gap:5px;padding:10px 6px;border-radius:14px;border:1px solid var(--uh-div);background:color-mix(in oklab,var(--uh-s0) 78%,var(--uh-s1));color:var(--primary-text-color,var(--uh-pt));font:inherit;font-size:12px;font-weight:500;cursor:pointer;transition:background .15s,color .15s,border-color .15s}
.mi-scene:hover{border-color:color-mix(in oklab,var(--dlg-acc) 45%,var(--uh-div));background:color-mix(in oklab,var(--dlg-acc) 9%,var(--uh-s1))}
.mi-scene.on{border-color:var(--dlg-acc);background:color-mix(in oklab,var(--dlg-acc) 14%,var(--uh-s1));color:var(--dlg-acc);font-weight:600}
.uh-ctl-block{display:grid;gap:7px}
.uh-ctl-hd{display:flex;align-items:center;gap:7px;font-size:13px;font-weight:500;color:var(--primary-text-color,var(--uh-pt))}
.uh-ctl-hd output{margin-inline-start:auto;flex:none;white-space:nowrap;font-weight:600;font-size:12.5px;color:var(--dlg-acc)}
.uh-slider{-webkit-appearance:none;appearance:none;box-sizing:border-box;width:100%;height:34px;min-height:0;padding:0 5px;border-radius:12px;border:1px solid color-mix(in oklab,var(--uh-div) 86%,transparent);background-origin:padding-box;background-clip:padding-box;background-repeat:no-repeat;overflow:hidden;background-image:linear-gradient(90deg,color-mix(in oklab,var(--dlg-acc) 76%,transparent) calc(16px + (100% - 32px) * var(--p,.5)),color-mix(in oklab,var(--uh-sec) 12%,transparent) calc(16px + (100% - 32px) * var(--p,.5)));cursor:pointer}
.uh-slider.kt{background-image:linear-gradient(90deg,hsl(30 95% 68%),hsl(42 85% 95%) 50%,hsl(206 92% 76%))}
.uh-slider::-webkit-slider-thumb{-webkit-appearance:none;appearance:none;width:22px;height:22px;border-radius:50%;background:#fff;border:1.5px solid color-mix(in oklab,var(--uh-div) 75%,var(--primary-text-color,var(--uh-pt)))}
.uh-slider::-moz-range-track{background:transparent;border:none}
.uh-slider::-moz-range-thumb{width:22px;height:22px;border-radius:50%;background:#fff;border:1.5px solid color-mix(in oklab,var(--uh-div) 75%,var(--primary-text-color,var(--uh-pt)))}
.uh-slider.kt::-webkit-slider-thumb,.uh-slider.kt::-moz-range-thumb{box-shadow:0 1px 3px rgba(0,0,0,.35)}
.uh-slider:focus-visible{outline:2px solid var(--dlg-acc);outline-offset:2px}
:dir(rtl) .uh-slider:not(.kt){background-image:linear-gradient(-90deg,color-mix(in oklab,var(--dlg-acc) 76%,transparent) calc(16px + (100% - 32px) * var(--p,.5)),color-mix(in oklab,var(--uh-sec) 12%,transparent) calc(16px + (100% - 32px) * var(--p,.5)))}
:dir(rtl) .mi-rtl-flip{transform:scaleX(-1)}
.ios-row select,.uh-ctl-block select{min-inline-size:0;max-inline-size:min(196px,48%);min-height:34px;padding:5px 10px;font-size:13px;overflow:hidden;text-overflow:ellipsis}
.dev-srow select{flex:1 1 0%;min-inline-size:0;max-inline-size:100%}
.swatch.on{outline:2px solid var(--dlg-acc);outline-offset:2px}
.mi-cam-wrap{position:relative;border-radius:14px;overflow:hidden;border:1px solid var(--uh-div);background:#0b1220;aspect-ratio:16/9;display:flex;align-items:center;justify-content:center}
.mi-cam-img,.mi-cam-video{width:100%;height:100%;flex:none;object-fit:cover;display:block;cursor:pointer;background:#0b1220}
.mi-cam-overlay{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;padding:12px;text-align:center;color:#e2e8f0;background:linear-gradient(180deg,rgba(15,23,42,.35),rgba(15,23,42,.72))}
.mi-cam-badge{position:absolute;top:10px;inset-inline-start:10px;z-index:2;padding:3px 9px;border-radius:999px;font-size:11px;font-weight:600;background:rgba(15,23,42,.74);color:#f8fafc;backdrop-filter:blur(4px);pointer-events:none}
.mi-cam-badge[hidden]{display:none !important}
.mi-ptz{display:grid;grid-template-columns:repeat(3,36px);gap:4px;justify-content:center}
.mi-resn-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:8px}
.mi-resn{border:1px solid var(--uh-div);border-radius:12px;padding:10px 12px;background:color-mix(in oklab,var(--uh-s0) 72%,var(--uh-s1));display:grid;gap:8px}
.mi-chip-row{display:flex;flex-wrap:wrap;gap:6px}
.swatches{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.swatch{width:28px;height:28px;border-radius:50%;border:2px solid color-mix(in oklab,var(--uh-div) 82%,transparent);cursor:pointer;padding:0;transition:transform .14s}
.swatch:hover{transform:scale(1.1)}
.dev-color{width:34px;height:28px;min-height:0;padding:2px;border-radius:8px;cursor:pointer}
.mi-curtain-box{position:relative;height:84px;border-radius:14px;background:color-mix(in oklab,var(--uh-sec) 10%,transparent);border:1px solid var(--uh-div);overflow:hidden;display:flex;justify-content:space-between;align-items:stretch}
.mi-curt-l,.mi-curt-r{height:100%;background:repeating-linear-gradient(90deg,color-mix(in oklab,var(--dlg-acc) 26%,var(--uh-s1)) 0 10px,color-mix(in oklab,var(--dlg-acc) 40%,var(--uh-s1)) 10px 18px);transition:width .25s ease}
.mi-curt-val{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:20px;font-weight:700;pointer-events:none}
.mi-paddles{display:grid;grid-template-columns:repeat(auto-fit,minmax(108px,1fr));gap:10px}
.mi-paddle{display:flex;flex-direction:column;align-items:center;justify-content:space-between;min-height:112px;padding:12px 10px;border-radius:16px;border:1px solid var(--uh-div);background:color-mix(in oklab,var(--uh-s0) 75%,var(--uh-s1));cursor:pointer;transition:background .15s,border-color .15s}
.mi-paddle.on{border-color:color-mix(in oklab,var(--dlg-acc) 55%,var(--uh-div));background:color-mix(in oklab,var(--dlg-acc) 11%,var(--uh-s1))}
.mi-paddle-led{width:28px;height:4px;border-radius:999px;background:color-mix(in oklab,var(--uh-sec) 26%,transparent)}
.mi-paddle.on .mi-paddle-led{background:var(--dlg-acc)}
.mi-metric-strip{display:flex;flex-wrap:wrap;gap:8px}
.mi-metric-strip.cols2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
.mi-metric{display:inline-flex;align-items:center;gap:6px;padding:6px 10px;border-radius:11px;background:color-mix(in oklab,var(--uh-s0) 76%,var(--uh-s1));border:1px solid var(--uh-div);font-size:12px;min-width:0}
.mi-metric span:nth-child(2){flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mi-metric.pri{background:color-mix(in oklab,var(--dlg-acc) 9%,var(--uh-s1));border-color:color-mix(in oklab,var(--dlg-acc) 32%,var(--uh-div))}
.mi-seg-grid{display:flex;flex-wrap:wrap;gap:6px}
.mi-seg-btn{border-radius:999px;padding:5px 12px;min-height:30px;font-size:12.5px;font-weight:500;border-color:color-mix(in oklab,var(--uh-div) 92%,var(--uh-bdr));background:color-mix(in oklab,var(--uh-s0) 72%,var(--uh-s2));color:var(--primary-text-color,var(--uh-pt))}
.mi-seg-btn:hover:not([disabled]){border-color:color-mix(in oklab,var(--dlg-acc) 50%,var(--uh-div));background:color-mix(in oklab,var(--dlg-acc) 12%,var(--uh-s1));color:var(--dlg-acc)}
.mi-seg-btn.on,.mi-seg-btn.pri{background:var(--dlg-acc);color:#fff;border-color:transparent;font-weight:600}
.mi-seg-btn.on:hover:not([disabled]),.mi-seg-btn.pri:hover:not([disabled]){background:var(--dlg-acc);color:#fff;filter:brightness(1.06)}
.ios-group{border-radius:18px}
.ios-hd{padding:12px 16px 6px;font-size:12px;font-weight:600;color:var(--uh-sec);letter-spacing:.02em;display:flex;align-items:center;gap:6px}
.ios-row{display:grid;gap:8px;padding:11px 16px;border-top:1px solid color-mix(in oklab,var(--uh-div) 84%,transparent);transition:background .14s ease}
.ios-row[data-a]:hover{background:color-mix(in oklab,var(--dlg-acc) 6%,transparent)}
.ios-group>.ios-row:first-of-type{border-top:0}
.ios-row-top{display:flex;align-items:center;gap:11px;min-inline-size:0}
.ios-ic{width:32px;height:32px;border-radius:9px;display:flex;align-items:center;justify-content:center;background:color-mix(in oklab,var(--dlg-acc) 12%,transparent);color:var(--dlg-acc);flex:none}
.ios-info{flex:1;min-inline-size:0;display:grid;gap:2px}
.ios-info b{font-size:13.5px;font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ios-info small{font-size:11.5px;color:var(--uh-sec);display:flex;align-items:center;gap:5px;flex-wrap:wrap}
.bento-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.bento-grid>:last-child:nth-child(odd),.aq-grid>:last-child:nth-child(odd){grid-column:1 / -1}
.bento-tile{border-radius:16px;padding:12px 14px;display:grid;gap:8px;min-width:0}
.bento-top{display:flex;align-items:center;justify-content:space-between;gap:6px;min-width:0}
.bento-lbl{font-size:12px;color:var(--uh-sec);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1;min-width:0}
.bento-val{font-size:20px;font-weight:700;line-height:1.2;display:flex;align-items:center;gap:6px;flex-wrap:wrap;min-width:0;overflow-wrap:anywhere}
.route-flow{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:12px 14px;border-radius:14px;background:color-mix(in oklab,var(--uh-s0) 76%,var(--uh-s1));border:1px solid var(--uh-div);font-size:12px}
.route-flow>span:first-child,.route-flow>span:last-child{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:34%}
.route-flow .pill{max-width:56%;overflow:hidden;text-overflow:ellipsis}
.route-flow .line{flex:1;height:2px;background:color-mix(in oklab,var(--uh-ok) 55%,var(--uh-div));position:relative}
.aq-stage{background:color-mix(in oklab,var(--aq-c,var(--uh-ok)) 7%,var(--uh-s1));border:1px solid color-mix(in oklab,var(--aq-c,var(--uh-ok)) 28%,var(--uh-div));border-radius:20px;padding:16px;display:grid;gap:14px}
.aq-hero{display:flex;align-items:center;gap:14px}
.aq-orb{width:64px;height:64px;border-radius:50%;display:flex;flex-direction:column;align-items:center;justify-content:center;background:color-mix(in oklab,var(--aq-c,var(--uh-ok)) 16%,var(--uh-s1));color:color-mix(in oklab,var(--aq-c,var(--uh-ok)) 82%,var(--primary-text-color,var(--uh-pt)));border:2px solid color-mix(in oklab,var(--aq-c,var(--uh-ok)) 45%,transparent);flex:none;font-weight:750;font-size:20px;line-height:1}
.aq-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.aq-card{background:color-mix(in oklab,var(--uh-s1) 96%,var(--uh-s2));border:1px solid color-mix(in oklab,var(--uh-div) 90%,transparent);border-radius:16px;padding:12px 13px;display:grid;gap:8px;min-width:0}
.aq-card.t2,.aq-card.t3{border-color:color-mix(in oklab,var(--aq-mc,#f59e0b) 42%,var(--uh-div));background:color-mix(in oklab,var(--aq-mc,#f59e0b) 5%,var(--uh-s1))}
.aq-hd{display:flex;align-items:center;gap:6px;font-size:12px;color:var(--uh-sec);min-width:0}
.aq-hd b{color:var(--primary-text-color,var(--uh-pt));font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1}
.aq-val{display:flex;align-items:baseline;gap:4px;font-size:24px;font-weight:750;line-height:1.1;letter-spacing:-.02em}
.aq-val small{font-size:12px;font-weight:500;color:var(--uh-sec)}
.aq-bar{position:relative;height:7px;border-radius:999px;background:linear-gradient(90deg,#10b981 0 28%,#0ea5e9 34% 55%,#f59e0b 62% 80%,#ef4444 86% 100%);margin:2px 0}
.aq-bar.env{background:linear-gradient(90deg,#38bdf8 0 22%,#10b981 30% 70%,#f59e0b 78% 100%)}
.aq-dot{position:absolute;top:50%;left:clamp(4%,var(--pos,0%),96%);width:13px;height:13px;border-radius:50%;background:var(--aq-mc,#10b981);border:2.5px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.35);transform:translate(-50%,-50%)}
.aq-foot{display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:11px;color:var(--uh-sec)}
.ht-stage{background:color-mix(in oklab,var(--ht-c,#10b981) 7%,var(--uh-s1));border:1px solid color-mix(in oklab,var(--ht-c,#10b981) 26%,var(--uh-div));border-radius:20px;padding:16px 18px;display:grid;gap:14px}
.ht-top{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.ht-comfort{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;font-size:12px;font-weight:600;background:color-mix(in oklab,var(--ht-c,#10b981) 15%,transparent);color:color-mix(in oklab,var(--ht-c,#10b981) 86%,var(--primary-text-color,var(--uh-pt)))}
.ht-meta-r{display:inline-flex;align-items:center;gap:8px;font-size:11.5px;color:var(--uh-sec)}
.ht-hero-pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0;background:color-mix(in oklab,var(--uh-s0) 64%,var(--uh-s1));border:1px solid color-mix(in oklab,var(--uh-div) 86%,transparent);border-radius:16px;overflow:hidden}
.ht-hero-pair.single{grid-template-columns:minmax(0,1fr)}
.ht-hero-col{padding:14px 16px;display:grid;gap:6px;cursor:pointer;text-align:start;background:none;border:0;color:inherit;font:inherit;transition:background .15s;min-inline-size:0}
.ht-hero-col+.ht-hero-col{border-inline-start:1px solid var(--uh-div)}
.ht-hero-col:hover{background:color-mix(in oklab,var(--uh-sec) 7%,transparent)}
.ht-hero-col[aria-pressed="true"]{background:color-mix(in oklab,var(--ht-col-c,var(--dlg-acc)) 9%,transparent)}
.ht-kpi-hd{display:flex;align-items:center;gap:6px;font-size:12px;color:var(--uh-sec);min-inline-size:0}
.ht-kpi-hd .sp{flex:1}
.ht-kpi-val{display:flex;align-items:baseline;gap:4px;font-size:36px;font-weight:750;line-height:1.05;letter-spacing:-.03em}
.ht-kpi-val small{font-size:14px;font-weight:600;color:var(--uh-sec)}
.ht-kpi-foot{display:flex;align-items:center;gap:6px;flex-wrap:wrap;min-height:22px}
.ht-trend{display:inline-flex;align-items:center;gap:3px;padding:2px 8px;border-radius:999px;font-size:11.5px;font-weight:600;background:color-mix(in oklab,var(--uh-sec) 12%,transparent);color:var(--uh-sec)}
.ht-trend.up{background:color-mix(in oklab,#f97316 14%,transparent);color:#ea580c}
.ht-trend.down{background:color-mix(in oklab,#0ea5e9 14%,transparent);color:#0284c7}
.ht-chart-card{background:color-mix(in oklab,var(--uh-s1) 96%,var(--uh-s2));border:1px solid color-mix(in oklab,var(--uh-div) 92%,transparent);border-radius:18px;padding:14px 16px;display:grid;gap:12px}
.ht-chart-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.ht-seg{display:inline-flex;align-items:center;padding:2px;border-radius:10px;background:color-mix(in oklab,var(--uh-sec) 10%,transparent);gap:2px}
.ht-seg button{border:0;background:none;color:var(--uh-sec);font:inherit;font-size:12px;font-weight:500;padding:4px 10px;min-height:28px;border-radius:8px;cursor:pointer;transition:background .15s,color .15s}
.ht-seg button[aria-pressed="true"]{background:var(--uh-s1);color:var(--primary-text-color,var(--uh-pt));font-weight:600;box-shadow:0 1px 2px rgba(0,0,0,.08)}
.ht-stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.ht-stat{padding:8px 10px;border-radius:12px;background:color-mix(in oklab,var(--uh-s0) 72%,var(--uh-s1));border:1px solid color-mix(in oklab,var(--uh-div) 80%,transparent);display:grid;gap:2px;min-inline-size:0}
.ht-stat small{font-size:11px;color:var(--uh-sec)}
.ht-stat b{font-size:13.5px;font-weight:650;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ht-svg-wrap{position:relative;touch-action:pan-y;user-select:none}
.ht-svg{display:block;width:100%;height:auto;overflow:visible}
.ht-tooltip{position:absolute;top:6px;inset-inline-start:10px;z-index:3;pointer-events:none;padding:4px 9px;border-radius:9px;font-size:11.5px;font-weight:500;background:color-mix(in oklab,var(--uh-s1) 94%,var(--uh-s0));border:1px solid var(--uh-div);box-shadow:0 3px 10px rgba(15,23,42,.12);white-space:nowrap}
.ht-tooltip[hidden],.ht-svg [hidden]{display:none !important}
.ht-note{margin:2px 0 0;font-size:11.5px;text-align:center;color:var(--uh-sec)}
.ht-stat-pair{display:grid;gap:3px;margin-top:2px}
.ht-sv{display:flex;align-items:baseline;gap:4px;min-inline-size:0;flex-wrap:wrap}
.ht-sv b{font-size:12.5px}
.ht-sv em{font-style:normal;font-size:10.5px;color:var(--uh-sec);margin-inline-start:auto}
.ht-dot{width:6px;height:6px;border-radius:50%;flex:none;align-self:center}
.ht-ax-t{fill:light-dark(#c2410c,#fb923c)}
.ht-ax-h{fill:light-dark(#0369a1,#38bdf8)}
.ht-shimmer{height:152px;border-radius:12px;background:linear-gradient(90deg,color-mix(in oklab,var(--uh-sec) 8%,transparent) 25%,color-mix(in oklab,var(--uh-sec) 15%,transparent) 50%,color-mix(in oklab,var(--uh-sec) 8%,transparent) 75%);background-size:200% 100%;animation:htShimmer 1.3s infinite linear}
@keyframes htShimmer{0%{background-position:200% 0}100%{background-position:-200% 0}}
.ht-empty{min-height:110px;display:flex;align-items:center;justify-content:center;font-size:12.5px;color:var(--uh-sec);border-radius:12px;border:1px dashed var(--uh-div)}
.dev-fold{border-radius:16px}
.dev-fold summary{list-style:none;cursor:pointer;padding:12px 16px;font-size:13px;font-weight:500;display:flex;align-items:center;gap:8px}
.dev-fold summary::-webkit-details-marker{display:none}
.dev-fold-body{padding:12px 16px 16px;border-top:1px solid var(--uh-div);display:grid;gap:10px}
.raw-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.dev-presets{display:flex;flex-wrap:wrap;gap:6px}
.dev-srow{display:flex;align-items:center;gap:10px;font-size:13px}
.dev-srow .uh-slider{flex:1;min-width:0}
.dev-srow output{flex:none;white-space:nowrap;min-width:56px;text-align:end;font-weight:600;font-size:12.5px}
.dev-val{font-size:14px;font-weight:600;white-space:nowrap}
.bento-top .ios-ic{width:28px;height:28px;border-radius:8px}
.dev-fold-body.p0{padding:0}
.ios-row.ptr{cursor:pointer}
.ios-row.hint{padding-top:4px;padding-bottom:8px}
.mi-ev-txt{font-size:15px;font-weight:600;line-height:1.3}
.dev-presets.ctr{justify-content:center}
.mi-copy-btn{min-height:24px;padding:2px 8px;font-size:11.5px;text-transform:none;letter-spacing:0}
.f1{flex:1}
.ios-ic.on{background:color-mix(in oklab,var(--dlg-acc) 20%,transparent);color:var(--dlg-acc)}
.bento-sub{font-size:11px;color:var(--uh-sec);margin-top:-2px}
.dev-log-hd{flex-wrap:wrap;gap:6px}
.dev-log-acts{margin-inline-start:auto;display:inline-flex;align-items:center;gap:6px}
.dev-log-list{list-style:none;margin:0;padding:0}
.dev-log-item{display:flex;align-items:flex-start;gap:10px;padding:10px 16px;border-top:1px solid color-mix(in oklab,var(--uh-div) 84%,transparent)}
.dev-log-item:first-child{border-top:0}
.dev-log-dot{width:8px;height:8px;border-radius:50%;margin-top:6px;flex:none;background:color-mix(in oklab,var(--uh-sec) 45%,transparent)}
.dev-log-dot.ok{background:var(--uh-ok,#10b981)}
.dev-log-dot.warn{background:var(--uh-warn,#f59e0b)}
.dev-log-dot.err{background:var(--uh-err,#ef4444)}
.dev-log-main{flex:1;min-inline-size:0;display:grid;gap:2px}
.dev-log-top{display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:13px}
.dev-log-top b{font-weight:550;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dev-log-src{font-size:11.5px;color:var(--uh-sec);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dev-log-time{flex:none;font-size:11.5px;color:var(--uh-sec);white-space:nowrap;margin-top:2px}
.dev-log-foot{padding:8px 16px 12px;border-top:1px solid color-mix(in oklab,var(--uh-div) 84%,transparent);display:flex;justify-content:center}
.dev-log-empty{padding:16px;text-align:center;font-size:12.5px;color:var(--uh-sec)}
.dev-log-shimmer{padding:12px 16px;display:grid;gap:8px}
.dev-log-shimmer i{display:block;height:14px;border-radius:6px;background:linear-gradient(90deg,color-mix(in oklab,var(--uh-sec) 8%,transparent) 25%,color-mix(in oklab,var(--uh-sec) 15%,transparent) 50%,color-mix(in oklab,var(--uh-sec) 8%,transparent) 75%);background-size:200% 100%;animation:htShimmer 1.3s infinite linear}
.dev-clip-list{display:grid;gap:8px;padding:10px 14px}
.dev-clip-row{display:flex;align-items:center;gap:10px;padding:8px 10px;border-radius:10px;border:1px solid var(--uh-div);background:color-mix(in oklab,var(--uh-s2) 32%,var(--uh-s1))}
.dev-clip-thumb{width:96px;height:54px;object-fit:cover;border-radius:8px;background:var(--uh-s1);flex:none}
.dev-clip-player{padding:10px 14px;border-bottom:1px solid var(--uh-div)}
.dev-clip-player video{width:100%;max-height:300px;border-radius:10px;background:#000;display:block}
@media (max-width:600px){
  dialog.dev-dlg{width:100%;max-width:100%;height:85vh;height:85dvh;max-height:92vh;max-height:92dvh;margin:auto 0 0;border-radius:24px 24px 0 0}
  dialog.dev-dlg[open]{animation:none}
  dialog.dev-dlg::backdrop{backdrop-filter:none;-webkit-backdrop-filter:none}
  dialog.dev-dlg[open]:not(:modal){inset:auto 0 0 0;margin:0}
  .dlg-grab{display:block}
  .mi-scenes{grid-template-columns:repeat(2,minmax(0,1fr))}
  .bento-grid,.raw-grid,.aq-grid{grid-template-columns:1fr}
  .dev-clip-row{flex-wrap:wrap}
  .route-flow{flex-wrap:wrap;gap:6px}
  .route-flow .line{min-width:12px}
  .ios-row-top .spark{display:none}
  .lg-mem-top{flex-wrap:wrap}
  .lg-mem-acts{flex:1 0 100%;justify-content:flex-end;flex-wrap:wrap;padding-inline-start:42px}
  .lg-pick-row{flex-wrap:wrap;padding-bottom:6px}
  .lg-pick-row .lg-pick{flex:1 1 180px}
  .lg-pick-row .lg-set-btn{margin-inline-start:auto}
}
@media (pointer:coarse){.mi-seg-btn{min-height:38px;padding:7px 14px}}
@media (prefers-reduced-motion:reduce){dialog.dev-dlg[open],.mi-lamp-orb,.mi-curt-l,.mi-curt-r,.dev-log-shimmer i,.ht-shimmer{transition:none !important;animation:none !important}}
@media (forced-colors:active){
  dialog.dev-dlg,.mi-stage,.ios-group,.bento-tile,.dev-fold{border:1.5px solid CanvasText}
  .dev-log-dot{border:1px solid CanvasText}
  .dev-tabs [role="tab"][aria-selected="true"]{color:Highlight}
  .dev-tabs [role="tab"][aria-selected="true"]::after{border-block-end:3px solid Highlight}
}
`;
const ACTIVE_ST = new Set(["on", "open", "opening", "cleaning", "heat", "cool", "auto", "dry", "fan_only", "unlocked", "playing"]);

const loc = (lang) => pickLocale(L, lang);

export function ensureDeviceStyle(root) {
  ensureStyle(root, "data-uh-dev", STYLES);
}

export function onPreviewInput(el) {
  if (!el) return;
  const mn = Number(el.min || 0), mx = Number(el.max || 100);
  const ratio = Math.max(0, Math.min(1, (Number(el.value) - mn) / ((mx - mn) || 1)));
  const pct = ratio * 100;
  if (el.style && el.style.setProperty) {
    el.style.setProperty("--p", ratio.toFixed(4));
    el.style.setProperty("--pct", `${pct.toFixed(1)}%`);
  }
  const txt = fmtStep(el.value, el.step) + (el.dataset.unit || "");
  const box = el.closest ? (el.closest(".uh-ctl-block") || el.closest(".dev-srow")) : el.parentElement;
  const out = box && box.querySelector("output");
  if (out) out.textContent = txt;
  const row = el.closest && el.closest(".ios-row");
  const rowVal = row && row.querySelector("[data-preview-val]");
  if (rowVal) rowVal.textContent = txt;
}

export function initDialog(dlg, panel) {
  if (!dlg || dlg._uhInit) return;
  dlg._uhInit = true;
  dlg.addEventListener("close", () => {
    if (dlg.open || dlg.hasAttribute?.("open") || dlg._opening) return;
    stopAllHaWebRtc("dlg:", panel);
    if (panel._s.devDid || panel._s.devCfg) { panel._s.devDid = ""; panel._s.devTab = ""; panel._s.devCfg = 0; }
    if (panel._s?.lazyDraft?.device?.lg_return) delete panel._s.lazyDraft.device.lg_return;
    if (panel._scrim) panel._scrim.hidden = true;
    dlg.classList?.remove("ios-sheet");
    dlg._lastHtml = "";
    dlg.returnValue = "";
    dlg.replaceChildren();
  });
  if (typeof HTMLDialogElement === "undefined" || !("closedBy" in HTMLDialogElement.prototype)) {
    const _outsideDlg = (ev) => {
      const r = dlg.getBoundingClientRect();
      if (!r.width || !r.height) return false;
      return ev.clientX < r.left || ev.clientX > r.right || ev.clientY < r.top || ev.clientY > r.bottom;
    };
    let _pressedOutside = false;
    dlg.addEventListener("pointerdown", (ev) => {
      _pressedOutside = ev.target === dlg && _outsideDlg(ev);
    });
    dlg.addEventListener("pointerup", (ev) => {
      const wasOut = _pressedOutside;
      _pressedOutside = false;
      if (wasOut && ev.target === dlg && _outsideDlg(ev)) {
        if (panel._closeDlg) panel._closeDlg(true);
        else dlg.close();
      }
    });
  }
  dlg.addEventListener("keydown", (ev) => {
    const tab = ev.target && ev.target.closest && ev.target.closest('[role="tab"]');
    if (!tab || (ev.key !== "ArrowRight" && ev.key !== "ArrowLeft")) return;
    ev.preventDefault();
    const order = [...dlg.querySelectorAll('.dev-tabs [role="tab"]')].map((el) => el.dataset.tab).filter(Boolean);
    const idx = order.indexOf(tab.dataset.tab);
    if (idx < 0) return;
    const next = order[(idx + (ev.key === "ArrowRight" ? 1 : order.length - 1)) % order.length];
    panel._s.devTab = next;
    const b = dlg.querySelector(".dlg-body");
    if (b) b.scrollTop = 0;
    if (panel._renderDlg) panel._renderDlg(); else panel._render(1);
    requestAnimationFrame(() => { const n = dlg.querySelector(`#uh-tab-${next}`); if (n) n.focus(); });
  });
  const _getHtScrub = (wrap) => {
    const raw = wrap?.dataset?.pts || "";
    let st = wrap?._htScrub;
    if (st && st.raw === raw) return st;
    let pts;
    try { pts = JSON.parse(raw || "[]"); } catch { return null; }
    if (!Array.isArray(pts) || !pts.length) return null;
    st = {
      raw,
      pts,
      svg: wrap.querySelector("svg.ht-svg"),
      line: wrap.querySelector("[data-ht-cross]"),
      dot1: wrap.querySelector("[data-ht-dot1]"),
      dot2: wrap.querySelector("[data-ht-dot2]"),
      tip: wrap.querySelector(".ht-tooltip"),
      rect: null,
      raf: 0,
      lastX: 0,
    };
    wrap._htScrub = st;
    return st;
  };
  const _refreshHtRect = (wrap) => {
    const st = _getHtScrub(wrap);
    if (!st) return null;
    const tgt = st.svg || wrap;
    st.rect = tgt.getBoundingClientRect ? tgt.getBoundingClientRect() : null;
    return st;
  };
  const _updateHtScrub = (wrap, clientX) => {
    const st = _getHtScrub(wrap);
    if (!st) return;
    const rect = st.rect || (st.svg || wrap).getBoundingClientRect?.();
    if (!rect || rect.width <= 0) return;
    st.rect = rect;
    const pts = st.pts;
    const vbX = Math.max(0, Math.min(480, ((clientX - rect.left) / rect.width) * 480));
    let lo = 0, hi = pts.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (pts[mid].x < vbX) lo = mid + 1;
      else hi = mid;
    }
    let best = pts[lo];
    if (lo > 0 && Math.abs(pts[lo - 1].x - vbX) <= Math.abs(best.x - vbX)) best = pts[lo - 1];
    const { line, dot1, dot2, tip } = st;
    if (line) { line.setAttribute("x1", best.x.toFixed(1)); line.setAttribute("x2", best.x.toFixed(1)); line.removeAttribute("hidden"); }
    if (dot1) {
      if (best.y1 != null) { dot1.setAttribute("cx", best.x.toFixed(1)); dot1.setAttribute("cy", best.y1.toFixed(1)); dot1.removeAttribute("hidden"); }
      else dot1.setAttribute("hidden", "");
    }
    if (dot2) {
      if (best.y2 != null) { dot2.setAttribute("cx", best.x.toFixed(1)); dot2.setAttribute("cy", best.y2.toFixed(1)); dot2.removeAttribute("hidden"); }
      else dot2.setAttribute("hidden", "");
    }
    if (tip) {
      tip.textContent = best.label || "";
      tip.hidden = false;
      const pct = Math.max(8, Math.min(88, (best.x / 480) * 100));
      tip.style.left = `${pct.toFixed(1)}%`;
      tip.style.transform = pct > 65 ? "translateX(-92%)" : "translateX(-12%)";
    }
  };
  dlg.addEventListener("pointerenter", (ev) => {
    const wrap = ev.target && ev.target.closest && ev.target.closest(".ht-svg-wrap");
    if (wrap) _refreshHtRect(wrap);
  }, true);
  dlg.addEventListener("pointermove", (ev) => {
    const wrap = ev.target && ev.target.closest && ev.target.closest(".ht-svg-wrap");
    if (!wrap) return;
    const st = _getHtScrub(wrap);
    if (!st) return;
    st.lastX = ev.clientX;
    if (st.raf) return;
    st.raf = requestAnimationFrame(() => {
      st.raf = 0;
      _updateHtScrub(wrap, st.lastX);
    });
  });
  dlg.addEventListener("pointerdown", (ev) => {
    const wrap = ev.target && ev.target.closest && ev.target.closest(".ht-svg-wrap");
    if (wrap) {
      _refreshHtRect(wrap);
      _updateHtScrub(wrap, ev.clientX);
    }
  });
  dlg.addEventListener("pointerleave", (ev) => {
    const wrap = ev.target && ev.target.closest && ev.target.closest(".ht-svg-wrap");
    if (!wrap) return;
    const st = _getHtScrub(wrap);
    if (!st) return;
    if (st.raf) { cancelAnimationFrame(st.raf); st.raf = 0; }
    st.rect = null;
    if (st.line) st.line.setAttribute("hidden", "");
    if (st.dot1) st.dot1.setAttribute("hidden", "");
    if (st.dot2) st.dot2.setAttribute("hidden", "");
    if (st.tip) st.tip.hidden = true;
  }, true);
}

function rgbToHex(rgb) {
  if (!Array.isArray(rgb) || rgb.length < 3) return "#ffffff";
  return "#" + rgb.slice(0, 3).map((n) => Math.round(Math.max(0, Math.min(255, Number(n) || 0))).toString(16).padStart(2, "0")).join("");
}

function hexToRgb(hex) {
  const m = /^#?([0-9a-f]{6})$/i.exec(String(hex || "").trim());
  if (!m) return [255, 255, 255];
  const v = parseInt(m[1], 16);
  return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
}

function parseJsonOrPrim(raw) {
  const s = String(raw ?? "").trim();
  if (s === "true") return true;
  if (s === "false") return false;
  if (s === "null") return null;
  if (s !== "" && !isNaN(Number(s))) return Number(s);
  if ((s.startsWith("[") && s.endsWith("]")) || (s.startsWith("{") && s.endsWith("}")) || (s.startsWith('"') && s.endsWith('"'))) {
    try { return JSON.parse(s); } catch (e) { /* Preserve raw text when JSON parsing fails. */ }
  }
  return s;
}

function entState(panel, e) {
  if (panel && typeof panel._entState === "function") return panel._entState(e);
  return { state: e.cur_val != null ? String(e.cur_val) : "unknown", attributes: {} };
}

function miotTag(e) {
  if (e.siid == null) return "";
  if (e.aiid != null) return `S${e.siid}.A${e.aiid}`;
  if (e.piid != null) return `S${e.siid}.P${e.piid}`;
  return "";
}

const _ENT_ICONS = [
  [/\bfault\b|故障|\balarm\b|报警|error[_ ]code|fault[_ ]code/, "shield-alert-outline"],
  [/water.?heater|热水|速热|双源/, "water-boiler"],
  [/\bpump\b|热泵/, "water-pump"],
  [/\bfan\b|\bwind\b|风速|风档|风量/, "fan"],
  [/\btemp\b|temperature|温度|室温|水温/, "thermometer"],
  [/humid|湿度|moisture|浸水/, "water-percent"],
  [/\bconnect|\bonline\b|连接状态|在线/, "lan-connect"],
  [/\bpower\b|\bwatt\b|voltage|current|energy|kwh|功率|电压|电流|电量|用电|能耗|上电/, "flash"],
  [/\bled\b|indicator|指示灯|night|夜灯/, "lightbulb-outline"],
  [/\block\b|童锁/, "lock"],
  [/\bdelay\b|\btime\b|延时|定时|预约|\bresn\b|schedule/, "timer-outline"],
  [/\bradar\b|presence|存在|灵敏度/, "radar"],
  [/wireless|\bflex\b|凌动|无线|按键|\bbutton\b/, "gesture-tap-button"],
  [/\bsound\b|buzzer|\bvoice\b|提示音|蜂鸣|音量/, "speaker"],
  [/battery|电池/, "battery-60"],
  [/illum|照度|\blux\b|brightness/, "brightness-6"],
  [/\bsmoke\b|烟雾|烟感/, "smoke-detector"],
  [/\bdoor\b|门磁|门锁/, "door-open"],
  [/window|门窗|开窗/, "window-open-variant"],
  [/motion|人体/, "motion-sensor"],
];
function entIcon(e) {
  const cleanKey = String(e.key || "").replace(/chu[_-]?fang/gi, "");
  const txt = `${e.device_class || ""} ${e.name || ""} ${cleanKey}`.toLowerCase().replace(/[_-]+/g, " ");
  for (const [rx, ic] of _ENT_ICONS) if (rx.test(txt)) return ic;
  return "tune";
}

const db = (fn, lbl, { cls = "btn sm", dis = "", attrs = "" } = {}) =>
  `<button type="button" class="${cls}" ${dis} data-a="lazy" data-mod="device" data-fn="${fn}"${attrs ? ` ${attrs}` : ""}>${lbl}</button>`;
const entDomain = (e) => {
  const eid = String(e?.entity_id || "");
  return e?.domain || (eid.includes(".") ? eid.split(".")[0] : "") || e?.platform || "";
};
const sb = (dom, svc, eid, lbl, { cls = "btn sm", dis = "", attrs = "" } = {}, esc = _esc) =>
  `<button type="button" class="${cls}" ${dis} data-a="svc" data-domain="${esc(dom)}" data-svc="${esc(svc)}" data-eid="${esc(eid)}"${attrs ? ` ${attrs}` : ""}>${lbl}</button>`;
const togSvc = (on, dom, eid, dis = "", esc = _esc) =>
  `<button type="button" class="tog ${on ? "on" : ""}" ${dis} aria-pressed="${on}" data-a="svc" data-domain="${esc(dom)}" data-svc="${on ? "turn_off" : "turn_on"}" data-eid="${esc(eid)}"></button>`;
const pwrBtn = (on, attrs, aria = "") =>
  `<button type="button" class="mi-pwr ${on ? "on" : ""}" aria-pressed="${on}" ${attrs}${aria ? ` aria-label="${aria}"` : ""}>⏻</button>`;
const srow = (sliderOpts, outHtml, pre = "") =>
  `<div class="dev-srow">${pre}${rangeSlider(sliderOpts)}<output>${outHtml}</output></div>`;
const iosGroup = (ic, title, body, right = "") =>
  `<div class="ios-group"><div class="ios-hd">${ic}${title}${right}</div>${body}</div>`;

function haInfoBtn(e, esc, icon, s) {
  if (!e.entity_id) return "";
  return `<button type="button" class="icb" data-a="lazy" data-mod="device" data-fn="more_info" data-eid="${esc(e.entity_id)}" title="${esc(s.ha_more)}" aria-label="${esc(s.ha_more)}">${icon("information-outline", 14)}</button>`;
}

function entHint(e, st, activeInHa, isZh) {
  const txt = `${e.key || ""} ${e.entity_id || ""} ${e.name || ""}`;
  const on = activeInHa ? st.state === "on" : (e.cur_val === true || e.cur_val === 1 || st.state === "on");
  const off = activeInHa ? st.state === "off" : (e.cur_val === false || e.cur_val === 0 || st.state === "off");
  if (!on && !off) return "";
  if (/\bdual_heater_lock\b|锁定禁止双源速热|禁止双源速热/i.test(txt)) {
    if (on) return isZh ? "已锁定：自动拦截并关闭双源速热" : "Locked: blocks dual heat";
    return isZh ? "未锁定：允许开启双源速热" : "Unlocked: dual heat allowed";
  }
  if (/\bdual_heater\b|双源速热/i.test(txt)) {
    if (on) return isZh ? "热泵 + 电辅热协同" : "Heat pump + electric assist";
    return isZh ? "仅热泵节能运行" : "Heat pump only";
  }
  return "";
}

function ctlBlock({ ic = "", title, out = "", body }) {
  return `<div class="uh-ctl-block"><div class="uh-ctl-hd">${ic}<span>${title}</span>${out}</div>${body}</div>`;
}

function segButtons({ items, cur, disHa, fn, eid, attr = "val", dv = "", fmt = (x) => x, esc }) {
  return items.map((v) => {
    const sel = v === cur;
    return `<button type="button" class="btn sm mi-seg-btn ${sel ? "pri on" : ""}" ${disHa} aria-pressed="${sel}" data-a="lazy" data-mod="device" data-fn="${fn}" data-eid="${esc(eid)}" data-${attr}="${esc(v)}"${dv ? ` data-dv="${dv}"` : ""}>${esc(fmt(v))}</button>`;
  }).join("");
}

function fmtEventParts(rawVal, sa, isZh, esc) {
  const valid = hasValState(rawVal);
  const evTxt = valid ? (fmtEventTime(rawVal, isZh) || fmtState(rawVal, isZh)) : (fmtState(rawVal, isZh) || "–");
  const fullTitle = valid ? fmtLocalFullTime(rawVal) : "";
  const evBadge = valid && sa.event_type ? `<span class="pill pri" style="font-size:11px;padding:1px 7px">${esc(fmtEventType(sa.event_type, isZh))}</span>` : "";
  return { evTxt, fullTitle, evBadge };
}

function renderControlRow(dev, e, st, s, esc, icon, isZh, panel = null) {
  const a = st.attributes || {}, eid = e.entity_id || "", did = dev.did;
  const activeInHa = !!eid && !e.disabled && st.state !== "unavailable";
  const disHa = !eid || e.disabled || st.state === "unavailable" ? "disabled" : "", tag = miotTag(e);
  const labelName = cleanEntName(e, isZh, dev && dev.name);
  const isFanSel = /fan|wind|风速|风量|风档/i.test(`${e.key || ""} ${e.name || ""}`);
  const eLbls = e.option_labels || null;
  const optFmt = (v) => (isFanSel ? fmtFanMode(v, isZh, panel, eid) : fmtState(v, isZh, eLbls, panel, eid));
  const hint = entHint(e, st, activeInHa, isZh);
  const metaHtml = [
    !activeInHa && e.siid != null ? `<span class="pill pri">${esc(s.miot_direct)}</span>${tag ? `<code>${esc(tag)}</code>` : ""}` : "",
    !activeInHa && e.video_sid && e.key === "ir_led" ? `<span class="pill pri">${esc(isZh ? "G2H 直连" : "G2H Direct")}</span>` : "",
    hint ? `<span>${esc(hint)}</span>` : "",
  ].filter(Boolean).join("");

  const wrap = (rightCtrl, extraHtml = "") => `<div class="ios-row">
    <div class="ios-row-top">
      <div class="ios-ic">${icon(entIcon(e), 17)}</div>
      <div class="ios-info"><b title="${esc(e.name)}">${esc(labelName)}</b>
        ${metaHtml ? `<small>${metaHtml}</small>` : ""}
      </div>
      ${rightCtrl}
      ${e.disabled && eid ? `<button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="enable_ent" data-eid="${esc(eid)}">${esc(s.enable_ent)}</button>` : ""}
      ${haInfoBtn(e, esc, icon, s)}
    </div>
    ${extraHtml}
  </div>`;

  if (!activeInHa && e.siid != null) {
    const miotA = `data-did="${esc(did)}" data-siid="${e.siid}"`;
    if (e.aiid != null && e.platform === "button") {
      return wrap(db("miot_action", `${icon("gesture-tap-button", 15)}${esc(s.press)}`, { attrs: `${miotA} data-aiid="${e.aiid}"` }));
    }
    if (e.piid != null) {
      if (Array.isArray(e.choices) && e.choices.length) {
        const cur = e.cur_val;
        const opts = e.choices.map((c) => opt(c.v, optFmt(c.l), String(c.v) === String(cur), false, esc)).join("");
        return wrap(`<select data-ch="dev_ctl" data-mode="miot_prop" ${miotA} data-piid="${e.piid}" data-vtype="${typeof e.choices[0].v}">${opts}</select>`);
      }
      if (e.platform === "number" || Array.isArray(e.vrange)) {
        const [mn, mx, step] = e.vrange || [0, 100, 1];
        const hasKnown = e.cur_val != null && !isNaN(Number(e.cur_val));
        const cur = hasKnown ? Number(e.cur_val) : mn, pct = hasKnown ? sliderPct(cur, mn, mx) : 0;
        const u = fmtUnit(e.unit, isZh), unit = u ? ` ${esc(u)}` : "";
        const dispTxt = hasKnown ? `${esc(fmtStep(cur, step))}${unit}` : esc(fmtState("unknown", isZh) || "–");
        return wrap(`<span class="dev-val num">${dispTxt}</span>`, srow({ min: mn, max: mx, step, value: cur, pct, unit, mode: "miot_prop", attrs: `${miotA} data-piid="${e.piid}" data-vtype="number"`, escFn: esc }, dispTxt));
      }
      if (e.platform === "switch" || e.platform === "light" || typeof e.cur_val === "boolean") {
        const on = e.cur_val === true || e.cur_val === 1 || st.state === "on";
        return wrap(`<button type="button" class="tog ${on ? "on" : ""}" aria-pressed="${!!on}" data-a="lazy" data-mod="device" data-fn="miot_toggle" ${miotA} data-piid="${e.piid}" data-cur="${on ? "1" : "0"}"></button>`);
      }
    }
  }
  if (!activeInHa && e.video_sid && e.key === "ir_led") {
    const on = e.cur_val === true || e.cur_val === "on" || st.state === "on";
    return wrap(`<button type="button" class="tog ${on ? "on" : ""}" aria-pressed="${on}" data-a="lazy" data-mod="device" data-fn="g2h_ir_toggle" data-sid="${esc(e.video_sid)}" data-did="${esc(did)}" data-cur="${on ? "1" : "0"}"></button>`);
  }

  const eidAttr = `data-eid="${esc(eid)}"`;
  switch (e.platform) {
    case "light": {
      const on = st.state === "on";
      const modes = Array.isArray(a.supported_color_modes) ? a.supported_color_modes : [];
      const hasBr = a.brightness != null || modes.some((m) => m !== "onoff");
      const brDisp = on ? (a.brightness != null ? Math.round((a.brightness / 255) * 100) : 100) : 0;
      const brRow = hasBr ? srow({ min: 0, max: 100, value: brDisp, pct: sliderPct(brDisp, 0, 100), unit: "%", mode: "light_br", dis: disHa, attrs: eidAttr, escFn: esc }, `${brDisp}%`) : "";
      return wrap(togSvc(on, "light", eid, disHa, esc), brRow);
    }
    case "valve": {
      const isOpen = st.state === "open" || st.state === "opening";
      return wrap(`<button type="button" class="tog ${isOpen ? "on" : ""}" ${disHa} aria-pressed="${isOpen}" data-a="svc" data-domain="${esc(entDomain(e))}" data-svc="${isOpen ? "close_valve" : "open_valve"}" data-eid="${esc(eid)}"></button>`);
    }
    case "switch": case "input_boolean": case "siren": case "remote":
      return wrap(togSvc(st.state === "on", entDomain(e), eid, disHa, esc));
    case "select": {
      const opts = Array.isArray(a.options) && a.options.length ? a.options : (Array.isArray(e.choices) ? e.choices.map((c) => c.l) : []);
      return wrap(opts.length ? `<select ${disHa} data-ch="dev_ctl" data-mode="sel_opt" ${eidAttr}>${opts.map((v) => opt(v, optFmt(v), String(v) === String(st.state), false, esc)).join("")}</select>` : `<span class="dev-val">${esc(optFmt(st.state))}</span>`);
    }
    case "number": {
      const mn = safeNum(a.min ?? (e.vrange ? e.vrange[0] : 0), 0), mx = safeNum(a.max ?? (e.vrange ? e.vrange[1] : 100), 100), step = safeNum(a.step ?? (e.vrange ? e.vrange[2] : 1), 1);
      const hasKnown = hasValState(st.state) && !isNaN(Number(st.state)), val = hasKnown ? Number(st.state) : mn;
      const u = fmtUnit(a.unit_of_measurement || e.unit, isZh), uTxt = u ? ` ${esc(u)}` : "";
      const dispTxt = hasKnown ? `${esc(fmtStep(val, step))}${uTxt}` : esc(fmtState(st.state, isZh) || "–");
      return wrap(`<span class="dev-val num">${dispTxt}</span>`, srow({ min: mn, max: mx, step, value: val, pct: hasKnown ? sliderPct(val, mn, mx) : 0, unit: uTxt, mode: "num_val", dis: disHa, attrs: eidAttr, escFn: esc }, dispTxt));
    }
    case "water_heater": {
      const on = hasValState(st.state) && st.state !== "off";
      const opList = Array.isArray(a.operation_list) ? a.operation_list : [];
      const canTemp = a.supported_features == null || Boolean(a.supported_features & 1);
      const canOp = opList.length > 0 && (a.supported_features == null || Boolean(a.supported_features & 2));
      const canOnOff = a.supported_features == null || Boolean(a.supported_features & 8);
      const minT = safeNum(a.min_temp, 30), maxT = safeNum(a.max_temp, 75), step = safeNum(a.target_temp_step, 1);
      const hasT = a.temperature != null && !isNaN(Number(a.temperature)), tv = hasT ? Number(a.temperature) : minT, tvTxt = fmtStep(tv, step);
      const infoTxt = [a.current_temperature != null ? `${fmtState(a.current_temperature, isZh)}°C` : "", hasT ? `→ ${tvTxt}°C` : (on && st.state !== "on" ? fmtWhMode(st.state, isZh) : "")].filter(Boolean).join(" ");
      const togBtn = canOnOff ? togSvc(on, "water_heater", eid, disHa, esc) : `<button type="button" class="tog ${on ? "on" : ""}" ${disHa} aria-pressed="${on}" data-a="lazy" data-mod="device" data-fn="wh_mode" ${eidAttr} data-mode="${esc(on ? "off" : (opList.find((m) => m !== "off") || "on"))}"></button>`;
      const tRow = canTemp ? srow({ min: minT, max: maxT, step, value: tv, pct: hasT ? sliderPct(tv, minT, maxT) : 0, unit: "°C", mode: "wh_temp", dis: disHa, attrs: eidAttr, escFn: esc }, hasT ? `${esc(tvTxt)}°C` : "–") : "";
      const opRow = canOp ? `<div class="dev-srow"><span class="muted" style="font-size:12px">${esc(s.op_mode)}</span><select ${disHa} data-ch="dev_ctl" data-mode="wh_mode_sel" ${eidAttr}>${opList.map((mv) => opt(mv, fmtWhMode(mv, isZh), String(mv) === String(st.state), false, esc)).join("")}</select></div>` : "";
      return wrap(`${infoTxt ? `<span class="dev-val num" style="margin-inline-end:6px">${esc(infoTxt)}</span>` : ""}${togBtn}`, `${tRow}${opRow}`);
    }
    case "climate": {
      const on = hasValState(st.state) && st.state !== "off";
      const hvacModes = Array.isArray(a.hvac_modes) ? a.hvac_modes : [];
      const mn = safeNum(a.min_temp, 16), mx = safeNum(a.max_temp, 30), step = safeNum(a.target_temp_step, 0.5);
      const hasT = a.temperature != null && !isNaN(Number(a.temperature)), tv = hasT ? Number(a.temperature) : mn;
      const tvTxt = hasT ? `${fmtStep(tv, step)}°C` : fmtHvacMode(st.state, isZh);
      const tRow = srow({ min: mn, max: mx, step, value: tv, pct: hasT ? sliderPct(tv, mn, mx) : 0, unit: "°C", mode: "clim_temp", dis: disHa, attrs: eidAttr, escFn: esc }, esc(tvTxt));
      const modeSel = hvacModes.length ? `<div class="dev-srow"><span class="muted" style="font-size:12px">${esc(s.hvac_mode)}</span><select ${disHa} data-ch="dev_ctl" data-mode="clim_mode_sel" ${eidAttr}>${hvacModes.map((mv) => opt(mv, fmtHvacMode(mv, isZh), String(mv) === String(st.state), false, esc)).join("")}</select></div>` : "";
      return wrap(`<span class="dev-val num" style="margin-inline-end:6px">${esc(tvTxt)}</span>${togSvc(on, "climate", eid, disHa, esc)}`, `${tRow}${modeSel}`);
    }
    case "fan": {
      const on = st.state === "on", hasPct = a.percentage != null || ((a.supported_features || 0) & 1);
      const pctVal = a.percentage != null ? safeNum(a.percentage, 0) : (on ? 50 : 0), step = safeNum(a.percentage_step, 1) || 1;
      const pctRow = hasPct ? srow({ min: 0, max: 100, step, value: pctVal, pct: sliderPct(pctVal, 0, 100), unit: "%", mode: "fan_pct", dis: disHa, attrs: eidAttr, escFn: esc }, `${fmtStep(pctVal, step)}%`) : "";
      return wrap(togSvc(on, "fan", eid, disHa, esc), pctRow);
    }
    case "cover": {
      const sf = a.supported_features;
      const canOpen = sf == null || Boolean(sf & 1);
      const canClose = sf == null || Boolean(sf & 2);
      const canStop = sf == null || Boolean(sf & 8);
      const hasPos = a.current_position != null || (sf != null && Boolean(sf & 4));
      const pos = a.current_position != null ? Number(a.current_position) : (st.state === "open" ? 100 : 0);
      const btns = [];
      if (canOpen) btns.push(sb("cover", "open_cover", eid, esc(s.open), { dis: disHa }, esc));
      if (canStop) btns.push(sb("cover", "stop_cover", eid, esc(s.stop), { dis: disHa }, esc));
      if (canClose) btns.push(sb("cover", "close_cover", eid, esc(s.close_cover), { dis: disHa }, esc));
      const cmds = btns.length ? `<div class="icbs">${btns.join("")}</div>` : "";
      return wrap(cmds, hasPos ? srow({ min: 0, max: 100, value: pos, pct: sliderPct(pos, 0, 100), unit: "%", mode: "cover_pos", dis: disHa, attrs: eidAttr, escFn: esc }, `${pos}%`) : "");
    }
    case "humidifier": {
      const on = st.state === "on", mn = safeNum(a.min_humidity, 30), mx = safeNum(a.max_humidity, 80), hv = safeNum(a.humidity, 55);
      return wrap(togSvc(on, "humidifier", eid, disHa, esc), srow({ min: mn, max: mx, value: hv, pct: sliderPct(hv, mn, mx), unit: "%", mode: "hum_pct", dis: disHa, attrs: eidAttr, escFn: esc }, `${hv}%`));
    }
    case "time": {
      const rawT = hasValState(st.state) ? String(st.state).trim() : (e.cur_val != null ? String(e.cur_val).trim() : "");
      const m = /^(\d{1,2}:\d{2})/.exec(rawT);
      return wrap(`<input type="time" value="${esc(m ? m[1].padStart(5, "0") : "")}" ${disHa} data-ch="dev_ctl" data-mode="time_val" ${eidAttr}>`);
    }
    case "button": case "input_button": return wrap(sb(entDomain(e), "press", eid, `${icon("gesture-tap-button", 15)}${esc(s.press)}`, { dis: disHa }, esc));
    case "text":
      return wrap(`<span class="dev-val">${esc(fmtState(st.state, isZh))}</span>`, `<div class="dev-srow"><input type="text" data-bind="lazy.device.txt_${esc(e.key)}" value="${esc(st.state === "unknown" || st.state === "unavailable" ? "" : st.state)}" style="flex:1">${db("text_set", esc(s.apply), { dis: disHa, attrs: `${eidAttr} data-key="${esc(e.key)}"` })}</div>`);
    default: {
      const fp = isFaultEnt(e) ? renderFaultPill(st.state, isZh, esc) : "";
      return wrap(fp || `<span class="dev-val">${esc(fmtState(st.state, isZh, eLbls, panel, eid))}</span>`);
    }
  }
}

const WH_KPI_KEYS = ["odd_hot_water", "hot_water", "water_level", "power", "energy", "pm25", "tds_out", "battery", "remaining_time", "fault"];
const HERO_KPI_KEYS = ["power", "energy", "temperature", "humidity", "pm25", "carbon_dioxide", "volatile_organic_compounds", "illuminance", "battery", "water_level", "tds", "filter", "remaining_time", "left_time"];

function heroKpiRank(se, val, plat) {
  const txt = `${se.device_class || ""} ${se.key || ""} ${se.name || ""}`.toLowerCase();
  if (plat === "water_heater") {
    const wi = WH_KPI_KEYS.findIndex((k) => txt.includes(k));
    if (wi >= 0) return wi;
  }
  const hi = HERO_KPI_KEYS.findIndex((k) => (se.device_class || "").toLowerCase() === k || txt.includes(k));
  if (hi >= 0) return 20 + hi;
  if (COUNTDOWN_RE.test(txt) && Number(val) > 0) return 40;
  if (isFaultEnt(se)) return isHealthyFaultVal(val) ? 95 : 41;
  return 80;
}

function buildHeroStrip(dev, sensEnts, panel, esc, icon, isZh, hasHeroCtl, plat) {
  const items = [];
  for (const se of sensEnts) {
    if (se.disabled) continue;
    const ss = entState(panel, se), sa = ss.attributes || {};
    const val = hasValState(ss.state) ? ss.state : se.cur_val;
    if (!hasValState(val)) continue;
    if (isDiagNoiseEnt(se, val) || isIdleCountdownEnt(se, val)) continue;
    if (hasHeroCtl && plat === "light" && isFaultEnt(se) && isHealthyFaultVal(val)) continue;
    items.push({ se, sa, val, rank: heroKpiRank(se, val, plat) });
  }
  items.sort((a, b) => a.rank - b.rank);
  const top4 = items.slice(0, 4);
  const pills = top4.map(({ se, sa, val }) => {
    const seName = cleanEntName(se, isZh, dev && dev.name);
    const isLivePower = (se.device_class || "").toLowerCase() === "power" || /(?:^|\s|\b)功率|power/i.test(seName);
    const priCls = isLivePower ? " pri" : "";
    if (isFaultEnt(se)) {
      const fp = renderFaultPill(val, isZh, esc);
      if (fp) return `<span class="mi-metric${priCls}">${icon(entIcon(se), 14, "muted")}<span>${esc(seName)}</span>${fp}</span>`;
    }
    if (se.platform === "event" || isIsoTimestamp(val)) {
      return `<span class="mi-metric${priCls}" title="${esc(fmtLocalFullTime(val))}">${icon(entIcon(se), 14, "muted")}<span>${esc(seName)}</span><b>${esc(fmtEventTime(val, isZh) || fmtState(val, isZh))}</b></span>`;
    }
    const rawUnit = sa.unit_of_measurement || se.unit || "";
    const scaled = fmtScaledValUnit(val, rawUnit, se, isZh);
    const unit = scaled ? scaled.unit : fmtUnit(rawUnit, isZh);
    const valTxt = scaled ? scaled.val : fmtState(val, isZh);
    const sep = unit && /^[\u4e00-\u9fffA-Za-z]/.test(unit) ? " " : "";
    return `<span class="mi-metric${priCls}">${icon(entIcon(se), 14, isLivePower ? "pri" : "muted")}<span>${esc(seName)}</span><b class="num">${esc(valTxt)}${sep}${esc(unit)}</b></span>`;
  }).join("");
  return pills ? `<div class="mi-metric-strip${top4.length >= 3 ? " cols2" : ""}">${pills}</div>` : "";
}

function buildCamProxyUrl(panel, camEid, ts) {
  if (!camEid) return "";
  const camSt = panel?._hass?.states?.[camEid];
  const attrs = camSt?.attributes || {};
  const tok = String(attrs.access_token || "").trim();
  const ep = safeImgSrc(attrs.entity_picture);
  const base = tok
    ? `/api/camera_proxy/${encodeURIComponent(camEid)}?token=${encodeURIComponent(tok)}`
    : (ep || `/api/camera_proxy/${encodeURIComponent(camEid)}`);
  if (!ts) return base;
  return `${base}${base.includes("?") ? "&" : "?"}t=${encodeURIComponent(ts)}`;
}

function renderRtcStageBox(camEid, name, draft, panel, s, esc, icon, { isZh, archiveDid = "" }) {
  if (!camEid) return "";
  const isRtc = draft.rtc_eid === camEid;
  const rtcSt = isRtc ? (draft.rtc_state || "connecting") : "idle";
  const rtcErr = isRtc ? (draft.rtc_err || "") : "";
  const badgeTxt = isRtc ? (rtcSt === "error" ? (rtcErr || "Error") : (rtcSt === "live" ? "" : s.cam_webrtc_connecting)) : "";
  const camSt = panel?._hass?.states?.[camEid];
  const tokTail = String(camSt?.attributes?.access_token || "").slice(-8);
  const effTs = draft.cam_ts || (!draft.cam_err && (tokTail || camSt?.attributes?.entity_picture) ? (tokTail || "1") : "");
  const camSrc = effTs ? buildCamProxyUrl(panel, camEid, effTs) : "";
  const muted = draft.rtc_muted !== false;
  const camBusy = !!draft.cam_busy;
  if (isRtc) syncHaWebRtcVideo(`dlg:${camEid}`, muted, panel);
  return `<div class="mi-cam-wrap">
    <span class="mi-cam-badge"${badgeTxt ? "" : " hidden"}>${esc(badgeTxt)}</span>
    ${isRtc
      ? `<video class="mi-cam-video" id="uh-dlg-rtc-video" data-rtc-eid="${esc(camEid)}" width="1280" height="720" ${camSrc ? `poster="${esc(camSrc)}" ` : ""}autoplay playsinline ${muted ? "muted" : ""} controls preload="none"></video>`
      : `${camSrc ? `<img class="mi-cam-img" src="${esc(camSrc)}" alt="" onerror="this.style.display='none'" data-a="lazy" data-mod="device" data-fn="rtc_start" data-eid="${esc(camEid)}">` : ""}<div class="mi-cam-overlay"${camSrc ? ' style="background:linear-gradient(180deg,rgba(15,23,42,.1),rgba(15,23,42,.62))"' : ""}><button type="button" class="btn pri" data-a="lazy" data-mod="device" data-fn="rtc_start" data-eid="${esc(camEid)}">${icon("play", 16)}${esc(s.cam_webrtc_play)}</button>${isZh ? `<small style="opacity:.88">${esc(s.cam_webrtc_idle)}</small>` : ""}</div>`}
  </div>
  <div class="dev-presets">
    ${isRtc
      ? `<button type="button" class="btn sm err" data-a="lazy" data-mod="device" data-fn="rtc_stop" data-eid="${esc(camEid)}">${icon("stop", 15)}${esc(s.cam_webrtc_stop)}</button>
         <button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="rtc_mute" data-eid="${esc(camEid)}">${icon("speaker", 15)}${esc(muted ? s.cam_unmute : s.cam_mute)}</button>`
      : `<button type="button" class="btn pri sm" data-a="lazy" data-mod="device" data-fn="rtc_start" data-eid="${esc(camEid)}">${icon("play", 15)}${esc(s.cam_webrtc_play)}</button>`}
    <button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="cam_refresh" data-eid="${esc(camEid)}" ${camBusy ? "disabled" : ""}>${icon("refresh", 15, camBusy ? "spin" : "")}${esc(s.cam_refresh)}</button>
    <button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="more_info" data-eid="${esc(camEid)}">${icon("camera-outline", 15)}${esc(s.cam_stream)}</button>
    ${archiveDid ? `<button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="go_cam_archive" data-did="${esc(archiveDid)}">${icon("tune", 15)}${esc(isZh ? "本地录像" : "Local Archive")}</button>` : ""}
  </div>`;
}

function renderCateyeHero(dev, sensEnts, diagEnts, panel, s, esc, icon, isZh, draft = {}, archiveDid = "") {
  const camEnt = (dev.entities || []).find((e) => !e.disabled && e.platform === "camera" && e.entity_id) || null;
  const evEnt = sensEnts.find((se) => !se.disabled && (se.platform === "event" || isIsoTimestamp(entState(panel, se).state))) || null;
  const motionEnt = sensEnts.find((se) => !se.disabled && se.platform === "binary_sensor") || null;
  const batEnt = sensEnts.concat(diagEnts).find((se) => !se.disabled && se.device_class === "battery") || null;
  const evSt = evEnt ? entState(panel, evEnt) : null;
  const evRaw = evSt && hasValState(evSt.state) ? evSt.state : "";
  const evTime = evRaw ? (fmtEventTime(evRaw, isZh) || fmtState(evRaw, isZh)) : "";
  const evType = evSt?.attributes?.event_type ? fmtEventType(evSt.attributes.event_type, isZh) : "";
  const mSt = motionEnt ? entState(panel, motionEnt) : null;
  const batVal = batEnt ? entState(panel, batEnt).state : null;
  const bigTxt = evTime
    ? [evType || cleanEntName(evEnt, isZh, dev.name), evTime].filter(Boolean).join(" · ")
    : (mSt && hasValState(mSt.state) ? fmtState(mSt.state, isZh) : (dev.online ? (isZh ? "待机守卫" : "Standby") : s.offline));
  const subParts = [];
  if (evEnt && !evType) subParts.push(cleanEntName(evEnt, isZh, dev.name));
  if (batVal != null && hasValState(batVal) && !isNaN(Number(batVal))) subParts.push(`${s.battery || (isZh ? "电量" : "Battery")} ${batVal}%`);
  if (dev.protocol) subParts.push(connLabel(dev.protocol, isZh));
  const stripHtml = buildHeroStrip(dev, sensEnts.filter((se) => se !== evEnt), panel, esc, icon, isZh, true, "camera");
  const rtcHtml = camEnt ? renderRtcStageBox(camEnt.entity_id, dev.name, draft, panel, s, esc, icon, { isZh, archiveDid }) : "";
  return `<section class="mi-stage ${dev.online ? "lit" : ""}">
    <div class="mi-stage-top">
      <div class="mi-lamp-orb ${dev.online ? "on" : ""}">${icon("camera-outline", 32)}</div>
      <div class="mi-stage-kpi"><div class="big">${esc(bigTxt)}</div><div class="sub">${esc(subParts.filter(Boolean).join(" · "))}</div></div>
    </div>
    ${rtcHtml}
    ${stripHtml}
  </section>`;
}

function renderHero(dev, prim, st, sensEnts, panel, s, esc, icon, lang, ctlEnts = [], draft = {}, deviceIcon = null) {
  const isZh = isZhLang(lang);
  const eid = prim ? (prim.entity_id || "") : "";
  const disHa = !eid ? "disabled" : "";
  const a = st.attributes || {};
  const stripHtml = buildHeroStrip(dev, sensEnts, panel, esc, icon, isZh, Boolean(prim), prim?.platform);

  if ((!prim || prim.platform !== "camera") && /cateye|doorbell/i.test(dev.model || "")) return renderCateyeHero(dev, sensEnts, [], panel, s, esc, icon, isZh, draft);
  if (!prim) return "";

  if (prim.platform === "light") {
    const on = st.state === "on";
    const modes = Array.isArray(a.supported_color_modes) ? a.supported_color_modes : [];
    const hasBr = a.brightness != null || modes.some((m) => m !== "onoff");
    const br = a.brightness != null ? Math.round((a.brightness / 255) * 100) : (on ? 100 : 0);
    let minK = a.min_color_temp_kelvin, maxK = a.max_color_temp_kelvin;
    if (!minK && a.max_mireds) minK = Math.round(1000000 / a.max_mireds);
    if (!maxK && a.min_mireds) maxK = Math.round(1000000 / a.min_mireds);
    const curK = a.color_temp_kelvin || (a.color_temp ? Math.round(1000000 / a.color_temp) : (minK && maxK ? Math.round((minK + maxK) / 2) : null));
    const hasKt = (modes.includes("color_temp") || curK != null) && minK && maxK && maxK > minK;
    // Color modes indicate RGB support; HA reports rgb_color even in color_temp mode.
    const RGB_MODES = ["rgb", "rgbw", "rgbww", "hs", "xy"];
    const hasRgb = modes.length ? modes.some((m) => RGB_MODES.includes(m)) : RGB_MODES.includes(a.color_mode);
    const rgbNums = Array.isArray(a.rgb_color) && a.rgb_color.length >= 3
      ? a.rgb_color.slice(0, 3).map((n) => Math.round(Math.max(0, Math.min(255, Number(n) || 0))))
      : null;
    const showRgb = hasRgb && RGB_MODES.includes(a.color_mode) && !!rgbNums;
    const effects = Array.isArray(a.effect_list) ? a.effect_list : [];
    const nightFx = effects.find((fx) => /night|moon|夜灯|月光/i.test(fx)) || "";
    const orbCss = showRgb ? `rgb(${rgbNums.join(",")})` : (curK && curK < 3400 ? "hsl(34 95% 60%)" : (curK && curK > 4900 ? "hsl(206 90% 70%)" : "var(--dlg-acc)"));
    const summaryParts = [on ? s.power_on : s.power_off];
    if (on && hasBr) summaryParts.push(`${br}%`);
    if (on && hasKt && curK) summaryParts.push(`${curK}K`);

    const sceneHtml = hasBr ? `<div class="mi-scenes">${LIGHT_SCENES.map(([key, lKey, sBr, sK, ic]) => {
      const ck = hasKt ? Math.max(minK, Math.min(maxK, sK)) : "";
      const useFx = key === "night" && nightFx;
      const isCur = on && (useFx ? a.effect === nightFx : (Math.abs(br - sBr) <= 8 && (!hasKt || Math.abs((curK || sK) - ck) <= 350)));
      return `<button type="button" class="mi-scene ${isCur ? "on" : ""}" ${disHa} data-a="lazy" data-mod="device" data-fn="light_scene" data-eid="${esc(eid)}" data-br="${sBr}" data-k="${ck}" ${useFx ? `data-fx="${esc(nightFx)}"` : ""}>${icon(ic, 19)}<span>${esc(s[lKey])}</span></button>`;
    }).join("")}</div>` : "";

    const brDisp = on ? br : 0;
    const brHtml = hasBr ? ctlBlock({ ic: icon("brightness-6", 16), title: esc(s.brightness), out: `<output>${brDisp}%</output>`, body: rangeSlider({ min: 0, max: 100, value: brDisp, pct: sliderPct(brDisp, 0, 100), unit: "%", mode: "light_br", dis: disHa, attrs: `data-eid="${esc(eid)}"`, escFn: esc }) }) : "";
    const ktPct = hasKt ? sliderPct(curK || minK, minK, maxK) : 50;
    const ktPresets = hasKt ? `<div class="dev-presets">${[[2700, s.warm], [4000, s.neutral], [5700, s.cool]].map(([k, l]) => { const ck = Math.max(minK, Math.min(maxK, k)); return `<button type="button" class="btn sm" ${disHa} data-a="lazy" data-mod="device" data-fn="light_kt" data-eid="${esc(eid)}" data-k="${ck}">${esc(l)} ${ck}K</button>`; }).join("")}</div>` : "";
    const ktHtml = hasKt ? ctlBlock({ ic: icon("theme-light-dark", 16), title: esc(s.color_temp), out: `<output>${curK || minK}K</output>`, body: `${rangeSlider({ min: minK, max: maxK, step: 50, value: Math.max(minK, Math.min(maxK, curK || minK)), pct: ktPct, unit: "K", mode: "light_kt", cls: "uh-slider kt", dis: disHa, attrs: `data-eid="${esc(eid)}"`, escFn: esc })}${ktPresets}` }) : "";
    const rgbHtml = hasRgb ? ctlBlock({ title: esc(s.rgb_color), body: `<div class="swatches">${RGB_SWATCHES.map((c) => { const match = showRgb && Math.max(Math.abs(c[0] - rgbNums[0]), Math.abs(c[1] - rgbNums[1]), Math.abs(c[2] - rgbNums[2])) <= 8; return `<button type="button" class="swatch ${match ? "on" : ""}" style="background:rgb(${c.join(",")})" ${disHa} data-a="lazy" data-mod="device" data-fn="light_rgb_preset" data-eid="${esc(eid)}" data-rgb="${c.join(",")}" aria-label="rgb(${c.join(",")})"></button>`; }).join("")}<input class="dev-color" type="color" value="${esc(rgbToHex(a.rgb_color))}" ${disHa} data-ch="dev_ctl" data-mode="light_rgb" data-eid="${esc(eid)}"></div>` }) : "";
    const fxHtml = effects.length ? ctlBlock({ title: esc(s.effect), out: a.effect ? `<output>${esc(fmtState(a.effect, isZh, null, panel, eid))}</output>` : "", body: `<div class="dev-presets mi-seg-grid" role="group">${effects.map((fx) => `<button type="button" class="btn sm mi-seg-btn ${fx === a.effect ? "pri on" : ""}" ${disHa} aria-pressed="${fx === a.effect}" data-a="lazy" data-mod="device" data-fn="light_fx" data-mode="light_fx" data-eid="${esc(eid)}" data-val="${esc(fx)}">${esc(fmtState(fx, isZh, null, panel, eid))}</button>`).join("")}</div>` }) : "";

    return `<section class="mi-stage ${on ? "lit" : ""}">
      <div class="mi-stage-top">
        <div class="mi-lamp-orb ${on ? "on" : ""}" style="--orb-c:${orbCss}">${icon("lightbulb", 34)}</div>
        <div class="mi-stage-kpi"><div class="big">${esc(summaryParts[0])}</div><div class="sub">${esc(summaryParts.slice(1).join(" · ") || cleanEntName(prim, isZh, dev && dev.name))}</div></div>
        <button type="button" class="mi-pwr ${on ? "on" : ""}" ${disHa} aria-pressed="${on}" data-a="svc" data-domain="light" data-svc="${on ? "turn_off" : "turn_on"}" data-eid="${esc(eid)}" aria-label="${esc(on ? s.power_off : s.power_on)}">⏻</button>
      </div>
      ${sceneHtml}${brHtml}${ktHtml}${rgbHtml}${fxHtml}${stripHtml}
    </section>`;
  }

  if (prim.platform === "climate") {
    const on = st.state !== "off" && st.state !== "unavailable" && st.state !== "unknown";
    const hvacModes = Array.isArray(a.hvac_modes) ? a.hvac_modes : [];
    const minT = safeNum(a.min_temp, 16), maxT = safeNum(a.max_temp, 30), step = safeNum(a.target_temp_step, 0.5);
    const hasT = a.temperature != null && !isNaN(Number(a.temperature));
    const tv = hasT ? Number(a.temperature) : minT;
    const tvTxt = fmtStep(tv, step);
    const stepDown = fmtFloat(Math.max(minT, tv - step));
    const stepUp = fmtFloat(Math.min(maxT, tv + step));
    const pct = hasT ? sliderPct(tv, minT, maxT) : 0;
    const stLow = String(st.state || "").toLowerCase();
    const climOrb = stLow === "heat" ? "#f97316" : stLow === "dry" ? "#38bdf8" : stLow === "fan_only" ? "#14b8a6" : "var(--dlg-acc)";
    const subParts = [fmtHvacMode(st.state, isZh)];
    if (a.current_temperature != null) subParts.push(`${s.current_temp} ${a.current_temperature}°C`);
    if (a.current_humidity != null) subParts.push(`${isZh ? "湿度" : "RH"} ${a.current_humidity}%`);
    if (on && a.fan_mode) subParts.push(fmtFanMode(a.fan_mode, isZh));
    const hasExtTemp = Boolean(prim.display && prim.display.temp_sensor);
    const extTempBadge = hasExtTemp
      ? `<span class="pill ok" style="font-size:11px;padding:2px 7px;margin-inline-start:6px" title="${esc(prim.display.temp_sensor)}">${icon("thermometer", 12)}${esc(s.ext_temp_badge)}</span>`
      : "";
    const bigTxt = hasT ? `${tvTxt}°C` : (a.current_temperature != null ? `${fmtStep(a.current_temperature, step)}°C` : fmtHvacMode(st.state, isZh));
    const modeGrid = hvacModes.length ? ctlBlock({ ic: icon("air-conditioner", 15), title: esc(s.hvac_mode), out: `<output>${esc(fmtHvacMode(st.state, isZh))}</output>`, body: `<div class="dev-presets mi-seg-grid" role="group" aria-label="${esc(s.hvac_mode)}">${segButtons({ items: hvacModes, cur: st.state, disHa, fn: "clim_mode", eid, attr: "mode", dv: "clim_mode", fmt: (m) => fmtHvacMode(m, isZh), esc })}</div>` }) : "";
    const pillGroups = [
      ["fan_modes", "fan_mode", s.fan_mode, "clim_fan", "fan", fmtFanMode],
      ["preset_modes", "preset_mode", s.preset_mode, "clim_preset", "tune", fmtPresetMode],
      ["swing_modes", "swing_mode", s.swing_mode, "clim_swing", "swap-horizontal", fmtSwingMode],
      ["swing_horizontal_modes", "swing_horizontal_mode", s.hswing_mode, "clim_hswing", "swap-horizontal", fmtSwingMode],
    ].filter(([lk]) => Array.isArray(a[lk]) && a[lk].length)
      .map(([lk, ck, lbl, fn, ic, fmtFn]) => {
        const cur = a[ck];
        return ctlBlock({ ic: icon(ic, 15), title: esc(lbl), out: cur != null ? `<output>${esc(fmtFn(cur, isZh, panel, eid))}</output>` : "", body: `<div class="dev-presets mi-seg-grid" role="group" aria-label="${esc(lbl)}">${segButtons({ items: a[lk], cur, disHa, fn, eid, dv: fn, fmt: (v) => fmtFn(v, isZh, panel, eid), esc })}</div>` });
      }).join("");
    const canHum = (((a.supported_features || 0) & 4) || a.humidity != null || a.target_humidity != null) && (a.min_humidity != null || a.max_humidity != null || a.humidity != null || a.target_humidity != null);
    const mnH = safeNum(a.min_humidity, 30), mxH = safeNum(a.max_humidity, 80), hv = safeNum(a.humidity ?? a.target_humidity, 50);
    const humBlock = canHum ? ctlBlock({ ic: icon("water-percent", 15), title: esc(s.humidity), out: `<output>${hv}%</output>`, body: rangeSlider({ min: mnH, max: mxH, step: 1, value: hv, pct: sliderPct(hv, mnH, mxH), unit: "%", mode: "clim_hum", dis: disHa, attrs: `data-eid="${esc(eid)}"`, escFn: esc }) }) : "";
    const acChips = ctlEnts.filter((ce) => ce !== prim && !ce.disabled && ce.platform === "switch" && ce.entity_id && /^(eco|heater|dryer|sleep|soft_wind|screen)/i.test(`${ce.key || ""} ${ce.name || ""}`));
    const acChipsHtml = acChips.length ? `<div class="mi-chip-row">${acChips.map((ce) => { const cst = entState(panel, ce), cOn = cst.state === "on"; return `<button type="button" class="btn sm mi-seg-btn ${cOn ? "pri on" : ""}" aria-pressed="${cOn}" data-a="svc" data-domain="switch" data-svc="${cOn ? "turn_off" : "turn_on"}" data-eid="${esc(ce.entity_id)}">${esc(cleanEntName(ce, isZh, dev.name))}</button>`; }).join("")}</div>` : "";
    return `<section class="mi-stage ${on ? "lit" : ""}" style="--orb-c:${climOrb}">
      <div class="mi-stage-top">
        <div class="mi-lamp-orb ${on ? "on" : ""}" style="--orb-c:${climOrb}">${icon("air-conditioner", 32)}</div>
        <div class="mi-stage-kpi"><div class="big">${esc(bigTxt)}</div><div class="sub">${esc(subParts.filter(Boolean).join(" · "))}${extTempBadge}</div></div>
        ${hasT ? `<div class="icbs"><button type="button" class="icb" ${disHa} data-a="lazy" data-mod="device" data-fn="clim_step" data-eid="${esc(eid)}" data-val="${stepDown}" aria-label="-">${icon("minus", 16)}</button><button type="button" class="icb" ${disHa} data-a="lazy" data-mod="device" data-fn="clim_step" data-eid="${esc(eid)}" data-val="${stepUp}" aria-label="+">${icon("plus", 16)}</button></div>` : ""}
        <button type="button" class="mi-pwr ${on ? "on" : ""}" ${disHa} aria-pressed="${on}" data-a="svc" data-domain="climate" data-svc="${on ? "turn_off" : "turn_on"}" data-eid="${esc(eid)}" aria-label="${esc(on ? s.power_off : s.power_on)}">⏻</button>
      </div>
      ${ctlBlock({ ic: icon("thermometer", 15), title: esc(s.target_temp), out: `<output>${hasT ? `${esc(tvTxt)}°C` : "–"}</output>`, body: rangeSlider({ min: minT, max: maxT, step, value: tv, pct, unit: "°C", mode: "clim_temp", dis: disHa, attrs: `data-eid="${esc(eid)}"`, escFn: esc }) })}
      ${modeGrid}${pillGroups}${humBlock}${acChipsHtml}${stripHtml}
    </section>`;
  }

  if (prim.platform === "water_heater") {
    const on = st.state !== "off" && st.state !== "unavailable" && st.state !== "unknown" && st.state !== "";
    const opList = Array.isArray(a.operation_list) ? a.operation_list : [];
    const canTemp = a.supported_features == null || Boolean(a.supported_features & 1);
    const canOp = opList.length > 0 && (a.supported_features == null || Boolean(a.supported_features & 2));
    const canOnOff = a.supported_features == null || Boolean(a.supported_features & 8);
    const isStSensor = (se) => se.platform === "sensor" && !se.disabled && se.entity_id && !isFaultEnt(se)
      && (/\bstatus\b|状态/i.test(se.name || "") || se.device_class === "enum");
    const whStEnt = sensEnts.find((se) => isStSensor(se) && se.key === "work_status")
      || sensEnts.find((se) => se.siid != null && se.siid === prim.siid && isStSensor(se))
      || sensEnts.find((se) => isStSensor(se) && !/appoint|预约|resn/i.test(`${se.name || ""} ${se.key || ""}`));
    const ssWh = whStEnt ? entState(panel, whStEnt) : null;
    const rawWhSt = ssWh && hasValState(ssWh.state) ? ssWh.state : (whStEnt && hasValState(whStEnt.cur_val) ? whStEnt.cur_val : "");
    const whStText = rawWhSt !== "" ? fmtWhStatus(rawWhSt, isZh) : "";
    const whStLow = String(rawWhSt || "").trim().toLowerCase();
    const whOrb = !on ? "var(--dlg-acc)"
      : (/heat|加热/.test(whStLow) ? "#f97316" : (/keep|insulation|warm|保温/.test(whStLow) ? "#f59e0b" : "var(--dlg-acc)"));
    const minT = a.min_temp ?? 30, maxT = a.max_temp ?? 75, step = a.target_temp_step ?? 1;
    const hasTarget = a.temperature != null && !isNaN(Number(a.temperature));
    const tv = hasTarget ? Number(a.temperature) : minT;
    const tvTxt = fmtStep(tv, step);
    const stepDown = fmtFloat(Math.max(minT, tv - step));
    const stepUp = fmtFloat(Math.min(maxT, tv + step));
    const pct = hasTarget ? sliderPct(tv, minT, maxT) : 0;
    const curT = a.current_temperature != null && !isNaN(Number(a.current_temperature))
      ? fmtState(a.current_temperature, isZh) : null;
    const bigTxt = hasTarget ? `${tvTxt}°C` : (curT != null ? `${curT}°C` : (on ? s.power_on : s.power_off));
    const subParts = [];
    if (curT != null) subParts.push(`${s.water_temp} ${curT}°C`);
    if (whStText && (on || !/^(closed|off|关机)$/i.test(whStLow))) subParts.push(whStText);
    subParts.push(on ? (st.state !== "on" ? fmtWhMode(st.state, isZh) : s.power_on) : s.power_off);
    const altMode = opList.find((m) => m !== "off") || "on";
    const pwrBtn = canOnOff
      ? `<button type="button" class="mi-pwr ${on ? "on" : ""}" ${disHa} aria-pressed="${on}" data-a="svc" data-domain="water_heater" data-svc="${on ? "turn_off" : "turn_on"}" data-eid="${esc(eid)}" aria-label="${esc(on ? s.power_off : s.power_on)}">⏻</button>`
      : `<button type="button" class="mi-pwr ${on ? "on" : ""}" ${disHa} aria-pressed="${on}" data-a="lazy" data-mod="device" data-fn="wh_mode" data-eid="${esc(eid)}" data-mode="${esc(on ? "off" : altMode)}" aria-label="${esc(on ? s.power_off : s.power_on)}">⏻</button>`;
    const whPresets = [40, 45, 50, 55, 60, 65, 75].filter((t) => t >= minT && t <= maxT);
    const whPreHtml = whPresets.length ? `<div class="dev-presets">${whPresets.map((t) => `<button type="button" class="btn sm ${hasTarget && Math.abs(tv - t) < 0.5 ? "pri on" : ""}" ${disHa} data-a="lazy" data-mod="device" data-fn="wh_step" data-eid="${esc(eid)}" data-val="${t}">${t}°C</button>`).join("")}</div>` : "";
    const tempBlock = canTemp ? ctlBlock({ ic: icon("thermometer", 15), title: esc(s.target_temp), out: `<output>${hasTarget ? `${esc(tvTxt)}°C` : esc(fmtState(st.state, isZh) || "–")}</output>`, body: `${rangeSlider({ min: minT, max: maxT, step, value: tv, pct, unit: "°C", mode: "wh_temp", dis: disHa, attrs: `data-eid="${esc(eid)}"`, escFn: esc })}${whPreHtml}` }) : "";
    const opBlock = canOp ? ctlBlock({ ic: icon("water-boiler", 15), title: esc(s.op_mode), out: `<output>${esc(fmtWhMode(st.state, isZh))}</output>`, body: `<div class="dev-presets mi-seg-grid" role="group" aria-label="${esc(s.op_mode)}">${segButtons({ items: opList, cur: st.state, disHa, fn: "wh_mode", eid, attr: "mode", dv: "wh_mode", fmt: (m) => fmtWhMode(m, isZh), esc })}</div>` }) : "";
    return `<section class="mi-stage ${on ? "lit" : ""}" style="--orb-c:${whOrb}">
      <div class="mi-stage-top">
        <div class="mi-lamp-orb ${on ? "on" : ""}" style="--orb-c:${whOrb}">${icon("water-boiler", 32)}</div>
        <div class="mi-stage-kpi"><div class="big">${esc(bigTxt)}</div><div class="sub">${esc(subParts.filter(Boolean).join(" · "))}</div></div>
        ${canTemp ? `<div class="icbs"><button type="button" class="icb" ${disHa} data-a="lazy" data-mod="device" data-fn="wh_step" data-eid="${esc(eid)}" data-val="${stepDown}" aria-label="-">${icon("minus", 16)}</button><button type="button" class="icb" ${disHa} data-a="lazy" data-mod="device" data-fn="wh_step" data-eid="${esc(eid)}" data-val="${stepUp}" aria-label="+">${icon("plus", 16)}</button></div>` : ""}
        ${pwrBtn}
      </div>
      ${tempBlock}${opBlock}${stripHtml}
    </section>`;
  }

  if (prim.platform === "cover") {
    const sf = a.supported_features;
    const canOpen = sf == null || Boolean(sf & 1);
    const canClose = sf == null || Boolean(sf & 2);
    const canPos = (sf == null && a.current_position != null) || Boolean(sf != null && (sf & 4));
    const canStop = sf == null || Boolean(sf & 8);
    const hasRealPos = a.current_position != null && Number.isFinite(Number(a.current_position));
    const isAssumed = Boolean(a.assumed_state);
    const isUnconfirmed = !hasValState(st.state);
    const pos = hasRealPos ? Number(a.current_position) : (st.state === "open" ? 100 : (st.state === "closed" ? 0 : 50));
    const panelW = Math.max(4, Math.min(50, (100 - pos) / 2));
    const stateBadgeText = isUnconfirmed
      ? (isZh ? "未确认 · 无实测回报" : "Unconfirmed · No feedback")
      : (isAssumed && !hasRealPos ? (isZh ? "估算 · 无实测回报" : "Assumed · No feedback") : "");
    const curtainLabel = hasRealPos
      ? `${pos}%`
      : (isUnconfirmed ? (isZh ? "未确认" : "Unconfirmed") : (isAssumed ? (isZh ? "估算" : "Assumed") : `${pos}%`));
    return `<section class="mi-stage${isAssumed || isUnconfirmed ? "" : " lit"}">
      <div class="mi-curtain-box"><div class="mi-curt-l" style="width:${panelW}%"></div><div class="mi-curt-r" style="width:${panelW}%"></div><div class="mi-curt-val">${esc(curtainLabel)}</div></div>
      ${stateBadgeText ? `<div style="text-align:center"><span class="pill">${esc(stateBadgeText)}</span></div>` : ""}
      <div class="dev-presets" style="justify-content:center">
        ${canOpen ? `<button type="button" class="btn sm pri" ${disHa} data-a="svc" data-domain="cover" data-svc="open_cover" data-eid="${esc(eid)}">${icon("arrow-up", 15)}${esc(s.open)}</button>` : ""}
        ${canStop ? `<button type="button" class="btn sm" ${disHa} data-a="svc" data-domain="cover" data-svc="stop_cover" data-eid="${esc(eid)}">${icon("stop", 15)}${esc(s.stop)}</button>` : ""}
        ${canClose ? `<button type="button" class="btn sm" ${disHa} data-a="svc" data-domain="cover" data-svc="close_cover" data-eid="${esc(eid)}">${icon("arrow-down", 15)}${esc(s.close_cover)}</button>` : ""}
      </div>
      ${canPos ? ctlBlock({ title: esc(s.position), out: `<output>${pos}%</output>`, body: `${rangeSlider({ min: 0, max: 100, value: pos, pct: sliderPct(pos, 0, 100), unit: "%", mode: "cover_pos", dis: disHa, attrs: `data-eid="${esc(eid)}"`, escFn: esc })}<div class="dev-presets">${[0, 25, 50, 100].map((p) => `<button type="button" class="btn sm" ${disHa} data-a="lazy" data-mod="device" data-fn="cover_pos_preset" data-eid="${esc(eid)}" data-pos="${p}">${p}%</button>`).join("")}</div>` }) : ""}
      ${a.current_tilt_position != null ? (() => { const tp = sliderPct(Number(a.current_tilt_position) || 0, 0, 100); return ctlBlock({ title: esc(s.tilt), out: `<output>${Math.round(tp)}%</output>`, body: rangeSlider({ min: 0, max: 100, value: Math.round(tp), pct: tp, unit: "%", mode: "cover_tilt", dis: disHa, attrs: `data-eid="${esc(eid)}"`, escFn: esc }) }); })() : ""}
      ${stripHtml}
    </section>`;
  }

  if (prim.platform === "fan" || prim.platform === "humidifier") {
    const on = st.state === "on";
    const isFan = prim.platform === "fan";
    const sf = a.supported_features || 0;
    const isPur = isFan && /purifier|净化器/i.test(`${dev.model || ""} ${dev.name || ""}`);
    const isDeh = !isFan && (a.device_class === "dehumidifier" || /derh|dehumidif|除湿/i.test(`${dev.model || ""} ${dev.name || ""}`));
    const hasSpeed = !isFan || a.percentage != null || Boolean(sf & 1);
    const val = isFan ? (a.percentage != null ? safeNum(a.percentage, on ? 50 : 0) : (on ? 50 : 0)) : safeNum(a.humidity, 55);
    const mn = isFan ? 0 : safeNum(a.min_humidity, 30), mx = isFan ? 100 : safeNum(a.max_humidity, 80);
    const step = isFan ? (safeNum(a.percentage_step, 1) || 1) : 1;
    const pct = sliderPct(val, mn, mx);
    const valTxt = fmtStep(val, step);
    const modeList = isFan ? a.preset_modes : a.available_modes;
    const curMode = isFan ? a.preset_mode : a.mode;
    const fmtMode = isFan ? fmtFanMode : fmtPresetMode;
    const pmEnt = isPur ? sensEnts.find((se) => !se.disabled && (se.device_class === "pm25" || /pm2\.?5/i.test(`${se.key || ""} ${se.name || ""}`))) : null;
    const pmVal = pmEnt ? entState(panel, pmEnt).state : null;
    const pmN = pmVal != null && hasValState(pmVal) ? Number(pmVal) : NaN;
    const aqiPill = !isNaN(pmN) ? `<span class="pill ${pmN <= 35 ? "ok" : pmN <= 75 ? "warn" : "err"}">PM2.5 ${esc(fmtState(pmVal, isZh))} µg/m³</span>` : "";
    const subParts = [on ? s.power_on : s.power_off];
    if (!isFan && a.current_humidity != null) subParts.push(`${isZh ? "当前湿度" : "RH"} ${a.current_humidity}%`);
    if (isDeh) subParts.push(s.dehumidifier);
    if (curMode) subParts.push(fmtMode(curMode, isZh));
    const humPresets = !isFan ? `<div class="dev-presets">${[40, 50, 60, 70].filter((h) => h >= mn && h <= mx).map((h) => `<button type="button" class="btn sm ${Math.abs(val - h) < 2 ? "pri on" : ""}" ${disHa} data-a="lazy" data-mod="device" data-fn="hum_preset" data-eid="${esc(eid)}" data-val="${h}">${h}%</button>`).join("")}</div>` : "";
    const speedBlock = hasSpeed ? ctlBlock({ title: esc(isFan ? s.fan_speed : s.humidity), out: `<output>${esc(valTxt)}%</output>`, body: `${rangeSlider({ min: mn, max: mx, step, value: val, pct, unit: "%", mode: isFan ? "fan_pct" : "hum_pct", dis: disHa, attrs: `data-eid="${esc(eid)}"`, escFn: esc })}${humPresets}` }) : "";
    const dirBlock = isFan && (a.direction != null || Boolean(sf & 4)) ? ctlBlock({ ic: icon("swap-horizontal", 15), title: esc(s.direction), out: `<output>${esc(a.direction === "reverse" ? s.dir_reverse : s.dir_forward)}</output>`, body: `<div class="dev-presets mi-seg-grid">${segButtons({ items: ["forward", "reverse"], cur: a.direction, disHa, fn: "fan_dir", eid, attr: "dir", fmt: (d) => (d === "reverse" ? s.dir_reverse : s.dir_forward), esc })}</div>` }) : "";
    const modePills = Array.isArray(modeList) && modeList.length ? ctlBlock({ ic: icon("tune", 15), title: esc(isFan ? s.preset_mode : s.op_mode), out: curMode ? `<output>${esc(fmtMode(curMode, isZh, panel, eid))}</output>` : "", body: `<div class="dev-presets mi-seg-grid" role="group">${segButtons({ items: modeList, cur: curMode, disHa, fn: isFan ? "fan_preset" : "hum_mode", eid, fmt: (v) => fmtMode(v, isZh, panel, eid), esc })}</div>` }) : "";
    return `<section class="mi-stage ${on ? "lit" : ""}">
      <div class="mi-stage-top">
        <div class="mi-lamp-orb ${on ? "on" : ""}">${icon(isFan ? "fan" : "air-humidifier", 34)}</div>
        <div class="mi-stage-kpi"><div class="big">${hasSpeed ? `${esc(valTxt)}%` : esc(on ? s.power_on : s.power_off)}</div><div class="sub">${esc(subParts.join(" · "))}${aqiPill}</div></div>
        <button type="button" class="mi-pwr ${on ? "on" : ""}" ${disHa} aria-pressed="${on}" data-a="svc" data-domain="${prim.platform}" data-svc="${on ? "turn_off" : "turn_on"}" data-eid="${esc(eid)}">⏻</button>
      </div>
      ${speedBlock}
      ${isFan && a.oscillating != null ? `<div class="ios-row-top"><b>${esc(s.oscillate)}</b><span style="flex:1"></span><button type="button" class="tog ${a.oscillating ? "on" : ""}" ${disHa} aria-pressed="${!!a.oscillating}" data-a="lazy" data-mod="device" data-fn="fan_osc" data-eid="${esc(eid)}" data-cur="${a.oscillating ? "1" : "0"}"></button></div>` : ""}
      ${dirBlock}${modePills}${stripHtml}
    </section>`;
  }

  if (prim.platform === "vacuum") {
    const sf = a.supported_features;
    const cmds = [
      ["start", "play", s.start, sf == null || Boolean((sf & 8192) || (sf & 1))],
      ["pause", "pause", s.pause, sf == null || Boolean(sf & 4)],
      ["stop", "stop", s.stop, sf == null || Boolean(sf & 8)],
      ["locate", "radar", s.locate, sf == null || Boolean(sf & 512)],
      ["return_to_base", "home-import-outline", s.dock, sf == null || Boolean(sf & 16)],
    ].filter(([, , , ok]) => ok);
    const speedPills = Array.isArray(a.fan_speed_list) && a.fan_speed_list.length ? ctlBlock({ ic: icon("fan", 15), title: esc(s.fan_speed), out: a.fan_speed ? `<output>${esc(fmtFanMode(a.fan_speed, isZh, panel, eid))}</output>` : "", body: `<div class="dev-presets mi-seg-grid" role="group">${segButtons({ items: a.fan_speed_list, cur: a.fan_speed, disHa, fn: "vac_speed", eid, fmt: (v) => fmtFanMode(v, isZh, panel, eid), esc })}</div>` }) : "";
    return `<section class="mi-stage lit">
      <div class="mi-stage-top">
        <div class="mi-lamp-orb on">${icon("robot-vacuum", 34)}</div>
        <div class="mi-stage-kpi"><div class="big">${esc(fmtState(st.state, isZh))}</div><div class="sub">${a.battery_level != null ? `${icon("battery-60", 14)} ${esc(a.battery_level)}%` : ""}</div></div>
      </div>
      ${cmds.length ? `<div class="dev-presets">${cmds.map(([svc, ic, lbl]) => `<button type="button" class="btn sm" ${disHa} data-a="svc" data-domain="vacuum" data-svc="${svc}" data-eid="${esc(eid)}">${icon(ic, 15)}${esc(lbl)}</button>`).join("")}</div>` : ""}
      ${speedPills}${stripHtml}
    </section>`;
  }

  if (prim.platform === "lock") {
    const locked = st.state === "locked";
    const readOnly = Boolean(dev.read_only || prim.read_only);
    const doorEnt = sensEnts.find((se) => !se.disabled && se.platform === "binary_sensor" && /door|contact|门/i.test(`${se.device_class || ""} ${se.key || ""} ${se.name || ""}`));
    const evEnt = sensEnts.find((se) => !se.disabled && (se.platform === "event" || /unlock|lock|开锁|门锁/i.test(`${se.key || ""} ${se.name || ""}`)) && isIsoTimestamp(entState(panel, se).state));
    const doorVal = doorEnt ? entState(panel, doorEnt).state : null;
    const doorTxt = doorVal && hasValState(doorVal) ? `${s.door_contact}: ${fmtState(doorVal, isZh)}` : "";
    const evSt = evEnt ? entState(panel, evEnt) : null;
    const evTxt = evSt && hasValState(evSt.state) ? `${s.recent_unlock}: ${[fmtEventType(evSt.attributes?.event_type || "", isZh), fmtEventTime(evSt.state, isZh)].filter(Boolean).join(" · ")}` : "";
    const lockSub = [cleanEntName(prim, isZh, dev && dev.name), doorTxt, evTxt].filter(Boolean).join(" · ");
    const arcCam = _resolveArchiveCam(dev, panel);
    const lockCamHtml = dev.lock_camera_eid
      ? `<div class="uh-ctl-block"><div class="uh-ctl-hd">${icon("camera-outline", 15)}<span>${esc(s.lock_cam_title)}</span><span class="sp"></span><code>${esc(dev.lock_camera_eid)}</code></div>${renderRtcStageBox(dev.lock_camera_eid, dev.name, draft, panel, s, esc, icon, { isZh, archiveDid: arcCam.did })}</div>`
      : "";
    return `<section class="mi-stage lit">
      <div class="mi-stage-top">
        <div class="mi-lamp-orb ${locked ? "on" : ""}">${icon(locked ? "lock" : "lock-open-variant", 34)}</div>
        <div class="mi-stage-kpi"><div class="big">${esc(locked ? s.locked : s.unlocked)}</div><div class="sub">${esc(lockSub)}</div></div>
        ${readOnly ? `<span class="pill">${esc(s.read_only)}</span>` : `<button type="button" class="btn ${locked ? "" : "pri"} sm" ${disHa} data-a="svc" data-domain="lock" data-svc="${locked ? "unlock" : "lock"}" data-eid="${esc(eid)}" ${locked ? 'data-confirm="confirm_unlock"' : ""}>${esc(locked ? s.unlock : s.lock)}</button>`}
      </div>
      ${lockCamHtml}
      ${stripHtml}
    </section>`;
  }

  if (prim.platform === "media_player") {
    const playing = st.state === "playing";
    const sf = a.supported_features;
    const vol = a.volume_level != null ? Math.round(a.volume_level * 100) : null;
    const canPrev = sf == null || Boolean(sf & 16);
    const canNext = sf == null || Boolean(sf & 32);
    const canMute = sf == null || Boolean(sf & 8);
    const canPwr = sf != null && Boolean((sf & 128) || (sf & 256));
    const isOn = hasValState(st.state) && st.state !== "off" && st.state !== "standby";
    return `<section class="mi-stage ${playing ? "lit" : ""}">
      <div class="mi-stage-top">
        <div class="mi-lamp-orb ${playing ? "on" : ""}">${icon("speaker", 34)}</div>
        <div class="mi-stage-kpi"><div class="big">${esc(fmtState(st.state, isZh))}</div><div class="sub">${esc(a.media_title || cleanEntName(prim, isZh, dev && dev.name))}</div></div>
        ${canPwr ? `<button type="button" class="mi-pwr ${isOn ? "on" : ""}" ${disHa} aria-pressed="${isOn}" data-a="svc" data-domain="media_player" data-svc="${isOn ? "turn_off" : "turn_on"}" data-eid="${esc(eid)}" aria-label="${esc(s.mp_power)}">⏻</button>` : ""}
      </div>
      <div class="dev-presets" style="justify-content:center">
        ${canPrev ? `<button type="button" class="btn sm" ${disHa} data-a="svc" data-domain="media_player" data-svc="media_previous_track" data-eid="${esc(eid)}" aria-label="${esc(s.mp_prev)}"><span class="mi-rtl-flip" style="display:inline-flex;transform:scaleX(-1)">${icon("chevron-right", 16)}</span>${esc(s.mp_prev)}</button>` : ""}
        <button type="button" class="btn pri sm" ${disHa} data-a="svc" data-domain="media_player" data-svc="media_play_pause" data-eid="${esc(eid)}">${icon(playing ? "pause" : "play", 15)}${esc(s.play_pause)}</button>
        ${canNext ? `<button type="button" class="btn sm" ${disHa} data-a="svc" data-domain="media_player" data-svc="media_next_track" data-eid="${esc(eid)}" aria-label="${esc(s.mp_next)}">${esc(s.mp_next)}${icon("chevron-right", 16, "mi-rtl-flip")}</button>` : ""}
        ${canMute ? `<button type="button" class="btn sm ${a.is_volume_muted ? "pri on" : ""}" ${disHa} aria-pressed="${!!a.is_volume_muted}" data-a="lazy" data-mod="device" data-fn="mp_mute" data-eid="${esc(eid)}" data-cur="${a.is_volume_muted ? "1" : "0"}">${esc(s.mp_mute)}</button>` : ""}
      </div>
      ${vol != null ? ctlBlock({ title: esc(s.volume), out: `<output>${vol}%</output>`, body: rangeSlider({ min: 0, max: 100, value: vol, pct: sliderPct(vol, 0, 100), unit: "%", mode: "mp_vol", dis: disHa, attrs: `data-eid="${esc(eid)}"`, escFn: esc }) }) : ""}
      ${stripHtml}
    </section>`;
  }

  if (prim.platform === "camera") {
    const sf = a.supported_features || 0;
    const isOn = hasValState(st.state) && st.state !== "off" && st.state !== "standby";
    const sleepEnt = ctlEnts.find((ce) => !ce.disabled && ce.platform === "switch" && /sleep|privacy|休眠|隐私/i.test(`${ce.key || ""} ${ce.name || ""}`));
    const motionEnt = ctlEnts.find((ce) => !ce.disabled && ce.platform === "switch" && /motion|detect|移动|侦测/i.test(`${ce.key || ""} ${ce.name || ""}`));
    const irEnt = ctlEnts.find((ce) => (!ce.disabled || (ce.key === "ir_led" && ce.video_sid)) && ce.platform === "switch" && /ir_led|night_vision|红外|补光|夜视/i.test(`${ce.key || ""} ${ce.name || ""}`));
    const snapBtn = ctlEnts.find((ce) => !ce.disabled && ce.platform === "button" && /snap|photo|capture|抓拍/i.test(`${ce.key || ""} ${ce.name || ""}`));
    const ptzUp = ctlEnts.find((ce) => !ce.disabled && ce.platform === "button" && /up|tilt_up|上/i.test(`${ce.key || ""} ${ce.name || ""}`));
    const ptzDn = ctlEnts.find((ce) => !ce.disabled && ce.platform === "button" && /down|tilt_down|下/i.test(`${ce.key || ""} ${ce.name || ""}`));
    const ptzL = ctlEnts.find((ce) => !ce.disabled && ce.platform === "button" && /left|pan_left|左/i.test(`${ce.key || ""} ${ce.name || ""}`));
    const ptzR = ctlEnts.find((ce) => !ce.disabled && ce.platform === "button" && /right|pan_right|右/i.test(`${ce.key || ""} ${ce.name || ""}`));
    const ptzHome = ctlEnts.find((ce) => !ce.disabled && ce.platform === "button" && /reset|home|calibrate|复位|归位/i.test(`${ce.key || ""} ${ce.name || ""}`));
    const hasPtz = Boolean(ptzUp || ptzDn || ptzL || ptzR);
    const ptzBtn = (ent, ic, extraStyle = "") => ent?.entity_id
      ? `<button type="button" class="icb" data-a="svc" data-domain="button" data-svc="press" data-eid="${esc(ent.entity_id)}" title="${esc(cleanEntName(ent, isZh, dev.name))}" aria-label="${esc(cleanEntName(ent, isZh, dev.name))}"${extraStyle ? ` style="${extraStyle}"` : ""}>${icon(ic, 16)}</button>`
      : "<span></span>";
    const arcCam = _resolveArchiveCam(dev, panel);
    const rtcBox = eid ? renderRtcStageBox(eid, dev.name, draft, panel, s, esc, icon, { isZh, archiveDid: arcCam.did }) : "";
    return `<section class="mi-stage ${isOn ? "lit" : ""}">
      <div class="mi-stage-top">
        <div class="mi-lamp-orb ${isOn ? "on" : ""}">${icon("camera-outline", 32)}</div>
        <div class="mi-stage-kpi"><div class="big">${esc(fmtState(st.state, isZh))}</div><div class="sub">${esc(cleanEntName(prim, isZh, dev && dev.name))}</div></div>
        ${(sf & 1) ? `<button type="button" class="mi-pwr ${isOn ? "on" : ""}" ${disHa} aria-pressed="${isOn}" data-a="svc" data-domain="camera" data-svc="${isOn ? "turn_off" : "turn_on"}" data-eid="${esc(eid)}">⏻</button>` : ""}
      </div>
      ${rtcBox}
      <div class="dev-presets">
        ${snapBtn?.entity_id ? `<button type="button" class="btn sm" data-a="svc" data-domain="button" data-svc="press" data-eid="${esc(snapBtn.entity_id)}">${icon("camera-outline", 15)}${esc(s.cam_snap)}</button>` : ""}
        ${sleepEnt?.entity_id ? (() => { const on2 = entState(panel, sleepEnt).state === "on"; return `<button type="button" class="btn sm ${on2 ? "pri on" : ""}" data-a="svc" data-domain="switch" data-svc="${on2 ? "turn_off" : "turn_on"}" data-eid="${esc(sleepEnt.entity_id)}">${esc(s.cam_sleep)}</button>`; })() : ""}
        ${motionEnt?.entity_id ? (() => { const on2 = entState(panel, motionEnt).state === "on"; return `<button type="button" class="btn sm ${on2 ? "pri on" : ""}" data-a="svc" data-domain="switch" data-svc="${on2 ? "turn_off" : "turn_on"}" data-eid="${esc(motionEnt.entity_id)}">${icon("motion-sensor", 14)}${esc(s.cam_motion)}</button>`; })() : ""}
        ${irEnt ? (() => {
          const irSt = entState(panel, irEnt);
          const directG2h = !!(irEnt.video_sid && (irEnt.disabled || !irEnt.entity_id || irSt.state === "unavailable"));
          const on2 = directG2h ? (irEnt.cur_val === true || irEnt.cur_val === "on" || irSt.state === "on") : irSt.state === "on";
          if (directG2h) {
            return `<button type="button" class="btn sm ${on2 ? "pri on" : ""}" aria-pressed="${on2}" data-a="lazy" data-mod="device" data-fn="g2h_ir_toggle" data-sid="${esc(irEnt.video_sid)}" data-did="${esc(dev.did)}" data-cur="${on2 ? "1" : "0"}">${icon("brightness-6", 14)}${esc(s.cam_ir)}</button>`;
          }
          return irEnt.entity_id ? `<button type="button" class="btn sm ${on2 ? "pri on" : ""}" aria-pressed="${on2}" data-a="svc" data-domain="switch" data-svc="${on2 ? "turn_off" : "turn_on"}" data-eid="${esc(irEnt.entity_id)}">${icon("brightness-6", 14)}${esc(s.cam_ir)}</button>` : "";
        })() : ""}
      </div>
      ${hasPtz ? `<div class="uh-ctl-block"><div class="uh-ctl-hd"><span>${esc(s.cam_ptz)}</span></div><div class="mi-ptz"><span></span>${ptzBtn(ptzUp, "arrow-up")}<span></span>${ptzBtn(ptzL, "chevron-right", "transform:scaleX(-1)")}${ptzBtn(ptzHome, "radiobox-marked")}${ptzBtn(ptzR, "chevron-right")}<span></span>${ptzBtn(ptzDn, "arrow-down")}<span></span></div></div>` : ""}
      ${stripHtml}
    </section>`;
  }

  if (prim.platform === "alarm_control_panel") {
    const sf = a.supported_features;
    const raw = String(st.state || "");
    const trig = raw === "triggered", disarmed = raw === "disarmed";
    const orb = trig ? "#ef4444" : (!disarmed ? "var(--dlg-acc)" : "var(--uh-sec)");
    const stTxt = trig ? s.alarm_triggered : (disarmed ? s.alarm_disarmed : (raw.startsWith("armed_") ? s.alarm_armed : fmtState(raw, isZh)));
    const acts = [
      ["alarm_disarm", "lock-open-variant", s.alarm_disarm, true],
      ["alarm_arm_home", "home-import-outline", s.alarm_home, sf == null || Boolean(sf & 1)],
      ["alarm_arm_away", "shield-alert-outline", s.alarm_away, sf == null || Boolean(sf & 2)],
      ["alarm_arm_night", "shield-key-outline", s.alarm_night, sf == null || Boolean(sf & 4)],
    ].filter(([, , , ok]) => ok);
    return `<section class="mi-stage ${!disarmed ? "lit" : ""}" style="--orb-c:${orb}">
      <div class="mi-stage-top">
        <div class="mi-lamp-orb ${!disarmed ? "on" : ""}" style="--orb-c:${orb}">${icon(disarmed ? "lock-open-variant" : "shield-alert-outline", 32)}</div>
        <div class="mi-stage-kpi"><div class="big">${esc(stTxt)}</div><div class="sub">${esc(cleanEntName(prim, isZh, dev && dev.name))}</div></div>
      </div>
      ${a.code_format ? `<label class="field"><span>${esc(s.alarm_code)}</span><input type="password" inputmode="numeric" data-bind="lazy.device.alarm_code" value="${esc(draft.alarm_code || "")}" placeholder="••••"></label>` : ""}
      <div class="dev-presets mi-seg-grid">${acts.map(([svc, ic, lbl]) => { const cur = (svc === "alarm_disarm" && disarmed) || (svc === "alarm_arm_home" && raw === "armed_home") || (svc === "alarm_arm_away" && raw === "armed_away") || (svc === "alarm_arm_night" && raw === "armed_night"); return `<button type="button" class="btn sm mi-seg-btn ${cur ? "pri on" : ""}" ${disHa} data-a="lazy" data-mod="device" data-fn="alarm_set" data-svc="${svc}" data-eid="${esc(eid)}">${icon(ic, 14)}${esc(lbl)}</button>`; }).join("")}</div>
      ${stripHtml}
    </section>`;
  }

  if (prim.platform === "switch" || prim.platform === "input_boolean") {
    const on = st.state === "on";
    const dom = entDomain(prim);
    return `<section class="mi-stage ${on ? "lit" : ""}">
      <div class="mi-stage-top">
        <div class="mi-lamp-orb ${on ? "on" : ""}">${icon(deviceIcon ? deviceIcon(dev, on) : "power-socket-eu", 32)}</div>
        <div class="mi-stage-kpi"><div class="big">${esc(on ? s.power_on : s.power_off)}</div><div class="sub">${esc(cleanEntName(prim, isZh, dev && dev.name))}</div></div>
        <button type="button" class="mi-pwr ${on ? "on" : ""}" ${disHa} aria-pressed="${on}" data-a="svc" data-domain="${esc(dom)}" data-svc="${on ? "turn_off" : "turn_on"}" data-eid="${esc(eid)}">⏻</button>
      </div>
      ${stripHtml}
    </section>`;
  }

  if (prim.platform === "valve") {
    const isOpen = st.state === "open" || st.state === "opening";
    const dom = entDomain(prim);
    return `<section class="mi-stage ${isOpen ? "lit" : ""}">
      <div class="mi-stage-top">
        <div class="mi-lamp-orb ${isOpen ? "on" : ""}">${icon(deviceIcon ? deviceIcon(dev, isOpen) : "toggle-switch", 32)}</div>
        <div class="mi-stage-kpi"><div class="big">${esc(fmtState(st.state, isZh))}</div><div class="sub">${esc(cleanEntName(prim, isZh, dev && dev.name))}</div></div>
        <button type="button" class="mi-pwr ${isOpen ? "on" : ""}" ${disHa} aria-pressed="${isOpen}" data-a="svc" data-domain="${esc(dom)}" data-svc="${isOpen ? "close_valve" : "open_valve"}" data-eid="${esc(eid)}">⏻</button>
      </div>
      ${stripHtml}
    </section>`;
  }

  return "";
}

const _COLLATORS = {};
const _coll = (isZh) => (_COLLATORS[isZh ? 1 : 0] ||= new Intl.Collator(isZh ? "zh-CN" : "en"));

const _AQ_KIND_RE = [
  ["co2", /\bco2\b|carbon_dioxide|二氧化碳/i],
  ["pm25", /pm2[._]?5|pm25/i],
  ["pm1", /pm1(?:[._]?0)?(?!\d)/i],
  ["pm10", /pm10/i],
  ["tvoc", /\btvoc\b|volatile_organic/i],
  ["temp", /temperature|\btemp\b|温度/i],
  ["hum", /humidity|\bhum\b|湿度/i],
];
const _aqKind = (e) => {
  if (!e || (e.platform !== "sensor" && e.platform !== "binary_sensor")) return "";
  if (e.entity_category === "diagnostic" || e.entity_category === "config") return "";
  const txt = `${e.device_class || ""} ${e.key || ""} ${e.entity_id || ""} ${e.name || ""}`;
  if (/threshold|offset|interval|adaptive|model|型号|阈值|补偿|间隔|eco2/i.test(txt)) return "";
  for (const [k, rx] of _AQ_KIND_RE) if (rx.test(txt)) return k;
  return "";
};

export function isAirQualityMonitor(dev, sensEnts) {
  if (dev && dev.category === "air_monitor") return true;
  if (dev && /bry88ab151k|air[_.\s-]?(?:monitor|sensor)|空气检测/i.test(`${dev.model || ""} ${dev.name || ""}`)) return true;
  const seen = new Set();
  for (const e of sensEnts || []) {
    const k = _aqKind(e);
    if (k && ["co2", "pm25", "pm1", "pm10", "tvoc"].includes(k)) seen.add(k);
  }
  return seen.size >= 2;
}

const _AQ_T_COLORS = ["#10b981", "#0ea5e9", "#f59e0b", "#ef4444"];
const _AQ_SPECS = {
  co2: { ic: "smoke-detector", zh: "CO₂", en: "CO₂", unit: "ppm", cuts: [800, 1000, 1500, 2200], advZh: "建议开窗通风", advEn: "Ventilate room" },
  pm25: { ic: "air-humidifier", zh: "PM2.5", en: "PM2.5", unit: "µg/m³", cuts: [15, 35, 75, 115], advZh: "建议开启空气净化", advEn: "Run air purifier" },
  pm1: { ic: "air-humidifier", zh: "PM1.0", en: "PM1.0", unit: "µg/m³", cuts: [10, 25, 50, 80], advZh: "注意细颗粒物", advEn: "Fine particulates" },
  pm10: { ic: "fan", zh: "PM10", en: "PM10", unit: "µg/m³", cuts: [45, 75, 150, 220], advZh: "注意吸入颗粒物", advEn: "Coarse dust high" },
  tvoc: { ic: "flash", zh: "TVOC", en: "TVOC", unit: "ppb", cuts: [150, 300, 600, 1000], advZh: "建议通风换气", advEn: "Increase airflow" },
};

function _isTempF(u) {
  const low = String(u || "").toLowerCase().trim();
  return low.includes("°f") || low.includes("℉") || low === "f";
}

function _toCelsius(val, u) {
  if (val == null || val === "" || isNaN(Number(val))) return null;
  const n = Number(val);
  return _isTempF(u) ? ((n - 32) * 5) / 9 : n;
}

function _aqEvalMetric(kind, rawNum, unitStr, customThr, isZh) {
  const lbls = isZh ? ["优", "良", "偏高", "超标"] : ["Good", "Fair", "High", "Poor"];
  if (kind === "temp") {
    const t = _toCelsius(rawNum, unitStr);
    let tier = 0, stLbl = isZh ? "舒适" : "Comfy";
    if (t == null) { tier = 0; stLbl = isZh ? "暂无数据" : "No Data"; }
    else if (t < 12 || t > 32) { tier = 3; stLbl = isZh ? (t < 12 ? "过冷" : "过热") : (t < 12 ? "Cold" : "Hot"); }
    else if (t < 18) { tier = 1; stLbl = isZh ? "偏凉" : "Cool"; }
    else if (t > 26) { tier = 2; stLbl = isZh ? "偏热" : "Warm"; }
    const pos = t == null ? 50 : Math.max(0, Math.min(100, ((t - 8) / 30) * 100));
    return { tier, lbl: stLbl, color: tier === 0 ? "#10b981" : (tier === 1 ? "#38bdf8" : _AQ_T_COLORS[tier]), pos, env: true, isPollutant: false };
  }
  if (kind === "hum") {
    const h = rawNum;
    let tier = 0, stLbl = isZh ? "舒适" : "Comfy";
    if (h < 25 || h > 75) { tier = 2; stLbl = isZh ? (h < 25 ? "过干" : "过潮") : (h < 25 ? "Dry" : "Humid"); }
    else if (h < 40) { tier = 1; stLbl = isZh ? "偏干" : "Dry"; }
    else if (h > 60) { tier = 1; stLbl = isZh ? "偏潮" : "Damp"; }
    return { tier, lbl: stLbl, color: tier === 0 ? "#10b981" : (tier === 1 ? "#38bdf8" : "#f59e0b"), pos: Math.max(0, Math.min(100, h)), env: true, isPollutant: false };
  }
  const sp = _AQ_SPECS[kind];
  let normVal = rawNum;
  const uLow = String(unitStr || "").toLowerCase().replace(/\s+/g, "");
  if (kind === "tvoc") {
    if (uLow.includes("mg/m")) normVal = rawNum * 434.8;
    else if (uLow.includes("g/m") && !uLow.includes("mg")) normVal = rawNum / 2.3;
  }
  const [c0, c1, c2, cMax] = sp.cuts;
  let tier = normVal <= c0 ? 0 : (normVal <= c1 ? 1 : (normVal <= c2 ? 2 : 3));
  if (customThr != null && !isNaN(customThr) && customThr > 0 && rawNum > customThr && tier < 2) tier = 2;
  const pos = tier === 0 ? (normVal / Math.max(1, c0)) * 28
    : tier === 1 ? 28 + ((normVal - c0) / Math.max(1, c1 - c0)) * 27
    : tier === 2 ? 55 + ((normVal - c1) / Math.max(1, c2 - c1)) * 25
    : 80 + Math.min(20, ((normVal - c2) / Math.max(1, cMax - c2)) * 20);
  return { tier, lbl: lbls[tier], color: _AQ_T_COLORS[tier], pos: Math.max(0, Math.min(100, pos)), env: false, isPollutant: true };
}

export function renderAirQualityStage(dev, sensEnts, ctlEnts, featEnts, panel, s, esc, icon, isZh) {
  const byKind = new Map();
  for (const e of sensEnts || []) {
    if (e.disabled) continue;
    const k = _aqKind(e);
    if (k && !byKind.has(k)) byKind.set(k, e);
  }
  const thrs = {};
  for (const e of [...(featEnts || []), ...(ctlEnts || [])]) {
    if (e.platform !== "number") continue;
    const txt = `${e.key || ""} ${e.entity_id || ""} ${e.name || ""}`.toLowerCase();
    if (!/threshold|阈值|告警/.test(txt)) continue;
    const st = entState(panel, e);
    const rv = hasValState(st.state) ? Number(st.state) : Number(e.cur_val);
    if (isNaN(rv)) continue;
    const unit = (st.attributes && st.attributes.unit_of_measurement) || e.unit || "";
    if (/co2/.test(txt)) thrs.co2 = { val: rv, unit: unit || "ppm" };
    else if (/pm25|pm2_5/.test(txt)) thrs.pm25 = { val: rv, unit: unit || "µg/m³" };
    else if (/tvoc/.test(txt)) thrs.tvoc = { val: rv, unit: unit || "ppb" };
  }

  const upEnt = [...(sensEnts || []), ...((dev && dev.entities) || [])].find(
    (e) => !e.disabled && (e.device_class === "duration" || /\buptime\b|运行时间/i.test(`${e.key || ""} ${e.entity_id || ""} ${e.name || ""}`))
  );
  const upSt = upEnt ? entState(panel, upEnt) : null;
  const upRaw = upSt && hasValState(upSt.state) ? upSt.state : upEnt?.cur_val;
  const upNum = hasValState(upRaw) && Number.isFinite(Number(upRaw)) ? Number(upRaw) : null;
  const upUnit = String(upSt?.attributes?.unit_of_measurement || upEnt?.unit || "s").trim().toLowerCase();
  const uptimeSec = upNum == null ? null : (
    upUnit.startsWith("min") || upUnit === "分钟" ? upNum * 60
      : upUnit.startsWith("h") || upUnit === "小时" ? upNum * 3600
        : upUnit.startsWith("d") || upUnit === "天" ? upNum * 86400
          : upNum
  );
  const co2Warming = !!dev.online && (uptimeSec == null || uptimeSec < 300);

  const order = ["co2", "pm25", "tvoc", "pm10", "pm1", "temp", "hum"];
  const usedEnts = new Set();
  const cards = [];
  let worstTier = -1, worstRec = null, okCnt = 0, issueCnt = 0, warmupCo2 = false, noDataCo2 = false;

  for (const kind of order) {
    const e = byKind.get(kind);
    if (!e) continue;
    usedEnts.add(e);
    const ss = entState(panel, e), sa = ss.attributes || {};
    const rawStr = hasValState(ss.state) ? ss.state : (e.cur_val != null ? String(e.cur_val) : ss.state);
    const valid = hasValState(rawStr) && !isNaN(Number(rawStr));
    const unit = fmtUnit(sa.unit_of_measurement || e.unit || (_AQ_SPECS[kind]?.unit || (kind === "temp" ? "°C" : "%")), isZh);
    const sp = _AQ_SPECS[kind] || (kind === "temp"
      ? { ic: "thermometer", zh: "温度", en: "Temp" }
      : { ic: "water-percent", zh: "湿度", en: "Humidity" });
    const title = isZh ? sp.zh : sp.en;
    if (!valid) {
      let missLbl = "–";
      if (kind === "co2" && dev.online) {
        if (co2Warming) {
          warmupCo2 = true;
          missLbl = isZh ? "预热中" : "Warming";
        } else {
          noDataCo2 = true;
          missLbl = isZh ? "无读数" : "No Data";
        }
      }
      cards.push({ kind, e, title, sp, valid: false, dispVal: "–", unit, evalRes: { tier: -1, lbl: missLbl, color: "var(--uh-sec)", pos: 0, env: kind === "temp" || kind === "hum" } });
      continue;
    }
    const num = Number(rawStr);
    const thr = thrs[kind];
    const ev = _aqEvalMetric(kind, num, unit, thr ? thr.val : null, isZh);
    if (ev.isPollutant) {
      if (ev.tier >= 2) issueCnt++;
      else okCnt++;
      if (ev.tier > worstTier) {
        worstTier = ev.tier;
        worstRec = { kind, title, sp, val: fmtStep(num, num >= 100 ? 1 : 0.1), unit, ev };
      }
    }
    const dispVal = fmtStep(num, kind === "co2" || kind === "tvoc" ? 1 : 0.1);
    cards.push({ kind, e, title, sp, valid: true, dispVal, unit, evalRes: ev, thr });
  }

  const gradeTier = worstTier >= 0 ? worstTier : 0;
  const gradeColor = _AQ_T_COLORS[gradeTier];
  const gradeTxt = (isZh ? ["优", "良", "偏高", "超标"] : ["Good", "Fair", "High", "Poor"])[gradeTier];
  const verdict = !dev.online
    ? (isZh ? "设备离线 · 等待重连" : "Device offline · Waiting reconnect")
    : worstTier < 0
      ? (warmupCo2 ? (isZh ? "传感器预热采集数据中…" : "Sensors warming up…")
        : (noDataCo2 ? (isZh ? "CO₂ 传感器未上报读数" : "CO₂ sensor not reporting") : (isZh ? "等待传感器上报" : "Waiting for readings")))
      : gradeTier >= 2 && worstRec
        ? (isZh ? `${worstRec.title} ${worstRec.ev.lbl} (${worstRec.val} ${worstRec.unit}) · ${worstRec.sp.advZh}` : `${worstRec.title} ${worstRec.ev.lbl} (${worstRec.val} ${worstRec.unit}) · ${worstRec.sp.advEn}`)
        : gradeTier === 1
          ? (isZh ? "空气质量良好 · 各项指标平稳" : "Air quality fair · Metrics normal")
          : (isZh ? "空气优质 · 各项指标均处于健康范围" : "Excellent air quality · All healthy");

  const ledSw = [...(ctlEnts || []), ...(featEnts || [])].find((e) => !e.disabled && e.platform === "switch" && /led|indicator|指示灯/i.test(`${e.key || ""} ${e.entity_id || ""} ${e.name || ""}`));
  const sampleBtn = [...(ctlEnts || []), ...(featEnts || [])].find((e) => !e.disabled && e.platform === "button" && /sample_pm|立即采样|sample/i.test(`${e.key || ""} ${e.entity_id || ""} ${e.name || ""}`));
  const ledOn = ledSw ? entState(panel, ledSw).state === "on" : false;

  const quickBar = (ledSw?.entity_id || sampleBtn?.entity_id) ? `<div class="dev-presets">
    ${ledSw?.entity_id ? `<button type="button" class="btn sm ${ledOn ? "pri on" : ""}" data-a="svc" data-domain="switch" data-svc="${ledOn ? "turn_off" : "turn_on"}" data-eid="${esc(ledSw.entity_id)}">${icon("lightbulb-outline", 14)}${esc(cleanEntName(ledSw, isZh, dev.name))}: ${esc(ledOn ? s.power_on : s.power_off)}</button>` : ""}
    ${sampleBtn?.entity_id ? `<button type="button" class="btn sm" data-a="svc" data-domain="button" data-svc="press" data-eid="${esc(sampleBtn.entity_id)}">${icon("refresh", 14)}${esc(cleanEntName(sampleBtn, isZh, dev.name))}</button>` : ""}
  </div>` : "";

  const html = `<section class="aq-stage" style="--aq-c:${gradeColor}">
    <div class="aq-hero">
      <div class="aq-orb">${esc(worstTier >= 0 ? gradeTxt : "–")}</div>
      <div class="mi-stage-kpi">
        <div class="big" style="font-size:19px">${esc(verdict)}</div>
        <div class="sub">
          <span class="pill ok num">${esc(isZh ? `正常 ${okCnt}` : `${okCnt} OK`)}</span>
          ${issueCnt ? `<span class="pill warn num">${esc(isZh ? `异常 ${issueCnt}` : `${issueCnt} Alert`)}</span>` : ""}
          ${warmupCo2 ? `<span class="pill warn">${esc(isZh ? "CO₂ 预热中" : "CO₂ Warming")}</span>` : ""}
          ${noDataCo2 ? `<span class="pill err">${esc(isZh ? "CO₂ 无读数" : "CO₂ No Data")}</span>` : ""}
        </div>
      </div>
    </div>
    <div class="aq-grid">${cards.map((c) => {
      const ev = c.evalRes;
      const pillCls = !c.valid ? "" : (ev.tier === 0 ? "ok" : (ev.tier >= 2 ? (ev.tier === 3 ? "err" : "warn") : "pri"));
      return `<div class="aq-card t${ev.tier >= 0 ? ev.tier : 0}" style="--aq-mc:${ev.color}">
        <div class="aq-hd">${icon(c.sp.ic, 15)}<b>${esc(c.title)}</b>${c.valid ? `<span class="pill ${pillCls}">${esc(ev.lbl)}</span>` : `<span class="pill">${esc(ev.lbl)}</span>`}${haInfoBtn(c.e, esc, icon, s)}</div>
        <div class="aq-val num"><span>${esc(c.dispVal)}</span><small>${esc(c.unit)}</small></div>
        <div class="aq-bar ${ev.env ? "env" : ""}"><span class="aq-dot" style="--pos:${ev.pos.toFixed(1)}%"></span></div>
        <div class="aq-foot"><span>${esc(c.thr ? (isZh ? `阈值 ${c.thr.val} ${c.thr.unit}` : `Alert > ${c.thr.val} ${c.thr.unit}`) : cleanEntName(c.e, isZh, dev.name))}</span></div>
      </div>`;
    }).join("")}</div>
    ${quickBar}
  </section>`;

  return { html, usedEnts };
}

const _HT_CACHE = new Map();
const _HT_INFLIGHT = new Map();
const _HT_TTL_MS = 60_000;
const _HT_MAX = 32;
const _htCacheSet = (key, val) => {
  if (_HT_CACHE.has(key)) _HT_CACHE.delete(key);
  else if (_HT_CACHE.size >= _HT_MAX) _HT_CACHE.delete(_HT_CACHE.keys().next().value);
  _HT_CACHE.set(key, val);
};

function _extractHtEntities(sensEnts) {
  let tempEnt = null, humEnt = null, batEnt = null;
  for (const e of sensEnts || []) {
    if (e.disabled) continue;
    const k = _aqKind(e);
    if (!tempEnt && (e.device_class === "temperature" || k === "temp")) tempEnt = e;
    else if (!humEnt && (e.device_class === "humidity" || k === "hum")) humEnt = e;
    else if (!batEnt && e.device_class === "battery") batEnt = e;
  }
  return { tempEnt, humEnt, batEnt };
}

export function isTempHumidityDevice(dev, sensEnts, isAqDev, hasControls) {
  if (isAqDev) return false;
  const { tempEnt, humEnt } = _extractHtEntities(sensEnts);
  if (!tempEnt && !humEnt) return false;
  if (!hasControls) return true;
  return /sensor_ht|weather|cleargrass|qingping|miaomiaoce|cgllc|vchon/i.test(String(dev?.model || ""));
}

function _fmtHtRelTime(tsMs, isZh) {
  return fmtRelTime(tsMs, isZh, "刚刚更新");
}

function _fmtHtTick(ms, range) {
  const dt = new Date(ms);
  const pad = (n) => String(n).padStart(2, "0");
  if (range === "24h") return `${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
  return `${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}${range === "7d" ? ` ${pad(dt.getHours())}:00` : ""}`;
}

function _downsampleHtSeries(pts, maxPts = 72) {
  if (pts.length <= maxPts) return pts;
  const out = [];
  const step = pts.length / maxPts;
  for (let i = 0; i < maxPts; i++) {
    const start = Math.floor(i * step);
    const end = Math.min(pts.length, Math.floor((i + 1) * step));
    const slice = pts.slice(start, Math.max(start + 1, end));
    const vals = slice.map((p) => p.val);
    const mins = slice.map((p) => (p.min != null ? p.min : p.val));
    const maxs = slice.map((p) => (p.max != null ? p.max : p.val));
    const mid = slice[Math.floor(slice.length / 2)];
    out.push({
      ts: mid.ts,
      val: vals.reduce((a, b) => a + b, 0) / vals.length,
      min: Math.min(...mins),
      max: Math.max(...maxs),
    });
  }
  return out;
}

function _normHistoryRows(rawRows) {
  const out = [];
  for (const r of rawRows || []) {
    if (!r || typeof r !== "object") continue;
    const rawS = r.s !== undefined ? r.s : r.state;
    if (!hasValState(rawS)) continue;
    const num = Number(rawS);
    if (!Number.isFinite(num)) continue;
    let ts = null;
    if (typeof r.lu === "number") ts = r.lu * 1000;
    else if (typeof r.lc === "number") ts = r.lc * 1000;
    else if (r.last_updated || r.last_changed) {
      const parsed = Date.parse(r.last_updated || r.last_changed);
      if (Number.isFinite(parsed)) ts = parsed;
    }
    if (ts != null) out.push({ ts, val: num });
  }
  out.sort((a, b) => a.ts - b.ts);
  return _downsampleHtSeries(out, 72);
}

function _normStatsRows(rawRows) {
  const out = [];
  for (const r of rawRows || []) {
    if (!r || typeof r !== "object") continue;
    const ts = typeof r.start === "number" ? r.start : Date.parse(r.start || "");
    if (!Number.isFinite(ts)) continue;
    const val = r.mean != null ? Number(r.mean) : (r.state != null ? Number(r.state) : NaN);
    if (!Number.isFinite(val)) continue;
    const mn = r.min != null && Number.isFinite(Number(r.min)) ? Number(r.min) : val;
    const mx = r.max != null && Number.isFinite(Number(r.max)) ? Number(r.max) : val;
    out.push({ ts, val, min: mn, max: mx });
  }
  out.sort((a, b) => a.ts - b.ts);
  return _downsampleHtSeries(out, 84);
}

function _ensureHtHistory(panel, did, tempEid, humEid, range) {
  let eids, effRange;
  if (Array.isArray(tempEid)) {
    eids = tempEid.filter(Boolean);
    effRange = humEid;
  } else {
    eids = [tempEid, humEid].filter(Boolean);
    effRange = range;
  }
  range = effRange;
  if (!panel || typeof panel._ws !== "function" || !eids.length) return { status: "empty", series: {} };
  const key = `${did}:${range}:${eids.join(",")}`;
  const cached = _HT_CACHE.get(key);
  if (cached && (Date.now() - cached.at) < _HT_TTL_MS) {
    _HT_CACHE.delete(key);
    _HT_CACHE.set(key, cached);
    return { status: "ready", series: cached.series };
  }
  if (_HT_INFLIGHT.has(key)) return { status: cached ? "ready" : "loading", series: cached ? cached.series : {} };

  const now = new Date();
  const msBack = range === "30d" ? 30 * 86400e3 : (range === "7d" ? 7 * 86400e3 : 24 * 3600e3);
  const startIso = new Date(now.getTime() - msBack).toISOString();
  const endIso = now.toISOString();

  const p = (async () => {
    const series = {};
    if (range === "24h") {
      const res = await panel._ws("history/history_during_period", {
        start_time: startIso,
        end_time: endIso,
        entity_ids: eids,
        include_start_time_state: true,
        significant_changes_only: false,
        minimal_response: true,
        no_attributes: true,
      }).catch(() => ({}));
      for (const eid of eids) series[eid] = _normHistoryRows(res?.[eid]);
    } else {
      const statRes = await panel._ws("recorder/statistics_during_period", {
        start_time: startIso,
        end_time: endIso,
        statistic_ids: eids,
        period: range === "7d" ? "hour" : "day",
        types: ["mean", "min", "max", "state"],
      }).catch(() => ({}));
      const missing = [];
      for (const eid of eids) {
        const pts = _normStatsRows(statRes?.[eid]);
        series[eid] = pts;
        if (!pts.length) missing.push(eid);
      }
      if (missing.length) {
        const fbRes = await panel._ws("history/history_during_period", {
          start_time: startIso,
          end_time: endIso,
          entity_ids: missing,
          include_start_time_state: true,
          significant_changes_only: false,
          minimal_response: true,
          no_attributes: true,
        }).catch(() => ({}));
        for (const eid of missing) series[eid] = _normHistoryRows(fbRes?.[eid]);
      }
    }
    _htCacheSet(key, { at: Date.now(), series });
  })().catch(() => {
    _htCacheSet(key, { at: Date.now() - (_HT_TTL_MS - 10_000), series: {} });
  }).finally(() => {
    _HT_INFLIGHT.delete(key);
    if (panel?._s?.devDid === did) {
      if (typeof panel._renderDlg === "function") panel._renderDlg();
      else if (typeof panel._render === "function") panel._render(1);
    }
  });
  _HT_INFLIGHT.set(key, p);
  return { status: cached ? "ready" : "loading", series: cached ? cached.series : {} };
}

function _computeTrendDelta(pts, range, stepEps) {
  if (!pts || pts.length < 2) return null;
  const last = pts[pts.length - 1];
  let ref = pts[0];
  if (range === "24h") {
    const targetTs = last.ts - 3600_000;
    let bestDiff = Infinity;
    for (let i = pts.length - 2; i >= 0; i--) {
      const diff = Math.abs(pts[i].ts - targetTs);
      if (diff <= bestDiff) { bestDiff = diff; ref = pts[i]; }
    }
  }
  const delta = last.val - ref.val;
  const dir = Math.abs(delta) < stepEps ? "flat" : (delta > 0 ? "up" : "down");
  return { delta, dir };
}

function _htTrendBadge(trend, unit, isZh, esc) {
  if (!trend) return "";
  const txt = trend.dir === "flat"
    ? (isZh ? "持平" : "Steady")
    : `${trend.delta > 0 ? "+" : ""}${trend.delta.toFixed(1)}${unit}`;
  const arrowSvg = trend.dir === "up"
    ? '<svg width="11" height="11" viewBox="0 0 12 12" aria-hidden="true"><path d="M6 2.5 10 7H7.3v2.8H4.7V7H2z" fill="currentColor"/></svg>'
    : trend.dir === "down"
      ? '<svg width="11" height="11" viewBox="0 0 12 12" aria-hidden="true"><path d="M6 9.5 2 5h2.7V2.2h2.6V5H10z" fill="currentColor"/></svg>'
      : '<svg width="11" height="11" viewBox="0 0 12 12" aria-hidden="true"><path d="M2 6h8M7.5 3.5 10 6l-2.5 2.5" stroke="currentColor" stroke-width="1.6" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  return `<span class="ht-trend ${trend.dir} num">${arrowSvg}<span>${esc(txt)}</span></span>`;
}

function _smoothSvgPath(coords) {
  if (!coords.length) return "";
  if (coords.length === 1) return `M ${coords[0].x.toFixed(1)} ${coords[0].y.toFixed(1)}`;
  let d = `M ${coords[0].x.toFixed(1)} ${coords[0].y.toFixed(1)}`;
  for (let i = 0; i < coords.length - 1; i++) {
    const p0 = coords[Math.max(0, i - 1)];
    const p1 = coords[i];
    const p2 = coords[i + 1];
    const p3 = coords[Math.min(coords.length - 1, i + 2)];
    let cp1x = p1.x + (p2.x - p0.x) / 6;
    let cp1y = p1.y + (p2.y - p0.y) / 6;
    let cp2x = p2.x - (p3.x - p1.x) / 6;
    let cp2y = p2.y - (p3.y - p1.y) / 6;
    const minY = Math.min(p1.y, p2.y), maxY = Math.max(p1.y, p2.y);
    cp1y = Math.max(minY, Math.min(maxY, cp1y));
    cp2y = Math.max(minY, Math.min(maxY, cp2y));
    cp1x = Math.max(p1.x, Math.min(p2.x, cp1x));
    cp2x = Math.max(p1.x, Math.min(p2.x, cp2x));
    d += ` C ${cp1x.toFixed(1)} ${cp1y.toFixed(1)}, ${cp2x.toFixed(1)} ${cp2y.toFixed(1)}, ${p2.x.toFixed(1)} ${p2.y.toFixed(1)}`;
  }
  return d;
}

function _evalComfortComposite(tVal, hVal, isZh, tempUnit = "°C") {
  const tC = tVal != null ? _toCelsius(tVal, tempUnit) : null;
  if (tC == null && hVal == null) {
    return { color: "var(--uh-sec)", label: isZh ? "暂无数据" : "No Data", adv: isZh ? "等待传感器上报" : "Waiting for sensor readings" };
  }
  const cold = tC != null && tC < 18, hot = tC != null && tC > 26;
  const dry = hVal != null && hVal < 40, wet = hVal != null && hVal > 60;
  if (!cold && !hot && !dry && !wet) {
    return { color: "#10b981", label: isZh ? "舒适" : "Comfortable", adv: isZh ? "温湿度处于适宜范围" : "Ideal temperature & humidity" };
  }
  if (cold && dry) return { color: "#38bdf8", label: isZh ? "干冷" : "Cold & Dry", adv: isZh ? "偏冷且干燥，注意保暖保湿" : "Cold & dry air" };
  if (cold && wet) return { color: "#0284c7", label: isZh ? "湿冷" : "Cold & Damp", adv: isZh ? "体感湿冷，注意除湿保暖" : "Chilly and damp" };
  if (hot && wet) return { color: "#ef4444", label: isZh ? "闷热" : "Hot & Humid", adv: isZh ? "温湿度偏高，建议制冷除湿" : "Warm & humid air" };
  if (hot && dry) return { color: "#f97316", label: isZh ? "干热" : "Hot & Dry", adv: isZh ? "气温偏高且干燥，建议通风降温" : "Warm & dry air" };
  if (dry) return { color: "#f59e0b", label: isZh ? "偏干" : "Dry", adv: isZh ? "空气偏干燥，建议开启加湿" : "Low humidity, consider humidifying" };
  if (wet) return { color: "#0ea5e9", label: isZh ? "偏湿" : "Humid", adv: isZh ? "空气偏潮湿，注意通风防潮" : "High humidity, ventilate room" };
  if (cold) return { color: "#38bdf8", label: isZh ? "偏凉" : "Cool", adv: isZh ? "室内偏凉，注意适度保暖" : "Slightly cool indoors" };
  return { color: "#f97316", label: isZh ? "偏热" : "Warm", adv: isZh ? "气温偏高，建议适度降温" : "Warm indoors" };
}

function _buildHtSeriesStats(pts) {
  if (!pts || !pts.length) return null;
  let hi = pts[0], lo = pts[0], sum = 0;
  for (const p of pts) {
    sum += p.val;
    const pMax = p.max != null ? p.max : p.val;
    const pMin = p.min != null ? p.min : p.val;
    if (pMax >= (hi.max != null ? hi.max : hi.val)) hi = { ts: p.ts, val: pMax };
    if (pMin <= (lo.min != null ? lo.min : lo.val)) lo = { ts: p.ts, val: pMin };
  }
  return { max: hi.val, maxTs: hi.ts, min: lo.val, minTs: lo.ts, avg: sum / pts.length };
}

function _renderHtChartCard(dev, tempEnt, humEnt, panel, draft, s, esc, icon, isZh, extraMetrics = null) {
  const hasAq = Array.isArray(extraMetrics) && extraMetrics.length > 0;
  if (!hasAq && !tempEnt && !humEnt) return "";
  const range = ["24h", "7d", "30d"].includes(draft.ht_range) ? draft.ht_range : "24h";
  const hasBoth = !!(tempEnt && humEnt);
  const aqById = new Map();
  if (hasAq) {
    for (const m of extraMetrics) {
      if (m && m.id && m.ent && !aqById.has(m.id)) aqById.set(m.id, m);
    }
  }
  const aqTabsList = hasAq
    ? [
        ...extraMetrics.filter((m) => m && m.id && m.ent && aqById.get(m.id) === m).map((m) => [m.id, m.label]),
        ...(hasBoth ? [["both", isZh ? "温湿度" : "T+H"]] : []),
      ]
    : [];
  const validAqIds = new Set(aqTabsList.map(([id]) => id));
  let metric;
  if (hasAq) {
    metric = validAqIds.has(draft.ht_metric)
      ? draft.ht_metric
      : (aqById.has("co2") ? "co2" : (aqById.has("pm25") ? "pm25" : (hasBoth ? "both" : aqTabsList[0][0])));
  } else {
    metric = ["temp", "hum", "both"].includes(draft.ht_metric) ? draft.ht_metric : (hasBoth ? "both" : (tempEnt ? "temp" : "hum"));
    if (!hasBoth) metric = tempEnt ? "temp" : "hum";
  }

  const activeAq = hasAq && metric !== "both" ? aqById.get(metric) : null;
  const isPollutant = !!(activeAq && activeAq.id !== "temp" && activeAq.id !== "hum");
  const tempUnit = tempEnt ? fmtUnit((entState(panel, tempEnt).attributes || {}).unit_of_measurement || tempEnt.unit || "°C", isZh) : "°C";
  const humUnit = humEnt ? fmtUnit((entState(panel, humEnt).attributes || {}).unit_of_measurement || humEnt.unit || "%", isZh) : "%";
  const hist = isPollutant
    ? _ensureHtHistory(panel, dev.did, [activeAq.ent?.entity_id || ""], range)
    : _ensureHtHistory(panel, dev.did, tempEnt?.entity_id || "", humEnt?.entity_id || "", range);
  const tPts = tempEnt?.entity_id ? (hist.series[tempEnt.entity_id] || []) : [];
  const hPts = humEnt?.entity_id ? (hist.series[humEnt.entity_id] || []) : [];
  const aqPts = isPollutant && activeAq.ent?.entity_id ? (hist.series[activeAq.ent.entity_id] || []) : [];

  const activePts = isPollutant ? aqPts : (metric === "hum" ? hPts : tPts);
  const activeUnit = isPollutant
    ? fmtUnit((entState(panel, activeAq.ent).attributes || {}).unit_of_measurement || activeAq.ent.unit || activeAq.unit || "", isZh)
    : (metric === "hum" ? humUnit : tempUnit);
  const isBoth = metric === "both" && hasBoth;
  const fmtHum = (v) => { const r = Number(v.toFixed(1)); return Number.isInteger(r) ? String(r) : r.toFixed(1); };
  const fmtActive = (v) => (isPollutant && activeAq.isInt ? String(Math.round(v)) : (metric === "hum" ? fmtHum(v) : v.toFixed(1)));
  const tSt = _buildHtSeriesStats(tPts);
  const hSt = _buildHtSeriesStats(hPts);
  const st = isPollutant ? _buildHtSeriesStats(aqPts) : (metric === "hum" ? hSt : tSt);

  const metricTabs = hasAq
    ? `<div class="ht-seg" role="group" aria-label="${esc(isZh ? "图表指标" : "Chart metric")}">
        ${aqTabsList.map(([id, lbl]) => `<button type="button" aria-pressed="${metric === id}" data-a="lazy" data-mod="device" data-fn="ht_metric" data-val="${esc(id)}">${esc(lbl)}</button>`).join("")}
      </div>`
    : (hasBoth
      ? `<div class="ht-seg" role="group" aria-label="${esc(isZh ? "图表指标" : "Chart metric")}">
          ${[["temp", isZh ? "温度" : "Temp"], ["hum", isZh ? "湿度" : "Humidity"], ["both", isZh ? "双轴" : "Both"]].map(([id, lbl]) => `<button type="button" aria-pressed="${metric === id}" data-a="lazy" data-mod="device" data-fn="ht_metric" data-val="${id}">${esc(lbl)}</button>`).join("")}
        </div>`
      : `<span style="font-size:13px;font-weight:600">${esc(tempEnt ? (isZh ? "温度趋势日志" : "Temperature Log") : (isZh ? "湿度趋势日志" : "Humidity Log"))}</span>`);

  const rangeTabs = `<div class="ht-seg" role="group" aria-label="${esc(isZh ? "时间范围" : "Time range")}">
    ${[["24h", isZh ? "24小时" : "24h"], ["7d", isZh ? "7天" : "7d"], ["30d", isZh ? "30天" : "30d"]].map(([id, lbl]) => `<button type="button" aria-pressed="${range === id}" data-a="lazy" data-mod="device" data-fn="ht_range" data-val="${id}">${esc(lbl)}</button>`).join("")}
  </div>`;

  const svRow = (color, valTxt, unitTxt, noteTxt) => `<div class="ht-sv"><span class="ht-dot" style="background:${color}"></span><b class="num">${valTxt}${esc(unitTxt)}</b><em>${esc(noteTxt)}</em></div>`;
  const statsHtml = isBoth && (tSt || hSt) ? `<div class="ht-stats">
    <div class="ht-stat"><small>${esc(isZh ? "最高" : "High")}</small><div class="ht-stat-pair">${tSt ? svRow("#f97316", tSt.max.toFixed(1), tempUnit, _fmtHtTick(tSt.maxTs, range)) : ""}${hSt ? svRow("#0ea5e9", fmtHum(hSt.max), humUnit, _fmtHtTick(hSt.maxTs, range)) : ""}</div></div>
    <div class="ht-stat"><small>${esc(isZh ? "平均" : "Avg")}</small><div class="ht-stat-pair">${tSt ? svRow("#f97316", tSt.avg.toFixed(1), tempUnit, isZh ? "温度" : "Temp") : ""}${hSt ? svRow("#0ea5e9", fmtHum(hSt.avg), humUnit, isZh ? "湿度" : "Hum") : ""}</div></div>
    <div class="ht-stat"><small>${esc(isZh ? "最低" : "Low")}</small><div class="ht-stat-pair">${tSt ? svRow("#f97316", tSt.min.toFixed(1), tempUnit, _fmtHtTick(tSt.minTs, range)) : ""}${hSt ? svRow("#0ea5e9", fmtHum(hSt.min), humUnit, _fmtHtTick(hSt.minTs, range)) : ""}</div></div>
  </div>` : (st ? `<div class="ht-stats">
    <div class="ht-stat"><small>${esc(isZh ? "最高" : "High")}</small><b class="num">${fmtActive(st.max)}${esc(activeUnit)}</b><small class="num">${esc(_fmtHtTick(st.maxTs, range))}</small></div>
    <div class="ht-stat"><small>${esc(isZh ? "平均" : "Avg")}</small><b class="num">${fmtActive(st.avg)}${esc(activeUnit)}</b><small>${esc(isPollutant ? activeAq.label : (metric === "hum" ? (isZh ? "相对湿度" : "Humidity") : (isZh ? "均值" : "Mean")))}</small></div>
    <div class="ht-stat"><small>${esc(isZh ? "最低" : "Low")}</small><b class="num">${fmtActive(st.min)}${esc(activeUnit)}</b><small class="num">${esc(_fmtHtTick(st.minTs, range))}</small></div>
  </div>` : "");

  let chartBody;
  if (hist.status === "loading" && (isPollutant ? !aqPts.length : (!tPts.length && !hPts.length))) {
    chartBody = `<div class="ht-shimmer" aria-label="${esc(isZh ? "加载历史记录…" : "Loading history…")}"></div>`;
  } else if ((isBoth && !tPts.length && !hPts.length) || (!isBoth && !activePts.length)) {
    chartBody = `<div class="ht-empty">${esc(isZh ? "暂无历史记录" : "No history recorded yet")}</div>`;
  } else {
    const W = 480, H = isBoth ? 176 : 168, padL = 48, padR = isBoth ? 44 : 14, padT = isBoth ? 24 : 14, padB = 24;
    const plotW = W - padL - padR, plotH = H - padT - padB;
    const isF = _isTempF(tempUnit);
    const tComfLo = isF ? 64.4 : 18, tComfHi = isF ? 78.8 : 26;
    const timePts = isBoth ? [...tPts, ...hPts] : activePts;
    let minTs = Infinity, maxTs = -Infinity;
    for (const p of timePts) {
      if (p.ts < minTs) minTs = p.ts;
      if (p.ts > maxTs) maxTs = p.ts;
    }
    if (!Number.isFinite(minTs)) { minTs = 0; maxTs = 1; }
    maxTs = Math.max(minTs + 1, maxTs);
    const singleTs = timePts.every((p) => p.ts === minTs);
    const xOf = (ts) => singleTs ? padL + plotW / 2 : padL + ((ts - minTs) / (maxTs - minTs)) * plotW;

    const boundsFor = (pts, comfortMin, comfortMax, clampPct = false) => {
      if (!pts.length) return { lo: comfortMin, hi: comfortMax };
      let lo = Infinity, hi = -Infinity;
      for (const p of pts) {
        lo = Math.min(lo, p.min != null ? p.min : p.val);
        hi = Math.max(hi, p.max != null ? p.max : p.val);
      }
      if (hi - lo < 2) { const mid = (lo + hi) / 2; lo = mid - 2; hi = mid + 2; }
      const pad = (hi - lo) * 0.14;
      let outLo = lo - pad, outHi = hi + pad;
      if (clampPct) {
        outLo = Math.max(0, outLo);
        outHi = Math.min(100, outHi);
        if (outHi - outLo < 2) {
          outLo = Math.max(0, outHi - 4);
          outHi = Math.min(100, outLo + 4);
        }
      } else if (isPollutant) {
        outLo = Math.max(0, outLo);
      }
      return { lo: outLo, hi: outHi };
    };
    const b1 = boundsFor(activePts, metric === "hum" ? 40 : (isPollutant ? 0 : tComfLo), metric === "hum" ? 60 : (isPollutant ? 100 : tComfHi), metric === "hum");
    const b2 = boundsFor(hPts, 40, 60, true);
    const yOf = (v, b) => padT + plotH - ((v - b.lo) / Math.max(0.01, b.hi - b.lo)) * plotH;

    const isHumMain = metric === "hum";
    const mainColor = isPollutant ? activeAq.color : (isHumMain ? "#0ea5e9" : "#f97316");
    const secColor = "#0ea5e9";
    const gradId = `ht-grad-${metric}-${range}`;

    const cBand = isPollutant ? "" : (() => {
      const cLo = isHumMain ? 40 : tComfLo, cHi = isHumMain ? 60 : tComfHi;
      const top = Math.max(padT, Math.min(padT + plotH, yOf(cHi, b1)));
      const bot = Math.max(padT, Math.min(padT + plotH, yOf(cLo, b1)));
      return bot > top + 2 ? `<rect x="${padL}" y="${top.toFixed(1)}" width="${plotW}" height="${(bot - top).toFixed(1)}" fill="rgba(16,185,129,0.08)" rx="2"/>` : "";
    })();

    const axisHeaders = isBoth
      ? `<text x="${padL}" y="11" text-anchor="start" font-size="10" font-weight="600" class="ht-ax-t">${esc(`${isZh ? "温度" : "Temp"}(${tempUnit})`)}</text><text x="${W - padR}" y="11" text-anchor="end" font-size="10" font-weight="600" class="ht-ax-h">${esc(`${isZh ? "湿度" : "Hum"}(${humUnit})`)}</text>`
      : "";

    const gridLines = [0, 0.5, 1].map((f) => {
      const y = padT + f * plotH;
      const v = b1.hi - f * (b1.hi - b1.lo);
      const lTxt = `${(isHumMain || (isPollutant && activeAq.isInt)) ? Math.round(v) : v.toFixed(1)}${esc(activeUnit)}`;
      const lAttr = isBoth ? `class="ht-ax-t" fill-opacity="0.9"` : `fill="currentColor" fill-opacity="0.55"`;
      let rLbl = "";
      if (isBoth) {
        const v2 = b2.hi - f * (b2.hi - b2.lo);
        rLbl = `<text x="${W - padR + 5}" y="${(y + 3.5).toFixed(1)}" text-anchor="start" font-size="9.5" class="ht-ax-h" fill-opacity="0.9">${Math.round(v2)}${esc(humUnit)}</text>`;
      }
      return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="currentColor" stroke-opacity="0.1" stroke-dasharray="3 3"/><text x="${padL - 5}" y="${(y + 3.5).toFixed(1)}" text-anchor="end" font-size="9.5" ${lAttr}>${lTxt}</text>${rLbl}`;
    }).join("");

    const c1 = activePts.map((p) => ({ x: xOf(p.ts), y: yOf(p.val, b1), p }));
    const path1 = _smoothSvgPath(c1);
    const area1 = c1.length >= 2 ? `${path1} L ${c1[c1.length - 1].x.toFixed(1)} ${(padT + plotH).toFixed(1)} L ${c1[0].x.toFixed(1)} ${(padT + plotH).toFixed(1)} Z` : "";

    let ribbon = "";
    if (range !== "24h" && c1.length >= 2 && activePts.some((p) => p.min != null && p.max != null)) {
      const topLine = c1.map((c) => `${c.x.toFixed(1)},${yOf(c.p.max ?? c.p.val, b1).toFixed(1)}`).join(" ");
      const botLine = [...c1].reverse().map((c) => `${c.x.toFixed(1)},${yOf(c.p.min ?? c.p.val, b1).toFixed(1)}`).join(" ");
      ribbon = `<polygon points="${topLine} ${botLine}" fill="${mainColor}" fill-opacity="0.12"/>`;
    }

    let secSvg = "";
    const c2 = isBoth ? hPts.map((p) => ({ x: xOf(p.ts), y: yOf(p.val, b2), p })) : [];
    const overlapSingle = isBoth && c1.length === 1 && c2.length === 1 && Math.abs(c1[0].y - c2[0].y) <= 4;
    if (c2.length >= 2) {
      secSvg = `<path d="${_smoothSvgPath(c2)}" fill="none" stroke="${secColor}" stroke-width="2" stroke-linecap="round" stroke-dasharray="5 3"/>`;
    } else if (c2.length === 1) {
      const secGuide = (!c1.length || Math.abs(c2[0].y - c1[0].y) > 4)
        ? `<line x1="${padL}" y1="${c2[0].y.toFixed(1)}" x2="${W - padR}" y2="${c2[0].y.toFixed(1)}" stroke="${secColor}" stroke-opacity="0.32" stroke-dasharray="4 4" stroke-width="1.5"/>`
        : "";
      const c2x = overlapSingle ? c2[0].x + 5 : c2[0].x;
      secSvg = `${secGuide}<circle cx="${c2x.toFixed(1)}" cy="${c2[0].y.toFixed(1)}" r="${overlapSingle ? "4.5" : "3.5"}" fill="${secColor}"${overlapSingle ? ' stroke="#fff" stroke-width="1.4"' : ""}/>`;
    }

    const tickFracs = singleTs ? [0.5] : [0, 0.5, 1];
    const xTicks = tickFracs.map((f) => {
      const ts = singleTs ? minTs : minTs + f * (maxTs - minTs);
      const anchor = f === 0 ? "start" : (f === 1 ? "end" : "middle");
      const tx = f === 0 ? padL : (f === 1 ? W - padR : padL + f * plotW);
      return `<text x="${tx.toFixed(1)}" y="${H - 5}" text-anchor="${anchor}" font-size="10" fill="currentColor" fill-opacity="0.55">${esc(_fmtHtTick(ts, range))}</text>`;
    }).join("");

    const scrubPts = c1.map((c) => {
      let near2 = null;
      if (c2.length) {
        let bestD = Infinity;
        for (const cand of c2) {
          const d = Math.abs(cand.p.ts - c.p.ts);
          if (d < bestD) { bestD = d; near2 = cand; }
        }
      }
      const tStr = _fmtHtTick(c.p.ts, range);
      const lbl = isBoth && near2
        ? `${tStr} · ${c.p.val.toFixed(1)}${tempUnit} / ${fmtHum(near2.p.val)}${humUnit}`
        : `${tStr} · ${fmtActive(c.p.val)}${activeUnit}${c.p.min != null && c.p.max != null && range !== "24h" ? ` (${fmtActive(c.p.min)}–${fmtActive(c.p.max)})` : ""}`;
      return { x: Number(c.x.toFixed(1)), y1: Number(c.y.toFixed(1)), y2: near2 ? Number(near2.y.toFixed(1)) : null, label: lbl };
    });

    const ttlId = `uh-ht-ttl-${String(dev.did || "").replace(/[^a-zA-Z0-9_-]/g, "_")}`;
    const singleNote = singleTs ? `<p class="ht-note">${esc(isZh ? "当前仅 1 条记录，待下次数值变化后自动连成曲线" : "Only 1 data point so far; a line will appear after the next reading.")}</p>` : "";
    const c1x = overlapSingle ? c1[0].x - 5 : (c1.length === 1 ? c1[0].x : 0);
    chartBody = `<div class="ht-svg-wrap" data-pts="${esc(JSON.stringify(scrubPts))}">
      <div class="ht-tooltip" hidden></div>
      <svg class="ht-svg" role="img" viewBox="0 0 ${W} ${H}" aria-labelledby="${ttlId}">
        <title id="${ttlId}">${esc(`${dev.name || dev.did} ${isZh ? "历史趋势" : "History"}`)}</title>
        <defs><linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="${mainColor}" stop-opacity="0.24"/><stop offset="100%" stop-color="${mainColor}" stop-opacity="0.01"/></linearGradient></defs>
        ${!isBoth ? cBand : ""}
        ${axisHeaders}${gridLines}${ribbon}
        ${area1 ? `<path d="${area1}" fill="url(#${gradId})"/>` : ""}
        ${c1.length >= 2 ? `<path d="${path1}" fill="none" stroke="${mainColor}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>` : ""}
        ${c1.length === 1 ? `<line x1="${padL}" y1="${c1[0].y.toFixed(1)}" x2="${W - padR}" y2="${c1[0].y.toFixed(1)}" stroke="${mainColor}" stroke-opacity="0.32" stroke-dasharray="4 4" stroke-width="1.5"/><circle cx="${c1x.toFixed(1)}" cy="${c1[0].y.toFixed(1)}" r="${overlapSingle ? "4.5" : "4"}" fill="${mainColor}"${overlapSingle ? ' stroke="#fff" stroke-width="1.4"' : ""}/>` : ""}
        ${secSvg}
        <line data-ht-cross x1="0" y1="${padT}" x2="0" y2="${padT + plotH}" stroke="currentColor" stroke-opacity="0.28" stroke-dasharray="2 2" hidden/>
        <circle data-ht-dot1 cx="0" cy="0" r="4" fill="${mainColor}" stroke="#fff" stroke-width="1.5" hidden/>
        <circle data-ht-dot2 cx="0" cy="0" r="3.5" fill="${secColor}" stroke="#fff" stroke-width="1.5" hidden/>
        ${xTicks}
      </svg>
    </div>${singleNote}`;
  }

  const primaryMoreEid = (activeAq?.ent?.entity_id) || (metric === "hum" && humEnt?.entity_id) || tempEnt?.entity_id || humEnt?.entity_id || "";
  return `<section class="ht-chart-card">
    <div class="ht-chart-hd">${metricTabs}<div style="display:flex;align-items:center;gap:6px">${rangeTabs}${primaryMoreEid ? `<button type="button" class="icb" data-a="lazy" data-mod="device" data-fn="more_info" data-eid="${esc(primaryMoreEid)}" title="${esc(s.ha_more)}" aria-label="${esc(s.ha_more)}">${icon("information-outline", 14)}</button>` : ""}</div></div>
    ${statsHtml}
    ${chartBody}
  </section>`;
}

function renderTempHumiditySection(dev, sensEnts, panel, draft, s, esc, icon, isZh) {
  const { tempEnt, humEnt, batEnt } = _extractHtEntities(sensEnts);
  const usedEnts = new Set([tempEnt, humEnt].filter(Boolean));
  const readNum = (e) => {
    if (!e) return { valid: false, num: null, unit: "", ts: null };
    const ss = entState(panel, e), sa = ss.attributes || {};
    const raw = hasValState(ss.state) ? ss.state : (e.cur_val != null ? String(e.cur_val) : "");
    const num = hasValState(raw) && !isNaN(Number(raw)) ? Number(raw) : null;
    const unit = fmtUnit(sa.unit_of_measurement || e.unit || (e === tempEnt ? "°C" : "%"), isZh);
    const tsRaw = ss.last_updated || ss.last_changed || "";
    const ts = tsRaw ? Date.parse(tsRaw) : null;
    return { valid: num != null, num, unit, ts: Number.isFinite(ts) ? ts : null };
  };
  const tInfo = readNum(tempEnt), hInfo = readNum(humEnt), bInfo = readNum(batEnt);
  const range = ["24h", "7d", "30d"].includes(draft.ht_range) ? draft.ht_range : "24h";
  const metric = ["temp", "hum", "both"].includes(draft.ht_metric) ? draft.ht_metric : (tempEnt && humEnt ? "both" : (tempEnt ? "temp" : "hum"));
  const hist = _ensureHtHistory(panel, dev.did, tempEnt?.entity_id || "", humEnt?.entity_id || "", range);
  const tDelta = tempEnt?.entity_id ? _computeTrendDelta(hist.series[tempEnt.entity_id], range, 0.2) : null;
  const hDelta = humEnt?.entity_id ? _computeTrendDelta(hist.series[humEnt.entity_id], range, 1.0) : null;

  const comfort = _evalComfortComposite(tInfo.num, hInfo.num, isZh, tInfo.unit);
  const latestTs = Math.max(tInfo.ts || 0, hInfo.ts || 0);
  const relTs = latestTs > 0 ? _fmtHtRelTime(latestTs, isZh) : "";
  const batCls = !bInfo.valid ? "muted" : (bInfo.num <= 15 ? "err" : (bInfo.num <= 30 ? "warn" : ""));
  const batHtml = batEnt
    ? `<button type="button" class="pill ${batCls} num" data-a="lazy" data-mod="device" data-fn="more_info" data-eid="${esc(batEnt.entity_id)}" title="${esc(s.ha_more)}">${icon("battery-60", 13)}${bInfo.valid ? `${Math.round(bInfo.num)}%` : "–"}</button>`
    : "";

  const colHtml = (e, info, kind, delta) => {
    if (!e) return "";
    const isT = kind === "temp";
    const ev = info.valid ? _aqEvalMetric(kind, info.num, info.unit, null, isZh) : null;
    const valStr = info.valid ? fmtStep(info.num, isT ? 0.1 : 1) : "–";
    const colC = isT ? "#f97316" : "#0ea5e9";
    const sel = !tempEnt || !humEnt ? false : metric === kind;
    return `<button type="button" class="ht-hero-col" style="--ht-col-c:${colC}" aria-pressed="${sel}" data-a="lazy" data-mod="device" data-fn="ht_metric" data-val="${kind}">
      <div class="ht-kpi-hd">${icon(isT ? "thermometer" : "water-percent", 15)}<span>${esc(isT ? (isZh ? "温度" : "Temperature") : (isZh ? "湿度" : "Humidity"))}</span><span class="sp"></span>${ev ? `<span class="pill ${ev.tier === 0 ? "ok" : (ev.tier >= 2 ? "warn" : "pri")}">${esc(ev.lbl)}</span>` : ""}</div>
      <div class="ht-kpi-val num"><span>${esc(valStr)}</span><small>${esc(info.unit)}</small></div>
      <div class="ht-kpi-foot">${_htTrendBadge(delta, info.unit, isZh, esc)}${!delta ? `<span class="muted" style="font-size:11.5px">${esc(cleanEntName(e, isZh, dev.name))}</span>` : ""}</div>
    </button>`;
  };

  const single = !(tempEnt && humEnt);
  const heroHtml = `<section class="ht-stage" style="--ht-c:${comfort.color}">
    <div class="ht-top">
      <div class="ht-comfort">${icon(tempEnt ? "thermometer" : "water-percent", 14)}<span>${esc(comfort.label)}</span><span style="font-weight:400;opacity:.85">· ${esc(comfort.adv)}</span></div>
      <div class="ht-meta-r">${batHtml}${relTs ? `<span>${esc(relTs)}</span>` : ""}</div>
    </div>
    <div class="ht-hero-pair ${single ? "single" : ""}">
      ${colHtml(tempEnt, tInfo, "temp", tDelta)}
      ${colHtml(humEnt, hInfo, "hum", hDelta)}
    </div>
  </section>`;

  const chartHtml = _renderHtChartCard(dev, tempEnt, humEnt, panel, draft, s, esc, icon, isZh);
  return { html: `${heroHtml}${chartHtml}`, usedEnts };
}

const _STATELESS_CTL_PLATFORMS = new Set(["button", "scene", "remote", "notify"]);
const _LOG_SKIP_DCS = new Set([
  "temperature", "humidity", "power", "energy", "voltage", "current",
  "illuminance", "battery", "signal_strength", "pm25", "pm10",
  "carbon_dioxide", "volatile_organic_compounds", "atmospheric_pressure",
  "data_rate", "data_size", "duration",
]);
const _LOG_CACHE = new Map();
const _LOG_INFLIGHT = new Map();
const _LOG_MAX = 32;
const _LOG_TTL_MS = 30_000;

function _logCacheSet(key, val) {
  if (_LOG_CACHE.has(key)) _LOG_CACHE.delete(key);
  else if (_LOG_CACHE.size >= _LOG_MAX) _LOG_CACHE.delete(_LOG_CACHE.keys().next().value);
  _LOG_CACHE.set(key, val);
}

function _clearDevLogCache(did) {
  if (!did) return;
  const pfx = `${did}:`;
  for (const k of [..._LOG_CACHE.keys()]) if (k.startsWith(pfx)) _LOG_CACHE.delete(k);
}

const _CLIP_CACHE = new Map();
const _CLIP_INFLIGHT = new Map();
const _CLIP_TTL_MS = 30_000;

function _clipCacheKey(did) {
  return `${did}@v${getClipCacheVersion()}`;
}

function _setDevClipsCache(did, clips, device) {
  const key = _clipCacheKey(did);
  if (_CLIP_CACHE.has(key)) _CLIP_CACHE.delete(key);
  else if (_CLIP_CACHE.size >= _LOG_MAX) _CLIP_CACHE.delete(_CLIP_CACHE.keys().next().value);
  _CLIP_CACHE.set(key, { at: Date.now(), clips: Array.isArray(clips) ? clips : [], device: device || null });
}

function _resolveArchiveCam(dev, panel) {
  if (!dev) return { did: "", eid: "" };
  const ecoArc = panel?._s?.eco?.video?.archive;
  const hasEligible = Boolean(ecoArc && Array.isArray(ecoArc.eligible_devices));
  const eligible = hasEligible ? ecoArc.eligible_devices : [];
  const lockEid = String(dev.lock_camera_eid || "").trim();
  const camEnt = (dev.entities || []).find((e) => !e.disabled && e.platform === "camera" && e.entity_id) || null;
  const isDisallowed = (dObj) => {
    if (!dObj) return true;
    const dId = String(dObj.did || "").trim();
    const proto = String(dObj.protocol || "").toLowerCase();
    const mdl = String(dObj.model || "").toLowerCase();
    if (!dId || dObj.ha_entity_card || dObj.bridged_ha) return true;
    if (["ha_entity", "esphome", "haier", "haier_lan", "homeconnect", "zhonghong", "sgcc", "zigbee", "matter", "hap", "homekit"].includes(proto)) return true;
    if (/^(lumi\.|aqara|tp-link|tplink|tl-|tapo|ezviz|hikvision|dahua|reolink|imou)/i.test(mdl)) return true;
    if (/^(blt\.|ir\.|group\.|ha:|esphome:)/i.test(dId)) return true;
    return false;
  };
  if (lockEid) {
    const hit = eligible.find((x) => x.entity_id === lockEid);
    if (hit?.did) return { did: hit.did, eid: lockEid };
    if (hasEligible) return { did: "", eid: "" };
    const matchedDev = (panel?._s?.devices || []).find((d2) => d2 && d2.did !== dev.did && (d2.entities || []).some((e) => e.entity_id === lockEid));
    if (matchedDev && !isDisallowed(matchedDev)) {
      return { did: matchedDev.did, eid: lockEid };
    }
    return { did: "", eid: "" };
  }
  const devDid = String(dev.did || "").trim();
  if (!devDid) return { did: "", eid: "" };
  const hitByDid = eligible.find((x) => x.did === devDid || (camEnt && x.entity_id === camEnt.entity_id));
  if (hitByDid?.did) return { did: hitByDid.did, eid: camEnt?.entity_id || hitByDid.entity_id || "" };
  if (hasEligible) return { did: "", eid: "" };
  const camAttrs = camEnt ? (panel?._hass?.states?.[camEnt.entity_id]?.attributes || null) : null;
  if (camAttrs && (camAttrs.video_mode === "xiaomi_p2p_webrtc" || camAttrs.last_clip_media_source_id)) {
    return { did: devDid, eid: camEnt.entity_id };
  }
  if (isDisallowed(dev)) return { did: "", eid: "" };
  const looksCam = Boolean(camEnt || /cateye|doorbell|camera/i.test(`${dev.category || ""} ${dev.model || ""}`));
  if (looksCam && !dev.lock_camera_eid) {
    return { did: devDid, eid: camEnt?.entity_id || "" };
  }
  return { did: "", eid: "" };
}

function _ensureDevClips(panel, did, openDid) {
  if (!panel || typeof panel._ws !== "function" || !did) return { status: "empty", clips: [], device: null };
  const key = _clipCacheKey(did);
  const cached = _CLIP_CACHE.get(key);
  const cacheFresh = Boolean(cached && areClipUrlsFresh(cached.clips));
  if (cached && cacheFresh && (Date.now() - cached.at) < _CLIP_TTL_MS) {
    return { status: "ready", clips: cached.clips, device: cached.device };
  }
  if (_CLIP_INFLIGHT.has(key)) {
    return { status: cacheFresh ? "ready" : "loading", clips: cacheFresh ? cached.clips : [], device: cached ? cached.device : null };
  }
  const p = (async () => {
    const res = await panel._ws("unihome/ecosystem_action", {
      protocol: "video",
      action: "archive_list",
      config: { filter_did: did, limit: 24 },
    });
    _setDevClipsCache(did, res?.clips || [], res?.device || null);
  })().catch(() => {
    _setDevClipsCache(did, [], null);
  }).finally(() => {
    _CLIP_INFLIGHT.delete(key);
    if (panel?._s?.devDid === openDid) {
      if (typeof panel._renderDlg === "function") panel._renderDlg();
      else if (typeof panel._render === "function") panel._render(1);
    }
  });
  _CLIP_INFLIGHT.set(key, p);
  return { status: "loading", clips: cacheFresh ? cached.clips : [], device: cached ? cached.device : null };
}

function _renderDeviceClipsCard(dev, arcCam, panel, draft, s, esc, icon, isZh) {
  if (!arcCam || !arcCam.did) return "";
  const did = arcCam.did;
  const st = _ensureDevClips(panel, did, dev.did);
  const devInfo = st.device;
  if (devInfo && devInfo.eligible === false && (!st.clips || !st.clips.length)) return "";
  const clips = Array.isArray(st.clips) ? st.clips : [];
  const isDevEnabled = !!(devInfo ? (devInfo.enabled && devInfo.selected) : false);
  const busy = panel._busy;
  const syncBusy = !!(busy && (busy.has(`clip:${did}:sync`) || busy.has(`clip:${did}:del`)));
  const showAll = !!draft.clip_all;
  const visible = showAll ? clips : clips.slice(0, 6);
  const playUrl = draft.dev_clip_did === did && isClipUrlFresh(draft.dev_clip_playing) ? safeClipUrl(draft.dev_clip_playing) : "";
  const playPoster = draft.dev_clip_did === did && isClipUrlFresh(draft.dev_clip_poster) ? safeClipUrl(draft.dev_clip_poster) : "";
  const delConfirm = String(draft.dev_clip_del_confirm || "");

  const hdr = `<div class="ios-row"><div class="ios-row-top" style="flex-wrap:wrap;gap:8px">
    <div style="display:flex;align-items:center;gap:8px;min-inline-size:0">
      <span class="pill ${isDevEnabled ? "ok" : ""}">${esc(isDevEnabled ? (isZh ? "已开启归档" : "Archiving") : (isZh ? "未开启归档" : "Off"))}</span>
      <span class="muted" style="font-size:12px">${esc(isZh ? `${devInfo ? Number(devInfo.clip_count || clips.length) : clips.length} 条${devInfo && devInfo.total_bytes ? ` · ${fmtClipBytes(devInfo.total_bytes)}` : ""}` : `${devInfo ? Number(devInfo.clip_count || clips.length) : clips.length} clip(s)`)}</span>
    </div>
    <span class="f1"></span>
    ${(!devInfo || devInfo.eligible !== false) ? `<label class="tog-row" style="margin:0"><input type="checkbox" role="switch" class="sw" data-ch="dev_ctl" data-mode="dev_arc_toggle" data-did="${esc(did)}"${isDevEnabled ? " checked" : ""}><span>${esc(isZh ? "自动保存" : "Auto-Save")}</span></label>` : ""}
    <div class="acts">
      <button type="button" class="btn sm pri" data-a="lazy" data-mod="device" data-fn="dev_clip_sync" data-did="${esc(did)}" ${syncBusy ? "disabled" : ""}>${icon("refresh", 14, syncBusy ? "spin" : "")}${esc(isZh ? "立即拉取" : "Sync")}</button>
      <button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="dev_clip_refresh" data-did="${esc(did)}" ${st.status === "loading" ? "disabled" : ""}>${icon("refresh", 14, st.status === "loading" ? "spin" : "")}${esc(isZh ? "刷新" : "Refresh")}</button>
      <button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="go_cam_archive" data-did="${esc(did)}">${icon("tune", 14)}${esc(isZh ? "全部录像" : "Archive")}</button>
    </div>
  </div></div>`;

  const player = playUrl
    ? `<div class="dev-clip-player">
        <div class="kv mb8" style="display:flex;align-items:center;justify-content:space-between;gap:8px">
          <span>${icon("play", 15)} <b>${esc(draft.dev_clip_title || (isZh ? "本地录像回放" : "Clip Playback"))}</b></span>
          <span class="acts">
            <a class="btn sm" href="${esc(playUrl)}" download>${icon("arrow-down", 14)}${esc(isZh ? "下载" : "Save")}</a>
            <button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="dev_clip_stop">${icon("close", 14)}${esc(isZh ? "关闭" : "Close")}</button>
          </span>
        </div>
        <video controls playsinline preload="metadata"${playPoster ? ` poster="${esc(playPoster)}"` : ""} src="${esc(playUrl)}"></video>
      </div>`
    : "";

  let body = "";
  if (st.status === "loading" && !clips.length) {
    body = `<div class="ios-row"><span class="muted" style="font-size:12.5px">${esc(isZh ? "正在加载该设备的事件录像…" : "Loading event clips…")}</span></div>`;
  } else if (!clips.length) {
    body = `<div class="ios-row"><span class="muted" style="font-size:12.5px">${esc(isZh ? "暂无已归档事件录像，开启「自动保存」或点击「立即拉取」即可保存到本地。" : "No archived clips for this device yet.")}</span></div>`;
  } else {
    body = `<div class="dev-clip-list">${visible.map((c) => {
      const u = safeClipUrl(c.url);
      const tu = isClipUrlFresh(c.thumb_url) ? safeClipUrl(c.thumb_url) : "";
      const evLabel = fmtClipEventType(c.event_type, isZh);
      const durLabel = fmtClipDuration(c.duration_s, isZh);
      const title = `${fmtClipTime(c.create_time_ms)} · ${evLabel}`;
      const meta = `${durLabel ? `${durLabel} · ` : ""}${fmtClipBytes(c.size_bytes)}`;
      const cKey = `${c.did}:${c.filename}`;
      const armed = delConfirm === cKey;
      return `<div class="dev-clip-row">
        ${tu ? `<img class="dev-clip-thumb" loading="lazy" width="96" height="54" src="${esc(tu)}" alt="${esc(evLabel)}">` : ""}
        <div class="ios-info"><b>${esc(title)}</b><small>${esc(meta)}</small></div>
        <div class="acts">
          ${u ? `<button type="button" class="btn sm pri" data-a="lazy" data-mod="device" data-fn="dev_clip_play" data-did="${esc(did)}" data-url="${esc(u)}" data-poster="${esc(tu)}" data-title="${esc(title)}">${icon("play", 14)}${esc(isZh ? "播放" : "Play")}</button>` : ""}
          ${u ? `<a class="btn sm" href="${esc(u)}" download="${esc(c.filename || "clip.mp4")}">${icon("arrow-down", 14)}${esc(isZh ? "下载" : "Save")}</a>` : ""}
          ${armed
            ? `<button type="button" class="btn sm err" data-a="lazy" data-mod="device" data-fn="dev_clip_del" data-did="${esc(c.did)}" data-filename="${esc(c.filename)}" data-filter-did="${esc(did)}">${icon("delete-outline", 14)}${esc(isZh ? "确认删除" : "Confirm")}</button>`
            : `<button type="button" class="btn sm danger-ghost" data-a="lazy" data-mod="device" data-fn="dev_clip_del_arm" data-did="${esc(c.did)}" data-filename="${esc(c.filename)}">${icon("delete-outline", 14)}${esc(isZh ? "删除" : "Delete")}</button>`}
        </div>
      </div>`;
    }).join("")}${clips.length > 6 ? `<button type="button" class="btn sm" style="justify-self:start" data-a="lazy" data-mod="device" data-fn="dev_clip_more">${esc(showAll ? (isZh ? "收起" : "Show Less") : (isZh ? `显示全部 ${clips.length} 条` : `Show All (${clips.length})`))}</button>` : ""}</div>`;
  }
  return iosGroup(icon("play", 15), isZh ? "事件录像" : "Event Clips", `${hdr}${player}${body}`);
}

function _fmtControlStatusMeta(dev, e, panel, s, isZh) {
  const ss = entState(panel, e);
  const sa = ss.attributes || {};
  const raw = ss.state !== "unknown" && ss.state !== "unavailable"
    ? ss.state
    : (e.cur_val != null ? String(e.cur_val) : ss.state);
  const rawLow = String(raw ?? "").trim().toLowerCase();
  const isUnavail = rawLow === "unavailable" || rawLow === "unknown" || rawLow === "";
  const pf = e.platform;
  let stateText;
  if (pf === "switch" || pf === "light" || pf === "fan" || pf === "humidifier") {
    stateText = rawLow === "on" ? s.power_on : (rawLow === "off" ? s.power_off : fmtState(raw, isZh, e.option_labels || null, panel, e.entity_id));
  } else if (pf === "climate") {
    stateText = rawLow === "off" ? s.power_off : fmtHvacMode(raw, isZh);
  } else if (pf === "water_heater") {
    stateText = rawLow === "off" ? s.power_off : fmtWhMode(raw, isZh);
  } else if (pf === "cover") {
    if (sa.assumed_state) {
      stateText = rawLow === "open"
        ? (isZh ? "估算·开" : "Est. open")
        : (rawLow === "closed" ? (isZh ? "估算·关" : "Est. closed") : (isZh ? "估算" : "Assumed"));
    } else if (!hasValState(raw)) {
      stateText = isZh ? "未确认" : "Unconfirmed";
    } else {
      stateText = rawLow === "open" ? (isZh ? "已打开" : "Open") : (rawLow === "closed" ? (isZh ? "已关闭" : "Closed") : fmtState(raw, isZh, e.option_labels || null, panel, e.entity_id));
    }
  } else if (pf === "lock") {
    stateText = rawLow === "locked" ? (isZh ? "已上锁" : "Locked") : (rawLow === "unlocked" ? (isZh ? "已解锁" : "Unlocked") : fmtState(raw, isZh, e.option_labels || null, panel, e.entity_id));
  } else {
    stateText = fmtState(raw, isZh, e.option_labels || null, panel, e.entity_id);
    const rawUnit = sa.unit_of_measurement || e.unit || "";
    const u = hasValState(raw) ? fmtUnit(rawUnit, isZh) : "";
    if (u && !String(stateText).trim().endsWith(u)) stateText = `${stateText} ${u}`;
  }

  const isOn = !isUnavail && !(pf === "cover" && sa.assumed_state) && (
    pf === "climate" || pf === "water_heater"
      ? rawLow !== "off"
      : (pf === "lock" ? rawLow === "unlocked" : ACTIVE_ST.has(rawLow))
  );
  let pillCls = "";
  if (rawLow === "unavailable" || rawLow === "triggered") pillCls = "err";
  else if (pf === "lock") pillCls = rawLow === "locked" ? "ok" : (rawLow === "unlocked" ? "warn" : "");
  else if (isOn) pillCls = "ok";

  const metaParts = [];
  if (pf === "light" && rawLow === "on") {
    if (sa.brightness != null && Number.isFinite(Number(sa.brightness))) {
      metaParts.push(`${Math.max(1, Math.min(100, Math.round((Number(sa.brightness) / 255) * 100)))}%`);
    }
    if (sa.color_temp_kelvin != null && Number.isFinite(Number(sa.color_temp_kelvin))) {
      metaParts.push(`${Math.round(Number(sa.color_temp_kelvin))}K`);
    }
    if (sa.effect && String(sa.effect).toLowerCase() !== "none") {
      metaParts.push(fmtState(sa.effect, isZh, null, panel, e.entity_id));
    }
  } else if (pf === "climate") {
    if (rawLow !== "off" && sa.temperature != null && Number.isFinite(Number(sa.temperature))) {
      metaParts.push(`${isZh ? "目标" : "Target"} ${sa.temperature}°C`);
    }
    if (sa.current_temperature != null && Number.isFinite(Number(sa.current_temperature))) {
      metaParts.push(`${isZh ? "室温" : "Indoor"} ${sa.current_temperature}°C`);
    }
    if (rawLow !== "off" && sa.fan_mode) metaParts.push(fmtFanMode(sa.fan_mode, isZh, panel, e.entity_id));
  } else if (pf === "water_heater") {
    if (rawLow !== "off" && sa.temperature != null && Number.isFinite(Number(sa.temperature))) {
      metaParts.push(`${isZh ? "目标" : "Target"} ${sa.temperature}°C`);
    }
    if (sa.current_temperature != null && Number.isFinite(Number(sa.current_temperature))) {
      metaParts.push(`${isZh ? "水温" : "Water"} ${sa.current_temperature}°C`);
    }
  } else if (pf === "cover" && sa.current_position != null && Number.isFinite(Number(sa.current_position))) {
    metaParts.push(`${Math.round(Number(sa.current_position))}%`);
  } else if (pf === "fan" && rawLow === "on") {
    if (sa.percentage != null && Number.isFinite(Number(sa.percentage))) metaParts.push(`${Math.round(Number(sa.percentage))}%`);
    if (sa.preset_mode) metaParts.push(fmtPresetMode(sa.preset_mode, isZh, panel, e.entity_id));
  } else if (pf === "humidifier" && rawLow === "on") {
    if (sa.humidity != null && Number.isFinite(Number(sa.humidity))) metaParts.push(`${isZh ? "目标" : "Target"} ${Math.round(Number(sa.humidity))}%`);
    if (sa.current_humidity != null && Number.isFinite(Number(sa.current_humidity))) metaParts.push(`${isZh ? "当前" : "Now"} ${Math.round(Number(sa.current_humidity))}%`);
  } else if (pf === "media_player" && !["off", "unavailable", "unknown", ""].includes(rawLow)) {
    if (sa.volume_level != null && Number.isFinite(Number(sa.volume_level))) {
      metaParts.push(`${s.volume} ${Math.round(Number(sa.volume_level) * 100)}%`);
    }
  }

  if (dev && (dev.protocol === "light_group" || (Array.isArray(dev.light_group_entities) && dev.light_group_entities.length)) && Array.isArray(dev.light_group_entities)) {
    const hs = panel?._hass?.states || {};
    let onCnt = 0;
    for (const mid of dev.light_group_entities) {
      if (String(hs[mid]?.state || "").toLowerCase() === "on") onCnt++;
    }
    metaParts.push(`${onCnt}/${dev.light_group_entities.length} ${isZh ? "成员开启" : "members on"}`);
  }

  const tsRaw = ss.last_changed || ss.last_updated || "";
  const changedStr = tsRaw ? fmtEventTime(tsRaw, isZh) : "";
  const fullTs = tsRaw ? fmtLocalFullTime(tsRaw) : "";
  return { raw, stateText, isOn, pillCls, metaParts, tsRaw, changedStr, fullTs };
}

function _renderControlStatusSection(dev, statusEnts, panel, s, esc, icon, isZh) {
  if (!statusEnts.length) return "";
  const rows = statusEnts.map((e) => {
    const info = _fmtControlStatusMeta(dev, e, panel, s, isZh);
    const subBits = info.metaParts.map((m) => `<span>${esc(m)}</span>`);
    if (info.changedStr) {
      subBits.push(`<time datetime="${esc(info.tsRaw)}"${info.fullTs ? ` title="${esc(info.fullTs)}"` : ""}>${esc(s.changed_at)} ${esc(info.changedStr)}</time>`);
    }
    return `<div class="ios-row"><div class="ios-row-top">
      <div class="ios-ic ${info.isOn ? "on" : ""}">${icon(entIcon(e), 16)}</div>
      <div class="ios-info"><b title="${esc(e.name || e.entity_id || "")}">${esc(cleanEntName(e, isZh, dev.name))}</b>${subBits.length ? `<small>${subBits.join("<span>·</span>")}</small>` : ""}</div>
      <span class="pill ${info.pillCls}"><span class="dot" aria-hidden="true"></span>${esc(info.stateText)}</span>
      ${haInfoBtn(e, esc, icon, s)}
    </div></div>`;
  });

  if (Array.isArray(dev?.light_group_entities) && dev.light_group_entities.length) {
    const hs = panel?._hass?.states || {};
    for (const rawEid of dev.light_group_entities) {
      const eid = String(rawEid || "").trim();
      if (!eid) continue;
      const st = hs[eid] || hs[eid.toLowerCase()] || { state: "unknown", attributes: {} };
      const ref = resolveLightGroupMember(panel, eid);
      const lbl = _formatMemberLabel(ref, st, eid, isZh);
      const low = String(st.state || "unknown").toLowerCase();
      const on = low === "on";
      const unavail = low === "unavailable" || low === "unknown";
      const stTxt = on ? s.power_on : (low === "off" ? s.power_off : fmtState(low, isZh, null, panel, eid));
      const pCls = on ? "ok" : (low === "unavailable" ? "err" : "");
      const tsRaw = st.last_changed || st.last_updated || "";
      const changedStr = tsRaw ? fmtEventTime(tsRaw, isZh) : "";
      const fullTs = tsRaw ? fmtLocalFullTime(tsRaw) : "";
      const ic = eid.startsWith("light.") ? "lightbulb-outline" : "toggle-switch";
      rows.push(`<div class="ios-row"><div class="ios-row-top">
        <div class="ios-ic ${on ? "on" : ""}">${icon(ic, 15)}</div>
        <div class="ios-info"><b title="${esc(eid)}">${esc(lbl)}</b><small><code>${esc(eid)}</code>${changedStr ? `<span>·</span><time datetime="${esc(tsRaw)}"${fullTs ? ` title="${esc(fullTs)}"` : ""}>${esc(s.changed_at)} ${esc(changedStr)}</time>` : ""}</small></div>
        <span class="pill ${pCls}${unavail ? "" : ""}"><span class="dot" aria-hidden="true"></span>${esc(stTxt)}</span>
      </div></div>`);
    }
  }
  return iosGroup(icon("toggle-switch", 15), esc(s.cur_state_title), rows.join(""));
}

function _collectDeviceLogEntities(dev, ctlEnts, sensEnts) {
  const eids = [];
  const byEid = new Map();
  const addEnt = (e) => {
    const eid = String(e?.entity_id || "").trim();
    if (!eid || e.disabled || byEid.has(eid) || eids.length >= 24) return;
    byEid.set(eid, e);
    eids.push(eid);
  };
  for (const e of ctlEnts || []) {
    if (!["scene", "remote", "notify"].includes(e.platform)) addEnt(e);
  }
  for (const e of sensEnts || []) {
    if (e.platform === "binary_sensor" || e.platform === "event") {
      addEnt(e);
    } else if (e.platform === "sensor") {
      const dc = String(e.device_class || "").toLowerCase();
      if (isFaultEnt(e) || dc === "enum" || (!e.unit && !_LOG_SKIP_DCS.has(dc))) addEnt(e);
    }
  }
  if (Array.isArray(dev?.light_group_entities)) {
    for (const rawEid of dev.light_group_entities) {
      if (eids.length >= 12) break;
      const eid = String(rawEid || "").trim();
      if (eid && !byEid.has(eid)) {
        byEid.set(eid, { entity_id: eid, platform: eid.split(".")[0] || "light" });
        eids.push(eid);
      }
    }
  }
  return { eids, byEid };
}

function _parseLogTsMs(v) {
  if (typeof v === "number") {
    if (!Number.isFinite(v)) return null;
    return v < 1e12 ? v * 1000 : v;
  }
  if (typeof v === "string" && v.trim()) {
    const n = Number(v);
    if (Number.isFinite(n)) return n < 1e12 ? n * 1000 : n;
    const ms = Date.parse(v);
    return Number.isFinite(ms) ? ms : null;
  }
  return null;
}

function _normLogbookRows(rawRows) {
  const list = [];
  for (const r of rawRows || []) {
    if (!r || typeof r !== "object") continue;
    const ts = _parseLogTsMs(r.when);
    if (ts == null) continue;
    const eid = String(r.entity_id || "").trim();
    if (!eid) continue;
    const evType = r.attributes?.event_type ? String(r.attributes.event_type) : "";
    const state = r.state != null ? String(r.state) : "";
    const msg = r.message != null ? String(r.message) : "";
    list.push({
      ts,
      entity_id: eid,
      state,
      event_type: evType,
      name: r.name ? String(r.name) : "",
      message: msg,
      context_name: r.context_name ? String(r.context_name) : "",
      context_entity_id: r.context_entity_id ? String(r.context_entity_id) : "",
      context_domain: r.context_domain ? String(r.context_domain) : "",
      context_service: r.context_service ? String(r.context_service) : "",
      context_user_id: r.context_user_id ? String(r.context_user_id) : "",
    });
  }
  list.sort((a, b) => b.ts - a.ts);
  const out = [];
  const seen = new Set();
  for (const item of list) {
    const k = `${Math.floor(item.ts / 1000)}|${item.entity_id}|${item.state}|${item.message}`;
    if (seen.has(k)) continue;
    seen.add(k);
    out.push(item);
    if (out.length >= 60) break;
  }
  return out;
}

function _normHistoryLogRows(rawObj) {
  const list = [];
  if (!rawObj || typeof rawObj !== "object" || Array.isArray(rawObj)) return list;
  for (const [eid, rows] of Object.entries(rawObj)) {
    let prev = null;
    for (const r of rows || []) {
      if (!r || typeof r !== "object") continue;
      const st = String(r.s !== undefined ? r.s : (r.state !== undefined ? r.state : "")).trim();
      if (!st) continue;
      const ts = _parseLogTsMs(r.lu !== undefined ? r.lu : (r.lc !== undefined ? r.lc : (r.last_changed || r.last_updated)));
      if (ts == null) continue;
      if (prev === st) continue;
      prev = st;
      list.push({ ts, entity_id: eid, state: st, event_type: "", name: "", message: "" });
    }
  }
  list.sort((a, b) => b.ts - a.ts);
  return list.slice(0, 60);
}

function _ensureDevLog(panel, did, eids, range) {
  if (!panel || typeof panel._ws !== "function" || !eids.length) return { status: "empty", items: [] };
  const key = `${did}:${range}:${eids.join(",")}`;
  const cached = _LOG_CACHE.get(key);
  if (cached && (Date.now() - cached.at) < _LOG_TTL_MS) {
    _LOG_CACHE.delete(key);
    _LOG_CACHE.set(key, cached);
    return { status: "ready", items: cached.items };
  }
  if (_LOG_INFLIGHT.has(key)) return { status: cached ? "ready" : "loading", items: cached ? cached.items : [] };

  const now = new Date();
  const msBack = range === "7d" ? 7 * 86400e3 : 24 * 3600e3;
  const startIso = new Date(now.getTime() - msBack).toISOString();
  const endIso = now.toISOString();

  const p = (async () => {
    let items = null;
    try {
      const lbRes = await panel._ws("logbook/get_events", {
        start_time: startIso,
        end_time: endIso,
        entity_ids: eids,
      });
      if (Array.isArray(lbRes)) items = _normLogbookRows(lbRes);
    } catch { /* Fall back to history WS if logbook is disabled or returns error. */ }
    if (items === null) {
      const histRes = await panel._ws("history/history_during_period", {
        start_time: startIso,
        end_time: endIso,
        entity_ids: eids,
        include_start_time_state: false,
        significant_changes_only: true,
        minimal_response: true,
        no_attributes: true,
      }).catch(() => ({}));
      items = _normHistoryLogRows(histRes);
    }
    _logCacheSet(key, { at: Date.now(), items });
  })().catch(() => {
    _logCacheSet(key, { at: Date.now() - (_LOG_TTL_MS - 10_000), items: [] });
  }).finally(() => {
    _LOG_INFLIGHT.delete(key);
    if (panel?._s?.devDid === did && (!panel?._s?.devTab || panel._s.devTab === "sensors")) {
      if (typeof panel._renderDlg === "function") panel._renderDlg();
      else if (typeof panel._render === "function") panel._render(1);
    }
  });
  _LOG_INFLIGHT.set(key, p);
  return { status: cached ? "ready" : "loading", items: cached ? cached.items : [] };
}

function _fmtLogEntry(item, byEid, dev, panel, s, isZh) {
  const eid = item.entity_id;
  const ent = byEid.get(eid) || null;
  const hs = panel?._hass?.states?.[eid];
  const label = ent
    ? cleanEntName(ent, isZh, dev?.name)
    : (hs?.attributes?.friendly_name || item.name || eid);
  const pf = ent?.platform || eid.split(".")[0] || "";
  const dc = String(ent?.device_class || hs?.attributes?.device_class || "").toLowerCase();
  const raw = String(item.state || "").trim();
  const low = raw.toLowerCase();

  let stateText = "";
  let tone = "";
  if (pf === "event") {
    stateText = item.event_type ? fmtEventType(item.event_type, isZh) : (item.message || (isIsoTimestamp(raw) ? (isZh ? "已触发" : "Triggered") : fmtState(raw, isZh)));
    tone = "ok";
  } else if (pf === "binary_sensor") {
    const isOn = low === "on";
    if (dc === "occupancy" || dc === "presence" || dc === "motion") {
      stateText = isOn ? (isZh ? "有人" : "Detected") : (low === "off" ? (isZh ? "无人" : "Clear") : fmtState(raw, isZh));
      tone = isOn ? "ok" : "";
    } else if (dc === "door" || dc === "window" || dc === "opening" || dc === "garage_door") {
      stateText = isOn ? (isZh ? "已打开" : "Open") : (low === "off" ? (isZh ? "已关闭" : "Closed") : fmtState(raw, isZh));
      tone = isOn ? "warn" : "";
    } else if (dc === "moisture") {
      stateText = isOn ? (isZh ? "漏水告警" : "Wet") : (low === "off" ? (isZh ? "正常" : "Dry") : fmtState(raw, isZh));
      tone = isOn ? "err" : "ok";
    } else if (dc === "smoke" || dc === "gas" || dc === "tamper" || dc === "problem") {
      stateText = isOn ? (isZh ? "告警" : "Alert") : (low === "off" ? (isZh ? "正常" : "Normal") : fmtState(raw, isZh));
      tone = isOn ? "err" : "ok";
    } else if (dc === "light") {
      stateText = isOn ? (isZh ? "有光" : "Light") : (low === "off" ? (isZh ? "无光" : "Dark") : fmtState(raw, isZh));
      tone = isOn ? "ok" : "";
    } else {
      stateText = isOn ? (isZh ? "触发" : "On") : (low === "off" ? (isZh ? "恢复" : "Off") : fmtState(raw, isZh));
      tone = isOn ? "ok" : "";
    }
  } else if (pf === "switch" || pf === "light" || pf === "fan" || pf === "humidifier") {
    stateText = low === "on" ? s.power_on : (low === "off" ? s.power_off : fmtState(raw, isZh, ent?.option_labels || null, panel, eid));
    tone = low === "on" ? "ok" : "";
  } else if (pf === "climate") {
    stateText = low === "off" ? s.power_off : fmtHvacMode(raw, isZh);
    tone = low !== "off" && low !== "unavailable" && low !== "unknown" ? "ok" : "";
  } else if (pf === "water_heater") {
    stateText = low === "off" ? s.power_off : fmtWhMode(raw, isZh);
    tone = low !== "off" && low !== "unavailable" && low !== "unknown" ? "ok" : "";
  } else if (pf === "cover") {
    stateText = low === "open" ? (isZh ? "已打开" : "Open") : (low === "closed" ? (isZh ? "已关闭" : "Closed") : fmtState(raw, isZh));
    tone = low === "open" || low === "opening" ? "ok" : "";
  } else if (pf === "lock") {
    stateText = low === "locked" ? (isZh ? "已上锁" : "Locked") : (low === "unlocked" ? (isZh ? "已解锁" : "Unlocked") : fmtState(raw, isZh));
    tone = low === "locked" ? "ok" : (low === "unlocked" ? "warn" : "");
  } else if (raw) {
    stateText = isIsoTimestamp(raw) ? fmtEventTime(raw, isZh) : fmtState(raw, isZh, ent?.option_labels || null, panel, eid);
  } else if (item.message) {
    stateText = item.message;
  }
  if (low === "unavailable") tone = "err";

  let source = "";
  if (item.context_name) {
    source = item.context_name;
  } else if (item.context_entity_id) {
    const ctxSt = panel?._hass?.states?.[item.context_entity_id];
    source = ctxSt?.attributes?.friendly_name || item.context_entity_id;
  } else if (item.context_domain && item.context_service) {
    source = `${item.context_domain}.${item.context_service}`;
  } else if (item.context_user_id) {
    source = isZh ? "HA 操作" : "HA action";
  }

  const dt = new Date(item.ts);
  const now = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  const sameDay = dt.getFullYear() === now.getFullYear() && dt.getMonth() === now.getMonth() && dt.getDate() === now.getDate();
  const timeTxt = sameDay
    ? `${pad(dt.getHours())}:${pad(dt.getMinutes())}:${pad(dt.getSeconds())}`
    : `${pad(dt.getMonth() + 1)}-${pad(dt.getDate())} ${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
  const iso = dt.toISOString();
  const fullTs = fmtLocalFullTime(iso);
  return { label, stateText: stateText || "–", tone, source, timeTxt, iso, fullTs };
}

function _renderDeviceLogCard(dev, ctlEnts, sensEnts, panel, draft, s, esc, icon, isZh) {
  const { eids, byEid } = _collectDeviceLogEntities(dev, ctlEnts, sensEnts);
  if (!eids.length) return "";
  const range = draft.log_range === "7d" ? "7d" : "24h";
  const res = _ensureDevLog(panel, dev.did, eids, range);
  const items = res.items || [];
  const limit = draft.log_all ? 40 : 10;
  const shown = items.slice(0, limit);

  const rangeTabs = `<div class="ht-seg" role="group" aria-label="${esc(isZh ? "日志范围" : "Log range")}">
    ${[["24h", isZh ? "24小时" : "24h"], ["7d", isZh ? "7天" : "7d"]].map(([id, lbl]) => `<button type="button" aria-pressed="${range === id}" data-a="lazy" data-mod="device" data-fn="dev_log_range" data-val="${id}">${esc(lbl)}</button>`).join("")}
  </div>`;
  const refreshBtn = `<button type="button" class="icb" data-a="lazy" data-mod="device" data-fn="dev_log_refresh" data-did="${esc(dev.did)}" title="${esc(s.log_refresh)}" aria-label="${esc(s.log_refresh)}">${icon("refresh", 14, res.status === "loading" ? "spin" : "")}</button>`;

  let body;
  if (res.status === "loading" && !items.length) {
    body = '<div class="dev-log-shimmer" aria-hidden="true"><i></i><i></i><i></i></div>';
  } else if (!items.length) {
    body = `<div class="dev-log-empty">${esc(range === "7d" ? s.log_empty_7d : s.log_empty_24h)}</div>`;
  } else {
    body = `<ol class="dev-log-list" role="list">${shown.map((it) => {
      const f = _fmtLogEntry(it, byEid, dev, panel, s, isZh);
      return `<li class="dev-log-item">
        <span class="dev-log-dot ${f.tone}" aria-hidden="true"></span>
        <div class="dev-log-main">
          <div class="dev-log-top"><b>${esc(f.label)}</b><span>${esc(f.stateText)}</span></div>
          ${f.source ? `<div class="dev-log-src">${esc(f.source)}</div>` : ""}
        </div>
        <time class="dev-log-time num" datetime="${esc(f.iso)}" title="${esc(f.fullTs)}">${esc(f.timeTxt)}</time>
      </li>`;
    }).join("")}</ol>`;
    if (items.length > 10) {
      body += `<div class="dev-log-foot"><button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="dev_log_more">${esc(draft.log_all ? s.log_less : `${s.log_more} (${items.length - 10})`)}</button></div>`;
    }
  }

  return `<section class="ios-group">
    <div class="ios-hd dev-log-hd">${icon("text-box-outline", 15)}<span>${esc(s.log_title)}</span><div class="dev-log-acts">${rangeTabs}${refreshBtn}</div></div>
    ${body}
  </section>`;
}

function renderDispBlock(dev, s, esc, icon, isZh, panel) {
  const ents = (dev.entities || []).filter((e) => e.display);
  if (!ents.length) return "";
  const attrs = (e, opt) => `data-ch="dispset" data-did="${esc(dev.did)}" data-key="${esc(e.key)}" data-opt="${opt}"`;
  const tempUnits = new Set(["°C", "°F", "℃", "℉"]);
  const states = (panel && panel._hass && panel._hass.states) || {};
  let tempChoices = [];
  if (ents.some((e) => e.platform === "climate")) {
    const c = panel && panel._tsC;
    if (c && c.st === states && c.zh === isZh) {
      tempChoices = c.list;
    } else {
      const list = [];
      for (const [eid, st] of Object.entries(states)) {
        if (!eid.startsWith("sensor.") || !st) continue;
        const a = st.attributes || {};
        if (a.device_class !== "temperature" && !tempUnits.has(a.unit_of_measurement)) continue;
        const fn = a.friendly_name || eid;
        const valTxt = st.state != null && st.state !== "unknown" && st.state !== "unavailable"
          ? ` (${st.state}${a.unit_of_measurement || ""})` : "";
        list.push({ eid, label: `${fn}${valTxt}` });
      }
      tempChoices = list.sort((a, b) => _coll(isZh).compare(a.label, b.label));
      if (panel) panel._tsC = { st: states, zh: isZh, list: tempChoices };
    }
  }
  return `<div class="ios-group"><div class="ios-hd">${icon("tune", 15)}${esc(s.disp_title)}</div>
    ${ents.map((e) => {
      const v = e.display;
      if (e.platform === "climate") {
        const cur = v.temp_sensor || "";
        const opts = cur && !tempChoices.some((x) => x.eid === cur)
          ? [{ eid: cur, label: cur }, ...tempChoices] : tempChoices;
        return `<div class="ios-row"><div class="ios-row-top"><div class="ios-info"><b>${esc(s.disp_temp_sensor)}</b><small>${esc(cleanEntName(e, isZh, dev && dev.name))}</small></div><select ${attrs(e, "temp_sensor")} style="max-width:min(240px,46vw)"><option value="">${esc(s.disp_temp_self)}</option>${opts.map((o) => opt(o.eid, o.label, cur === o.eid, false, esc)).join("")}</select></div><small class="muted">${esc(s.disp_temp_hint)}</small></div>`;
      }
      const ctl = e.platform === "binary_sensor"
        ? `<select ${attrs(e, "binary")}>${["bool", "text", "both"].map((m) => opt(m, s["disp_" + m], v.binary === m, false, esc)).join("")}</select>`
        : `<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap"><label style="font-size:12.5px">${esc(s.disp_dead_zone)} <input type="number" min="0" max="5" value="${esc(v.dead_zone)}" ${attrs(e, "dead_zone")} style="width:60px">%</label><label style="display:inline-flex;align-items:center;gap:6px;font-size:12.5px"><input type="checkbox" role="switch" class="sw" ${v.reverse ? "checked" : ""} ${attrs(e, "reverse")}><span>${esc(s.disp_reverse)}</span></label></div>`;
      return `<div class="ios-row"><div class="ios-row-top"><div class="ios-info"><b>${esc(cleanEntName(e, isZh, dev && dev.name))}</b></div>${ctl}</div></div>`;
    }).join("")}</div>`;
}

const _NOISE_ENT_RE = /字节\s*\[?\d|byte\s*\[?\d|bitmask|位掩码|1-4类型|5-8类型|预留|remote-[a-h]\b|-(?:ltype|htype)\b|auth[_-]?or[_-]?not|recipe[_-]?(?:id|command)|remote[_-]?del/i;
const _DEV_BTN_RE = /\b(?:reset|reboot|restart|calibrate|calibration|factory|restore)\b|重置|复位|重启|校准|恢复出厂|滤芯复位/i;
const _DEV_SET_RE = /power[_-]?on[_-]?state|default[_-]?power|power[_-]?memory|power memory|default[_-]?state|indicator[_-]?light|\bled(?:[_-]switch)?\b|child[_-]?lock|physical[-_]?controls?[-_]?locked|flex[-_]?switch|flex[-_ ]mode|wireless[-_]?switch|intel+igent[-_]?switch|inching|\bjog\b|interlock|switch[-_]?mode|button[-_]?mode|motor[-_]?reverse|\bbeep\b|buzzer|button[-_]?tone|prompt[-_]?sound|screen[-_]?(?:on|switch)|auto[-_]?screen|device[-_]?time|remote[-_]?(?:switch|add)|上电默认|通电默认|默认状态|断电记忆|指示灯|状态灯|童锁|按键锁|凌动|灵动|转无线|无线开关|点动|互锁|电机反转|提示音|蜂鸣|按键音|息屏|计量校准|\bflash\b|硬件保护|过载保护|二次确认|遥控开关|添加遥控/i;
const _FEAT_SET_RE = /delay[-_]?time|delaytime|off[-_]?delay|delay off|start[-_]?in[-_]?relative|no[-_]?disturb|\bdnd\b|sensitivity|detection[-_]?distance|no[-_]?one[-_]?determine|quick[-_]?mode|fast[-_]?mode|fade[-_]?|gradient|night[-_]?light|sleep[-_]?config|wake[-_]?config|auto[-_]?keep[-_]?warm|keep[-_]?warm|pot[-_]?lift|flipcover|boiling[-_]?point|winter[-_]?mode|cup[-_]?volume|feed[-_]?plan|feeding|pump[-_]?flux|silence[-_]?on[-_]?demand|extra[-_]?dry|hygiene[-_]?plus|intensiv[-_]?zone|standby|延时关|预约延时|勿扰|灵敏度|感应距离|无人判定|极速模式|缓亮|缓灭|渐变|夜灯|助眠|唤醒|自动保温|提壶记忆|翻盖|沸点|冬季模式|杯量|喂食|流光|超干|卫生\s*\+|强化区|按需静音|待机节能/i;

function _roomHomeCandidates(panel, roomName) {
  const list = (panel && (panel._devs || (panel._s && panel._s.devices))) || [];
  const want = String(roomName || "").trim().toLowerCase();
  const matched = new Set();
  const allHomesSet = new Set(typeof panel?._homes === "function" ? panel._homes() : []);
  for (const x of list) {
    const h = String((x && x.home) || "").trim();
    if (!h) continue;
    allHomesSet.add(h);
    if (want && String((x && x.room) || "").trim().toLowerCase() === want) matched.add(h);
  }
  return { matched: [...matched], allHomes: [...allHomesSet].sort() };
}

const _HR_CAT_CACHE = new WeakMap();
const _LG_MAP_CACHE = new WeakMap();
const _LG_CAND_CACHE = new WeakMap();

function _collectHomeRoomCatalog(panel) {
  const devs = Array.isArray(panel?._devs) ? panel._devs : null;
  const v = panel?._3 ?? 0;
  const rooms = panel?._s?.rooms;
  const cloudHomes = panel?._s?.status?.cloud?.account?.homes || panel?._s?.cloud?.homes;
  const hit = panel && typeof panel === "object" ? _HR_CAT_CACHE.get(panel) : null;
  if (devs && hit && hit.devs === devs && hit.v === v && hit.rooms === rooms && hit.cloudHomes === cloudHomes) {
    return hit.val;
  }
  const allDevs = devs || (panel?._s?.devices) || [];
  const baseHomes = typeof panel?._homes === "function" ? panel._homes() : [];
  const byHome = new Map();
  for (const h of baseHomes) {
    const hs = String(h || "").trim();
    if (hs) byHome.set(hs, new Set());
  }
  if (Array.isArray(cloudHomes)) {
    for (const hm of cloudHomes) {
      const hname = String(hm?.name || "").trim();
      if (!hname) continue;
      if (!byHome.has(hname)) byHome.set(hname, new Set());
      for (const r of hm.rooms || hm.roomlist || []) {
        const rname = String((typeof r === "string" ? r : r?.name) || "").trim();
        if (rname) byHome.get(hname).add(rname);
      }
    }
  }
  const unassignedRooms = new Set();
  for (const x of allDevs) {
    const h = String(x?.home || "").trim();
    const r = String(x?.room || "").trim();
    if (h && !byHome.has(h)) byHome.set(h, new Set());
    if (h && r) byHome.get(h).add(r);
    else if (r) unassignedRooms.add(r);
  }
  const coveredRooms = new Set();
  for (const rs of byHome.values()) for (const r of rs) coveredRooms.add(r);
  for (const r of rooms || []) {
    const rs = String(r || "").trim();
    if (rs && !coveredRooms.has(rs)) unassignedRooms.add(rs);
  }
  const val = {
    homes: [...byHome.keys()].sort((a, b) => a.localeCompare(b, "zh-CN")),
    byHome,
    unassignedRooms,
  };
  if (devs && panel && typeof panel === "object") {
    _HR_CAT_CACHE.set(panel, { devs, v, rooms, cloudHomes, val });
  }
  return val;
}

export function classifyDeviceEntities(dev, ents, panel) {
  const isRouterDev = /\.router\.|minet/i.test((dev && dev.model) || "");
  const isRouterKpi = (e) => isRouterDev && e.platform === "sensor" && /连接设备|下载|上传|connected|download|upload/i.test(`${e.key || ""} ${e.name || ""}`);
  const sensEnts = [];
  const diagEnts = [];
  const ctlEnts = [];
  const featEnts = [];
  const devSetEnts = [];
  const noiseEnts = [];
  const list = ents || [];
  const isSpkDev = /wifispeaker|speaker|soundbox/i.test((dev && dev.model) || "") || list.some((e) => e.platform === "media_player");

  for (const e of list) {
    if (["sensor", "binary_sensor", "event"].includes(e.platform)) {
      if (e.entity_category === "diagnostic" && !isRouterKpi(e)) {
        diagEnts.push(e);
        continue;
      }
      const ss = entState(panel, e);
      const rawVal = hasValState(ss.state) ? ss.state : e.cur_val;
      if (!isRouterKpi(e) && isDiagNoiseEnt(e, rawVal)) diagEnts.push(e);
      else sensEnts.push(e);
      continue;
    }
    const txt = `${e.key || ""} ${e.entity_id || ""} ${e.name || ""} ${e.translation_key || ""} ${e.device_class || ""}`;
    if (e.disabled) {
      if (e.settings_group === "noise") { noiseEnts.push(e); continue; }
      const vr = Array.isArray(e.vrange) ? e.vrange : null;
      const hugeRange = vr && !e.unit && (Number(vr[1]) >= 2147483647 || Number(vr[0]) <= -2147483647);
      if (hugeRange || _NOISE_ENT_RE.test(txt) || (e.platform === "notify" && !isSpkDev)) {
        noiseEnts.push(e);
        continue;
      }
    }
    if (e.settings_group === "device") { devSetEnts.push(e); continue; }
    if (e.settings_group === "feature") { featEnts.push(e); continue; }
    if (e.platform === "update" || (e.platform === "button" && (e.device_class === "restart" || _DEV_BTN_RE.test(txt)))) {
      devSetEnts.push(e);
      continue;
    }
    if (!e.primary && !/dual_heater/i.test(txt) && _DEV_SET_RE.test(txt)) {
      devSetEnts.push(e);
      continue;
    }
    const isDirectG2hIr = e.key === "ir_led" && !!e.video_sid;
    if (
      e.entity_category === "config"
      || (e.disabled && !isDirectG2hIr)
      || (!e.primary && !/dual_heater/i.test(txt) && !/^resn\d+/i.test(e.key || "") && _FEAT_SET_RE.test(txt))
    ) {
      featEnts.push(e);
      continue;
    }
    ctlEnts.push(e);
  }
  return { ctlEnts, featEnts, devSetEnts, noiseEnts, sensEnts, diagEnts, isRouterDev };
}

export function renderDeviceDialog({ dev, panel, esc = _esc, icon, sparkline, localityOf, deviceType, deviceIcon, KIND_ICONS, lang, tab, draft, busy }) {
  const s = loc(lang);
  const isZh = isZhLang(lang);
  const d = draft || lazyDraft(panel, "device");
  if (d._did && d._did !== dev.did) {
    stopAllHaWebRtc("dlg:", panel);
    d.rtc_eid = "";
    d.rtc_state = "";
    d.rtc_err = "";
  }
  d._did = dev.did;
  const ents = dev.entities || [];
  const { ctlEnts, featEnts, devSetEnts, noiseEnts, sensEnts, diagEnts, isRouterDev } = classifyDeviceEntities(dev, ents, panel);
  const isSpeaker = /wifispeaker|speaker|soundbox/i.test(dev.model || "") || ctlEnts.some((e) => e.platform === "media_player");
  const isAqDev = isAirQualityMonitor(dev, sensEnts);
  const dispCount = ents.filter((e) => e.display).length;

  const devs = panel && panel._devs ? panel._devs : [];
  const children = devs.filter((x) => x.parent_did === dev.did);
  const parent = dev.parent_did ? devs.find((x) => x.did === dev.parent_did) : null;

  const _HERO_PLATS = new Set([
    "light", "climate", "water_heater", "cover", "fan", "humidifier",
    "vacuum", "lock", "media_player", "alarm_control_panel", "switch", "input_boolean", "valve",
  ]);
  const _isPwrSw = (e) => (e.platform === "switch" || e.platform === "input_boolean") && !e.disabled && (
    /^(?:power|on|on_off|on_off_status|power_status|power_switch|main_switch|switch)$/i.test(e.key || "")
    || (/电源|开关|on_?off|power/i.test(`${e.key || ""} ${e.name || ""}`)
      && !/lock|童锁|alarm|报警|door|开门|light|灯|mute|静音|beep|蜂鸣|appoint|预约|resn|heat|烘干|dry|uv|杀菌|steriliz|dispense|投放/i.test(`${e.key || ""} ${e.name || ""}`))
  );
  const prim = ctlEnts.find((e) => e.primary && !e.disabled && _HERO_PLATS.has(e.platform))
    || ctlEnts.find(_isPwrSw)
    || ctlEnts.find((e) => e.primary && !e.disabled)
    || ctlEnts.find((e) => !e.disabled && _HERO_PLATS.has(e.platform))
    || ctlEnts.find((e) => !e.disabled)
    || ctlEnts[0]
    || null;
  const primSt = prim ? entState(panel, prim) : { state: "unknown", attributes: {} };
  const active = dev.online && !(prim && prim.platform === "cover" && primSt.attributes?.assumed_state) && (prim && (prim.platform === "climate" || prim.platform === "water_heater")
    ? !["off", "unavailable", "unknown", ""].includes(primSt.state)
    : ACTIVE_ST.has(primSt.state));
  const type = deviceType ? deviceType(dev) : "other";
  const tone = panel && typeof panel._hkTone === "function" ? panel._hkTone(dev, type) : "hk-sw";
  const accVar = tone === "hk-light" ? "var(--uh-hkl,#f59e0b)" : tone === "hk-clim" ? "var(--uh-hkc,#06b6d4)" : tone === "hk-sec" ? "var(--uh-hks,#10b981)" : "var(--uh-pri,#0277bd)";
  const locCode = localityOf ? localityOf(dev) : (dev.path ? "local" : "none");
  const whyText = panel && typeof panel._why === "function" ? panel._why(dev) : "";
  const pathLabel = (n) => {
    if (n === "home_connect") return isZh ? "Home Connect 云端" : "Home Connect Cloud";
    if (n === "light_group") return isZh ? "本地联动灯组" : "Local Light Group";
    if (n === "ha_entity") return isZh ? "HA 现有实体" : "HA Entity";
    return panel && typeof panel._pathLabel === "function" ? panel._pathLabel(n) : n;
  };

  const isLiveCtl = (e) => !e.disabled || (e.key === "ir_led" && !!e.video_sid);
  const activeCtlCount = ctlEnts.filter(isLiveCtl).length;
  const statusEnts = ctlEnts.filter((e) => isLiveCtl(e) && !_STATELESS_CTL_PLATFORMS.has(e.platform));
  const hasControls = Boolean(activeCtlCount || isSpeaker || children.length);
  const sensCount = sensEnts.length + diagEnts.length;
  const sensTabCount = statusEnts.length + sensCount;
  const featTabCount = featEnts.length + dispCount;
  const devSetTabCount = devSetEnts.length + noiseEnts.length;
  let activeTab = tab || ((isAqDev && sensCount) ? "sensors" : (hasControls ? "control" : (sensCount ? "sensors" : (featTabCount ? "settings" : "link"))));
  if (!["control", "settings", "sensors", "link"].includes(activeTab)) activeTab = hasControls ? "control" : "sensors";

  const tabs = hasControls || activeTab === "control"
    ? [
        ["control", "tune", s.tab_control, activeCtlCount + children.length],
        ["settings", "tune", s.tab_settings, featTabCount],
        ["sensors", "thermometer", s.tab_sensors, sensTabCount],
        ["link", "cog-outline", s.tab_link, devSetTabCount],
      ]
    : [
        ["sensors", "thermometer", s.tab_sensors, sensTabCount],
        ["settings", "tune", s.tab_settings, featTabCount],
        ["link", "cog-outline", s.tab_link, devSetTabCount],
      ];

  const ctlRow = (e) => renderControlRow(dev, e, entState(panel, e), s, esc, icon, isZh, panel);
  const disabledFold = (list, ic, rowFn, bindKey = "disabled_open", title = s.hidden_disabled) => (list.length ? `<details class="dev-fold" data-bind="lazy.device.${bindKey}" ${d[bindKey] ? "open" : ""}><summary>${icon(ic, 15)}<span>${esc(title)} (${list.length})</span><span class="f1"></span>${icon("chevron-down", 18, "muted")}</summary><div class="dev-fold-body p0">${list.map(rowFn).join("")}</div></details>` : "");
  const isSchedEnt = (e) => /预约\d|定时\d|定时器|resn\d|schedule|timer|start_in_relative/i.test(`${e.name || ""} ${e.key || ""} ${e.entity_id || ""}`);
  const splitEnts = (list) => {
    const main = [], sched = [], dis = [];
    for (const e of list) ((e.disabled && !(e.key === "ir_led" && e.video_sid)) ? dis : isSchedEnt(e) ? sched : main).push(e);
    return { main, sched, dis };
  };
  const schedFold = (list, bindKey = "sched_open") => {
    if (!list.length) return "";
    const resnGroups = new Map(), otherSched = [];
    for (const e of list) {
      const m = /^(resn\d+)_(.+)$/i.exec(String(e.key || ""));
      if (m) {
        const g = resnGroups.get(m[1]) || [];
        g.push(e);
        resnGroups.set(m[1], g);
      } else otherSched.push(e);
    }
    const resnHtml = resnGroups.size ? `<div class="mi-resn-grid" style="padding:12px 16px">${[...resnGroups.entries()].map(([, items], idx) => `<div class="mi-resn"><div class="uh-ctl-hd">${icon("timer-outline", 14)}<span>${esc(s.resn_slot)} ${idx + 1}</span></div>${items.map(ctlRow).join("")}</div>`).join("")}</div>` : "";
    return `<details class="dev-fold" data-bind="lazy.device.${bindKey}" ${d[bindKey] ? "open" : ""}><summary>${icon("timer-outline", 15)}<span>${esc(s.sched_title)}</span><span class="pill" style="font-size:11px;padding:1px 7px">${list.length}</span><span class="f1"></span>${icon("chevron-down", 18, "muted")}</summary><div class="dev-fold-body p0">${resnHtml}${otherSched.map(ctlRow).join("")}</div></details>`;
  };
  const isLockDev = dev.category === "lock" || /\.lock\./i.test(dev.model || "") || /:lock:/i.test(dev.urn || "");
  let activeBody = "";

  if (activeTab === "control") {
    const swPool = ctlEnts.filter((e) => !e.disabled && e.platform === "switch");
    const swPrim = swPool.filter((e) => e.primary);
    const gangSwitches = swPrim.length >= 2 && swPrim.length <= 4
      ? swPrim
      : (swPrim.length <= 1 && swPool.length >= 2 && swPool.length <= 4 && ctlEnts.every((e) => e.platform === "switch")
        && !swPool.some((e) => /lock|led|indicator|wireless|flex|inching|童锁|指示灯|无线|凌动/i.test(`${e.key || ""} ${e.name || ""}`))
        ? swPool : []);
    if (gangSwitches.length >= 2) {
      const anyOn = gangSwitches.some((sw) => entState(panel, sw).state === "on");
      const allEids = gangSwitches.map((sw) => sw.entity_id).filter(Boolean);
      const gangSet = new Set(gangSwitches);
      const { main: restMain, sched: restSched, dis: restDisabled } = splitEnts(ctlEnts.filter((e) => !gangSet.has(e)));
      activeBody += `<section class="mi-stage ${anyOn ? "lit" : ""}">
        <div class="mi-paddles">${gangSwitches.map((sw) => {
          const on = entState(panel, sw).state === "on";
          return sb("switch", on ? "turn_off" : "turn_on", sw.entity_id || "", `<span class="mi-paddle-led"></span><b>${esc(cleanEntName(sw, isZh, dev.name))}</b><span class="muted" style="font-size:12px">${esc(on ? s.power_on : s.power_off)}</span>`, { cls: `mi-paddle ${on ? "on" : ""}`, dis: sw.entity_id ? "" : "disabled" }, esc);
        }).join("")}</div>
        ${gangSwitches.length >= 3 && allEids.length ? `<div class="dev-presets ctr">${db("sw_all", esc(s.all_on), { cls: "btn sm pri", attrs: `data-svc="turn_on" data-eids="${esc(allEids.join(","))}"` })}${db("sw_all", esc(s.all_off), { attrs: `data-svc="turn_off" data-eids="${esc(allEids.join(","))}"` })}</div>` : ""}
        <div class="muted" style="text-align:center;font-size:11.5px">${esc(s.paddles_hint)}</div>
        ${buildHeroStrip(dev, sensEnts, panel, esc, icon, isZh, true, "switch")}
      </section>`;
      if (restMain.length) activeBody += iosGroup(icon("tune", 15), esc(s.other_ctl), restMain.map(ctlRow).join(""));
      activeBody += schedFold(restSched, "sched_open") + disabledFold(restDisabled, "tune", ctlRow, "ctl_dis_open", s.hidden_ctl_disabled);
    } else if (prim) {
      const heroHtml = renderHero(dev, prim, primSt, sensEnts, panel, s, esc, icon, lang, ctlEnts, d, deviceIcon);
      if (heroHtml) activeBody += heroHtml;
      const arcCamCtl = _resolveArchiveCam(dev, panel);
      if (arcCamCtl.did) activeBody += _renderDeviceClipsCard(dev, arcCamCtl, panel, d, s, esc, icon, isZh);
      if (dev.protocol === "light_group" || (Array.isArray(dev.light_group_entities) && dev.light_group_entities.length)) {
        activeBody += renderLightGroupMembersControl(dev, panel, esc, icon, isZh);
      }
      const { main: restMain, sched: restSched, dis: restDisabled } = splitEnts(heroHtml ? ctlEnts.filter((e) => e !== prim) : ctlEnts);
      if (restMain.length) activeBody += iosGroup(icon("tune", 15), esc(s.other_ctl), restMain.map(ctlRow).join(""));
      activeBody += schedFold(restSched, "sched_open") + disabledFold(restDisabled, "tune", ctlRow, "ctl_dis_open", s.hidden_ctl_disabled);
    }
    if (isSpeaker) {
      activeBody += iosGroup(icon("speaker", 15), esc(s.speaker_title), `<div class="ios-row">
        <div class="raw-grid">
          ${fieldHtml(esc(s.speaker_text), `<input type="text" data-bind="lazy.device.spk_text" value="${esc(d.spk_text || "")}" placeholder="${esc(s.speaker_text)}">`, "span2")}
          ${fieldHtml(esc(s.op_mode), `<select data-bind="lazy.device.spk_mode">${opt("play", s.speaker_play, d.spk_mode !== "execute" && d.spk_mode !== "wake_up", false, esc)}${opt("execute", s.speaker_exec, d.spk_mode === "execute", false, esc)}${opt("wake_up", s.speaker_wake, d.spk_mode === "wake_up", false, esc)}</select>`)}
          <label class="tog-row" style="align-self:end"><input type="checkbox" class="sw" data-bind="lazy.device.spk_silent" ${d.spk_silent ? "checked" : ""}><span>${esc(s.speaker_silent)}</span></label>
        </div>
        <div class="acts">${db("spk_send", `${icon("play", 15)}${esc(s.speaker_send)}`, { cls: "btn pri sm", attrs: `data-did="${esc(dev.did)}"` })}${db("spk_copy_yaml", `${icon("text-box-outline", 15)}${esc(s.speaker_copy_yaml)}`, { cls: "btn sm", attrs: `data-did="${esc(dev.did)}" data-name="${esc(dev.name || dev.did)}"` })}</div>
      </div>`);
    }
    if (children.length) {
      activeBody += iosGroup(icon("hub", 15), `${esc(s.children_title)} (${children.length})`, children.map((ch) => `<div class="ios-row ptr" data-a="lazy" data-mod="device" data-fn="open_did" data-did="${esc(ch.did)}"><div class="ios-row-top"><div class="ios-ic">${icon(deviceIcon ? deviceIcon(ch, ch.online) : "devices", 17)}</div><div class="ios-info"><b>${esc(ch.name || ch.did)}</b><small>${esc(ch.room || s.room_none)} · ${esc(ch.model || "")}</small></div><span class="pill ${ch.online ? "ok" : "err"}">${esc(ch.online ? s.online : s.offline)}</span>${icon("chevron-right", 16, "muted mi-rtl-flip")}</div></div>`).join(""));
    }
    if (parent) {
      activeBody += `<div class="ios-group"><div class="ios-row ptr" data-a="lazy" data-mod="device" data-fn="open_did" data-did="${esc(parent.did)}"><div class="ios-row-top"><div class="ios-ic">${icon("router-wireless", 17)}</div><div class="ios-info"><b>${esc(s.parent_gw)}: ${esc(parent.name || parent.did)}</b><small>${esc(parent.model || "")}</small></div>${icon("chevron-right", 16, "muted mi-rtl-flip")}</div></div></div>`;
    }
    if (!activeBody) activeBody = `<div class="empty" style="padding:32px 16px">${icon("tune", 36)}<p>${esc(s.no_controls)}</p></div>`;
  } else if (activeTab === "settings") {
    const isLightGroup = dev.protocol === "light_group" || (Array.isArray(dev.light_group_entities) && dev.light_group_entities.length > 0);
    const lgMembersHtml = isLightGroup ? renderLightGroupMembersControl(dev, panel, esc, icon, isZh, "settings") : "";
    const { main: featMain, sched: featSched, dis: featDisabled } = splitEnts(featEnts);
    const featBody = featMain.length
      ? `<div class="ios-row hint"><small class="muted">${esc(s.cfg_hint)}</small></div>${featMain.map(ctlRow).join("")}`
      : (!featSched.length && !featDisabled.length && !dispCount && !lgMembersHtml ? `<div class="ios-row"><span class="muted" style="font-size:13px">${esc(s.cfg_empty)}</span><div class="acts" style="margin-top:4px">${db("tab", `${icon("cog-outline", 14)}${esc(s.tab_link)}${devSetTabCount ? ` (${devSetTabCount})` : ""}`, { cls: "btn sm pri", attrs: 'data-tab="link"' })}${hasControls ? db("tab", `${icon("tune", 14)}${esc(s.tab_control)}`, { attrs: 'data-tab="control"' }) : ""}</div></div>` : "");
    activeBody = `${lgMembersHtml}${featBody ? iosGroup(icon("tune", 15), esc(s.cfg_title), featBody) : ""}${schedFold(featSched, "cfg_sched_open")}${disabledFold(featDisabled, "tune", ctlRow, "cfg_dis_open", s.hidden_feat_disabled)}${renderDispBlock(dev, s, esc, icon, isZh, panel)}`;
  } else if (activeTab === "sensors") {
    const sensActive = sensEnts.filter((e) => !e.disabled), sensDisabled = sensEnts.filter((e) => e.disabled);
    const diagActive = diagEnts.filter((e) => !e.disabled), diagDisabled = diagEnts.filter((e) => e.disabled);
    const tileHtml = (e) => {
      const ss = entState(panel, e), sa = ss.attributes || {};
      const rawVal = ss.state !== "unknown" && ss.state !== "unavailable" ? ss.state : (e.cur_val != null ? String(e.cur_val) : ss.state);
      const lbl = cleanEntName(e, isZh, dev.name);
      const faultPill = isFaultEnt(e) ? renderFaultPill(rawVal, isZh, esc) : "";
      let body;
      if (faultPill) body = faultPill;
      else if (e.platform === "event" || isIsoTimestamp(rawVal)) {
        const { evTxt, fullTitle, evBadge } = fmtEventParts(rawVal, sa, isZh, esc);
        body = `<span class="mi-ev-txt"${fullTitle ? ` title="${esc(fullTitle)}"` : ""}>${esc(evTxt)}</span>${evBadge}`;
      } else {
        const rawUnit = sa.unit_of_measurement || e.unit || "";
        const scaled = fmtScaledValUnit(rawVal, rawUnit, e, isZh);
        const isFan = /fan|wind|风速|风量|风档/i.test(`${e.key || ""} ${e.name || ""}`);
        let val = scaled ? scaled.val : (isFan ? fmtFanMode(rawVal, isZh, panel, e.entity_id) : fmtState(rawVal, isZh, e.option_labels || null, panel, e.entity_id));
        let unit = scaled ? scaled.unit : (hasValState(rawVal) ? fmtUnit(rawUnit, isZh) : "");
        if (!scaled && isZh && isRouterDev && !unit && hasValState(rawVal) && /连接设备/.test(e.name || "")) unit = "台";
        const unitSuffix = unit && !String(val).trim().endsWith(unit) ? ` <small class="muted" style="font-size:13px;font-weight:500">${esc(unit)}</small>` : "";
        body = `${esc(val)}${unitSuffix}`;
      }
      const chRaw = e.platform === "binary_sensor" ? (ss.last_changed || "") : "";
      const chStr = chRaw ? fmtEventTime(chRaw, isZh) : "";
      const subTime = chStr ? `<div class="bento-sub"><time datetime="${esc(chRaw)}" title="${esc(fmtLocalFullTime(chRaw))}">${esc(s.changed_at)} ${esc(chStr)}</time></div>` : "";
      return `<div class="bento-tile"><div class="bento-top"><div class="ios-ic">${icon(entIcon(e), 15)}</div><span class="bento-lbl" title="${esc(e.name)}">${esc(lbl)}</span>${haInfoBtn(e, esc, icon, s)}</div><div class="bento-val">${body}</div>${subTime}</div>`;
    };
    const diagRow = (e) => {
      const ss = entState(panel, e), sa = ss.attributes || {};
      const rawVal = hasValState(ss.state) ? ss.state : (e.cur_val != null ? String(e.cur_val) : ss.state);
      const rawUnit = sa.unit_of_measurement || e.unit || "";
      const scaled = fmtScaledValUnit(rawVal, rawUnit, e, isZh);
      const unit = scaled ? scaled.unit : (hasValState(rawVal) ? fmtUnit(rawUnit, isZh) : "");
      const faultPill = isFaultEnt(e) ? renderFaultPill(rawVal, isZh, esc) : "";
      let rightVal = "";
      if (faultPill) rightVal = faultPill;
      else if (e.platform === "event" || isIsoTimestamp(rawVal)) {
        const { evTxt, fullTitle, evBadge } = fmtEventParts(rawVal, sa, isZh, esc);
        rightVal = `${evBadge}<span class="dev-val num mi-ev-txt"${fullTitle ? ` title="${esc(fullTitle)}"` : ""}>${esc(evTxt)}</span>`;
      } else {
        const valTxt = scaled ? scaled.val : fmtState(rawVal, isZh, e.option_labels || null, panel, e.entity_id);
        const unitSuffix = unit && !String(valTxt).trim().endsWith(unit) ? ` ${esc(unit)}` : "";
        rightVal = `<span class="dev-val num">${esc(valTxt)}${unitSuffix}</span>`;
      }
      return `<div class="ios-row"><div class="ios-row-top"><div class="ios-ic">${icon(entIcon(e), 16)}</div><div class="ios-info"><b title="${esc(e.name)}">${esc(cleanEntName(e, isZh, dev.name))}</b></div>${rightVal}${e.disabled && e.entity_id ? db("enable_ent", esc(s.enable_ent), { attrs: `data-eid="${esc(e.entity_id)}"` }) : ""}${haInfoBtn(e, esc, icon, s)}</div></div>`;
    };
    const arcCamSens = _resolveArchiveCam(dev, panel);
    const cateyeHero = !hasControls && /cateye|doorbell/i.test(dev.model || "") ? renderCateyeHero(dev, sensEnts, diagEnts, panel, s, esc, icon, isZh, d, arcCamSens.did) : "";
    const lockDoorHero = !hasControls && dev.lock_camera_eid && isLockDev ? `<section class="mi-stage lit"><div class="uh-ctl-block"><div class="uh-ctl-hd">${icon("camera-outline", 15)}<span>${esc(s.lock_cam_title)}</span><span class="sp"></span><code>${esc(dev.lock_camera_eid)}</code></div>${renderRtcStageBox(dev.lock_camera_eid, dev.name, d, panel, s, esc, icon, { isZh, archiveDid: arcCamSens.did })}</div></section>` : "";
    const devClipsCard = !hasControls && arcCamSens.did ? _renderDeviceClipsCard(dev, arcCamSens, panel, d, s, esc, icon, isZh) : "";
    const aqRes = isAqDev ? renderAirQualityStage(dev, sensEnts, ctlEnts, featEnts, panel, s, esc, icon, isZh) : null;
    const isHtDev = !aqRes && !cateyeHero && !lockDoorHero && !isLockDev && isTempHumidityDevice(dev, sensEnts, isAqDev, hasControls);
    const htRes = isHtDev ? renderTempHumiditySection(dev, sensEnts, panel, d, s, esc, icon, isZh) : null;
    let aqChartHtml = "";
    if (aqRes) {
      const { tempEnt: aqT, humEnt: aqH } = _extractHtEntities(sensEnts);
      const aqByKind = new Map();
      for (const e of sensEnts || []) {
        if (e.disabled) continue;
        const k = _aqKind(e);
        if (k && !aqByKind.has(k)) aqByKind.set(k, e);
      }
      const aqDefs = [
        ["co2", "CO₂", "#10b981", "ppm", true],
        ["pm25", "PM2.5", "#8b5cf6", "µg/m³", true],
        ["tvoc", "TVOC", "#ec4899", "ppb", true],
        ["pm10", "PM10", "#6366f1", "µg/m³", true],
        ["temp", isZh ? "温度" : "Temp", "#f97316", "°C", false],
        ["hum", isZh ? "湿度" : "Humidity", "#0ea5e9", "%", false],
      ];
      const aqMetrics = aqDefs
        .filter(([id]) => aqByKind.has(id))
        .map(([id, label, color, unit, isInt]) => ({ id, label, ent: aqByKind.get(id), color, unit, isInt }));
      if (aqMetrics.length || aqT || aqH) {
        aqChartHtml = _renderHtChartCard(dev, aqT, aqH, panel, d, s, esc, icon, isZh, aqMetrics);
      }
    }
    const aqHero = aqRes ? `${aqRes.html}${aqChartHtml}` : "";
    const htHero = htRes ? htRes.html : "";
    const usedSet = aqRes ? aqRes.usedEnts : (htRes ? htRes.usedEnts : null);
    const remSensActive = usedSet ? sensActive.filter((e) => !usedSet.has(e)) : sensActive;
    const statusGroup = _renderControlStatusSection(dev, statusEnts, panel, s, esc, icon, isZh);
    const sensGrid = remSensActive.length ? `<div class="bento-grid">${remSensActive.map(tileHtml).join("")}</div>` : "";
    const logCard = _renderDeviceLogCard(dev, ctlEnts, sensEnts, panel, d, s, esc, icon, isZh);
    const diagGroup = diagActive.length ? iosGroup(icon("information-outline", 15), esc(s.diag_title), diagActive.map(diagRow).join("")) : "";
    const sensFold = disabledFold([...sensDisabled, ...diagDisabled], "information-outline", diagRow, "sens_dis_open", s.hidden_sens_disabled);
    const quickActs = !hasControls && !aqRes && !htRes ? `<div class="acts" style="margin-top:12px">${featTabCount > 0 ? db("tab", `${icon("tune", 14)}${esc(s.tab_settings)} (${featTabCount})`, { attrs: 'data-tab="settings"' }) : ""}${db("tab", `${icon("cog-outline", 14)}${esc(s.tab_link)}`, { attrs: 'data-tab="link"' })}</div>` : "";
    activeBody = aqHero || htHero || cateyeHero || lockDoorHero || devClipsCard || statusGroup || sensGrid || logCard || diagGroup || sensFold
      ? `${aqHero}${htHero}${cateyeHero}${lockDoorHero}${devClipsCard}${statusGroup}${sensGrid}${logCard}${diagGroup}${sensFold}${quickActs}`
      : `<div class="empty" style="padding:32px 16px">${icon("thermometer", 36)}<p>${esc(s.sens_empty)}</p></div>${quickActs}`;
  } else {
    const specBusy = busy && busy.has("spec:" + dev.did);
    const { main: devSetMain, sched: devSetSched, dis: devSetDisabled } = splitEnts(devSetEnts);
    const devSetGroup = (devSetMain.length || devSetSched.length || devSetDisabled.length)
      ? `${iosGroup(icon("cog-outline", 15), esc(s.dev_cfg_title), `<div class="ios-row hint"><small class="muted">${esc(s.dev_cfg_hint)}</small></div>${devSetMain.map(ctlRow).join("")}`)}${schedFold(devSetSched, "dev_sched_open")}${disabledFold(devSetDisabled, "cog-outline", ctlRow, "dev_dis_open", s.hidden_dev_disabled)}`
      : "";
    const noiseFold = disabledFold(noiseEnts, "console", ctlRow, "noise_dis_open", s.hidden_noise_disabled);
    const isHaCard = Boolean(dev.ha_entity_card || dev.protocol === "ha_entity");
    const isNonMiotProto = isHaCard || dev.bridged_ha || ["zhonghong", "homeconnect", "haier", "haier_lan", "esphome", "sgcc"].includes(String(dev.protocol || "").toLowerCase());
    const toolsGroup = !isNonMiotProto ? iosGroup(icon("swap-horizontal", 15), esc(s.tools_title), `<div class="ios-row"><div class="acts"><button type="button" class="btn sm" data-a="spec_refresh" data-did="${esc(dev.did)}" ${specBusy ? "disabled" : ""}>${icon("refresh", 15, specBusy ? "spin" : "")}${esc(s.spec_refresh)}</button>${dev.model ? db("go_customizes", `${icon("tune", 15)}${esc(s.customizes_btn)}`, { cls: "btn pri sm", attrs: `data-model="${esc(dev.model)}"` }) : ""}</div></div>`) : "";
    const rawFold = !isNonMiotProto ? `<details class="dev-fold" data-bind="lazy.device.raw_open" ${d.raw_open ? "open" : ""}>
      <summary>${icon("console", 16)}<span>${esc(s.raw_title)}</span><span class="f1"></span>${icon("chevron-down", 18, "muted")}</summary>
      <div class="dev-fold-body">
        <div class="raw-grid">
          ${fieldHtml(esc(s.raw_siid), `<input type="number" min="1" max="999" data-bind="lazy.device.raw_siid" value="${esc(d.raw_siid ?? 2)}">`)}
          ${fieldHtml(esc(s.raw_piid), `<input type="number" min="1" max="999" data-bind="lazy.device.raw_piid" value="${esc(d.raw_piid ?? 1)}">`)}
          ${fieldHtml(esc(s.raw_val), `<input type="text" data-bind="lazy.device.raw_val" value="${esc(d.raw_val ?? "")}" placeholder="true / 50 / []">`, "span2")}
        </div>
        <div class="acts">${db("raw_get", esc(s.raw_read), { attrs: `data-did="${esc(dev.did)}"` })}${db("raw_set", esc(s.raw_write), { cls: "btn pri sm", attrs: `data-did="${esc(dev.did)}"` })}${db("raw_act", esc(s.raw_action), { attrs: `data-did="${esc(dev.did)}"` })}</div>
        ${d.raw_out ? `<pre>${esc(d.raw_out)}</pre>` : ""}
      </div></details>` : "";
    const roomsList = (panel && panel._s && panel._s.rooms) || [];
    const catalog = _collectHomeRoomCatalog(panel);
    const homesList = catalog.homes;
    const curRoomVal = String(d.edit_room !== undefined ? d.edit_room : (dev.room || "")).trim();
    const curHomeVal = String(d.edit_home !== undefined ? d.edit_home : (dev.home || "")).trim();
    const homeChoices = curHomeVal && !homesList.includes(curHomeVal) ? [...homesList, curHomeVal] : homesList;
    const dlEntries = [];
    if (homeChoices.length > 1) {
      const seenDl = new Set();
      for (const h of homeChoices) {
        const hrs = new Set(catalog.byHome.get(h) || []);
        if (!hrs.size) for (const r of roomsList) if (r) hrs.add(r);
        for (const r of [...hrs].sort((a, b) => a.localeCompare(b, "zh-CN"))) {
          const val = `${h} - ${r}`;
          if (!seenDl.has(val)) { seenDl.add(val); dlEntries.push(val); }
        }
      }
      for (const r of roomsList) {
        if (r && !seenDl.has(r)) { seenDl.add(r); dlEntries.push(r); }
      }
    } else {
      for (const r of roomsList) if (r) dlEntries.push(r);
    }
    const homeRoomField = homeChoices.length > 1
      ? (() => {
          const optGroups = homeChoices.map((h) => {
            const hrs = new Set(catalog.byHome.get(h) || []);
            if (curHomeVal === h && curRoomVal) hrs.add(curRoomVal);
            if (!hrs.size) for (const r of roomsList) if (r) hrs.add(r);
            const sortedHrs = [...hrs].sort((a, b) => a.localeCompare(b, "zh-CN"));
            if (!sortedHrs.length) return "";
            return `<optgroup label="${esc(h)}">${sortedHrs.map((r) => opt(`${h}\t${r}`, `${h} - ${r}`, curHomeVal === h && curRoomVal === r, false, esc)).join("")}</optgroup>`;
          }).join("");
          const ambigOpt = (!curHomeVal && curRoomVal)
            ? `<option value="__ambig__" selected disabled>${esc((isZh ? "未归属 - " : "Unassigned - ") + curRoomVal)}</option>`
            : "";
          return fieldHtml(
            esc(isZh ? "家庭 - 所在房间" : "Home - Room"),
            `<select data-ch="dev_ctl" data-mode="dev_home_room" data-did="${esc(dev.did)}"><option value="" ${!curHomeVal && !curRoomVal ? "selected" : ""}>${esc(s.room_none)}</option>${ambigOpt}${optGroups}</select>`,
            "span2",
          );
        })()
      : "";
    const homeSelectField = homeChoices.length
      ? fieldHtml(esc(s.dev_home), `<select data-bind="lazy.device.edit_home"><option value="">${esc(s.home_auto)}</option>${homeChoices.map((h) => opt(h, h, curHomeVal === h, false, esc)).join("")}</select>`, "span2")
      : "";
    const ambigHint = (!curHomeVal && curRoomVal && homesList.length > 1 && _roomHomeCandidates(panel, curRoomVal).matched.length > 1)
      ? `<div><small class="muted">${esc(s.home_ambig_hint)}</small></div>`
      : "";
    const lockCamChoices = Array.isArray(dev.camera_choices) ? dev.camera_choices : [];
    const lockCamGroup = isLockDev ? iosGroup(icon("camera-outline", 15), esc(s.lock_cam_title), `<div class="ios-row">${fieldHtml(esc(s.lock_cam_bind), `<select data-ch="dev_ctl" data-mode="lock_cam" data-did="${esc(dev.did)}"><option value="">${esc(s.lock_cam_none)}</option>${lockCamChoices.map((c) => opt(c.entity_id, `${c.name || c.entity_id} (${c.entity_id})`, dev.lock_camera_eid === c.entity_id, false, esc)).join("")}</select>`)}</div>`) : "";
    const genGroup = iosGroup(icon("home-import-outline", 15), esc(s.general_title), `<div class="ios-row"><div class="raw-grid">${fieldHtml(esc(s.dev_name), `<input type="text" data-bind="lazy.device.edit_name" value="${esc(d.edit_name !== undefined ? d.edit_name : (dev.name || ""))}">`)}${fieldHtml(esc(s.dev_room), `<input type="text" list="uh-rooms-dl" data-bind="lazy.device.edit_room" value="${esc(curRoomVal)}" placeholder="${esc(s.room_none)}"><datalist id="uh-rooms-dl">${dlEntries.map((r) => `<option value="${esc(r)}"></option>`).join("")}</datalist>`)}${homeRoomField}${homeSelectField}</div>${ambigHint}<div>${db("save_general", esc(s.save_general), { cls: "btn pri sm", attrs: `data-did="${esc(dev.did)}"` })}</div></div>`) + lockCamGroup;
    const lgDevGroup = renderDeviceLightGroupSection(dev, panel, d, esc, icon, isZh);

    const paths = dev.paths || [], fbSuffix = isZh ? " · 云端备用" : " · fallback";
    const pathOpts = [`<option value="">${esc(s.path_auto)}</option>`].concat(paths.map((p) => opt(p.name, `${pathLabel(p.name)}${p.routable === false ? fbSuffix : ""}${p.p50_ms != null ? ` · ${fmtMs(p.p50_ms)} ${s.ms}` : ""}`, dev.pinned === p.name, p.available === false || p.routable === false, esc)));
    const netGroup = iosGroup(icon("lan-connect", 15), esc(s.route_title), `<div class="ios-row"><div class="route-flow"><span>${esc(dev.name || dev.did)}</span><span class="line"></span><span class="pill ok">${esc(pathLabel(dev.path || "–"))}${dev.p50_ms != null ? ` · ${fmtMs(dev.p50_ms)} ${esc(s.ms)}` : ""}</span><span class="line"></span><span>${esc(s.ha_hub)}</span></div>${fieldHtml(esc(s.path_select), `<select data-ch="pathset" data-did="${esc(dev.did)}">${pathOpts.join("")}</select>`)}</div>${paths.map((p) => {
      const icName = (p.name === "home_connect" || p.kind === "ha_cloud" || p.kind === "cloud_http") ? "cloud-outline" : ((KIND_ICONS && KIND_ICONS[p.kind]) || "lan-connect");
      const pillHtml = p.name === dev.path ? `<span class="pill ok">${icon("radiobox-marked", 12)}${esc(s.path_cur)}</span>` : (p.routable === false ? `<span class="pill">${esc(isZh ? "HA 云端备用" : "HA Cloud Fallback")}</span>` : "");
      return `<div class="ios-row"><div class="ios-row-top">${icon(icName, 18, "muted")}<div class="ios-info"><b>${esc(pathLabel(p.name))}</b></div><span>${sparkline ? sparkline(p.history, 64, 18) : ""}</span><span class="num">${fmtMs(p.p50_ms)} ${esc(s.ms)}</span>${pillHtml}</div></div>`;
    }).join("")}`);

    const specUrl = dev.spec_url && /^https:\/\/home\.miot-spec\.com\//.test(dev.spec_url) ? dev.spec_url : "";
    const bkPill = dev.bindkey === "set" ? `<span class="pill ok">${icon("key-variant", 13)}${esc(s.key_set)}</span>` : (dev.protocol === "ble" || dev.protocol === "mesh" || dev.bindkey ? db("go_keys", `${icon("shield-key-outline", 14)}${esc(s.key_missing)}`) : "");
    const diagSummary = JSON.stringify({
      name: dev.name || "",
      did: dev.did || "",
      model: dev.model || "",
      urn: dev.urn || "",
      fw: dev.fw_version || "",
      protocol: dev.protocol || "",
      path: dev.path || "",
      p50_ms: dev.p50_ms ?? null,
      home: dev.home || "",
      room: dev.room || "",
      paths: paths.map((p) => ({ name: p.name, p50_ms: p.p50_ms ?? null, avail: p.available !== false })),
    });
    const infoGroup = iosGroup(icon("information-outline", 15), esc(s.info_title), `<div class="ios-row"><div class="kv">
      <span>${esc(s.did)}</span><span><code>${esc(dev.did)}</code> ${db("copy_txt", esc(s.copy), { cls: "btn sm mi-copy-btn", attrs: `data-txt="${esc(dev.did)}"` })}</span>
      ${dev.home ? `<span>${esc(s.home)}</span><span>${esc(dev.home)}</span>` : ""}
      <span>${esc(s.model)}</span><span>${dev.model_name ? `${esc(dev.model_name)} · ` : ""}${specUrl ? `<a class="speclnk" href="${esc(specUrl)}" target="_blank" rel="noopener noreferrer"><code>${esc(dev.model)}</code> · ${esc(s.spec)} ↗</a>` : `<code>${esc(dev.model || "–")}</code>`}</span>
      ${dev.urn ? `<span>${esc(s.urn)}</span><span><code style="word-break:break-all">${esc(dev.urn)}</code></span>` : ""}
      ${dev.fw_version ? `<span>${esc(s.fw)}</span><span><code>${esc(dev.fw_version)}</code></span>` : ""}
      <span>${esc(s.protocol)}</span><span>${esc(connLabel(dev.protocol, isZh))}</span>
      ${dev.ip ? `<span>${esc(s.ip)}</span><span><code>${esc(dev.ip)}</code></span>` : ""}
      ${dev.mac ? `<span>${esc(s.mac)}</span><span><code>${esc(dev.mac)}</code></span>` : ""}
      ${bkPill ? `<span>${esc(s.bindkey)}</span><span>${bkPill}</span>` : ""}
      <span>${esc(s.latency)}</span><span class="num">p50 ${fmtMs(dev.p50_ms)} · p95 ${fmtMs(dev.p95_ms)} ${esc(s.ms)}${dev.circuit === "open" ? ` · <span class="err">${esc(s.circuit_open)}</span>` : ""}</span>
      ${(dev.fallbacks || []).length ? `<span>${esc(s.fallbacks)}</span><span>${dev.fallbacks.map((f) => esc(pathLabel(f))).join(" → ")}</span>` : ""}
    </div></div>`, `<span class="f1"></span>${db("copy_txt", `${icon("text-box-outline", 13)}${esc(s.copy_summary)}`, { cls: "btn sm mi-copy-btn", attrs: `data-txt="${esc(diagSummary)}"` })}`);
    const haCardGroup = isHaCard ? iosGroup(icon("plus", 15), esc(isZh ? "已有 HA 实体卡片" : "Pinned HA Entity Card"), `<div class="ios-row"><div class="ios-info"><b><code>${esc(dev.ha_entity_id || "")}</code></b><small>${esc(isZh ? "直接复用原有 HA 实体与服务，不新建重复实体或 HomeKit 桥接。" : "Reuses existing HA entity & services without duplicates or extra HomeKit bridges.")}</small></div></div><div class="ios-row"><div class="acts"><button type="button" class="btn sm danger-ghost" data-a="lazy" data-mod="device" data-fn="ha_ent_delete" data-eid="${esc(dev.ha_entity_id || String(dev.did || "").replace(/^ha_ent:/, ""))}">${icon("delete-outline", 14)}${esc(isZh ? "从 UniHome 主页移除卡片（保留原实体）" : "Remove Card from UniHome (Keep HA Entity)")}</button></div></div>`) : "";
    activeBody = `${devSetGroup}${noiseFold}${haCardGroup}${lgDevGroup}${genGroup}${netGroup}${infoGroup}${toolsGroup}${rawFold}`;
  }

  const isFav = !!(panel && panel._favs && panel._favs.has(dev.did));
  const lgRet = d.lg_return && (d.lg_return.devDid || d.lg_return.devCfg) ? d.lg_return : null;
  const lgBackTitle = lgRet
    ? (lgRet.devCfg
        ? `${s.lg_return_editor}${lgRet.label ? ` · ${lgRet.label}` : ""}`
        : `${s.lg_return_group}${lgRet.label ? ` · ${lgRet.label}` : ""}`)
    : "";
  const lgBackBar = lgRet
    ? `<div class="dlg-backbar"><button type="button" class="btn sm dlg-back-btn" data-a="lazy" data-mod="device" data-fn="lg_return">${icon("chevron-right", 15, "lg-back-ic")}<span>${esc(lgBackTitle)}</span></button>${lgRet.memberEid ? `<small class="dlg-back-eid muted"><code>${esc(lgRet.memberEid)}</code></small>` : ""}</div>`
    : "";

  return `<div class="dlg-shell ${active ? "lit" : ""}" style="--dlg-acc:${accVar}">
    <div class="dlg-grab" aria-hidden="true"></div>
    <div class="mi-topbar">
      <div class="dlg-ic ${active ? "act" : ""}">${icon(deviceIcon ? deviceIcon(dev, active) : "devices", 23)}</div>
      <div class="dlg-hd-txt">
        <h1 id="uh-dev-title">${esc(dev.name || dev.did)}</h1>
        <div class="dlg-sub">
          <span>${esc(dev.room || s.room_none)}</span>
          <span class="pill ${dev.online ? "ok" : (dev.pending_reset ? "warn" : "err")}">${esc(dev.online ? s.online : (dev.pending_reset ? (isZh ? "已重置 · 待重绑自愈" : "Reset · Pending Rebind") : s.offline))}</span>
          ${dev.path && !dev.pending_reset ? `<span class="badge ${locCode}" title="${esc(whyText)}">${esc(pathLabel(dev.path))}${dev.p50_ms != null ? ` · ${fmtMs(dev.p50_ms)} ${esc(s.ms)}` : ""}</span>` : ""}
        </div>
      </div>
      <button type="button" id="uh-dev-fav" class="dlg-fav ${isFav ? "on" : ""}" data-a="fav" data-did="${esc(dev.did)}" aria-pressed="${isFav}" title="${esc(s.fav)}" aria-label="${esc(s.fav)}">${isFav ? icon("check", 17) : icon("plus", 17)}</button>
      <button type="button" class="dlg-close" data-a="dev_close" title="${esc(s.close)}" aria-label="${esc(s.close)}">${icon("close", 18)}</button>
    </div>
    ${lgBackBar}
    <div class="dev-tabs" role="tablist" aria-label="${esc(dev.name || dev.did)}">
      ${tabs.map(([id, ic, label, cnt]) => {
        const sel = id === activeTab;
        return `<button type="button" role="tab" id="uh-tab-${id}" aria-selected="${sel}" aria-controls="uh-tp-${id}" tabindex="${sel ? "0" : "-1"}" data-a="lazy" data-mod="device" data-fn="tab" data-tab="${id}">${icon(ic, 15)}<span>${esc(label)}</span>${cnt ? `<span class="tcnt">${cnt}</span>` : ""}</button>`;
      }).join("")}
    </div>
    <div class="dlg-body">
      ${dev.pending_reset ? `<div class="banner warn" style="margin:0;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap"><span>${esc(isZh ? "已检测到设备恢复出厂并冻结保存名称、房间、实体 ID 与开关设置。请在米家 App 同账号重新添加，系统将自动完成自愈恢复。" : "Factory reset detected; name, room, entity IDs, and switch settings are frozen. Re-add in Mi Home under the same account to auto-restore.")}</span><button type="button" class="btn sm pri" data-a="lazy" data-mod="root" data-fn="ble_self_heal">${icon("refresh", 14)}${esc(isZh ? "立即同步恢复" : "Sync & Restore")}</button></div>` : ""}
      ${tabs.map(([id]) => `<div role="tabpanel" id="uh-tp-${id}" aria-labelledby="uh-tab-${id}" ${id === activeTab ? "" : "hidden"}>${id === activeTab ? activeBody : ""}</div>`).join("")}
    </div>
  </div>`;
}

function _orderedPrefsRooms(panel) {
  const dp = panel?._dp || {};
  const { homes, byHome, unassignedRooms } = _collectHomeRoomCatalog(panel);
  if (homes.length > 1) {
    const items = [];
    for (const h of homes) {
      for (const r of [...(byHome.get(h) || [])]) items.push(`${h} · ${r}`);
    }
    const covered = new Set();
    for (const rs of byHome.values()) for (const r of rs) covered.add(r);
    for (const r of [...unassignedRooms]) {
      if (!covered.has(r)) items.push(r);
    }
    if (typeof panel?._rmCmp === "function") return items.sort((a, b) => panel._rmCmp(a, b, ""));
    const ro = Array.isArray(dp.ro) ? dp.ro : [];
    return items.sort((a, b) => {
      const ia = ro.indexOf(a), ib = ro.indexOf(b);
      if ((ia >= 0 || ib >= 0) && ia !== ib) return (ia < 0 ? 1e9 : ia) - (ib < 0 ? 1e9 : ib);
      return a.localeCompare(b, "zh-CN");
    });
  }
  const rooms = [...(panel?._s?.rooms || [])];
  if (typeof panel?._rmCmp === "function") return rooms.sort((a, b) => panel._rmCmp(a, b));
  const ro = Array.isArray(dp.ro) ? dp.ro : [];
  return rooms.sort((a, b) => {
    const ia = ro.indexOf(a), ib = ro.indexOf(b);
    if ((ia >= 0 || ib >= 0) && ia !== ib) return (ia < 0 ? 1e9 : ia) - (ib < 0 ? 1e9 : ib);
    return a.localeCompare(b, "zh-CN");
  });
}

function _lightModeCaps(attrs, domain, isZh) {
  const caps = [];
  if (domain === "switch") return [isZh ? "开关" : "Switch"];
  const ms = Array.isArray(attrs?.supported_color_modes) ? attrs.supported_color_modes : [];
  if (ms.some((m) => ["rgb", "hs", "xy", "rgbw", "rgbww"].includes(m))) caps.push(isZh ? "彩光" : "RGB");
  if (ms.includes("color_temp")) caps.push(isZh ? "色温" : "CCT");
  if (ms.some((m) => ["brightness", "color_temp", "white"].includes(m))) caps.push(isZh ? "调光" : "Dim");
  if (!caps.length) caps.push(isZh ? "开关" : "On/Off");
  return caps;
}

function _authorizedDevices(panel) {
  if (Array.isArray(panel?._devs)) return panel._devs;
  const raw = panel?._s?.devices;
  return Array.isArray(raw) ? raw.filter((d) => d && !d.excluded) : [];
}

function _buildLightGroupMemberMap(panel) {
  const devs = Array.isArray(panel?._devs) ? panel._devs : null;
  const v = panel?._3 ?? 0;
  const hit = panel && typeof panel === "object" ? _LG_MAP_CACHE.get(panel) : null;
  if (devs && hit && hit.devs === devs && hit.v === v) return hit.val;
  const byEid = new Map();
  for (const dev of _authorizedDevices(panel)) {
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

function resolveLightGroupMember(panel, rawEid) {
  const eid = String(rawEid || "").trim().toLowerCase();
  if (!eid) return null;
  const hit = _buildLightGroupMemberMap(panel).get(eid);
  return hit && hit.dev?.did ? hit : null;
}

function _formatMemberLabel(ref, st, eid, isZh) {
  if (!ref) return st?.attributes?.friendly_name || eid;
  const devName = ref.dev?.name || "";
  const entClean = ref.ent ? cleanEntName(ref.ent, isZh, devName) : "";
  if (devName && entClean && entClean !== devName && !["照明开关", "电源开关", "开关", "Light", "light", "Switch", "switch"].includes(entClean)) {
    return `${devName} · ${entClean}`;
  }
  return devName || entClean || eid;
}

function _cloneLgDraft(src) {
  const out = {};
  if (!src || typeof src !== "object") return out;
  for (const [k, v] of Object.entries(src)) {
    if (k === "lg_return" || k === "rtc_eid" || k === "rtc_state" || k === "rtc_err") continue;
    out[k] = Array.isArray(v) ? [...v] : v;
  }
  return out;
}

const _LIGHT_SW_RE = /灯|light|lamp|strip|bulb|downlight|ceiling|spot|night|筒灯|射灯|台灯|灯带|吸顶灯/i;
const _SKIP_SW_RE = /lock|led|indicator|wireless|flex|inching|童锁|指示灯|无线|凌动|夜视|补光/i;

function _lightGroupCandEid(dev, e) {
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

function collectLightGroupCandidates(panel, isZh = true) {
  const devs = Array.isArray(panel?._devs) ? panel._devs : null;
  const v = panel?._3 ?? 0;
  const hit = panel && typeof panel === "object" ? _LG_CAND_CACHE.get(panel) : null;
  const slot = isZh ? "zh" : "en";
  if (devs && hit && hit.devs === devs && hit.v === v && hit[slot]) return hit[slot];
  const allDevs = devs || _authorizedDevices(panel);
  const states = panel?._hass?.states || {};
  const seen = new Set();
  const out = [];
  for (const dev of allDevs) {
    if (!dev || String(dev.did || "").startsWith("group.") || dev.protocol === "light_group" || dev.protocol === "mesh_group") continue;
    for (const e of dev.entities || []) {
      const eid = _lightGroupCandEid(dev, e);
      if (!eid || seen.has(eid)) continue;
      const dom = eid.startsWith("switch.") ? "switch" : "light";
      seen.add(eid);
      const st = states[eid];
      const attrs = st?.attributes || e.attributes || {};
      const entClean = cleanEntName(e, isZh, dev.name);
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
        caps: _lightModeCaps(attrs, dom, isZh),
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

function renderLightGroupMembersControl(dev, panel, esc, icon, isZh, mode = "control") {
  const s = loc(isZh ? "zh" : "en");
  const isSettings = mode === "settings";
  const eids = Array.isArray(dev.light_group_entities) && dev.light_group_entities.length
    ? dev.light_group_entities
    : (dev.entities?.[0]?.attributes?.entity_id || []);
  if (!Array.isArray(eids) || !eids.length) return "";
  const states = panel?._hass?.states || {};
  const byEid = _buildLightGroupMemberMap(panel);
  const rows = eids.map((rawEid) => {
    const eid = String(rawEid || "").trim().toLowerCase();
    const ref = byEid.get(eid) || null;
    const st = states[eid] || states[rawEid];
    const dom = eid.startsWith("switch.") ? "switch" : "light";
    const isOn = st?.state === "on";
    const unavail = !st || st.state === "unavailable" || (ref && ref.dev.online === false);
    const br = isOn && st?.attributes?.brightness != null ? ` ${Math.round((st.attributes.brightness / 255) * 100)}%` : "";
    const label = _formatMemberLabel(ref, st, eid || rawEid, isZh);
    const subParts = [];
    if (ref?.dev?.room) subParts.push(esc(ref.dev.room));
    if (!ref) subParts.push(`<span class="err">${esc(s.lg_member_unavail_tag)}</span>`);
    if (!subParts.length || !ref || (ref.dev.entities || []).filter((e) => e.platform === "switch" || e.platform === "light").length > 1) {
      subParts.push(`<code>${esc(eid || rawEid)}</code>`);
    }
    const setAria = `${s.lg_member_set}: ${label}`;
    return `<div class="ios-row lg-mem-row"><div class="ios-row-top lg-mem-top">
      <div class="ios-ic">${icon("lightbulb", 17, isOn ? "pri" : "muted")}</div>
      <div class="ios-info"><b>${esc(label)}</b><small>${subParts.join(" · ")}</small></div>
      <div class="lg-mem-acts">
        <span class="pill ${unavail ? "err" : (isOn ? "ok" : "")}">${esc(unavail ? (isZh ? "离线" : "Unavailable") : (isOn ? `${isZh ? "已开启" : "On"}${br}` : (isZh ? "已关闭" : "Off")))}</span>
        <button type="button" class="btn sm${isSettings ? " pri" : ""} lg-set-btn" data-a="lazy" data-mod="device" data-fn="lg_member_settings" data-eid="${esc(eid || rawEid)}" title="${esc(ref ? s.lg_member_set_tip : s.lg_member_missing)}" aria-label="${esc(setAria)}">${icon("cog-outline", 14)}<span>${esc(s.lg_member_set)}</span></button>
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

function renderLightGroupFormBody({ draft, candidates, rooms, esc, icon, isZh, gid = "", showCancel = true, panel = null }) {
  const s = loc(isZh ? "zh" : "en");
  const selectedList = (Array.isArray(draft.lg_selected) ? draft.lg_selected : []).map((x) => String(x || "").trim().toLowerCase()).filter(Boolean);
  const selected = new Set(selectedList);
  const filterRoom = String(draft.lg_filter_room || "");
  const allMode = !!draft.lg_all_mode;
  const syncOnOff = !!draft.lg_sync_on_off;
  const hideMembers = !!draft.lg_hide_members;
  const visible = filterRoom ? candidates.filter((c) => c.room === filterRoom) : candidates;
  const visibleSet = new Set(visible.map((c) => c.entity_id));
  const candByEid = new Map(candidates.map((c) => [c.entity_id, c]));
  const byEid = panel ? _buildLightGroupMemberMap(panel) : new Map();
  const states = panel?._hass?.states || {};
  const roomCounts = new Map();
  for (const c of candidates) {
    if (c.room) roomCounts.set(c.room, (roomCounts.get(c.room) || 0) + 1);
  }
  const candRooms = [...roomCounts.keys()].sort((a, b) => a.localeCompare(b, "zh-CN"));
  const renderPickRow = (item, chk) => {
    const eid = item.entity_id;
    const ref = item.ref !== undefined ? item.ref : (byEid.get(eid) || null);
    const missing = panel && !ref;
    const setAria = `${s.lg_member_set}: ${item.name}`;
    const capsBadge = item.caps && item.caps.length ? `<span class="pill">${esc(item.caps.join("/"))}</span>` : "";
    const metaSub = `${item.room ? `${esc(item.room)} · ` : ""}${missing ? `<span class="err">${esc(s.lg_member_unavail_tag)}</span> · ` : ""}<code>${esc(eid)}</code>`;
    return `<div class="lg-pick-row ${chk ? "sel" : ""}">
      <div class="lg-pick" role="checkbox" aria-checked="${chk}" tabindex="0" data-a="lazy" data-mod="device" data-fn="lg_toggle_ent" data-eid="${esc(eid)}">
        <input type="checkbox" ${chk ? "checked" : ""} tabindex="-1" style="pointer-events:none">
        <span class="lg-meta"><b>${esc(item.name)}</b><small class="muted">${metaSub}</small></span>
        ${capsBadge}
      </div>
      ${chk ? `<button type="button" class="btn sm lg-set-btn" data-a="lazy" data-mod="device" data-fn="lg_member_settings" data-eid="${esc(eid)}" title="${esc(missing ? s.lg_member_missing : s.lg_member_set_tip)}" aria-label="${esc(setAria)}">${icon("cog-outline", 14)}<span>${esc(s.lg_member_set)}</span></button>` : ""}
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
      name: _formatMemberLabel(ref, st, eid, isZh),
      room: String(ref?.dev?.room || "").trim(),
      caps: ref ? _lightModeCaps(st?.attributes || ref.ent?.attributes || {}, dom, isZh) : [],
      ref,
    };
  });
  const extraSelHtml = extraSelected.length
    ? `<div class="lg-sel-extra"><small class="muted">${esc(s.lg_selected_other)} (${extraSelected.length})</small><div class="lg-list">${extraSelected.map((c) => renderPickRow(c, true)).join("")}</div></div>`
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

function renderDeviceLightGroupSection(dev, panel, d, esc, icon, isZh) {
  const isGroup = dev.protocol === "light_group" || String(dev.did || "").startsWith("group.uh_");
  if (isGroup) {
    const candidates = collectLightGroupCandidates(panel, isZh);
    const rooms = _orderedPrefsRooms(panel);
    const gid = String(dev.light_group_id || String(dev.did || "").replace(/^group\.uh_/, ""));
    if (d.lg_id !== gid) {
      Object.assign(d, {
        lg_id: gid,
        lg_name: dev.name || gid,
        lg_room: dev.room || "",
        lg_all_mode: !!dev.light_group_all_mode,
        lg_sync_on_off: !!dev.light_group_sync_on_off,
        lg_hide_members: !!dev.light_group_hide_members,
        lg_filter_room: dev.room || "",
        lg_selected: Array.isArray(dev.light_group_entities) ? [...dev.light_group_entities] : [],
      });
    }
    return iosGroup(
      icon("lightbulb", 15),
      esc(isZh ? "灯组成员与联动规则" : "Light Group Members & Mode"),
      renderLightGroupFormBody({ draft: d, candidates, rooms, esc, icon, isZh, gid, showCancel: false, panel }),
    );
  }
  if (dev.excluded || String(dev.did || "").startsWith("group.") || dev.protocol === "light_group" || dev.protocol === "mesh_group") return "";
  const devEids = new Set();
  let isCand = false;
  for (const e of dev.entities || []) {
    if (e.disabled) continue;
    const eid = String(e.entity_id || "").trim().toLowerCase();
    if (!eid || (!eid.startsWith("light.") && !eid.startsWith("switch."))) continue;
    devEids.add(eid);
    if (!isCand && _lightGroupCandEid(dev, e)) isCand = true;
  }
  if (!isCand) return "";
  const allDevs = panel?._devs || panel?._s?.devices || [];
  const joinedGroups = allDevs.filter((x) => {
    if (x.protocol !== "light_group" && !String(x.did || "").startsWith("group.uh_")) return false;
    const ms = new Set((x.group_members || []).map(String));
    const es = new Set((x.light_group_entities || []).map((e) => String(e).toLowerCase()));
    return ms.has(dev.did) || [...devEids].some((eid) => es.has(eid));
  });
  const rowsHtml = joinedGroups.map((g) => `<div class="ios-row ptr" data-a="lazy" data-mod="device" data-fn="open_did" data-did="${esc(g.did)}"><div class="ios-row-top"><div class="ios-ic">${icon("lightbulb", 16, "pri")}</div><div class="ios-info"><b>${esc(g.name || g.did)}</b><small>${esc(g.room || (isZh ? "未分配房间" : "No room"))} · ${(g.light_group_entities || g.group_members || []).length} ${esc(isZh ? "盏灯" : "lights")}${g.light_group_sync_on_off ? ` · ${isZh ? "共同开关" : "Joint Sync"}` : ""}${g.light_group_hide_members ? ` · ${isZh ? "仅暴露灯组" : "HA Group-Only"}` : ""}</small></div>${icon("chevron-right", 16, "muted mi-rtl-flip")}</div></div>`).join("");
  return iosGroup(
    icon("lightbulb", 15),
    esc(isZh ? "联动灯组" : "Light Groups"),
    `${rowsHtml}<div class="ios-row"><div class="acts"><button type="button" class="btn sm pri" data-a="lazy" data-mod="device" data-fn="lg_open_from_dev" data-did="${esc(dev.did)}">${icon("plus", 14)}${esc(isZh ? "以此灯创建 / 管理灯组" : "Create / Manage Light Group")}</button></div></div>`,
  );
}

const _SUPPORTED_HA_ENT_DOMAINS = new Set([
  "cover", "switch", "light", "fan", "climate", "water_heater", "lock", "button",
  "vacuum", "humidifier", "media_player", "valve", "sensor", "binary_sensor",
  "number", "select", "input_boolean", "input_button",
]);

function _collectExistingHaEntityCandidates(panel, isZh, draft) {
  const states = panel?._hass?.states || {};
  const allDevs = panel?._devs || panel?._s?.devices || [];
  const nativeEids = new Set();
  const pinnedMap = new Map();
  for (const dev of allDevs) {
    const isCard = Boolean(dev && (dev.ha_entity_card || dev.protocol === "ha_entity"));
    if (isCard) {
      const eid = String(dev.ha_entity_id || String(dev.did || "").replace(/^ha_ent:/, "")).trim().toLowerCase();
      if (eid) pinnedMap.set(eid, dev);
      continue;
    }
    for (const ent of dev?.entities || []) {
      const eid = String(ent?.entity_id || "").trim().toLowerCase();
      if (eid) nativeEids.add(eid);
    }
  }
  const q = String(draft?.ha_ent_q || "").trim().toLowerCase();
  const domFilter = String(draft?.ha_ent_dom || "all").trim().toLowerCase();
  const mainDoms = new Set(["cover", "switch", "light", "fan", "climate", "lock", "button", "sensor", "binary_sensor"]);
  const domainRank = (dom) => (dom === "cover" ? 0 : (dom === "switch" || dom === "light" || dom === "lock" || dom === "climate" ? 1 : 2));
  const out = [];
  for (const [rawEid, st] of Object.entries(states)) {
    const eid = String(rawEid || "").trim().toLowerCase();
    if (!eid || nativeEids.has(eid)) continue;
    const dot = eid.indexOf(".");
    if (dot <= 0) continue;
    const dom = eid.slice(0, dot);
    if (!_SUPPORTED_HA_ENT_DOMAINS.has(dom)) continue;
    if (domFilter !== "all") {
      if (domFilter === "other") {
        if (mainDoms.has(dom)) continue;
      } else if (dom !== domFilter) {
        continue;
      }
    }
    const name = String(st?.attributes?.friendly_name || "").trim() || eid;
    if (q && !eid.includes(q) && !name.toLowerCase().includes(q)) continue;
    out.push({
      entity_id: eid,
      domain: dom,
      name,
      state: String(st?.state ?? "unknown"),
      assumed: Boolean(st?.attributes?.assumed_state),
      pinned: pinnedMap.has(eid),
      pinnedDev: pinnedMap.get(eid) || null,
    });
  }
  out.sort((a, b) => (a.pinned !== b.pinned ? (a.pinned ? 1 : -1) : domainRank(a.domain) - domainRank(b.domain) || a.name.localeCompare(b.name, isZh ? "zh-CN" : "en")));
  return { items: out, pinned: [...pinnedMap.values()] };
}

export function renderDevicePrefsDialog({ panel, esc = _esc, icon, lang }) {
  const isZh = isZhLang(lang);
  const dp = panel?._dp || { dh: "", lg: 0, hs: 0, ro: [] };
  const draft = lazyDraft(panel, "device");
  const homes = typeof panel?._homes === "function" ? panel._homes() : [];
  const rooms = _orderedPrefsRooms(panel);
  const allDevs = panel?._devs || panel?._s?.devices || [];
  const lgGroups = allDevs.filter((x) => String(x.did || "").startsWith("group.uh_") || x.protocol === "light_group");
  const candidates = collectLightGroupCandidates(panel, isZh);
  const byRoom = new Map();
  for (const c of candidates) {
    if (!c.room) continue;
    const arr = byRoom.get(c.room) || [];
    arr.push(c);
    byRoom.set(c.room, arr);
  }
  const quickRooms = [...byRoom.entries()].filter(([, arr]) => arr.length >= 2).sort((a, b) => b[1].length - a[1].length);
  const lgListHtml = lgGroups.length
    ? lgGroups.map((g) => {
        const gid = String(g.light_group_id || String(g.did || "").replace(/^group\.uh_/, ""));
        const mCnt = (g.light_group_entities || g.group_members || []).length;
        return `<div class="ios-row"><div class="ios-row-top">
          <div class="ios-ic">${icon("lightbulb", 17, g.online ? "pri" : "muted")}</div>
          <div class="ios-info"><b>${esc(g.name || g.did)}</b><small>${esc(g.room || (isZh ? "自动房间" : "Auto room"))} · ${mCnt} ${esc(isZh ? "盏灯" : "lights")}${g.light_group_all_mode ? ` · ${isZh ? "全开判定" : "All-On"}` : ""}${g.light_group_sync_on_off ? ` · ${isZh ? "共同开关" : "Joint Sync"}` : ""}${g.light_group_hide_members ? ` · ${isZh ? "仅暴露灯组" : "HA Group-Only"}` : ""}</small></div>
          <div class="acts" style="display:flex;gap:4px">
            <button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="open_did" data-did="${esc(g.did)}">${esc(isZh ? "控制" : "Control")}</button>
            <button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="lg_edit" data-gid="${esc(gid)}">${esc(isZh ? "编辑" : "Edit")}</button>
            <button type="button" class="btn sm danger-ghost" data-a="lazy" data-mod="device" data-fn="lg_delete" data-gid="${esc(gid)}">${icon("delete-outline", 14)}</button>
          </div>
        </div></div>`;
      }).join("")
    : `<div class="ios-row"><div class="ios-info"><small>${esc(isZh ? "暂未创建自定义灯组，点右侧「+ 新建灯组」或下方同房间快捷建组。" : "No custom light groups yet. Use '+ New Group' or a room preset below.")}</small></div></div>`;
  const quickRoomHtml = quickRooms.length
    ? `<div class="ios-row"><div style="display:grid;gap:6px"><small class="muted">${esc(isZh ? "同房间一键建组：" : "1-click room presets:")}</small><div class="lg-chips">${quickRooms.map(([rm, items]) => `<button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="lg_room_quick" data-room="${esc(rm)}">${icon("plus", 13)}${esc(rm)} (${items.length})</button>`).join("")}</div></div></div>`
    : "";
  const lgEditorHtml = draft.lg_editing ? renderLightGroupFormBody({ draft, candidates, rooms, esc, icon, isZh, gid: String(draft.lg_id || ""), showCancel: true, panel }) : "";
  const { items: haEntItems, pinned: haPinned } = _collectExistingHaEntityCandidates(panel, isZh, draft);
  const haDomTabs = [
    ["all", isZh ? "全部" : "All"],
    ["cover", isZh ? "门控 / 窗帘" : "Cover"],
    ["switch", isZh ? "开关" : "Switch"],
    ["light", isZh ? "灯光" : "Light"],
    ["climate", isZh ? "空调" : "Climate"],
    ["fan", isZh ? "风扇" : "Fan"],
    ["lock", isZh ? "门锁" : "Lock"],
    ["button", isZh ? "按钮" : "Button"],
    ["sensor", isZh ? "传感器" : "Sensor"],
    ["other", isZh ? "其他" : "Other"],
  ];
  const curHaDom = String(draft.ha_ent_dom || "all");
  const haPinnedHtml = haPinned.length
    ? haPinned.map((g) => {
        const eid = String(g.ha_entity_id || String(g.did || "").replace(/^ha_ent:/, ""));
        return `<div class="ios-row"><div class="ios-row-top">
          <div class="ios-ic">${icon("plus", 16, g.online ? "pri" : "muted")}</div>
          <div class="ios-info"><b>${esc(g.name || eid)}</b><small><code>${esc(eid)}</code>${g.room ? ` · ${esc(g.room)}` : ""}</small></div>
          <div class="acts" style="display:flex;gap:4px">
            <button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="open_did" data-did="${esc(g.did)}">${esc(isZh ? "控制" : "Control")}</button>
            <button type="button" class="btn sm danger-ghost" data-a="lazy" data-mod="device" data-fn="ha_ent_delete" data-eid="${esc(eid)}" aria-label="${esc(isZh ? "移除卡片" : "Remove")}">${icon("delete-outline", 14)}</button>
          </div>
        </div></div>`;
      }).join("")
    : "";
  const haCandRows = haEntItems.slice(0, 40).map((it) => {
    const stateDesc = it.assumed
      ? (isZh ? `估算 · ${it.state}` : `Assumed · ${it.state}`)
      : (it.state === "unknown" ? (isZh ? "未确认" : "Unconfirmed") : it.state);
    return `<div class="ios-row"><div class="ios-row-top">
      <div class="ios-info"><b>${esc(it.name)}</b><small><code>${esc(it.entity_id)}</code> · ${esc(stateDesc)}</small></div>
      ${it.pinned
        ? `<button type="button" class="btn sm danger-ghost" data-a="lazy" data-mod="device" data-fn="ha_ent_delete" data-eid="${esc(it.entity_id)}">${esc(isZh ? "移除" : "Remove")}</button>`
        : `<button type="button" class="btn sm pri" data-a="lazy" data-mod="device" data-fn="ha_ent_add" data-eid="${esc(it.entity_id)}">${icon("plus", 14)}${esc(isZh ? "添加" : "Add")}</button>`}
    </div></div>`;
  }).join("");
  const haEntGroupHtml = `<div class="ios-group">
    <div class="ios-hd">${icon("plus", 15)}${esc(isZh ? "添加已有 HA 实体卡片" : "Add Existing HA Entity Cards")}<span style="flex:1"></span><span class="muted num">${haEntItems.length}</span></div>
    <div class="ios-row hint"><small class="muted">${esc(isZh ? "搜索并添加其他集成或 YAML（如 MQTT cover）创建的已有实体，无需关联设备；直接复用原实体，不产生重复实体或 HomeKit 桥接，移除不影响原自动化。" : "Search & pin existing HA entities (including YAML/MQTT entities without device_id). Reuses original entities with no duplicates or extra HomeKit bridges.")}</small></div>
    ${haPinnedHtml}
    <div class="ios-row"><div class="raw-grid">
      ${fieldHtml(esc(isZh ? "搜索名称 / 实体 ID" : "Search name or entity_id"), `<input type="search" data-bind="lazy.device.ha_ent_q" value="${esc(draft.ha_ent_q || "")}" placeholder="${esc(isZh ? "例如：cover.garage 或 车库门" : "e.g. cover.garage")}">`)}
      ${fieldHtml(esc(isZh ? "指定房间（可选）" : "Assign room (optional)"), `<input type="text" list="uh-ha-ent-rooms" data-bind="lazy.device.ha_ent_room" value="${esc(draft.ha_ent_room || "")}" placeholder="${esc(isZh ? "留空则按 HA 区域" : "Auto from HA area")}"><datalist id="uh-ha-ent-rooms">${rooms.map((r) => `<option value="${esc(r.includes(" · ") ? r.split(" · ").pop() : r)}"></option>`).join("")}</datalist>`)}
    </div><div class="lg-chips" style="margin-top:8px">${haDomTabs.map(([dm, lb]) => `<button type="button" class="btn sm ${curHaDom === dm ? "pri" : ""}" data-a="lazy" data-mod="device" data-fn="ha_ent_filter_dom" data-dom="${esc(dm)}">${esc(lb)}</button>`).join("")}</div></div>
    ${haCandRows || `<div class="ios-row"><div class="ios-info"><small>${esc(isZh ? "没有匹配的 HA 实体，请尝试清空筛选条件或更换关键词。" : "No matching HA entities found.")}</small></div></div>`}
  </div>`;
  const lgModes = [
    [0, isZh ? "全部灯光" : "All lights"],
    [1, isZh ? "隐藏灯组内单灯" : "Hide grouped lights"],
    [2, isZh ? "只显示灯组" : "Light groups only"],
  ];
  const homeSelect = homes.length > 0
    ? `<div class="ios-row"><div class="ios-row-top"><div class="ios-ic">${icon("home-automation", 18)}</div><div class="ios-info"><b>${isZh ? "默认显示家庭" : "Default Home"}</b><small>${isZh ? "多家庭时打开设备页默认选中该家庭" : "Selected automatically on Devices view"}</small></div><select data-ch="dev_ctl" data-mode="prefs_home">${opt("", isZh ? "全部家庭" : "All homes", !dp.dh, false, esc)}${homes.map((h) => opt(h, h, dp.dh === h, false, esc)).join("")}</select></div></div>`
    : `<div class="ios-row"><div class="ios-row-top"><div class="ios-ic">${icon("home-automation", 18)}</div><div class="ios-info"><b>${isZh ? "默认显示家庭" : "Default Home"}</b><small>${isZh ? "仅单个家庭时无需切换，已自动显示当前家庭" : "Single home detected; auto-selected"}</small></div></div></div>`;
  const roomRows = rooms.length
    ? rooms.map((rm, idx) => {
        const dispRm = homes.length > 1 && rm.includes(" · ") ? rm.replace(" · ", " - ") : rm;
        return `<div class="ios-row"><div class="ios-row-top"><div class="ios-info"><b>${esc(dispRm)}</b></div><div class="acts" style="display:flex;gap:4px">
        <button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="prefs_room_move" data-room="${esc(rm)}" data-dir="top" ${idx === 0 ? "disabled" : ""} title="${isZh ? "置顶" : "Top"}">${isZh ? "置顶" : "Top"}</button>
        <button type="button" class="ib" data-a="lazy" data-mod="device" data-fn="prefs_room_move" data-room="${esc(rm)}" data-dir="up" ${idx === 0 ? "disabled" : ""} aria-label="${isZh ? "上移" : "Move up"}">${icon("arrow-up", 16)}</button>
        <button type="button" class="ib" data-a="lazy" data-mod="device" data-fn="prefs_room_move" data-room="${esc(rm)}" data-dir="down" ${idx === rooms.length - 1 ? "disabled" : ""} aria-label="${isZh ? "下移" : "Move down"}">${icon("arrow-down", 16)}</button>
      </div></div></div>`;
      }).join("")
    : `<div class="ios-row"><div class="ios-info"><small>${isZh ? "暂无已分配房间" : "No rooms found"}</small></div></div>`;

  return `<div class="dlg-shell">
    <div class="dlg-grab" aria-hidden="true"></div>
    <div class="mi-topbar">
      <div class="dlg-ic act">${icon("tune", 22)}</div>
      <div class="dlg-hd-txt">
        <h1 id="uh-dev-title">${isZh ? "设备页显示配置" : "Devices View Preferences"}</h1>
        <div class="dlg-sub"><span>${isZh ? "本地保存于当前浏览器，随时可调整" : "Saved locally in this browser"}</span></div>
      </div>
      <button type="button" class="dlg-close" data-a="dev_close" title="${isZh ? "关闭" : "Close"}" aria-label="${isZh ? "关闭" : "Close"}">${icon("close", 18)}</button>
    </div>
    <div class="dlg-body">
      ${draft.ha_ent_picker ? haEntGroupHtml : ""}
      <div class="ios-group">
        <div class="ios-hd">${icon("home-automation", 15)}${isZh ? "家庭与设备过滤" : "Home & Device Filters"}</div>
        ${homeSelect}
        <div class="ios-row"><div class="ios-row-top"><div class="ios-ic">${icon("lightbulb", 18)}</div><div class="ios-info"><b>${isZh ? "灯组与单灯显示" : "Light Group Display"}</b><small>${isZh ? "隐藏已加入灯组或同房间灯组内的单灯，或只显示灯组" : "Hide member lights or show light groups only"}</small></div></div>
          <div class="mi-seg-grid">${lgModes.map(([val, lbl]) => `<button type="button" class="mi-seg-btn ${Number(dp.lg || 0) === val ? "on" : ""}" data-a="lazy" data-mod="device" data-fn="prefs_lg" data-val="${val}">${esc(lbl)}</button>`).join("")}</div>
        </div>
        <div class="ios-row"><div class="ios-row-top"><div class="ios-ic">${icon("toggle-switch", 18)}</div><div class="ios-info"><b>${isZh ? "隐藏「开关」类设备" : "Hide Switch Devices"}</b><small>${isZh ? "默认隐藏开关卡片，点击分类标签仍可查看" : "Hide switch cards in room list; category filter still works"}</small></div>
          <label><input type="checkbox" role="switch" class="sw" data-ch="dev_ctl" data-mode="prefs_hs" ${dp.hs ? "checked" : ""}></label>
        </div></div>
      </div>
      ${!draft.ha_ent_picker ? haEntGroupHtml : ""}
      <div class="ios-group">
        <div class="ios-hd">${icon("lightbulb", 15)}${esc(isZh ? "灯组配置与管理" : "Light Group Manager")}<span style="flex:1"></span><button type="button" class="btn sm pri" data-a="lazy" data-mod="device" data-fn="lg_new">${icon("plus", 14)}${esc(isZh ? "新建灯组" : "New Group")}</button></div>
        ${lgListHtml}
        ${quickRoomHtml}
        ${lgEditorHtml}
      </div>
      <div class="ios-group prefs-rooms">
        <div class="ios-hd">${icon("view-dashboard-outline", 15)}${isZh ? (homes.length > 1 ? "房间排序（家庭 - 房间）" : "房间排序") : (homes.length > 1 ? "Room Order (Home - Room)" : "Room Order")}<span style="flex:1"></span><button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="prefs_room_reset">${isZh ? "恢复默认排序" : "Reset order"}</button></div>
        ${roomRows}
      </div>
    </div>
    <div class="dlg-foot">
      <button type="button" class="btn sm" data-a="lazy" data-mod="device" data-fn="prefs_reset_all">${isZh ? "重置全部配置" : "Reset All"}</button>
      <button type="button" class="btn sm pri" data-a="dev_close">${isZh ? "完成" : "Done"}</button>
    </div>
  </div>`;
}

function closeDlg(panel) {
  stopAllHaWebRtc("dlg:", panel);
  panel._s.devDid = "";
  const devDraft = panel._s?.lazyDraft?.device;
  if (devDraft) {
    for (const k of ["lg_return", "dev_clip_playing", "dev_clip_poster", "dev_clip_title", "dev_clip_did", "dev_clip_del_confirm"]) {
      delete devDraft[k];
    }
  }
  panel._tsC = null;
  if (panel._closeDlg) panel._closeDlg();
  else if (panel._dlg && panel._dlg.open) panel._dlg.close();
}

function setMiotCurVal(panel, did, siid, piid, val) {
  const dev = (panel._s.devices || []).find((x) => x.did === did);
  const ent = dev && (dev.entities || []).find((e) => e.siid === Number(siid) && e.piid === Number(piid));
  if (ent) ent.cur_val = val;
}

const _ACT_SVC = {
  light_kt: ["light", "turn_on", (ds) => ({ color_temp_kelvin: Number(ds.k) })],
  light_fx: ["light", "turn_on", (ds) => ({ effect: ds.val })],
  light_rgb_preset: ["light", "turn_on", (ds) => ({ rgb_color: String(ds.rgb || "").split(",").map(Number) })],
  clim_step: ["climate", "set_temperature", (ds) => ({ temperature: Number(ds.val) })],
  clim_mode: ["climate", "set_hvac_mode", (ds) => ({ hvac_mode: ds.mode })],
  clim_fan: ["climate", "set_fan_mode", (ds) => ({ fan_mode: ds.val })],
  clim_swing: ["climate", "set_swing_mode", (ds) => ({ swing_mode: ds.val })],
  clim_hswing: ["climate", "set_swing_horizontal_mode", (ds) => ({ swing_horizontal_mode: ds.val })],
  clim_preset: ["climate", "set_preset_mode", (ds) => ({ preset_mode: ds.val })],
  wh_step: ["water_heater", "set_temperature", (ds) => ({ temperature: Number(ds.val) })],
  wh_mode: ["water_heater", "set_operation_mode", (ds) => ({ operation_mode: ds.mode })],
  cover_pos_preset: ["cover", "set_cover_position", (ds) => ({ position: Number(ds.pos) })],
  fan_osc: ["fan", "oscillate", (ds) => ({ oscillating: ds.cur !== "1" })],
  fan_dir: ["fan", "set_direction", (ds) => ({ direction: ds.dir })],
  fan_preset: ["fan", "set_preset_mode", (ds) => ({ preset_mode: ds.val })],
  hum_preset: ["humidifier", "set_humidity", (ds) => ({ humidity: Number(ds.val) })],
  hum_mode: ["humidifier", "set_mode", (ds) => ({ mode: ds.val })],
  vac_speed: ["vacuum", "set_fan_speed", (ds) => ({ fan_speed: ds.val })],
  mp_mute: ["media_player", "volume_mute", (ds) => ({ is_volume_muted: ds.cur !== "1" })],
};

async function _applyLightGroupSync(panel, res, fallbackItem, prevRev) {
  const item = res?.device || fallbackItem;
  const rev = res?.rev | 0;
  const baseRev = res?.base_rev | 0;
  const curRev = panel?._devRev | 0;
  if (rev && curRev === rev) return;
  if (rev && (!prevRev || baseRev === curRev) && item && typeof panel?._onPush === "function") {
    panel._onPush({ event: "devices_delta", data: { items: [item], base_rev: baseRev || curRev, rev } });
    return;
  }
  if (!rev && curRev > prevRev) return;
  if (!rev && item && typeof panel?._onPush === "function") {
    const hasMatch = !item.removed || (panel?._s?.devices || []).some((x) => x.did === item.did);
    if (hasMatch) {
      panel._onPush({ event: "device", data: item });
      return;
    }
  }
  try {
    const fresh = await panel._ws("unihome/devices");
    if (fresh && Array.isArray(fresh.devices)) {
      panel._setDevices?.(fresh);
    }
  } catch (_err) {
    // Fallback when mock server omits unihome/devices refresh.
  }
}

export async function handleAction({ fn, el, ds, panel, WS }) {
  const isZh = isZhLang(panel._effLang && panel._effLang());
  const s = loc(panel._effLang && panel._effLang());
  const draft = lazyDraft(panel, "device");
  const renderDlg = () => (panel._renderDlg ? panel._renderDlg() : panel._render(1));
  const clearRtc = (eid) => {
    if (eid) stopHaWebRtc(`dlg:${eid}`, {}, panel); else stopAllHaWebRtc("dlg:", panel);
    draft.rtc_eid = ""; draft.rtc_state = ""; draft.rtc_err = "";
  };
  const actSpec = _ACT_SVC[fn];
  if (actSpec) return panel._hass.callService(actSpec[0], actSpec[1], { entity_id: ds.eid, ...actSpec[2](ds) });
  switch (fn) {
    case "tab": {
      stopAllHaWebRtc("dlg:", panel); draft.rtc_eid = "";
      for (const k of ["dev_clip_playing", "dev_clip_poster", "dev_clip_title", "dev_clip_did", "dev_clip_del_confirm"]) delete draft[k];
      panel._s.devTab = ds.tab || "control";
      const b = panel._dlg?.querySelector?.(".dlg-body"); if (b) b.scrollTop = 0;
      return renderDlg();
    }
    case "open_did":
      if (ds.did) {
        stopAllHaWebRtc("dlg:", panel); panel._s.lazyDraft.device = {}; panel._s.devDid = ds.did; panel._s.devTab = "";
        const b = panel._dlg?.querySelector?.(".dlg-body"); if (b) b.scrollTop = 0;
        const ts = panel._dlg?.querySelector?.(".dev-tabs"); if (ts) ts.scrollLeft = 0;
        return renderDlg();
      }
      return;
    case "ht_metric":
      draft.ht_metric = ["co2", "pm25", "tvoc", "pm10", "pm1", "temp", "hum", "both"].includes(ds.val) ? ds.val : "both";
      return renderDlg();
    case "ht_range":
      draft.ht_range = ["24h", "7d", "30d"].includes(ds.val) ? ds.val : "24h";
      return renderDlg();
    case "dev_log_range":
      draft.log_range = ds.val === "7d" ? "7d" : "24h";
      draft.log_all = false;
      return renderDlg();
    case "dev_log_refresh":
      _clearDevLogCache(ds.did || panel._s?.devDid || "");
      return renderDlg();
    case "dev_log_more":
      draft.log_all = !draft.log_all;
      return renderDlg();
    case "rtc_start": {
      const camEid = ds.eid || "";
      if (!camEid) return;
      stopAllHaWebRtc("dlg:", panel);
      delete draft.dev_clip_playing; delete draft.dev_clip_poster; delete draft.dev_clip_title; delete draft.dev_clip_did;
      const openDid = panel._s?.devDid;
      draft._did = openDid; draft.rtc_eid = camEid; draft.rtc_state = "connecting"; draft.rtc_err = "";
      renderDlg();
      startHaWebRtc(panel, camEid, () => {
        const v = panel._dlg?.querySelector?.("#uh-dlg-rtc-video");
        return v && v.dataset?.rtcEid === camEid ? v : null;
      }, (stName, errMsg) => {
        const curDraft = lazyDraft(panel, "device");
        if (panel._s?.devDid !== openDid || curDraft !== draft || curDraft.rtc_eid !== camEid) return;
        draft.rtc_state = stName; draft.rtc_err = errMsg || "";
        const curVid = panel._dlg?.querySelector?.("#uh-dlg-rtc-video");
        if (!curVid || curVid.dataset?.rtcEid !== camEid) return;
        const badge = curVid.closest?.(".mi-cam-wrap")?.querySelector?.(".mi-cam-badge");
        if (badge) {
          const txt = stName === "live" ? "" : (stName === "error" ? (errMsg || "Error") : s.cam_webrtc_connecting);
          badge.textContent = txt;
          badge.hidden = !txt;
        }
      }, `dlg:${camEid}`, { muted: draft.rtc_muted !== false });
      return;
    }
    case "rtc_stop": clearRtc(ds.eid || ""); return renderDlg();
    case "rtc_mute": {
      const camEid = ds.eid || draft.rtc_eid || "";
      draft.rtc_muted = !(draft.rtc_muted !== false);
      setHaWebRtcMuted(`dlg:${camEid}`, draft.rtc_muted, panel);
      if (el && panel._dlg?.contains?.(el) && el.lastChild?.nodeType === 3) {
        el.lastChild.nodeValue = draft.rtc_muted ? s.cam_unmute : s.cam_mute;
        panel._dlg._lastHtml = panel._dlg.innerHTML;
        return;
      }
      return renderDlg();
    }
    case "more_info":
      if (draft.rtc_eid && String(ds.eid || "").startsWith("camera.")) { clearRtc(); renderDlg(); }
      return openMoreInfo(panel, ds.eid);
    case "go_customizes":
      closeDlg(panel);
      if (ds.model) panel._s.lazyDraft.customizes = { ...(panel._s.lazyDraft.customizes || {}), model: ds.model, scope: "home" };
      return panel._go("customizes");
    case "go_keys": closeDlg(panel); return panel._go("keys");
    case "go_cam_archive": clearRtc(); closeDlg(panel); return openCameraArchive(panel, WS, ds.did ? { did: ds.did, tab: "clips" } : {});
    case "dev_clip_play": {
      const url = safeClipUrl(ds.url);
      if (!url) return;
      if (!isClipUrlFresh(url)) {
        delete draft.dev_clip_playing; delete draft.dev_clip_poster; delete draft.dev_clip_title; delete draft.dev_clip_did;
        bumpClipCacheVersion();
        return renderDlg();
      }
      clearRtc();
      delete draft.dev_clip_del_confirm;
      draft.dev_clip_did = String(ds.did || "");
      draft.dev_clip_playing = url;
      draft.dev_clip_poster = safeClipUrl(ds.poster);
      draft.dev_clip_title = String(ds.title || "");
      return renderDlg();
    }
    case "dev_clip_stop":
      delete draft.dev_clip_playing; delete draft.dev_clip_poster; delete draft.dev_clip_title; delete draft.dev_clip_did;
      return renderDlg();
    case "dev_clip_more":
      draft.clip_all = !draft.clip_all;
      return renderDlg();
    case "dev_clip_refresh":
      bumpClipCacheVersion();
      delete draft.dev_clip_del_confirm;
      return renderDlg();
    case "dev_clip_sync": {
      const targetDid = String(ds.did || "").trim();
      if (!targetDid) return;
      const busy = (panel._busy ||= new Set());
      const bKey = `clip:${targetDid}:sync`;
      busy.add(bKey);
      renderDlg();
      try {
        const res = await panel._ws("unihome/ecosystem_action", {
          protocol: "video",
          action: "archive_sync",
          config: { did: targetDid, filter_did: targetDid, limit: 24 },
        });
        bumpClipCacheVersion();
        _setDevClipsCache(targetDid, res?.clips || [], res?.device || null);
        if (res?.video && panel._s?.eco) panel._s.eco.video = res.video;
        const sc = Number(res?.saved || 0);
        panel._toast(isZh ? (sc > 0 ? `已归档 ${sc} 条新录像` : "同步完成，暂无新录像") : (sc > 0 ? `Archived ${sc} new clip(s)` : "Up to date"));
      } finally {
        busy.delete(bKey);
        renderDlg();
      }
      return;
    }
    case "dev_clip_del_arm":
      if (ds.did && ds.filename) draft.dev_clip_del_confirm = `${ds.did}:${ds.filename}`;
      return renderDlg();
    case "dev_clip_del": {
      const cDid = String(ds.did || "").trim();
      const cFn = String(ds.filename || "").trim();
      const fDid = String(ds.filterDid || cDid).trim();
      if (!cDid || !cFn) return;
      delete draft.dev_clip_del_confirm;
      const busy = (panel._busy ||= new Set());
      const bKey = `clip:${fDid}:del`;
      busy.add(bKey);
      renderDlg();
      try {
        const res = await panel._ws("unihome/ecosystem_action", {
          protocol: "video",
          action: "archive_delete",
          config: { did: cDid, filename: cFn, filter_did: fDid, limit: 24 },
        });
        if (draft.dev_clip_playing && String(draft.dev_clip_playing).includes(cFn)) {
          delete draft.dev_clip_playing; delete draft.dev_clip_poster; delete draft.dev_clip_title; delete draft.dev_clip_did;
        }
        bumpClipCacheVersion();
        _setDevClipsCache(fDid, res?.clips || [], res?.device || null);
        if (res?.video && panel._s?.eco) panel._s.eco.video = res.video;
        panel._toast(s.saved);
      } finally {
        busy.delete(bKey);
        renderDlg();
      }
      return;
    }
    case "copy_txt": return copyText(ds.txt || "", panel, s.copied);
    case "light_scene": {
      if (ds.fx) return panel._hass.callService("light", "turn_on", { entity_id: ds.eid, effect: ds.fx });
      const args = { entity_id: ds.eid, brightness_pct: Number(ds.br) };
      if (ds.k) args.color_temp_kelvin = Number(ds.k);
      return panel._hass.callService("light", "turn_on", args);
    }
    case "cam_refresh": {
      if (!ds.eid) return;
      draft.cam_busy = true;
      draft.cam_err = false;
      panel._render();
      try {
        const res = await panel._ws("unihome/ecosystem_action", {
          protocol: "video",
          action: "refresh_still",
          config: { entity_id: ds.eid },
        });
        if (res && res.has_image === false) {
          draft.cam_err = true;
          panel._toast(isZh ? "暂无抓拍画面，可直接点击实况直通观看" : "No snapshot available; use Live WebRTC");
        } else {
          draft.cam_err = false;
          draft.cam_ts = Date.now();
        }
      } catch (_err) {
        draft.cam_ts = Date.now();
      } finally {
        draft.cam_busy = false;
        panel._render();
      }
      return;
    }
    case "alarm_set": {
      const args = { entity_id: ds.eid };
      if (draft.alarm_code) args.code = String(draft.alarm_code);
      return panel._hass.callService("alarm_control_panel", ds.svc, args);
    }
    case "sw_all": {
      const eids = String(ds.eids || "").split(",").filter(Boolean);
      return eids.length ? panel._hass.callService("switch", ds.svc, { entity_id: eids }) : undefined;
    }
    case "text_set": return panel._hass.callService("text", "set_value", { entity_id: ds.eid, value: String(draft[`txt_${ds.key}`] ?? "") });
    case "enable_ent":
      if (!ds.eid) return;
      await panel._ws("config/entity_registry/update", { entity_id: ds.eid, disabled_by: null });
      for (const dv of panel._s.devices || []) {
        const ent = (dv.entities || []).find((e) => e.entity_id === ds.eid);
        if (ent) ent.disabled = false;
      }
      panel._toast(s.enabled_ok);
      return panel._render();
    case "save_general": {
      const dev = (panel._s.devices || []).find((x) => x.did === ds.did);
      const newName = String(draft.edit_name !== undefined ? draft.edit_name : (dev ? dev.name : "")).trim();
      let newRoom = String(draft.edit_room !== undefined ? draft.edit_room : (dev ? dev.room || "" : "")).trim();
      const allKnownHomes = _collectHomeRoomCatalog(panel).homes;
      let parsedHome = "";
      if (newRoom) {
        for (const kh of allKnownHomes) {
          for (const sep of [" - ", " · "]) {
            const pfx = `${kh}${sep}`;
            if (newRoom.startsWith(pfx)) {
              parsedHome = kh;
              newRoom = newRoom.slice(pfx.length).trim();
              break;
            }
          }
          if (parsedHome) break;
        }
      }
      const hasHomeEdit = draft.edit_home !== undefined;
      const editHome = hasHomeEdit ? String(draft.edit_home || "").trim() : undefined;
      const prevHome = String((dev && dev.home) || "").trim();
      if (dev && (dev.ha_entity_card || dev.protocol === "ha_entity")) {
        const eid = String(dev.ha_entity_id || String(ds.did || "").replace(/^ha_ent:/, "")).trim().toLowerCase();
        const nextHome = parsedHome || (hasHomeEdit ? editHome : prevHome);
        const prevRev = panel?._devRev | 0;
        const res = await panel._ws("unihome/ha_entity_card_save", {
          entity_id: eid,
          name: newName,
          room: newRoom,
          home: String(nextHome || "").trim(),
        });
        await _applyLightGroupSync(panel, res, res?.device || null, prevRev);
        delete draft.edit_name;
        delete draft.edit_room;
        delete draft.edit_home;
        panel._toast(s.gen_saved);
        return panel._render();
      }
      const didLow = String(ds.did || "").toLowerCase();
      const devs = await panel._ws("config/device_registry/list");
      const haDev = (Array.isArray(devs) ? devs : []).find((x) => (dev && dev.ha_device_id && x.id === dev.ha_device_id) || (Array.isArray(x.identifiers) && x.identifiers.some((id) => id[0] === "unihome" && (id[1] === ds.did || String(id[1] || "").toLowerCase() === didLow))));
      if (haDev) {
        let areaId = null;
        if (newRoom) {
          const areas = await panel._ws("config/area_registry/list");
          let area = (Array.isArray(areas) ? areas : []).find((a) => String(a.name || "").trim() === newRoom);
          if (!area) area = await panel._ws("config/area_registry/create", { name: newRoom });
          areaId = area && area.area_id ? area.area_id : null;
        }
        await panel._ws("config/device_registry/update", { device_id: haDev.id, name_by_user: newName || null, area_id: areaId });
      }
      const explicitHome = parsedHome || (hasHomeEdit ? editHome : undefined);
      let nextHome = explicitHome !== undefined ? explicitHome : prevHome;
      const { matched: roomMatched, allHomes } = _roomHomeCandidates(panel, newRoom);
      if (!nextHome && newRoom) {
        if (roomMatched.length === 1) nextHome = roomMatched[0];
        else if (roomMatched.length === 0 && allHomes.length === 1) nextHome = allHomes[0];
        else if (roomMatched.length > 1 && panel?._s?.home && panel._s.home !== "-" && roomMatched.includes(panel._s.home)) {
          nextHome = panel._s.home;
        }
      }
      if ((explicitHome !== undefined && explicitHome !== prevHome) || (nextHome && nextHome !== prevHome)) {
        const hRes = await panel._ws("unihome/device_home_set", { did: ds.did, home: nextHome, room: newRoom || null });
        if (hRes && Object.prototype.hasOwnProperty.call(hRes, "home")) nextHome = String(hRes.home || "").trim();
      }
      if (dev) {
        if (newName) dev.name = newName;
        dev.room = newRoom || null;
        if (nextHome) dev.home = nextHome;
        else delete dev.home;
        delete draft.edit_name;
        delete draft.edit_room;
        delete draft.edit_home;
        panel._leafC?.delete(dev);
        panel._invalidateDevs?.();
        const rooms = new Set();
        for (const x of panel._devs || panel._s.devices || []) if (x.room) rooms.add(x.room);
        panel._s.rooms = [...rooms].sort();
        if (panel._s && panel._s.home === "-" && dev.home && !(panel._devs || panel._s.devices || []).some((x) => !x.home)) {
          panel._s.home = dev.home;
        }
      }
      panel._toast(!nextHome && newRoom && allHomes.length > 1 && roomMatched.length > 1 ? s.home_ambig_hint : s.gen_saved);
      return panel._render();
    }
    case "miot_toggle": {
      const next = ds.cur !== "1";
      await panel._hass.callService("unihome", "set_property", { did: ds.did, siid: Number(ds.siid), piid: Number(ds.piid), value: next });
      setMiotCurVal(panel, ds.did, ds.siid, ds.piid, next);
      panel._toast(s.saved);
      return panel._render();
    }
    case "g2h_ir_toggle": {
      const sid = String(ds.sid || "").trim();
      const next = ds.cur !== "1";
      const res = await panel._ws("unihome/ecosystem_action", {
        protocol: "video",
        action: "g2h_ir_led",
        config: { id: sid, enabled: next },
      });
      const irOn = res && typeof res.ir_on === "boolean" ? res.ir_on : next;
      const irState = irOn ? "on" : "off";
      for (const list of [panel._devs, panel._s?.devices]) {
        if (!Array.isArray(list)) continue;
        const dev = list.find((d) => d && d.did === ds.did);
        const ent = dev?.entities?.find((e) => e && e.key === "ir_led");
        if (ent) { ent.cur_val = irState; ent.state = irState; }
      }
      if (res && res.video && panel._s) {
        if (!panel._s.eco) panel._s.eco = {};
        panel._s.eco.video = res.video;
      }
      panel._toast(`${s.cam_ir} · ${irOn ? s.power_on : s.power_off}`);
      return renderDlg();
    }
    case "miot_action":
      await panel._hass.callService("unihome", "call_action", { did: ds.did, siid: Number(ds.siid), aiid: Number(ds.aiid), params: [] });
      return panel._toast(s.sent);
    case "spk_send":
      await panel._hass.callService("unihome", "intelligent_speaker", { did: ds.did, text: String(draft.spk_text || "").trim(), mode: draft.spk_mode || "play", silent: !!draft.spk_silent });
      return panel._toast(s.speaker_ok);
    case "spk_copy_yaml": {
      const didStr = String(ds.did || "").replace(/["\\\r\n]/g, "").trim();
      const suffix = (didStr.replace(/[^a-zA-Z0-9]+/g, "").slice(-6) || "speaker").toLowerCase();
      const spkName = String(ds.name || didStr || "XiaoAI").replace(/["\\\r\n]/g, " ").trim();
      const helperId = `xiaoai_tts_${suffix}`;
      const scriptId = `xiaoai_tts_speak_${suffix}`;
      const yaml = [
        "# 1) 添加到 configuration.yaml（然后重启或在「开发者工具 -> YAML」重载）",
        "input_text:",
        `  ${helperId}:`,
        `    name: "${spkName} 播报内容"`,
        "    max: 255",
        "",
        "script:",
        `  ${scriptId}:`,
        `    alias: "${spkName} 语音播报"`,
        "    sequence:",
        "      - action: unihome.intelligent_speaker",
        "        data:",
        `          did: "${didStr}"`,
        "          mode: play",
        `          text: "{{ states('input_text.${helperId}') }}"`,
        "      - action: input_text.set_value",
        "        target:",
        `          entity_id: input_text.${helperId}`,
        '        data:',
        '          value: ""',
        "",
        "# 2) 仪表盘卡片 YAML（添加卡片 -> 手动输入代码）",
        "# type: entities",
        `# title: ${spkName}`,
        "# entities:",
        `#   - entity: input_text.${helperId}`,
        `#     name: 播报文字`,
        `#   - entity: script.${scriptId}`,
        `#     name: 立即播报`,
      ].join("\n");
      await copyText(yaml, panel, s.speaker_yaml_copied);
      return undefined;
    }
    case "raw_get": case "raw_set": case "raw_act": {
      const siid = Number(draft.raw_siid ?? 2), num2 = Number(draft.raw_piid ?? 1);
      const p = fn === "raw_get" ? null : parseJsonOrPrim(draft.raw_val);
      const [svc, payload, toastMsg] = fn === "raw_get"
        ? ["get_property", { did: ds.did, siid, piid: num2 }, ""]
        : fn === "raw_set"
          ? ["set_property", { did: ds.did, siid, piid: num2, value: p }, s.saved]
          : ["call_action", { did: ds.did, siid, aiid: num2, params: Array.isArray(p) ? p : (draft.raw_val ? [p] : []) }, s.sent];
      const r = await panel._hass.callService("unihome", svc, payload, undefined, true, true);
      draft.raw_out = JSON.stringify(r?.response ?? r ?? (fn === "raw_get" ? {} : { ok: true }), null, 2);
      if (toastMsg) panel._toast(toastMsg);
      return renderDlg();
    }
    case "prefs_lg":
      panel._setDevPrefs?.({ lg: Math.max(0, Math.min(2, Number(ds.val) || 0)) });
      panel._toast(s.saved);
      return panel._render(1);
    case "prefs_room_move": {
      const rawRm = String(ds.room || "").trim();
      const normRm = rawRm.replace(/^(.+?)\s+-\s+(.+)$/, "$1 · $2");
      const dir = ds.dir || "up", list = _orderedPrefsRooms(panel);
      let idx = list.indexOf(rawRm);
      if (idx < 0) idx = list.indexOf(normRm);
      if (idx < 0 && rawRm) idx = list.findIndex((x) => x.endsWith(` · ${rawRm}`));
      if (idx < 0) return;
      if (dir === "top" && idx > 0) { const [item] = list.splice(idx, 1); list.unshift(item); }
      else if (dir === "up" && idx > 0) [list[idx - 1], list[idx]] = [list[idx], list[idx - 1]];
      else if (dir === "down" && idx < list.length - 1) [list[idx], list[idx + 1]] = [list[idx + 1], list[idx]];
      else return;
      panel._setDevPrefs?.({ ro: list });
      return panel._render(1);
    }
    case "prefs_room_reset": panel._setDevPrefs?.({ ro: [] }); panel._toast(s.saved); return panel._render(1);
    case "prefs_reset_all":
      panel._setDevPrefs?.({ dh: "", lg: 0, hs: 0, ro: [] });
      panel._s.home = ""; panel._s.room = "";
      panel._toast(s.saved);
      return panel._render(1);
    case "lg_new":
      draft.lg_editing = "1";
      draft.lg_id = "";
      draft.lg_name = "";
      draft.lg_room = "";
      draft.lg_all_mode = false;
      draft.lg_sync_on_off = false;
      draft.lg_hide_members = false;
      draft.lg_filter_room = "";
      draft.lg_selected = [];
      return renderDlg();
    case "lg_room_quick": {
      const rm = ds.room || "";
      const cands = collectLightGroupCandidates(panel, isZh).filter((c) => c.room === rm);
      draft.lg_editing = "1";
      draft.lg_id = "";
      draft.lg_name = rm ? (isZh ? `${rm}灯组` : `${rm} Lights`) : "";
      draft.lg_room = rm;
      draft.lg_all_mode = false;
      draft.lg_sync_on_off = false;
      draft.lg_hide_members = false;
      draft.lg_filter_room = rm;
      draft.lg_selected = cands.map((c) => c.entity_id);
      return renderDlg();
    }
    case "lg_edit": {
      const gid = String(ds.gid || "").replace(/^group\.uh_/, "");
      const g = (panel?._devs || panel?._s?.devices || []).find(
        (x) => (x.light_group_id === gid || x.did === `group.uh_${gid}`)
      );
      if (!g) return;
      draft.lg_editing = "1";
      draft.lg_id = gid;
      draft.lg_name = g.name || gid;
      draft.lg_room = g.room || "";
      draft.lg_all_mode = !!g.light_group_all_mode;
      draft.lg_sync_on_off = !!g.light_group_sync_on_off;
      draft.lg_hide_members = !!g.light_group_hide_members;
      draft.lg_filter_room = g.room || "";
      draft.lg_selected = Array.isArray(g.light_group_entities) ? [...g.light_group_entities] : [];
      return renderDlg();
    }
    case "lg_open_from_dev": {
      const srcDev = (panel?._devs || panel?._s?.devices || []).find((x) => x.did === ds.did);
      const devEids = srcDev
        ? (srcDev.entities || []).map((e) => String(e.entity_id || "").toLowerCase()).filter((eid) => eid.startsWith("light.") || eid.startsWith("switch."))
        : [];
      const rm = String(srcDev?.room || "").trim();
      draft.lg_editing = "1";
      draft.lg_id = "";
      draft.lg_name = rm ? (isZh ? `${rm}灯组` : `${rm} Lights`) : `${srcDev?.name || ""}${isZh ? "灯组" : " Group"}`;
      draft.lg_room = rm;
      draft.lg_all_mode = false;
      draft.lg_sync_on_off = false;
      draft.lg_hide_members = false;
      draft.lg_filter_room = rm;
      draft.lg_selected = devEids.slice(0, 1);
      if (panel._s) {
        panel._s.devDid = "";
        panel._s.devCfg = true;
      }
      return renderDlg();
    }
    case "lg_cancel":
      draft.lg_editing = "";
      draft.lg_id = "";
      return renderDlg();
    case "lg_filter_room":
      draft.lg_filter_room = ds.room || "";
      return renderDlg();
    case "lg_member_settings": {
      const eid = String(ds.eid || "").trim().toLowerCase();
      const ref = resolveLightGroupMember(panel, eid);
      if (!ref || !ref.dev?.did) {
        panel._toast?.(s.lg_member_missing);
        return;
      }
      const targetDid = ref.dev.did;
      const fromCfg = !panel._s?.devDid && !!panel._s?.devCfg;
      const curDid = String(panel._s?.devDid || "");
      const curDev = curDid ? _authorizedDevices(panel).find((x) => x.did === curDid) : null;
      const curTab = String(panel._s?.devTab || (curDev ? "control" : ""));
      const retLabel = fromCfg
        ? String(draft.lg_name || "").trim()
        : String(curDev?.name || draft.lg_name || curDid).trim();
      const b = panel._dlg?.querySelector?.(".dlg-body, .dlg-b");
      const ts = panel._dlg?.querySelector?.(".dev-tabs");
      const retCtx = (fromCfg || curDid)
        ? {
            devDid: fromCfg ? "" : curDid,
            devTab: fromCfg ? "" : curTab,
            devCfg: fromCfg ? 1 : 0,
            label: retLabel,
            memberEid: eid,
            scrollTop: b ? Number(b.scrollTop) || 0 : 0,
            tabsScrollLeft: ts ? Number(ts.scrollLeft) || 0 : 0,
            draft: _cloneLgDraft(draft),
          }
        : null;
      stopAllHaWebRtc("dlg:", panel);
      if (!panel._s.lazyDraft) panel._s.lazyDraft = {};
      panel._s.lazyDraft.device = retCtx ? { _did: targetDid, lg_return: retCtx } : { _did: targetDid };
      panel._s.devCfg = 0;
      panel._s.devDid = targetDid;
      panel._s.devTab = "settings";
      if (b) b.scrollTop = 0;
      if (ts) ts.scrollLeft = 0;
      return renderDlg();
    }
    case "lg_return": {
      const ret = draft.lg_return;
      if (!ret || (!ret.devDid && !ret.devCfg)) return;
      if (!ret.devCfg && ret.devDid) {
        const exists = _authorizedDevices(panel).some((x) => x.did === ret.devDid);
        if (!exists) {
          delete draft.lg_return;
          panel._toast?.(s.lg_return_missing);
          return renderDlg();
        }
      }
      stopAllHaWebRtc("dlg:", panel);
      if (!panel._s.lazyDraft) panel._s.lazyDraft = {};
      panel._s.lazyDraft.device = _cloneLgDraft(ret.draft);
      panel._s.devCfg = ret.devCfg ? 1 : 0;
      panel._s.devDid = ret.devCfg ? "" : String(ret.devDid || "");
      panel._s.devTab = ret.devCfg ? "" : String(ret.devTab || "control");
      const restoreScroll = () => {
        const nb = panel._dlg?.querySelector?.(".dlg-body, .dlg-b");
        if (nb) nb.scrollTop = Number(ret.scrollTop) || 0;
        const nt = panel._dlg?.querySelector?.(".dev-tabs");
        if (nt) nt.scrollLeft = Number(ret.tabsScrollLeft) || 0;
      };
      const res = panel._renderDlg ? panel._renderDlg(1) : renderDlg();
      restoreScroll();
      if (typeof requestAnimationFrame === "function") requestAnimationFrame(restoreScroll);
      return res;
    }
    case "lg_toggle_ent": {
      const eid = String(ds.eid || "").trim().toLowerCase();
      if (!eid) return;
      const cur = Array.isArray(draft.lg_selected) ? [...draft.lg_selected] : [];
      const idx = cur.indexOf(eid);
      if (idx >= 0) cur.splice(idx, 1);
      else cur.push(eid);
      draft.lg_selected = cur;
      return renderDlg();
    }
    case "lg_room_sel_all": {
      const rm = ds.room || "";
      const cands = collectLightGroupCandidates(panel, isZh).filter((c) => !rm || c.room === rm);
      const next = new Set(Array.isArray(draft.lg_selected) ? draft.lg_selected : []);
      for (const c of cands) next.add(c.entity_id);
      draft.lg_selected = [...next];
      return renderDlg();
    }
    case "lg_clear_sel":
      draft.lg_selected = [];
      return renderDlg();
    case "lg_save": {
      const gid = String(ds.gid || draft.lg_id || "").trim();
      const name = String(draft.lg_name || "").trim();
      const entities = Array.isArray(draft.lg_selected) ? draft.lg_selected : [];
      if (!name || entities.length < 2) {
        panel._toast(isZh ? "请填写灯组名称并至少选择 2 个灯具" : "Enter a name and select at least 2 lights");
        return;
      }
      const prevRev = panel?._devRev | 0;
      const res = await panel._ws("unihome/light_group_save", {
        ...(gid ? { group_id: gid } : {}),
        name,
        room: String(draft.lg_room || "").trim() || null,
        entities,
        all_mode: !!draft.lg_all_mode,
        sync_on_off: !!draft.lg_sync_on_off,
        hide_members: !!draft.lg_hide_members,
      });
      await _applyLightGroupSync(panel, res, res?.device || null, prevRev);
      draft.lg_editing = "";
      if (gid && panel._s?.devDid === `group.uh_${gid}` && res?.group) {
        const curG = (panel?._devs || panel?._s?.devices || []).find((x) => x.did === panel._s.devDid);
        if (curG) {
          curG.name = res.group.name;
          curG.room = res.group.room || null;
          curG.light_group_entities = res.group.entities;
          curG.group_members = res.group.member_dids;
          curG.light_group_all_mode = !!res.group.all_mode;
          curG.light_group_sync_on_off = !!res.group.sync_on_off;
          curG.light_group_hide_members = !!res.group.hide_members;
          panel._invalidateDevs?.();
        }
      }
      panel._toast(isZh ? "灯组已保存并生效" : "Light group saved");
      return renderDlg();
    }
    case "lg_delete": {
      const gid = String(ds.gid || draft.lg_id || "").trim().replace(/^group\.uh_/, "");
      if (!gid) return;
      const prevRev = panel?._devRev | 0;
      const delRes = await panel._ws("unihome/light_group_delete", { group_id: gid });
      await _applyLightGroupSync(
        panel,
        delRes,
        { did: `group.uh_${gid}`, removed: true },
        prevRev
      );
      if (panel._s?.devDid === `group.uh_${gid}`) {
        panel._s.devDid = "";
      }
      draft.lg_editing = "";
      draft.lg_id = "";
      panel._toast(isZh ? "已解散灯组" : "Light group deleted");
      return renderDlg();
    }
    case "ha_ent_filter_dom":
      draft.ha_ent_dom = String(ds.dom || "all");
      return renderDlg();
    case "ha_ent_add": {
      const eid = String(ds.eid || "").trim().toLowerCase();
      if (!eid) return;
      const prevRev = panel?._devRev | 0;
      const roomOv = String(draft.ha_ent_room || "").trim();
      const res = await panel._ws("unihome/ha_entity_card_save", {
        entity_id: eid,
        ...(roomOv ? { room: roomOv } : {}),
      });
      await _applyLightGroupSync(panel, res, res?.device || null, prevRev);
      panel._toast(isZh ? "已添加到 UniHome 主页" : "Entity card added");
      return renderDlg();
    }
    case "ha_ent_delete": {
      const eid = String(ds.eid || "").trim().toLowerCase().replace(/^ha_ent:/, "");
      if (!eid) return;
      const prevRev = panel?._devRev | 0;
      const delRes = await panel._ws("unihome/ha_entity_card_delete", { entity_id: eid });
      await _applyLightGroupSync(
        panel,
        delRes,
        { did: `ha_ent:${eid}`, removed: true },
        prevRev
      );
      if (panel._s?.devDid === `ha_ent:${eid}`) {
        closeDlg(panel);
      }
      panel._toast(isZh ? "已从 UniHome 移除（原 HA 实体保留）" : "Removed from UniHome (HA entity untouched)");
      return panel._s?.devCfg ? renderDlg() : panel._render();
    }
  }
}

const _CHG_SVC = {
  light_kt: ["light", "turn_on", (el) => ({ color_temp_kelvin: Number(el.value) })],
  light_rgb: ["light", "turn_on", (el) => ({ rgb_color: hexToRgb(el.value) })],
  light_fx: ["light", "turn_on", (el) => ({ effect: el.value })],
  clim_temp: ["climate", "set_temperature", (el) => ({ temperature: Number(el.value) })],
  clim_hum: ["climate", "set_humidity", (el) => ({ humidity: Number(el.value) })],
  clim_mode_sel: ["climate", "set_hvac_mode", (el) => ({ hvac_mode: el.value })],
  wh_temp: ["water_heater", "set_temperature", (el) => ({ temperature: Number(el.value) })],
  wh_mode_sel: ["water_heater", "set_operation_mode", (el) => ({ operation_mode: el.value })],
  cover_pos: ["cover", "set_cover_position", (el) => ({ position: Number(el.value) })],
  cover_tilt: ["cover", "set_cover_tilt_position", (el) => ({ tilt_position: Number(el.value) })],
  fan_pct: ["fan", "set_percentage", (el) => ({ percentage: Number(el.value) })],
  fan_preset: ["fan", "set_preset_mode", (el) => ({ preset_mode: el.value })],
  hum_pct: ["humidifier", "set_humidity", (el) => ({ humidity: Number(el.value) })],
  hum_mode: ["humidifier", "set_mode", (el) => ({ mode: el.value })],
  vac_speed: ["vacuum", "set_fan_speed", (el) => ({ fan_speed: el.value })],
  mp_vol: ["media_player", "volume_set", (el) => ({ volume_level: Number(el.value) / 100 })],
  sel_opt: ["select", "select_option", (el) => ({ option: el.value })],
  num_val: ["number", "set_value", (el) => ({ value: Number(el.value) })],
};

export async function handleChange({ el, ds, panel }) {
  const s = loc(panel._effLang && panel._effLang());
  const chgSpec = _CHG_SVC[ds.mode];
  if (chgSpec) return panel._hass.callService(chgSpec[0], chgSpec[1], { entity_id: ds.eid, ...chgSpec[2](el) });
  switch (ds.mode) {
    case "light_br": return Number(el.value) === 0 ? panel._hass.callService("light", "turn_off", { entity_id: ds.eid }) : panel._hass.callService("light", "turn_on", { entity_id: ds.eid, brightness_pct: Number(el.value) });
    case "time_val": {
      const v = String(el.value || "").trim();
      return v ? panel._hass.callService("time", "set_value", { entity_id: ds.eid, time: v.length === 5 ? `${v}:00` : v }) : undefined;
    }
    case "lock_cam": {
      await panel._ws("unihome/ecosystem_action", { protocol: "video", action: "pair_lock", config: { lock_did: ds.did, camera_entity_id: el.value || "" } });
      const dev = (panel._s.devices || []).find((x) => x.did === ds.did);
      if (dev) dev.lock_camera_eid = el.value || "";
      panel._toast(s.saved);
      return panel._render();
    }
    case "miot_prop": {
      const val = ds.vtype === "number" ? Number(el.value) : (ds.vtype === "boolean" ? el.value === "true" : el.value);
      await panel._hass.callService("unihome", "set_property", { did: ds.did, siid: Number(ds.siid), piid: Number(ds.piid), value: val });
      setMiotCurVal(panel, ds.did, ds.siid, ds.piid, val);
      return panel._toast(s.saved);
    }
    case "prefs_home":
      panel._setDevPrefs?.({ dh: el.value || "" });
      panel._s.home = el.value || ""; panel._s.room = "";
      panel._toast(s.saved);
      return panel._render(1);
    case "prefs_hs":
      panel._setDevPrefs?.({ hs: el.checked ? 1 : 0 });
      panel._toast(s.saved);
      return panel._render(1);
    case "lg_all_mode": {
      const draft = lazyDraft(panel, "device");
      draft.lg_all_mode = !!el.checked;
      return panel._renderDlg ? panel._renderDlg() : panel._render(1);
    }
    case "dev_arc_toggle": {
      const targetDid = String(ds.did || "").trim();
      if (!targetDid) return;
      const prev = _CLIP_CACHE.get(_clipCacheKey(targetDid));
      let res;
      try {
        res = await panel._ws("unihome/ecosystem_action", {
          protocol: "video",
          action: "archive_device_save",
          config: { did: targetDid, selected: !!el.checked },
        });
      } catch (err) {
        el.checked = !el.checked;
        if (panel._renderDlg) panel._renderDlg();
        else panel._render(1);
        throw err;
      }
      bumpClipCacheVersion();
      if (prev && areClipUrlsFresh(prev.clips)) _setDevClipsCache(targetDid, prev.clips, res?.device || null);
      if (res?.video && panel._s?.eco) panel._s.eco.video = res.video;
      panel._toast(s.saved);
      return panel._renderDlg ? panel._renderDlg() : panel._render(1);
    }
    case "lg_sync_on_off": {
      const draft = lazyDraft(panel, "device");
      draft.lg_sync_on_off = !!el.checked;
      return panel._renderDlg ? panel._renderDlg() : panel._render(1);
    }
    case "lg_hide_members": {
      const draft = lazyDraft(panel, "device");
      draft.lg_hide_members = !!el.checked;
      return panel._renderDlg ? panel._renderDlg() : panel._render(1);
    }
    case "dev_home_room": {
      const draft = lazyDraft(panel, "device");
      const v = String(el.value || "");
      if (v === "__ambig__") return;
      if (!v) {
        draft.edit_home = "";
        draft.edit_room = "";
      } else {
        const ti = v.indexOf("\t");
        draft.edit_home = ti >= 0 ? v.slice(0, ti).trim() : "";
        draft.edit_room = ti >= 0 ? v.slice(ti + 1).trim() : v.trim();
      }
      return panel._render(1);
    }
  }
}

export async function loadDeviceExtendedDetail(panel, did, entityId) {
  const cleanDid = String(did || "").trim();
  const cleanEid = String(entityId || "").trim();
  const legacyAttrs = (panel && panel._hass && panel._hass.states && cleanEid && panel._hass.states[cleanEid] && panel._hass.states[cleanEid].attributes) || {};
  if (panel && typeof panel._ws === "function") {
    try {
      const res = await panel._ws("unihome/device_extended_detail", { did: cleanDid, entity_id: cleanEid });
      if (res && res.ok) return res;
    } catch (_err) {
      // Fall back to legacy attributes if state was hydrated before upgrade.
    }
  }
  return {
    ok: true,
    did: cleanDid,
    entity_id: cleanEid,
    route: legacyAttrs.mesh_route || {},
    proxy_rssi: legacyAttrs.proxy_rssi || {},
    ble_engine: {},
    spec_summary: legacyAttrs.raw_spec || {},
  };
}
