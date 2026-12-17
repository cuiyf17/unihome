"""Regression tests for S10a unihome/core audit findings."""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from unihome.core import bus as topics
from unihome.core import hub as hub_mod
from unihome.core.bus import EventBus
from unihome.core.customizes import apply as cust_apply
from unihome.core.customizes import converters, miio2miot, remote_catalog, store as cust_store
from unihome.core.entities import Platform
from unihome.core.spec import SpecLoader, parse_spec
from unihome.core.spec_store import is_rodata_available
from unihome.core.types import DeviceInfo, PropKey, PropValue, TransportKind


class _DummyRouter:
    def __init__(self, res: list[PropValue] | None = None) -> None:
        self._res = res or []

    async def set_props(self, pvs: list[PropValue]) -> list[PropValue]:
        return [
            PropValue(key=pv.key, value=pv.value, code=0, ts=pv.ts, source=TransportKind.MIIO_LAN)
            for pv in pvs
        ]


async def test_hub_on_prop_preserves_unconfirmed_writes_on_stale_or_dropped_events() -> None:
    bus = EventBus()
    h = hub_mod.Hub(bus=bus, router=_DummyRouter())
    h.start()
    try:
        h.merge_devices(
            TransportKind.MIIO_LAN,
            [DeviceInfo(did="d1", model="fake.light.v1", name="L1", ip="192.0.2.2", token="t")],
        )
        spec = parse_spec({
            "type": "urn:miot-spec-v2:device:light:0000A001:fake-v1:1",
            "services": [
                {
                    "iid": 2,
                    "type": "urn:miot-spec-v2:service:light:00007802:fake-v1:1",
                    "properties": [
                        {
                            "iid": 1,
                            "type": "urn:miot-spec-v2:property:on:00000006:fake-v1:1",
                            "format": "bool",
                            "access": ["read", "write", "notify"],
                        }
                    ],
                }
            ],
        })
        h.set_spec("d1", spec)
        k = PropKey("d1", 2, 1)
        await h.set_props("d1", {(2, 1): True})
        cur = h.cached(k)
        assert cur is not None and cur.value is True
        assert k in h._unconfirmed_writes

        # Stale out-of-order push must be discarded and NOT clear _unconfirmed_writes.
        bus.publish(topics.PROP, PropValue(key=k, value=False, code=0, ts=cur.ts - 10.0, source=TransportKind.CLOUD_HTTP))
        assert h.cached(k) is not None and h.cached(k).value is True
        assert k in h._unconfirmed_writes

        # BLE virtual prop (2, 1) with non-bool numeric value for a bool property is dropped and
        # must NOT clear _unconfirmed_writes if tracked on that key.
        spec_ble = parse_spec({
            "type": "urn:miot-spec-v2:device:sensor:0000A001:fake-ble:1",
            "services": [
                {
                    "iid": 2,
                    "type": "urn:miot-spec-v2:service:switch:0000780C:fake-ble:1",
                    "properties": [
                        {
                            "iid": 1,
                            "type": "urn:miot-spec-v2:property:on:00000006:fake-ble:1",
                            "format": "bool",
                            "access": ["read", "notify"],
                        }
                    ],
                }
            ],
        })
        h.merge_devices(TransportKind.BLE, [DeviceInfo(did="d2", model="fake.ble.v1", name="B1")])
        h.set_spec("d2", spec_ble)
        k2 = PropKey("d2", 2, 1)
        h._unconfirmed_writes[k2] = (time.monotonic(), True)
        bus.publish(topics.PROP, PropValue(key=k2, value=99, code=0, ts=time.monotonic(), source=TransportKind.BLE))
        assert k2 in h._unconfirmed_writes

        # Newer push clears _unconfirmed_writes on d1.
        bus.publish(topics.PROP, PropValue(key=k, value=True, code=0, ts=cur.ts + 1.0, source=TransportKind.MIIO_LAN))
        assert k not in h._unconfirmed_writes
    finally:
        h.stop()


