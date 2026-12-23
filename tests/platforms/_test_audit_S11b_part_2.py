# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_audit_S11b' == '__init__' else _il.import_module('.test_audit_S11b', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

@pytest.mark.asyncio
async def test_yeelight_disconnect_wake_and_cancel_cleanup() -> None:
    bus = EventBus()
    tr = YeelightTransport(bus, YeelightConfig(host="127.0.0.1"), clock=lambda: 100.0)
    tr._started = True
    tr._wake_poll = asyncio.Event()
    dev = next(iter(tr._devices.values()))
    dev.online = True
    dev.next_poll_at = 400.0
    tr._on_client_disconnect(dev.info.did)
    assert dev.online is False
    assert dev.next_poll_at == 0.0
    assert tr._wake_poll.is_set() is True

    # R1[47]: CancelledError removes _pending entry
    class _FakeWriter:
        def __init__(self) -> None:
            self.closed = False

        def is_closing(self) -> bool:
            return self.closed

        def write(self, _data: bytes) -> None:
            pass

        async def drain(self) -> None:
            pass

        def close(self) -> None:
            self.closed = True

        async def wait_closed(self) -> None:
            pass

    class _FakeReader:
        async def readline(self) -> bytes:
            await asyncio.sleep(10.0)
            return b""

    async def fake_open(_h: str, _p: int):
        return _FakeReader(), _FakeWriter()

    ycli = YeelightLanClient(YeelightConfig(host="127.0.0.1", timeout=2.0), open_connection=fake_open)
    call_task = asyncio.create_task(ycli.call("get_prop", ["power"]))
    for _ in range(30):
        if ycli._pending:
            break
        await asyncio.sleep(0.01)
    assert len(ycli._pending) == 1
    call_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await call_task
    assert ycli._pending == {}
    await ycli.close()

    # R1[47]: LimitOverrunError triggers notify_disconnect=True
    disconnected = False

    class _OverrunReader:
        async def readline(self) -> bytes:
            raise asyncio.LimitOverrunError("too long", 65536)

    async def fake_open_overrun(_h: str, _p: int):
        return _OverrunReader(), _FakeWriter()

    def _on_disc() -> None:
        nonlocal disconnected
        disconnected = True

    ycli2 = YeelightLanClient(
        YeelightConfig(host="127.0.0.1", timeout=2.0),
        on_disconnect=_on_disc,
        open_connection=fake_open_overrun,
    )
    await ycli2.connect()
    for _ in range(30):
        if disconnected:
            break
        await asyncio.sleep(0.01)
    assert disconnected is True
    await ycli2.close()
