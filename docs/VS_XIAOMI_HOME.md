# UniHome (`v0.6.20`) vs `ha_xiaomi_home` (`v0.5.0`)

A neutral, technical feature-by-feature comparison between **UniHome `v0.6.20`** and Xiaomi's official Home Assistant integration **`ha_xiaomi_home` `v0.5.0`**.

| Integration | Reference | Primary Focus |
| --- | --- | --- |
| `ha_xiaomi_home` (`xh`) | `v0.5.0` | Official Xiaomi cloud OAuth2, Central Hub TLS MQTT (CN), LAN IP control, 18 HA platforms |
| **UniHome** | **`v0.6.20`** | Pure-Rust `unihome_core` & `SmartCoreIoHub` microkernel (`0.1–0.4 ms` overhead, `<5 ms` hub direct), local-first multi-path router (16+ brands, BLE Mesh, WebRTC, SGCC/CSG energy, AI, SmartCore HAP/Matter 1.3/Gemini), 25 HA platforms, 11 services, sidebar panel, migration & rollback assistant |

**Legend:**
- **ahead**: UniHome provides the capability natively or with measurably stronger resilience/latency/automation coverage.
- **equal**: Both integrations provide comparable functionality.
- **behind**: `xh` provides a capability that UniHome currently lacks.

---

## 1. Account, Onboarding & Migration

| # | Capability | `ha_xiaomi_home` (`v0.5.0`) | UniHome (`v0.6.20`) | Standing |
| --- | --- | --- | --- | --- |
| A1 | Login methods | Browser OAuth2 with HA redirect URL (`homeassistant.local:8123` style). | In-app / panel QR scan + built-in OAuth2 fallback (`login_flow.py`, `cloud_oauth_submit`) + QR reauth (`reauth.py`). | **ahead** |
| A2 | Cloud regions | Six (`cn`, `de`, `i2`, `ru`, `sg`, `us`). | Same six (`CLOUD_REGIONS`). | **equal** |
| A3 | Setup steps | Multi-step wizard (EULA, region/language/redirect, network probe, browser OAuth, home/area/filter steps). | Mode selection + QR scan (or `MODE_LOCAL` zero-cloud setup); optional independent storage discovery (`import_xh.py`). | **ahead** |
| A4 | Local-only mode (no cloud account) | Not supported. | `MODE_LOCAL` explicitly disables `cloud_http` and `cloud_mqtt` and skips cloud credential auto-import; works with `xiaomihub`, rooted gateways, miIO LAN, and BLE. | **ahead** |
| A5 | Multiple Xiaomi accounts | One config entry per account. | Multiple accounts merged by `did` inside a single config entry. | **ahead** |
| A6 | Coexistence with `xiaomi_home` | Single `virtual_did` per entry. | Independent `client_id` preservation and automatic rotation on startup to prevent central hub MQTT kick-off loops. | **ahead** |
| A7 | Home & device filtering | Include/exclude by room, connection type, model, and device (AND/OR). | Live include/exclude filters in panel (`filters.py`) by home, room, protocol, model, and device; excluded devices are not polled or subscribed. | **equal** |
| A8 | Rooms -> HA areas | Configurable area naming rule; can overwrite on sync. | Assigns room to HA area only when unset; preserves manual user area assignments. | **equal** |
| A9 | Reauth on token expiry | Persistent notification; requires re-login via options flow. | Debounced repair issue + QR reauth flow; local paths stay operational while cloud transports resume without HA restart. | **ahead** |
| A10 | Migration & rollback assistant | Not provided. | `migration.py`, `migration-view.js`, and `unihome migrate` CLI: scans 6 source integrations, creates SHA-256 verified backups, preserves `entity_id`s/areas/labels/aliases, and supports lossless one-click rollback. | **ahead** |

---

## 2. Transports, Routing & Local Resilience

