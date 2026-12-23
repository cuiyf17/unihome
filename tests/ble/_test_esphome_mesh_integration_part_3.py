# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_esphome_mesh_integration' == '__init__' else _il.import_module('.test_esphome_mesh_integration', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def test_esphome_mesh_unconfirmed_does_not_mask_cloud_offline_or_fake_control() -> None:
    bus = EventBus()
    state = MeshStateStore(
        net_key=NET,
        app_key=APP,
        devices={"m_dead": MeshDeviceSpec(did="m_dead", mac=MAC1, pri_address=0x0020, category="switch")},
    )
    tr = EspHomeMeshTransport(
        bus,
        state,
        ack_timeout_s=0.04,
        command_verify=True,
        command_retries=0,
        verify_wait_s=0.04,
        verify_get_wait_s=0.04,
    )
    async def _noop_close() -> None:
        return None

    tr.pool._clients = {
        "px1": SimpleNamespace(connected=True, connections_free=1, supports_adv_tx=True, close=_noop_close)
    }

    async def _fake_send(_pdus, **_kw):
        return True, "adv_0x2a", "ok"

    tr.pool.send_mesh_pdus_detailed = _fake_send  # type: ignore[method-assign]
    hub = Hub(bus, TransportRouter([tr], bus), validate=False)
    hub.start()
    try:
        hub.merge_devices(
            TransportKind.CLOUD_HTTP,
            [DeviceInfo(did="m_dead", model="lemesh.switch.sw0a02", name="Switch", online=False)],
        )
        assert hub.device("m_dead").online is False

        await tr.start()
        assert tr.is_device_confirmed_online("m_dead") is False
        # Startup unconfirmed ESPHome Mesh availability must NOT flip a cloud-offline device online.
        assert hub.device("m_dead").online is False

        # Once marked unreachable by Hub/cloud-offline conflict, ACK timeout raises DeviceOffline instead of code=1.
        with pytest.raises(DeviceOffline):
            await tr.set_props([PropValue(PropKey("m_dead", 2, 1), True)])

        # Receiving a real decrypted packet from the device restores confirmed online status.
        tr._learn_from_message(mesh.MeshMessage(0x0020, 0x0001, "onoff", {"on": True}), "px1")
        assert tr.is_device_confirmed_online("m_dead") is True
        assert hub.device("m_dead").online is True
    finally:
        await tr.stop()
        hub.stop()
