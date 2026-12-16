use catalog_engine::{extract_entity_slot_specs, CachedCatalog, DEFAULT_CACHE_MAX_BYTES};
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict, PyList};
use std::sync::OnceLock;

static EMBEDDED_CATALOG: &[u8] = include_bytes!(concat!(env!("OUT_DIR"), "/unihome_catalog.uhcb"));
static GLOBAL_CATALOG: OnceLock<CachedCatalog> = OnceLock::new();

fn global_catalog() -> PyResult<&'static CachedCatalog> {
    if let Some(c) = GLOBAL_CATALOG.get() {
        return Ok(c);
    }
    let cat = CachedCatalog::with_limits(EMBEDDED_CATALOG, 64, DEFAULT_CACHE_MAX_BYTES)
        .map_err(|e| PyRuntimeError::new_err(format!("failed to load rodata catalog: {e}")))?;
    let _ = GLOBAL_CATALOG.set(cat);
    Ok(GLOBAL_CATALOG.get().expect("catalog initialized"))
}

#[pyclass]
pub struct CatalogEngine;

#[pymethods]
impl CatalogEngine {
    #[new]
    pub fn new() -> PyResult<Self> {
        let _ = global_catalog()?;
        Ok(Self)
    }

    pub fn get_json_bytes<'py>(&self, py: Python<'py>, key: &str) -> PyResult<Option<Bound<'py, PyBytes>>> {
        let cat = global_catalog()?;
        let res = cat
            .get_json_arc(key)
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
        Ok(res.map(|arc| PyBytes::new_bound(py, &arc)))
    }

    pub fn get_model_urn(&self, _py: Python<'_>, model: &str) -> PyResult<Option<String>> {
        let cat = global_catalog()?;
        let key = format!("urn:{model}");
        let res = cat
            .get_json_arc(&key)
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
        match res {
            Some(bytes) => {
                let s = String::from_utf8(bytes.to_vec())
                    .map_err(|e| PyValueError::new_err(e.to_string()))?;
                Ok(Some(s))
            }
            None => Ok(None),
        }
    }

    pub fn get_miio_entry_bytes<'py>(
        &self,
        py: Python<'py>,
        model_lower: &str,
    ) -> PyResult<Option<Bound<'py, PyBytes>>> {
        self.get_json_bytes(py, &format!("miio:{model_lower}"))
    }

    pub fn get_spec_patch_bytes<'py>(
        &self,
        py: Python<'py>,
        urn: &str,
    ) -> PyResult<Option<Bound<'py, PyBytes>>> {
        self.get_json_bytes(py, &format!("patch:{urn}"))
    }

    pub fn get_product_name_bytes<'py>(
        &self,
        py: Python<'py>,
        model: &str,
    ) -> PyResult<Option<Bound<'py, PyBytes>>> {
        self.get_json_bytes(py, &format!("pname:{model}"))
    }

    pub fn get_customizes_model_bytes<'py>(
        &self,
        py: Python<'py>,
        model_lower: &str,
    ) -> PyResult<Option<Bound<'py, PyBytes>>> {
        self.get_json_bytes(py, &format!("cust_model:{model_lower}"))
    }

    pub fn get_customizes_entities_bytes<'py>(
        &self,
        py: Python<'py>,
        model_lower: &str,
    ) -> PyResult<Option<Bound<'py, PyBytes>>> {
        self.get_json_bytes(py, &format!("cust_ent:{model_lower}"))
    }

    pub fn get_customizes_globs_bytes<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyBytes>>> {
        self.get_json_bytes(py, "__meta__:cust_globs")
    }

    pub fn get_customizes_known_models_bytes<'py>(
        &self,
        py: Python<'py>,
    ) -> PyResult<Option<Bound<'py, PyBytes>>> {
        self.get_json_bytes(py, "__meta__:cust_known_models")
    }

    pub fn lookup_xg3<'py>(
        &self,
        py: Python<'py>,
        key: &str,
        is_int: bool,
    ) -> PyResult<Option<(usize, usize, Bound<'py, PyBytes>)>> {
        if key.is_empty() {
            return Ok(None);
        }
        let cat = global_catalog()?;
        let pair_arc = if is_int {
            cat.get_json_arc(&format!("xg3_int:{key}"))
                .map_err(|e| PyRuntimeError::new_err(e.to_string()))?
        } else {
            let exact = cat
                .get_json_arc(&format!("xg3_exact:{key}"))
                .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
            if exact.is_some() {
                exact
            } else {
                cat.get_json_arc(&format!("xg3_low:{}", key.to_ascii_lowercase()))
                    .map_err(|e| PyRuntimeError::new_err(e.to_string()))?
            }
        };
        let Some(pair_bytes) = pair_arc else {
            return Ok(None);
        };
        let Ok(s) = std::str::from_utf8(&pair_bytes) else {
            return Ok(None);
        };
        let trimmed = s.trim().trim_start_matches('[').trim_end_matches(']');
        let Some((p_str, m_str)) = trimmed.split_once(',') else {
            return Ok(None);
        };
        let (Ok(pidx), Ok(midx)) = (p_str.trim().parse::<usize>(), m_str.trim().parse::<usize>()) else {
            return Ok(None);
        };
        let prof_arc = cat
            .get_json_arc(&format!("xg3_prof:{pidx}"))
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
        Ok(prof_arc.map(|arc| (pidx, midx, PyBytes::new_bound(py, &arc))))
    }

    pub fn get_xg3_profile_bytes<'py>(
        &self,
        py: Python<'py>,
        prof_idx: usize,
    ) -> PyResult<Option<Bound<'py, PyBytes>>> {
        self.get_json_bytes(py, &format!("xg3_prof:{prof_idx}"))
    }

    pub fn get_xg3_default<'py>(
        &self,
        py: Python<'py>,
        kind: &str,
    ) -> PyResult<Option<(usize, Bound<'py, PyBytes>)>> {
        if kind.is_empty() {
            return Ok(None);
        }
        let cat = global_catalog()?;
        let Some(idx_arc) = cat
            .get_json_arc(&format!("xg3_default:{kind}"))
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))?
        else {
            return Ok(None);
        };
        let Ok(s) = std::str::from_utf8(&idx_arc) else {
            return Ok(None);
        };
        let Ok(pidx) = s.trim().parse::<usize>() else {
            return Ok(None);
        };
        let prof_arc = cat
            .get_json_arc(&format!("xg3_prof:{pidx}"))
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
        Ok(prof_arc.map(|arc| (pidx, PyBytes::new_bound(py, &arc))))
    }

    #[pyo3(signature = (kind = None))]
    pub fn get_xg3_models_bytes<'py>(
        &self,
        py: Python<'py>,
        kind: Option<&str>,
    ) -> PyResult<Option<Bound<'py, PyBytes>>> {
        match kind {
            Some(k) if !k.is_empty() => self.get_json_bytes(py, &format!("xg3_models:{k}")),
            _ => self.get_json_bytes(py, "__meta__:xg3_models"),
        }
    }

    pub fn get_xg3_meta_bytes<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyBytes>>> {
        self.get_json_bytes(py, "__meta__:xg3_meta")
    }

    pub fn get_xg3_count(&self) -> PyResult<usize> {
        let cat = global_catalog()?;
        let Some(arc) = cat
            .get_json_arc("__meta__:xg3_count")
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))?
        else {
            return Ok(0);
        };
        Ok(std::str::from_utf8(&arc)
            .ok()
            .and_then(|s| s.trim().parse::<usize>().ok())
            .unwrap_or(0))
    }

    pub fn get_manifest_bytes<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyBytes>>> {
        self.get_json_bytes(py, "__meta__:manifest")
    }

    pub fn extract_entity_slots<'py>(&self, py: Python<'py>, spec_json: &[u8]) -> PyResult<Bound<'py, PyList>> {
        let slots = if spec_json.len() >= 4096 {
            py.allow_threads(|| extract_entity_slot_specs(spec_json))
        } else {
            extract_entity_slot_specs(spec_json)
        }
        .map_err(|e| PyValueError::new_err(e.to_string()))?;
        let out = PyList::empty_bound(py);
        for s in slots {
            out.append((s.siid, s.piid, s.prop_name, s.format, s.access_mask))?;
        }
        Ok(out)
    }

    pub fn clear_cache(&self) -> PyResult<()> {
        global_catalog()?.clear_cache();
        Ok(())
    }

    pub fn stats<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let st = global_catalog()?.stats();
        let d = PyDict::new_bound(py);
        d.set_item("rodata_embedded", true)?;
        d.set_item("total_entries", st.total_entries)?;
        d.set_item("rodata_bytes", st.rodata_bytes)?;
        d.set_item("cache_hits", st.cache_hits)?;
        d.set_item("cache_misses", st.cache_misses)?;
        d.set_item("cached_entries", st.cached_entries)?;
        d.set_item("cache_maxsize", st.cache_maxsize)?;
        d.set_item("cached_bytes", st.cached_bytes)?;
        d.set_item("entry_cached_bytes", st.entry_cached_bytes)?;
        d.set_item("block_cached_entries", st.block_cached_entries)?;
        d.set_item("block_cached_bytes", st.block_cached_bytes)?;
        d.set_item("block_allocated_bytes", st.block_allocated_bytes)?;
        d.set_item("cache_max_bytes", st.cache_max_bytes)?;
        let total = st.cache_hits + st.cache_misses;
        let hit_pct = if total > 0 {
            ((st.cache_hits as f64) * 1000.0 / (total as f64)).round() / 10.0
        } else {
            0.0
        };
        d.set_item("hit_rate_pct", hit_pct)?;
        Ok(d)
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<CatalogEngine>()?;
    Ok(())
}
