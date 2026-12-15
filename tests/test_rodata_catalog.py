"""Verify ``.rodata`` CatalogEngine / SpecStore lookups match shipped JSON data with zero heap hydration."""

from __future__ import annotations

from unihome.core.customizes import catalog, miio2miot, product_names, spec_patch
from unihome.core.spec_store import get_spec_store


def test_rodata_spec_store_serves_without_hydrating_python_dicts() -> None:
    catalog.clear_market_index_cache()
    miio2miot.clear_cache()
    product_names._load_product_names_cached.cache_clear()

    store = get_spec_store()
    st = store.stats()
    assert st["rodata_embedded"] is True
    assert st["total_entries"] > 10000

    # Sample lookups match without inflating full gzip/JSON dicts.
    urn = catalog.bundled_model_urn("yeelink.light.ceiling1")
    assert urn and urn.startswith("urn:miot-spec-v2:device:")
    assert catalog.load_market_index.cache_info().currsize == 0

    summary = catalog.market_catalog_summary()
    assert summary["model_count"] > 10000
    assert catalog.load_market_index.cache_info().currsize == 0

    assert miio2miot.is_unsupported_legacy("090615.switch.switch01") is True
    m_rule = miio2miot.for_model("chuangmi.plug.hmi205")
    assert m_rule is not None and len(m_rule.rules) > 0
    assert miio2miot._data.cache_info().currsize == 0

    pname = product_names.product_name("yeelink.light.ceiling1", lang="zh")
    assert isinstance(pname, str) and len(pname) > 0
    assert product_names._load_product_names_cached.cache_info().currsize == 0

    lazy_patches = spec_patch.load_patches(shipped=True, lazy_shipped=True)
    assert len(lazy_patches) > 100
    assert len(lazy_patches.patches) == 0

    # Extract entity slots directly via Rust SpecStore.
    slots = store.extract_entity_slots({
        "type": urn,
        "services": [
            {"iid": 2, "properties": [{"iid": 1, "type": "urn:miot-spec-v2:property:on:00000006:a:1", "format": "bool", "access": ["read", "write", "notify"]}]}
        ],
    })
    assert slots == [(2, 1, "on", "bool", 7)]
