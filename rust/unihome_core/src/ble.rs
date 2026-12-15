use mesh_core::crypto::{
    aes128_ccm_decrypt, aes128_ccm_encrypt, aes128_cmac, aes128_ecb_encrypt,
    aes128_ecb_encrypt_raw, ccm_keystream_xor, derive_beacon_key, derive_identity_key, mesh_k1,
    mesh_k2, mesh_k3, mesh_k4, mesh_s1, rgb_to_hsl16 as rust_rgb_to_hsl16, sar_encode as rust_sar_encode,
    verify_secure_network_beacon as rust_verify_beacon, Aes128Enc, AesKeyInit,
};
use mesh_core::esphome::{
    decode_esphome_raw_advs_ref, for_each_esphome_raw_adv, has_relevant_ble_ad as rust_has_rel,
};
use mesh_core::mibeacon::{
    decrypt_mibeacon_frame, decrypt_mibeacon_ref_with_cipher,
    expand_legacy_beaconkey as rust_expand_bkey, extract_fe95_dedup_fields as rust_extract_fe95,
    extract_mibeacon_full_counter_ref, is_placeholder_beaconkey as rust_is_ph_bkey, parse_mibeacon,
    parse_mibeacon_objects as rust_parse_objs, parse_mibeacon_objects_ref, parse_mibeacon_ref,
    u64_to_mac_le,
};
use mesh_core::BleMeshEngine as InnerBleEngine;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict, PyList, PyTuple};
use rustc_hash::{FxHashMap, FxHashSet};
use std::collections::{HashMap, VecDeque};

const GIL_RELEASE_MIN_BYTES: usize = 4096;
const REBOOT_SILENCE_MS: u64 = 600_000;
const U32_HALF: u32 = 0x7FFF_FFFF;

struct CachedBleKey {
    cipher: Aes128Enc,
    raw_key: [u8; 16],
    max_cnt: Option<u32>,
    cnt_mask: u64,
    last_seen_ms: u64,
    reboot_cnt: Option<u32>,
    reboot_hits: u8,
    auth_payloads: VecDeque<Vec<u8>>,
    dedup_window: usize,
}

impl CachedBleKey {
    fn new(cipher: Aes128Enc, raw_key: [u8; 16], dedup_window: usize) -> Self {
        Self {
            cipher,
            raw_key,
            max_cnt: None,
            cnt_mask: 0,
            last_seen_ms: 0,
            reboot_cnt: None,
            reboot_hits: 0,
            auth_payloads: VecDeque::with_capacity(dedup_window.max(2)),
            dedup_window: dedup_window.max(2),
        }
    }

    fn seed(&mut self, cnt: u32, now_ms: u64, payload: &[u8]) {
        self.max_cnt = Some(cnt);
        self.cnt_mask = 1;
        self.last_seen_ms = now_ms;
        self.reboot_cnt = None;
        self.reboot_hits = 0;
        self.auth_payloads.clear();
        if !payload.is_empty() {
            self.auth_payloads.push_back(payload.to_vec());
        }
    }

    fn record_payload(&mut self, payload: &[u8]) {
        if payload.is_empty() {
            return;
        }
        let cap = self.dedup_window.max(2);
        while self.auth_payloads.len() >= cap {
            self.auth_payloads.pop_front();
        }
        self.auth_payloads.push_back(payload.to_vec());
    }

