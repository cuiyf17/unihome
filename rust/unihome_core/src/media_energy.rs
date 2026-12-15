use energy_core::{
    compute_month_bill_json as rust_bill_json, sm3_digest as rust_sm3_digest,
    sm3_hex as rust_sm3_hex, sm4_decrypt_b64 as rust_sm4_decrypt_b64,
    sm4_encrypt_b64 as rust_sm4_encrypt_b64, TariffConfig,
};
use media_core::annexb::scan_annexb_ranges;
use media_core::{
    decrypt_smartcamera_image as rust_decrypt_img, packetize_h264_rtp as rust_packetize_rtp,
    AnnexBFramer as InnerAnnexBFramer,
};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyList};

const GIL_RELEASE_MIN_BYTES: usize = 4096;

#[pyclass]
pub struct AnnexBFramer {
    inner: InnerAnnexBFramer,
}

#[pymethods]
impl AnnexBFramer {
    #[new]
    #[pyo3(signature = (capacity = 65536))]
    pub fn new(capacity: usize) -> Self {
        Self {
            inner: InnerAnnexBFramer::new(capacity),
        }
    }

    pub fn push<'py>(&mut self, py: Python<'py>, chunk: &[u8]) -> PyResult<Bound<'py, PyList>> {
        let items = if chunk.len() >= GIL_RELEASE_MIN_BYTES {
            py.allow_threads(|| self.inner.push(chunk))
        } else {
            self.inner.push(chunk)
        };
        let out = PyList::empty_bound(py);
        for n in items {
            out.append(PyBytes::new_bound(py, &n))?;
        }
        Ok(out)
    }

    pub fn flush<'py>(&mut self, py: Python<'py>) -> PyResult<Bound<'py, PyList>> {
        let items = self.inner.flush();
        let out = PyList::empty_bound(py);
        for n in items {
            out.append(PyBytes::new_bound(py, &n))?;
        }
        Ok(out)
    }

    pub fn clear(&mut self) {
        self.inner.clear();
    }
}

#[pyfunction]
pub fn split_annexb_nalus<'py>(py: Python<'py>, stream: &[u8]) -> PyResult<Bound<'py, PyList>> {
    let ranges = if stream.len() >= GIL_RELEASE_MIN_BYTES {
        py.allow_threads(|| scan_annexb_ranges(stream))
    } else {
        scan_annexb_ranges(stream)
    };
    let out = PyList::empty_bound(py);
    for (s, e) in ranges {
        out.append(PyBytes::new_bound(py, &stream[s..e]))?;
    }
    Ok(out)
}

#[pyfunction]
#[pyo3(signature = (nalu, mtu = 1200, payload_type = 96, seq_start = 1, timestamp = 0, ssrc = 1, marker_end = true))]
pub fn packetize_h264_rtp<'py>(
    py: Python<'py>,
    nalu: &[u8],
    mtu: usize,
    payload_type: u8,
    seq_start: u16,
    timestamp: u32,
    ssrc: u32,
    marker_end: bool,
) -> PyResult<(Bound<'py, PyList>, u16)> {
    let (pkts, next_seq) = if nalu.len() >= GIL_RELEASE_MIN_BYTES {
        py.allow_threads(|| rust_packetize_rtp(nalu, mtu, payload_type, seq_start, timestamp, ssrc, marker_end))
    } else {
        rust_packetize_rtp(nalu, mtu, payload_type, seq_start, timestamp, ssrc, marker_end)
    };
    let out = PyList::empty_bound(py);
    for p in pkts {
        out.append(PyBytes::new_bound(py, &p))?;
    }
    Ok((out, next_seq))
}

#[pyfunction]
pub fn decrypt_smartcamera_image<'py>(
    py: Python<'py>,
    enc_bytes: &[u8],
    ssecurity_b64: &str,
    iv: &[u8],
) -> Option<Bound<'py, PyBytes>> {
    let res = if enc_bytes.len() >= GIL_RELEASE_MIN_BYTES {
        py.allow_threads(|| rust_decrypt_img(enc_bytes, ssecurity_b64, iv))
    } else {
        rust_decrypt_img(enc_bytes, ssecurity_b64, iv)
    };
    res.map(|b| PyBytes::new_bound(py, &b))
}

#[pyfunction]
pub fn sm3_digest<'py>(py: Python<'py>, data: &[u8]) -> Bound<'py, PyBytes> {
    PyBytes::new_bound(py, &rust_sm3_digest(data))
}

#[pyfunction]
pub fn sm3_hex(data: &[u8]) -> String {
    rust_sm3_hex(data)
}

#[pyfunction]
pub fn sm4_encrypt_b64(py: Python<'_>, plain: &str, key: &str) -> PyResult<String> {
    if plain.len() >= GIL_RELEASE_MIN_BYTES {
        py.allow_threads(|| rust_sm4_encrypt_b64(plain, key))
    } else {
        rust_sm4_encrypt_b64(plain, key)
    }
    .map_err(|e| PyValueError::new_err(e.to_string()))
}

#[pyfunction]
pub fn sm4_decrypt_b64(py: Python<'_>, blob: &str, key: &str) -> PyResult<String> {
    if blob.len() >= GIL_RELEASE_MIN_BYTES {
        py.allow_threads(|| rust_sm4_decrypt_b64(blob, key))
    } else {
        rust_sm4_decrypt_b64(blob, key)
    }
    .map_err(|e| PyValueError::new_err(e.to_string()))
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
pub fn compute_month_bill_json<'py>(
    py: Python<'py>,
    tier_limits: Vec<f64>,
    tier_prices: Vec<f64>,
    valley_adj: f64,
    flat_adj: f64,
    peak_adj: f64,
    tip_adj: f64,
    prev_kwh: f64,
    valley_kwh: f64,
    flat_kwh: f64,
    peak_kwh: f64,
    tip_kwh: f64,
) -> Bound<'py, PyBytes> {
    let _ = py;
    let cfg = TariffConfig {
        tier_limits,
        tier_prices,
        valley_adj,
        flat_adj,
        peak_adj,
        tip_adj,
    };
    let raw = rust_bill_json(&cfg, prev_kwh, valley_kwh, flat_kwh, peak_kwh, tip_kwh);
    PyBytes::new_bound(py, &raw)
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<AnnexBFramer>()?;
    m.add_function(wrap_pyfunction!(split_annexb_nalus, m)?)?;
    m.add_function(wrap_pyfunction!(packetize_h264_rtp, m)?)?;
    m.add_function(wrap_pyfunction!(decrypt_smartcamera_image, m)?)?;
    m.add_function(wrap_pyfunction!(sm3_digest, m)?)?;
    m.add_function(wrap_pyfunction!(sm3_hex, m)?)?;
    m.add_function(wrap_pyfunction!(sm4_encrypt_b64, m)?)?;
    m.add_function(wrap_pyfunction!(sm4_decrypt_b64, m)?)?;
    m.add_function(wrap_pyfunction!(compute_month_bill_json, m)?)?;
    Ok(())
}
