use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict, PyList, PyTuple};
use smartcore_omni::{IoEvent, SmartCoreIoHub as InnerIoHub, SmartCoreRuntime};

use crate::ble::{adv_is_empty, parsed_hci_adv_to_py};
use crate::omni::OmniSwitchboard;
use crate::py_util::{dict_set, BytesLike};

#[pyclass(name = "SmartCoreIoHub")]
#[derive(Clone)]
pub struct PySmartCoreIoHub {
    inner: InnerIoHub,
    owns_runtime: Option<SmartCoreRuntime>,
}

#[pymethods]
impl PySmartCoreIoHub {
    #[new]
    #[pyo3(signature = (switchboard = None, dedup_ttl_ms = 1500, coalesce_ms = 15))]
    pub fn new(
        switchboard: Option<&OmniSwitchboard>,
        dedup_ttl_ms: u64,
        coalesce_ms: u64,
    ) -> Self {
        let (runtime, owns_runtime) = match switchboard {
            Some(sb) => (sb.runtime.clone(), None),
            None => {
                let rt = SmartCoreRuntime::new();
                (rt.clone(), Some(rt))
            }
        };
        Self {
            inner: InnerIoHub::new(runtime, dedup_ttl_ms, coalesce_ms),
            owns_runtime,
        }
    }

    pub fn wakeup_fd(&self) -> Option<i32> {
        self.inner.wakeup_fd()
    }

    pub fn drain_wakeup(&self) {
        self.inner.drain_wakeup();
    }