    /// Exact mirror of UniHome `BleAdapter._accept_v4_counter`.
    /// Returns `(accepted, reset_triggered)`.
    fn accept_v4_counter(&mut self, cnt: u32, now_ms: u64) -> (bool, bool) {
        let Some(max_cnt) = self.max_cnt else {
            self.max_cnt = Some(cnt);
            self.cnt_mask = 1;
            self.last_seen_ms = now_ms;
            self.reboot_cnt = None;
            self.reboot_hits = 0;
            return (true, false);
        };
        let fwd = cnt.wrapping_sub(max_cnt);
        if (1..=U32_HALF).contains(&fwd) {
            self.cnt_mask = if fwd < 64 {
                (self.cnt_mask << fwd) | 1
            } else {
                1
            };
            self.max_cnt = Some(cnt);
            self.last_seen_ms = now_ms;
            self.reboot_cnt = None;
            self.reboot_hits = 0;
            return (true, false);
        }
        let bwd = max_cnt.wrapping_sub(cnt);
        let in_window = bwd < 64 && cnt != 0;
        let next_after_reboot = self.reboot_cnt.is_some_and(|rc| cnt == rc.wrapping_add(1));
        let seen_in_window = in_window && (self.cnt_mask & (1u64 << bwd)) != 0;
        if (fwd == 0 || seen_in_window) && !next_after_reboot {
            return (false, false);
        }
        if in_window && self.reboot_cnt.is_none() {
            self.cnt_mask |= 1u64 << bwd;
            self.last_seen_ms = now_ms;
            return (true, false);
        }
        let mut reset_ok = false;
        if self.last_seen_ms > 0
            && now_ms.saturating_sub(self.last_seen_ms) >= REBOOT_SILENCE_MS
            && (cnt < max_cnt || cnt <= 1)
        {
            reset_ok = true;
        } else if self.reboot_cnt.is_some_and(|rc| cnt > rc) && (!in_window || next_after_reboot) {
            self.reboot_hits = self.reboot_hits.saturating_add(1);
            self.reboot_cnt = Some(cnt);
            if self.reboot_hits >= 2 {
                reset_ok = true;
            }
        } else if !in_window && cnt < max_cnt {
            self.reboot_cnt = Some(cnt);
            self.reboot_hits = 1;
        }
        if !reset_ok {
            return (false, false);
        }
        self.auth_payloads.clear();
        self.reboot_cnt = None;
        self.reboot_hits = 0;
        self.max_cnt = Some(cnt);
        self.cnt_mask = 1;
        self.last_seen_ms = now_ms;
        (true, true)
    }
}

#[pyclass]
pub struct BleMeshEngine {
    inner: InnerBleEngine,
    mibeacon_keys: FxHashMap<u64, CachedBleKey>,
}

#[pymethods]
impl BleMeshEngine {
    #[new]
    #[pyo3(signature = (capacity = 2048))]
    pub fn new(capacity: usize) -> Self {
        Self {
            inner: InnerBleEngine::new(capacity),
            mibeacon_keys: FxHashMap::default(),
        }
    }

    pub fn pin_device(&mut self, mac: u64) {
        self.inner.pin_device(mac);
    }

    pub fn unpin_device(&mut self, mac: u64) {
        self.inner.unpin_device(mac);
    }

    pub fn invalidate_device(&mut self, mac: u64) {
        self.inner.invalidate_device(mac);
        if let Some(kentry) = self.mibeacon_keys.get_mut(&mac) {
            kentry.max_cnt = None;
            kentry.cnt_mask = 0;
            kentry.last_seen_ms = 0;
            kentry.reboot_cnt = None;
            kentry.reboot_hits = 0;
            kentry.auth_payloads.clear();
        }
    }

    #[pyo3(signature = (mac, key, dedup_window = 8))]
    pub fn register_mibeacon_key(&mut self, mac: u64, key: &[u8], dedup_window: usize) -> bool {
        if mac == 0 || rust_is_ph_bkey(key) {
            return false;
        }
        let key16: [u8; 16] = if key.len() == 16 {
            key.try_into().unwrap()
        } else if key.len() == 12 {
            let Ok(exp) = rust_expand_bkey(key, true) else {
                return false;
            };
            let Ok(k16) = exp.as_slice().try_into() else {
                return false;
            };
            k16
        } else {
            return false;
        };
        let dedup_cap = dedup_window.max(2);
        if let Some(existing) = self.mibeacon_keys.get(&mac) {
            if existing.raw_key == key16 && existing.dedup_window == dedup_cap {
                return true;
            }
        }
        let cipher = Aes128Enc::new((&key16).into());
        self.mibeacon_keys
            .insert(mac, CachedBleKey::new(cipher, key16, dedup_cap));
        self.inner.pin_device(mac);
        self.inner.invalidate_device(mac);
        true
    }

