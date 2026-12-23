# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'sources' == '__init__' else _il.import_module('.sources', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

_LOG = logging.getLogger(__name__)
_EID_KEY = re.compile(r"^eid_([0-9a-fA-F]{4})$")
_XHUB_BIN_HDR = struct.Struct("<BBbH")
_UUID_META_TTL_S = 60.0
_CB_FILTER_UUID_STRS = ("FE95", "FCD2", "181C", "181E", "1828", "1827", "FDCD", "181A", "FD3D")
MESH_PROXY_UUID128 = "00001828-0000-1000-8000-00805f9b34fb"
MESH_PROV_UUID128 = "00001827-0000-1000-8000-00805f9b34fb"
QINGPING_UUID128 = "0000fdcd-0000-1000-8000-00805f9b34fb"
ATC_PVVX_UUID128 = "0000181a-0000-1000-8000-00805f9b34fb"
SWITCHBOT_UUID128 = "0000fd3d-0000-1000-8000-00805f9b34fb"
_RELEVANT_UUID16 = frozenset({
    0xFE95, 0xFCD2, 0x181C, 0x181E, 0x1828, 0x1827,
    QINGPING_UUID16, ATC_PVVX_UUID16, SWITCHBOT_UUID16,
})
_UUID_STR_TO_16: dict[str, int] = {
    **BTHOME_UUID128_TO_16,
    FE95_UUID128: 0xFE95,
    MESH_PROXY_UUID128: 0x1828,
    MESH_PROV_UUID128: 0x1827,
    QINGPING_UUID128: QINGPING_UUID16,
    ATC_PVVX_UUID128: ATC_PVVX_UUID16,
    SWITCHBOT_UUID128: SWITCHBOT_UUID16,
    "fe95": 0xFE95,
    "fcd2": 0xFCD2,
    "181c": 0x181C,
    "181e": 0x181E,
    "1828": 0x1828,
    "1827": 0x1827,
    "fdcd": QINGPING_UUID16,
    "181a": ATC_PVVX_UUID16,
    "fd3d": SWITCHBOT_UUID16,
}
class SourceUnavailable(RuntimeError):
    """The optional dependency for this source is not installed."""
_CB_ARP_FN: Any = None
_CB_UUIDS: tuple[Any, ...] | None = None
def _macos_autorelease_pool() -> Any:
    """Return ``objc.autorelease_pool`` on macOS to release CoreBluetooth Cocoa objects promptly."""
    global _CB_ARP_FN
    if sys.platform != "darwin":
        return None
    if _CB_ARP_FN is not None:
        return _CB_ARP_FN
    mod = sys.modules.get("objc")
    if mod is not None:
        _CB_ARP_FN = getattr(mod, "autorelease_pool", None)
        return _CB_ARP_FN
    try:
        import objc  # type: ignore[import-not-found]

        _CB_ARP_FN = getattr(objc, "autorelease_pool", None)
    except Exception:
        return None
    return _CB_ARP_FN
def _install_macos_autorelease_loop(loop: Any) -> bool:
    """Wrap ``loop._run_once`` inside ``objc.autorelease_pool()`` on macOS (idempotent)."""
    arp = _macos_autorelease_pool()
    run_once = getattr(loop, "_run_once", None)
    if arp is None or not callable(run_once) or getattr(loop, "_uh_arp_installed", False):
        return False

    def _wrapped_run_once(_orig: Any = run_once, _pool: Any = arp) -> Any:
        with _pool():
            return _orig()

    try:
        loop._run_once = _wrapped_run_once
        loop._uh_arp_installed = True
        return True
    except (AttributeError, TypeError):
        return False
def _cb_target_uuids() -> tuple[Any, ...] | None:
    global _CB_UUIDS
    if sys.platform != "darwin":
        return None
    if _CB_UUIDS is not None:
        return _CB_UUIDS
    mod = sys.modules.get("CoreBluetooth")
    if mod is not None:
        cb_cls = getattr(mod, "CBUUID", None)
        fn = getattr(cb_cls, "UUIDWithString_", None) if cb_cls is not None else None
        if callable(fn):
            try:
                _CB_UUIDS = tuple(fn(u) for u in _CB_FILTER_UUID_STRS)
                return _CB_UUIDS
            except Exception:
                return None
        return None
    try:
        from CoreBluetooth import CBUUID  # type: ignore[import-not-found]

        _CB_UUIDS = tuple(CBUUID.UUIDWithString_(u) for u in _CB_FILTER_UUID_STRS)
    except Exception:
        return None
    return _CB_UUIDS
