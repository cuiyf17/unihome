use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyDict;
use serde_json::Value;
use smartcore_omni::{
    current_epoch_ms, encode_mdns_announcement, BatchStaggerQueue as InnerStagger,
    DeviceStateSnapshot, GatewayLane, LanDiscoveryConfig, LanDiscoveryEngine as InnerDiscovery,
    MdnsAdvertiser as InnerMdns, MdnsServiceRecord, OmniCommand, OmniSwitchboard as InnerSwitchboard,
    OriginTag, SmartCoreRuntime,
};

#[pyclass]
#[derive(Clone)]
pub struct OmniSwitchboard {
    pub(crate) inner: InnerSwitchboard,
    pub(crate) runtime: SmartCoreRuntime,
}

#[pymethods]
impl OmniSwitchboard {
    #[new]
    #[pyo3(signature = (echo_ttl_ms=1500))]
    pub fn new(echo_ttl_ms: u64) -> Self {
        Self {
            inner: InnerSwitchboard::new(echo_ttl_ms),
            runtime: SmartCoreRuntime::new(),
        }
    }

    pub fn is_runtime_running(&self) -> bool {
        self.runtime.is_running()
    }

    pub fn shutdown(&self, py: Python<'_>) {
        py.allow_threads(|| self.runtime.shutdown());
    }

    #[pyo3(signature = (snapshot_json, origin="ha"))]
    pub fn update_state_json(
        &self,
        py: Python<'_>,
        snapshot_json: &str,
        origin: &str,
    ) -> PyResult<Vec<String>> {
        let snap: DeviceStateSnapshot = serde_json::from_str(snapshot_json)
            .map_err(|e| PyValueError::new_err(format!("invalid snapshot_json: {e}")))?;
        let tag = OriginTag::parse(origin);
        let notified = py.allow_threads(|| self.inner.update_state(snap, tag));
        Ok(notified.into_iter().map(|t| t.as_str().to_string()).collect())
    }

    pub fn remove_device(&self, py: Python<'_>, entity_id: &str) {
        py.allow_threads(|| self.inner.remove_device(entity_id));
    }

    pub fn get_device_json(&self, py: Python<'_>, entity_id: &str) -> PyResult<Option<String>> {
        let snap = py.allow_threads(|| self.inner.get_device(entity_id));
        match snap {
            Some(s) => serde_json::to_string(&s)
                .map(Some)
                .map_err(|e| PyValueError::new_err(e.to_string())),
            None => Ok(None),
        }
    }

    pub fn snapshot_devices_json(&self, py: Python<'_>) -> PyResult<String> {
        let res = py.allow_threads(|| {
            let devs = self.inner.snapshot_devices();
            serde_json::to_string(&devs)
        });
        res.map_err(|e| PyValueError::new_err(e.to_string()))
    }

    pub fn dispatch_command_json(&self, py: Python<'_>, cmd_json: &str) -> PyResult<String> {
        let cmd: OmniCommand = serde_json::from_str(cmd_json)
            .map_err(|e| PyValueError::new_err(format!("invalid cmd_json: {e}")))?;
        let res = py.allow_threads(|| self.inner.dispatch_command(cmd));
        serde_json::to_string(&res).map_err(|e| PyValueError::new_err(e.to_string()))
    }

    #[pyo3(signature = (max_items=256))]
    pub fn drain_driver_commands_json(&self, py: Python<'_>, max_items: usize) -> PyResult<String> {
        let res = py.allow_threads(|| {
            let cmds = self.inner.drain_driver_commands(max_items);
            serde_json::to_string(&cmds)
        });
        res.map_err(|e| PyValueError::new_err(e.to_string()))
    }

    #[pyo3(signature = (target, max_items=256))]
    pub fn drain_ecosystem_deltas_json(
        &self,
        py: Python<'_>,
        target: &str,
        max_items: usize,
    ) -> PyResult<String> {
        let tag = OriginTag::parse(target);
        let res = py.allow_threads(|| {
            let deltas = self.inner.drain_ecosystem_deltas(tag, max_items);
            serde_json::to_string(&deltas)
        });
        res.map_err(|e| PyValueError::new_err(e.to_string()))
    }

    pub fn metrics<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let (m, running) = py.allow_threads(|| (self.inner.metrics(), self.runtime.is_running()));
        let d = PyDict::new_bound(py);
        d.set_item("total_devices", m.total_devices)?;
        d.set_item("fast_path_devices", m.fast_path_devices)?;
        d.set_item("total_commands", m.total_commands)?;
        d.set_item("fast_path_commands", m.fast_path_commands)?;
        d.set_item("ha_fallback_commands", m.ha_fallback_commands)?;
        d.set_item("echo_suppressed", m.echo_suppressed)?;
        d.set_item("state_updates", m.state_updates)?;
        d.set_item("hap_fanout", m.hap_fanout)?;
        d.set_item("matter_fanout", m.matter_fanout)?;
        d.set_item("gemini_fanout", m.gemini_fanout)?;
        d.set_item("ha_fanout", m.ha_fanout)?;
        d.set_item("pending_driver_commands", m.pending_driver_commands)?;
        d.set_item("graph_revision", m.graph_revision)?;
        d.set_item("runtime_running", running)?;
        Ok(d)
    }
}

