"""Four-plane light-group member state store: Identity, Capabilities, Availability, and Control.

Each member entity tracks its identity, learned capabilities, availability, and
group control metadata independently so temporary unavailability, failover, or
non-structural group config edits never wipe learned capabilities or identity,
while removing a member cleanly removes its contribution.
"""
from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from homeassistant.components.light import ColorMode
from homeassistant.const import STATE_UNAVAILABLE


@dataclass(slots=True)
class MemberIdentity:
    """Stable identity plane for one light-group member entity."""

    entity_id: str
    did: str = ""
    domain: str = ""
    name: str = ""
    room: str = ""


@dataclass(slots=True)
class MemberCapabilities:
    """Monotonically learned capabilities for one light-group member entity."""

    color_modes: set[ColorMode] = field(default_factory=set)
    raw_mode_strs: set[str] = field(default_factory=set)
    min_color_temp_kelvin: int | None = None
    max_color_temp_kelvin: int | None = None
    effect_list: list[str] = field(default_factory=list)
    supported_features: int = 0


@dataclass(slots=True)
class MemberAvailability:
    """Ephemeral availability and on/off edge plane for one member entity."""

    available: bool = False
    state: str = ""
    last_seen: float = 0.0
    last_edge_on: bool | None = None


@dataclass(slots=True)
class MemberControl:
    """Group control & membership policy plane for one member entity."""

    controllable: bool = True
    hidden_by_group: bool = False
    sync_participant: bool = True
    control_role: str = "member"
    last_command_at: float = 0.0


@dataclass(slots=True)
class GroupMemberRecord:
    """Four-plane state record for one light-group member."""

    identity: MemberIdentity
    capabilities: MemberCapabilities = field(default_factory=MemberCapabilities)
    availability: MemberAvailability = field(default_factory=MemberAvailability)
    control: MemberControl = field(default_factory=MemberControl)


