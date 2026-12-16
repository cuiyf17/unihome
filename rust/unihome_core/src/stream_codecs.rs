use crate::py_util::{maybe_allow_threads, serde_val_to_py, GIL_RELEASE_MIN_BYTES};
use protocols_core::esphome_frame::EsphomeStreamCodec;
use protocols_core::mips_wire::{pack_mips_message, unpack_mips_message};
use protocols_core::mqtt_wire::MqttStreamDecoder;
use protocols_core::prop_diff::PropDiffCache;
use protocols_core::route_stats::RouteLatencyTable;
use protocols_core::unihome_link::{
    encode_frame as rust_link_encode_frame, try_decode_frame as rust_link_try_decode_frame,
    LinkVal, MAX_DEPTH as LINK_MAX_DEPTH, MAX_FRAME as LINK_MAX_FRAME, MAX_ITEMS as LINK_MAX_ITEMS,
};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{
    PyBool, PyByteArray, PyBytes, PyDict, PyFloat, PyInt, PyList, PyMemoryView, PyString, PyTuple,
};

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

#[pyclass(name = "MqttStreamDecoder")]
pub struct PyMqttStreamDecoder {
    inner: MqttStreamDecoder,
}

#[pymethods]
impl PyMqttStreamDecoder {
    #[new]
    #[pyo3(signature = (max_packet = 1048576))]
    pub fn new(max_packet: usize) -> Self {
        Self {
            inner: MqttStreamDecoder::new(max_packet),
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
        let frames = maybe_allow_threads!(
            py,
            chunk.len(),
            self.inner
                .feed_bytes_with_opts(chunk, protocol_version, drop_malformed_publish)
        )
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
        let out = PyList::empty_bound(py);
        let empty_raw = PyBytes::new_bound(py, b"");
        for frame in frames {
            let raw_rem = if frame.packet_type == 3 {
                empty_raw.clone()
            } else {
                PyBytes::new_bound(py, &frame.raw_remaining)
            };
            out.append((
                frame.packet_type,
                frame.flags,
                frame.topic,
                frame.packet_id,
                PyBytes::new_bound(py, &frame.payload),
                raw_rem,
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

    pub fn filter_mqtt_props_bytes<'py>(
        &mut self,
        py: Python<'py>,
        raw: &[u8],
    ) -> PyResult<Bound<'py, PyList>> {
        let items = maybe_allow_threads!(py, raw.len(), self.inner.filter_mqtt_props_bytes(raw))
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        let out = PyList::empty_bound(py);
        for (did, siid, piid, val) in items {
            let py_val = serde_val_to_py(py, &val)?;
            out.append((did, siid, piid, py_val))?;
        }
        Ok(out)
    }

    pub fn filter_mips_props_bytes<'py>(
        &mut self,
        py: Python<'py>,
        raw: &[u8],
    ) -> PyResult<Bound<'py, PyList>> {
        let items = maybe_allow_threads!(py, raw.len(), self.inner.filter_mips_props_bytes(raw))
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        let out = PyList::empty_bound(py);
        for (did, siid, piid, val) in items {
            let py_val = serde_val_to_py(py, &val)?;
            out.append((did, siid, piid, py_val))?;
        }
        Ok(out)
    }

    pub fn check_and_update(&mut self, did: &str, siid: i32, piid: i32, val_repr: &str) -> bool {
        self.inner.check_and_update(did, siid, piid, val_repr)
    }

    pub fn check_and_update_py(
        &mut self,
        did: &str,
        siid: i32,
        piid: i32,
        val: &Bound<'_, PyAny>,
    ) -> PyResult<bool> {
        let Some(h) = py_scalar_fnv1a64(val)? else {
            self.inner.invalidate_key(did, siid, piid);
            return Ok(true);
        };
        Ok(self.inner.check_and_update_hash(did, siid, piid, h))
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

    pub fn record_4level(
        &mut self,
        path: &str,
        did: &str,
        model: &str,
        op: u8,
        rtt_us: u32,
        ok: bool,
    ) {
        self.inner.record_4level(path, did, model, op, rtt_us, ok);
    }

    pub fn score_4level(
        &self,
        path: &str,
        did: &str,
        model: &str,
        op: u8,
    ) -> Option<(u32, u32, u32, usize, f64)> {
        self.inner.score_4level(path, did, model, op)
    }

    pub fn reset_path(&mut self, path: &str) {
        self.inner.reset_path(path);
    }

    pub fn series_count(&self) -> usize {
        self.inner.series_count()
    }

    pub fn clear(&mut self) {
        self.inner.clear();
    }
}

#[inline]
fn fnv1a_update(mut h: u64, bytes: &[u8]) -> u64 {
    for &b in bytes {
        h ^= b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    h
}

fn py_scalar_fnv1a64(val: &Bound<'_, PyAny>) -> PyResult<Option<u64>> {
    const INIT: u64 = 0xcbf29ce484222325;
    if val.is_none() {
        return Ok(Some(fnv1a_update(INIT, &[0x00])));
    }
    if val.is_instance_of::<PyBool>() {
        let b = val.extract::<bool>()?;
        return Ok(Some(fnv1a_update(INIT, &[0x01, u8::from(b)])));
    }
    if val.is_instance_of::<PyInt>() {
        if let Ok(iv) = val.extract::<i64>() {
            let mut h = fnv1a_update(INIT, &[0x02]);
            h = fnv1a_update(h, &iv.to_le_bytes());
            return Ok(Some(h));
        }
        if let Ok(iv128) = val.extract::<i128>() {
            let mut h = fnv1a_update(INIT, &[0x03]);
            h = fnv1a_update(h, &iv128.to_le_bytes());
            return Ok(Some(h));
        }
        let s = val.str()?;
        let mut h = fnv1a_update(INIT, &[0x04]);
        h = fnv1a_update(h, s.to_str()?.as_bytes());
        return Ok(Some(h));
    }
    if val.is_instance_of::<PyFloat>() {
        let fv = val.extract::<f64>()?;
        let mut h = fnv1a_update(INIT, &[0x05]);
        h = fnv1a_update(h, &fv.to_bits().to_le_bytes());
        return Ok(Some(h));
    }
    if val.is_instance_of::<PyString>() {
        let s = val.downcast::<PyString>()?.to_str()?;
        let mut h = fnv1a_update(INIT, &[0x06]);
        h = fnv1a_update(h, &s.len().to_le_bytes());
        h = fnv1a_update(h, s.as_bytes());
        return Ok(Some(h));
    }
    Ok(None)
}

fn py_to_link_val(obj: &Bound<'_, PyAny>, depth: usize) -> PyResult<LinkVal> {
    if depth > LINK_MAX_DEPTH {
        return Err(PyValueError::new_err("value nested too deep"));
    }
    if obj.is_none() {
        return Ok(LinkVal::Null);
    }
    if obj.is_instance_of::<PyBool>() {
        return Ok(LinkVal::Bool(obj.extract::<bool>()?));
    }
    if obj.is_instance_of::<PyInt>() {
        let iv = obj
            .extract::<i64>()
            .map_err(|_| PyValueError::new_err("int out of 64-bit range"))?;
        return Ok(LinkVal::Int(iv));
    }
    if obj.is_instance_of::<PyFloat>() {
        return Ok(LinkVal::Float(obj.extract::<f64>()?));
    }
    if obj.is_instance_of::<PyString>() {
        let s = obj.downcast::<PyString>()?.to_str()?;
        return Ok(LinkVal::Str(s.to_owned()));
    }
    if obj.is_instance_of::<PyBytes>() {
        return Ok(LinkVal::Bytes(obj.downcast::<PyBytes>()?.as_bytes().to_vec()));
    }
    if obj.is_instance_of::<PyByteArray>() {
        let ba = obj.downcast::<PyByteArray>()?;
        return Ok(LinkVal::Bytes(ba.to_vec()));
    }
    if obj.is_instance_of::<PyMemoryView>() {
        return Ok(LinkVal::Bytes(obj.extract::<Vec<u8>>()?));
    }
    if obj.is_instance_of::<PyList>() {
        let lst = obj.downcast::<PyList>()?;
        if lst.len() > LINK_MAX_ITEMS {
            return Err(PyValueError::new_err("list too long"));
        }
        let mut items = Vec::with_capacity(lst.len());
        for item in lst.iter() {
            items.push(py_to_link_val(&item, depth + 1)?);
        }
        return Ok(LinkVal::List(items));
    }
    if obj.is_instance_of::<PyTuple>() {
        let tup = obj.downcast::<PyTuple>()?;
        if tup.len() > LINK_MAX_ITEMS {
            return Err(PyValueError::new_err("list too long"));
        }
        let mut items = Vec::with_capacity(tup.len());
        for item in tup.iter() {
            items.push(py_to_link_val(&item, depth + 1)?);
        }
        return Ok(LinkVal::List(items));
    }
    if obj.is_instance_of::<PyDict>() {
        let dct = obj.downcast::<PyDict>()?;
        if dct.len() > LINK_MAX_ITEMS {
            return Err(PyValueError::new_err("map too long"));
        }
        let mut entries = Vec::with_capacity(dct.len());
        for (k, v) in dct.iter() {
            if !k.is_instance_of::<PyString>() {
                return Err(PyValueError::new_err("map keys must be str"));
            }
            let ks = k.downcast::<PyString>()?.to_str()?.to_owned();
            entries.push((ks, py_to_link_val(&v, depth + 1)?));
        }
        return Ok(LinkVal::Map(entries));
    }
    Err(PyValueError::new_err(format!(
        "cannot encode {}",
        obj.get_type().name()?
    )))
}

fn link_val_to_py(py: Python<'_>, val: &LinkVal) -> PyResult<PyObject> {
    Ok(match val {
        LinkVal::Null => py.None(),
        LinkVal::Bool(b) => b.into_py(py),
        LinkVal::Int(i) => i.into_py(py),
        LinkVal::Float(f) => f.into_py(py),
        LinkVal::Str(s) => s.into_py(py),
        LinkVal::Bytes(b) => PyBytes::new_bound(py, b).into_py(py),
        LinkVal::List(items) => {
            let out = PyList::empty_bound(py);
            for item in items {
                out.append(link_val_to_py(py, item)?)?;
            }
            out.into_py(py)
        }
        LinkVal::Map(entries) => {
            let d = PyDict::new_bound(py);
            for (k, v) in entries {
                d.set_item(k, link_val_to_py(py, v)?)?;
            }
            d.into_py(py)
        }
    })
}

#[pyfunction]
#[pyo3(signature = (ftype, seq = 0, body = None, has_body = false))]
pub fn link_encode_frame<'py>(
    py: Python<'py>,
    ftype: u8,
    seq: u64,
    body: Option<&Bound<'py, PyAny>>,
    has_body: bool,
) -> PyResult<Bound<'py, PyBytes>> {
    let val = if has_body {
        match body {
            Some(b) => Some(py_to_link_val(b, 0)?),
            None => Some(LinkVal::Null),
        }
    } else {
        body.map(|b| py_to_link_val(b, 0)).transpose()?
    };
    let wire = rust_link_encode_frame(ftype, seq, val.as_ref())
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
    Ok(PyBytes::new_bound(py, &wire))
}

#[pyclass(name = "LinkFrameDecoder")]
pub struct PyLinkFrameDecoder {
    buf: Vec<u8>,
    pos: usize,
    max_frame: usize,
}

#[pymethods]
impl PyLinkFrameDecoder {
    #[new]
    #[pyo3(signature = (max_frame = LINK_MAX_FRAME))]
    pub fn new(max_frame: usize) -> Self {
        Self {
            buf: Vec::new(),
            pos: 0,
            max_frame,
        }
    }

