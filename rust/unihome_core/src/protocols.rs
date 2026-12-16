use crate::py_util::{dict_set, maybe_allow_threads, GIL_RELEASE_MIN_BYTES};
use mesh_core::crypto::{rc4_drop as rust_rc4_drop, Rc4Keystream};
use protocols_core::upnp_igd::{
    discover_igd_ssdp as rust_discover_igd_ssdp,
    fetch_igd_description as rust_fetch_igd_description,
    fetch_miwifi_init_info as rust_fetch_miwifi_init_info,
    poll_igd_status as rust_poll_igd_status,
};
use protocols_core::{
    aqara, broadlink, cloud_rc4, gree, haier, midea, miio::MiioCrypto as InnerMiioCrypto,
    tplink, tuya, zhonghong,
};
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict, PyList};

#[pyclass]
pub struct MiioCrypto {
    inner: InnerMiioCrypto,
}

#[pymethods]
impl MiioCrypto {
    #[new]
    pub fn new(token: &[u8]) -> PyResult<Self> {
        let inner = InnerMiioCrypto::new(token).map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok(Self { inner })
    }

    pub fn encrypt<'py>(&self, py: Python<'py>, plaintext: &[u8]) -> Bound<'py, PyBytes> {
        let out = maybe_allow_threads!(py, plaintext.len(), self.inner.encrypt(plaintext));
        PyBytes::new_bound(py, &out)
    }

    pub fn decrypt<'py>(&self, py: Python<'py>, ciphertext: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
        let out = maybe_allow_threads!(py, ciphertext.len(), self.inner.decrypt(ciphertext))
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok(PyBytes::new_bound(py, &out))
    }

    pub fn pack<'py>(
        &self,
        py: Python<'py>,
        did: u64,
        stamp: u32,
        plaintext: &[u8],
    ) -> PyResult<Bound<'py, PyBytes>> {
        let out = maybe_allow_threads!(py, plaintext.len(), self.inner.pack(did, stamp, plaintext))
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok(PyBytes::new_bound(py, &out))
    }

    pub fn unpack<'py>(&self, py: Python<'py>, frame: &[u8]) -> PyResult<(u64, u32, Bound<'py, PyBytes>)> {
        let (did, stamp, plain) = maybe_allow_threads!(py, frame.len(), self.inner.unpack(frame))
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok((did, stamp, PyBytes::new_bound(py, &plain)))
    }
}

#[pyclass]
pub struct Rc4Cipher {
    key: Vec<u8>,
    offset: usize,
    ks: Rc4Keystream,
}

#[pymethods]
impl Rc4Cipher {
    #[new]
    pub fn new(key: &[u8]) -> PyResult<Self> {
        let ks = Rc4Keystream::new(key, 0)
            .ok_or_else(|| PyValueError::new_err("empty RC4 key"))?;
        Ok(Self {
            key: key.to_vec(),
            offset: 0,
            ks,
        })
    }

    pub fn drop(&mut self, py: Python<'_>, n: usize) -> PyResult<()> {
        if n == 0 {
            return Ok(());
        }
        let next_off = self
            .offset
            .checked_add(n)
            .ok_or_else(|| PyValueError::new_err("RC4 keystream offset overflow"))?;
        let key = &self.key;
        let ks = maybe_allow_threads!(py, n, Rc4Keystream::new(key, next_off))
            .ok_or_else(|| PyValueError::new_err("empty RC4 key"))?;
        self.offset = next_off;
        self.ks = ks;
        Ok(())
    }

    pub fn crypt<'py>(&mut self, py: Python<'py>, data: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
        let next_off = self
            .offset
            .checked_add(data.len())
            .ok_or_else(|| PyValueError::new_err("RC4 keystream offset overflow"))?;
        let ks_cur = self.ks;
        let key = &self.key;
        let (out, next_ks) = maybe_allow_threads!(py, data.len(), {
            let out = ks_cur.apply(data);
            let next_ks = Rc4Keystream::new(key, next_off);
            (out, next_ks)
        });
        let next_ks = next_ks.ok_or_else(|| PyValueError::new_err("empty RC4 key"))?;
        self.offset = next_off;
        self.ks = next_ks;
        Ok(PyBytes::new_bound(py, &out))
    }
}

