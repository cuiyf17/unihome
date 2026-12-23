# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_all_platforms_and_esphome_v0102' == '__init__' else _il.import_module('.test_all_platforms_and_esphome_v0102', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

@pytest.mark.asyncio
async def test_bridged_dedup_room_adoption_migration_and_cache_hit_latency_filter() -> None:
    from typing import Any
    from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
    from custom_components.unihome.core import latency_store
    from custom_components.unihome.ecosystems.appliances import collect_bridged_ha_devices
    from custom_components.unihome.runtime import UniHomeRuntime
    from unihome.core.bus import EventBus
    from unihome.core.types import DeviceInfo, PropKey
    from unihome.platforms.zhonghong import ZhongHongConfig, ZhongHongTransport
    from unihome.router import RouterConfig, TransportRouter

    # 1. Bridged cloud home_connect emits None p50_ms + cloud badge when undeduplicated
    uh_entries: list[object] = []
    hass = SimpleNamespace(
        config_entries=SimpleNamespace(
            async_entries=lambda dom: (
                [SimpleNamespace(entry_id="hc_e1", disabled_by=None, source="user")]
                if dom == "home_connect"
                else (uh_entries if dom == "unihome" else [])
            )
        ),
        states=SimpleNamespace(get=lambda _eid: SimpleNamespace(state="run", attributes={})),
        data={},
    )
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    area_reg = ar.async_get(hass)
    area_reg.areas["kitchen"] = SimpleNamespace(id="kitchen", name="厨房")
    dev_reg.devices["tri_dev"] = SimpleNamespace(
        id="tri_dev",
        config_entries={"other"},
        connections={("mac", "00:11:22:33:44:55", "extra")},
        identifiers={("matter", "node_1", "sub_1")},
        name_by_user=None,
        name="3-tuple Device",
        model="Matter",
        manufacturer="Other",
        area_id=None,
        disabled_by=None,
    )
    dev_reg.devices["hc_dev_1"] = SimpleNamespace(
        id="hc_dev_1",
        config_entries={"hc_e1"},
        connections=set(),
        identifiers={("home_connect", "294050535841001629")},
        name_by_user=None,
        name="洗碗机",
        model="SJS4HMB99C",
        manufacturer="Bosch",
        sw_version="",
        area_id="kitchen",
        disabled_by=None,
    )
    bridged = collect_bridged_ha_devices(hass, [])
    assert len(bridged) == 1
    assert bridged[0]["p50_ms"] is None and bridged[0]["p95_ms"] is None
    assert bridged[0]["local"] is False and bridged[0]["badge"]["locality"] == "cloud"

    # 2. Native MAC-keyed row with VIB/ha_id/name deduplicates HA home_connect and backfills room
    native_row = {
        "did": "homeconnect:c8:d7:78:ec:81:ef",
        "name": "Bosch SJS4HMB99C",
        "model": "bosch.dishwasher.hc",
        "room": "",
    }
    assert collect_bridged_ha_devices(hass, [native_row]) == []
    assert native_row["room"] == "厨房"

    # 3. Runtime in-place migration moves legacy MAC-keyed device + entity UIDs and inherits area_id
    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt.hass = hass
    rt.entry = SimpleNamespace(entry_id="uh_e1")
    rt.hub = SimpleNamespace(devices={"homeconnect:294050535841001629": object()}, device=lambda _d: None)
    rt.excluded = set()
    rt._did_to_dev_id = None
    rt._reg_idx_src = None
    rt._reg_idx_fp = None
    rt.manager = None
    rt.product_name = lambda _m: None

    updated_devs: list[tuple[str, dict[str, Any]]] = []
    updated_ents: list[tuple[str, dict[str, Any]]] = []
    legacy_dev = SimpleNamespace(
        id="uh_legacy_dev",
        identifiers={("unihome", "homeconnect:c8:d7:78:ec:81:ef")},
        config_entries={"uh_e1"},
        name="Bosch SJS4HMB99C",
        name_by_user=None,
        model="bosch.dishwasher.hc",
        area_id=None,
        via_device_id=None,
    )
    dev_reg.devices["triple_dev"] = SimpleNamespace(
        id="triple_dev",
        config_entries=set(),
        connections={("mac", "aa:bb:cc:dd:ee:ff", "extra")},
        identifiers={("other_dom", "x", "3tuple")},
        name_by_user=None,
        name="Other",
        model="Other",
        manufacturer="Other",
        sw_version="",
        area_id=None,
        disabled_by=None,
    )
    dev_reg.devices["uh_legacy_dev"] = legacy_dev
    ent_reg.entities["switch.bosch_kai_guan"] = SimpleNamespace(
        entity_id="switch.bosch_kai_guan",
        device_id="uh_legacy_dev",
        domain="switch",
        platform="unihome",
        unique_id="homeconnect:c8:d7:78:ec:81:ef_switch_2_1",
        disabled_by=None,
    )

    def _upd_dev(dev_id: str, **kw: Any) -> Any:
        d = dev_reg.devices[dev_id]
        updated_devs.append((dev_id, kw))
        if "new_identifiers" in kw:
            d.identifiers = set(kw["new_identifiers"])
        if "area_id" in kw:
            d.area_id = kw["area_id"]
        if "name_by_user" in kw:
            d.name_by_user = kw["name_by_user"]
        return d

    def _get_or_create(**kw: Any) -> Any:
        idents = kw.get("identifiers") or set()
        for d in dev_reg.devices.values():
            if set(getattr(d, "identifiers", ())) & set(idents):
                return d
        return legacy_dev

    dev_reg.async_update_device = _upd_dev
    dev_reg.async_get_or_create = _get_or_create
    ent_reg.async_update_entity = lambda eid, **kw: updated_ents.append((eid, kw))
    orig_entries_for_device = er.async_entries_for_device
    er.async_entries_for_device = lambda reg, did, **_kw: [
        e for e in (getattr(reg, "entities", None) or {}).values() if getattr(e, "device_id", None) == did
    ]

    info = DeviceInfo(
        did="homeconnect:294050535841001629",
        model="bosch.dishwasher.sjs4hmb99c",
        name="Bosch SJS4HMB99C",
        mac="c8:d7:78:ec:81:ef",
        ip="192.0.2.244",
        protocol="homeconnect",
        extra={"manufacturer": "Bosch", "ha_id": "294050535841001629", "vib": "SJS4HMB99C"},
    )
    try:
        res_dev = rt.async_register_device(info)
    finally:
        er.async_entries_for_device = orig_entries_for_device
    assert res_dev.area_id == "kitchen"
    assert ("switch.bosch_kai_guan", {"new_unique_id": "homeconnect:294050535841001629_switch_2_1"}) in updated_ents
    assert any("new_identifiers" in kw for _, kw in updated_devs)

    # 4. In-memory get_props cache hits never overwrite transport RTT with 0.01ms in TransportRouter
    bus = EventBus()
    zh = ZhongHongTransport(bus, ZhongHongConfig(host="192.0.2.251"), units=[(1, 1, "Dining AC")])
    zh._started = True
    zh.client.connected = True
    zh.health.connected = True
    zh.health.rtt_ms_ewma = 0.65
    zh_did = next(iter(zh._by_did))
    zh._units[(1, 1)].values[(2, 1)] = True
    router = TransportRouter([zh], bus, config=RouterConfig(min_samples=1, hedge_reads=False, explore_every=0))
    got = await router.get_props([PropKey(zh_did, 2, 1)])
    assert got[0].value is True
    snap = router.snapshot([zh_did])[zh_did]
    assert snap["p50_ms"] == pytest.approx(0.65)
    assert latency_store._reject_stale_path_seed("miio_lan#2", zh_did, 0.02) is True
    assert latency_store._reject_stale_path_seed("xiaomihub@link-unix", "d1", 0.2) is False