    pub fn seed_mibeacon_v4_state(&mut self, mac: u64, cnt: u32, now_ms: u64, payload: &[u8]) {
        if let Some(kentry) = self.mibeacon_keys.get_mut(&mac) {
            if kentry.max_cnt.is_none() {
                kentry.seed(cnt, now_ms, payload);
            } else {
                let (accepted, _) = kentry.accept_v4_counter(cnt, now_ms);
                if accepted && !kentry.auth_payloads.iter().any(|p| p.as_slice() == payload) {
                    kentry.record_payload(payload);
                }
            }
        }
    }

    pub fn unregister_mibeacon_key(&mut self, mac: u64) {
        if self.mibeacon_keys.remove(&mac).is_some() {
            self.inner.unpin_device(mac);
            self.inner.invalidate_device(mac);
        }
    }

    pub fn clear_mibeacon_keys(&mut self) {
        for (mac, _) in self.mibeacon_keys.drain() {
            self.inner.unpin_device(mac);
            self.inner.invalidate_device(mac);
        }
    }

    /// Single-FFI fused MiBeacon v4/v5 ingest (pre-decrypt payload check + ARMv8 AES-CCM + exact UniHome replay + TLV split).
    /// Returns `Some((status, mac_u64, pdid, cnt, objs_opt, registered))`:
    /// - `status == 0`: duplicate/replay (RSSI observed)
    /// - `status == 1`: authenticated & decrypted (`objs` is list of `(eid, bytes)`)
    /// - `status == 2`: bad/malformed frame
    /// - `None`: fallback to Python path (unknown/unregistered/plain/v2/mesh/auth-error).
    #[allow(clippy::type_complexity)]
    #[pyo3(signature = (proxy_id, raw, fallback_mac_u64 = 0, rssi = -75, now_ms = 0))]
    pub fn ingest_mibeacon_fast<'py>(
        &mut self,
        py: Python<'py>,
        proxy_id: u16,
        raw: &[u8],
        fallback_mac_u64: u64,
        rssi: i16,
        now_ms: u64,
    ) -> PyResult<Option<(u8, u64, u16, u32, Option<Bound<'py, PyList>>, bool)>> {
        let fb_ml = (fallback_mac_u64 != 0).then(|| u64_to_mac_le(fallback_mac_u64));
        let Ok(fr) = parse_mibeacon_ref(raw, fb_ml) else {
            return Ok(Some((2, 0, 0, 0, None, false)));
        };
        if !fr.has_object || !fr.encrypted || fr.version < 4 || fr.is_mesh {
            return Ok(None);
        }
        let Some(kentry) = self.mibeacon_keys.get_mut(&fr.mac_u64) else {
            if fr.mac_u64 != 0 && proxy_id != 0 {
                self.inner.observe_rssi(proxy_id, fr.mac_u64, rssi);
            }
            return Ok(None);
        };
        let full_cnt = extract_mibeacon_full_counter_ref(&fr);
        if kentry.reboot_cnt.is_none()
            && kentry
                .auth_payloads
                .iter()
                .any(|p| p.as_slice() == fr.payload)
        {
            if proxy_id != 0 {
                self.inner
                    .ingest_frame_and_check_new(proxy_id, fr.mac_u64, raw, rssi, now_ms);
            }
            return Ok(Some((0, fr.mac_u64, fr.product_id, full_cnt, None, fr.registered)));
        }
        let Ok((plain, cnt)) = decrypt_mibeacon_ref_with_cipher(&fr, Some(&kentry.cipher), &kentry.raw_key)
        else {
            return Ok(None);
        };
        let (accepted, reset_ok) = kentry.accept_v4_counter(cnt, now_ms);
        if !accepted {
            if proxy_id != 0 {
                self.inner.observe_rssi(proxy_id, fr.mac_u64, rssi);
            }
            return Ok(Some((0, fr.mac_u64, fr.product_id, cnt, None, fr.registered)));
        }
        if reset_ok {
            self.inner.invalidate_device(fr.mac_u64);
        }
        kentry.record_payload(fr.payload);
        if proxy_id != 0 {
            self.inner
                .ingest_frame_and_check_new(proxy_id, fr.mac_u64, raw, rssi, now_ms);
        }
        let objs = parse_mibeacon_objects_ref(&plain, true);
        let out = PyList::empty_bound(py);
        for (eid, edata) in objs {
            out.append((eid, PyBytes::new_bound(py, edata)))?;
        }
        Ok(Some((1, fr.mac_u64, fr.product_id, cnt, Some(out), fr.registered)))
    }

    pub fn ingest_frame_and_check_new(
        &mut self,
        proxy_id: u16,
        mac: u64,
        frame_bytes: &[u8],
        rssi: i16,
        now_ms: u64,
    ) -> bool {
        self.inner
            .ingest_frame_and_check_new(proxy_id, mac, frame_bytes, rssi, now_ms)
    }

    pub fn ingest_and_check_new(&mut self, proxy_id: u16, mac: u64, pkt_id: u16, rssi: i16) -> bool {
        self.inner.ingest_and_check_new(proxy_id, mac, pkt_id, rssi)
    }

    pub fn observe_rssi(&mut self, proxy_id: u16, mac: u64, rssi: i16) {
        self.inner.observe_rssi(proxy_id, mac, rssi);
    }

    #[pyo3(signature = (mac, current_proxy = None, hysteresis_db = 5))]
    pub fn resolve_nearest_proxy(
        &self,
        mac: u64,
        current_proxy: Option<u16>,
        hysteresis_db: i16,
    ) -> Option<u16> {
        self.inner.resolve_nearest_proxy(mac, current_proxy, hysteresis_db)
    }

    pub fn proxy_rssi_map(&self, mac: u64) -> Vec<(u16, i32)> {
        self.inner.proxy_rssi_map(mac)
    }

    #[pyo3(signature = (current_proxies = None, hysteresis_db = 5))]
    pub fn resolve_nearest_proxies(
        &self,
        current_proxies: Option<HashMap<u64, u16>>,
        hysteresis_db: i16,
    ) -> Vec<(u64, u16, i32)> {
        let fx: Option<FxHashMap<u64, u16>> = current_proxies.map(|m| m.into_iter().collect());
        self.inner.resolve_nearest_proxies(fx.as_ref(), hysteresis_db)
    }

    #[pyo3(signature = (hysteresis_db = 5, current_proxies = None))]
    pub fn all_nearest_proxies(
        &self,
        hysteresis_db: i16,
        current_proxies: Option<HashMap<u64, u16>>,
    ) -> Vec<(u64, u16, i32)> {
        let fx: Option<FxHashMap<u64, u16>> = current_proxies.map(|m| m.into_iter().collect());
        self.inner.resolve_nearest_proxies(fx.as_ref(), hysteresis_db)
    }

    pub fn decrypt_mibeacon<'py>(
        &self,
        py: Python<'py>,
        key: &[u8],
        nonce: &[u8],
        aad: &[u8],
        ciphertext: &[u8],
        tag: &[u8],
    ) -> PyResult<Option<Bound<'py, PyBytes>>> {
        let out = if ciphertext.len() >= GIL_RELEASE_MIN_BYTES {
            py.allow_threads(|| self.inner.decrypt_mibeacon_v4(key, nonce, aad, ciphertext, tag))
        } else {
            self.inner.decrypt_mibeacon_v4(key, nonce, aad, ciphertext, tag)
        };
        Ok(out.map(|b| PyBytes::new_bound(py, &b)))
    }

    pub fn stats<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let st = self.inner.stats();
        let d = PyDict::new_bound(py);
        d.set_item("total_packets", st.total_packets)?;
        d.set_item("duplicate_packets", st.duplicate_packets)?;
        d.set_item("unique_packets", st.unique_packets)?;
        d.set_item("tracked_devices", st.tracked_devices)?;
        d.set_item("capacity", st.capacity)?;
        d.set_item("pinned_devices", st.pinned_devices)?;
        d.set_item("evicted_devices", st.evicted_devices)?;
        let rate = if st.total_packets > 0 {
            ((st.duplicate_packets as f64) * 1000.0 / (st.total_packets as f64)).round() / 10.0
        } else {
            0.0
        };
        d.set_item("duplicate_intercept_rate_pct", rate)?;
        Ok(d)
    }

    pub fn reset(&mut self) {
        self.inner.reset();
        self.mibeacon_keys.clear();
    }
}