#[pyclass(name = "TuyaStreamCodec")]
pub struct PyTuyaStreamCodec {
    inner: tuya::TuyaStreamCodec,
}

#[pymethods]
impl PyTuyaStreamCodec {
    #[new]
    #[pyo3(signature = (max_frame = 65536))]
    pub fn new(max_frame: usize) -> Self {
        Self {
            inner: tuya::TuyaStreamCodec::new(max_frame),
        }
    }

    pub fn feed_bytes<'py>(
        &mut self,
        py: Python<'py>,
        chunk: &[u8],
    ) -> PyResult<Bound<'py, PyList>> {
        let frames = maybe_allow_threads!(py, chunk.len(), self.inner.feed_bytes(chunk))
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        let out = PyList::empty_bound(py);
        for f in frames {
            out.append((f.prefix, f.seqno, f.cmd, PyBytes::new_bound(py, &f.raw)))?;
        }
        Ok(out)
    }

    #[staticmethod]
    pub fn build_55aa_crc<'py>(
        py: Python<'py>,
        seqno: u32,
        cmd: u32,
        body: &[u8],
    ) -> PyResult<Bound<'py, PyBytes>> {
        let out = tuya::TuyaStreamCodec::build_55aa_crc(seqno, cmd, body)
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok(PyBytes::new_bound(py, &out))
    }

    #[staticmethod]
    pub fn build_55aa_hmac<'py>(
        py: Python<'py>,
        seqno: u32,
        cmd: u32,
        body: &[u8],
        hmac_key: &[u8],
    ) -> PyResult<Bound<'py, PyBytes>> {
        let out = tuya::TuyaStreamCodec::build_55aa_hmac(seqno, cmd, body, hmac_key)
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok(PyBytes::new_bound(py, &out))
    }

    #[staticmethod]
    pub fn build_6699_gcm<'py>(
        py: Python<'py>,
        seqno: u32,
        cmd: u32,
        iv12: &[u8],
        plain_body: &[u8],
        session_key: &[u8],
    ) -> PyResult<Bound<'py, PyBytes>> {
        let iv: &[u8; 12] = iv12
            .try_into()
            .map_err(|_| PyValueError::new_err("iv12 must be 12 bytes"))?;
        let key: &[u8; 16] = session_key
            .try_into()
            .map_err(|_| PyValueError::new_err("session_key must be 16 bytes"))?;
        let out = tuya::TuyaStreamCodec::build_6699_gcm(seqno, cmd, iv, plain_body, key)
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok(PyBytes::new_bound(py, &out))
    }
}

#[pyfunction]
pub fn rc4_drop<'py>(py: Python<'py>, key: &[u8], drop_bytes: usize, data: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
    if key.is_empty() {
        return Err(PyValueError::new_err("empty RC4 key"));
    }
    let out = maybe_allow_threads!(py, data.len(), rust_rc4_drop(key, drop_bytes, data));
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn rc4_sign_nonce(ssecurity: &str, nonce: &str) -> PyResult<String> {
    cloud_rc4::sign_nonce(ssecurity, nonce).map_err(|e| PyValueError::new_err(e.to_string()))
}

#[pyfunction]
pub fn rc4_signature(method: &str, path: &str, signed_nonce: &str, params: Vec<(String, String)>) -> String {
    cloud_rc4::signature(method, path, signed_nonce, &params)
}

#[pyfunction]
pub fn rc4_encrypt_b64(py: Python<'_>, signed_nonce: &str, text: &[u8]) -> PyResult<String> {
    maybe_allow_threads!(py, text.len(), cloud_rc4::encrypt_b64(signed_nonce, text))
        .map_err(|e| PyValueError::new_err(e.to_string()))
}