class GroupMemberStore:
    """Maintains orthogonal 4-plane records for a LightGroup's member entities."""

    __slots__ = ("_records",)

    def __init__(self) -> None:
        self._records: dict[str, GroupMemberRecord] = {}

    def sync_members(
        self,
        entity_ids: Sequence[str],
        member_dids: Sequence[str] = (),
        *,
        member_did_map: Mapping[str, str] | None = None,
        hide_members: bool = False,
        sync_on_off: bool = False,
        room: str = "",
    ) -> set[str]:
        """Reconcile membership; preserve caps on transient offline but reset on device DID change."""
        new_order: dict[str, GroupMemberRecord] = {}
        rebound: set[str] = set()
        room_s = str(room or "").strip()
        norm_eids = [eid for raw_eid in entity_ids if (eid := str(raw_eid or "").strip().lower())]
        use_positional = member_did_map is None and len(member_dids) == len(norm_eids)
        for idx, eid in enumerate(norm_eids):
            if member_did_map is not None:
                did = str(member_did_map.get(eid, "") or "").strip()
            elif use_positional:
                did = str(member_dids[idx] or "").strip()
            else:
                did = ""
            rec = self._records.get(eid)
            if rec is None:
                domain = eid.split(".", 1)[0] if "." in eid else ""
                rec = GroupMemberRecord(
                    identity=MemberIdentity(entity_id=eid, did=did, domain=domain, room=room_s),
                    control=MemberControl(
                        controllable=True,
                        hidden_by_group=bool(hide_members),
                        sync_participant=bool(sync_on_off),
                    ),
                )
            else:
                if rec.identity.did != did:
                    rec.capabilities = MemberCapabilities()
                    rec.availability = MemberAvailability()
                    rec.control.last_command_at = 0.0
                    rec.identity.name = ""
                    rec.identity.did = did
                    rebound.add(eid)
                if room_s and not rec.identity.room:
                    rec.identity.room = room_s
                rec.control.hidden_by_group = bool(hide_members)
                rec.control.sync_participant = bool(sync_on_off)
            new_order[eid] = rec
        self._records = new_order
        return rebound

    def reset_member_for_rebind(self, eid: str, new_did: str) -> bool:
        """Reset cached capabilities/availability/commands when *eid* rebinds to a new device DID."""
        norm_eid = str(eid or "").strip().lower()
        rec = self._records.get(norm_eid)
        if rec is None:
            return False
        ndid = str(new_did or "").strip()
        if rec.identity.did == ndid:
            return False
        rec.capabilities = MemberCapabilities()
        rec.availability = MemberAvailability()
        rec.control.last_command_at = 0.0
        rec.identity.name = ""
        rec.identity.did = ndid
        return True

    def observe_state(
        self,
        eid: str,
        state_obj: Any,
        *,
        mode_strs: set[str],
        color_modes: set[ColorMode],
        min_k: int | None,
        max_k: int | None,
        effects: Sequence[str],
        supported_features: int,
        now: float | None = None,
    ) -> None:
        """Update availability unconditionally and capabilities monotonically from non-empty attrs."""
        norm_eid = str(eid or "").strip().lower()
        rec = self._records.get(norm_eid)
        if rec is None:
            domain = norm_eid.split(".", 1)[0] if "." in norm_eid else ""
            rec = GroupMemberRecord(identity=MemberIdentity(entity_id=norm_eid, domain=domain))
            self._records[norm_eid] = rec

        ts = time.monotonic() if now is None else float(now)
        state_str = str(getattr(state_obj, "state", "") or "").lower()
        rec.availability.state = state_str
        rec.availability.available = state_str != STATE_UNAVAILABLE
        rec.availability.last_seen = ts
        if state_str == "on":
            rec.availability.last_edge_on = True
        elif state_str == "off":
            rec.availability.last_edge_on = False

        attrs = getattr(state_obj, "attributes", None) or {}
        fname = str(attrs.get("friendly_name") or "").strip()
        if fname:
            rec.identity.name = fname

        # Only learn capabilities when non-empty/positive attributes are reported;
        # unavailable/unknown states must never erase previously learned capabilities.
        caps = rec.capabilities
        if mode_strs:
            caps.raw_mode_strs |= mode_strs
        if color_modes:
            caps.color_modes |= color_modes
        if min_k is not None and min_k > 0:
            caps.min_color_temp_kelvin = (
                min_k if caps.min_color_temp_kelvin is None else min(caps.min_color_temp_kelvin, min_k)
            )
        if max_k is not None and max_k > 0:
            caps.max_color_temp_kelvin = (
                max_k if caps.max_color_temp_kelvin is None else max(caps.max_color_temp_kelvin, max_k)
            )
        if effects:
            seen = set(caps.effect_list)
            for fx in effects:
                fx_s = str(fx or "").strip()
                if fx_s and fx_s not in seen:
                    seen.add(fx_s)
                    caps.effect_list.append(fx_s)
        if supported_features > 0:
            caps.supported_features |= int(supported_features)

    def aggregate_color_modes(self) -> set[ColorMode]:
        out: set[ColorMode] = set()
        for eid, rec in self._records.items():
            if eid.startswith("light."):
                out |= rec.capabilities.color_modes
        return out

    def aggregate_min_k(self) -> int | None:
        vals = [
            rec.capabilities.min_color_temp_kelvin
            for eid, rec in self._records.items()
            if eid.startswith("light.")
            and rec.capabilities.min_color_temp_kelvin is not None
            and rec.capabilities.min_color_temp_kelvin > 0
        ]
        return min(vals) if vals else None

    def aggregate_max_k(self) -> int | None:
        vals = [
            rec.capabilities.max_color_temp_kelvin
            for eid, rec in self._records.items()
            if eid.startswith("light.")
            and rec.capabilities.max_color_temp_kelvin is not None
            and rec.capabilities.max_color_temp_kelvin > 0
        ]
        return max(vals) if vals else None

    def aggregate_effects(self) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for eid, rec in self._records.items():
            if not eid.startswith("light."):
                continue
            for fx in rec.capabilities.effect_list:
                if fx not in seen:
                    seen.add(fx)
                    out.append(fx)
        return out

    def member_caps(self, eid: str) -> MemberCapabilities | None:
        rec = self._records.get(str(eid or "").strip().lower())
        return rec.capabilities if rec is not None else None

    def member(self, eid: str) -> GroupMemberRecord | None:
        return self._records.get(str(eid or "").strip().lower())

    def mark_command(self, eid: str, now: float | None = None) -> None:
        rec = self._records.get(str(eid or "").strip().lower())
        if rec is not None:
            rec.control.last_command_at = time.monotonic() if now is None else float(now)


__all__ = [
    "GroupMemberRecord",
    "GroupMemberStore",
    "MemberAvailability",
    "MemberCapabilities",
    "MemberControl",
    "MemberIdentity",
]
