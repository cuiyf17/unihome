use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

mod ble;
mod catalog;
mod gemini;
mod hap;
mod matter;
mod media_energy;
mod omni;
mod protocols;
mod stream_codecs;

#[pymodule]
fn unihome_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    let core_rev = mesh_core::core_git_rev();
    let pkg_ver = env!("CARGO_PKG_VERSION");
    m.add("BACKEND", "rust-native-abi3")?;
    m.add("CORE_VERSION", pkg_ver)?;
    m.add("SMARTHOME_CORE_REV", core_rev)?;
    m.add("SMARTHOME_CORE_VERSION", format!("{pkg_ver}+{core_rev}"))?;
    let build_info = PyDict::new_bound(m.py());
    build_info.set_item("core_rev", core_rev)?;
    build_info.set_item("bridge_api_version", mesh_core::BRIDGE_API_VERSION)?;
    build_info.set_item("catalog_format", "uhcb-v2")?;
    build_info.set_item("target", env!("UNIHOME_BUILD_TARGET"))?;
    build_info.set_item(
        "smartcore_modules",
        PyList::new_bound(m.py(), ["omni", "hap", "matter", "gemini"]),
    )?;
    m.add("CORE_BUILD_INFO", build_info)?;
    catalog::register(m)?;
    ble::register(m)?;
    protocols::register(m)?;
    media_energy::register(m)?;
    stream_codecs::register(m)?;
    omni::register(m)?;
    hap::register(m)?;
    matter::register(m)?;
    gemini::register(m)?;
    Ok(())
}