#[pyfunction]
pub fn rc4_decrypt_b64<'py>(
    py: Python<'py>,
    signed_nonce: &str,
    data_b64: &[u8],
) -> PyResult<Bound<'py, PyBytes>> {
    let out = maybe_allow_threads!(py, data_b64.len(), cloud_rc4::decrypt_b64(signed_nonce, data_b64))
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn rc4_encrypt_params(
    py: Python<'_>,
    method: &str,
    path: &str,
    ssecurity: &str,
    nonce: &str,
    params: Vec<(String, String)>,
) -> PyResult<(Vec<(String, String)>, String)> {
    maybe_allow_threads!(
        py,
        if params.len() >= 64 { GIL_RELEASE_MIN_BYTES } else { 0 },
        cloud_rc4::encrypt_params(method, path, ssecurity, nonce, &params)
    )
        .map_err(|e| PyValueError::new_err(e.to_string()))
}

#[pyfunction]
#[pyo3(signature = (key, plain, pad = true))]
pub fn tuya_aes_ecb_encrypt<'py>(
    py: Python<'py>,
    key: &[u8],
    plain: &[u8],
    pad: bool,
) -> PyResult<Bound<'py, PyBytes>> {
    let out = maybe_allow_threads!(py, plain.len(), tuya::aes_ecb_encrypt(key, plain, pad))
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
#[pyo3(signature = (key, ciphertext, unpad = true))]
pub fn tuya_aes_ecb_decrypt<'py>(
    py: Python<'py>,
    key: &[u8],
    ciphertext: &[u8],
    unpad: bool,
) -> PyResult<Bound<'py, PyBytes>> {
    let out = maybe_allow_threads!(py, ciphertext.len(), tuya::aes_ecb_decrypt(key, ciphertext, unpad))
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
#[pyo3(signature = (key, plain, iv, aad = None))]
pub fn tuya_aes_gcm_encrypt<'py>(
    py: Python<'py>,
    key: &[u8],
    plain: &[u8],
    iv: &[u8],
    aad: Option<&[u8]>,
) -> PyResult<(Bound<'py, PyBytes>, Bound<'py, PyBytes>)> {
    let aad_bytes = aad.unwrap_or(b"");
    let (ct, tag) = maybe_allow_threads!(py, plain.len(), tuya::aes_gcm_encrypt(key, plain, iv, aad_bytes))
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok((PyBytes::new_bound(py, &ct), PyBytes::new_bound(py, &tag)))
}

#[pyfunction]
#[pyo3(signature = (key, ciphertext, iv, tag, aad = None))]
pub fn tuya_aes_gcm_decrypt<'py>(
    py: Python<'py>,
    key: &[u8],
    ciphertext: &[u8],
    iv: &[u8],
    tag: &[u8],
    aad: Option<&[u8]>,
) -> PyResult<Bound<'py, PyBytes>> {
    let aad_bytes = aad.unwrap_or(b"");
    let out = maybe_allow_threads!(
        py,
        ciphertext.len(),
        tuya::aes_gcm_decrypt(key, ciphertext, iv, tag, aad_bytes)
    )
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn tuya_hmac_sha256<'py>(py: Python<'py>, key: &[u8], data: &[u8]) -> Bound<'py, PyBytes> {
    let out = tuya::tuya_hmac_sha256(key, data);
    PyBytes::new_bound(py, &out)
}

#[pyfunction]
pub fn tuya_crc32(data: &[u8]) -> u32 {
    tuya::crc32_u32(data)
}

#[pyfunction]
pub fn tuya_derive_session_key<'py>(
    py: Python<'py>,
    local_key: &[u8],
    client_nonce: &[u8],
    device_nonce: &[u8],
    version: &str,
) -> PyResult<Bound<'py, PyBytes>> {
    let out = tuya::derive_session_key(local_key, client_nonce, device_nonce, version)
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn midea_sign_v2<'py>(py: Python<'py>, data: &[u8]) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &midea::sign_v2(data))
}