#[pyfunction]
#[pyo3(signature = (raw, fallback_mac_u64 = 0))]
pub fn extract_fe95_dedup_fields(
    raw: &[u8],
    fallback_mac_u64: u64,
) -> Option<(u16, u8, u16, u8, u64, u16, bool, bool, bool, bool, u16)> {
    rust_extract_fe95(raw, fallback_mac_u64).map(|f| {
        (
            f.frame_ctrl,
            f.version,
            f.product_id,
            f.frame_cnt,
            f.mac_u64,
            f.pkt_id,
            f.encrypted,
            f.has_object,
            f.is_mesh,
            f.registered,
            f.mesh_info,
        )
    })
}

#[pyfunction]
#[pyo3(signature = (raw, bindkey, fallback_mac = None))]
pub fn parse_and_decrypt_mibeacon<'py>(
    py: Python<'py>,
    raw: &[u8],
    bindkey: &[u8],
    fallback_mac: Option<&str>,
) -> PyResult<Bound<'py, PyTuple>> {
    let (frame, plain, cnt) = if raw.len() >= GIL_RELEASE_MIN_BYTES {
        py.allow_threads(|| -> Result<_, String> {
            let f = parse_mibeacon(raw, fallback_mac).map_err(|e| e.to_string())?;
            let (p, c) = decrypt_mibeacon_frame(&f, bindkey).map_err(|e| e.to_string())?;
            Ok((f, p, c))
        })
    } else {
        (|| -> Result<_, String> {
            let f = parse_mibeacon(raw, fallback_mac).map_err(|e| e.to_string())?;
            let (p, c) = decrypt_mibeacon_frame(&f, bindkey).map_err(|e| e.to_string())?;
            Ok((f, p, c))
        })()
    }
    .map_err(PyValueError::new_err)?;
    let elems: [PyObject; 14] = [
        frame.version.into_py(py),
        frame.frame_ctrl.into_py(py),
        frame.product_id.into_py(py),
        frame.frame_cnt.into_py(py),
        frame.mac.into_py(py),
        frame.encrypted.into_py(py),
        frame.has_object.into_py(py),
        frame.is_mesh.into_py(py),
        frame.registered.into_py(py),
        frame.auth_mode.into_py(py),
        frame.capability.into_py(py),
        frame.mesh_info.into_py(py),
        PyBytes::new_bound(py, &plain).into_py(py),
        cnt.into_py(py),
    ];
    Ok(PyTuple::new_bound(py, elems))
}

