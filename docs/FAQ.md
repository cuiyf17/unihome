# UniHome 常见问题解答 / FAQ & Troubleshooting

这里整理了来自真实用户反馈与日常使用的高频问题。如未解决，欢迎前往 [GitHub Issues](https://github.com/elvin-li/unihome/issues) 附上脱敏诊断包反馈。

---

## 一、安装与共存

### 1. 我同时运行着官方 `xiaomi_home` 和 UniHome，两个集成会冲突或互踢掉线吗？
不会互踢。UniHome 在启动与云端 MQTT 连接时会生成并持久化独立的安装级 `mqtt_client_uuid`（不会复用 `xiaomi_home` 的 Client ID）。但仍建议在测试稳定后停用其中之一或按家庭拆分导入，以免相同物理设备在 HA 中出现两套重复实体。

### 2. 我已经安装了 UniHome，还需要再单独安装 `esphome-xiaomi-mesh` 或 `zhonghong-local` 吗？
**不需要重复安装。**
- UniHome 已原生内置与 [esphome-xiaomi-mesh](https://github.com/elvin-li/esphome-xiaomi-mesh) 同源的 ESPHome BLE Mesh 代理池（支持 `0x1828`、`0x2A`、重置自愈、就近分房、多品牌被动蓝牙）；
- UniHome 多生态中也已内置与 [zhonghong-local](https://github.com/elvin-li/zhonghong-local) 同源的中弘 VRF 协议栈。
仅当你**不打算使用 UniHome**、只想极简接入单一能力时，才需要单独安装那两个专项集成。

### 3. 在 HACS / Marketplace 中搜不到 UniHome 或下载慢怎么办？
- 检查 Home Assistant 版本是否达到 **`2026.9.0` 及以上**；
- 确认添加自定义存储库时类别选择的是 **Integration（集成）**，地址为 `https://github.com/elvin-li/unihome`；
- 若 GitHub 访问较慢，可直接前往 [Releases](https://github.com/elvin-li/unihome/releases) 下载 `unihome.zip`，手动解压至 `config/custom_components/unihome/` 后重启 Home Assistant。

---

## 二、多家庭、房间与设备分类

### 4. 米家里有多个家庭且都有同名房间（例如都有「客厅」），在 UniHome 和 HA 里怎么区分不混？
- **在 UniHome 面板内**：`v0.3.7+` 已全面支持按 **`家庭 - 房间`** 维度管理。在设备「设置 → 基本信息」的 **「家庭 - 所在房间」** 下拉框选择如 `家A - 客厅`，即可同时保存 HA 区域和归属家庭；在设备页右上角 **「配置」** 弹窗中可设置 **「默认显示家庭」**，并按 **`家庭 - 房间`** 独立排序。
- **在 HA 原生概览中**：HA 的 Area Registry 本身是全局扁平结构，如果单个 HA 实例只需要管一个家庭，推荐在 **UniHome → 高级 → 导入筛选** 中仅勾选目标家庭；若必须在同一 HA 管理多家庭，建议为不同家庭的 HA 区域加上前缀或在 UniHome 面板使用家庭切换视图。

### 5. 从「多生态」添加的海尔 / 格力 / 美的 / ESPHome 设备出现在「未归属家庭」，改了房间还是不在房间里显示怎么办？
升级至 **`v0.3.6+`**：在设备卡片 → **设备设置** 中同时提供 **「所属家庭」** 与 **「家庭 - 所在房间」** 选择器，保存后会自动记录 `device_homes` 映射并立刻在对应家庭与房间中显示，不会再落入「未归属」。

### 6. 如何把独立温湿度传感器的读数绑定给空调伴侣 / 红外空调作为「当前室温」？
空调伴侣红外控空调本身不上报室温，可在 HA 或 UniHome 中打开对应 `climate` 实体的显示选项，在 **`temp_sensor`**（绑定室温传感器）中选择房间内的任意 `sensor.*` 温度实体（例如 `sensor.bedroom_temperature`）。绑定后室温会实时联动刷新；外部传感器离线时自动回退。

### 7. 设备页卡片太多，只想显示灯组或隐藏开关怎么办？
点击设备页顶部工具栏的 **「配置」** 按钮：
- **灯组与单灯显示**：可切换为 **`隐藏灯组内单灯`** 或 **`只显示灯组`**；
- **隐藏开关**：开启后主视图将隐藏开关卡片（点击顶部 `switch` 分类仍可随时找回）。

---

## 三、本地控制、灯组与链路路由

### 8. 米家灯组（如 `mijia.light.group3`）走多模网关本地调光没反应，固定云端才正常怎么办？
云端虚拟灯组本身不由局域网多模网关本地维护，UniHome 已自动识别 `group.*` / `mijia.light.group*` 模型并跳过无效的 `gateway_root` 本地通道；如遇历史版本遗留缓存，升级到最新版并在该灯组「通用与网络」重置一次路由即可。若你想在本地组建毫秒级同步灯组，更推荐直接在 UniHome 设备页使用 **本地灯组管理器**。

### 9. 家里墙壁装了灵动开关，本地灯组内的几盏灯偶尔出现「一亮一灭」不同步怎么办？
编辑该本地灯组并启用 **联合开关同步（`sync_on_off`）**：UniHome 会在 `0.85s` 防抖后自动比对组成员状态并下发纠偏指令（自动跳过离线成员且带 `15s` 冷却保护）。如果希望 HA 和语音助手只看到灯组不看到内部单灯，同时勾选 **在 HA 中隐藏成员实体（`hide_members`）** 即可，后续仍可在灯组弹窗成员列表旁直接点「设置」调单灯参数。

### 10. 路由器支持硬件中枢快速直连吗？会破坏路由器固件吗？
支持所有已开启 SSH 的小米中枢路由器（如 BE6500 / BE6500Pro / 中枢网关等）。UniHome 的 **LAN 内存转发** 与 **SSH 隧道直连** 完全运行在内存与临时套接字上，**不修改路由器 Flash 分区**，实测往返延迟 `~1–5 ms`。若使用 BE6500，推荐搭配 [be6500-panel](https://github.com/elvin-li/be6500-panel) 固化 SSH 并对中枢做 `runc` 拆包省内存。

---

## 四、WebRTC 视频监控与猫眼门锁

### 11. 宿主机开启了 Clash Verge / TUN 虚拟网卡 / Fake-IP 后，WebRTC 视频一直转圈或黑屏怎么办？
请升级至 **`v0.3.7+`**：UniHome 调度 `go2rtc` 时会自动剥离 `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY` 等代理环境变量，过滤 `198.18.0.0/15` Fake-IP、链路本地与 `utun*`/`tun*` 虚拟候选地址，仅绑定物理局域网网卡 IPv4 并自动冷启动重连一次。

### 12. 绿米 Aqara G2H 开启 RTSP 后会影响 HomeKit 与 HKSV 录像吗？断电重启后会失效吗？
**完全不影响 HomeKit 与 HKSV。** UniHome 仅在 `/tmp/camera` 内存挂载启动 `:8554` 双码流 RTSP 与 `940nm` 红外补光开关，零改写设备 Flash。且自 `v0.3.7+` 起支持 **G2H 断电重启自动自愈（`auto_ram_rtsp`）**：后台探测到设备 Telnet `:23` 在线但 `:554` 未开启时会自动无感重补，打开网页即秒开画面。

### 13. 米家智能猫眼 / 门锁扫码授权提示 `70036` 风控或失败怎么办？
请在 **多生态 → 视频监控 → 米家 P2P** 中切换使用 **账号密码 + 二次验证（2FA）** 登录方式；对于低功耗休眠门锁/猫眼，UniHome 在发起点播时会自动执行多次唤醒重试。

### 14. 摄像机画面提示 `H.265` 无法播放怎么办？
部分浏览器不支持原生 H.265 WebRTC 解码。萤石 / 海康 / 大华预设及通用 RTSP 在检测到主码流为 H.265 且当前客户端不兼容时，会自动尝试回退到 H.264 子码流；若仍黑屏，请在摄像头后台将主码流或子码流编码改为 H.264。

---

## 五、BLE Mesh、大金检测仪与多生态

### 15. 为什么大金空气质量检测仪（`BRY88AB151K`）刷新率、蓝牙代理怎么和小米 Mesh 一起用？
刷入 [esphome-daikin-bry88ab151k](https://github.com/elvin-li/esphome-daikin-bry88ab151k) 预编译固件后，接入 HA / UniHome 即可同时获得：
1. UniHome 设备页专属的四色空气光谱可视化卡片；
2. 该设备自动加入 **UniHome → 多生态 → ESPHome 与蓝牙代理池**，作为一台分布式蓝牙代理 + 小米 BLE Mesh `0x2A ADV-TX` 发射器使用。
> **提示**：同一个 ESP32 / 大金检测仪已经接入 HA 官方 ESPHome 集成或 UniHome ESPHome 托管时，**不要**再在独立代理列表以相同 `:6053` 重复手动直连，避免蓝牙扫描订阅冲突。

### 16. HomeKit Bridge 卡片明明已经显示 `accessory` 模式，为什么还出现黄色「建议独立配件模式」提示？
该前端误显问题已在 `v0.2.5+` 修复：当前运行在 `accessory` 模式时卡片显示绿色 **「已使用独立配件模式」**；仅当摄像机仍处于 `bridge` 模式时才会提示切换为独立配件。

### 17. 使用 ESPHome 接管官方 ESPHome 集成时，如何避免实体全部变成 `_2` 后缀？
在 **UniHome → 多生态 → ESPHome** 中按照界面引导先禁用（或停用）官方 ESPHome 集成对应的设备条目，再启用 UniHome 接管，UniHome 会直接继承原有的 `unique_id` 与 `entity_id`，不会产生 `_2` 幽灵实体。

---

## 六、能源面板、AI 控家与迁移

### 18. 国家电网页面找不到广东、广西、云南、贵州或海南怎么办？
上述五省区由 **中国南方电网（CSG）** 供电，请打开 **UniHome → 能源** 页面，点击顶部的电网切换按钮选择 **「南方电网 (粤桂云贵琼)」**，使用南网在线/微信/支付宝扫码或短信验证码登录即可。

### 19. 国家电网输入正确账号密码却提示 `cached bad password; update password first` 怎么办？
请升级到 **`v0.3.4+`**：旧版本在遇到新设备验证/滑块/短信风控时会误写入坏密码标记。升级后在能源页重新点击「保存」即可自动清除旧标记并正常同步。

### 20. 为什么我的小爱音箱开启了语音桥接，却提示会话不支持读对话记录（`xiaoai_no_session`）？
小爱对话记录查询需要包含 **`passToken`** 的云端凭据（通过 UniHome 内置米家扫码或密码登录获得）。如果登录态是从 `xiaomi_home` 的纯 OAuth 导入的，OAuth 令牌不包含 `passToken`，请在 **UniHome → 高级 → 云账号** 中用米家 App 重新扫码一次即可启用小爱对话桥。

### 21. 迁移旧集成前怕搞乱自动化怎么办？
在 **UniHome → 高级 → 切换助理** 执行迁出前先点「预演」，它会完整列出哪些 `automations` / `scripts` / `scenes` / Lovelace 看板引用了对应实体并生成 **SHA-256 校验快照**；即使正式迁移后遇到问题，也可在同一页面点击「一键回滚」无损恢复。

### 22. 遇到 Bug 如何提交最有效的排错信息？
进入 Home Assistant **设置 → 设备与服务 → UniHome → `⋮` 菜单 → 下载诊断信息（Download diagnostics）**。诊断包已自动对 `token`、`localKey`、`bindkey`、手机号与内网 IP 做脱敏处理，连同报错截图与复现步骤一并提交至 [GitHub Issues](https://github.com/elvin-li/unihome/issues) 即可。
