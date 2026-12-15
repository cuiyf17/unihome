"""Regression tests for Issue #112: pinning existing HA entity cards without duplicates."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from unihome.core.types import TransportKind

from .conftest import light_info


class _FakeStates:
    def __init__(self) -> None:
        self._map: dict[str, SimpleNamespace] = {}

    def get(self, entity_id: str) -> SimpleNamespace | None:
        return self._map.get(entity_id)

    def async_set(self, entity_id: str, state: str, attributes: dict | None = None) -> None:
        self._map[entity_id] = SimpleNamespace(
            entity_id=entity_id,
            state=state,
            attributes=dict(attributes or {}),
        )

    def async_all(self):
        return list(self._map.values())


@pytest.mark.asyncio
async def test_ha_entity_cards_yaml_covers_lifecycle_and_no_duplicates(hass, harness, ws) -> None:
    """YAML MQTT covers without device_id can be added/edited/removed without duplicating HA entities."""
    hass.states = _FakeStates()
    harness.add(TransportKind.XIAOMIHUB, [light_info(extra={"room": "Study"})])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    # Register two device-less YAML/MQTT cover entities directly in hass.states.
    hass.states.async_set(
        "cover.garage_door_left",
        "unknown",
        {
            "friendly_name": "Left Garage Door",
            "supported_features": 3,  # OPEN | CLOSE (no STOP / SET_POSITION)
            "assumed_state": True,
        },
    )
    hass.states.async_set(
        "cover.garage_door_right",
        "open",
        {
            "friendly_name": "Right Garage Door",
            "supported_features": 11,  # OPEN | CLOSE | STOP
        },
    )
    before_entity_ids = set(rt.manager.objects)

    events: list[dict] = []
    unsub = rt.panel_subscribe(lambda msg: events.append(msg))
    try:
        conn1, id1, r1 = await ws(
            "unihome/ha_entity_card_save",
            entity_id="cover.garage_door_left",
            name="左车库门",
            room="车库",
        )
        assert id1 not in conn1.errors and r1["ok"] is True
        assert r1["did"] == "ha_ent:cover.garage_door_left"
        assert r1["device"]["protocol"] == "ha_entity"
        assert r1["device"]["ha_entity_card"] is True
        assert r1["device"]["entities"][0]["assumed_state"] is True
        assert r1["device"]["online"] is True

        conn2, id2, r2 = await ws(
            "unihome/ha_entity_card_save",
            entity_id="cover.garage_door_right",
            name="右车库门",
            room="车库",
            home="我的家",
        )
        assert id2 not in conn2.errors and r2["ok"] is True
        assert r2["did"] == "ha_ent:cover.garage_door_right"

        # Panel devices list includes both independent doors without duplicating UniHome entities.
        _, _, devs = await ws("unihome/devices")
        by_did = {d["did"]: d for d in devs["devices"]}
        assert "ha_ent:cover.garage_door_left" in by_did
        assert "ha_ent:cover.garage_door_right" in by_did
        assert by_did["ha_ent:cover.garage_door_left"]["room"] == "车库"
        assert by_did["ha_ent:cover.garage_door_right"]["home"] == "我的家"
        assert set(rt.manager.objects) == before_entity_ids

        # Update card metadata live.
        conn3, id3, r3 = await ws(
            "unihome/ha_entity_card_save",
            entity_id="cover.garage_door_left",
            name="一号门",
        )
        assert id3 not in conn3.errors and r3["device"]["name"] == "一号门"
        assert r3["device"]["room"] == "车库"  # omitted room preserves existing override

        # Deleting the card only removes it from UniHome; original HA state stays intact.
        connd, idd, dres = await ws(
            "unihome/ha_entity_card_delete",
            entity_id="ha_ent:cover.garage_door_left",
        )
        assert idd not in connd.errors and dres == {"ok": True, "deleted": "cover.garage_door_left"}
        _, _, devs_after = await ws("unihome/devices")
        by_did_after = {d["did"]: d for d in devs_after["devices"]}
        assert "ha_ent:cover.garage_door_left" not in by_did_after
        assert "ha_ent:cover.garage_door_right" in by_did_after
        assert hass.states.get("cover.garage_door_left") is not None
        assert any(
            ev.get("event") == "devices_delta"
            and any(it.get("did") == "ha_ent:cover.garage_door_left" and it.get("removed") for it in ev["data"]["items"])
            for ev in events
        )
    finally:
        unsub()


@pytest.mark.asyncio
async def test_ha_entity_card_rejects_unihome_native_and_unsupported_domains(hass, harness, ws) -> None:
    """UniHome-managed entities and non-device utility domains are rejected."""
    hass.states = _FakeStates()
    harness.add(TransportKind.XIAOMIHUB, [light_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    await harness.setup()

    conn_own, id_own, err_own = await ws("unihome/ha_entity_card_save", entity_id="light.1001_light_2")
    assert id_own in conn_own.errors and err_own[0] == "invalid_format"

    conn_bad, id_bad, err_bad = await ws("unihome/ha_entity_card_save", entity_id="automation.morning_routine")
    assert id_bad in conn_bad.errors and err_bad[0] == "invalid_format"