    pub fn pending_bytes<'py>(&self, py: Python<'py>) -> Bound<'py, PyBytes> {
        PyBytes::new_bound(py, &self.buf[self.pos..])
    }

    pub fn feed<'py>(&mut self, py: Python<'py>, chunk: &[u8]) -> PyResult<Bound<'py, PyList>> {
        let decoded = py
            .allow_threads(|| -> Result<Vec<(u8, u64, Option<LinkVal>)>, String> {
                let max_buf = self.max_rx_cap();
                if !chunk.is_empty() {
                    let unread = self.buf.len().saturating_sub(self.pos);
                    if unread.checked_add(chunk.len()).is_none_or(|t| t > max_buf) {
                        self.reset();
                        return Err(format!("link RX buffer exceeds {max_buf} byte limit"));
                    }
                    if self.pos > 0 && self.buf.len().saturating_add(chunk.len()) > max_buf {
                        self.compact_force();
                    }
                    self.buf.extend_from_slice(chunk);
                }
                let mut frames = Vec::new();
                while self.pos < self.buf.len() {
                    match rust_link_try_decode_frame(&self.buf[self.pos..], self.max_frame) {
                        Ok(Some((ftype, seq, body_opt, consumed))) => {
                            self.pos += consumed;
                            frames.push((ftype, seq, body_opt));
                        }
                        Ok(None) => break,
                        Err(e) => {
                            self.reset();
                            return Err(e.to_string());
                        }
                    }
                }
                self.compact();
                Ok(frames)
            })
            .map_err(PyValueError::new_err)?;
        let out = PyList::empty_bound(py);
        for (ftype, seq, body_opt) in decoded {
            let py_body = match body_opt {
                Some(ref v) => link_val_to_py(py, v)?,
                None => py.None(),
            };
            out.append((ftype, seq, py_body))?;
        }
        Ok(out)
    }
}

