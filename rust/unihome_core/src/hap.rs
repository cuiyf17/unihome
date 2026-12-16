use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::PyDict;
use smartcore_hap::{
    hap_setup_qr_svg, hap_setup_uri, parse_hap_storage_json, Bytes, HapBridgeServer as InnerHapServer,
    HapServerConfig,
};
use smartcore_omni::DeviceStateSnapshot;

use crate::omni::OmniSwitchboard;

#[pyclass]
pub struct HapBridgeServer {
    inner: InnerHapServer,
}

#[pymethods]
impl HapBridgeServer {
    #[new]
    pub fn new(config_json: &str, switchboard: &OmniSwitchboard) -> PyResult<Self> {
        let cfg: HapServerConfig = serde_json::from_str(config_json)
            .map_err(|e| PyValueError::new_err(format!("invalid HAP config JSON: {e}")))?;
        let inner = InnerHapServer::new(cfg, switchboard.runtime.clone(), switchboard.inner.clone())
            .map_err(|e| PyRuntimeError::new_err(format!("HAP bridge init failed: {e}")))?;
        Ok(Self { inner })
    }

    pub fn start(&self, py: Python<'_>) -> PyResult<u16> {
        py.allow_threads(|| self.inner.start())
            .map_err(|e| PyRuntimeError::new_err(format!("HAP start failed: {e}")))
    }

    pub fn stop(&self, py: Python<'_>) {
        py.allow_threads(|| self.inner.stop());
    }

    pub fn update_devices_json(&self, py: Python<'_>, devices_json: &str) -> PyResult<()> {
        let devices: Vec<DeviceStateSnapshot> = serde_json::from_str(devices_json)
            .map_err(|e| PyValueError::new_err(format!("invalid devices JSON: {e}")))?;
        py.allow_threads(|| self.inner.update_devices(devices));
        Ok(())
    }

    pub fn set_camera_snapshot(&self, entity_id: &str, jpeg_bytes: &[u8]) {
        self.inner
            .camera_cache()
            .set_snapshot(entity_id, Bytes::from(jpeg_bytes.to_vec()));
    }

    pub fn export_state_json(&self, py: Python<'_>) -> PyResult<String> {
        let res = py.allow_threads(|| {
            let st = self.inner.export_state();
            serde_json::to_string(&st)
        });
        res.map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }

    pub fn setup_uri(&self) -> PyResult<String> {
        self.inner
            .setup_uri()
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    pub fn setup_qr_svg(&self) -> PyResult<String> {
        self.inner
            .setup_qr_svg()
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    pub fn mdns_record_json(&self, port: u16) -> PyResult<String> {
        let rec = self.inner.mdns_record(port);
        serde_json::to_string(&rec).map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }

    pub fn aid_for_entity(&self, entity_id: &str) -> Option<u64> {
        self.inner.registry().aid_for_entity(entity_id)
    }

    pub fn metrics<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let m = py.allow_threads(|| self.inner.metrics());
        let d = PyDict::new_bound(py);
        d.set_item("active_sessions", m.active_sessions)?;
        d.set_item("encrypted_sessions", m.encrypted_sessions)?;
        d.set_item("paired_clients_count", m.paired_clients_count)?;
        d.set_item("accessory_count", m.accessory_count)?;
        d.set_item("config_version", m.config_version)?;
        d.set_item("http_requests", m.http_requests)?;
        d.set_item("accessories_requests", m.accessories_requests)?;
        d.set_item("characteristic_gets", m.characteristic_gets)?;
        d.set_item("characteristic_puts", m.characteristic_puts)?;
        d.set_item("coalesced_commands", m.coalesced_commands)?;
        d.set_item("events_sent", m.events_sent)?;
        d.set_item("pair_setups_completed", m.pair_setups_completed)?;
        d.set_item("pair_verifies_completed", m.pair_verifies_completed)?;
        d.set_item("resource_requests", m.resource_requests)?;
        Ok(d)
    }
}

#[pyfunction]
#[pyo3(signature = (raw_state_json, raw_aids_json=None, raw_iids_json=None))]
pub fn hap_parse_storage_py(
    raw_state_json: &str,
    raw_aids_json: Option<&str>,
    raw_iids_json: Option<&str>,
) -> PyResult<String> {
    let imp = parse_hap_storage_json(raw_state_json, raw_aids_json, raw_iids_json)
        .map_err(|e| PyValueError::new_err(format!("parse HAP storage failed: {e}")))?;
    serde_json::to_string(&imp).map_err(|e| PyRuntimeError::new_err(e.to_string()))
}

#[pyfunction]
pub fn hap_setup_uri_py(category: u8, setup_code: &str, setup_id: &str) -> PyResult<String> {
    hap_setup_uri(category, setup_code, setup_id).map_err(|e| PyValueError::new_err(e.to_string()))
}

#[pyfunction]
pub fn hap_setup_qr_svg_py(uri: &str) -> PyResult<String> {
    hap_setup_qr_svg(uri).map_err(|e| PyValueError::new_err(e.to_string()))
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<HapBridgeServer>()?;
    m.add_function(wrap_pyfunction!(hap_parse_storage_py, m)?)?;
    m.add_function(wrap_pyfunction!(hap_setup_uri_py, m)?)?;
    m.add_function(wrap_pyfunction!(hap_setup_qr_svg_py, m)?)?;
    Ok(())
}