#[pyfunction]
pub fn midea_aes_ecb_encrypt<'py>(py: Python<'py>, data: &[u8], key: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
    let out = maybe_allow_threads!(py, data.len(), midea::encrypt_aes_ecb(data, key))
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn midea_aes_ecb_decrypt<'py>(py: Python<'py>, data: &[u8], key: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
    let out = maybe_allow_threads!(py, data.len(), midea::decrypt_aes_ecb(data, key))
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn midea_aes_cbc_encrypt<'py>(py: Python<'py>, key: &[u8], data: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
    let out = maybe_allow_threads!(py, data.len(), midea::encrypt_aes_cbc(key, data))
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn midea_aes_cbc_decrypt<'py>(py: Python<'py>, key: &[u8], data: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
    let out = maybe_allow_threads!(py, data.len(), midea::decrypt_aes_cbc(key, data))
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn midea_encode_v2_packet<'py>(
    py: Python<'py>,
    device_id: u64,
    command: &[u8],
    message_type: &[u8],
    magic: &[u8],
    message_id: &[u8],
    timestamp: &[u8],
) -> PyResult<Bound<'py, PyBytes>> {
    if message_type.len() != 2 || magic.len() != 2 || message_id.len() != 4 || timestamp.len() != 8 {
        return Err(PyValueError::new_err("invalid V2 header slice lengths"));
    }
    let out = midea::encode_v2_packet(
        device_id,
        command,
        message_type.try_into().unwrap(),
        magic.try_into().unwrap(),
        message_id.try_into().unwrap(),
        timestamp.try_into().unwrap(),
    )
    .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn midea_decode_v2_packet<'py>(py: Python<'py>, data: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
    let out = maybe_allow_threads!(py, data.len(), midea::decode_v2_packet(data))
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn midea_encode_v3_encrypted<'py>(
    py: Python<'py>,
    packet_id: u16,
    data: &[u8],
    local_key: &[u8],
    packet_type: u8,
    padding_bytes: &[u8],
) -> PyResult<Bound<'py, PyBytes>> {
    let out = maybe_allow_threads!(
        py,
        data.len(),
        midea::encode_v3_encrypted(packet_id, data, local_key, packet_type, padding_bytes)
    )
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
#[pyo3(signature = (packet, local_key = None))]
pub fn midea_decode_v3_packet<'py>(
    py: Python<'py>,
    packet: &[u8],
    local_key: Option<&[u8]>,
) -> PyResult<(u8, Bound<'py, PyBytes>)> {
    let (ptype, out) = maybe_allow_threads!(py, packet.len(), midea::decode_v3_packet(packet, local_key))
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok((ptype, PyBytes::new_bound(py, &out)))
}

#[pyfunction]
pub fn midea_derive_local_key<'py>(
    py: Python<'py>,
    key: &[u8],
    handshake_payload: &[u8],
) -> PyResult<Bound<'py, PyBytes>> {
    let out = midea::derive_local_key(key, handshake_payload)
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn midea_udpid_bytes<'py>(py: Python<'py>, device_id: &[u8]) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &midea::udpid_bytes(device_id))
}

#[pyfunction]
pub fn gree_v1_encrypt(py: Python<'_>, key: &[u8], payload: &[u8]) -> PyResult<String> {
    maybe_allow_threads!(py, payload.len(), gree::v1_encrypt(key, payload))
        .map_err(|e| PyValueError::new_err(e.to_string()))
}

#[pyfunction]
pub fn gree_v1_decrypt<'py>(py: Python<'py>, key: &[u8], pack_b64: &str) -> PyResult<Bound<'py, PyBytes>> {
    let out = maybe_allow_threads!(py, pack_b64.len(), gree::v1_decrypt(key, pack_b64))
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn gree_v2_encrypt(py: Python<'_>, key: &[u8], payload: &[u8]) -> PyResult<(String, String)> {
    maybe_allow_threads!(py, payload.len(), gree::v2_encrypt(key, payload))
        .map_err(|e| PyValueError::new_err(e.to_string()))
}

