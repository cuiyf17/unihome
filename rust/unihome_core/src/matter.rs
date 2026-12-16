use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};
use smartcore_matter::{
    check_udp_port, compute_manual_pairing_code, encode_qr_payload, render_qr_svg,
    MatterBridgeConfig, MatterBridgeServer as InnerMatterServer, PairingBundle, PortStatus,
    MATTER_DEFAULT_PORT,
};
use smartcore_omni::DeviceStateSnapshot;

use crate::omni::OmniSwitchboard;

fn pairing_to_dict<'py>(py: Python<'py>, b: &PairingBundle) -> PyResult<Bound<'py, PyDict>> {
    let d = PyDict::new_bound(py);
    d.set_item("qr_code", &b.qr_code)?;
    d.set_item("qr_svg", &b.qr_svg)?;
    d.set_item("manual_code", &b.manual_code)?;
    d.set_item("manual_code_21", &b.manual_code_21)?;
    d.set_item("discriminator", b.discriminator)?;
    d.set_item("passcode", b.passcode)?;
    d.set_item("vendor_id", b.vendor_id)?;
    d.set_item("product_id", b.product_id)?;
    d.set_item("window_open", b.window_open)?;
    d.set_item("window_expires_epoch_ms", b.window_expires_epoch_ms)?;
    Ok(d)
}

#[pyclass]
pub struct MatterBridgeServer {
    inner: InnerMatterServer,
}

#[pymethods]
impl MatterBridgeServer {
    #[new]
    pub fn new(py: Python<'_>, config_json: &str, switchboard: &OmniSwitchboard) -> PyResult<Self> {
        let cfg: MatterBridgeConfig = serde_json::from_str(config_json)
            .map_err(|e| PyValueError::new_err(format!("invalid Matter config JSON: {e}")))?;
        let sb_inner = switchboard.inner.clone();
        let sb_rt = switchboard.runtime.clone();
        let inner = py
            .allow_threads(|| InnerMatterServer::new(cfg, sb_inner, sb_rt))
            .map_err(|e| PyRuntimeError::new_err(format!("Matter bridge init failed: {e}")))?;
        Ok(Self { inner })
    }

    pub fn start(&self, py: Python<'_>) -> PyResult<u16> {
        py.allow_threads(|| self.inner.start())
            .map_err(|e| PyRuntimeError::new_err(format!("Matter start failed: {e}")))
    }

    pub fn stop(&self, py: Python<'_>) {
        py.allow_threads(|| self.inner.stop());
    }

    pub fn set_devices_json(&self, py: Python<'_>, devices_json: &str) -> PyResult<()> {
        let devices: Vec<DeviceStateSnapshot> = serde_json::from_str(devices_json)
            .map_err(|e| PyValueError::new_err(format!("invalid devices JSON: {e}")))?;
        py.allow_threads(|| self.inner.set_devices(devices));
        Ok(())
    }

