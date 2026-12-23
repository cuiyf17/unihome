# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'state' == '__init__' else _il.import_module('.state', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _MeshStateStoreSplitMixin2:
    __slots__ = ()

    def _schedule_debounced_save(self) -> None:
        if self.path is None:
            return
        sync_needed = False
        with self._lock:
            self._seq_dirty = True
            loop = _running_loop()
            if loop is None:
                sync_needed = True
            elif self._save_handle is None or self._save_handle.cancelled():
                self._save_handle = loop.call_later(self._save_debounce_s, self._on_save_timer)
        if sync_needed:
            self.save_seq(fsync=False)
    def _schedule_urgent_save(self) -> None:
        if self.path is None:
            return
        sync_needed = False
        with self._lock:
            self._seq_dirty = True
            if self._save_handle is not None:
                self._save_handle.cancel()
                self._save_handle = None
            loop = _running_loop()
            if loop is None:
                sync_needed = True
            else:
                self._start_bg_save(loop, fsync=True)
        if sync_needed:
            self.save_seq(fsync=True)
    def _schedule_meta_debounced_save(self) -> None:
        if self.meta_path is None:
            return
        sync_needed = False
        with self._lock:
            self._meta_dirty = True
            loop = _running_loop()
            if loop is None:
                sync_needed = True
            elif self._meta_save_handle is None or self._meta_save_handle.cancelled():
                self._meta_save_handle = loop.call_later(self._meta_debounce_s, self._on_meta_save_timer)
        if sync_needed:
            self.save_meta(fsync=False)
    def _on_save_timer(self) -> None:
        self._save_handle = None
        if self.path is None:
            return
        with self._lock:
            if not self._has_pending_seq_write_locked(fsync=False):
                return
        loop = _running_loop()
        if loop is None:
            self.save_seq(fsync=False)
            return
        self._start_bg_save(loop, fsync=False)
    def _on_meta_save_timer(self) -> None:
        self._meta_save_handle = None
        if not self._meta_dirty or self.meta_path is None:
            return
        loop = _running_loop()
        if loop is None:
            self.save_meta(fsync=False)
            return
        self._start_bg_meta_save(loop)
    def _start_bg_save(self, loop: asyncio.AbstractEventLoop, *, fsync: bool) -> None:
        with self._lock:
            if self._seq_corrupted:
                return
            prev = self._save_task
            if prev is not None and not prev.done():
                self._pending_bg_save = True
                if fsync:
                    self._pending_bg_fsync = True
                return
            self._pending_bg_save = False
            self._pending_bg_fsync = False

        async def _run() -> None:
            try:
                await asyncio.to_thread(self.save_seq, fsync=fsync)
            except OSError as exc:
                _LOG.warning("mesh SEQ persist deferred after I/O error: %s", exc)

        task = loop.create_task(_run(), name="mesh-state-save")
        with self._lock:
            self._save_task = task

        def _done(t: asyncio.Task[None]) -> None:
            restart_fsync: bool | None = None
            with self._lock:
                if self._save_task is t:
                    self._save_task = None
                if self._pending_bg_save and not self._seq_corrupted:
                    self._pending_bg_save = False
                    restart_fsync = self._pending_bg_fsync
                    self._pending_bg_fsync = False
            if not t.cancelled():
                with contextlib.suppress(BaseException):
                    t.exception()
            if restart_fsync is not None:
                self._start_bg_save(loop, fsync=restart_fsync)

        task.add_done_callback(_done)
    def _start_bg_meta_save(self, loop: asyncio.AbstractEventLoop) -> None:
        prev = self._meta_save_task

        async def _run() -> None:
            if prev is not None and not prev.done():
                try:
                    await asyncio.shield(prev)
                except Exception:
                    pass
            try:
                await asyncio.to_thread(self.save_meta, fsync=False)
            except OSError as exc:
                _LOG.debug("mesh metadata persist deferred after I/O error: %s", exc)

        task = loop.create_task(_run(), name="mesh-meta-save")
        self._meta_save_task = task

        def _done(t: asyncio.Task[None]) -> None:
            if self._meta_save_task is t:
                self._meta_save_task = None
            if not t.cancelled():
                with contextlib.suppress(BaseException):
                    t.exception()

        task.add_done_callback(_done)
    async def flush(self, *, fsync: bool = True) -> None:
        """Cancel pending debounced saves and flush critical SEQ + volatile metadata off the event loop."""
        handle = self._save_handle
        self._save_handle = None
        if handle is not None:
            handle.cancel()
        mhandle = self._meta_save_handle
        self._meta_save_handle = None
        if mhandle is not None:
            mhandle.cancel()
        prev = self._save_task
        if prev is not None and not prev.done():
            try:
                await asyncio.shield(prev)
            except Exception:
                pass
        mprev = self._meta_save_task
        if mprev is not None and not mprev.done():
            try:
                await asyncio.shield(mprev)
            except Exception:
                pass
        need_lexists_check = False
        with self._lock:
            if self._seq_corrupted:
                return
            if self.path is not None and not self._loaded:
                need_lexists_check = True
            else:
                need_seq = self._has_pending_seq_write_locked(fsync=fsync)
                need_meta = bool(
                    self.meta_path is not None and self._meta_dirty and not self._meta_corrupted
                )
        if need_lexists_check:
            if self.path is not None and await asyncio.to_thread(os.path.lexists, self.path):
                return
            with self._lock:
                if self._seq_corrupted:
                    return
                need_seq = self._has_pending_seq_write_locked(fsync=fsync)
                need_meta = bool(
                    self.meta_path is not None and self._meta_dirty and not self._meta_corrupted
                )
        if need_seq:
            await asyncio.to_thread(self.save_seq, fsync=fsync)
        if need_meta:
            await asyncio.to_thread(self.save_meta, fsync=False)
    def _load_meta_fields_locked(self, src_meta: dict[str, Any]) -> None:
        seeds, stats, parsed_devices = _parse_meta_fields(src_meta)
        if seeds is not None:
            self.proxy_health_seeds = seeds
        if stats is not None:
            self.runtime_stats = stats
        for spec in parsed_devices:
            existing = self.devices.get(spec.did)
            if existing is not None:
                existing.learned_rules.update(spec.learned_rules)
                existing.formats.update(spec.formats)
                if not existing.learned_proto and spec.learned_proto:
                    existing.learned_proto = spec.learned_proto
                normalize_single_light_sig_rules(existing)
            else:
                normalize_single_light_sig_rules(spec)
                self.devices[spec.did] = spec
    def load(self) -> None:
        if self.path is None:
            return
        seq_status, doc, seq_err = _read_json_capped_ex(self.path, max_bytes=_MAX_STATE_BYTES)
        meta_status, meta_doc, meta_err = (
            _read_json_capped_ex(self.meta_path, max_bytes=_MAX_META_BYTES)
            if self.meta_path is not None
            else ("missing", None, "")
        )
        if seq_status == "ok" and doc is not None:
            valid, v_err = _validate_seq_doc(doc)
            if not valid:
                seq_status = "corrupt"
                seq_err = v_err
                doc = None

        if seq_status in ("corrupt", "oversize"):
            with self._lock:
                self._seq_corrupted = True
                self._seq_unavailable_reason = f"corrupted mesh SEQ state file ({self.path}): {seq_err}"
                self._seq_write_error = ""
                self._loaded = False
                self._persisted_seq = 0
                self._reserved_seq = 0
                self._target_reserved_seq = 0
                self._seq_dirty = False
                self._last_seq_raw = None
            _LOG.error(
                "Refusing to load corrupted mesh SEQ state file %s (%s); SEQ allocation paused",
                self.path,
                seq_err,
            )
            return

        with self._lock:
            self._seq_corrupted = False
            self._seq_paused = False
            self._seq_unavailable_reason = ""
            self._seq_write_error = ""
            if meta_status in ("corrupt", "oversize"):
                self._meta_corrupted = True
                self._meta_unavailable_reason = f"unreadable mesh metadata ({self.meta_path}): {meta_err}"
                self._meta_dirty = False
                self._last_meta_raw = None
                _LOG.warning(
                    "Refusing to load unreadable mesh metadata file %s (%s); preserving file on disk",
                    self.meta_path,
                    meta_err,
                )
            else:
                self._meta_corrupted = False
                self._meta_unavailable_reason = ""
            if seq_status == "missing":
                if meta_status == "ok" and meta_doc is not None:
                    try:
                        self._load_meta_fields_locked(meta_doc)
                    except (ValueError, TypeError) as exc:
                        self._meta_corrupted = True
                        self._meta_unavailable_reason = f"invalid mesh metadata ({self.meta_path}): {exc}"
                        self._meta_dirty = False
                        self._last_meta_raw = None
                        _LOG.warning(
                            "Refusing to load invalid mesh metadata file %s (%s); preserving file on disk",
                            self.meta_path,
                            exc,
                        )
                    else:
                        self._addr_cache.clear()
                        self._rev += 1
                        meta_payload, _ = self._build_meta_snapshot_locked()
                        self._last_meta_raw = _serialize_payload(meta_payload)
                        self._meta_dirty = False
                self._loaded = True
                return

            assert doc is not None
            if isinstance(doc.get("iv_index"), int) and not isinstance(doc.get("iv_index"), bool):
                self.iv_index = max(0, int(doc["iv_index"])) & 0xFFFFFFFF
            if isinstance(doc.get("iv_update_in_progress"), bool):
                self.iv_update_in_progress = bool(doc["iv_update_in_progress"])
            if (
                isinstance(doc.get("unicast_address"), int)
                and not isinstance(doc.get("unicast_address"), bool)
                and 1 <= int(doc["unicast_address"]) <= 0x7FFF
            ):
                self.unicast_address = int(doc["unicast_address"])
            if isinstance(doc.get("seq"), int) and not isinstance(doc.get("seq"), bool):
                self.seq = max(1, int(doc["seq"]) & 0xFFFFFF)

            is_v2 = doc.get("schema") == 2
            src_meta = meta_doc if (meta_status == "ok" and meta_doc is not None) else (doc if not is_v2 else {})
            if src_meta:
                try:
                    self._load_meta_fields_locked(src_meta)
                except (ValueError, TypeError) as exc:
                    if src_meta is meta_doc:
                        self._meta_corrupted = True
                        self._meta_unavailable_reason = f"invalid mesh metadata ({self.meta_path}): {exc}"
                        self._meta_dirty = False
                        self._last_meta_raw = None
                        _LOG.warning(
                            "Refusing to load invalid mesh metadata file %s (%s); preserving file on disk",
                            self.meta_path,
                            exc,
                        )
                    else:
                        _LOG.warning("Ignoring invalid legacy mesh metadata in %s (%s)", self.path, exc)

            self._addr_cache.clear()
            self._rev += 1
            self._loaded = True
            self._persisted_seq = self.seq
            self._reserved_seq = self.seq
            self._target_reserved_seq = self.seq
            self._persisted_iv = self.iv_index
            self._persisted_unicast = self.unicast_address
            self._seq_unfsynced = False
            self._meta_unfsynced = False
            if is_v2:
                self._legacy_migrated = False
                self._seq_dirty = False
                seq_payload, _, _, _, _ = self._build_seq_snapshot_locked()
                self._last_seq_raw = _serialize_payload(seq_payload)
            else:
                self._legacy_migrated = True
                self._seq_dirty = True
                self._last_seq_raw = None
            if meta_status == "ok" and meta_doc is not None:
                meta_payload, _ = self._build_meta_snapshot_locked()
                self._last_meta_raw = _serialize_payload(meta_payload)
                self._meta_dirty = False
            elif not is_v2 and bool(self.devices or self.proxy_health_seeds or self.runtime_stats):
                self._meta_dirty = True
                self._last_meta_raw = None
            else:
                self._meta_dirty = False