def test_hub_merge_one_rec_protects_none_urn_and_writable() -> None:
    h = hub_mod.Hub(EventBus(), _DummyRouter())  # type: ignore[arg-type]
    h.merge_devices(
        TransportKind.CLOUD_HTTP,
        [
            DeviceInfo(
                did="d1",
                model="fake.light.v1",
                name="Lamp",
                urn="urn:miot-spec-v2:device:light:0000A001:high:1",
                extra={"pdid": 123, "urn": "urn:miot-spec-v2:device:light:0000A001:high:1", "writable": True},
            )
        ],
    )
    # Lower-rank BLE observer sighting with None pdid, stale urn, and writable=False
    h.merge_devices(
        TransportKind.BLE,
        [
            DeviceInfo(
                did="d1",
                model="fake.light.v1",
                name="Lamp",
                urn="urn:miot-spec-v2:device:light:0000A001:low:1",
                extra={
                    "pdid": None,
                    "urn": "urn:miot-spec-v2:device:light:0000A001:low:1",
                    "writable": False,
                    "rssi": -65,
                },
            )
        ],
    )
    info = h.device("d1")
    assert info is not None
    assert info.urn == "urn:miot-spec-v2:device:light:0000A001:high:1"
    assert info.extra["pdid"] == 123
    assert info.extra["urn"] == "urn:miot-spec-v2:device:light:0000A001:high:1"
    assert info.extra["writable"] is True
    assert info.extra["rssi"] == -65


async def test_hub_ensure_spec_done_callback_checks_task_identity() -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    class _SlowSpecs:
        async def resolve(self, urn: str | None, model: str | None) -> Any:
            nonlocal calls
            calls += 1
            if calls == 1:
                entered.set()
                await release.wait()
            return parse_spec({"type": urn or "urn:miot-spec-v2:device:light:0000A001:a:1", "services": []})

    h = hub_mod.Hub(EventBus(), _DummyRouter(), spec_loader=_SlowSpecs())  # type: ignore[arg-type]
    h.merge_devices(TransportKind.MIIO_LAN, [DeviceInfo(did="d1", model="a.b.c", urn="urn:miot-spec-v2:device:light:0000A001:a:1")])
    t1 = asyncio.create_task(h.ensure_spec("d1"))
    await asyncio.wait_for(entered.wait(), timeout=2.0)

    # forget_device cancels t1, then immediately re-discover/re-ensure before t1 finishes cancelling.
    h.forget_device("d1", keep_device=True)
    t2 = asyncio.create_task(h.ensure_spec("d1"))
    await asyncio.sleep(0)
    t2_task = h._spec_tasks.get("d1")
    assert t2_task is not None

    release.set()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(t1, timeout=2.0)
    await asyncio.sleep(0)
    # t1's cleanup must not have popped t2 from _spec_tasks (and t2 finishes cleanly).
    assert h.device("d1") is not None
    spec = await asyncio.wait_for(t2, timeout=2.0)
    assert spec is not None


async def test_spec_loader_index_utime_persists_across_new_loader(tmp_path: Path) -> None:
    fetches = 0

    class _Fetcher:
        async def fetch_instance(self, urn: str) -> dict[str, Any]:
            return {"type": urn, "services": []}

        async def fetch_index(self) -> list[dict[str, Any]]:
            nonlocal fetches
            fetches += 1
            return [{"model": "acme.light.v1", "type": "urn:miot-spec-v2:device:light:0000A001:acme-v1:1", "status": "released"}]

    idx_path = tmp_path / "index.json"
    idx_path.write_text(
        json.dumps({"fetched_at": 1.0, "models": {"acme.light.v1": "urn:miot-spec-v2:device:light:0000A001:acme-v1:1"}}),
        encoding="utf-8",
    )

    loader1 = SpecLoader(_Fetcher(), tmp_path, index_ttl=60.0)
    await loader1._ensure_index()
    assert fetches == 1

    loader2 = SpecLoader(_Fetcher(), tmp_path, index_ttl=60.0)
    await loader2._ensure_index()
    assert fetches == 1
    assert loader2._model_urn["acme.light.v1"] == "urn:miot-spec-v2:device:light:0000A001:acme-v1:1"


