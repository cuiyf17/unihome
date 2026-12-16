use std::collections::HashSet;

use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::PyDict;
use smartcore_gemini::{GeminiConfig, GeminiEngine as InnerGeminiEngine};

use crate::omni::OmniSwitchboard;

#[pyclass]
pub struct GeminiEngine {
    inner: InnerGeminiEngine,
}

#[pymethods]
impl GeminiEngine {
    #[new]
    #[pyo3(signature = (config_json, switchboard))]
    pub fn new(py: Python<'_>, config_json: &str, switchboard: &OmniSwitchboard) -> PyResult<Self> {
        let cfg: GeminiConfig = if config_json.trim().is_empty() || config_json.trim() == "{}" {
            GeminiConfig::default()
        } else {
            serde_json::from_str(config_json)
                .map_err(|e| PyValueError::new_err(format!("invalid GeminiConfig JSON: {e}")))?
        };
        let sb_inner = switchboard.inner.clone();
        let sb_rt = switchboard.runtime.clone();
        let inner = py
            .allow_threads(|| InnerGeminiEngine::new(cfg, sb_inner, sb_rt))
            .map_err(|e| PyRuntimeError::new_err(format!("GeminiEngine init failed: {e}")))?;
        Ok(Self { inner })
    }

    pub fn start(&self, py: Python<'_>) -> PyResult<()> {
        py.allow_threads(|| self.inner.start())
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }

    pub fn stop(&self, py: Python<'_>) {
        py.allow_threads(|| self.inner.stop());
    }

    pub fn sync_graph(&self, py: Python<'_>) -> usize {
        py.allow_threads(|| self.inner.sync_graph())
    }

    pub fn update_config_json(&self, py: Python<'_>, config_json: &str) -> PyResult<()> {
        let cfg: GeminiConfig = serde_json::from_str(config_json)
            .map_err(|e| PyValueError::new_err(format!("invalid GeminiConfig JSON: {e}")))?;
        py.allow_threads(|| self.inner.update_config(cfg));
        Ok(())
    }

    #[pyo3(signature = (max_chars=24000, exposed_entities=None))]
    pub fn compile_compact_context<'py>(
        &self,
        py: Python<'py>,
        max_chars: usize,
        exposed_entities: Option<Vec<String>>,
    ) -> PyResult<Bound<'py, PyDict>> {
        let rep = py.allow_threads(|| {
            let set: Option<HashSet<String>> = exposed_entities.map(|v| v.into_iter().collect());
            self.inner
                .graph()
                .compile_compact_context(max_chars, set.as_ref())
        });
        let d = PyDict::new_bound(py);
        d.set_item("text", rep.text)?;
        d.set_item("entity_count", rep.entity_count)?;
        d.set_item("device_count", rep.entity_count)?;
        d.set_item("total_entities", rep.total_entities)?;
        d.set_item("truncated", rep.truncated)?;
        d.set_item("char_count", rep.char_count)?;
        d.set_item("token_estimate_compact", rep.token_estimate_compact)?;
        d.set_item("token_estimate_verbose_baseline", rep.token_estimate_verbose_baseline)?;
        d.set_item("compression_pct", rep.compression_pct)?;
        Ok(d)
    }

    #[pyo3(signature = (text, lang="zh", skip_llm=false))]
    pub fn process_command_json(
        &self,
        py: Python<'_>,
        text: &str,
        lang: &str,
        skip_llm: bool,
    ) -> PyResult<String> {
        let outcome = py
            .allow_threads(|| self.inner.process_command(text, lang, skip_llm))
            .map_err(|e| PyRuntimeError::new_err(format!("Gemini command failed: {e}")))?;
        serde_json::to_string(&outcome).map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }

    pub fn list_delayed_actions_json(&self, py: Python<'_>) -> PyResult<String> {
        let items = py.allow_threads(|| self.inner.list_delayed_actions());
        serde_json::to_string(&items).map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }

    pub fn drain_delayed_actions_json(&self, py: Python<'_>) -> PyResult<String> {
        let items = py.allow_threads(|| self.inner.drain_delayed_actions());
        serde_json::to_string(&items).map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }

    pub fn metrics<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let (m, active_delayed) =
            py.allow_threads(|| (self.inner.metrics(), self.inner.pending_delayed_count()));
        let d = PyDict::new_bound(py);
        d.set_item("fast_hits", m.fast_hits)?;
        d.set_item("fast_misses", m.fast_misses)?;
        d.set_item("llm_calls", m.llm_calls)?;
        d.set_item("llm_errors", m.llm_errors)?;
        d.set_item("avg_fast_us", m.avg_fast_us)?;
        d.set_item("avg_llm_ms", m.avg_llm_ms)?;
        d.set_item("tokens_saved_est", m.tokens_saved_est)?;
        d.set_item("last_compression_pct", m.last_compression_pct)?;
        d.set_item("graph_devices", m.graph_devices)?;
        d.set_item("active_delayed_actions", active_delayed)?;
        Ok(d)
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<GeminiEngine>()?;
    Ok(())
}
