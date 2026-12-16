use protocols_core::hasslife::{
    login_check_sync as rust_login_check, password_sha1_hex as rust_password_sha1,
    HassLifeEntityInfo, HassLifeStateFilter as InnerStateFilter,
    HassLifeStreamCodec as InnerCodec, DEFAULT_HASSLIFE_TCP_HOST, DEFAULT_HASSLIFE_TCP_PORT,
};
#[cfg(feature = "smartcore-omni")]
use protocols_core::hasslife::{HassLifeClient as InnerClient, HassLifeConfig};
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict, PyList};
#[cfg(feature = "smartcore-omni")]
use smartcore_omni::SmartCoreRuntime;
#[cfg(all(feature = "smartcore-omni", unix))]
use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};
#[cfg(feature = "smartcore-omni")]
use std::sync::Arc;

#[pyclass(name = "HassLifeStreamCodec")]
pub struct PyHassLifeStreamCodec {
    inner: InnerCodec,
}

#[pymethods]
impl PyHassLifeStreamCodec {
    #[new]
    pub fn new() -> Self {
        Self {
            inner: InnerCodec::new(),
        }
    }

    #[staticmethod]
    pub fn encode_frame<'py>(py: Python<'py>, payload: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
        let out = InnerCodec::encode_frame(payload)
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok(PyBytes::new_bound(py, &out))
    }

    pub fn feed_bytes<'py>(
        &mut self,
        py: Python<'py>,
        chunk: &[u8],
    ) -> PyResult<Bound<'py, PyList>> {
        let frames = self
            .inner
            .feed_bytes(chunk)
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        let out = PyList::empty_bound(py);
        for f in frames {
            out.append(PyBytes::new_bound(py, &f))?;
        }
        Ok(out)
    }
}

#[pyfunction]
pub fn hasslife_password_sha1(password: &str) -> String {
    rust_password_sha1(password)
}

#[pyfunction]
#[pyo3(signature = (username, password, base_url = None, timeout_ms = 5000))]
pub fn hasslife_login_check(
    py: Python<'_>,
    username: &str,
    password: &str,
    base_url: Option<&str>,
    timeout_ms: u64,
) -> PyResult<bool> {
    py.allow_threads(|| rust_login_check(username, password, base_url, timeout_ms))
        .map_err(|e| PyRuntimeError::new_err(e.to_string()))
}

#[pyclass(name = "HassLifeStateFilter")]
pub struct PyHassLifeStateFilter {
    inner: InnerStateFilter,
}

#[pymethods]
impl PyHassLifeStateFilter {
    #[new]
    #[pyo3(signature = (debounce_ms = 100))]
    pub fn new(debounce_ms: u64) -> Self {
        Self {
            inner: InnerStateFilter::new(debounce_ms),
        }
    }

    pub fn set_tracked(&mut self, entity_ids: Vec<String>) {
        self.inner.set_tracked(entity_ids);
    }

    pub fn tracked_len(&self) -> usize {
        self.inner.tracked_len()
    }

    pub fn pending_len(&self) -> usize {
        self.inner.pending_len()
    }

    pub fn record_state(
        &mut self,
        entity_id: &str,
        state: &str,
        attrs_json: &str,
        now_ms: u64,
    ) -> PyResult<bool> {
        let attrs: serde_json::Value = serde_json::from_str(attrs_json)
            .map_err(|e| PyValueError::new_err(format!("invalid attrs_json: {e}")))?;
        Ok(self.inner.record_state(entity_id, state, attrs, now_ms))
    }

    #[pyo3(signature = (now_ms, max_batch = 50))]
    pub fn drain_ready(
        &mut self,
        py: Python<'_>,
        now_ms: u64,
        max_batch: usize,
    ) -> PyResult<Vec<(String, String, String, u64)>> {
        let ready = py.allow_threads(|| self.inner.drain_ready(now_ms, max_batch));
        let mut out = Vec::with_capacity(ready.len());
        for ev in ready {
            let attrs_s = serde_json::to_string(&ev.attributes)
                .map_err(|e| PyValueError::new_err(e.to_string()))?;
            out.push((ev.entity_id, ev.state, attrs_s, ev.updated_ms));
        }
        Ok(out)
    }
}

