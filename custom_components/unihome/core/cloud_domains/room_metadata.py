"""Device catalog views, known rooms, and local/cloud room override synchronization."""
from __future__ import annotations

import contextlib
import hashlib
import secrets
from collections.abc import Iterable, Mapping
from typing import Any

from ..cloud import _clean_split_names, _close_obj, _parse_subclass_id, _row_protocol


class CloudRoomMetadataMixin:
    """Device/room projections and cloud room/name restoration."""

    # ------------------------------------------------------------------ providers

    def devices(self) -> Iterable[Any]:
        data = self.data
        raw_devs = data.get("devices") or ()
        cache = self._devices_cache
        if (
            cache is not None
            and cache[0] is data
            and cache[1] is raw_devs
            and cache[2] == len(raw_devs)
        ):
            return cache[3]

        from unihome.core.types import DeviceInfo
        from unihome.transports.cloud.api import fold_split_devices, infer_device_protocol

        out = []
        for row in raw_devs:
            if not row.get("did"):
                continue
            extra: dict[str, Any] = {}
            if row.get("room"):
                extra["room"] = row["room"]
            if row.get("room_id"):
                extra["room_id"] = str(row["room_id"])
            if row.get("home"):
                extra["home"] = row["home"]
            if row.get("home_id"):
                extra["home_id"] = str(row["home_id"])
            if row.get("fw_version"):
                extra["cloud_fw_version"] = str(row["fw_version"])
            if (sub_id := _parse_subclass_id(row.get("subclass_id"))) is not None:
                extra["subclass_id"] = sub_id
            splits = _clean_split_names(row.get("split_names"), str_keys=False)
            if splits:
                extra["split_names"] = splits
            did_s = str(row["did"])
            urn_s = str(row.get("urn") or "")
            model_s = str(row.get("model") or "")
            ip_val = row.get("ip") or None
            protocol = _row_protocol(row, infer_device_protocol)
            out.append(DeviceInfo(
                did=did_s, model=model_s, name=str(row.get("name") or ""),
                urn=urn_s, token=row.get("token") or None, ip=ip_val,
                mac=row.get("mac") or None, parent_did=row.get("parent_did") or None,
                protocol=protocol, extra=extra))
        folded = tuple(fold_split_devices(out))
        self._devices_cache = (data, raw_devs, len(raw_devs), folded)
        return folded

    def known_rooms(self) -> list[tuple[str, str]]:
        """Return deduplicated ``(room_name, home_name)`` pairs from Xiaomi homes and devices."""
        seen: set[tuple[str, str]] = set()
        out: list[tuple[str, str]] = []
        for h in self.data.get("homes") or ():
            if not isinstance(h, Mapping):
                continue
            hname = str(h.get("name") or "").strip()
            for r in h.get("rooms") or ():
                rname = str(r.get("name") or "").strip() if isinstance(r, Mapping) else ""
                if rname and (rname, hname) not in seen:
                    seen.add((rname, hname))
                    out.append((rname, hname))
        for d in self.data.get("devices") or ():
            if not isinstance(d, Mapping):
                continue
            rname = str(d.get("room") or "").strip()
            hname = str(d.get("home") or "").strip()
            if rname and (rname, hname) not in seen:
                seen.add((rname, hname))
                out.append((rname, hname))
        return out

    def _device_row_by_did(self) -> dict[str, dict[str, Any]]:
        raw_devs = self.data.get("devices") or ()
        cache = self._dev_index_cache
        if cache is not None and cache[0] is raw_devs and cache[1] == len(raw_devs):
            return cache[2]
        index = {
            str(r["did"]): r
            for r in raw_devs
            if isinstance(r, dict) and r.get("did")
        }
        self._dev_index_cache = (raw_devs, len(raw_devs), index)
        return index

    def _apply_room_override_item(
        self,
        did: str,
        room: str,
        home: str = "",
        *,
        dev_index: Mapping[str, dict[str, Any]] | None = None,
    ) -> tuple[bool, bool]:
        d_str = str(did or "").strip()
        r_str = str(room or "").strip()
        h_str = str(home or "").strip()
        if not d_str or not r_str:
            return False, False
        overrides = self.data.setdefault("room_overrides", {})
        if not isinstance(overrides, dict):
            overrides = {}
            self.data["room_overrides"] = overrides
        cur_ovr = overrides.get(d_str)
        existing_home = str(cur_ovr.get("home") or "").strip() if isinstance(cur_ovr, Mapping) else ""
        eff_home = h_str or existing_home
        changed = (
            not isinstance(cur_ovr, Mapping)
            or cur_ovr.get("room") != r_str
            or cur_ovr.get("home") != eff_home
        )
        if changed:
            overrides[d_str] = {"room": r_str, "home": eff_home}
        row_changed = False
        idx = dev_index if dev_index is not None else self._device_row_by_did()
        row = idx.get(d_str)
        if isinstance(row, dict) and not row.get("room"):
            row["room"] = r_str
            if eff_home and not row.get("home"):
                row["home"] = eff_home
            changed = True
            row_changed = True
        return changed, row_changed

    async def async_record_device_room(self, did: str, room: str, home: str = "") -> None:
        """Persist an inferred room locally for ``did`` while yielding to explicit cloud rooms."""
        async with self._coord.commit_lock:
            if self._logged_out_marker or self._closed:
                return
            changed, row_changed = self._apply_room_override_item(did, room, home)
            if changed:
                self._coord.snapshot_version += 1
            if row_changed:
                self._devices_cache = None
            if changed and getattr(self, "_snap_store", None) is not None:
                with contextlib.suppress(Exception):
                    await self._async_save_snapshot(delay_s=5.0)

    async def async_record_device_rooms(
        self,
        entries: Iterable[tuple[str, str] | tuple[str, str, str]] | Mapping[str, Any],
    ) -> int:
        """Batch-persist inferred rooms locally with a single index scan and coalesced save."""
        async with self._coord.commit_lock:
            if self._logged_out_marker or self._closed:
                return 0
            if isinstance(entries, Mapping):
                raw_items: Iterable[Any] = (
                    (did, val[0], val[1]) if isinstance(val, (tuple, list)) and len(val) >= 2 else (did, val, "")
                    for did, val in entries.items()
                )
            else:
                raw_items = entries
            dev_index = self._device_row_by_did()
            changed_count = 0
            any_row_changed = False
            for item in raw_items:
                if not isinstance(item, (tuple, list)) or len(item) < 2:
                    continue
                did_v = item[0]
                room_v = item[1]
                home_v = item[2] if len(item) >= 3 else ""
                changed, row_changed = self._apply_room_override_item(
                    str(did_v or ""),
                    str(room_v or ""),
                    str(home_v or ""),
                    dev_index=dev_index,
                )
                if changed:
                    changed_count += 1
                if row_changed:
                    any_row_changed = True
            if changed_count:
                self._coord.snapshot_version += 1
            if any_row_changed:
                self._devices_cache = None
            if changed_count and getattr(self, "_snap_store", None) is not None:
                with contextlib.suppress(Exception):
                    await self._async_save_snapshot(delay_s=5.0)
            return changed_count

    async def async_restore_cloud_device_metadata(
        self,
        did: str,
        *,
        name: str = "",
        subclass_id: int | None = None,
    ) -> dict[str, Any]:
        """Restore Mi Home cloud device name and/or ``subclass_id`` via LegacyApi."""
        did_s = str(did or "").strip()
        want_name = str(name or "").strip()
        want_sub = _parse_subclass_id(subclass_id)
        if not did_s or (not want_name and want_sub is None):
            return {"ok": False, "renamed": False, "subclass_restored": False, "reason": "nothing_to_restore"}

        leg_own = False
        api_obj: Any = None
        if getattr(self.api, "style", "") == "legacy" and callable(getattr(self.api, "_call", None)):
            api_obj = self.api
        else:
            api_obj = await self._open_sibling_legacy_api()
            leg_own = api_obj is not None

        if api_obj is None or not callable(getattr(api_obj, "_call", None)):
            return {"ok": False, "renamed": False, "subclass_restored": False, "reason": "legacy_session_required"}

        renamed = False
        subclass_restored = False
        try:
            if want_name:
                for path, body in (
                    ("/v2/device/rename", {"did": did_s, "newName": want_name}),
                    ("/device/rename", {"did": did_s, "newName": want_name}),
                ):
                    with contextlib.suppress(Exception):
                        res = await api_obj._call(path, body)
                        if (
                            isinstance(res, Mapping)
                            and res.get("code") in (0, None)
                            and res.get("result") is not False
                        ):
                            renamed = True
                            break

            if want_sub is not None:
                with contextlib.suppress(Exception):
                    res = await api_obj._call(
                        "/v2/device/set_sub_class",
                        {"did": did_s, "type": "update", "class_id": want_sub},
                    )
                    if (
                        isinstance(res, Mapping)
                        and res.get("code") in (0, None)
                        and res.get("result") is not False
                    ):
                        subclass_restored = True
        finally:
            if leg_own:
                await _close_obj(api_obj)

        if renamed or subclass_restored:
            async with self._coord.commit_lock:
                if not self._closed and not self._logged_out_marker:
                    changed = False
                    row = self._device_row_by_did().get(did_s)
                    if isinstance(row, dict):
                        if renamed and row.get("name") != want_name:
                            row["name"] = want_name
                            changed = True
                        if subclass_restored and want_sub is not None and row.get("subclass_id") != want_sub:
                            row["subclass_id"] = want_sub
                            changed = True
                    if changed:
                        self._coord.snapshot_version += 1
                        self._devices_cache = None
                        if getattr(self, "_snap_store", None) is not None:
                            with contextlib.suppress(Exception):
                                await self._async_save_snapshot(delay_s=2.0)

        return {"ok": renamed or subclass_restored, "renamed": renamed, "subclass_restored": subclass_restored}

    async def async_restore_cloud_device_room(
        self,
        did: str,
        *,
        home_id: str = "",
        room_id: str = "",
        home_name: str = "",
        room_name: str = "",
    ) -> dict[str, Any]:
        """Move ``did`` back to its cloud room via ``POST /homeroom/bind_device_to_room`` and verify via read-back."""
        did_s = str(did or "").strip()
        want_hid = str(home_id or "").strip()
        want_rid = str(room_id or "").strip()
        want_hname = str(home_name or "").strip()
        want_rname = str(room_name or "").strip()
        if not did_s or (not want_rid and not want_rname):
            return {"ok": False, "moved": False, "skipped": False, "reason": "nothing_to_restore"}

        leg_own = False
        api_obj: Any = None
        if getattr(self.api, "style", "") == "legacy" and callable(getattr(self.api, "_call", None)):
            api_obj = self.api
        else:
            api_obj = await self._open_sibling_legacy_api()
            leg_own = api_obj is not None

        if api_obj is None or not callable(getattr(api_obj, "_call", None)):
            return {"ok": False, "moved": False, "skipped": False, "reason": "legacy_session_required"}
        get_homes_fn = getattr(api_obj, "get_homes", None)
        if not callable(get_homes_fn):
            if leg_own:
                await _close_obj(api_obj)
            return {"ok": False, "moved": False, "skipped": False, "reason": "get_homes_unsupported"}

        def _room_memberships(homes_rows: Any) -> list[tuple[str, str]]:
            out: list[tuple[str, str]] = []
            for hm in homes_rows or ():
                if not isinstance(hm, Mapping):
                    continue
                hid = str(hm.get("id") or "").strip()
                for rm in hm.get("roomlist") or ():
                    if not isinstance(rm, Mapping):
                        continue
                    rid = str(rm.get("id") or "").strip()
                    rdids = {str(x).strip() for x in (rm.get("dids") or ())}
                    if did_s in rdids:
                        out.append((hid, rid))
            return out

        try:
            homes_rows = await get_homes_fn()
            current_homes: list[Mapping[str, Any]] = []
            for hm in homes_rows or ():
                if not isinstance(hm, Mapping):
                    continue
                hdids = {str(x).strip() for x in (hm.get("dids") or ())}
                in_room = any(
                    isinstance(rm, Mapping) and did_s in {str(x).strip() for x in (rm.get("dids") or ())}
                    for rm in (hm.get("roomlist") or ())
                )
                if did_s in hdids or in_room:
                    current_homes.append(hm)
            if len(current_homes) != 1:
                return {
                    "ok": False,
                    "moved": False,
                    "skipped": False,
                    "reason": "device_home_ambiguous_or_missing",
                }
            cur_home = current_homes[0]
            cur_hid = str(cur_home.get("id") or "").strip()
            cur_hname = str(cur_home.get("name") or "").strip()
            if want_hid and cur_hid != want_hid:
                return {"ok": False, "moved": False, "skipped": False, "reason": "cross_home_mismatch"}
            if not want_hid and want_hname and cur_hname != want_hname:
                return {"ok": False, "moved": False, "skipped": False, "reason": "cross_home_mismatch"}
            if cur_home.get("shareflag"):
                return {"ok": False, "moved": False, "skipped": False, "reason": "shared_home_not_owner"}
            raw_owner = cur_home.get("uid")
            if isinstance(raw_owner, bool) or raw_owner in (None, ""):
                return {"ok": False, "moved": False, "skipped": False, "reason": "home_owner_missing"}
            try:
                home_owner = int(str(raw_owner).strip())
            except ValueError:
                return {"ok": False, "moved": False, "skipped": False, "reason": "home_owner_missing"}
            if home_owner <= 0:
                return {"ok": False, "moved": False, "skipped": False, "reason": "home_owner_missing"}
            acct_uid = str(self.data.get("user_id") or "").strip()
            if not acct_uid and callable(getattr(api_obj, "account_uid", None)):
                with contextlib.suppress(Exception):
                    acct_uid = str(api_obj.account_uid() or "").strip()
            if not acct_uid:
                return {"ok": False, "moved": False, "skipped": False, "reason": "account_uid_unverifiable"}
            if acct_uid != str(home_owner):
                return {"ok": False, "moved": False, "skipped": False, "reason": "shared_home_not_owner"}

            roomlist = [r for r in (cur_home.get("roomlist") or ()) if isinstance(r, Mapping)]
            if want_rid:
                matched_rooms = [r for r in roomlist if str(r.get("id") or "").strip() == want_rid]
            else:
                matched_rooms = [r for r in roomlist if str(r.get("name") or "").strip() == want_rname]
            if len(matched_rooms) != 1:
                return {
                    "ok": False,
                    "moved": False,
                    "skipped": False,
                    "reason": "target_room_ambiguous_or_missing",
                }
            target_room = matched_rooms[0]
            target_rid = str(target_room.get("id") or "").strip()
            target_rname = str(target_room.get("name") or "").strip() or want_rname
            if not target_rid:
                return {
                    "ok": False,
                    "moved": False,
                    "skipped": False,
                    "reason": "target_room_ambiguous_or_missing",
                }

            current_rooms = _room_memberships(homes_rows)
            already_in_room = current_rooms == [(cur_hid, target_rid)]
            if not already_in_room:
                bind_res = await api_obj._call(
                    "/homeroom/bind_device_to_room",
                    {"id": target_rid, "did": did_s, "home_owner": home_owner},
                )
                if not isinstance(bind_res, Mapping) or bind_res.get("code") != 0:
                    return {
                        "ok": False,
                        "moved": False,
                        "skipped": False,
                        "reason": "bind_device_to_room_failed",
                        "code": bind_res.get("code") if isinstance(bind_res, Mapping) else None,
                    }

                verify_homes = await get_homes_fn()
                verified_rooms = _room_memberships(verify_homes)
                if verified_rooms != [(cur_hid, target_rid)]:
                    return {
                        "ok": False,
                        "moved": False,
                        "skipped": False,
                        "verified": False,
                        "reason": "readback_mismatch",
                    }
        finally:
            if leg_own:
                await _close_obj(api_obj)

        async with self._coord.commit_lock:
            if not self._closed and not self._logged_out_marker:
                changed = False
                row = self._device_row_by_did().get(did_s)
                if isinstance(row, dict):
                    if target_rname and row.get("room") != target_rname:
                        row["room"] = target_rname
                        changed = True
                    if row.get("room_id") != target_rid:
                        row["room_id"] = target_rid
                        changed = True
                    if cur_hname and row.get("home") != cur_hname:
                        row["home"] = cur_hname
                        changed = True
                    if row.get("home_id") != cur_hid:
                        row["home_id"] = cur_hid
                        changed = True
                if changed:
                    self._coord.snapshot_version += 1
                    self._devices_cache = None
                    if getattr(self, "_snap_store", None) is not None:
                        with contextlib.suppress(Exception):
                            await self._async_save_snapshot(delay_s=2.0)
        if already_in_room:
            return {
                "ok": True,
                "moved": False,
                "skipped": True,
                "verified": True,
                "home_id": cur_hid,
                "room_id": target_rid,
                "room_name": target_rname,
                "reason": "already_in_target_room",
            }
        return {
            "ok": True,
            "moved": True,
            "skipped": False,
            "verified": True,
            "home_id": cur_hid,
            "room_id": target_rid,
            "room_name": target_rname,
        }

    def cloud(self) -> Mapping[str, Any] | None:
        if self.api is None:
            return None
        oauth = getattr(self.api, "auth", None) if getattr(self.api, "style", "") == "oauth" else None
        seed = self.client_id
        if not seed:
            seed = getattr(self, "_mqtt_seed", "")
            if not seed:
                seed = secrets.token_hex(16)
                self._mqtt_seed = seed
        mqtt_uuid = hashlib.sha256(f"unihome-cloud-mqtt:{seed}".encode()).hexdigest()[:32]
        return {
            "api": self._live,
            "oauth": oauth,
            "mqtt_client_uuid": mqtt_uuid,
            "on_auth_error": self.report_auth_error,
            "region": self.data.get("region", "cn"),
        }