#[pyfunction]
pub fn decrypt_mibeacon_v2_ctr<'py>(
    py: Python<'py>,
    key: &[u8],
    nonce13: &[u8],
    data: &[u8],
) -> PyResult<Bound<'py, PyBytes>> {
    if key.len() != 16 || nonce13.len() != 13 {
        return Err(PyValueError::new_err("expected 16-byte key and 13-byte nonce"));
    }
    if data.len() > 65535 * 16 {
        return Err(PyValueError::new_err("MiBeacon v2 CTR payload exceeds 65535 AES blocks"));
    }
    let key16: &[u8; 16] = key.try_into().unwrap();
    let n13: &[u8; 13] = nonce13.try_into().unwrap();
    let plain = if data.len() >= GIL_RELEASE_MIN_BYTES {
        py.allow_threads(|| ccm_keystream_xor(key16, n13, data))
    } else {
        ccm_keystream_xor(key16, n13, data)
    };
    Ok(PyBytes::new_bound(py, &plain))
}

#[pyfunction]
#[pyo3(signature = (plain, stop_on_zero_len = true))]
pub fn parse_mibeacon_objects<'py>(
    py: Python<'py>,
    plain: &[u8],
    stop_on_zero_len: bool,
) -> PyResult<Bound<'py, PyList>> {
    let items = rust_parse_objs(plain, stop_on_zero_len);
    let out = PyList::empty_bound(py);
    for (eid, data) in items {
        out.append((eid, PyBytes::new_bound(py, &data)))?;
    }
    Ok(out)
}

#[pyfunction]
pub fn has_relevant_ble_ad(raw: &[u8]) -> bool {
    rust_has_rel(raw)
}