#[pyclass]
pub struct BatchStaggerQueue {
    inner: InnerStagger,
}

#[pymethods]
impl BatchStaggerQueue {
    #[new]
    pub fn new() -> Self {
        Self {
            inner: InnerStagger::new(),
        }
    }

    #[pyo3(signature = (target_id, attr, value_json, lane="lan", gateway_key="default", now_ms=None))]
    pub fn enqueue(
        &self,
        py: Python<'_>,
        target_id: &str,
        attr: &str,
        value_json: &str,
        lane: &str,
        gateway_key: &str,
        now_ms: Option<u64>,
    ) -> PyResult<u64> {
        let val: Value = serde_json::from_str(value_json)
            .map_err(|e| PyValueError::new_err(format!("invalid value_json: {e}")))?;
        let ts = now_ms.unwrap_or_else(current_epoch_ms);
        let lane = GatewayLane::parse(lane);
        Ok(py.allow_threads(|| self.inner.enqueue(target_id, attr, val, lane, gateway_key, ts)))
    }

    #[pyo3(signature = (now_ms=None, max_items=64))]
    pub fn pop_ready_json(
        &self,
        py: Python<'_>,
        now_ms: Option<u64>,
        max_items: usize,
    ) -> PyResult<String> {
        let ts = now_ms.unwrap_or_else(current_epoch_ms);
        let res = py.allow_threads(|| {
            let items = self.inner.pop_ready(ts, max_items);
            serde_json::to_string(&items)
        });
        res.map_err(|e| PyValueError::new_err(e.to_string()))
    }

    pub fn __len__(&self, py: Python<'_>) -> usize {
        py.allow_threads(|| self.inner.len())
    }
}

#[pyclass]
pub struct LanDiscoveryEngine {
    inner: InnerDiscovery,
}

#[pymethods]
impl LanDiscoveryEngine {
    #[new]
    pub fn new(switchboard: &OmniSwitchboard) -> Self {
        Self {
            inner: InnerDiscovery::new(switchboard.runtime.clone()),
        }
    }

    #[pyo3(signature = (config_json="{}"))]
    pub fn scan_json(&self, py: Python<'_>, config_json: &str) -> PyResult<String> {
        let cfg: LanDiscoveryConfig = if config_json.trim() == "{}" || config_json.trim().is_empty() {
            LanDiscoveryConfig::default()
        } else {
            serde_json::from_str(config_json)
                .map_err(|e| PyValueError::new_err(format!("invalid discovery config: {e}")))?
        };
        let res = py.allow_threads(|| self.inner.scan(cfg))
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        serde_json::to_string(&res).map_err(|e| PyValueError::new_err(e.to_string()))
    }
}

#[pyclass]
pub struct MdnsAdvertiser {
    inner: InnerMdns,
}

#[pymethods]
impl MdnsAdvertiser {
    #[new]
    pub fn new(switchboard: &OmniSwitchboard) -> Self {
        Self {
            inner: InnerMdns::new(switchboard.runtime.clone()),
        }
    }

    pub fn set_records_json(&self, py: Python<'_>, records_json: &str) -> PyResult<()> {
        let recs: Vec<MdnsServiceRecord> = serde_json::from_str(records_json)
            .map_err(|e| PyValueError::new_err(format!("invalid mDNS records JSON: {e}")))?;
        py.allow_threads(|| self.inner.set_records(recs));
        Ok(())
    }

    #[pyo3(signature = (port=5353))]
    pub fn start(&self, py: Python<'_>, port: u16) -> PyResult<()> {
        py.allow_threads(|| self.inner.start(port))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    pub fn stop(&self, py: Python<'_>) {
        py.allow_threads(|| self.inner.stop());
    }
}

#[pyfunction]
pub fn mdns_encode_announcement_py(py: Python<'_>, record_json: &str) -> PyResult<Vec<u8>> {
    let rec: MdnsServiceRecord = serde_json::from_str(record_json)
        .map_err(|e| PyValueError::new_err(format!("invalid mDNS record: {e}")))?;
    Ok(py.allow_threads(|| encode_mdns_announcement(&rec)))
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<OmniSwitchboard>()?;
    m.add_class::<BatchStaggerQueue>()?;
    m.add_class::<LanDiscoveryEngine>()?;
    m.add_class::<MdnsAdvertiser>()?;
    m.add_function(wrap_pyfunction!(mdns_encode_announcement_py, m)?)?;
    Ok(())
}