#[pyfunction]
#[pyo3(signature = (entities_json, domain_filter = None, keyword = None, page = 1, page_size = 30))]
pub fn hasslife_paginate_sync_devices<'py>(
    py: Python<'py>,
    entities_json: &str,
    domain_filter: Option<&str>,
    keyword: Option<&str>,
    page: usize,
    page_size: usize,
) -> PyResult<Bound<'py, PyDict>> {
    let entities: Vec<HassLifeEntityInfo> = serde_json::from_str(entities_json)
        .map_err(|e| PyValueError::new_err(format!("invalid entities_json: {e}")))?;
    let res = py.allow_threads(|| {
        protocols_core::hasslife::paginate_sync_devices(
            &entities,
            domain_filter,
            keyword,
            page,
            page_size,
        )
    });
    let d = PyDict::new_bound(py);
    let items_json =
        serde_json::to_string(&res.items).map_err(|e| PyValueError::new_err(e.to_string()))?;
    d.set_item("items_json", items_json)?;
    d.set_item("total", res.total)?;
    d.set_item("page", res.page)?;
    d.set_item("page_size", res.page_size)?;
    d.set_item("total_pages", res.total_pages)?;
    Ok(d)
}

#[cfg(feature = "smartcore-omni")]
#[pyclass]
pub struct HassLifeNativeClient {
    inner: InnerClient,
    runtime: SmartCoreRuntime,
    #[cfg(unix)]
    wake_read_fd: AtomicI32,
    #[cfg(unix)]
    wake_write_fd: Arc<AtomicI32>,
    #[cfg(unix)]
    notified: Arc<AtomicBool>,
}

#[cfg(feature = "smartcore-omni")]
#[pymethods]
impl HassLifeNativeClient {
    #[new]
    #[pyo3(signature = (username, password, host = DEFAULT_HASSLIFE_TCP_HOST, port = DEFAULT_HASSLIFE_TCP_PORT, version = "3.8.7", local_intent = true, switchboard = None))]
    pub fn new(
        username: &str,
        password: &str,
        host: &str,
        port: u16,
        version: &str,
        local_intent: bool,
        switchboard: Option<&crate::omni::OmniSwitchboard>,
    ) -> PyResult<Self> {
        let mut cfg = HassLifeConfig::with_plaintext_password(
            username.to_string(),
            password,
            version.to_string(),
            local_intent,
        );
        cfg.host = host.to_string();
        cfg.port = port;
        let inner = InnerClient::new(cfg);

        #[cfg(unix)]
        let (rfd, wfd_arc, notified) = {
            let mut fds = [-1i32; 2];
            let rc = unsafe { libc::pipe(fds.as_mut_ptr()) };
            if rc != 0 {
                return Err(PyRuntimeError::new_err("failed to create HassLife wakeup pipe"));
            }
            for &fd in &fds {
                unsafe {
                    let flags = libc::fcntl(fd, libc::F_GETFL);
                    if flags >= 0 {
                        let _ = libc::fcntl(fd, libc::F_SETFL, flags | libc::O_NONBLOCK);
                    }
                    let fd_flags = libc::fcntl(fd, libc::F_GETFD);
                    if fd_flags >= 0 {
                        let _ = libc::fcntl(fd, libc::F_SETFD, fd_flags | libc::FD_CLOEXEC);
                    }
                }
            }
            let wfd_arc = Arc::new(AtomicI32::new(fds[1]));
            let notified = Arc::new(AtomicBool::new(false));
            let wfd_cb = Arc::clone(&wfd_arc);
            let notified_cb = Arc::clone(&notified);
            inner.set_wakeup_callback(Arc::new(move || {
                if !notified_cb.swap(true, Ordering::AcqRel) {
                    let fd = wfd_cb.load(Ordering::Acquire);
                    if fd >= 0 {
                        let b = [1u8; 1];
                        let _ = unsafe { libc::write(fd, b.as_ptr().cast(), 1) };
                    }
                }
            }));
            (fds[0], wfd_arc, notified)
        };

        let runtime = match switchboard {
            Some(sb) => sb.runtime.clone(),
            None => SmartCoreRuntime::new(),
        };

        Ok(Self {
            inner,
            runtime,
            #[cfg(unix)]
            wake_read_fd: AtomicI32::new(rfd),
            #[cfg(unix)]
            wake_write_fd: wfd_arc,
            #[cfg(unix)]
            notified,
        })
    }