fn extract_tracked_u64s(obj: &Bound<'_, PyAny>) -> PyResult<Vec<u64>> {
    if let Ok(v) = obj.extract::<Vec<u64>>() {
        return Ok(v);
    }
    let iter = obj.iter()?;
    let mut out = Vec::with_capacity(obj.len().unwrap_or(0));
    for item in iter {
        out.push(item?.extract::<u64>()?);
    }
    Ok(out)
}

#[pyfunction]
#[pyo3(signature = (payload, relevant_only = false, tracked_u64s = None))]
pub fn decode_esphome_raw_advs<'py>(
    py: Python<'py>,
    payload: &[u8],
    relevant_only: bool,
    tracked_u64s: Option<Bound<'py, PyAny>>,
) -> PyResult<Bound<'py, PyList>> {
    let out = PyList::empty_bound(py);
    let tracked_vec = match tracked_u64s {
        Some(obj) if !obj.is_none() => extract_tracked_u64s(&obj)?,
        _ => Vec::new(),
    };
    if tracked_vec.is_empty() {
        if payload.len() >= GIL_RELEASE_MIN_BYTES {
            let items = py.allow_threads(|| decode_esphome_raw_advs_ref(payload, relevant_only));
            for adv in items {
                out.append((adv.address, adv.rssi, adv.address_type, PyBytes::new_bound(py, adv.data)))?;
            }
        } else {
            let mut err: PyResult<()> = Ok(());
            for_each_esphome_raw_adv(payload, relevant_only, |adv| {
                if err.is_ok() {
                    if let Err(e) = out.append((
                        adv.address,
                        adv.rssi,
                        adv.address_type,
                        PyBytes::new_bound(py, adv.data),
                    )) {
                        err = Err(e);
                    }
                }
            });
            err?;
        }
        return Ok(out);
    }

    let tracked_set: Option<FxHashSet<u64>> = (tracked_vec.len() > 16)
        .then(|| tracked_vec.iter().copied().collect());
    let is_tracked = |addr: u64| -> bool {
        if let Some(ref set) = tracked_set {
            set.contains(&addr)
        } else {
            tracked_vec.contains(&addr)
        }
    };
    if payload.len() >= GIL_RELEASE_MIN_BYTES {
        let items = py.allow_threads(|| {
            let mut kept = Vec::new();
            for_each_esphome_raw_adv(payload, false, |adv| {
                let keep = is_tracked(adv.address)
                    || (!relevant_only || (!adv.data.is_empty() && rust_has_rel(adv.data)));
                if keep {
                    kept.push(adv);
                }
            });
            kept
        });
        for adv in items {
            out.append((adv.address, adv.rssi, adv.address_type, PyBytes::new_bound(py, adv.data)))?;
        }
    } else {
        let mut err: PyResult<()> = Ok(());
        for_each_esphome_raw_adv(payload, false, |adv| {
            if err.is_ok() {
                let keep = is_tracked(adv.address)
                    || (!relevant_only || (!adv.data.is_empty() && rust_has_rel(adv.data)));
                if keep {
                    if let Err(e) = out.append((
                        adv.address,
                        adv.rssi,
                        adv.address_type,
                        PyBytes::new_bound(py, adv.data),
                    )) {
                        err = Err(e);
                    }
                }
            }
        });
        err?;
    }
    Ok(out)
}

#[pyfunction]
pub fn aes_ecb<'py>(py: Python<'py>, key: &[u8], data: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
    if key.len() != 16 {
        return Err(PyValueError::new_err("AES-128-ECB key must be 16 bytes"));
    }
    let key16: &[u8; 16] = key.try_into().unwrap();
    if data.len() == 16 {
        let b16: &[u8; 16] = data.try_into().unwrap();
        let out = aes128_ecb_encrypt(key16, b16);
        return Ok(PyBytes::new_bound(py, &out));
    }
    let out = if data.len() >= GIL_RELEASE_MIN_BYTES {
        py.allow_threads(|| aes128_ecb_encrypt_raw(key16, data))
    } else {
        aes128_ecb_encrypt_raw(key16, data)
    }
    .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn aes_cmac<'py>(py: Python<'py>, key: &[u8], msg: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
    if key.len() != 16 {
        return Err(PyValueError::new_err("AES-CMAC key must be 16 bytes"));
    }
    let key16: &[u8; 16] = key.try_into().unwrap();
    let tag = if msg.len() >= GIL_RELEASE_MIN_BYTES {
        py.allow_threads(|| aes128_cmac(key16, msg))
    } else {
        aes128_cmac(key16, msg)
    };
    Ok(PyBytes::new_bound(py, &tag))
}