    #[pyo3(signature = (timeout_secs=300, passcode=20202021, discriminator=3840))]
    pub fn open_commissioning_window<'py>(
        &self,
        py: Python<'py>,
        timeout_secs: u16,
        passcode: u32,
        discriminator: u16,
    ) -> PyResult<Bound<'py, PyDict>> {
        let bundle = py
            .allow_threads(|| self.inner.open_commissioning_window(timeout_secs, passcode, discriminator))
            .map_err(|e| PyValueError::new_err(e.to_string()))?;
        pairing_to_dict(py, &bundle)
    }

    pub fn revoke_commissioning_window(&self, py: Python<'_>) {
        py.allow_threads(|| self.inner.revoke_commissioning_window());
    }

    pub fn list_fabrics<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyList>> {
        let fabrics = py.allow_threads(|| self.inner.list_fabrics());
        let rows = PyList::empty_bound(py);
        for f in fabrics {
            let d = PyDict::new_bound(py);
            d.set_item("fabric_index", f.fabric_index)?;
            d.set_item("fabric_id", format!("0x{:016X}", f.fabric_id))?;
            d.set_item("node_id", format!("0x{:016X}", f.node_id))?;
            d.set_item("vendor_id", f.vendor_id)?;
            d.set_item("label", &f.label)?;
            d.set_item("compressed_fabric_id", &f.compressed_fabric_id_hex)?;
            rows.append(d)?;
        }
        Ok(rows)
    }

    pub fn remove_fabric(&self, py: Python<'_>, fabric_index: u8) -> PyResult<()> {
        py.allow_threads(|| self.inner.remove_fabric(fabric_index))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    pub fn endpoint_id_for(&self, py: Python<'_>, entity_id: &str) -> Option<u16> {
        py.allow_threads(|| self.inner.endpoint_id_for(entity_id))
    }

    pub fn pairing_info<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let bundle = py.allow_threads(|| self.inner.pairing_info());
        pairing_to_dict(py, &bundle)
    }

    pub fn metrics<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let m = py.allow_threads(|| self.inner.metrics());
        let d = PyDict::new_bound(py);
        d.set_item("running", m.running)?;
        d.set_item("listen_port", m.listen_port)?;
        d.set_item("bridged_devices", m.bridged_devices)?;
        d.set_item("commissioned_fabrics", m.commissioned_fabrics)?;
        d.set_item("active_sessions", m.active_sessions)?;
        d.set_item("active_subscriptions", m.active_subscriptions)?;
        d.set_item("commissioning_window_open", m.commissioning_window_open)?;
        d.set_item("rx_packets", m.rx_packets)?;
        d.set_item("tx_packets", m.tx_packets)?;
        d.set_item("commands_dispatched", m.commands_dispatched)?;
        d.set_item("deltas_pushed", m.deltas_pushed)?;
        d.set_item("mrp_retransmits", m.mrp_retransmits)?;
        d.set_item("mrp_acks_sent", m.mrp_acks_sent)?;
        Ok(d)
    }
}

#[pyfunction]
#[pyo3(signature = (passcode, discriminator, vendor_id=0xFFF1, product_id=0x8000))]
pub fn matter_generate_pairing_py<'py>(
    py: Python<'py>,
    passcode: u32,
    discriminator: u16,
    vendor_id: u16,
    product_id: u16,
) -> PyResult<Bound<'py, PyDict>> {
    let (manual, qr, svg) = py
        .allow_threads(|| -> Result<(String, String, String), String> {
            let manual = compute_manual_pairing_code(passcode, discriminator).map_err(|e| e.to_string())?;
            let qr = encode_qr_payload(vendor_id, product_id, discriminator, passcode, 0, 4).map_err(|e| e.to_string())?;
            let svg = render_qr_svg(&qr).map_err(|e| e.to_string())?;
            Ok((manual, qr, svg))
        })
        .map_err(PyValueError::new_err)?;
    let d = PyDict::new_bound(py);
    d.set_item("qr_code", qr)?;
    d.set_item("qr_svg", svg)?;
    d.set_item("manual_code", manual)?;
    d.set_item("discriminator", discriminator)?;
    d.set_item("passcode", passcode)?;
    d.set_item("vendor_id", vendor_id)?;
    d.set_item("product_id", product_id)?;
    Ok(d)
}

#[pyfunction]
#[pyo3(signature = (port=MATTER_DEFAULT_PORT))]
pub fn matter_check_udp_port_py<'py>(py: Python<'py>, port: u16) -> PyResult<Bound<'py, PyDict>> {
    let st = py.allow_threads(|| check_udp_port(port));
    let d = PyDict::new_bound(py);
    d.set_item("port", port)?;
    match st {
        PortStatus::Available => {
            d.set_item("status", "available")?;
            d.set_item("conflict", false)?;
            d.set_item("message", format!("UDP :{port} is available"))?;
        }
        PortStatus::InUse { detail } => {
            d.set_item("status", "in_use")?;
            d.set_item("conflict", true)?;
            d.set_item("message", detail)?;
        }
        PortStatus::Error { detail } => {
            d.set_item("status", "error")?;
            d.set_item("conflict", true)?;
            d.set_item("message", detail)?;
        }
    }
    Ok(d)
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<MatterBridgeServer>()?;
    m.add_function(wrap_pyfunction!(matter_generate_pairing_py, m)?)?;
    m.add_function(wrap_pyfunction!(matter_check_udp_port_py, m)?)?;
    Ok(())
}
