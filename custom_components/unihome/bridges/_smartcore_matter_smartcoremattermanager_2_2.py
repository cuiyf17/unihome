from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'smartcore_matter' == '__init__' else _il.import_module('.smartcore_matter', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _SmartCoreMatterManagerSplitMixin2:
    __slots__ = ()

    def _cached_offline_pairing(
        self, passcode: int, discriminator: int, vendor_id: int, product_id: int
    ) -> dict[str, Any]:
        key = (passcode, discriminator, vendor_id, product_id)
        cached = self._pairing_cache.get(key)
        if cached is not None:
            return dict(cached)
        nat = self.omni._native or get_native_core()
        bundle = dict(
            nat.matter_generate_pairing_py(passcode, discriminator, vendor_id, product_id)
        )
        if len(self._pairing_cache) >= 16:
            self._pairing_cache.clear()
        self._pairing_cache[key] = bundle
        return dict(bundle)
    def status(self, *, include_qr: bool = True) -> dict[str, Any]:
        pairing: dict[str, Any] = {}
        fabrics: list[dict[str, Any]] = []
        metrics: dict[str, Any] = {}
        if self._server is not None:
            pairing = dict(self._server.pairing_info())
            fabrics = [dict(x) for x in self._server.list_fabrics()]
            metrics = dict(self._server.metrics())
        else:
            with suppress(Exception):
                cfg = self._config or _default_matter_cfg(self.hass)
                raw_pin = cfg.get("passcode")
                raw_disc = cfg.get("discriminator")
                raw_vid = cfg.get("vendor_id")
                raw_pid = cfg.get("product_id")
                pairing = self._cached_offline_pairing(
                    int(20202021 if raw_pin is None else raw_pin),
                    int(3840 if raw_disc is None else raw_disc),
                    int(0xFFF1 if raw_vid is None else raw_vid),
                    int(0x8000 if raw_pid is None else raw_pid),
                )
        if not include_qr and pairing:
            pairing = {k: v for k, v in pairing.items() if k not in ("qr_svg", "setup_qr_svg")}
        raw_lp = metrics.get("listen_port")
        if raw_lp is None:
            raw_lp = self._config.get("listen_port")
        listen_port = int(5540 if raw_lp is None else raw_lp)
        return {
            "enabled": bool(self._config.get("enabled", False)),
            "running": self._running,
            "listen_port": listen_port,
            "node_label": str(self._config.get("node_label") or "UniHome SmartCore Bridge"),
            "storage_path": str(self._config.get("storage_path") or ""),
            "strip_global_ipv6": bool(self._config.get("strip_global_ipv6", True)),
            "filter": dict(self._config.get("filter") or {}),
            "imported_from_hamh": self._config.get("imported_from_hamh"),
            "port_conflict": self._last_port_conflict,
            "pairing": pairing,
            "fabrics": fabrics,
            "metrics": metrics,
        }