#[pyfunction]
#[pyo3(signature = (key, nonce, aad, plaintext, tag_len = 4))]
pub fn aes_ccm_encrypt<'py>(
    py: Python<'py>,
    key: &[u8],
    nonce: &[u8],
    aad: &[u8],
    plaintext: &[u8],
    tag_len: usize,
) -> PyResult<(Bound<'py, PyBytes>, Bound<'py, PyBytes>)> {
    if key.len() != 16 {
        return Err(PyValueError::new_err("AES key must be 16 bytes"));
    }
    let key16: &[u8; 16] = key.try_into().unwrap();
    let (ct, tag) = if plaintext.len() >= GIL_RELEASE_MIN_BYTES {
        py.allow_threads(|| aes128_ccm_encrypt(key16, nonce, aad, plaintext, tag_len))
    } else {
        aes128_ccm_encrypt(key16, nonce, aad, plaintext, tag_len)
    }
    .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok((PyBytes::new_bound(py, &ct), PyBytes::new_bound(py, &tag)))
}

#[pyfunction]
pub fn aes_ccm_decrypt<'py>(
    py: Python<'py>,
    key: &[u8],
    nonce: &[u8],
    aad: &[u8],
    ciphertext: &[u8],
    tag: &[u8],
) -> PyResult<Bound<'py, PyBytes>> {
    if key.len() != 16 {
        return Err(PyValueError::new_err("AES key must be 16 bytes"));
    }
    let key16: &[u8; 16] = key.try_into().unwrap();
    let pt = if ciphertext.len() >= GIL_RELEASE_MIN_BYTES {
        py.allow_threads(|| aes128_ccm_decrypt(key16, nonce, aad, ciphertext, tag))
    } else {
        aes128_ccm_decrypt(key16, nonce, aad, ciphertext, tag)
    }
    .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &pt))
}

#[pyfunction]
pub fn py_mesh_s1<'py>(py: Python<'py>, m: &[u8]) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &mesh_s1(m))
}

#[pyfunction]
pub fn py_mesh_k1<'py>(py: Python<'py>, n: &[u8], salt: &[u8], p: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
    if salt.len() != 16 {
        return Err(PyValueError::new_err("salt must be 16 bytes"));
    }
    let s16: &[u8; 16] = salt.try_into().unwrap();
    Ok(PyBytes::new_bound(py, &mesh_k1(n, s16, p)))
}

#[pyfunction]
#[pyo3(signature = (netkey, p = None))]
pub fn py_mesh_k2<'py>(
    py: Python<'py>,
    netkey: &[u8],
    p: Option<&[u8]>,
) -> PyResult<(u8, Bound<'py, PyBytes>, Bound<'py, PyBytes>)> {
    if netkey.len() != 16 {
        return Err(PyValueError::new_err("netkey must be 16 bytes"));
    }
    let k16: &[u8; 16] = netkey.try_into().unwrap();
    let (nid, enc, privk) = mesh_k2(k16, p.unwrap_or(b"\x00"));
    Ok((nid, PyBytes::new_bound(py, &enc), PyBytes::new_bound(py, &privk)))
}

#[pyfunction]
pub fn py_mesh_k3<'py>(py: Python<'py>, netkey: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
    if netkey.len() != 16 {
        return Err(PyValueError::new_err("netkey must be 16 bytes"));
    }
    Ok(PyBytes::new_bound(py, &mesh_k3(netkey.try_into().unwrap())))
}

#[pyfunction]
pub fn py_mesh_k4(appkey: &[u8]) -> PyResult<u8> {
    if appkey.len() != 16 {
        return Err(PyValueError::new_err("appkey must be 16 bytes"));
    }
    Ok(mesh_k4(appkey.try_into().unwrap()))
}

