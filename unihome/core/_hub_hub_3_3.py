# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'hub' == '__init__' else _il.import_module('.hub', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _HubSplitMixin3:
    __slots__ = ()

    def select_catchup_keys(
        self,
        did: str,
        keys: Sequence[PropKey],
        *,
        stale_after_s: float,
        write_confirm_grace_s: float = 3.0,
        now: float | None = None,
    ) -> tuple[list[PropKey], str]:
        """Return ``(keys_to_read, reason)`` for a push-covered device needing selective catch-up.

        Only properties that are recovered from offline/disconnect (``"recovery"``),
        unconfirmed after a control write (``"unconfirmed_write"``), or missing/stale
        beyond ``stale_after_s`` (``"stale"``) are selected.
        """
        key_list = list(keys)
        if not key_list:
            return [], ""
        if did in self._recovery_dirty:
            return key_list, "recovery"
        cur_now = time.monotonic() if now is None else float(now)
        unconfirmed = set(
            self.unconfirmed_write_keys(did, grace_s=write_confirm_grace_s, now=cur_now)
        )
        need: list[PropKey] = []
        saw_unconfirmed = False
        did_values = self._did_values
        for k in key_list:
            if k in unconfirmed:
                need.append(k)
                saw_unconfirmed = True
                continue
            dmap = did_values.get(k.did)
            pv = dmap.get((k.siid, k.piid)) if dmap is not None else None
            if pv is None or (cur_now - float(pv.ts)) >= stale_after_s:
                need.append(k)
        if not need:
            return [], ""
        return need, ("unconfirmed_write" if saw_unconfirmed else "stale")
    async def set(self, did: str, siid: int, piid: int, value: Any, *, clamp: bool = False) -> None:
        res = await self.set_props(did, {(siid, piid): value}, clamp=clamp)
        bad = [r for r in res if not is_write_ok(r.code)]
        if bad or not res:
            code = bad[0].code if bad else -1
            raise HubError(f"set {did} {siid}.{piid} failed: code {code}")
    async def action(
        self, did: str, siid: int, aiid: int, params: Iterable[Any] = (), *, clamp: bool = False
    ) -> dict:
        params = tuple(params)
        if self.validate:
            spec = await self.ensure_spec(did)
            if spec is not None:
                a = spec.action(siid, aiid)
                if a is None:
                    raise SpecValueError(f"{did}: no action {siid}.{aiid} in spec")
                params = coerce_action_params(spec, a, params, clamp=clamp)
        return await self.router.call_action(ActionCall(did=did, siid=siid, aiid=aiid, params=params))
    async def refresh(self, did: str, *, concurrency_keys: int = 8) -> list[PropValue]:
        """Read active readable props of a device, one batch at a time.

        The batch size is the first path's own ``read_batch`` when it declares one (larger
        for cloud, 1 for the central hub, which reads one key per round trip anyway), else
        ``concurrency_keys``."""
        spec = await self.ensure_spec(did)
        if spec is None:
            return []
        keys = [PropKey(did, p.siid, p.piid) for p in spec.iter_props() if p.readable]
        if callable(self.refresh_filter):
            filtered = self.refresh_filter(did, keys)
            if filtered is not None:
                keys = filtered
        size = concurrency_keys
        batch_size = getattr(self.router, "read_batch_size", None)
        if callable(batch_size):
            try:
                size = max(1, int(batch_size(did, concurrency_keys)))
            except Exception:
                size = concurrency_keys
        if not keys:
            return []
        if len(keys) <= size:
            return await self.get_props(keys)
        out: list[PropValue] = []
        for i in range(0, len(keys), size):
            out.extend(await self.get_props(keys[i:i + size]))
        return out
