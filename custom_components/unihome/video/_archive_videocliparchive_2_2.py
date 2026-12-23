from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'archive' == '__init__' else _il.import_module('.archive', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _VideoClipArchiveSplitMixin2:
    __slots__ = ()

    async def async_sync(
        self,
        *,
        did: str | None = None,
        lookback_h: int = 24,
        limit: int = 12,
        skip_if_busy: bool = False,
        session: Any = None,
    ) -> dict[str, Any]:
        """Download newly completed SmartCamera event clips and enforce capacity caps."""
        if skip_if_busy and self._lock.locked():
            return {"ok": True, "busy": True, "saved": 0, "skipped": 0, "errors": 0}
        try:
            async with self._lock:
                cfg = self.config()
                self._sync_dir_key(str(cfg.get("storage_dir") or ""))
                dir_gen = self._dir_gen
                if not self.manager.xiaomi.is_ready():
                    _LOG.debug("video archive sync skipped: xiaomi_auth_unready (did=%s)", did or "*")
                    return {"ok": True, "saved": 0, "skipped": 0, "errors": 0, "reason": "xiaomi_auth_unready"}
                root = await run_blocking(self.hass, resolve_archive_dir, self.hass, cfg["storage_dir"], validate_writable=True)
                ensure_clip_view_registered(self.hass)
                if self._dir_gen != dir_gen:
                    _LOG.debug("video archive sync aborted: storage_dir changed during probe")
                    return {"ok": True, "saved": 0, "skipped": 0, "errors": 0}
                await self._ensure_seen_loaded(root)

                targets = self._target_entries(only_did=did)
                if not targets:
                    eligible_count = len(self._eligible_entries())
                    selected_list = cfg.get("devices") or []
                    sel_mode = str(cfg.get("selection_mode") or ("selected" if selected_list else "all")).strip().lower()
                    _LOG.debug(
                        "video archive sync skipped: no target devices (only_did=%s, eligible_count=%d, selection_mode=%s, selected_count=%d)",
                        did or "*",
                        eligible_count,
                        sel_mode,
                        len(selected_list),
                    )
                    return {"ok": True, "saved": 0, "skipped": 0, "errors": 0}

                _LOG.debug(
                    "video archive sync starting: target_count=%d dids=%s lookback_h=%d limit=%d",
                    len(targets),
                    [t[0] for t in targets],
                    lookback_h,
                    limit,
                )

                await self.manager.supervisor.async_has_ffmpeg()
                ffmpeg_bin = self.manager.supervisor.ffmpeg_path
                endpoints = self.manager.xiaomi._endpoints()
                max_clip_bytes = min(_MAX_CLIP_BYTES_HARD, int(cfg["max_mb"]) * 1024 * 1024)

                if session is None:
                    from homeassistant.helpers.aiohttp_client import async_get_clientsession

                    session = async_get_clientsession(self.hass)

                now_ms = int(time.time() * 1000)
                begin_ms = max(0, now_ms - max(1, int(lookback_h)) * 3600_000)
                saved = 0
                skipped = 0
                errors = 0
                last_err = ""

                for t_did, t_name, t_model in targets:
                    sdid = sanitize_did(t_did)
                    try:
                        events = await self.manager.xiaomi.async_list_cloud_events(
                            t_did, t_model, begin_ms=begin_ms, end_ms=now_ms + 60_000, limit=limit
                        )
                    except Exception as err:
                        errors += 1
                        last_err = scrub_media_url(str(err) or type(err).__name__)[:200]
                        _LOG.warning("video archive eventlist failed for %s (%s)", t_did, type(err).__name__)
                        continue

                    _LOG.debug(
                        "video archive eventlist for %s (%s): %d event(s)",
                        t_did,
                        t_model,
                        len(events),
                    )

                    for ev in sorted(events, key=lambda e: int(e.get("create_time_ms") or 0)):
                        fid = str(ev["file_id"])
                        skey = (sdid, fid)
                        dur_s = float(ev.get("duration_s") or 0.0)
                        is_over = bool(ev.get("is_over", True))
                        create_ms = int(ev.get("create_time_ms") or 0)
                        if not is_over and create_ms > 0 and (now_ms - create_ms) < 120_000:
                            self._schedule_debounced_sync(t_did, _INCOMPLETE_RETRY_S)
                            skipped += 1
                            continue
                        if skey in self._deleted_fids:
                            skipped += 1
                            continue
                        prev = self._seen.get(skey)
                        if prev is not None:
                            prev_dur, prev_over = prev
                            if prev_over or (dur_s < prev_dur + 2.0 and not is_over):
                                skipped += 1
                                continue
                        elif create_ms > 0:
                            disk_state = await run_blocking(
                                self.hass, _read_disk_clip_state_sync, root, sdid, create_ms, fid
                            )
                            if disk_state is not None:
                                disk_dur, disk_over = disk_state
                                if disk_over or (dur_s < disk_dur + 2.0 and not is_over):
                                    self._record_seen(sdid, fid, disk_dur, disk_over)
                                    skipped += 1
                                    continue
                        try:
                            saved_row = await self._download_and_save_clip(
                                root=root,
                                ev=ev,
                                name=t_name,
                                endpoints=endpoints,
                                ffmpeg_bin=ffmpeg_bin,
                                max_clip_bytes=max_clip_bytes,
                                save_thumb=bool(cfg["save_thumbnail"]),
                                sess=session,
                            )
                        except asyncio.CancelledError:
                            raise
                        except _ClipDeletedError:
                            skipped += 1
                            continue
                        except Exception as err:
                            errors += 1
                            last_err = scrub_media_url(str(err) or type(err).__name__)[:200]
                            _LOG.warning(
                                "video archive clip download failed for %s (%s)",
                                t_did,
                                type(err).__name__,
                            )
                            continue

                        if skey in self._deleted_fids:
                            skipped += 1
                            continue
                        if self._dir_gen != dir_gen:
                            return {"ok": True, "saved": saved, "skipped": skipped, "errors": errors}
                        saved += 1
                        self._record_seen(sdid, fid, dur_s, is_over)
                        existing_latest = self._last_clip_by_did.get(t_did) or self._last_clip_by_did.get(sdid)
                        new_ts = int(saved_row["create_time_ms"] or 0)
                        if existing_latest is None or new_ts >= int(existing_latest.get("create_time_ms") or 0):
                            self._last_clip_by_did[t_did] = {
                                "create_time_ms": saved_row["create_time_ms"],
                                "event_type": saved_row["event_type"],
                                "media_content_id": saved_row["media_content_id"],
                                "duration_s": saved_row["duration_s"],
                            }
                        self.manager.xiaomi.invalidate_still(t_did)
                        self._notify_camera_state(t_did)

                        bus = getattr(self.hass, "bus", None)
                        fire = getattr(bus, "async_fire", None)
                        if callable(fire):
                            fire(
                                EVENT_CLIP_SAVED,
                                {
                                    "did": t_did,
                                    "name": t_name,
                                    "model": t_model,
                                    "entity_id": self._find_camera_entity_id(t_did),
                                    "file_id": fid,
                                    "event_type": saved_row["event_type"],
                                    "create_time_ms": saved_row["create_time_ms"],
                                    "duration_s": saved_row["duration_s"],
                                    "size_bytes": saved_row["size_bytes"],
                                    "filename": saved_row["filename"],
                                    "path": saved_row["path"],
                                    "media_content_id": saved_row["media_content_id"],
                                    "thumbnail_url": saved_row["thumbnail_url"],
                                },
                            )

                prune_res = await self.async_prune()
                self._last_sync_at = time.time()
                self._last_error = last_err if errors > 0 else ""
                return {
                    "ok": True,
                    "saved": saved,
                    "skipped": skipped,
                    "errors": errors,
                    "pruned": prune_res,
                }
        finally:
            if (
                not self._stopped
                and (self._pending_sync_all or self._pending_sync_dids)
                and self.config()["enabled"]
            ):
                self._schedule_followup_sync(delay_s=0.0)
    async def async_prune(self) -> dict[str, int]:
        """Run retention cleanup on the current archive directory."""
        cfg = self.config()
        root = await run_blocking(self.hass, resolve_archive_dir, self.hass, cfg["storage_dir"], validate_writable=False)

        def _run() -> tuple[dict[str, int], dict[str, dict[str, Any] | None]]:
            affected: dict[str, dict[str, Any] | None] = {}
            res = prune_archive_sync(
                root,
                max_mb=int(cfg["max_mb"]),
                max_days=int(cfg["max_days"]),
                max_files=int(cfg["max_files"]),
                device_overrides=cfg.get("device_overrides") or None,
                affected_out=affected,
            )
            return res, affected

        res, affected = await run_blocking(self.hass, _run)
        for sdid, newest in affected.items():
            self._set_last_clip_for_did(sdid, newest)
        return res
    async def async_resolve_clip_file(self, did: str, filename: str) -> tuple[Path, str] | None:
        """Resolve one archived ``.mp4`` or ``.jpg`` file path safely inside executor."""
        cfg = self.config()
        root = await run_blocking(self.hass, resolve_archive_dir, self.hass, cfg["storage_dir"], validate_writable=False)
        return await run_blocking(self.hass, resolve_clip_file_sync, root, did, filename)
    async def async_delete_clip(self, did: str, filename: str) -> bool:
        """Delete one archived ``.mp4`` clip and its paired thumbnail/metadata."""
        cfg = self.config()
        root = await run_blocking(self.hass, resolve_archive_dir, self.hass, cfg["storage_dir"], validate_writable=False)
        async with self._io_lock:
            deleted, fid, newest = await run_blocking(
                self.hass, _delete_clip_with_meta_sync, root, did, filename
            )
            if deleted:
                if fid:
                    dkey = (sanitize_did(did), fid)
                    self._seen.pop(dkey, None)
                    self._deleted_fids[dkey] = None
                    while len(self._deleted_fids) > _MAX_DELETED_CLIPS:
                        self._deleted_fids.pop(next(iter(self._deleted_fids)), None)
                self._set_last_clip_for_did(did, newest)
        return deleted
    async def async_list_clips(
        self,
        *,
        did: str | None = None,
        limit: int = 60,
        signed: bool = True,
    ) -> list[dict[str, Any]]:
        """List archived clips newest-first with signed playback/thumbnail URLs."""
        ensure_clip_view_registered(self.hass)
        cfg = self.config()
        root = await run_blocking(
            self.hass,
            resolve_archive_dir,
            self.hass,
            cfg["storage_dir"],
            validate_writable=False,
        )
        clips = await run_blocking(
            self.hass,
            _scan_clips_sync,
            root,
            limit=limit,
            did_filter=did,
        )
        out: list[dict[str, Any]] = []
        for c in clips:
            sdid = str(c["did"])
            stem = str(c["stem"])
            mp4_url = f"{CLIP_VIEW_URL_PREFIX}/{sdid}/{c['filename']}"
            thumb_url = f"{CLIP_VIEW_URL_PREFIX}/{sdid}/{stem}.jpg" if c.get("has_thumb") else ""
            if signed:
                mp4_url = _sign_clip_url(self.hass, mp4_url)
                if thumb_url:
                    thumb_url = _sign_clip_url(self.hass, thumb_url)
            out.append({
                "did": sdid,
                "filename": c["filename"],
                "stem": stem,
                "name": c["name"],
                "model": c["model"],
                "event_type": c["event_type"],
                "create_time_ms": c["create_time_ms"],
                "duration_s": c["duration_s"],
                "is_over": c["is_over"],
                "size_bytes": c["size_bytes"],
                "has_thumb": c["has_thumb"],
                "url": mp4_url,
                "thumb_url": thumb_url,
                "media_content_id": c["media_content_id"],
            })
        return out
    async def async_status(self) -> dict[str, Any]:
        """Return archive settings, disk usage, ffmpeg readiness, and per-device stats."""
        cfg = self.config()
        await self.manager.supervisor.async_has_ffmpeg()
        snap = await run_blocking(self.hass, _storage_probe_sync, self.hass, cfg["storage_dir"])
        by_did = snap.get("by_did") or {}
        selected_set = set(cfg.get("devices") or [])
        mode = str(cfg.get("selection_mode") or ("selected" if selected_set else "all")).strip().lower()
        overrides = cfg.get("device_overrides") or {}
        eligible_rows: list[dict[str, Any]] = []
        eligible_sdids: set[str] = set()
        eligible_by_sdid: dict[str, str] = {}
        for dev in self.eligible_devices():
            sdid = dev["sanitized_did"]
            eligible_sdids.add(sdid)
            eligible_by_sdid[sdid] = dev["did"]
            per_dev = by_did.get(sdid) or {}
            eligible_rows.append({
                **dev,
                "selected": mode == "all" or dev["did"] in selected_set,
                "clip_count": int(per_dev.get("clip_count") or 0),
                "total_bytes": int(per_dev.get("total_bytes") or 0),
                "last_clip_time_ms": int(per_dev.get("last_clip_time_ms") or 0),
                "last_event_type": str(per_dev.get("last_event_type") or ""),
                "override": dict(overrides.get(dev["did"]) or {}),
            })
        for c in snap.get("clips") or ():
            sdid = str(c.get("did") or "")
            if not sdid:
                continue
            summary = {
                "create_time_ms": c.get("create_time_ms") or 0,
                "event_type": c.get("event_type") or "Event",
                "media_content_id": c.get("media_content_id") or "",
                "duration_s": c.get("duration_s") or 0.0,
            }
            self._last_clip_by_did.setdefault(sdid, summary)
            raw_did = eligible_by_sdid.get(sdid)
            if raw_did and raw_did != sdid:
                self._last_clip_by_did.setdefault(raw_did, summary)
        archived_only = [
            dict(row)
            for sdid, row in sorted(by_did.items())
            if sdid not in eligible_sdids
        ]
        return {
            "config": cfg,
            "resolved_dir": snap["resolved_dir"],
            "default_dir": snap["default_dir"],
            "clip_count": snap["clip_count"],
            "total_bytes": snap["total_bytes"],
            "disk_free_bytes": snap["disk_free_bytes"],
            "disk_total_bytes": snap["disk_total_bytes"],
            "ffmpeg_available": bool(self.manager.supervisor.ffmpeg_path),
            "last_sync_at": self._last_sync_at,
            "last_error": self._last_error,
            "eligible_devices": eligible_rows,
            "archived_only_devices": archived_only,
            "by_did": by_did,
            "busy": self._lock.locked(),
        }
    async def async_device_summary(self, did: str) -> dict[str, Any]:
        """Return archive quota, clip count, and latest clip summary for one camera did."""
        cfg = self.config()
        sdid = sanitize_did(did)
        snap = await run_blocking(
            self.hass,
            _storage_probe_sync,
            self.hass,
            cfg["storage_dir"],
            did_filter=sdid,
            limit=1,
        )
        eligible_map = {d: (n, m) for d, n, m in self._eligible_entries()}
        is_eligible = did in eligible_map
        selected_list = cfg.get("devices") or []
        mode = str(cfg.get("selection_mode") or ("selected" if selected_list else "all")).strip().lower()
        is_selected = is_eligible and (mode == "all" or did in selected_list)
        per_dev = (snap.get("by_did") or {}).get(sdid) or {}
        return {
            "did": did,
            "sanitized_did": sdid,
            "name": eligible_map[did][0] if is_eligible else str(per_dev.get("name") or did),
            "model": eligible_map[did][1] if is_eligible else str(per_dev.get("model") or ""),
            "entity_id": self._find_camera_entity_id(did),
            "eligible": is_eligible,
            "enabled": bool(cfg.get("enabled", False)),
            "selection_mode": mode,
            "selected": is_selected,
            "override": dict((cfg.get("device_overrides") or {}).get(did) or {}),
            "clip_count": int(per_dev.get("clip_count") or 0),
            "total_bytes": int(per_dev.get("total_bytes") or 0),
            "last_clip_time_ms": int(per_dev.get("last_clip_time_ms") or 0),
            "last_event_type": str(per_dev.get("last_event_type") or ""),
            "last_filename": str(per_dev.get("last_filename") or ""),
        }
    def last_clip(self, did: str) -> dict[str, Any] | None:
        """Return metadata of the most recently archived clip for *did* if known."""
        return self._last_clip_by_did.get(did) or self._last_clip_by_did.get(sanitize_did(did))