| # | Capability | `ha_xiaomi_home` (`v0.5.0`) | UniHome (`v0.6.20`) | Standing |
| --- | --- | --- | --- | --- |
| C1 | Central Hub local TLS MQTT | Supported in `cn` region via `_miot-central._tcp` zeroconf. | Supported across regions via zeroconf, manual host/port override, `18883`/`8883` dual-port fallback, and per-hub TOFU DER leaf-cert pinning. | **ahead** |
| C2 | Central Hub SSH / direct LAN fast-link | Not supported. | Read-only SSH probe (`central_ssh_probe`), `lan_direct` RAM relay (`<5 ms`), and SSH-to-mTLS fallback. | **ahead** |
| C3 | Multiple central hubs & failover | Assumes single hub; hub switch can stall. | One router path per hub with independent circuit breakers, latency ranking, and automatic mid-session failover. | **ahead** |
| C4 | Local-first routing & anti-blackhole | Coarse central -> LAN -> cloud preference. | Strict local-first invariant (cloud never overtakes healthy local paths), hedged reads, MIoT error failover (`-4003`, `-4004`, `-32601`, `-4001`, `-10006`, `-704042011`, `-704083036`), and in-flight write coalescing/deduplication. | **ahead** |
| C5 | Action retry safety on disconnect | Standard retry. | `AmbiguousTransportError` stops duplicate non-idempotent `call_action` retries after mid-flight send. | **ahead** |
| C6 | miIO LAN (`UDP 54321`) | Opt-in interface selection, 823-model allowlist, disabled when central hub is active. | 16-prop batched reads, batch step-down (`16 -> 4 -> 1`), LAN push subscribe, empty-IP `HELLO` subnet discovery, Roborock LAN, and 244 `miio2miot` legacy maps. | **ahead** |
| C7 | Rooted stock gateways | Not supported. | Confirm-gated root wizard, `gateway_root` MQTT bridge (`mgl03`, MGW2, Aqara E1), `:1883` attach, Zigbee/BLE/Mesh converters, and `gateway_control` service. | **ahead** |
| C8 | `xiaomihub` fast link | Not supported. | Dedicated frame-authenticated binary TCP/Unix link (`LINK-01`, `~1–2 ms`) + MQTT fallback (`unihome/transports/xiaomihub/`), pre-registered Mesh local takeover. | **ahead** |
| C9 | Direct BLE, Mesh & Linp push links | Not supported (cloud/central only). | Local `bleak` / `SmartCoreIoHub` adapter, ESPHome BLE proxies, `xiaomihub` BLE feed, MiBeacon v2–v5 + BTHome v1/v2, push-only `central_mips` local routing, button event bridging & Linp/RHJ decoders. | **ahead** |
| C10 | Cloud MQTT & HTTP | Cloud MQTT push + HTTP fallback. | Cloud MQTT v5 quota-aware client (`Receive Maximum`), synthetic DID filtering, token auto-refresh, and cloud HTTP last resort. | **ahead** |
| C11 | Offline startup (internet down) | Cloud dependency at startup can leave local devices unavailable. | Saved account snapshot boots local transports (`central_mips`, `miio_lan`, `xiaomihub`, `ble`) within seconds when cloud is unreachable. | **ahead** |
| C12 | Network & offline health checks | Periodic `ping` subprocess every 30 s; long passive timeouts. | Pure-Rust `unihome_core` microkernel (`0.1–0.4 ms` overhead) + Phase-2 Lifeguard three-state health (`10–20s` near-field mains outage, `2–6s` control-failure confirm, `0ms` recovery) + Plan A zero-wake Wi-Fi & 7-category multi-gateway offline authority. | **ahead** |

---

## 3. Spec Engine, Platforms & Automation

