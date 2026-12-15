use protocols_core::esphome_frame::EsphomeStreamCodec;
use protocols_core::mips_wire::{pack_mips_message, unpack_mips_message};
use protocols_core::mqtt_wire::MqttStreamDecoder;
use protocols_core::prop_diff::PropDiffCache;
use protocols_core::route_stats::RouteLatencyTable;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyList};

const GIL_RELEASE_MIN_BYTES: usize = 4096;

macro_rules! maybe_allow_threads {
    ($py:expr, $len:expr, $body:expr) => {
        if $len >= GIL_RELEASE_MIN_BYTES {
            $py.allow_threads(|| $body)
        } else {
            $body
        }
    };
}

#[pyclass(name = "EsphomeStreamCodec")]
pub struct PyEsphomeStreamCodec {
    inner: EsphomeStreamCodec,
}

#[pymethods]
impl PyEsphomeStreamCodec {
    #[new]
    #[pyo3(signature = (use_noise = false))]
    pub fn new(use_noise: bool) -> Self {
        Self {
            inner: EsphomeStreamCodec::new(use_noise),
        }
    }

    pub fn is_noise(&self) -> bool {
        self.inner.is_noise()
    }

    pub fn is_ready(&self) -> bool {
        self.inner.is_ready()
    }

    pub fn start_handshake<'py>(
        &mut self,
        py: Python<'py>,
        psk_b64_or_raw: &str,
    ) -> PyResult<Bound<'py, PyBytes>> {
        let out = self
            .inner
            .start_handshake(psk_b64_or_raw)
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok(PyBytes::new_bound(py, &out))
    }

    pub fn complete_handshake(&mut self, py: Python<'_>, chunk: &[u8]) -> PyResult<bool> {
        maybe_allow_threads!(py, chunk.len(), self.inner.complete_handshake(chunk))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    pub fn feed_bytes<'py>(
        &mut self,
        py: Python<'py>,
        chunk: &[u8],
    ) -> PyResult<Bound<'py, PyList>> {
        let frames = maybe_allow_threads!(py, chunk.len(), self.inner.feed_bytes(chunk))
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        let out = PyList::empty_bound(py);
        for (msg_type, payload) in frames {
            out.append((msg_type, PyBytes::new_bound(py, &payload)))?;
        }
        Ok(out)
    }

    pub fn encode_frame<'py>(
        &mut self,
        py: Python<'py>,
        msg_type: u32,
        payload: &[u8],
    ) -> PyResult<Bound<'py, PyBytes>> {
        let wire = maybe_allow_threads!(py, payload.len(), self.inner.encode_frame(msg_type, payload))
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok(PyBytes::new_bound(py, &wire))
    }
}

fn scan_mqtt_packet_len(buf: &[u8], max_packet: usize) -> Result<Option<usize>, String> {
    if buf.len() < 2 {
        return Ok(None);
    }
    let mut mult = 1usize;
    let mut rem_len = 0usize;
    let mut hdr_bytes = 0usize;
    for i in 0..4 {
        let idx = 1 + i;
        if idx >= buf.len() {
            return Ok(None);
        }
        let b = buf[idx];
        rem_len = rem_len
            .checked_add(((b & 0x7F) as usize).saturating_mul(mult))
            .ok_or_else(|| "MQTT remaining length overflow".to_string())?;
        if (b & 0x80) == 0 {
            hdr_bytes = i + 1;
            break;
        }
        mult *= 128;
    }
    if hdr_bytes == 0 {
        return Err("malformed MQTT remaining length".to_string());
    }
    if rem_len > max_packet {
        return Err(format!(
            "MQTT packet remaining length {rem_len} exceeds max_packet limit {max_packet}"
        ));
    }
    let total = 1usize
        .checked_add(hdr_bytes)
        .and_then(|n| n.checked_add(rem_len))
        .ok_or_else(|| "MQTT packet total length overflow".to_string())?;
    if buf.len() < total {
        return Ok(None);
    }
    Ok(Some(total))
}

#[pyclass(name = "MqttStreamDecoder")]
pub struct PyMqttStreamDecoder {
    inner: MqttStreamDecoder,
    max_packet: usize,
    rx_buf: Vec<u8>,
    rx_off: usize,
}

#[pymethods]
impl PyMqttStreamDecoder {
    #[new]
    #[pyo3(signature = (max_packet = 1048576))]
    pub fn new(max_packet: usize) -> Self {
        Self {
            inner: MqttStreamDecoder::new(max_packet),
            max_packet,
            rx_buf: Vec::new(),
            rx_off: 0,
        }
    }