    pub fn wakeup_fd(&self) -> i32 {
        #[cfg(unix)]
        {
            self.wake_read_fd.load(Ordering::Acquire)
        }
        #[cfg(not(unix))]
        {
            -1
        }
    }

    pub fn start(&self, py: Python<'_>) -> PyResult<()> {
        let client = self.inner.clone();
        py.allow_threads(|| {
            self.runtime
                .spawn(async move {
                    let _ = client.run().await;
                })
                .map(|_| ())
        })
        .map_err(|e| PyRuntimeError::new_err(format!("HassLife spawn failed: {e}")))
    }

    pub fn stop(&self, py: Python<'_>) {
        py.allow_threads(|| {
            self.inner.stop();
            #[cfg(unix)]
            {
                let rfd = self.wake_read_fd.swap(-1, Ordering::AcqRel);
                if rfd >= 0 {
                    unsafe { libc::close(rfd) };
                }
                let wfd = self.wake_write_fd.swap(-1, Ordering::AcqRel);
                if wfd >= 0 {
                    unsafe { libc::close(wfd) };
                }
            }
        });
    }

    pub fn is_stopped(&self) -> bool {
        self.inner.is_stopped()
    }

    pub fn try_send_json(&self, py: Python<'_>, json_str: &str) -> PyResult<()> {
        let val: serde_json::Value = serde_json::from_str(json_str)
            .map_err(|e| PyValueError::new_err(format!("invalid json_str: {e}")))?;
        py.allow_threads(|| self.inner.try_send_json(&val))
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }

    pub fn drain_inbound(&self, py: Python<'_>) -> PyResult<Vec<String>> {
        let items = py.allow_threads(|| {
            #[cfg(unix)]
            {
                let rfd = self.wake_read_fd.load(Ordering::Acquire);
                if rfd >= 0 {
                    let mut buf = [0u8; 64];
                    loop {
                        let n = unsafe { libc::read(rfd, buf.as_mut_ptr().cast(), buf.len()) };
                        if n <= 0 {
                            break;
                        }
                    }
                }
                self.notified.store(false, Ordering::Release);
            }
            self.inner.drain_inbound()
        });
        items
            .into_iter()
            .map(|v| serde_json::to_string(&v).map_err(|e| PyValueError::new_err(e.to_string())))
            .collect()
    }
}

#[cfg(all(feature = "smartcore-omni", unix))]
impl Drop for HassLifeNativeClient {
    fn drop(&mut self) {
        self.inner.stop();
        let rfd = self.wake_read_fd.swap(-1, Ordering::AcqRel);
        if rfd >= 0 {
            unsafe { libc::close(rfd) };
        }
        let wfd = self.wake_write_fd.swap(-1, Ordering::AcqRel);
        if wfd >= 0 {
            unsafe { libc::close(wfd) };
        }
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<PyHassLifeStreamCodec>()?;
    m.add_class::<PyHassLifeStateFilter>()?;
    #[cfg(feature = "smartcore-omni")]
    m.add_class::<HassLifeNativeClient>()?;
    m.add_function(wrap_pyfunction!(hasslife_password_sha1, m)?)?;
    m.add_function(wrap_pyfunction!(hasslife_login_check, m)?)?;
    m.add_function(wrap_pyfunction!(hasslife_paginate_sync_devices, m)?)?;
    Ok(())
}