#[pyfunction]
pub fn gree_v2_decrypt<'py>(
    py: Python<'py>,
    key: &[u8],
    pack_b64: &str,
    tag_b64: &str,
) -> PyResult<Bound<'py, PyBytes>> {
    let out = maybe_allow_threads!(py, pack_b64.len(), gree::v2_decrypt(key, pack_b64, tag_b64))
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn broadlink_aes_encrypt<'py>(
    py: Python<'py>,
    payload: &[u8],
    key: &[u8],
    iv: &[u8],
) -> PyResult<Bound<'py, PyBytes>> {
    let out = maybe_allow_threads!(py, payload.len(), broadlink::aes_encrypt(payload, key, iv))
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn broadlink_aes_decrypt<'py>(
    py: Python<'py>,
    ciphertext: &[u8],
    key: &[u8],
    iv: &[u8],
) -> PyResult<Bound<'py, PyBytes>> {
    let out = maybe_allow_threads!(py, ciphertext.len(), broadlink::aes_decrypt(ciphertext, key, iv))
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
pub fn broadlink_pack_packet<'py>(
    py: Python<'py>,
    devtype: u16,
    packet_type: u16,
    count: u16,
    mac_be: &[u8],
    device_id: u32,
    payload: &[u8],
    key: &[u8],
    iv: &[u8],
) -> PyResult<Bound<'py, PyBytes>> {
    if mac_be.len() != 6 {
        return Err(PyValueError::new_err("mac must be 6 bytes"));
    }
    let out = maybe_allow_threads!(
        py,
        payload.len(),
        broadlink::pack_packet(
            devtype,
            packet_type,
            count,
            mac_be.try_into().unwrap(),
            device_id,
            payload,
            key,
            iv,
        )
    )
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
#[pyo3(signature = (resp, key = None, iv = None, check_error = true))]
pub fn broadlink_unpack_packet<'py>(
    py: Python<'py>,
    resp: &[u8],
    key: Option<&[u8]>,
    iv: Option<&[u8]>,
    check_error: bool,
) -> PyResult<(u16, u16, u16, Bound<'py, PyBytes>, u32, i16, Bound<'py, PyBytes>)> {
    let iv_bytes = iv.unwrap_or(&broadlink::INIT_IV);
    let (devtype, ptype, count, mac, did, err, payload) = maybe_allow_threads!(
        py,
        resp.len(),
        broadlink::unpack_packet(resp, key, iv_bytes, check_error)
    )
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok((
        devtype,
        ptype,
        count,
        PyBytes::new_bound(py, &mac),
        did,
        err,
        PyBytes::new_bound(py, &payload),
    ))
}

#[pyfunction]
pub fn zhonghong_checksum(data: &[u8]) -> u8 {
    zhonghong::checksum(data)
}

#[pyfunction]
pub fn zhonghong_build_frame<'py>(
    py: Python<'py>,
    gateway: u8,
    function: u8,
    control: u8,
    count: u8,
    payload: &[u8],
) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &zhonghong::build_frame(gateway, function, control, count, payload))
}

#[pyfunction]
pub fn haier_uss_aes_key<'py>(py: Python<'py>, local_key: &str) -> PyResult<Bound<'py, PyBytes>> {
    let out = haier::uss_aes_key(local_key).map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn haier_destuff_epp<'py>(py: Python<'py>, blob: &[u8]) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &haier::destuff_epp(blob))
}

#[pyfunction]
pub fn haier_stuff_epp<'py>(py: Python<'py>, frame: &[u8]) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &haier::stuff_epp(frame))
}

#[pyfunction]
pub fn haier_biz_encrypt<'py>(
    py: Python<'py>,
    sn: u32,
    data: &[u8],
    local_key: &str,
    nonce5: &[u8],
) -> PyResult<Bound<'py, PyBytes>> {
    if nonce5.len() < 5 {
        return Err(PyValueError::new_err("nonce5 must be at least 5 bytes"));
    }
    let n5: &[u8; 5] = nonce5[..5].try_into().unwrap();
    let out = maybe_allow_threads!(py, data.len(), haier::biz_encrypt(sn, data, local_key, n5))
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &out))
}

#[pyfunction]
pub fn haier_biz_decrypt<'py>(
    py: Python<'py>,
    ciphertext: &[u8],
    local_key: &str,
) -> PyResult<(u32, Bound<'py, PyBytes>)> {
    let (sn, body) = maybe_allow_threads!(py, ciphertext.len(), haier::biz_decrypt(ciphertext, local_key))
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok((sn, PyBytes::new_bound(py, &body)))
}

#[pyfunction]
pub fn aqara_lan_key(password: &[u8], token: &[u8]) -> PyResult<String> {
    aqara::lan_key(password, token).map_err(|e| PyValueError::new_err(e.to_string()))
}

#[pyfunction]
pub fn tplink_xor_encrypt<'py>(py: Python<'py>, plain: &[u8]) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &tplink::xor_encrypt(plain))
}

