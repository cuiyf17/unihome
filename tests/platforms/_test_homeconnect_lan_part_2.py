# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_homeconnect_lan' == '__init__' else _il.import_module('.test_homeconnect_lan', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

@pytest.mark.asyncio
async def test_homeconnect_client_connect_uses_threaded_resolver_and_strips_ssl_repr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UNIHOME_DISABLE_IO_HUB", "1")
    psk64 = base64.b64encode(b"k" * 32).decode("ascii")
    captured_connectors: list[aiohttp.TCPConnector] = []

    class _FakeSession:
        def __init__(self, *, connector: aiohttp.TCPConnector | None = None, **_kw: Any) -> None:
            if connector is not None:
                captured_connectors.append(connector)
            self._connector = connector

        async def ws_connect(self, _url: str, **_kw: Any) -> Any:
            raise OSError(
                "Cannot connect to host bosch-dishwasher-294050535841001629.local:443 "
                "ssl:<ssl.SSLContext object at 0x120422090> [Domain name not found]"
            )

        async def close(self) -> None:
            if self._connector is not None:
                await self._connector.close()

    monkeypatch.setattr(aiohttp, "ClientSession", _FakeSession)
    monkeypatch.setattr(
        "unihome.platforms.homeconnect.client.build_psk_ssl_context",
        lambda _psk: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT),
    )
    cli = HomeConnectLanClient(
        HomeConnectConfig(
            host="bosch-dishwasher-294050535841001629.local",
            port=443,
            psk=psk64,
            tls=True,
        )
    )
    with pytest.raises(ConnectionError) as exc_info:
        await cli.connect()
    await cli.close()

    assert captured_connectors
    assert isinstance(captured_connectors[0]._resolver, aiohttp.ThreadedResolver)
    msg = str(exc_info.value)
    assert "[Domain name not found]" in msg
    assert "SSLContext object at" not in msg