#[pyfunction]
pub fn py_derive_identity_key<'py>(py: Python<'py>, netkey: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
    if netkey.len() != 16 {
        return Err(PyValueError::new_err("netkey must be 16 bytes"));
    }
    Ok(PyBytes::new_bound(py, &derive_identity_key(netkey.try_into().unwrap())))
}

#[pyfunction]
pub fn py_derive_beacon_key<'py>(py: Python<'py>, netkey: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
    if netkey.len() != 16 {
        return Err(PyValueError::new_err("netkey must be 16 bytes"));
    }
    Ok(PyBytes::new_bound(py, &derive_beacon_key(netkey.try_into().unwrap())))
}

#[pyfunction]
pub fn verify_secure_network_beacon(
    beacon: &[u8],
    network_id: &[u8],
    beacon_key: &[u8],
) -> Option<(u8, u32)> {
    if network_id.len() != 8 || beacon_key.len() != 16 {
        return None;
    }
    rust_verify_beacon(beacon, network_id.try_into().ok()?, beacon_key.try_into().ok()?)
}

#[pyfunction]
#[pyo3(signature = (msg_type, payload, mtu = 23))]
pub fn sar_encode<'py>(py: Python<'py>, msg_type: u8, payload: &[u8], mtu: usize) -> PyResult<Bound<'py, PyList>> {
    let chunks = rust_sar_encode(msg_type, payload, mtu);
    let out = PyList::empty_bound(py);
    for c in chunks {
        out.append(PyBytes::new_bound(py, &c))?;
    }
    Ok(out)
}

#[pyfunction]
pub fn rgb_to_hsl16(r: u8, g: u8, b: u8) -> (u16, u16, u16) {
    rust_rgb_to_hsl16(r, g, b)
}

#[pyfunction]
#[pyo3(signature = (key, strict = false))]
pub fn expand_legacy_beaconkey<'py>(
    py: Python<'py>,
    key: &[u8],
    strict: bool,
) -> PyResult<Bound<'py, PyBytes>> {
    let out = rust_expand_bkey(key, strict).map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn is_placeholder_beaconkey(raw: &[u8]) -> bool {
    rust_is_ph_bkey(raw)
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<BleMeshEngine>()?;
    m.add_function(wrap_pyfunction!(extract_fe95_dedup_fields, m)?)?;
    m.add_function(wrap_pyfunction!(parse_and_decrypt_mibeacon, m)?)?;
    m.add_function(wrap_pyfunction!(decrypt_mibeacon_v2_ctr, m)?)?;
    m.add_function(wrap_pyfunction!(parse_mibeacon_objects, m)?)?;
    m.add_function(wrap_pyfunction!(has_relevant_ble_ad, m)?)?;
    m.add_function(wrap_pyfunction!(decode_esphome_raw_advs, m)?)?;
    m.add_function(wrap_pyfunction!(aes_ecb, m)?)?;
    m.add_function(wrap_pyfunction!(aes_cmac, m)?)?;
    m.add_function(wrap_pyfunction!(aes_ccm_encrypt, m)?)?;
    m.add_function(wrap_pyfunction!(aes_ccm_decrypt, m)?)?;
    m.add_function(wrap_pyfunction!(py_mesh_s1, m)?)?;
    m.add_function(wrap_pyfunction!(py_mesh_k1, m)?)?;
    m.add_function(wrap_pyfunction!(py_mesh_k2, m)?)?;
    m.add_function(wrap_pyfunction!(py_mesh_k3, m)?)?;
    m.add_function(wrap_pyfunction!(py_mesh_k4, m)?)?;
    m.add_function(wrap_pyfunction!(py_derive_identity_key, m)?)?;
    m.add_function(wrap_pyfunction!(py_derive_beacon_key, m)?)?;
    m.add_function(wrap_pyfunction!(verify_secure_network_beacon, m)?)?;
    m.add_function(wrap_pyfunction!(sar_encode, m)?)?;
    m.add_function(wrap_pyfunction!(rgb_to_hsl16, m)?)?;
    m.add_function(wrap_pyfunction!(expand_legacy_beaconkey, m)?)?;
    m.add_function(wrap_pyfunction!(is_placeholder_beaconkey, m)?)?;
    Ok(())
}
