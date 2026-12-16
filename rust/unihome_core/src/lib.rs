use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

mod ble;
mod catalog;
mod esphome_api;
#[cfg(feature = "smartcore-gemini")]
mod gemini;
#[cfg(feature = "smartcore-hap")]
mod hap;
mod hasslife;
#[cfg(feature = "smartcore-matter")]
mod matter;
mod media_energy;
#[cfg(feature = "smartcore-omni")]
mod omni;
#[cfg(feature = "smartcore-omni")]
use tracing as _;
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
    #[allow(unused_mut)]
    let mut sc_mods: Vec<&'static str> = Vec::new();
    #[cfg(feature = "smartcore-omni")]
    {
        sc_mods.push("omni");
        omni::register(m)?;
    }
    #[cfg(feature = "smartcore-hap")]
    {
        sc_mods.push("hap");
        hap::register(m)?;
    }
    #[cfg(feature = "smartcore-matter")]
    {
        sc_mods.push("matter");
        matter::register(m)?;
    }
    #[cfg(feature = "smartcore-gemini")]
    {
        sc_mods.push("gemini");
        gemini::register(m)?;
    }
    build_info.set_item("smartcore_modules", PyList::new_bound(m.py(), sc_mods))?;
    m.add("CORE_BUILD_INFO", build_info)?;
    catalog::register(m)?;
    ble::register(m)?;
    protocols::register(m)?;
    media_energy::register(m)?;
    stream_codecs::register(m)?;
    esphome_api::register(m)?;
    hasslife::register(m)?;
    Ok(())
}