    #[pyo3(signature = (chunk, protocol_version, drop_malformed_publish = false))]
    pub fn feed_bytes<'py>(
        &mut self,
        py: Python<'py>,
        chunk: &[u8],
        protocol_version: u8,
        drop_malformed_publish: bool,
    ) -> PyResult<Bound<'py, PyList>> {
        let frames = if !drop_malformed_publish {
            maybe_allow_threads!(
                py,
                chunk.len(),
                self.inner.feed_bytes(chunk, protocol_version)
            )
            .map_err(|e| PyValueError::new_err(e.to_string()))?
        } else {
            let work_len = chunk.len().saturating_add(self.rx_buf.len() - self.rx_off);
            let run = |this: &mut Self, data: &[u8]| -> Result<Vec<protocols_core::mqtt_wire::RawMqttFrame>, String> {
                if !data.is_empty() {
                    this.rx_buf.extend_from_slice(data);
                }
                let mut collected = Vec::new();
                while let Some(total) = scan_mqtt_packet_len(&this.rx_buf[this.rx_off..], this.max_packet)? {
                    let pkt = &this.rx_buf[this.rx_off..this.rx_off + total];
                    let pkt_type = pkt[0] >> 4;
                    this.rx_off += total;
                    match this.inner.feed_bytes(pkt, protocol_version) {
                        Ok(mut parsed) => collected.append(&mut parsed),
                        Err(err) => {
                            if pkt_type == 3 {
                                this.inner = MqttStreamDecoder::new(this.max_packet);
                                continue;
                            }
                            return Err(err.to_string());
                        }
                    }
                }
                if this.rx_off >= this.rx_buf.len() {
                    this.rx_buf.clear();
                    this.rx_off = 0;
                } else if this.rx_off > GIL_RELEASE_MIN_BYTES || this.rx_off * 2 >= this.rx_buf.len() {
                    let rem = this.rx_buf.len() - this.rx_off;
                    this.rx_buf.copy_within(this.rx_off.., 0);
                    this.rx_buf.truncate(rem);
                    this.rx_off = 0;
                }
                Ok(collected)
            };
            if work_len >= GIL_RELEASE_MIN_BYTES {
                py.allow_threads(|| run(self, chunk))
            } else {
                run(self, chunk)
            }
            .map_err(PyValueError::new_err)?
        };
        let out = PyList::empty_bound(py);
        for frame in frames {
            out.append((
                frame.packet_type,
                frame.flags,
                frame.topic,
                frame.packet_id,
                PyBytes::new_bound(py, &frame.payload),
                PyBytes::new_bound(py, &frame.raw_remaining),
            ))?;
        }
        Ok(out)
    }
}

#[pyfunction]
#[pyo3(signature = (msg_id, payload, reply_topic = None, version = "local"))]
pub fn mips_pack<'py>(
    py: Python<'py>,
    msg_id: u32,
    payload: &[u8],
    reply_topic: Option<&str>,
    version: &str,
) -> Bound<'py, PyBytes> {
    let out = maybe_allow_threads!(
        py,
        payload.len(),
        pack_mips_message(msg_id, payload, reply_topic, version)
    );
    PyBytes::new_bound(py, &out)
}

#[pyfunction]
#[allow(clippy::type_complexity)]
pub fn mips_unpack<'py>(
    py: Python<'py>,
    data: &[u8],
) -> PyResult<Option<(u32, String, Option<String>, Bound<'py, PyBytes>)>> {
    let parsed = maybe_allow_threads!(py, data.len(), unpack_mips_message(data));
    Ok(parsed.map(|m| {
        (
            m.msg_id,
            m.version,
            m.reply_topic,
            PyBytes::new_bound(py, &m.payload),
        )
    }))
}

#[pyclass(name = "PropDiffCache")]
pub struct PyPropDiffCache {
    inner: PropDiffCache,
}

#[pymethods]
impl PyPropDiffCache {
    #[new]
    #[pyo3(signature = (max_entries = 32768))]
    pub fn new(max_entries: usize) -> Self {
        Self {
            inner: PropDiffCache::new(max_entries),
        }
    }

    #[allow(clippy::type_complexity)]
    pub fn filter_properties_changed_json(
        &mut self,
        py: Python<'_>,
        json_bytes: &[u8],
    ) -> PyResult<(Vec<(String, i32, i32, String, i32)>, usize)> {
        let (items, total_seen) = maybe_allow_threads!(
            py,
            json_bytes.len(),
            self.inner.filter_properties_changed_json(json_bytes)
        )
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
        let out = items
            .into_iter()
            .map(|p| (p.did, p.siid, p.piid, p.value_json, p.code))
            .collect();
        Ok((out, total_seen))
    }

    pub fn check_and_update(&mut self, did: &str, siid: i32, piid: i32, val_repr: &str) -> bool {
        self.inner.check_and_update(did, siid, piid, val_repr)
    }

    pub fn invalidate_device(&mut self, did: &str) {
        self.inner.invalidate_device(did);
    }

    pub fn invalidate_key(&mut self, did: &str, siid: i32, piid: i32) {
        self.inner.invalidate_key(did, siid, piid);
    }

    pub fn clear(&mut self) {
        self.inner.clear();
    }

    pub fn stats(&self) -> (u64, u64, usize) {
        self.inner.stats()
    }
}

#[pyclass(name = "RouteLatencyTable")]
pub struct PyRouteLatencyTable {
    inner: RouteLatencyTable,
}

#[pymethods]
impl PyRouteLatencyTable {
    #[new]
    #[pyo3(signature = (max_series = 4096))]
    pub fn new(max_series: usize) -> Self {
        Self {
            inner: RouteLatencyTable::new(max_series),
        }
    }

    pub fn record(&mut self, path: &str, scope: &str, op: u8, rtt_us: u32, ok: bool) {
        self.inner.record(path, scope, op, rtt_us, ok);
    }

    pub fn quantiles(&self, path: &str, scope: &str, op: u8) -> Option<(u32, u32, u32, usize, f64)> {
        self.inner.quantiles(path, scope, op)
    }

    pub fn clear(&mut self) {
        self.inner.clear();
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<PyEsphomeStreamCodec>()?;
    m.add_class::<PyMqttStreamDecoder>()?;
    m.add_class::<PyPropDiffCache>()?;
    m.add_class::<PyRouteLatencyTable>()?;
    m.add_function(wrap_pyfunction!(mips_pack, m)?)?;
    m.add_function(wrap_pyfunction!(mips_unpack, m)?)?;
    Ok(())
}