    #[pyo3(signature = (max_items = 256))]
    pub fn drain_events<'py>(&self, py: Python<'py>, max_items: usize) -> PyResult<Bound<'py, PyList>> {
        if max_items == 0 {
            return Ok(PyList::empty_bound(py));
        }
        let cap = max_items;
        let events = py.allow_threads(|| {
            let mut kept = Vec::new();
            for _ in 0..64 {
                if kept.len() >= cap {
                    break;
                }
                let need = cap - kept.len();
                let batch = self.inner.drain_events(need);
                if batch.is_empty() {
                    break;
                }
                for ev in batch {
                    if let IoEvent::HciAdv { ref adv, .. } = ev {
                        if adv.rssi == 127 || adv_is_empty(adv) {
                            continue;
                        }
                    }
                    kept.push(ev);
                }
            }
            kept
        });
        let out = PyList::empty_bound(py);
        for ev in events {
            match ev {
                IoEvent::Connected(cid) => {
                    let tup = PyTuple::new_bound(
                        py,
                        &[
                            "connected".into_py(py),
                            cid.into_py(py),
                        ],
                    );
                    out.append(tup)?;
                }
                IoEvent::Frame {
                    conn_id,
                    msg_type,
                    payload,
                } => {
                    let tup = PyTuple::new_bound(
                        py,
                        &[
                            "frame".into_py(py),
                            conn_id.into_py(py),
                            msg_type.into_py(py),
                            PyBytes::new_bound(py, &payload).into_py(py),
                        ],
                    );
                    out.append(tup)?;
                }
                IoEvent::BleAdv {
                    conn_id,
                    mac,
                    rssi,
                    addr_type,
                    raw_ad,
                } => {
                    let tup = PyTuple::new_bound(
                        py,
                        &[
                            "ble_adv".into_py(py),
                            conn_id.into_py(py),
                            mac.into_py(py),
                            rssi.into_py(py),
                            addr_type.into_py(py),
                            PyBytes::new_bound(py, &raw_ad).into_py(py),
                        ],
                    );
                    out.append(tup)?;
                }
                IoEvent::HciAdv { tap_id, adv } => {
                    if adv.rssi == 127 || adv_is_empty(&adv) {
                        continue;
                    }
                    let adv_py = parsed_hci_adv_to_py(py, &adv)?;
                    let tup = PyTuple::new_bound(
                        py,
                        &[
                            "hci_adv".into_py(py),
                            tap_id.into_py(py),
                            adv_py.into_py(py),
                        ],
                    );
                    out.append(tup)?;
                }
                IoEvent::HciHeartbeat { tap_id } => {
                    let tup = PyTuple::new_bound(
                        py,
                        &["hci_hb".into_py(py), tap_id.into_py(py)],
                    );
                    out.append(tup)?;
                }
                IoEvent::Disconnected { conn_id, reason } => {
                    let tup = PyTuple::new_bound(
                        py,
                        &[
                            "disconnected".into_py(py),
                            conn_id.into_py(py),
                            reason.into_py(py),
                        ],
                    );
                    out.append(tup)?;
                }
                IoEvent::TapClosed { tap_id, reason } => {
                    let tup = PyTuple::new_bound(
                        py,
                        &[
                            "tap_closed".into_py(py),
                            tap_id.into_py(py),
                            reason.into_py(py),
                        ],
                    );
                    out.append(tup)?;
                }
            }
        }
        Ok(out)
    }

    pub fn set_tracked_macs(&self, py: Python<'_>, macs: &Bound<'_, PyAny>) -> PyResult<()> {
        let mut buf = Vec::with_capacity(macs.len().unwrap_or(0));
        for item in macs.iter()? {
            buf.push(item?.extract::<u64>()?);
        }
        py.allow_threads(|| self.inner.set_tracked_macs(&buf));
        Ok(())
    }

    pub fn set_allow_untracked(&self, allow: bool) {
        self.inner.set_allow_untracked(allow);
    }

    pub fn set_allow_discovery_ads(&self, allow: bool) {
        self.inner.set_allow_discovery_ads(allow);
    }

    #[pyo3(signature = (max_age_ms = 180000))]
    pub fn rssi_snapshot<'py>(&self, py: Python<'py>, max_age_ms: u64) -> PyResult<Bound<'py, PyList>> {
        let snap = py.allow_threads(|| self.inner.rssi_snapshot(max_age_ms));
        let out = PyList::empty_bound(py);
        for (mac, sid, rssi, age_ms, count) in snap {
            let tup = PyTuple::new_bound(
                py,
                &[
                    mac.into_py(py),
                    sid.into_py(py),
                    rssi.into_py(py),
                    age_ms.into_py(py),
                    count.into_py(py),
                ],
            );
            out.append(tup)?;
        }
        Ok(out)
    }

    pub fn ingest_external_ble(
        &self,
        py: Python<'_>,
        source_id: u64,
        mac: u64,
        rssi: i32,
        raw_ad: BytesLike,
    ) -> bool {
        let data = raw_ad.as_slice().to_vec();
        py.allow_threads(|| self.inner.ingest_external_ble(source_id, mac, rssi, &data))
    }

    pub fn esphome_rtt_ms(&self, py: Python<'_>, conn_id: u64) -> Option<f64> {
        py.allow_threads(|| self.inner.esphome_rtt_ms(conn_id))
    }

    #[pyo3(signature = (conn_id, host, port, noise_psk = None, connect_timeout_ms = 10000))]
    pub fn open_esphome(
        &self,
        py: Python<'_>,
        conn_id: u64,
        host: String,
        port: u16,
        noise_psk: Option<String>,
        connect_timeout_ms: u64,
    ) -> PyResult<()> {
        py.allow_threads(|| {
            self.inner
                .open_esphome(conn_id, host, port, noise_psk, connect_timeout_ms)
        })
        .map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }

    pub fn send_esphome(
        &self,
        py: Python<'_>,
        conn_id: u64,
        msg_type: u32,
        payload: BytesLike,
    ) -> PyResult<()> {
        let data = payload.as_slice().to_vec();
        py.allow_threads(|| self.inner.send_esphome(conn_id, msg_type, data))
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }

    pub fn close_esphome(&self, py: Python<'_>, conn_id: u64) {
        py.allow_threads(|| self.inner.close_esphome(conn_id));
    }

    #[pyo3(signature = (tap_id, host, port, auth_token = None, heartbeat_timeout_ms = 90000))]
    pub fn open_hci_tap_tcp(
        &self,
        py: Python<'_>,
        tap_id: u64,
        host: String,
        port: u16,
        auth_token: Option<String>,
        heartbeat_timeout_ms: u64,
    ) -> PyResult<()> {
        py.allow_threads(|| {
            self.inner
                .open_hci_tap_tcp(tap_id, host, port, auth_token, heartbeat_timeout_ms)
        })
        .map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }

    pub fn send_hci_tap(&self, py: Python<'_>, tap_id: u64, data: BytesLike) -> PyResult<()> {
        let buf = data.as_slice().to_vec();
        py.allow_threads(|| self.inner.send_hci_tap(tap_id, buf))
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }

    #[pyo3(signature = (tap_id, raw_fd, initial_bytes = None, heartbeat_timeout_ms = 75000))]
    pub fn attach_hci_tap_fd(
        &self,
        py: Python<'_>,
        tap_id: u64,
        raw_fd: i32,
        initial_bytes: Option<BytesLike>,
        heartbeat_timeout_ms: u64,
    ) -> PyResult<()> {
        #[cfg(unix)]
        {
            if raw_fd < 0 {
                return Err(pyo3::exceptions::PyValueError::new_err("invalid raw_fd (< 0)"));
            }
            // Duplicate with F_DUPFD_CLOEXEC so Python always retains ownership of `raw_fd`
            // and closes it cleanly regardless of errors.
            let dup_fd = unsafe { libc::fcntl(raw_fd, libc::F_DUPFD_CLOEXEC, 3) };
            if dup_fd < 0 {
                return Err(std::io::Error::last_os_error().into());
            }
            let init = initial_bytes.map(|b| b.as_slice().to_vec()).unwrap_or_default();
            py.allow_threads(|| {
                self.inner
                    .attach_hci_tap_fd(tap_id, dup_fd, init, heartbeat_timeout_ms)
            })
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))
        }
        #[cfg(not(unix))]
        {
            let _ = (py, tap_id, raw_fd, initial_bytes, heartbeat_timeout_ms);
            Err(PyRuntimeError::new_err("HCI tap requires Unix"))
        }
    }

    pub fn close_hci_tap(&self, py: Python<'_>, tap_id: u64) {
        py.allow_threads(|| self.inner.close_hci_tap(tap_id));
    }

    pub fn metrics<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let m = py.allow_threads(|| self.inner.metrics());
        let d = PyDict::new_bound(py);
        dict_set!(py, d, "esphome_conns", m.esphome_conns);
        dict_set!(py, d, "hci_taps", m.hci_taps);
        dict_set!(py, d, "ble_rx_total", m.ble_rx_total);
        dict_set!(py, d, "ble_dropped_filter", m.ble_dropped_filter);
        dict_set!(py, d, "ble_dropped_dedup", m.ble_dropped_dedup);
        dict_set!(py, d, "ble_emitted", m.ble_emitted);
        dict_set!(py, d, "state_dropped_dedup", m.state_dropped_dedup);
        dict_set!(py, d, "pings_replied", m.pings_replied);
        dict_set!(py, d, "events_queued", m.events_queued);
        dict_set!(py, d, "events_dropped_overflow", m.events_dropped_overflow);
        Ok(d)
    }

    pub fn shutdown(&self, py: Python<'_>) {
        py.allow_threads(|| {
            self.inner.shutdown();
            if let Some(ref rt) = self.owns_runtime {
                rt.shutdown();
            }
        });
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<PySmartCoreIoHub>()?;
    Ok(())
}
