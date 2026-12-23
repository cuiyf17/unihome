# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'manager' == '__init__' else _il.import_module('.manager', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _SimpleReconnectLoop:
    """Lightweight fallback reconnect runner backed by `ReconnectingRunner`."""

    __slots__ = (
        "_client",
        "_disconnect_ev",
        "_on_connect",
        "_on_connect_error",
        "_on_disconnect",
        "_retry_delay_s",
        "_runner",
    )

    def __init__(
        self,
        *,
        client: Any,
        on_connect: Callable[[], Any],
        on_disconnect: Callable[[bool], Any],
        on_connect_error: Callable[[Exception], Any] | None = None,
        retry_delay_s: float = 5.0,
    ) -> None:
        from unihome.net.backoff import Backoff
        from unihome.net.engine import ReconnectingRunner

        delay = max(0.05, float(retry_delay_s))
        self._client = client
        self._disconnect_ev = asyncio.Event()
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect
        self._on_connect_error = on_connect_error
        self._retry_delay_s = delay
        self._bind_disconnect_hook()
        self._runner = ReconnectingRunner(
            self._session,
            backoff=Backoff(delay, max(delay, min(60.0, delay * 12.0)), jitter="spread"),
            name="esphome_reconnect",
            on_error=self._handle_error,
        )

    def _bind_disconnect_hook(self) -> None:
        if not hasattr(self._client, "_on_disconnect"):
            return
        prev_cb = getattr(self._client, "_on_disconnect", None)
        if getattr(prev_cb, "_unihome_disconnect_hook", False):
            return
        ev = self._disconnect_ev

        def _hook(*args: Any, **kwargs: Any) -> Any:
            try:
                if callable(prev_cb):
                    return prev_cb(*args, **kwargs)
            finally:
                ev.set()

        _hook._unihome_disconnect_hook = True  # type: ignore[attr-defined]
        self._client._on_disconnect = _hook

    async def _handle_error(self, err: Exception) -> None:
        if self._on_connect_error is not None:
            await self._on_connect_error(err)
        with contextlib.suppress(Exception):
            await self._client.disconnect()

    async def _session(self) -> None:
        self._disconnect_ev.clear()
        await asyncio.wait_for(self._client.connect(login=True), timeout=CONNECT_TIMEOUT_S)
        try:
            await self._on_connect()
            if not bool(getattr(self._client, "connected", True)):
                return
            t_up = time.monotonic()
            stable_after = min(15.0, max(0.2, self._retry_delay_s * 2.0))
            backoff_reset = False
            while self._runner.running and bool(getattr(self._client, "connected", True)):
                if not backoff_reset and (time.monotonic() - t_up) >= stable_after:
                    self._runner.reset_backoff()
                    backoff_reset = True
                if not bool(getattr(self._client, "connected", True)):
                    break
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._disconnect_ev.wait(), timeout=self._retry_delay_s)
                self._disconnect_ev.clear()
            if self._runner.running:
                await self._on_disconnect(False)
        finally:
            with contextlib.suppress(Exception):
                await self._client.disconnect()

    async def start(self) -> None:
        await self._runner.start()

    async def stop(self) -> None:
        self._disconnect_ev.set()
        await self._runner.stop()
        with contextlib.suppress(Exception):
            await self._client.disconnect()
