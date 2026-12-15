use catalog_engine::CatalogBuilder;
use flate2::read::GzDecoder;
use serde_json::{Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::env;
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};

fn read_json_auto(path: &Path) -> Value {
    let raw = fs::read(path).unwrap_or_else(|e| panic!("failed to read {}: {e}", path.display()));
    if path.extension().and_then(|s| s.to_str()) == Some("gz") {
        let mut dec = GzDecoder::new(&raw[..]);
        let mut out = Vec::new();
        dec.read_to_end(&mut out)
            .unwrap_or_else(|e| panic!("failed to gunzip {}: {e}", path.display()));
        serde_json::from_slice(&out)
            .unwrap_or_else(|e| panic!("invalid JSON in {}: {e}", path.display()))
    } else {
        serde_json::from_slice(&raw)
            .unwrap_or_else(|e| panic!("invalid JSON in {}: {e}", path.display()))
    }
}

fn has_glob(pat: &str) -> bool {
    pat.contains('*') || pat.contains('?') || pat.contains('[')
}

fn main() {
    let manifest_dir = PathBuf::from(env::var("CARGO_MANIFEST_DIR").unwrap());
    let repo_root = manifest_dir.parent().unwrap().parent().unwrap();
    let data_dir = repo_root.join("unihome/core/customizes/data");
    let xg3_path = repo_root.join("unihome/transports/gateway_root/converters/data/xg3_devices.json.gz");

    let sources = [
        data_dir.join("miot_models.json.gz"),
        data_dir.join("miot_customizes.json"),
        data_dir.join("miio2miot.json"),
        data_dir.join("spec_patches.json"),
        data_dir.join("product_names.json.gz"),
        xg3_path.clone(),
    ];
    for p in &sources {
        println!("cargo:rerun-if-changed={}", p.display());
    }

    let mut builder = CatalogBuilder::new();
    let mut urn_count = 0usize;
    let mut miio_count = 0usize;
    let mut patch_count = 0usize;
    let mut pname_count = 0usize;
    let mut cust_model_count = 0usize;
    let mut cust_ent_count = 0usize;

    // 1. miot_models.json.gz -> urn:<model>
    let miot_doc = read_json_auto(&sources[0]);
    let mut urn_models: BTreeMap<String, String> = BTreeMap::new();
    if let Some(m) = miot_doc.get("models").and_then(|v| v.as_object()) {
        for (model, val) in m {
            if let Some(s) = val.as_str() {
                urn_models.insert(model.clone(), s.to_string());
            }
        }
    }
    let pfx = miot_doc
        .get("p")
        .and_then(|v| v.as_str())
        .unwrap_or("urn:miot-spec-v2:device:");
    if let Some(tmap) = miot_doc.get("t").and_then(|v| v.as_object()) {
        for (dt, bucket) in tmap {
            let Some(bmap) = bucket.as_object() else { continue };
            for (model, val) in bmap {
                let Some(vstr) = val.as_str() else { continue };
                let urn = if let Some(rest) = vstr.strip_prefix('@') {
                    format!("{pfx}{dt}:{rest}")
                } else {
                    let parts: Vec<&str> = model.split('.').collect();
                    let stem = if parts.len() >= 2 {
                        format!("{}-{}", parts[0], parts[parts.len() - 1])
                    } else {
                        model.clone()
                    };
                    format!("{pfx}{dt}:{stem}:{vstr}")
                };
                urn_models.insert(model.clone(), urn);
            }
        }
    }
    if let Some(omap) = miot_doc.get("o").and_then(|v| v.as_object()) {
        for (model, val) in omap {
            if let Some(s) = val.as_str() {
                urn_models.insert(model.clone(), s.to_string());
            }
        }
    }
    for (model, urn) in &urn_models {
        builder.insert_bytes(&format!("urn:{model}"), serde_json::to_vec(urn).unwrap().as_slice());
        urn_count += 1;
    }
    if let Some(meta) = miot_doc.get("meta") {
        builder.insert_json("__meta__:miot_models_meta", meta).unwrap();
    }
    builder.insert_json("__meta__:miot_models_count", &urn_count).unwrap();

    // 2. miot_customizes.json -> cust_model:<exact>, cust_ent:<exact>, __meta__:cust_globs
    let cust_doc = read_json_auto(&sources[1]);
    let mut exact_models: BTreeMap<String, Vec<(String, Value)>> = BTreeMap::new();
    let mut exact_entities: BTreeMap<String, Vec<(String, Value)>> = BTreeMap::new();
    let mut glob_models: Map<String, Value> = Map::new();
    let mut glob_entities: Map<String, Value> = Map::new();
    let mut known_cust_models: BTreeSet<String> = BTreeSet::new();

    if let Some(models) = cust_doc.get("models").and_then(|v| v.as_object()) {
        for (k, v) in models {
            if has_glob(k) {
                glob_models.insert(k.clone(), v.clone());
            } else {
                known_cust_models.insert(k.clone());
                exact_models
                    .entry(k.to_ascii_lowercase())
                    .or_default()
                    .push((k.clone(), v.clone()));
            }
        }
    }
    for (lk, pairs) in exact_models {
        let mut obj = Map::new();
        for (orig_k, val) in pairs {
            obj.insert(orig_k, val);
        }
        builder.insert_json(&format!("cust_model:{lk}"), &Value::Object(obj)).unwrap();
        cust_model_count += 1;
    }
    if let Some(entities) = cust_doc.get("entities").and_then(|v| v.as_object()) {
        for (k, v) in entities {
            if has_glob(k) {
                glob_entities.insert(k.clone(), v.clone());
            } else {
                known_cust_models.insert(k.clone());
                exact_entities
                    .entry(k.to_ascii_lowercase())
                    .or_default()
                    .push((k.clone(), v.clone()));
            }
        }
    }
    for (lk, pairs) in exact_entities {
        let mut obj = Map::new();
        for (orig_k, val) in pairs {
            obj.insert(orig_k, val);
        }
        builder.insert_json(&format!("cust_ent:{lk}"), &Value::Object(obj)).unwrap();
        cust_ent_count += 1;
    }
    let globs_bundle = serde_json::json!({
        "models": Value::Object(glob_models),
        "entities": Value::Object(glob_entities),
        "global_converters": cust_doc.get("global_converters").cloned().unwrap_or_else(|| Value::Array(vec![])),
        "meta": cust_doc.get("meta").cloned().unwrap_or_else(|| Value::Object(Map::new())),
        "known_exact_count": known_cust_models.len(),
    });
    builder.insert_json("__meta__:cust_globs", &globs_bundle).unwrap();

    // 3. miio2miot.json -> miio:<model_lower>
    let miio_doc = read_json_auto(&sources[2]);
    if let Some(m) = miio_doc.get("models").and_then(|v| v.as_object()) {
        let mut by_low: BTreeMap<String, Vec<(String, Value)>> = BTreeMap::new();
        for (k, v) in m {
            by_low.entry(k.to_ascii_lowercase()).or_default().push((k.clone(), v.clone()));
        }
        for (lk, pairs) in by_low {
            let mut obj = Map::new();
            for (orig_k, val) in pairs {
                obj.insert(orig_k, val);
            }
            builder.insert_json(&format!("miio:{lk}"), &Value::Object(obj)).unwrap();
            miio_count += 1;
        }
    }

    // 4. spec_patches.json -> patch:<urn>
    let patch_doc = read_json_auto(&sources[3]);
    if let Some(patches) = patch_doc.get("patches").and_then(|v| v.as_object()) {
        for (urn, val) in patches {
            builder.insert_json(&format!("patch:{urn}"), val).unwrap();
            patch_count += 1;
        }
    }

    // 5. product_names.json.gz -> pname:<model> = {"zh": ..., "en": ...}
    let pname_doc = read_json_auto(&sources[4]);
    let is_v2 = pname_doc.get("v").and_then(|v| v.as_i64()) == Some(2);
    let mut zh_map: BTreeMap<String, String> = BTreeMap::new();
    let mut en_map: BTreeMap<String, String> = BTreeMap::new();
    let extract_lang = |src: Option<&Value>, dst: &mut BTreeMap<String, String>| {
        let Some(obj) = src.and_then(|v| v.as_object()) else { return };
        if is_v2 {
            for (prefix, group) in obj {
                let Some(gmap) = group.as_object() else { continue };
                for (sub, val) in gmap {
                    if let Some(s) = val.as_str().map(|x| x.trim()).filter(|x| !x.is_empty()) {
                        let model = if prefix.is_empty() {
                            sub.clone()
                        } else {
                            format!("{prefix}.{sub}")
                        };
                        dst.insert(model, s.to_string());
                    }
                }
            }
        } else {
            for (k, val) in obj {
                if let Some(s) = val.as_str().map(|x| x.trim()).filter(|x| !x.is_empty()) {
                    dst.insert(k.clone(), s.to_string());
                }
            }
        }
    };
    extract_lang(pname_doc.get("zh"), &mut zh_map);
    extract_lang(pname_doc.get("en"), &mut en_map);
    let all_pn_models: BTreeSet<String> = zh_map.keys().chain(en_map.keys()).cloned().collect();
    for model in all_pn_models {
        let mut entry = Map::new();
        if let Some(z) = zh_map.get(&model) {
            entry.insert("zh".to_string(), Value::String(z.clone()));
        }
        if let Some(e) = en_map.get(&model) {
            entry.insert("en".to_string(), Value::String(e.clone()));
        }
        builder.insert_json(&format!("pname:{model}"), &Value::Object(entry)).unwrap();
        pname_count += 1;
    }

    // 6. xg3_devices.json.gz -> xg3:<model> & __meta__:xg3_convs
    // v2 array shape: [kind_str, [[model, dt, brand, name, sku, [aliases...]], ...], [conv_indices...]]
    let xg3_doc = read_json_auto(&sources[5]);
    let mut xg3_count = 0usize;
    if let Some(convs) = xg3_doc.get("convs") {
        builder.insert_json("__meta__:xg3_convs", convs).unwrap();
    }
    if let Some(devs) = xg3_doc.get("devices").and_then(|v| v.as_array()) {
        for dev in devs {
            if let Some(model) = dev.get("model").and_then(|v| v.as_str()) {
                builder.insert_json(&format!("xg3:{model}"), dev).unwrap();
                xg3_count += 1;
            } else if let Some(arr) = dev.as_array() {
                let kind = arr.first().and_then(|v| v.as_str()).unwrap_or("");
                let conv_idxs = arr.get(2);
                if let Some(entries) = arr.get(1).and_then(|v| v.as_array()) {
                    for entry in entries {
                        let model = entry
                            .as_array()
                            .and_then(|a| a.first())
                            .and_then(|v| v.as_str())
                            .or_else(|| entry.get("model").and_then(|v| v.as_str()));
                        if let Some(m) = model.filter(|s| !s.is_empty()) {
                            let val = serde_json::json!({
                                "kind": kind,
                                "meta": entry,
                                "convs": conv_idxs,
                            });
                            builder.insert_json(&format!("xg3:{m}"), &val).unwrap();
                            xg3_count += 1;
                        }
                    }
                }
            }
        }
    }

    let manifest = serde_json::json!({
        "urn_count": urn_count,
        "miio_count": miio_count,
        "patch_count": patch_count,
        "pname_count": pname_count,
        "cust_model_count": cust_model_count,
        "cust_ent_count": cust_ent_count,
        "xg3_count": xg3_count,
    });
    builder.insert_json("__meta__:manifest", &manifest).unwrap();

    let out_dir = PathBuf::from(env::var("OUT_DIR").unwrap());
    let target = env::var("TARGET").unwrap_or_else(|_| "unknown".to_string());
    println!("cargo:rustc-env=UNIHOME_BUILD_TARGET={target}");
    let archive_bytes = builder.build_bytes().expect("failed to build UHCB catalog");
    fs::write(out_dir.join("unihome_catalog.uhcb"), archive_bytes)
        .expect("failed to write unihome_catalog.uhcb");
}