def _install_cb_service_data_filter(scanner: Any) -> None:
    """Filter CoreBluetooth ads on CBUUIDs inside ``objc.autorelease_pool()`` before Bleak marshaling."""
    backend = getattr(scanner, "_backend", None)
    manager = getattr(backend, "_manager", None)
    cb_map = getattr(manager, "callbacks", None)
    if not isinstance(cb_map, dict) or not cb_map:
        return
    arp = _macos_autorelease_pool()
    uuids = _cb_target_uuids()
    has_pool = callable(arp)
    for key, orig_cb in list(cb_map.items()):
        if not callable(orig_cb) or getattr(orig_cb, "_uh_sd_filtered", False):
            continue

        def _dispatch(
            p: Any,
            a: Any,
            r: Any,
            _orig: Any = orig_cb,
            _uuids: tuple[Any, ...] | None = uuids,
        ) -> Any:
            obj_for_key = getattr(a, "objectForKey_", None)
            if obj_for_key is not None:
                sd = obj_for_key("kCBAdvDataServiceData")
                suuids = obj_for_key("kCBAdvDataServiceUUIDs")
                if not sd and not suuids:
                    return None
                sd_get = getattr(sd, "objectForKey_", None) if sd else None
                if sd_get is not None and _uuids is not None:
                    matched = any(sd_get(u) is not None for u in _uuids)
                    if not matched and suuids is not None:
                        matched = any(
                            "1827" in str(u).upper() or "1828" in str(u).upper()
                            for u in suuids
                        )
                    if not matched:
                        return None
                elif not sd and suuids is not None:
                    if not any("1827" in str(u).upper() or "1828" in str(u).upper() for u in suuids):
                        return None
                return _orig(p, a, r)
            if isinstance(a, dict):
                sd = a.get("kCBAdvDataServiceData")
                suuids = a.get("kCBAdvDataServiceUUIDs") or ()
                if not sd and not suuids:
                    return None
                matched = False
                if isinstance(sd, dict):
                    for k in sd:
                        ks = str(k).upper()
                        if any(t in ks for t in _CB_FILTER_UUID_STRS):
                            matched = True
                            break
                if not matched and suuids:
                    matched = any(
                        "1827" in str(u).upper() or "1828" in str(u).upper()
                        for u in suuids
                    )
                if not matched:
                    return None
                return _orig(p, a, r)
            return _orig(p, a, r)

        if has_pool:
            def _filtered(
                p: Any,
                a: Any,
                r: Any,
                _pool: Any = arp,
                _fn: Any = _dispatch,
            ) -> Any:
                with _pool():
                    return _fn(p, a, r)
        else:
            def _filtered(
                p: Any,
                a: Any,
                r: Any,
                _fn: Any = _dispatch,
            ) -> Any:
                return _fn(p, a, r)

        _filtered._uh_sd_filtered = True  # type: ignore[attr-defined]
        cb_map[key] = _filtered
def _clear_seen_devices(scanner: Any) -> None:
    """Clear Bleak's ``_backend.seen_devices`` so Cocoa/device refs are released promptly."""
    seen = getattr(getattr(scanner, "_backend", None), "seen_devices", None)
    if isinstance(seen, dict) and seen:
        seen.clear()
def _service_uuid16(key: Any) -> int | None:
    u16 = uuid_to_u16(key)
    if u16 is not None:
        return u16 if u16 in _RELEVANT_UUID16 else None
    ks = str(key).lower().strip()
    hit = _UUID_STR_TO_16.get(ks)
    if hit is not None:
        return hit if hit in _RELEVANT_UUID16 else None
    if "fe95" in ks:
        return 0xFE95
    if "00001828-" in ks:
        return 0x1828
    if "00001827-" in ks:
        return 0x1827
    return None
def has_bleak() -> bool:
    try:
        import bleak  # noqa: F401
    except Exception:
        return False
    return True
