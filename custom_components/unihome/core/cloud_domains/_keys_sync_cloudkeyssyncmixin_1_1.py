from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'keys_sync' == '__init__' else _il.import_module('.keys_sync', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _CloudKeysSyncMixinSplitMixin1:
    __slots__ = ()

    def central_cert(self) -> Any | None:
        c = self.data.get("central") or {}
        if not c.get("cert_pem") or not c.get("key_pem"):
            return None      # CA can come from options, local file, or TOFU pin via PinningCertProvider
        from unihome.transports.central_mips import CertBundle

        # the MQTT client id is the install id the CN was built from (never the CN)
        return CertBundle(ca_pem=str(c.get("ca_pem") or "").encode(), cert_pem=c["cert_pem"].encode(),
                          key_pem=c["key_pem"].encode(),
                          client_id=str(c.get("client_id") or self.client_id or ""))
    # -------------------------------------------------------- central cert renewal

    def central_cert_expires(self) -> float | None:
        pem = (self.data.get("central") or {}).get("cert_pem")
        cache = self._cert_exp_cache
        if cache is not None and cache[0] == pem:
            return cache[1]
        from unihome.transports.central_mips.renew import cert_not_after

        exp = cert_not_after(pem)
        self._cert_exp_cache = (pem, exp)
        return exp
    def _central_pem(self) -> str | None:
        c = self.data.get("central") or {}
        if not c.get("cert_pem"):
            return None
        if self.client_id:
            if not c.get("client_id") or c["client_id"] != self.client_id:
                return "-"   # issued for another or unknown install id: unreadable on purpose -> renew now
            cn = str(c.get("cn") or "")
            parts = cn.split(".")
            if len(parts) >= 4 and parts[0] == "mips" and len(parts[2]) == 40:
                expected = hashlib.sha1(self.client_id.encode("utf-8")).hexdigest()
                if parts[2].lower() != expected:
                    return "-"
        return c["cert_pem"]
    async def _issue_central(self, reason: str, *, _persist: bool = True) -> bool:
        from unihome.transports.cloud.account import issue_central_cert

        if self.api is None or not self.client_id:
            return False
        if getattr(self.api, "style", "oauth") != "oauth":
            return False
        uid = str(self.data.get("user_id") or "")
        if not uid:
            fn = getattr(self.api, "account_uid", None)
            uid = str(fn() if callable(fn) else "")
        if not uid:
            return False
        cert = await issue_central_cert(self.api, uid, self.client_id)
        if cert is None:
            return False
        old = self.data.get("central") or {}
        key = cert.key_pem.decode() if isinstance(cert.key_pem, bytes) else str(cert.key_pem)
        self.data["central"] = {"cn": cert.cn, "cert_pem": str(cert.cert_pem), "key_pem": key,
                                "ca_pem": str(old.get("ca_pem") or ""), "client_id": self.client_id}
        self._cert_exp_cache = None
        if _persist:
            await self._async_save_snapshot()
        return True
    def _cert_renewed(self) -> None:
        for cb in list(self.cert_listeners):
            try:
                cb()
            except Exception:
                _LOG.exception("central cert listener failed")
    def start_cert_renewal(self) -> None:
        """Renew the central cert < 3 days before expiry, or when the hub refuses it."""
        if not self._allow_session:
            return
        from unihome.transports.central_mips.renew import CertRenewer

        if self._renewer is None:
            self._renewer = CertRenewer(current=self._central_pem, issue=self._issue_central,
                                        on_renewed=self._cert_renewed)
        self._renewer.start()
    def report_auth_failure(self) -> bool:
        if self._renewer is None:
            return False
        return self._renewer.report_auth_failure()
    def key_entries(self) -> list[Any]:
        from unihome.ble.adapter import BleKeyInfo
        from unihome.ble.mibeacon import is_placeholder_bindkey
        from unihome.transports.cloud.api import is_ghost_cloud_did

        entries: dict[str, Any] = {}
        keys = self.data.get("bindkeys") or {}
        for row in self.data.get("devices") or ():
            did = str(row.get("did") or "")
            if not did or is_ghost_cloud_did(did):
                continue
            mac, key = row.get("mac"), keys.get(did)
            if not mac:
                continue
            if key and is_placeholder_bindkey(str(key)):
                key = ""
            try:
                mac_u = mac.upper()
                entries[mac_u] = BleKeyInfo.from_hex(mac, key or "", did=did,
                                                      model=row.get("model") or "",
                                                      name=row.get("name") or "")
            except ValueError:
                _LOG.debug("skipping malformed bindkey for one device")
        for mac, key in (self._manual_bindkeys() or {}).items():
            if is_placeholder_bindkey(key):
                continue
            try:
                mac_u = mac.upper()
                prev = entries.get(mac_u)
                kw = {"did": prev.did, "model": prev.model, "name": prev.name} if prev else {}
                entries[mac_u] = BleKeyInfo.from_hex(mac, key, **kw)
            except ValueError:
                _LOG.debug("skipping malformed manual bindkey")
        return list(entries.values())
    def _has_key_candidates(self) -> bool:
        if self.data.get("devices") or self.data.get("bindkeys"):
            return True
        return bool(self._manual_bindkeys())
    def _refresh_keys(self) -> None:
        if self._keys is not None:
            if not self._has_key_candidates() and getattr(self._keys, "_inner", _MISSING) is None:
                return
            self._keys.replace(self.key_entries())
    def key_provider(self) -> Any:
        if self._keys is None:
            self._keys = _LazyKeyProvider(self.key_entries, self._has_key_candidates)
            if self._has_key_candidates():
                self._keys._ensure()
        return self._keys
    # ---------------------------------------------------------------------- login

    def methods(self, region: str = "cn") -> list[str]:
        """Login methods the configured login manager offers (``qr`` always). Cached per region."""
        cache = self.__dict__.setdefault("_methods", {})
        key = (region, self._login_factory)
        if key in cache:
            return list(cache[key])
        try:
            mgr = self._login_factory(region, self.token_store)
            got = getattr(mgr, "methods", None)
            got = got() if callable(got) else got
        except Exception:
            got = None
        out = ["qr"]
        for m in got or ():
            if m in ("qr", "oauth") and m not in out:
                out.append(m)
        cache[key] = tuple(out)
        return out
    def bindkey_source(self, did: str) -> str | None:
        """``"cloud"`` / ``"mesh_cloud"`` when the account sync brought a BLE/Mesh key for ``did``. Never the key."""
        if (self.data.get("bindkeys") or {}).get(did):
            return "cloud"
        raw_mesh = self.data.get("ble_mesh_keys")
        if isinstance(raw_mesh, Mapping):
            entry = raw_mesh.get(did)
            if isinstance(entry, Mapping) and (
                entry.get("net_key") or entry.get("app_key") or entry.get("dev_key") or entry.get("pri_address")
            ):
                return "mesh_cloud"
        return None
    def tokens(self) -> dict[str, str]:
        """did -> miio token from the account sync (for the masked get_token service)."""
        from unihome.transports.cloud.api import is_ghost_cloud_did

        return {
            str(r["did"]): r["token"]
            for r in self.data.get("devices") or ()
            if r.get("did") and not is_ghost_cloud_did(str(r["did"])) and r.get("token")
        }
    def bindkeys(self) -> dict[str, str]:
        """did -> BLE bindkey from the account sync (for the masked get_bindkey service)."""
        from unihome.ble.mibeacon import is_placeholder_bindkey

        return {
            str(k): str(v)
            for k, v in (self.data.get("bindkeys") or {}).items()
            if v and not is_placeholder_bindkey(str(v))
        }
    def ble_mesh_keys(self) -> dict[str, dict[str, Any]]:
        """Return stored cloud BLE Mesh key material (``did -> {net_key, app_key, dev_key, ...}``)."""
        raw = self.data.get("ble_mesh_keys")
        if not isinstance(raw, Mapping):
            return {}
        out: dict[str, dict[str, Any]] = {}
        for k, v in raw.items():
            if not isinstance(v, Mapping):
                continue
            rec = dict(v)
            for kf in ("net_key", "app_key", "dev_key"):
                if isinstance(rec.get(kf), Mapping):
                    khex = _extract_mesh_key_hex(rec[kf])
                    if khex:
                        rec[kf] = khex
                    else:
                        rec.pop(kf, None)
            if rec.get("net_key") and not rec.get("network_id"):
                nid = _mesh_network_id(rec["net_key"])
                if nid:
                    rec["network_id"] = nid
            if rec:
                out[str(k)] = rec
        return out
    async def async_sync_ble_mesh_keys(
        self,
        dids: Iterable[str] | None = None,
        *,
        _persist: bool = True,
        _target_data: dict[str, Any] | None = None,
        _api: Any = None,
    ) -> dict[str, Any]:
        """Sync BLE Mesh control keys from Xiaomi Cloud ``/v2/blemesh/*`` when available."""
        api_obj = self.api if _api is None else _api
        data_obj = self.data if _target_data is None else _target_data
        if api_obj is None:
            return {"ok": False, "reason": "not_logged_in", "count": 0, "dids": []}
        from unihome.ble.mibeacon import is_placeholder_bindkey as _is_ph_bk
        from unihome.transports.cloud.api import infer_device_protocol

        dev_by_did: dict[str, Mapping[str, Any]] = {
            str(r["did"]): r
            for r in (data_obj.get("devices") or ())
            if isinstance(r, Mapping) and r.get("did")
        }

        proto_by_did: dict[str, str] = {}

        def _row_proto(did: str, r: Mapping[str, Any]) -> str:
            proto = proto_by_did.get(did)
            if proto is None:
                proto = _row_protocol(r, infer_device_protocol)
                proto_by_did[did] = proto
            return proto

        wanted_dids: set[str] | None = None
        if dids is not None:
            norm_dids = [d for d in (str(x).strip() for x in dids) if d]
            wanted_dids = set(norm_dids)
            target_dids = [
                d
                for d in norm_dids
                if d not in dev_by_did or _row_proto(d, dev_by_did[d]) in ("mesh", "ble_mesh")
            ]
        else:
            target_dids = [
                did for did, r in dev_by_did.items() if _row_proto(did, r) in ("mesh", "ble_mesh")
            ]

        existing_bks = data_obj.get("bindkeys") or {}
        missing_ble = [
            did
            for did, r in dev_by_did.items()
            if (wanted_dids is None or did in wanted_dids)
            and (not existing_bks.get(did) or _is_ph_bk(str(existing_bks.get(did))))
            and _row_proto(did, r) == "ble"
        ]

        api_style = str(getattr(api_obj, "style", "") or "").lower()
        ctl_info_fn = getattr(api_obj, "blemesh_ctl_info", None)
        query_dev_fn = getattr(api_obj, "blemesh_query_dev", None)

        if not target_dids and not (wanted_dids is not None and missing_ble) and (
            dids is not None or (dev_by_did and not callable(ctl_info_fn) and api_style != "oauth")
        ):
            return {"ok": True, "count": 0, "dids": []}

        parsed: dict[str, dict[str, Any]] = {}
        extra_bindkeys: dict[str, str] = {}
        primary_err: Exception | None = None
        try:
            if (target_dids or dids is None) and callable(ctl_info_fn) and (callable(query_dev_fn) or not target_dids):
                parsed = await self._sync_ble_mesh_keys_v2(
                    target_dids,
                    dev_by_did,
                    ctl_info_fn=ctl_info_fn,
                    query_dev_fn=query_dev_fn,
                )

            if target_dids and not parsed:
                raw_body: Any = None
                custom_fn = getattr(api_obj, "ble_mesh_keys", None)
                if callable(custom_fn):
                    raw_body = await custom_fn(target_dids)
                elif callable(getattr(api_obj, "_call", None)):
                    payload: dict[str, Any] = {"dids": target_dids} if target_dids else {}
                    raw_body = await api_obj._call("/v2/blemesh/get_dev_mesh_ctl_info", payload)
                if raw_body is not None:
                    parsed = _parse_ble_mesh_keys(raw_body)
        except Exception as exc:
            primary_err = exc

        if missing_ble and callable(direct_bk_fn := getattr(api_obj, "ble_bindkey", None)):
            sem_bk_direct = asyncio.Semaphore(4)

            async def _get_direct_bk(d: str) -> tuple[str, str | None]:
                async with sem_bk_direct:
                    try:
                        return d, await direct_bk_fn(d)
                    except Exception:
                        return d, None

            for d, bk_val in await asyncio.gather(*(_get_direct_bk(d) for d in missing_ble)):
                if isinstance(bk_val, str) and bk_val and not _is_ph_bk(bk_val):
                    extra_bindkeys[d] = bk_val

        need_mesh_fallback = not parsed and (bool(target_dids) or dids is None)
        if need_mesh_fallback or (missing_ble and len(extra_bindkeys) < len(missing_ble)):
            leg_api = await self._open_sibling_legacy_api()
            if leg_api is not None:
                try:
                    l_ctl = getattr(leg_api, "blemesh_ctl_info", None)
                    l_qdev = getattr(leg_api, "blemesh_query_dev", None)
                    if need_mesh_fallback and callable(l_ctl) and (callable(l_qdev) or not target_dids):
                        parsed = await self._sync_ble_mesh_keys_v2(
                            target_dids,
                            dev_by_did,
                            ctl_info_fn=l_ctl,
                            query_dev_fn=l_qdev,
                            api_obj=leg_api,
                        )
                    l_bk_fn = getattr(leg_api, "ble_bindkey", None)
                    rem_ble = [d for d in missing_ble if d not in extra_bindkeys]
                    if rem_ble and callable(l_bk_fn):
                        sem_bk = asyncio.Semaphore(4)

                        async def _get_bk(d: str) -> tuple[str, str | None]:
                            async with sem_bk:
                                try:
                                    return d, await l_bk_fn(d)
                                except Exception:
                                    return d, None

                        for d, bk_val in await asyncio.gather(*(_get_bk(d) for d in rem_ble)):
                            if isinstance(bk_val, str) and bk_val and not _is_ph_bk(bk_val):
                                extra_bindkeys[d] = bk_val
                    if parsed or extra_bindkeys:
                        primary_err = None
                except Exception as exc:
                    if primary_err is None:
                        primary_err = exc
                finally:
                    await _close_obj(leg_api)
            elif (
                primary_err is None
                and target_dids
                and not extra_bindkeys
                and not (callable(ctl_info_fn) and callable(query_dev_fn))
                and not callable(getattr(api_obj, "ble_mesh_keys", None))
                and not callable(getattr(api_obj, "_call", None))
            ):
                return {"ok": False, "reason": "unsupported_api", "count": 0, "dids": []}

        if not parsed and not extra_bindkeys:
            if api_style == "oauth":
                _LOG.debug("cloud blemesh key sync unavailable on OAuth session without QR/legacy fallback")
                return {"ok": False, "reason": "oauth_requires_qr", "count": 0, "dids": []}
            if primary_err is not None:
                if is_auth_error(primary_err):
                    self.report_auth_error(primary_err)
                _LOG.debug("cloud blemesh key sync skipped: %s", type(primary_err).__name__)
                return {"ok": False, "reason": type(primary_err).__name__, "count": 0, "dids": []}

        if parsed or extra_bindkeys:
            from unihome.ble.mibeacon import is_placeholder_bindkey

            def _apply_mesh_keys(target: dict[str, Any]) -> bool:
                changed = False
                bindkeys = target.get("bindkeys")
                if not isinstance(bindkeys, dict):
                    bindkeys = target["bindkeys"] = {}
                for did, bk in extra_bindkeys.items():
                    if not is_placeholder_bindkey(bk) and bindkeys.get(did) != bk:
                        bindkeys[did] = bk
                        changed = True
                for did, rec in parsed.items():
                    bk = rec.get("beaconkey")
                    if isinstance(bk, str) and bk and not is_placeholder_bindkey(bk):
                        if bindkeys.get(did) != bk:
                            bindkeys[did] = bk
                            changed = True
                raw_existing = target.get("ble_mesh_keys")
                existing: dict[str, dict[str, Any]] = (
                    {str(k): dict(v) for k, v in raw_existing.items() if isinstance(v, Mapping)}
                    if isinstance(raw_existing, Mapping)
                    else {}
                )
                for did, rec in parsed.items():
                    prev = existing.get(did)
                    if _has_mesh_device_binding(prev) and not _has_mesh_device_binding(rec):
                        continue
                    if prev != rec:
                        existing[did] = rec
                        changed = True
                if changed:
                    target["ble_mesh_keys"] = existing
                return changed

            if _target_data is None and data_obj is self.data:
                async with self._coord.commit_lock:
                    if not self._closed and not self._logged_out_marker and isinstance(self.data, dict):
                        if _apply_mesh_keys(self.data):
                            self._coord.snapshot_version += 1
                            if _persist:
                                await self._async_save_snapshot()
                            self._refresh_keys()
            else:
                if _apply_mesh_keys(data_obj) and _persist and data_obj is self.data:
                    await self._async_save_snapshot()
                    self._refresh_keys()
        out_dids = sorted(d for d in (set(parsed) | set(extra_bindkeys)) if not d.startswith("__"))
        return {"ok": True, "count": len(out_dids), "dids": out_dids}
    @staticmethod
    def _compute_removed_dids(old_dids: set[str], new_dids: set[str]) -> list[str]:
        """Return DIDs removed from the Xiaomi Cloud snapshot with an empty-response guard."""
        if not old_dids:
            return []
        if len(old_dids) >= 2 and not new_dids:
            return []
        return sorted(old_dids - new_dids)
    def consume_removed_dids(self) -> list[str]:
        """Return and clear pending removed DIDs detected during the latest full cloud sync."""
        out = list(getattr(self, "_pending_removed_dids", ()) or ())
        self._pending_removed_dids = []
        return out
    async def async_refresh_devices_incremental(
        self,
        *,
        refresh_mesh_dids: Iterable[str] = (),
        refresh_ble_dids: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        """Pull new cloud devices, rooms, BLE bindkeys, and BLE Mesh keys without renewing certs."""
        if self._closed or self.api is None or not self._allow_session:
            return {"ok": False, "reason": "not_logged_in", "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": []}
        mesh_scope = tuple(sorted({str(d).strip() for d in refresh_mesh_dids if str(d).strip()}))
        ble_scope = (
            None
            if refresh_ble_dids is None
            else tuple(sorted({str(d).strip() for d in refresh_ble_dids if str(d).strip()}))
        )
        start_epoch = self._coord.session_epoch
        scope_key = (start_epoch, id(self.api), mesh_scope, ble_scope)
        existing = self._coord.inflight_inc.get(scope_key)
        if existing is not None and not existing.done():
            try:
                res = await asyncio.shield(existing)
            except asyncio.CancelledError:
                if existing.cancelled() and (self._closed or self._coord.session_epoch != start_epoch):
                    return {"ok": False, "reason": "session_invalidated", "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": []}
                raise
            return {
                **res,
                "added_dids": list(res.get("added_dids") or ()),
                "removed_dids": list(res.get("removed_dids") or ()),
                "updated_key_dids": list(res.get("updated_key_dids") or ()),
            }
        task = asyncio.create_task(self._run_incremental_refresh_once(mesh_scope, ble_scope))
        self._coord.inflight_inc[scope_key] = task

        def _cleanup_inflight(done_task: asyncio.Task[dict[str, Any]]) -> None:
            if self._coord.inflight_inc.get(scope_key) is done_task:
                self._coord.inflight_inc.pop(scope_key, None)
            if not done_task.cancelled():
                done_task.exception()

        task.add_done_callback(_cleanup_inflight)
        try:
            res = await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.cancelled() and (self._closed or self._coord.session_epoch != start_epoch):
                return {"ok": False, "reason": "session_invalidated", "added_dids": [], "removed_dids": [], "updated_keys": 0, "updated_key_dids": []}
            raise
        return {
            **res,
            "added_dids": list(res.get("added_dids") or ()),
            "removed_dids": list(res.get("removed_dids") or ()),
            "updated_key_dids": list(res.get("updated_key_dids") or ()),
        }