async def test_spec_loader_nonblocking_customizes_and_dynamic_miot_type_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    custom_file = tmp_path / "miot_customizes.json"
    custom_file.write_text(json.dumps({"models": {}, "entities": {}}), encoding="utf-8")
    monkeypatch.setattr(cust_store, "DATA_FILE", custom_file)
    cust_store.clear_shipped_cache()

    urn1 = "urn:miot-spec-v2:device:light:0000A001:acme-v1:1"
    urn2 = "urn:miot-spec-v2:device:switch:0000A003:acme-v2:2"
    loader = SpecLoader(None)
    s1 = loader.add({"type": urn1, "services": []}, model="acme.dev.v1")
    s2 = loader.add({"type": urn2, "services": []})

    calls_threads: list[int] = []
    from unihome.core import spec as spec_mod

    real_hint = spec_mod._hint_miot_type
    loop_tid = threading.get_ident()

    def _spy_hint(model: str | None) -> str | None:
        calls_threads.append(threading.get_ident())
        return real_hint(model)

    monkeypatch.setattr(spec_mod, "_hint_miot_type", _spy_hint)
    try:
        got_first = await loader.resolve(s1.type, "acme.dev.v1")
        assert got_first is s1
        assert calls_threads and calls_threads[0] != loop_tid

        cust_store.set_user_customizes({"acme.dev.v1": {"miot_type": urn2}})
        assert await loader.urn_for_model("acme.dev.v1") == urn2
        assert await loader.get_by_model("acme.dev.v1") is s2
        assert await loader.resolve(s1.type, "acme.dev.v1") is s2
    finally:
        cust_store.set_user_customizes(None)
        cust_store.clear_shipped_cache()


def test_parse_spec_thread_pool_safety() -> None:
    def _worker(i: int) -> str:
        spec = parse_spec({
            "type": f"urn:miot-spec-v2:device:outlet:0000A002:t-{i}:1",
            "services": [
                {
                    "iid": 2,
                    "type": "urn:miot-spec-v2:service:power-consumption:0000780E:t:1",
                    "properties": [
                        {
                            "iid": 1,
                            "type": "urn:miot-spec-v2:property:electric-power:00000066:t:1",
                            "format": "float",
                            "access": ["read", "notify"],
                            "value-range": [0, 1000 + i, 1],
                            "comment": "0.01W" if i % 2 == 0 else "",
                        }
                    ],
                }
            ],
        })
        return spec.type

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_worker, range(64)))
    assert len(results) == 64


async def test_spec_loader_forget_and_refresh_generation_guards(tmp_path: Path) -> None:
    urn = "urn:miot-spec-v2:device:light:0000A001:race:1"
    trans_entered = asyncio.Event()
    trans_release = asyncio.Event()
    inst_entered = asyncio.Event()
    inst_release = asyncio.Event()
    pause_inst = False

    class _Fetcher:
        async def fetch_instance(self, u: str) -> dict[str, Any]:
            if pause_inst:
                inst_entered.set()
                await inst_release.wait()
            return {"type": u, "services": []}

        async def fetch_translations(self, u: str) -> dict[str, dict[str, str]]:
            trans_entered.set()
            await trans_release.wait()
            return {"zh_cn": {"s:2": "Old"}}

    loader = SpecLoader(_Fetcher(), tmp_path)
    loader._model_urn["acme.race.v1"] = urn

    # 1. Start translation fetch, then refresh() completes before fetch finishes -> stale trans discarded.
    t_trans = asyncio.create_task(loader.raw_translations(urn))
    await asyncio.wait_for(trans_entered.wait(), timeout=2.0)
    await asyncio.wait_for(loader.refresh(urn), timeout=2.0)
    trans_release.set()
    await asyncio.wait_for(t_trans, timeout=2.0)
    assert urn not in loader._trans
    assert not (tmp_path / "lang").exists() or not any((tmp_path / "lang").iterdir())

    # 2. Start refresh() while paused, then forget(urn) before fetch completes -> nothing restored.
    pause_inst = True
    t_ref = asyncio.create_task(loader.refresh(urn))
    await asyncio.wait_for(inst_entered.wait(), timeout=2.0)
    await loader.forget(urn)
    assert "acme.race.v1" not in loader._model_urn
    inst_release.set()
    await asyncio.wait_for(t_ref, timeout=2.0)
    assert urn not in loader._specs
    inst_path = loader._instance_path(urn)
    assert inst_path is not None and not inst_path.exists()


