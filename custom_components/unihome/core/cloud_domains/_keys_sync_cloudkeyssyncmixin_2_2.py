from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'keys_sync' == '__init__' else _il.import_module('.keys_sync', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _CloudKeysSyncMixinSplitMixin2:
    __slots__ = ()

    async def _run_incremental_refresh_once(
        self,
        mesh_scope: tuple[str, ...],
        ble_scope: tuple[str, ...] | None,
    ) -> dict[str, Any]:
        start_epoch = self._coord.session_epoch
        start_ver = self._coord.snapshot_version
        start_api = self.api
        base_data = self.data
        if self._closed or start_api is None or not self._allow_session:
            return {"ok": False, "reason": "not_logged_in", "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": [], "updated_rooms": {}}
        old_tokens = {
            str(r["did"]): str(r.get("token") or "")
            for r in (base_data.get("devices") or ())
            if isinstance(r, Mapping) and r.get("did")
        }
        old_rooms = {
            str(r["did"]): str(r.get("room") or "").strip()
            for r in (base_data.get("devices") or ())
            if isinstance(r, Mapping) and r.get("did")
        }
        old_dids = set(old_tokens)
        old_bks = dict(base_data.get("bindkeys") or {})
        old_mesh = self.ble_mesh_keys()
        target_bk_dids = ble_scope if ble_scope is not None else (mesh_scope or None)
        try:
            sync_kw: dict[str, Any] = {"want_central_cert": False}
            if _accepts_kw(self._run_sync, "known_bindkeys"):
                sync_kw["known_bindkeys"] = old_bks
            if _accepts_kw(self._run_sync, "known_dids"):
                sync_kw["known_dids"] = old_dids
            if _accepts_kw(self._run_sync, "bindkey_dids"):
                sync_kw["bindkey_dids"] = target_bk_dids
            snap = await self._run_sync(
                start_api,
                str(base_data.get("region") or "cn"),
                **sync_kw,
            )
        except Exception as exc:
            if (
                not self._closed
                and self._coord.session_epoch == start_epoch
                and self.api is start_api
                and is_auth_error(exc)
            ):
                self.report_auth_error(exc)
            _LOG.debug("incremental cloud device refresh failed: %s", type(exc).__name__)
            return {"ok": False, "reason": type(exc).__name__, "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": [], "updated_rooms": {}}

        if self._closed or self._coord.session_epoch != start_epoch or self.api is None or self.api is not start_api or not self._allow_session:
            return {"ok": False, "reason": "session_invalidated", "stale": True, "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": [], "updated_rooms": {}}
        if self._coord.snapshot_version != start_ver:
            return {"ok": False, "reason": "stale_version", "stale": True, "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": [], "updated_rooms": {}}

        merged = snapshot_to_dict(snap)
        old_uid = str(base_data.get("user_id") or "")
        new_uid = str(merged.get("user_id") or "")
        if not old_uid or not new_uid or old_uid == new_uid:
            self._merge_same_user(merged, base_data)
        new_dids = {
            str(r["did"])
            for r in (merged.get("devices") or ())
            if isinstance(r, Mapping) and r.get("did")
        }
        removed_dids = self._compute_removed_dids(old_dids, new_dids)
        updated_rooms: dict[str, dict[str, str]] = {}
        for r in merged.get("devices") or ():
            if not isinstance(r, Mapping) or not r.get("did"):
                continue
            rdid = str(r["did"])
            new_room = str(r.get("room") or "").strip()
            old_room = old_rooms.get(rdid, "")
            if new_room and new_room != old_room:
                updated_rooms[rdid] = {
                    "old_room": old_room,
                    "room": new_room,
                    "home": str(r.get("home") or "").strip(),
                }
        added_dids = [
            str(r["did"])
            for r in (merged.get("devices") or ())
            if isinstance(r, Mapping) and r.get("did") and str(r["did"]) not in old_dids
        ]
        new_bk_count = sum(
            1 for k, v in (merged.get("bindkeys") or {}).items() if v and old_bks.get(k) != v
        )
        sync_mesh_dids = sorted({*added_dids, *mesh_scope})
        mesh_keys_added = 0
        if sync_mesh_dids or not (merged.get("ble_mesh_keys") or {}):
            mesh_kw: dict[str, Any] = {"_persist": False}
            if _accepts_kw(self.async_sync_ble_mesh_keys, "_target_data"):
                mesh_kw["_target_data"] = merged
                if _accepts_kw(self.async_sync_ble_mesh_keys, "_api"):
                    mesh_kw["_api"] = start_api
                mres = await self.async_sync_ble_mesh_keys(sync_mesh_dids or None, **mesh_kw)
            else:
                # Backward-compatible path when a test monkeypatches async_sync_ble_mesh_keys.
                self.data = merged
                mres = await self.async_sync_ble_mesh_keys(sync_mesh_dids or None, **mesh_kw)
                if self.data is merged:
                    self.data = base_data
            mesh_keys_added = int(mres.get("count") or 0) if isinstance(mres, Mapping) else 0

        merged_mesh = merged.get("ble_mesh_keys") if isinstance(merged.get("ble_mesh_keys"), Mapping) else {}
        updated_key_dids: set[str] = {
            str(r["did"])
            for r in (merged.get("devices") or ())
            if isinstance(r, Mapping)
            and r.get("did")
            and str(r.get("token") or "")
            and old_tokens.get(str(r["did"])) != str(r.get("token") or "")
        }
        updated_key_dids.update(
            str(k)
            for k, v in (merged.get("bindkeys") or {}).items()
            if v and old_bks.get(k) != v
        )
        updated_key_dids.update(
            str(k)
            for k, v in merged_mesh.items()
            if isinstance(v, Mapping)
            and _mesh_binding_tuple(old_mesh.get(k)) != _mesh_binding_tuple(v)
            and _has_mesh_device_binding(v)
        )

        async with self._coord.commit_lock:
            if (
                self._closed
                or self._logged_out_marker
                or self._coord.session_epoch != start_epoch
                or self.api is None
                or self.api is not start_api
                or not self._allow_session
            ):
                return {"ok": False, "reason": "session_invalidated", "stale": True, "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": [], "updated_rooms": {}}
            if self._coord.snapshot_version != start_ver:
                return {"ok": False, "reason": "stale_version", "stale": True, "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": [], "updated_rooms": {}}
            self._cancel_pending_save()
            self._coord.snapshot_version += 1
            self.data = merged
            self._devices_cache = None
            self._dev_index_cache = None
            self._cert_exp_cache = None
            await self._async_save_snapshot()
            self._refresh_keys()
        return {
            "ok": True,
            "added_dids": added_dids,
            "removed_dids": removed_dids,
            "updated_keys": new_bk_count + mesh_keys_added,
            "updated_key_dids": sorted(updated_key_dids),
            "updated_rooms": updated_rooms,
            "total_devices": len(self.data.get("devices") or ()),
        }
    async def _open_sibling_legacy_api(self) -> Any | None:
        """Return a temporary LegacyApi from ``unihome.cloud_legacy_token`` or ``unihome.video_xiaomi_token``."""
        import pathlib

        cur_uid = str(self.data.get("user_id") or "").strip()
        region = str(self.data.get("region") or "cn")

        def _accept_tok(tok: Any) -> dict[str, Any] | None:
            if not isinstance(tok, Mapping) or tok.get("kind") != "legacy":
                return None
            tok_uid = str(tok.get("user_id") or tok.get("c_user_id") or "").strip()
            if cur_uid and tok_uid and tok_uid != cur_uid:
                return None
            return dict(tok)

        chosen_tok: dict[str, Any] | None = None
        leg_store = getattr(self, "_legacy_token_store", None)
        if leg_store is not None:
            with contextlib.suppress(Exception):
                chosen_tok = _accept_tok(await leg_store.load())

        if chosen_tok is None:
            cand_paths: list[pathlib.Path] = []
            for fname in ("unihome.cloud_legacy_token", "unihome.video_xiaomi_token"):
                if self.hass is not None:
                    with contextlib.suppress(Exception):
                        cand_paths.append(pathlib.Path(self.hass.config.path(".storage", fname)))
                snap_path = getattr(getattr(self, "_snap_store", None), "path", None)
                if snap_path:
                    cand_paths.append(pathlib.Path(str(snap_path)).parent / fname)

            def _read_tok(p: pathlib.Path) -> str | None:
                return p.read_text(encoding="utf-8") if p.is_file() else None

            for p in cand_paths:
                try:
                    raw_txt = await asyncio.to_thread(_read_tok, p)
                    if not raw_txt:
                        continue
                    raw_obj = _json_loads(raw_txt)
                except Exception:
                    continue
                chosen_tok = _accept_tok(raw_obj.get("data") if isinstance(raw_obj, Mapping) else None)
                if chosen_tok is not None:
                    break

        if chosen_tok is None:
            return None
        try:
            from unihome.transports.cloud import CloudEndpoints, LegacyApi, LegacyAuth, MemoryTokenStore

            return LegacyApi(LegacyAuth(CloudEndpoints.for_region(region), MemoryTokenStore(chosen_tok)))
        except Exception:
            return None
    async def _sync_ble_mesh_keys_v2(
        self,
        target_dids: list[str],
        dev_by_did: Mapping[str, Mapping[str, Any]],
        *,
        ctl_info_fn: Callable[..., Awaitable[Any]],
        query_dev_fn: Callable[..., Awaitable[Any]] | None,
        api_obj: Any = None,
    ) -> dict[str, dict[str, Any]]:
        """Resolve family keys, per-device mesh keys, and model element counts via ``/v2/blemesh/*``."""
        from collections import Counter

        ctl_raw: Any = None
        try:
            ctl_raw = await ctl_info_fn()
        except Exception as exc:
            if is_auth_error(exc):
                raise
            _LOG.debug("blemesh_ctl_info failed: %s", type(exc).__name__)

        ctl_map = _unwrap_mesh_mapping(ctl_raw)
        pn_obj = ctl_map.get("primary_netkey")
        ca_obj = ctl_map.get("ctl_appkey")
        net_entries = _collect_mesh_key_entries(
            ctl_map,
            ("net_keys", "netkey_list", "list", "keys", "ctl_netkey"),
            primary_obj=pn_obj,
            id_fields=("id", "netkey_id", "net_id", "net_index"),
        )
        app_entries = _collect_mesh_key_entries(
            ctl_map,
            ("app_keys", "appkey_list", "list", "keys", "ctl_appkey"),
            primary_obj=ca_obj,
            id_fields=("id", "appkey_id", "app_id", "app_index"),
            bind_field="bind_id",
        )
        family_net_key = (
            _extract_mesh_key_hex(pn_obj)
            or _extract_mesh_key_hex(_first_non_empty(ctl_map, "net_key", "netkey"))
            or (net_entries[0][1] if net_entries else None)
        )
        family_app_key = (
            _extract_mesh_key_hex(ca_obj)
            or _extract_mesh_key_hex(_first_non_empty(ctl_map, "app_key", "appkey"))
            or (app_entries[0][1] if app_entries else None)
        )
        family_iv_index = _mesh_iv_index(ctl_map.get("iv_index"))
        if family_iv_index is None and isinstance(pn_obj, Mapping):
            family_iv_index = _mesh_iv_index(pn_obj.get("iv_index"))
        if family_iv_index is None:
            family_iv_index = next((iv for _, _, _, iv in net_entries if iv is not None), None)
        ctl_net_id = _norm_mesh_key_id(
            (_first_non_empty(pn_obj, "id", "netkey_id", "net_id", "net_index") if isinstance(pn_obj, Mapping) else None)
            or _first_non_empty(ctl_map, "netkey_id", "net_id", "net_index")
            or (net_entries[0][0] if net_entries else "")
        )
        if not ctl_net_id and family_net_key:
            ctl_net_id = "0"
        ctl_app_id = _norm_mesh_key_id(
            (_first_non_empty(ca_obj, "id", "appkey_id", "app_id", "app_index") if isinstance(ca_obj, Mapping) else None)
            or _first_non_empty(ctl_map, "appkey_id", "app_id", "app_index")
            or (app_entries[0][0] if app_entries else "")
        )
        if not ctl_app_id and family_app_key:
            ctl_app_id = "0"

        sem = asyncio.Semaphore(4)

        async def _fetch_dev(did: str) -> tuple[str, Mapping[str, Any] | None]:
            if not callable(query_dev_fn):
                return did, None
            async with sem:
                try:
                    res = await query_dev_fn(did)
                except Exception as exc:
                    if is_auth_error(exc):
                        raise
                    _LOG.debug("blemesh_query_dev failed for %s: %s", did, type(exc).__name__)
                    return did, None
                return did, _extract_dev_row(res, did)

        dev_rows: dict[str, Mapping[str, Any]] = {}
        if target_dids and callable(query_dev_fn):
            dev_results = await asyncio.gather(*(_fetch_dev(d) for d in target_dids))
            dev_rows = {did: row for did, row in dev_results if isinstance(row, Mapping)}

        if not dev_rows and not family_net_key and not family_app_key:
            return {}

        # Vote (net_id, app_id) across owned devices (falling back to all devices if none distinguished).
        owned_rows = [
            (did, row)
            for did, row in dev_rows.items()
            if not (drow := dev_by_did.get(did) or {}).get("owner") and not drow.get("is_share")
        ] or list(dev_rows.items())
        votes: Counter[tuple[str, str]] = Counter()
        for _did, row in owned_rows:
            for pair in _extract_net_app_id_strs(row):
                votes[pair] += 1
        voted_net_id = ""
        voted_app_id = ""
        if votes:
            voted_net_id, voted_app_id = votes.most_common(1)[0][0]

        api_ref = api_obj if api_obj is not None else self.api
        netkey_get_fn = getattr(api_ref, "blemesh_ctl_netkey_get", None)
        need_net_pick = (not family_net_key) or (bool(voted_net_id) and not _same_mesh_key_id(voted_net_id, ctl_net_id))
        if need_net_pick:
            chosen_n = _pick_mesh_key_entry(net_entries, voted_net_id) if net_entries else None
            if (chosen_n is None or (voted_net_id and not _same_mesh_key_id(chosen_n[0], voted_net_id))) and callable(netkey_get_fn):
                try:
                    nk_res = await netkey_get_fn()
                except Exception as exc:
                    if is_auth_error(exc):
                        raise
                    _LOG.debug("blemesh_ctl_netkey_get failed: %s", type(exc).__name__)
                else:
                    fetched_n = _collect_mesh_key_entries(
                        nk_res,
                        ("netkey_list", "net_keys", "list", "keys", "ctl_netkey"),
                        id_fields=("netkey_id", "net_id", "id", "index"),
                    )
                    if fetched_n:
                        net_entries = [*net_entries, *fetched_n]
                        chosen_n = _pick_mesh_key_entry(net_entries, voted_net_id)
            if chosen_n is not None:
                if chosen_n[1]:
                    family_net_key = chosen_n[1]
                if chosen_n[0]:
                    ctl_net_id = chosen_n[0]
                if family_iv_index is None and chosen_n[3] is not None:
                    family_iv_index = chosen_n[3]

        appkey_get_fn = getattr(api_ref, "blemesh_ctl_appkey_get", None)
        need_app_pick = (not family_app_key) or (bool(voted_app_id) and not _same_mesh_key_id(voted_app_id, ctl_app_id))
        if need_app_pick:
            chosen_a = _pick_mesh_key_entry(
                app_entries,
                voted_app_id,
                fallback_bind_id=voted_net_id or ctl_net_id,
            ) if app_entries else None
            if (
                chosen_a is None
                or (voted_app_id and not _same_mesh_key_id(chosen_a[0], voted_app_id))
            ) and callable(appkey_get_fn):
                try:
                    ak_res = await appkey_get_fn()
                except Exception as exc:
                    if is_auth_error(exc):
                        raise
                    _LOG.debug("blemesh_ctl_appkey_get failed: %s", type(exc).__name__)
                else:
                    fetched_a = _collect_mesh_key_entries(
                        ak_res,
                        ("appkey_list", "app_keys", "list", "keys", "ctl_appkey"),
                        id_fields=("appkey_id", "app_id", "id", "index"),
                        bind_field="bind_id",
                    )
                    if fetched_a:
                        app_entries = [*app_entries, *fetched_a]
                        chosen_a = _pick_mesh_key_entry(
                            app_entries,
                            voted_app_id,
                            fallback_bind_id=voted_net_id or ctl_net_id,
                        )
            if chosen_a is not None and chosen_a[1]:
                family_app_key = chosen_a[1]

        ele_by_pdid: dict[int, int] = {}
        query_model_fn = getattr(api_ref, "blemesh_query_model", None)
        pdids = sorted({
            p
            for row in dev_rows.values()
            if (p := _mesh_int(row.get("pdid"))) is not None and p > 0
        })
        if callable(query_model_fn) and pdids:
            async def _fetch_model(pdid: int) -> tuple[int, int | None]:
                async with sem:
                    try:
                        m_res = await query_model_fn(pdid)
                    except Exception as exc:
                        if is_auth_error(exc):
                            raise
                        _LOG.debug("blemesh_query_model(%s) failed: %s", pdid, type(exc).__name__)
                        return pdid, None
                    return pdid, _extract_ele_num(m_res)

            ele_by_pdid = {
                pdid: ele_num
                for pdid, ele_num in await asyncio.gather(*(_fetch_model(p) for p in pdids))
                if ele_num is not None
            }

        from unihome.ble.mibeacon import is_placeholder_bindkey as _is_ph_bk

        parsed: dict[str, dict[str, Any]] = {}
        for did in target_dids:
            row = dev_rows.get(did)
            if row is None and not (family_net_key or family_app_key):
                continue
            rec = _build_mesh_record(
                row,
                default_net_key=family_net_key,
                default_app_key=family_app_key,
                default_iv_index=family_iv_index,
                ele_by_pdid=ele_by_pdid,
                is_placeholder_bk=_is_ph_bk,
                coerce_ints=True,
            )
            if rec:
                parsed[did] = rec
        if not parsed and family_net_key and family_app_key:
            fam_rec = _build_mesh_record(
                None,
                default_net_key=family_net_key,
                default_app_key=family_app_key,
                default_iv_index=family_iv_index,
                is_placeholder_bk=_is_ph_bk,
                coerce_ints=True,
            )
            if fam_rec:
                parsed["__family__"] = fam_rec
        return parsed
    def scenes(self) -> list[dict[str, str]]:
        """Manual Mi Home scenes stored from the last account sync."""
        out: list[dict[str, str]] = []
        for row in self.data.get("scenes") or ():
            if not isinstance(row, Mapping):
                continue
            sid = str(row.get("id") or "").strip()
            name = str(row.get("name") or "").strip()
            if sid and name:
                out.append({
                    "id": sid,
                    "name": name,
                    "home_id": str(row.get("home_id") or "").strip(),
                    "icon": str(row.get("icon") or "").strip(),
                })
        return out
    async def async_run_scene(
        self, scene_id: str, *, home_id: str = "", rt: Any = None
    ) -> dict[str, Any]:
        """Trigger a manual Mi Home scene via local Central Hub first, then cloud / sibling RC4 API."""
        if rt is not None:
            for tr in getattr(getattr(rt, "stack", None), "transports", None) or ():
                if str(getattr(getattr(tr, "kind", None), "value", getattr(tr, "kind", ""))) != "central_mips":
                    continue
                if not bool(getattr(getattr(tr, "health", None), "connected", False)):
                    continue
                tr_run = getattr(tr, "run_scene", None)
                if callable(tr_run):
                    with contextlib.suppress(Exception):
                        loc_res = await tr_run(scene_id)
                        if isinstance(loc_res, Mapping) and loc_res.get("code") == 0:
                            return dict(loc_res)

        if self.api is None:
            raise LoginError("not logged in to the Xiaomi cloud")
        fn = getattr(self.api, "run_scene", None)
        if not callable(fn):
            raise LoginError("this cloud login does not support Mi Home scenes")
        try:
            res = await fn(scene_id, home_id=home_id)
            return res if isinstance(res, dict) else {"result": res}
        except Exception as exc:
            if is_auth_error(exc):
                self.report_auth_error(exc)
                raise LoginError(f"scene run failed: {type(exc).__name__}") from exc
            leg_api = await self._open_sibling_legacy_api()
            if leg_api is not None:
                try:
                    leg_res = await leg_api.run_scene(scene_id, home_id=home_id)
                    return leg_res if isinstance(leg_res, dict) else {"result": leg_res}
                except Exception:
                    pass
                finally:
                    await _close_obj(leg_api)
            status = getattr(exc, "status", None)
            code = getattr(exc, "code", None)
            if getattr(self.api, "style", "") == "oauth" and status in (403, 404):
                raise LoginError(
                    "scene run failed: CloudError (OAuth 通道不支持云端场景触发，请在 UniHome 云账号页补充一次「米家扫码登录」或连接本地中枢网关)"
                ) from exc
            detail = f" (code={code})" if code is not None else (f" (HTTP {status})" if status is not None else "")
            raise LoginError(f"scene run failed: {type(exc).__name__}{detail}") from exc