def has_native_macos_ble() -> bool:
    """Return True when running on macOS with the compiled ``MacosBleScanner`` kernel."""
    if sys.platform != "darwin":
        return False
    try:
        from unihome.core.native import get_native_core

        core = get_native_core()
        has_fn = getattr(core, "has_macos_ble", None)
        scanner_cls = getattr(core, "MacosBleScanner", None)
        return bool(callable(has_fn) and has_fn() and scanner_cls is not None)
    except Exception:
        return False
class NativeMacosBleSource:
    """Passive macOS CoreBluetooth scanner backed by ``unihome_core.MacosBleScanner``."""

    __slots__ = (
        "_factory",
        "_fd",
        "_last_err_ts",
        "_loop",
        "_scanner",
        "_start_lock",
        "_timeout_ms",
        "adapter",
        "running",
    )

    def __init__(
        self,
        adapter: BleAdapter,
        *,
        timeout_ms: int = 5000,
        scanner_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.adapter = adapter
        self._timeout_ms = max(100, int(timeout_ms))
        self._factory = scanner_factory
        self._scanner: Any = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._fd: int = -1
        self._start_lock = asyncio.Lock()
        self._last_err_ts: float = -60.0
        self.running: bool = False

    def _resolve_factory(self) -> Callable[..., Any]:
        if self._factory is not None:
            return self._factory
        if sys.platform != "darwin":
            raise SourceUnavailable("native macOS BLE scanner is only supported on macOS")
        try:
            from unihome.core.native import get_native_core

            core = get_native_core()
        except Exception as exc:
            raise SourceUnavailable("unihome_core native kernel is unavailable") from exc
        has_fn = getattr(core, "has_macos_ble", None)
        scanner_cls = getattr(core, "MacosBleScanner", None)
        if not (callable(has_fn) and has_fn() and scanner_cls is not None):
            raise SourceUnavailable("MacosBleScanner is unavailable in unihome_core")
        return scanner_cls

    def _ingest_drained(self, batch: Iterable[tuple[Any, ...]]) -> int:
        now = time.monotonic()
        ingested = 0
        for item in batch:
            address, mac_u64, rssi, local_name, service_uuids, service_data, mfr_data, synth_beacons = item
            if isinstance(mac_u64, int) and not isinstance(mac_u64, bool) and mac_u64 != 0:
                mac = mac_from_int(mac_u64)
            else:
                mac = try_normalize_mac(str(address)) if address else ""

            sdata: dict[int, bytes] = {}
            for u16, raw in service_data or ():
                if isinstance(u16, int) and not isinstance(u16, bool):
                    sdata[u16] = raw if type(raw) is bytes else bytes(raw)
                else:
                    parsed_u16 = _service_uuid16(u16)
                    if parsed_u16 is not None:
                        sdata[parsed_u16] = raw if type(raw) is bytes else bytes(raw)

            parsed_suuids = [
                su if (isinstance(su, int) and not isinstance(su, bool)) else _service_uuid16(su)
                for su in (service_uuids or ())
            ]
            has_1828 = (0x1828 in sdata) or (0x1828 in parsed_suuids)
            fe95_prov = is_fe95_provisioned_raw(sdata.get(0xFE95), mac or "00:00:00:00:00:00") is True
            fresh_reg = bool(mac and self.adapter.has_fresh_registered(mac))
            suppress_bare_1827 = has_1828 or fe95_prov or fresh_reg
            for parsed_su in parsed_suuids:
                if parsed_su == 0x1828 and 0x1828 not in sdata:
                    sdata[0x1828] = b""
                elif parsed_su == 0x1827 and 0x1827 not in sdata and not suppress_bare_1827:
                    sdata[0x1827] = b""

            mdata: dict[int, bytes] = {}
            for cid, raw in mfr_data or ():
                if isinstance(cid, int) and not isinstance(cid, bool):
                    mdata[cid] = raw if type(raw) is bytes else bytes(raw)

            beacons = [
                b_raw
                for raw in (synth_beacons or ())
                if raw
                for b_raw in (raw if type(raw) is bytes else bytes(raw),)
                if not (suppress_bare_1827 and b_raw[0] == 0x00)
            ]
            if not sdata and not mdata and not beacons:
                continue

            rssi_val = rssi if (isinstance(rssi, int) and not isinstance(rssi, bool) and rssi != 127) else -75
            mac_int = (
                mac_u64
                if isinstance(mac_u64, int) and not isinstance(mac_u64, bool) and mac_u64 != 0
                else 0
            )
            if mac_int:
                with contextlib.suppress(Exception):
                    from unihome.net.io_hub import get_io_hub

                    hub = get_io_hub()
                    if hub is not None and callable(getattr(hub, "ingest_external_ble", None)):
                        parts = bytearray()
                        for u16, raw_val in sdata.items():
                            item = bytes((len(raw_val) + 3, 0x16, u16 & 0xFF, (u16 >> 8) & 0xFF)) + raw_val
                            if len(item) <= 255:
                                parts.extend(item)
                        for cid, raw_val in mdata.items():
                            item = bytes((len(raw_val) + 3, 0xFF, cid & 0xFF, (cid >> 8) & 0xFF)) + raw_val
                            if len(item) <= 255:
                                parts.extend(item)
                        for bcn in beacons:
                            if len(bcn) + 1 <= 255:
                                parts.extend(bytes((len(bcn) + 1, 0x2B)) + bcn)
                        if parts:
                            hub.ingest_external_ble(1, mac_int, int(rssi_val), bytes(parts))
            adv = Advertisement(
                mac=mac,
                rssi=rssi_val,
                name=str(local_name or ""),
                service_data=sdata,
                manufacturer_data=mdata,
                mesh_beacons=beacons,
                source_node="local",
                rx_mono=now,
            )
            self.adapter.ingest_advertisement(adv, source_node="local")
            ingested += 1
        return ingested

    def _drain(self) -> int:
        scanner = self._scanner
        if scanner is None:
            return 0
        try:
            batch = scanner.drain()
            if not batch:
                return 0
            return self._ingest_drained(batch)
        except Exception:
            now = time.monotonic()
            if (now - self._last_err_ts) >= 60.0:
                self._last_err_ts = now
                _LOG.exception("native macOS BLE drain failed")
            return 0

    def replay_mesh_proxies(self) -> int:
        """Drain any buffered native CoreBluetooth advertisements (including 0x1827/0x1828)."""
        return self._drain()

    def stats(self) -> dict[str, Any]:
        scanner = self._scanner
        if scanner is None or not hasattr(scanner, "stats"):
            return {}
        try:
            return dict(scanner.stats())
        except Exception:
            return {}

    async def start(self) -> None:
        async with self._start_lock:
            if self.running or self._scanner is not None:
                return
            factory = self._resolve_factory()
            init_task = asyncio.create_task(asyncio.to_thread(factory, timeout_ms=self._timeout_ms))
            try:
                scanner = await init_task
            except BaseException:
                def _stop_abandoned(t: asyncio.Task[Any]) -> None:
                    if t.cancelled():
                        return
                    with contextlib.suppress(Exception):
                        abandoned = t.result()
                        if abandoned is not None:
                            abandoned.stop()

                init_task.add_done_callback(_stop_abandoned)
                raise
            try:
                fd = int(scanner.wakeup_fd())
                if fd < 0:
                    raise SourceUnavailable("MacosBleScanner returned invalid wakeup_fd")
                loop = asyncio.get_running_loop()
                loop.add_reader(fd, self._drain)
            except BaseException:
                with contextlib.suppress(Exception):
                    await finish_cleanup(asyncio.to_thread(scanner.stop))
                raise
            self._scanner = scanner
            self._loop = loop
            self._fd = fd
            self.running = True
            self._drain()

    async def stop(self) -> None:
        async with self._start_lock:
            scanner, self._scanner = self._scanner, None
            loop, self._loop = self._loop, None
            fd, self._fd = self._fd, -1
            self.running = False
            if loop is not None and fd >= 0:
                with contextlib.suppress(Exception):
                    loop.remove_reader(fd)
            if scanner is not None:
                try:
                    stop_fn = scanner.stop
                    if inspect.iscoroutinefunction(stop_fn):
                        await finish_cleanup(stop_fn())
                    else:
                        res = await finish_cleanup(asyncio.to_thread(stop_fn))
                        if asyncio.iscoroutine(res):
                            await finish_cleanup(res)
                except Exception:
                    _LOG.debug("native macOS BLE scanner stop failed", exc_info=True)
