from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'cloud' == '__init__' else _il.import_module('.cloud', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _CloudAccountManagerSplitMixin1:
    __slots__ = ()

    # ---------------------------------------------------------------- persistence

    def _invalidate_session(self, *, bump_version: bool = True) -> int:
        self._coord.session_epoch += 1
        if bump_version:
            self._coord.snapshot_version += 1
        self._coord.inflight_inc.clear()
        return self._coord.session_epoch
    def _cancel_pending_save(self) -> None:
        self._delay_save_armed = False
        task = self._coalesced_save_task
        if task is not None and not task.done():
            task.cancel()
        self._coalesced_save_task = None
    def _materialize_delayed_save(self) -> dict[str, Any]:
        self._delay_save_armed = False
        self._dirty_snapshot = False
        if self._logged_out_marker:
            return {"logged_out": True}
        # Do not mark _saved_sig as confirmed persisted here: HA Store calls data_func
        # before disk I/O and swallows WriteError internally.
        return self.data
    async def _run_coalesced_save(self) -> None:
        try:
            await asyncio.sleep(0)
            if self._closed or self._logged_out_marker:
                return
            store = getattr(self, "_snap_store", None)
            if store is None:
                return
            sig = _snapshot_sig(self.data)
            if self._confirmed_sig is not None and sig == self._confirmed_sig:
                self._saved_sig = sig
                self._dirty_snapshot = False
                return
            save_gen = self._dirty_gen
            await store.async_save(self.data)
            if not self._logged_out_marker and self._dirty_gen == save_gen:
                self._saved_sig = sig
                self._confirmed_sig = sig
                self._dirty_snapshot = False
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._dirty_snapshot = True
            _LOG.warning("deferred cloud snapshot save failed: %s", type(exc).__name__)
        finally:
            if self._coalesced_save_task is asyncio.current_task():
                self._coalesced_save_task = None
    async def async_flush_snapshot(self) -> None:
        """Flush any deferred room-override snapshot save immediately."""
        if self._logged_out_marker or self._closed:
            return
        if (
            self._confirmed_sig is not None
            and _snapshot_sig(self.data) == self._confirmed_sig
        ):
            self._cancel_pending_save()
            self._saved_sig = self._confirmed_sig
            self._dirty_snapshot = False
            return
        was_delay_armed = self._delay_save_armed
        was_dirty = self._dirty_snapshot
        if not (
            self._coalesced_save_task is not None
            or was_delay_armed
            or was_dirty
        ):
            return
        await self._async_save_snapshot(force=was_delay_armed and self._confirmed_sig is None)
    async def _async_save_snapshot(self, *, force: bool = False, delay_s: float = 0.0) -> None:
        store = getattr(self, "_snap_store", None)
        if store is None or self._logged_out_marker:
            return
        if delay_s > 0.0:
            if self._delay_save_armed and not force:
                return
            if not force and self._confirmed_sig is not None:
                if _snapshot_sig(self.data) == self._confirmed_sig:
                    self._saved_sig = self._confirmed_sig
                    self._dirty_snapshot = False
                    return
            self._saved_sig = None
            self._dirty_snapshot = True
            self._dirty_gen += 1
            delay_fn = getattr(store, "async_delay_save", None)
            if callable(delay_fn):
                try:
                    self._delay_save_armed = True
                    delay_fn(self._materialize_delayed_save, delay_s)
                    return
                except Exception as exc:
                    self._delay_save_armed = False
                    _LOG.warning("cloud snapshot delay_save arm failed: %s", type(exc).__name__)
            task = self._coalesced_save_task
            if task is None or task.done():
                with contextlib.suppress(RuntimeError):
                    self._coalesced_save_task = asyncio.create_task(self._run_coalesced_save())
                    return
            else:
                return
        self._cancel_pending_save()
        sig = _snapshot_sig(self.data)
        if not force and self._confirmed_sig is not None and sig == self._confirmed_sig:
            self._saved_sig = sig
            self._dirty_snapshot = False
            return
        self._dirty_gen += 1
        save_gen = self._dirty_gen
        try:
            await store.async_save(self.data)
        except Exception:
            self._dirty_snapshot = True
            raise
        if self._dirty_gen == save_gen:
            self._saved_sig = sig
            self._confirmed_sig = sig
            self._dirty_snapshot = False
    async def async_load(self, *, auto_import: bool = True, allow_session: bool = True) -> None:
        self._closed = False
        self._allow_session = bool(allow_session)
        if not allow_session:
            self._invalidate_session()
        raw = dict(await self._snap_store.async_load() or {})
        logged_out = bool(raw.get("logged_out"))
        self._devices_cache = None
        self._dev_index_cache = None
        self._cert_exp_cache = None
        if logged_out and not raw.get("devices") and not raw.get("user_id") and not raw.get("auth_style"):
            self.data = {}
            self._saved_sig = None
            self._confirmed_sig = None
            self._dirty_snapshot = False
            self._logged_out_marker = True
        else:
            self.data = raw
            sig = _snapshot_sig(self.data) if raw else None
            self._saved_sig = sig
            self._confirmed_sig = sig
            self._dirty_snapshot = False
            self._logged_out_marker = False
        if not allow_session:
            old, self.api = self.api, None
            if old is not None:
                await _close_obj(old)
            self._refresh_keys()
            self._cert_renewed()
            return
        tok = await self.token_store.load()
        if self.data and self.api is None and self._restore is not None and tok:
            try:
                acc3 = self._restore_accepts_3 if self._restore is self._init_restore else None
                self.api = _call_restore(
                    self._restore,
                    self.data.get("region", "cn"),
                    self.token_store,
                    tok,
                    accepts_3=acc3,
                )
            except Exception as exc:
                _LOG.warning("cloud session could not be restored: %s", type(exc).__name__)
        if auto_import and not logged_out and not self.data and self.api is None and self.hass is not None:
            await self.async_import_xiaomi_home()
        if self.data and self.hass is not None:
            await self._dedupe_active_xiaomi_home_identity()
        self._refresh_keys()
        self._cert_renewed()
    async def _dedupe_active_xiaomi_home_identity(self) -> None:
        """Rotate client_id & cert if they collide with an active ``xiaomi_home`` integration."""
        if not self._allow_session:
            return
        active_ids = _active_xiaomi_home_client_ids(self.hass)
        if not active_ids:
            return
        cur_central = self.data.get("central") if isinstance(self.data.get("central"), dict) else None
        cur_central_cid = str((cur_central or {}).get("client_id") or "")
        if self.client_id not in active_ids and cur_central_cid not in active_ids:
            return
        from unihome.transports.cloud.account import new_client_id

        _LOG.warning(
            "Rotating UniHome central client_id to avoid MQTT kick-off conflict with active xiaomi_home"
        )
        new_cid = new_client_id()
        while new_cid in active_ids:
            new_cid = new_client_id()
        self.client_id = new_cid
        old_ca = str((cur_central or {}).get("ca_pem") or "")
        self.data["central"] = None
        self._cert_exp_cache = None
        if self.api is not None:
            try:
                if await self._issue_central("xiaomi_home_coexist_dedupe", _persist=False):
                    c = self.data.get("central")
                    if isinstance(c, dict) and not c.get("ca_pem") and old_ca:
                        c["ca_pem"] = old_ca
            except Exception as exc:
                _LOG.warning("central cert rotation after xiaomi_home dedupe failed: %s", type(exc).__name__)
        await self._async_save_snapshot()
    async def async_import_xiaomi_home(
        self,
        *,
        sync: bool = True,
        user_id: str = "",
        region: str = "",
    ) -> bool:
        """Import OAuth credentials & central cert from an existing HA ``xiaomi_home`` install."""
        if self._restore is None:
            return False
        from ..migration.import_xh import async_import_from_ha

        try:
            if user_id or region:
                imported = await async_import_from_ha(self.hass, user_id=user_id, region=region)
            else:
                imported = await async_import_from_ha(self.hass)
        except Exception as exc:
            _LOG.warning("xiaomi_home credential detection failed: %s", type(exc).__name__)
            return False
        if imported is None:
            return False
        tok = imported.token_record()
        acc3 = self._restore_accepts_3 if self._restore is self._init_restore else None
        wants_3 = _restore_accepts_token_data(self._restore) if acc3 is None else acc3
        prev_tok = None
        tok_saved = False
        if not wants_3:
            prev_tok = await self.token_store.load()
            await self.token_store.save(tok)
            tok_saved = True
        try:
            api = _call_restore(self._restore, imported.region, self.token_store, tok, accepts_3=acc3)
        except Exception as exc:
            if tok_saved:
                with contextlib.suppress(Exception):
                    if prev_tok is not None:
                        await self.token_store.save(prev_tok)
                    else:
                        await self.token_store.clear()
            with contextlib.suppress(Exception):
                await self._legacy_token_store.clear()
            _LOG.warning("imported xiaomi_home session could not be restored: %s", type(exc).__name__)
            return False
        if wants_3:
            prev_tok = await self.token_store.load()
            await self.token_store.save(tok)
            tok_saved = True

        old_client_id = self.client_id
        xh_active = bool(_active_xiaomi_home_entries(self.hass))
        imported_ca = str(imported.central_ca_pem or "")
        if xh_active:
            # Active xiaomi_home keeps its own MQTT virtual_did; mint a separate client_id for UniHome.
            if not self.client_id or self.client_id == imported.central_client_id:
                from unihome.transports.cloud.account import new_client_id

                self.client_id = new_client_id()
            central_rec = None
        else:
            if imported.central_client_id:
                self.client_id = imported.central_client_id
            central_rec = imported.central_record() if imported.central_client_id else None

        target_data: dict[str, Any] = {
            "region": imported.region,
            "auth_style": "oauth",
            "user_id": imported.user_id,
            "devices": [],
            "scenes": [],
            "bindkeys": {},
            "central": central_rec,
            "warnings": [],
            "fetched_at": time.time(),
        }
        if sync:
            from unihome.transports.cloud.account import cert_needs_renewal

            keep_existing = bool(central_rec and not cert_needs_renewal(central_rec.get("cert_pem")))
            try:
                snap = await self._run_sync(api, imported.region, want_central_cert=not keep_existing)
            except Exception as exc:
                _LOG.warning("initial cloud sync after xiaomi_home import failed: %s", type(exc).__name__)
            else:
                merged = snapshot_to_dict(snap)
                if not merged.get("user_id"):
                    merged["user_id"] = imported.user_id
                cur_c = merged.get("central")
                if central_rec is not None:
                    if not cur_c or keep_existing:
                        merged["central"] = central_rec
                    elif not cur_c.get("ca_pem") and central_rec.get("ca_pem"):
                        cur_c["ca_pem"] = central_rec["ca_pem"]
                elif isinstance(cur_c, dict) and not cur_c.get("ca_pem") and imported_ca:
                    cur_c["ca_pem"] = imported_ca
                target_data = merged
        if self._closed:
            self.client_id = old_client_id
            await _close_obj(api)
            if tok_saved:
                with contextlib.suppress(Exception):
                    if prev_tok is not None:
                        await self.token_store.save(prev_tok)
                    else:
                        await self.token_store.clear()
            return False
        await self._commit_snapshot(target_data, new_api=api, allow_session=True)
        _LOG.info("imported Xiaomi cloud credentials from existing HA xiaomi_home (%d device(s))",
                  len(self.data.get("devices") or ()))
        return True
    async def _commit_snapshot(
        self,
        data: dict[str, Any],
        *,
        new_api: Any = _MISSING,
        allow_session: bool | None = None,
        expected_epoch: int | None = None,
        expected_api: Any = _MISSING,
        expected_version: int | None = None,
    ) -> Any:
        old = None
        async with self._coord.commit_lock:
            if expected_epoch is not None and (
                self._closed
                or self._logged_out_marker
                or self._coord.session_epoch != expected_epoch
                or (expected_api is not _MISSING and self.api is not expected_api)
                or not self._allow_session
            ):
                raise LoginError("cloud session changed during sync")
            if expected_version is not None and self._coord.snapshot_version != expected_version:
                return _STALE_SNAPSHOT
            if self._closed:
                return None
            self._cancel_pending_save()
            self._logged_out_marker = False
            old_uid = str((self.data or {}).get("user_id") or "")
            new_uid = str((data or {}).get("user_id") or "")
            account_switched = bool(old_uid and new_uid and old_uid != new_uid)
            api_replaced = new_api is not _MISSING and new_api is not self.api
            self._coord.snapshot_version += 1
            if api_replaced or account_switched:
                self._coord.session_epoch += 1
            self._coord.inflight_inc.clear()
            if allow_session is not None:
                self._allow_session = allow_session
            self.data = data
            self._devices_cache = None
            self._dev_index_cache = None
            self._cert_exp_cache = None
            if new_api is not _MISSING:
                old, self.api = self.api, new_api
            await self._async_save_snapshot()
            self._refresh_keys()
            self._cert_renewed()
            self._auth_restored()
        if old is not None and old is not new_api:
            await _close_obj(old)
        return old
    def report_auth_error(self, exc: BaseException) -> None:
        """Record a rejected cloud session and notify the auth-error listener."""
        if self.auth_failed:
            return
        self.auth_failed = True
        _LOG.warning("cloud session rejected (%s); a new QR login is needed", type(exc).__name__)
        cb = self.on_auth_error
        if cb is not None:
            try:
                cb(exc)
            except Exception:
                _LOG.exception("auth error listener failed")
    def _auth_restored(self) -> None:
        was = self.auth_failed
        self.auth_failed = False
        cb = self.on_auth_ok
        if was and cb is not None:
            try:
                cb()
            except Exception:
                _LOG.exception("auth ok listener failed")
    async def async_mark_logged_out(self) -> None:
        """Persist explicit opt-out / logout so startup skips xiaomi_home auto-import."""
        self._cancel_pending_save()
        self._dirty_snapshot = False
        self._logged_out_marker = True
        self._saved_sig = None
        self._confirmed_sig = None
        await self._snap_store.async_save({"logged_out": True})
    async def async_logout(self) -> None:
        async with self._coord.commit_lock:
            self._invalidate_session()
            self._cancel_pending_save()
            self._logged_out_marker = True
            old = self.api
            self.data, self.api = {}, None
            self._devices_cache = None
            self._dev_index_cache = None
            self._cert_exp_cache = None
            self.auth_failed = False
            self._done.clear()
            self._syncing.clear()
            renewer, self._renewer = self._renewer, None
            await self.async_mark_logged_out()
            await self.token_store.clear()
            self._refresh_keys()
            self._cert_renewed()
        if renewer is not None:
            await renewer.stop()
        await _close_obj(old)
    @property
    def logged_in(self) -> bool:
        return bool(self.data)
    def summary(self) -> dict[str, Any]:
        """Secret-free account summary for the panel / diagnostics."""
        d = self.data
        devs = d.get("devices") or ()
        with_token = 0
        rooms_set: set[str] = set()
        for x in devs:
            if x.get("token"):
                with_token += 1
            room = x.get("room")
            if room:
                rooms_set.add(room)
        return {
            "logged_in": self.logged_in,
            "region": d.get("region"),
            "auth_style": d.get("auth_style"),
            "devices": len(devs),
            "scenes": len(d.get("scenes") or ()),
            "with_token": with_token,
            "bindkeys": len(d.get("bindkeys") or ()),
            "central_cert": bool(d.get("central")),
            "central_cert_expires": self.central_cert_expires(),
            "rooms": sorted(rooms_set),
            "warnings": list(d.get("warnings") or ()),
            "fetched_at": d.get("fetched_at"),
            "user": mask_user(d.get("user_id")),
            "needs_reauth": self.auth_failed,
        }