#[pyfunction]
pub fn tplink_xor_decrypt<'py>(py: Python<'py>, cipher: &[u8]) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &tplink::xor_decrypt(cipher))
}

#[pyfunction]
pub fn tplink_pack_tcp_frame<'py>(py: Python<'py>, plain: &[u8]) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &tplink::pack_tcp_frame(plain))
}

#[pyfunction]
pub fn tplink_klap_auth_hash<'py>(py: Python<'py>, username: &str, password: &str) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &tplink::klap_auth_hash(username, password))
}

#[pyfunction]
#[pyo3(signature = (timeout_ms = 1500, target_host = None))]
pub fn upnp_igd_discover(
    py: Python<'_>,
    timeout_ms: u64,
    target_host: Option<&str>,
) -> PyResult<Vec<String>> {
    py.allow_threads(|| rust_discover_igd_ssdp(timeout_ms, target_host))
        .map_err(|e| PyRuntimeError::new_err(e.to_string()))
}

#[pyfunction]
#[pyo3(signature = (location_url, timeout_ms = 3000))]
pub fn upnp_igd_fetch_description<'py>(
    py: Python<'py>,
    location_url: &str,
    timeout_ms: u64,
) -> PyResult<Bound<'py, PyDict>> {
    let desc = py
        .allow_threads(|| rust_fetch_igd_description(location_url, timeout_ms))
        .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
    let d = PyDict::new_bound(py);
    dict_set!(py, d, "friendly_name", desc.friendly_name);
    dict_set!(py, d, "manufacturer", desc.manufacturer);
    dict_set!(py, d, "model_name", desc.model_name);
    dict_set!(py, d, "udn", desc.udn);
    dict_set!(py, d, "wan_conn_service_type", desc.wan_conn_service_type);
    dict_set!(py, d, "wan_conn_control_url", desc.wan_conn_control_url);
    dict_set!(py, d, "wan_cfg_control_url", desc.wan_cfg_control_url);
    Ok(d)
}

#[pyfunction]
#[pyo3(signature = (wan_conn_control_url, wan_conn_service_type, wan_cfg_control_url = None, timeout_ms = 3000))]
pub fn upnp_igd_poll_status<'py>(
    py: Python<'py>,
    wan_conn_control_url: &str,
    wan_conn_service_type: &str,
    wan_cfg_control_url: Option<&str>,
    timeout_ms: u64,
) -> PyResult<Bound<'py, PyDict>> {
    let st = py
        .allow_threads(|| {
            rust_poll_igd_status(
                wan_conn_control_url,
                wan_conn_service_type,
                wan_cfg_control_url,
                timeout_ms,
            )
        })
        .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
    let d = PyDict::new_bound(py);
    dict_set!(py, d, "connected", st.connected);
    dict_set!(py, d, "connection_status", st.connection_status);
    dict_set!(py, d, "last_connection_error", st.last_connection_error);
    dict_set!(py, d, "uptime_s", st.uptime_s);
    dict_set!(py, d, "external_ip", st.external_ip);
    dict_set!(py, d, "physical_link_status", st.physical_link_status);
    dict_set!(py, d, "bytes_received", st.bytes_received);
    dict_set!(py, d, "bytes_sent", st.bytes_sent);
    Ok(d)
}

