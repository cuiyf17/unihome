# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mesh' == '__init__' else _il.import_module('.mesh', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _MeshDecoderSplitMixin1:
    __slots__ = ()

    def has_pending_segment_acks(self) -> bool:
        """Return True when queued Segment Acks/retransmits or due partial RX acks exist."""
        if self._pending_seg_acks:
            return True
        if self._segs:
            now = time.monotonic()
            for seg in self._segs.values():
                if (now - seg.created_at) >= _SEG_PARTIAL_ACK_AFTER_S:
                    return True
        return False
    def pop_pending_segment_acks(self) -> list[bytes]:
        """Drain queued inbound Segment Acks and selective TX segment retransmits."""
        now: float | None = None
        if self._segs:
            now = time.monotonic()
            self._prune_stale_segments(now)
        if self._recent_ind_acks:
            if now is None:
                now = time.monotonic()
            cutoff = now - _IND_ACK_DEDUP_S
            for k in [k for k, (_, ts) in self._recent_ind_acks.items() if ts <= cutoff]:
                del self._recent_ind_acks[k]
        if not self._pending_seg_acks:
            return []
        out = list(self._pending_seg_acks)
        self._pending_seg_acks.clear()
        return out
    def requeue_pending_segment_acks(self, ack_pdus: Iterable[bytes]) -> None:
        """Re-enqueue Segment Acks after a failed or dropped transmission."""
        items = [pdu for pdu in ack_pdus if pdu and pdu not in self._pending_seg_acks]
        if items:
            self._pending_seg_acks.extendleft(reversed(items))
    def _enqueue_seg_ack(self, ack_pdu: bytes) -> None:
        if ack_pdu and ack_pdu not in self._pending_seg_acks:
            self._pending_seg_acks.append(ack_pdu)
    def _get_completed_rx_ack(self, ack_key: tuple[int, int, int, int], now: float) -> bytes | None:
        entry = self._completed_rx_acks.get(ack_key)
        if entry is None:
            return None
        ack_pdu, ts = entry
        if (now - ts) >= _COMPLETED_RX_ACK_TTL_S:
            del self._completed_rx_acks[ack_key]
            return None
        return ack_pdu
    def _store_completed_rx_ack(
        self, ack_key: tuple[int, int, int, int], ack_pdu: bytes, raw_pdus: Iterable[bytes], now: float
    ) -> None:
        cutoff = now - _COMPLETED_RX_ACK_TTL_S
        for k in [k for k, (_, ts) in self._completed_rx_acks.items() if ts <= cutoff]:
            del self._completed_rx_acks[k]
        while len(self._completed_rx_acks) >= _COMPLETED_RX_ACK_CACHE_MAX:
            del self._completed_rx_acks[next(iter(self._completed_rx_acks))]
        self._completed_rx_acks[ack_key] = (ack_pdu, now)
        for rp in raw_pdus:
            if rp in self._raw_pdu_ack_key:
                del self._raw_pdu_ack_key[rp]
            while len(self._raw_pdu_ack_key) >= 512:
                del self._raw_pdu_ack_key[next(iter(self._raw_pdu_ack_key))]
            self._raw_pdu_ack_key[rp] = ack_key
    def match_proxy_adv(self, service_data: bytes) -> tuple[bool, int | None]:
        """Match 0x1828 service data against this network's ID or known node identities."""
        return match_proxy_adv_addr(
            service_data,
            self.network_id,
            identity_key=self.identity_key,
            known_addresses=self.device_keys.keys(),
        )
    @property
    def tx_iv_index(self) -> int:
        """SIG Mesh transmit IV index (uses ``iv_index - 1`` while IV Update is in progress)."""
        if self.iv_update and self.iv_index > 0:
            return self.iv_index - 1
        return self.iv_index
    def ingest_beacon(self, beacon: bytes) -> dict[str, Any] | None:
        """Track the IV index and IV Update state from a verified Secure Network Beacon."""
        info = verify_secure_beacon(beacon, self.network_id, self._beacon_key)
        if info is not None and info["iv_index"] >= self.iv_index:
            if info["iv_index"] > self.iv_index:
                self._raw_pdu_dedup.clear()
                self._net_dedup.clear()
            self.iv_index = info["iv_index"]
            self.iv_update = bool(info.get("iv_update"))
        return info
    def _is_fresh_candidate(self, src: int, iv: int, seq: int) -> bool:
        prev = self._replay.get(src)
        if prev is None:
            return True
        prev_iv, max_seq, mask = prev
        if iv != prev_iv:
            return iv > prev_iv
        if seq > max_seq:
            return True
        delta = max_seq - seq
        return delta < 64 and not (mask & (1 << delta))
    def _fresh(self, src: int, iv: int, seq: int) -> bool:
        """64-bit sliding replay bitmap per ``(src, iv_index)`` with LRU eviction."""
        prev = self._replay.get(src)
        if prev is None:
            if len(self._replay) >= MAX_REPLAY:
                self._replay.pop(next(iter(self._replay)))
            self._replay[src] = (iv, seq, 1)
            return True
        prev_iv, max_seq, mask = prev
        if iv < prev_iv:
            return False
        if iv > prev_iv:
            del self._replay[src]
            self._replay[src] = (iv, seq, 1)
            return True
        if seq > max_seq:
            shift = seq - max_seq
            new_mask = ((mask << shift) | 1) & 0xFFFFFFFFFFFFFFFF if shift < 64 else 1
            del self._replay[src]
            self._replay[src] = (iv, seq, new_mask)
            return True
        delta = max_seq - seq
        if delta >= 64:
            return False
        bit = 1 << delta
        if mask & bit:
            return False
        del self._replay[src]
        self._replay[src] = (iv, max_seq, mask | bit)
        return True
    def _record_net_dedup(self, key: tuple[int, int, int, bytes]) -> None:
        self._net_dedup.pop(key, None)
        if len(self._net_dedup) >= MAX_REPLAY:
            self._net_dedup.pop(next(iter(self._net_dedup)))
        self._net_dedup[key] = None
    def _safe_next_seq(self) -> int | None:
        cb = self._next_seq_cb
        if cb is None:
            return None
        from unihome.transports.esphome_mesh.state import MeshSeqUnavailableError

        try:
            return cb()
        except MeshSeqUnavailableError as exc:
            _LOG.debug("mesh RX ACK skipped (SEQ unavailable): %s", exc)
            return None
    def _prune_stale_segments(self, now: float) -> None:
        if not self._segs:
            return
        # SIG Mesh 3.5.3.3 Incomplete Timer >= 10s; emit one partial ack after 1.2s for incomplete unicast RX
        expired: list[tuple[int, int]] = []
        for k, seg in self._segs.items():
            age = now - seg.created_at
            if age > SEG_TIMEOUT_S:
                expired.append(k)
            elif (
                _SEG_PARTIAL_ACK_AFTER_S <= age < SEG_TIMEOUT_S
                and self.own_address
                and seg.dst == self.own_address
                and not is_group_address(seg.dst)
                and 1 <= seg.src <= 0x7FFF
                and not seg.partial_ack_sent
                and self._next_seq_cb is not None
            ):
                seg.partial_ack_sent = True
                seq = self._safe_next_seq()
                if seq is not None:
                    mask = sum(1 << i for i in seg.parts)
                    ack_pdu = build_segment_ack_pdu(
                        net_key=self.net_key,
                        iv_index=seg.iv_index,
                        seq=seq,
                        src=self.own_address,
                        dst=seg.src,
                        seq_zero=seg.seq_auth & 0x1FFF,
                        block_ack=mask,
                        _k2=self._net_k2,
                        _priv_enc=self._priv_enc,
                        _net_ccm=self._net_ccm,
                        _pdu_codec=self._pdu_codec,
                    )
                    if ack_pdu:
                        self._pending_seg_acks.append(ack_pdu)
        for k in expired:
            del self._segs[k]
    def _prune_expired_tx_segs(self, now: float) -> None:
        if not self._tx_segs:
            return
        for tk in [k for k, sess in self._tx_segs.items() if (now - sess.created_at) > _TX_SEG_TTL_S]:
            self._tx_segs.pop(tk, None)
    def _handle_inbound_segment_ack(self, src: int, seq_zero: int, block_ack: int) -> None:
        if not self._tx_segs:
            return
        self._prune_expired_tx_segs(time.monotonic())
        tx_key = (src, seq_zero)
        tx_sess = self._tx_segs.get(tx_key)
        if tx_sess is None:
            return
        full_mask = (1 << len(tx_sess.segments)) - 1
        if block_ack == full_mask:
            self._tx_segs.pop(tx_key, None)
            return
        if 0 <= block_ack < full_mask and tx_sess.retries < 2:
            tx_sess.retries += 1
            for i, seg_pdu in enumerate(tx_sess.segments):
                if not (block_ack & (1 << i)):
                    self._pending_seg_acks.append(seg_pdu)
    def build_access_pdus(
        self,
        dst: int,
        access: bytes,
        *,
        seq: int,
        iv_index: int | None = None,
        ttl: int = 7,
        is_dev_key: bool = False,
        dev_key: bytes | None = None,
        aszmic: int = 0,
    ) -> tuple[list[bytes], int]:
        """Build encrypted TX Network PDUs using this decoder's derived network/app keys."""
        if not self.own_address:
            return [], 0
        eff_iv = self.tx_iv_index if iv_index is None else iv_index
        eff_dev = False if is_group_address(dst) else is_dev_key
        dkey = dev_key if dev_key is not None else self.device_keys.get(dst)
        pdus, used = build_access_pdus(
            net_key=self.net_key,
            app_key=None if eff_dev else self.app_key,
            dev_key=dkey if eff_dev else None,
            iv_index=eff_iv,
            seq=seq,
            src=self.own_address,
            dst=dst,
            access=access,
            ttl=ttl,
            aszmic=aszmic,
            _k2=self._net_k2,
            _aid=self.aid,
            _priv_enc=self._priv_enc,
            _net_ccm=self._net_ccm,
            _app_ccm=self._app_ccm,
            _pdu_codec=self._pdu_codec,
        )
        if len(pdus) > 1 and 1 <= dst <= 0x7FFF:
            now = time.monotonic()
            if self._tx_segs:
                self._prune_expired_tx_segs(now)
            tx_key = (dst, seq & 0x1FFF)
            self._tx_segs.pop(tx_key, None)
            while len(self._tx_segs) >= _TX_SEG_CACHE_MAX:
                self._tx_segs.pop(next(iter(self._tx_segs)))
            self._tx_segs[tx_key] = _TxSegSession(segments=tuple(pdus), created_at=now)
        return pdus, used
    def ingest_network_pdu(self, pdu: bytes) -> list[MeshMessage]:
        self._last_dedup_hit = None
        self.stats["pdus"] += 1
        if len(pdu) < 14 or (pdu[0] & 0x7F) != (self._net_k2[0] & 0x7F):
            self.stats["undecryptable"] += 1
            return []
        raw_key = bytes(pdu)
        hit = self._raw_pdu_dedup.get(raw_key)
        if hit is not None:
            del self._raw_pdu_dedup[raw_key]
            self._raw_pdu_dedup[raw_key] = hit
            self._last_dedup_hit = hit
            self.stats["replayed"] += 1
            ack_key = self._raw_pdu_ack_key.get(raw_key)
            if ack_key is not None:
                cached_ack = self._get_completed_rx_ack(ack_key, time.monotonic())
                if cached_ack is not None:
                    self._enqueue_seg_ack(cached_ack)
                else:
                    self._raw_pdu_ack_key.pop(raw_key, None)
            return []
        n = decrypt_network_pdu(
            raw_key,
            self.net_key,
            self.iv_index,
            _k2=self._net_k2,
            _priv_enc=self._priv_enc,
            _ccm=self._net_ccm,
            _pdu_codec=self._pdu_codec,
        )
        if n is None:
            self.stats["undecryptable"] += 1
            return []
        if len(self._raw_pdu_dedup) >= 512:
            evicted = next(iter(self._raw_pdu_dedup))
            self._raw_pdu_dedup.pop(evicted)
            self._raw_pdu_ack_key.pop(evicted, None)
        self._raw_pdu_dedup[raw_key] = (n.src, n.ttl)
        if not n.transport_pdu or n.src == self.own_address:
            return []
        dedup_key = (n.iv_index, n.seq, n.src, n.transport_pdu)
        if n.ctl:
            if (
                n.dst in (self.own_address, self.controller_addr)
                and n.dst != 0
                and len(n.transport_pdu) >= 7
                and (n.transport_pdu[0] & 0x7F) == 0x00
                and dedup_key not in self._net_dedup
            ):
                self._record_net_dedup(dedup_key)
                seq_zero = (_U16_BE.unpack_from(n.transport_pdu, 1)[0] >> 2) & 0x1FFF
                block_ack = _U32_BE.unpack_from(n.transport_pdu, 3)[0]
                self._handle_inbound_segment_ack(n.src, seq_zero, block_ack)
            return []
        if dedup_key in self._net_dedup:
            self.stats["replayed"] += 1
            return []
        lt = n.transport_pdu
        seg, akf, aid = bool(lt[0] & 0x80), bool(lt[0] & 0x40), lt[0] & 0x3F
        if akf and aid != self.aid:
            return []
        if not akf and aid != 0:
            return []
        if not seg:
            if not self._is_fresh_candidate(n.src, n.iv_index, n.seq):
                self.stats["replayed"] += 1
                return []
            msgs = self._finish(n.src, n.dst, n.iv_index, n.seq, akf, lt[1:], 0, n.ttl)
            if msgs:
                self._record_net_dedup(dedup_key)
            return msgs
        if len(lt) < 5:
            return []
        h = (lt[1] << 16) | (lt[2] << 8) | lt[3]
        szmic, seq_zero, seg_o, seg_n = (h >> 23) & 1, (h >> 10) & 0x1FFF, (h >> 5) & 0x1F, h & 0x1F
        if seg_o > seg_n:
            return []
        now = time.monotonic()
        if self._segs:
            self._prune_stale_segments(now)
        key = (n.src, seq_zero)
        s = self._segs.get(key)
        if s is None:
            ack_key = (n.iv_index, n.src, n.dst, seq_zero)
            cached_ack = self._get_completed_rx_ack(ack_key, now)
            if cached_ack is not None:
                self._enqueue_seg_ack(cached_ack)
                while len(self._raw_pdu_ack_key) >= 512:
                    del self._raw_pdu_ack_key[next(iter(self._raw_pdu_ack_key))]
                self._raw_pdu_ack_key[raw_key] = ack_key
                self.stats["replayed"] += 1
                return []
            seq_auth = (n.seq & ~0x1FFF) | seq_zero
            if seq_auth > n.seq:
                seq_auth -= 0x2000
            if seq_auth < 0:
                return []
            if not self._is_fresh_candidate(n.src, n.iv_index, seq_auth):
                self.stats["replayed"] += 1
                return []
            if len(self._segs) >= MAX_SEG_SESSIONS:
                oldest_k = min(self._segs, key=lambda k: self._segs[k].created_at)
                del self._segs[oldest_k]
            s = self._segs[key] = _Seg(
                n.src, n.dst, n.iv_index, seq_auth, akf, aid, szmic, seg_n, n.ttl, created_at=now
            )
        if (
            seg_o > s.seg_n
            or seg_n != s.seg_n
            or akf != s.akf
            or szmic != s.aszmic
            or n.dst != s.dst
            or n.iv_index != s.iv_index
        ):
            return []
        s.parts[seg_o] = lt[4:]
        s.raw_pdus.append(raw_key)
        if len(s.parts) < s.seg_n + 1:
            return []
        del self._segs[key]
        enc = b"".join(s.parts[i] for i in range(s.seg_n + 1))
        msgs = self._finish(s.src, s.dst, s.iv_index, s.seq_auth, s.akf, enc, s.aszmic, s.ttl)
        if msgs:
            self._record_net_dedup(dedup_key)
            if (
                self.own_address
                and s.dst == self.own_address
                and not is_group_address(s.dst)
                and 1 <= s.src <= 0x7FFF
                and self._next_seq_cb is not None
            ):
                seq = self._safe_next_seq()
                if seq is not None:
                    block_ack = (1 << (s.seg_n + 1)) - 1
                    ack_pdu = build_segment_ack_pdu(
                        net_key=self.net_key,
                        iv_index=s.iv_index,
                        seq=seq,
                        src=self.own_address,
                        dst=s.src,
                        seq_zero=s.seq_auth & 0x1FFF,
                        block_ack=block_ack,
                        _k2=self._net_k2,
                        _priv_enc=self._priv_enc,
                        _net_ccm=self._net_ccm,
                        _pdu_codec=self._pdu_codec,
                    )
                    if ack_pdu:
                        ack_key = (s.iv_index, s.src, s.dst, s.seq_auth & 0x1FFF)
                        self._store_completed_rx_ack(ack_key, ack_pdu, s.raw_pdus, now)
                        self._enqueue_seg_ack(ack_pdu)
        return msgs
    def _should_ack_indications(self) -> bool:
        cb = self._ack_indications
        return bool(cb()) if callable(cb) else bool(cb)
    def _finish(
        self,
        src: int,
        dst: int,
        iv: int,
        seq: int,
        akf: bool,
        enc: bytes,
        aszmic: int,
        ttl: int,
    ) -> list[MeshMessage]:
        key = self.app_key if akf else self.device_keys.get(src)
        if key is None:
            return []
        if self._pdu_codec is not None:
            access = decrypt_access(
                key,
                dev=not akf,
                iv_index=iv,
                seq=seq,
                src=src,
                dst=dst,
                enc=enc,
                aszmic=aszmic,
                _pdu_codec=self._pdu_codec,
            )
        else:
            tag = 8 if aszmic else 4
            ccm = self._app_ccm[tag] if akf else _get_ccm(key, tag)
            access = decrypt_access(
                key, dev=not akf, iv_index=iv, seq=seq, src=src, dst=dst, enc=enc, aszmic=aszmic, _ccm=ccm
            )
        if access is None:
            self.stats["undecryptable"] += 1
            return []
        if not self._fresh(src, iv, seq):
            self.stats["replayed"] += 1
            return []
        m = decode_access(src, dst, access)
        if m is None:
            return []
        m.ttl = ttl
        if (
            m.kind == "miot_status"
            and m.data.get("indication")
            and self.controller_addr
            and dst in (0x0001, self.own_address, self.controller_addr)
            and not is_group_address(dst)
            and 1 <= src <= 0x7FFF
            and self._next_seq_cb is not None
            and isinstance(m.data.get("_raw_params"), bytes)
            and self._should_ack_indications()
        ):
            raw_params = m.data["_raw_params"]
            ind_key = (src, m.data["siid"], m.data["piid"])
            now = time.monotonic()
            prev = self._recent_ind_acks.get(ind_key)
            if prev is not None and prev[0] == raw_params and (now - prev[1]) < _IND_ACK_DEDUP_S:
                return [m]
            self._recent_ind_acks.pop(ind_key, None)
            if len(self._recent_ind_acks) >= _IND_ACK_CACHE_MAX:
                self._recent_ind_acks.pop(next(iter(self._recent_ind_acks)))
            self._recent_ind_acks[ind_key] = (raw_params, now)
            seq = self._safe_next_seq()
            if seq is not None:
                ack_access = OP_MIOT_INDICATION_ACK + raw_params
                ack_pdus, _ = self.build_access_pdus(src, ack_access, seq=seq, iv_index=iv)
                self._pending_seg_acks.extend(ack_pdus)
        return [m]