impl PyLinkFrameDecoder {
    #[inline]
    fn max_rx_cap(&self) -> usize {
        self.max_frame.saturating_mul(2).saturating_add(64).max(4096)
    }

    #[inline]
    fn reset(&mut self) {
        self.buf.clear();
        self.pos = 0;
        if self.buf.capacity() > 65_536 {
            self.buf.shrink_to(16_384);
        }
    }

    fn compact_force(&mut self) {
        if self.pos >= self.buf.len() {
            self.buf.clear();
            self.pos = 0;
        } else if self.pos > 0 {
            let rem = self.buf.len() - self.pos;
            self.buf.copy_within(self.pos.., 0);
            self.buf.truncate(rem);
            self.pos = 0;
        }
    }

    fn compact(&mut self) {
        if self.pos >= self.buf.len() {
            self.buf.clear();
            self.pos = 0;
            if self.buf.capacity() > 65_536 {
                self.buf.shrink_to(16_384);
            }
        } else if self.pos > GIL_RELEASE_MIN_BYTES || self.pos * 2 >= self.buf.len() {
            let rem = self.buf.len() - self.pos;
            self.buf.copy_within(self.pos.., 0);
            self.buf.truncate(rem);
            self.pos = 0;
        }
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<PyEsphomeStreamCodec>()?;
    m.add_class::<PyMqttStreamDecoder>()?;
    m.add_class::<PyLinkFrameDecoder>()?;
    m.add_class::<PyPropDiffCache>()?;
    m.add_class::<PyRouteLatencyTable>()?;
    m.add_function(wrap_pyfunction!(mips_pack, m)?)?;
    m.add_function(wrap_pyfunction!(mips_unpack, m)?)?;
    m.add_function(wrap_pyfunction!(link_encode_frame, m)?)?;
    Ok(())
}