| # | Capability | `ha_xiaomi_home` (`v0.5.0`) | UniHome (`v0.6.20`) | Standing |
| --- | --- | --- | --- | --- |
| E1 | HA platforms | 18 (`binary_sensor`, `button`, `climate`, `cover`, `device_tracker`, `event`, `fan`, `humidifier`, `light`, `media_player`, `notify`, `number`, `select`, `sensor`, `switch`, `text`, `vacuum`, `water_heater`). | **25** (adds `lock`, `time`, `alarm_control_panel`, `scene`, `remote`, `update`, `camera`; HA 2026.9+ native APIs). | **ahead** |
| E2 | HA services | None (uses debug `text` entity). | **11** services with typed responses (`send_command`, `get_property`, `set_property`, `call_action`, `request_api`, `get_token`, `get_bindkey`, `renew_devices`, `refresh_spec`, `intelligent_speaker`, `gateway_control`). | **ahead** |
| E3 | Device automation triggers | Not implemented (`device_trigger.py` absent). | `device_trigger.py`: MIoT spec events, Zigbee/BLE/Mesh catalog actions, and binary/lock state transitions (active even if entity is disabled). | **ahead** |
| E4 | Bundled offline model catalog | LAN profile list (823 models). | **15,185** released `miot-spec-v2` models (`miot_models.json.gz`), ~4–6 ms indexed panel search. | **ahead** |
| E5 | Spec normalization & customizes | Shipped `spec_filter`/`spec_modify`/`spec_add` + `bool_trans`. | Unified `spec_patches.json` (**155** URN entries, schema-validated, declarative transforms) + **499** `miot_customizes` + live panel editor + `unihome_spec_patches.json` hot reload. | **ahead** |
| E6 | Entity ID stability | Unique IDs changed in `v0.5.0`. | Frozen golden `(unique_id, platform)` regression suite + `migrate.py` registry helper. | **ahead** |
| E7 | Unrecognized / spec-missing models | Can create placeholder `NA` entities or skip device. | Preserves HA device + availability + diagnostic `spec_missing` sensor + `spec_error` field in diagnostics. | **ahead** |
| E8 | UI & spec languages | 13 UI languages + cloud `multiLanguage` spec strings. | Same 13 UI languages (`translations/` + `frontend/i18n.js`) + cached per-instance `multiLanguage` spec translations with English fallback. | **equal** |

---

## 4. Diagnostics, Multi-Ecosystem, Energy & UI

| # | Capability | `ha_xiaomi_home` (`v0.5.0`) | UniHome (`v0.6.20`) | Standing |
| --- | --- | --- | --- | --- |
| O1 | Diagnostics download | Not implemented (`diagnostics.py` absent). | Entry & device diagnostics (`diagnostics.py`) using `async_redact_data`, IP/MAC masking, log scrubbing, router per-path metrics, `spec_patches` summary, `customizes` match report, and `spec_error`. | **ahead** |
| O2 | `system_health` | Not implemented. | `system_health.py` reporting version, cloud state, active paths, online devices, and entity count. | **ahead** |
| O3 | Latency & link observability | None. | Live panel p50/p99 sparklines + opt-in per-device diagnostic sensors (`last_seen`, `path`, `latency`, `failed`, `rssi`). | **ahead** |
| O4 | Smart poll suppression | Fixed poll timers. | `poll_only_if_no_local`, fresh `last_seen` suppression, exponential offline backoff, bounded concurrency (`Semaphore(4)`). | **ahead** |
| O5 | Multi-ecosystem protocol hub | Xiaomi / MIoT only. | Zero-overhead hub covering **16+ native LAN brands & protocols**, Thread/OTBR, Zigbee, Aqara, Matter, HomeKit, BLE, LAN IoT, and **SmartCore native Rust HomeKit, Matter 1.3 & Gemini Home bridges** (`1.23 ms` `OmniSwitchboard` dispatch). | **ahead** |
| O6 | Persistent ESPHome bridge | Not supported. | `esphome_bridge.py`: persistent connections, 8 entity domains, YAML/OTA & core updates, race-free takeover. | **ahead** |
| O7 | Grid Energy & Video | Not supported. | Multi-account **SGCC 95598** & **CSG** billing/TOU tariffs feeding HA Energy statistics; lossless on-demand WebRTC (`go2rtc`) & local camera/peephole event archive. | **ahead** |
| O8 | Sidebar panel & AI control | Options flow only. | Zero-build sidebar panel with compact cards, 4-tab modal, local light groups, live routing/keys/logs/settings/customizes/ecosystems/energy/AI/migration views (`5,655+` tests). | **ahead** |

---

## 5. Summary

Across **38** evaluated dimensions (`A1–A10`, `C1–C12`, `E1–E8`, `O1–O8`):
- **ahead**: 34
- **equal**: 4 (`A2`, `A7`, `A8`, `E8`)
- **behind**: 0