def test_customizes_apply_repoints_keeps_unadopted_generic_entity() -> None:
    spec = parse_spec({
        "type": "urn:miot-spec-v2:device:switch:0000A003:acme-sw:1",
        "services": [
            {
                "iid": 2,
                "type": "urn:miot-spec-v2:service:switch:0000780C:acme-sw:1",
                "properties": [
                    {
                        "iid": 1,
                        "type": "urn:miot-spec-v2:property:on:00000006:acme-sw:1",
                        "format": "bool",
                        "access": ["read", "write", "notify"],
                    }
                ],
            },
            {
                "iid": 3,
                "type": "urn:miot-spec-v2:service:environment:0000780A:acme-sw:1",
                "properties": [
                    {
                        "iid": 1,
                        "type": "urn:miot-spec-v2:property:temperature:00000020:acme-sw:1",
                        "format": "float",
                        "access": ["read", "notify"],
                    }
                ],
            },
        ],
    })
    cz = cust_store.Customizes(models={"acme.sw.v1": {"current_temp_property": "temperature"}})
    ents = cust_apply.build_entities_for_model(spec, "acme.sw.v1", customizes=cz)
    sensors = [e for e in ents if e.platform is Platform.SENSOR]
    assert len(sensors) == 1
    val_ref = sensors[0].props["value"]
    assert (val_ref.siid, val_ref.piid) == (3, 1)


def test_layered_customizes_with_user_merges_and_deep_copies() -> None:
    base = cust_store.Customizes()
    layer1 = base.with_user({"acme.dev.v1": {"sensor_properties": ["temperature"], "switch_properties": ["on"]}})
    layer2 = layer1.with_user({"acme.dev.v1": {"sensor_properties": ["humidity"]}})
    opts = layer2.model_options("acme.dev.v1")
    assert opts["switch_properties"] == ["on"]
    assert opts["sensor_properties"] == ["temperature", "humidity"]

    orig = {"acme.dev.v1": {"sensor_properties": ["temperature"]}}
    try:
        ret = cust_store.set_user_customizes(orig)
        orig["acme.dev.v1"]["sensor_properties"].append("mutated_caller")
        ret["acme.dev.v1"]["sensor_properties"].append("mutated_ret")
        got = cust_store.get_user_customizes()
        assert got["acme.dev.v1"]["sensor_properties"] == ["temperature"]
        got["acme.dev.v1"]["sensor_properties"].append("mutated_got")
        assert cust_store.get_user_customizes()["acme.dev.v1"]["sensor_properties"] == ["temperature"]
    finally:
        cust_store.set_user_customizes(None)


def test_rodata_customizes_models_entities_do_not_hydrate_json(monkeypatch: pytest.MonkeyPatch) -> None:
    if not is_rodata_available():
        pytest.skip("native rodata not loaded")
    cust_store.clear_shipped_cache()

    def _boom() -> Any:
        raise AssertionError("_shipped_cached must not be called in rodata mode")

    monkeypatch.setattr(cust_store, "_shipped_cached", _boom)
    ro = cust_store._rodata_shipped()
    assert len(ro.models) > 100
    assert len(ro.entities) > 10
    layered = ro.with_user({"acme.dev.v1": {"sensor_properties": ["temperature"]}})
    assert "acme.dev.v1" in layered.models


def test_water_purifier_summary_handles_non_numeric_tds() -> None:
    spec = parse_spec({
        "type": "urn:miot-spec-v2:device:water-purifier:0000A01F:acme-wp:1",
        "services": [
            {
                "iid": 2,
                "type": "urn:miot-spec-v2:service:tds-sensor:0000780D:acme-wp:1",
                "properties": [
                    {
                        "iid": 1,
                        "type": "urn:miot-spec-v2:property:tds-in:0000005A:acme-wp:1",
                        "format": "uint16",
                        "access": ["read", "notify"],
                    },
                    {
                        "iid": 2,
                        "type": "urn:miot-spec-v2:property:tds-out:0000005B:acme-wp:1",
                        "format": "uint16",
                        "access": ["read", "notify"],
                    },
                ],
            }
        ],
    })
    summary = converters.water_purifier_summary(spec, {(2, 1): "bad", (2, 2): "12.5"})
    assert summary.tds_in is None
    assert summary.tds_out == 12.5
    assert miio2miot._data.cache_info().currsize == 0
    if is_rodata_available():
        assert len(miio2miot.models()) > 100
        assert miio2miot._data.cache_info().currsize == 0


def test_remote_catalog_write_cached_bytes_is_atomic(tmp_path: Path) -> None:
    target = tmp_path / "miot_catalog_shards" / "profiles.json"
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futs = [
            pool.submit(remote_catalog._write_cached_bytes, target, json.dumps({"profiles": {"i": i}}).encode())
            for i in range(16)
        ]
        for f in futs:
            f.result()
    parsed = json.loads(target.read_text(encoding="utf-8"))
    assert isinstance(parsed.get("profiles"), dict)
