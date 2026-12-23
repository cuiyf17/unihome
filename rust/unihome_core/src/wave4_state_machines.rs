//! PyO3 bindings for `MiioSessionCore`, `MqttSessionStateCore`, and `RouteOrderCore`
//! (`smarthome-core::protocols_core::{miio_session, mqtt_state, route_arbiter}`).

use std::sync::Mutex;

use protocols_core::miio_session::MiioSessionCore;
use protocols_core::mqtt_state::{mqtt_topic_matches, MqttSessionStateCore};
use protocols_core::route_arbiter::{rank_route_candidates, RouteOrderCore};
use pyo3::prelude::*;

#[pyclass(name = "NativeMiioSession")]
pub struct PyNativeMiioSession {
    inner: Mutex<MiioSessionCore>,
}

#[pymethods]
impl PyNativeMiioSession {
    #[new]
    #[pyo3(signature = (did=0, max_batch_props=14, stamp_max_age_ms=120_000, base_backoff_ms=500, max_backoff_ms=30_000))]
    fn new(
        did: u32,
        max_batch_props: usize,
        stamp_max_age_ms: u64,
        base_backoff_ms: u64,
        max_backoff_ms: u64,
    ) -> Self {
        Self {
            inner: Mutex::new(MiioSessionCore::new(
                did,
                max_batch_props,
                stamp_max_age_ms,
                base_backoff_ms,
                max_backoff_ms,
            )),
        }
    }

    fn did(&self) -> u32 {
        self.inner.lock().unwrap().did()
    }

    fn current_batch_size(&self) -> usize {
        self.inner.lock().unwrap().current_batch_size()
    }

    fn fail_streak(&self) -> u32 {
        self.inner.lock().unwrap().fail_streak()
    }

    fn calibrate_hello(&self, did: u32, device_stamp: u32, now_mono_ms: u64) {
        self.inner
            .lock()
            .unwrap()
            .calibrate_hello(did, device_stamp, now_mono_ms);
    }

    fn invalidate_stamp(&self) {
        self.inner.lock().unwrap().invalidate_stamp();
    }

    fn stamp_at(&self, now_mono_ms: u64) -> Option<u32> {
        self.inner.lock().unwrap().stamp_at(now_mono_ms)
    }

    fn next_id(&self) -> u32 {
        self.inner.lock().unwrap().next_id()
    }

    fn backoff_remaining_ms(&self, now_mono_ms: u64) -> u64 {
        self.inner
            .lock()
            .unwrap()
            .backoff_remaining_ms(now_mono_ms)
    }

    fn record_ok(&self) {
        self.inner.lock().unwrap().record_ok();
    }

    #[pyo3(signature = (now_mono_ms, is_stamp_error=false))]
    fn record_failure_ms(&self, now_mono_ms: u64, is_stamp_error: bool) -> u64 {
        self.inner
            .lock()
            .unwrap()
            .record_failure(now_mono_ms, is_stamp_error)
            .as_millis() as u64
    }

    fn shrink_batch_on_overflow(&self) -> usize {
        self.inner.lock().unwrap().shrink_batch_on_overflow()
    }

    fn batch_ranges(&self, total_items: usize) -> Vec<(usize, usize)> {
        self.inner.lock().unwrap().batch_ranges(total_items)
    }
}

#[pyfunction]
pub fn mqtt_topic_matches_py(filter: &str, topic: &str) -> bool {
    mqtt_topic_matches(filter, topic)
}

#[pyclass(name = "NativeMqttSessionState")]
pub struct PyNativeMqttSessionState {
    inner: Mutex<MqttSessionStateCore>,
}

#[pymethods]
impl PyNativeMqttSessionState {
    #[new]
    #[pyo3(signature = (max_inflight=256, inbound_qos2_cap=1024))]
    fn new(max_inflight: usize, inbound_qos2_cap: usize) -> Self {
        Self {
            inner: Mutex::new(MqttSessionStateCore::new(max_inflight, inbound_qos2_cap)),
        }
    }

    fn inflight_len(&self) -> usize {
        self.inner.lock().unwrap().inflight_len()
    }

    fn can_send_qos(&self) -> bool {
        self.inner.lock().unwrap().can_send_qos()
    }

    fn alloc_packet_id(&self) -> Option<u16> {
        self.inner.lock().unwrap().alloc_packet_id()
    }

    fn ack_packet_id(&self, pid: u16) -> bool {
        self.inner.lock().unwrap().ack_packet_id(pid)
    }

    fn pending_outbound_ids(&self) -> Vec<u16> {
        self.inner.lock().unwrap().pending_outbound_ids()
    }

    fn accept_inbound_qos2(&self, pid: u16) -> bool {
        self.inner.lock().unwrap().accept_inbound_qos2(pid)
    }

    fn release_inbound_qos2(&self, pid: u16) -> bool {
        self.inner.lock().unwrap().release_inbound_qos2(pid)
    }

    fn reset(&self) {
        self.inner.lock().unwrap().reset();
    }
}

#[pyfunction]
pub fn rank_route_candidates_py(candidates: Vec<(usize, f64, bool, f64)>) -> Vec<usize> {
    rank_route_candidates(&candidates)
}

#[pyclass(name = "NativeRouteOrderEngine")]
pub struct PyNativeRouteOrderEngine {
    inner: Mutex<RouteOrderCore>,
}

#[pymethods]
impl PyNativeRouteOrderEngine {
    #[new]
    #[pyo3(signature = (max_holds=4096))]
    fn new(max_holds: usize) -> Self {
        Self {
            inner: Mutex::new(RouteOrderCore::new(max_holds)),
        }
    }

    fn issue_ticket(&self, did: &str) -> u64 {
        self.inner.lock().unwrap().issue_ticket(did)
    }

    fn is_latest_ticket(&self, did: &str, seq: u64) -> bool {
        self.inner.lock().unwrap().is_latest_ticket(did, seq)
    }

    fn record_optimistic_write(
        &self,
        did: &str,
        prop_key: &str,
        value_hash: u64,
        now_mono_ms: u64,
        hold_window_ms: u64,
    ) -> u64 {
        self.inner.lock().unwrap().record_optimistic_write(
            did,
            prop_key,
            value_hash,
            now_mono_ms,
            hold_window_ms,
        )
    }

    fn should_suppress_readback(
        &self,
        did: &str,
        prop_key: &str,
        observed_value_hash: u64,
        now_mono_ms: u64,
    ) -> bool {
        self.inner.lock().unwrap().should_suppress_readback(
            did,
            prop_key,
            observed_value_hash,
            now_mono_ms,
        )
    }

    fn clear_device(&self, did: &str) {
        self.inner.lock().unwrap().clear_device(did);
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<PyNativeMiioSession>()?;
    m.add_class::<PyNativeMqttSessionState>()?;
    m.add_class::<PyNativeRouteOrderEngine>()?;
    m.add_function(wrap_pyfunction!(mqtt_topic_matches_py, m)?)?;
    m.add_function(wrap_pyfunction!(rank_route_candidates_py, m)?)?;
    Ok(())
}