#[pyfunction]
#[pyo3(signature = (host, timeout_ms = 2000))]
pub fn miwifi_fetch_init_info(py: Python<'_>, host: &str, timeout_ms: u64) -> PyResult<String> {
    py.allow_threads(|| rust_fetch_miwifi_init_info(host, timeout_ms))
        .map_err(|e| PyRuntimeError::new_err(e.to_string()))
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<MiioCrypto>()?;
    m.add_class::<Rc4Cipher>()?;
    m.add_class::<PyTuyaStreamCodec>()?;
    m.add_function(wrap_pyfunction!(rc4_drop, m)?)?;
    m.add_function(wrap_pyfunction!(rc4_sign_nonce, m)?)?;
    m.add_function(wrap_pyfunction!(rc4_signature, m)?)?;
    m.add_function(wrap_pyfunction!(rc4_encrypt_b64, m)?)?;
    m.add_function(wrap_pyfunction!(rc4_decrypt_b64, m)?)?;
    m.add_function(wrap_pyfunction!(rc4_encrypt_params, m)?)?;
    m.add_function(wrap_pyfunction!(tuya_aes_ecb_encrypt, m)?)?;
    m.add_function(wrap_pyfunction!(tuya_aes_ecb_decrypt, m)?)?;
    m.add_function(wrap_pyfunction!(tuya_aes_gcm_encrypt, m)?)?;
    m.add_function(wrap_pyfunction!(tuya_aes_gcm_decrypt, m)?)?;
    m.add_function(wrap_pyfunction!(tuya_hmac_sha256, m)?)?;
    m.add_function(wrap_pyfunction!(tuya_crc32, m)?)?;
    m.add_function(wrap_pyfunction!(tuya_derive_session_key, m)?)?;
    m.add_function(wrap_pyfunction!(midea_sign_v2, m)?)?;
    m.add_function(wrap_pyfunction!(midea_aes_ecb_encrypt, m)?)?;
    m.add_function(wrap_pyfunction!(midea_aes_ecb_decrypt, m)?)?;
    m.add_function(wrap_pyfunction!(midea_aes_cbc_encrypt, m)?)?;
    m.add_function(wrap_pyfunction!(midea_aes_cbc_decrypt, m)?)?;
    m.add_function(wrap_pyfunction!(midea_encode_v2_packet, m)?)?;
    m.add_function(wrap_pyfunction!(midea_decode_v2_packet, m)?)?;
    m.add_function(wrap_pyfunction!(midea_encode_v3_encrypted, m)?)?;
    m.add_function(wrap_pyfunction!(midea_decode_v3_packet, m)?)?;
    m.add_function(wrap_pyfunction!(midea_derive_local_key, m)?)?;
    m.add_function(wrap_pyfunction!(midea_udpid_bytes, m)?)?;
    m.add_function(wrap_pyfunction!(gree_v1_encrypt, m)?)?;
    m.add_function(wrap_pyfunction!(gree_v1_decrypt, m)?)?;
    m.add_function(wrap_pyfunction!(gree_v2_encrypt, m)?)?;
    m.add_function(wrap_pyfunction!(gree_v2_decrypt, m)?)?;
    m.add_function(wrap_pyfunction!(broadlink_aes_encrypt, m)?)?;
    m.add_function(wrap_pyfunction!(broadlink_aes_decrypt, m)?)?;
    m.add_function(wrap_pyfunction!(broadlink_pack_packet, m)?)?;
    m.add_function(wrap_pyfunction!(broadlink_unpack_packet, m)?)?;
    m.add_function(wrap_pyfunction!(zhonghong_checksum, m)?)?;
    m.add_function(wrap_pyfunction!(zhonghong_build_frame, m)?)?;
    m.add_function(wrap_pyfunction!(haier_uss_aes_key, m)?)?;
    m.add_function(wrap_pyfunction!(haier_destuff_epp, m)?)?;
    m.add_function(wrap_pyfunction!(haier_stuff_epp, m)?)?;
    m.add_function(wrap_pyfunction!(haier_biz_encrypt, m)?)?;
    m.add_function(wrap_pyfunction!(haier_biz_decrypt, m)?)?;
    m.add_function(wrap_pyfunction!(aqara_lan_key, m)?)?;
    m.add_function(wrap_pyfunction!(tplink_xor_encrypt, m)?)?;
    m.add_function(wrap_pyfunction!(tplink_xor_decrypt, m)?)?;
    m.add_function(wrap_pyfunction!(tplink_pack_tcp_frame, m)?)?;
    m.add_function(wrap_pyfunction!(tplink_klap_auth_hash, m)?)?;
    m.add_function(wrap_pyfunction!(upnp_igd_discover, m)?)?;
    m.add_function(wrap_pyfunction!(upnp_igd_fetch_description, m)?)?;
    m.add_function(wrap_pyfunction!(upnp_igd_poll_status, m)?)?;
    m.add_function(wrap_pyfunction!(miwifi_fetch_init_info, m)?)?;
    Ok(())
}
