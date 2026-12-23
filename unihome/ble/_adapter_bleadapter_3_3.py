# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'adapter' == '__init__' else _il.import_module('.adapter', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _BleAdapterSplitMixin3:
    __slots__ = ()

    # ---- mesh --------------------------------------------------------------

    def set_mesh(self, decoder: meshmod.MeshDecoder, nodes: Iterable[MeshNode]) -> None:
        """Attach a Mesh network (keys come from the cloud sync, supplied by the daemon)."""
        self._mesh = decoder
        nodes_list = list(nodes)
        elem_nodes: dict[int, MeshNode] = {}
        elem_idx_map: dict[int, int] = {}
        for n in nodes_list:
            span = max(1, min(16, int(getattr(n, "ele_num", 1) or 1)))
            for idx in range(span):
                addr = n.address + idx
                if addr not in elem_nodes or idx == 0:
                    elem_nodes[addr] = n
                    elem_idx_map[addr] = idx
        self._mesh_nodes = elem_nodes
        self._mesh_elem_idx = elem_idx_map
        macs = self._compute_mesh_macs()
        self._sync_tracked_macs()
        if self._mesh_nodes_listeners:
            for cb in tuple(self._mesh_nodes_listeners):
                try:
                    cb(macs)
                except Exception:
                    now_err = time.monotonic()
                    if (now_err - self._last_mesh_err_ts) >= 60.0:
                        self._last_mesh_err_ts = now_err
                        _LOG.exception("mesh nodes listener failed")
    def _record_mesh_proxy_obs(
        self,
        node: MeshNode,
        source_node: str,
        rssi: int | None,
        ttl: int,
        adv_mac: str,
        *,
        won_dedup: bool,
    ) -> None:
        node_mac = try_normalize_mac(getattr(node, "mac", "")) if getattr(node, "mac", "") else ""
        rx_mac = try_normalize_mac(adv_mac) if adv_mac else ""
        if rx_mac:
            self._unknown_seen.pop(rx_mac, None)
            if won_dedup:
                self._note_registered_seen(rx_mac, time.monotonic())
        if node_mac:
            self._unknown_seen.pop(node_mac, None)
            if won_dedup and node_mac != rx_mac:
                self._note_registered_seen(node_mac, time.monotonic())
        if node_mac:
            obs_key = node_mac if rx_mac == node_mac else node.did
        elif rx_mac and ttl >= 5:
            obs_key = rx_mac
        else:
            obs_key = node.did
        if not rx_mac or (node_mac and rx_mac == node_mac) or ttl >= 5:
            self._record_proxy_obs(obs_key, source_node, rssi, ttl=ttl, won_dedup=won_dedup)
            if node_mac and obs_key != node.did:
                self._record_proxy_obs(node.did, source_node, rssi, ttl=ttl, won_dedup=won_dedup)
    def ingest_mesh_pdu(
        self,
        pdu: bytes,
        source: TransportKind | None = None,
        *,
        source_node: str = "",
        rssi: int | None = None,
        adv_mac: str = "",
    ) -> int:
        if self._mesh is None or not self.settings.enabled:
            return 0
        n = 0
        msgs = self._mesh.ingest_network_pdu(pdu)
        if not msgs:
            hit = getattr(self._mesh, "_last_dedup_hit", None)
            if hit is not None and source_node:
                hit_src, hit_ttl = hit
                node = self._mesh_nodes.get(hit_src)
                if node is not None:
                    self._record_mesh_proxy_obs(
                        node, source_node, rssi, hit_ttl, adv_mac, won_dedup=False
                    )
            return 0
        for m in msgs:
            self.stats["mesh_messages"] += 1
            for cb in tuple(self._mesh_listeners):
                try:
                    cb(m, source_node)
                except Exception:
                    now_err = time.monotonic()
                    if (now_err - self._last_mesh_err_ts) >= 60.0:
                        self._last_mesh_err_ts = now_err
                        _LOG.exception("mesh listener failed")
            node = self._mesh_nodes.get(m.src)
            if node is None:
                self.stats["unknown_device"] += 1
                continue
            elem_idx = self._mesh_elem_idx.get(m.src, 0)
            self._record_mesh_proxy_obs(node, source_node, rssi, m.ttl, adv_mac, won_dedup=True)
            pub = self._publish_mesh(node, m, source, elem_idx=elem_idx)
            if pub > 0:
                self._emit_avail_online(node.did, source if source is not None else TransportKind.BLE)
            n += pub
        return n
    def _publish_prop(self, did: str, siid: int, piid: int, value: Any, source: TransportKind) -> int:
        self.bus.publish(busmod.PROP, PropValue(PropKey(did, siid, piid), value, source=source))
        return 1
    def _publish_mesh(
        self,
        node: MeshNode,
        m: meshmod.MeshMessage,
        source: TransportKind | None,
        *,
        elem_idx: int = 0,
    ) -> int:
        src = source if source is not None else TransportKind.BLE
        d = m.data
        if m.kind == "miot_status":
            fmt = node.formats.get((d["siid"], d["piid"]), "")
            v = meshmod.decode_miot_value(fmt, d["raw"], miot_type=d.get("miot_type"))
            return self._publish_prop(node.did, d["siid"], d["piid"], v, src) if v is not None else 0
        if m.kind == "miot_event":
            self.bus.publish(busmod.EVENT, Event(node.did, d["siid"], d["eiid"],
                                                 [{"raw": d["raw"].hex()}], source=src))
            return 1
        if m.kind == "onoff":
            return self._publish_prop(node.did, 2 + elem_idx, 1, d["on"], src)
        pct_scale = meshmod.is_pct_sig_lightness_model(getattr(node, "model", ""))
        if m.kind in ("lightness", "ctl"):
            raw_l = int(d["lightness"])
            u16_seen = getattr(self, "_sig_u16_seen", None)
            if u16_seen is None:
                u16_seen = set()
                self._sig_u16_seen = u16_seen
            last_bri = getattr(self, "_last_mesh_bri", None)
            if last_bri is None:
                last_bri = {}
                self._last_mesh_bri = last_bri
            raw_u16_spec = meshmod.sig_lightness_uses_raw_u16(
                node.formats, getattr(node, "prop_ranges", None), (2, 2)
            )
            suppress_bri = False
            if not pct_scale and not raw_u16_spec:
                if raw_l > 100:
                    u16_seen.add(node.did)
                elif (
                    "target_lightness" not in d
                    and 1 <= raw_l <= 100
                    and last_bri.get(node.did, 0) > 1
                    and node.did in u16_seen
                ):
                    suppress_bri = True
            elif raw_l > 100:
                pct_scale = False
            if m.kind == "lightness":
                if suppress_bri:
                    return 0
                bri = meshmod.sig_lightness_to_miot(
                    raw_l, node.formats, getattr(node, "prop_ranges", None), (2, 2), pct_scale=pct_scale
                )
                last_bri[node.did] = int(bri)
                return self._publish_prop(node.did, 2, 2, bri, src)
            if suppress_bri:
                return self._publish_prop(node.did, 2, 3, d["temperature"], src)
            bri = meshmod.sig_lightness_to_miot(
                raw_l, node.formats, getattr(node, "prop_ranges", None), (2, 2), pct_scale=pct_scale
            )
            last_bri[node.did] = int(bri)
            return (
                self._publish_prop(node.did, 2, 2, bri, src)
                + self._publish_prop(node.did, 2, 3, d["temperature"], src)
            )
        if m.kind == "ctl_temp":
            return self._publish_prop(node.did, 2, 3, d["temperature"], src)
        if m.kind == "light_hsl":
            bri = meshmod.sig_lightness_to_miot(
                d["lightness"], node.formats, getattr(node, "prop_ranges", None), (2, 2)
            )
            return (
                self._publish_prop(node.did, 2, 2, bri, src)
                + self._publish_prop(node.did, 2, 4, d["rgb"], src)
            )
        return 0
