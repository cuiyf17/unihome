# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_mesh_v1_self_heal' == '__init__' else _il.import_module('.test_mesh_v1_self_heal', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _MemStore:
    def __init__(self, key: str = "test") -> None:
        self.key = key
        self.data: dict[str, Any] | None = None

    async def async_load(self) -> dict[str, Any] | None:
        return dict(self.data) if isinstance(self.data, dict) else None

    async def async_save(self, data: dict[str, Any]) -> None:
        self.data = dict(data)
@dataclass
class _DummyDev:
    did: str
    mac: str
    model: str
    name: str
    room: str = ""
    home: str = "Home"
    protocol: str = "ble_mesh"
    online: bool = False
    is_ble_mesh: bool = True
    token: str = ""
    raw: dict[str, Any] | None = None
    extra: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.extra is None:
            self.extra = {"room": self.room, "home": self.home}
class _FakeSyncApi:
    def __init__(self, *, rotated_dev_key: str) -> None:
        self.rotated_dev_key = rotated_dev_key
        self.ctl_calls: list[list[str]] = []

    async def blemesh_ctl_info(self, did: str, pdid: int = 0) -> dict[str, Any]:
        _ = pdid
        self.ctl_calls.append([did])
        return {
            "net_key": {"id": "00", "key": "11" * 16},
            "app_key": {"id": "0000000000000000", "key": "22" * 16, "bind_id": "00"},
            "iv_index": 0,
        }

    async def blemesh_query_dev(self, dids: list[str], *, parent_did: str = "") -> list[dict[str, Any]]:
        _ = parent_did
        return [
            {
                "did": str(d),
                "mac": "AA:BB:CC:DD:EE:10",
                "pdid": 12261,
                "ele_num": 1,
                "unicast_addr": 168,
                "dev_key": self.rotated_dev_key,
            }
            for d in dids
        ]
async def test_cloud_refresh_incremental_syncs_explicit_mesh_dids(monkeypatch) -> None:
    stores: dict[str, _MemStore] = {}

    def _store_factory(key: str) -> _MemStore:
        st = stores.setdefault(key, _MemStore(key))
        return st

    mgr = CloudAccountManager(None, store_factory=_store_factory, client_id="client_1")
    mgr._allow_session = True
    mgr.api = _FakeSyncApi(rotated_dev_key="bb" * 16)
    mgr.data = {
        "user_id": "u1",
        "region": "cn",
        "devices": [
            {
                "did": "990001001",
                "mac": "AA:BB:CC:DD:EE:10",
                "model": "linju.switch.sw0a01",
                "name": "Test Strip",
                "pid": "17",
            }
        ],
        "ble_mesh_keys": {
            "990001001": {
                "net_key": {"id": "00", "key": "11" * 16},
                "app_key": {"id": "0000000000000000", "key": "22" * 16, "bind_id": "00"},
                "iv_index": 0,
                "dev_key": "aa" * 16,
                "pdid": 12261,
                "mac": "AA:BB:CC:DD:EE:10",
            }
        },
        "bindkeys": {},
    }

    async def _fake_run_sync(api, region, *, want_central_cert: bool = False):
        _ = api, region, want_central_cert
        return SimpleNamespace(
            user_id="u1",
            region="cn",
            devices=[SimpleNamespace(**d) for d in mgr.data["devices"]],
            homes=[],
            rooms={},
            bindkeys={},
            central_cert=None,
        )

    monkeypatch.setattr(mgr, "_run_sync", _fake_run_sync)

    res = await mgr.async_refresh_devices_incremental(refresh_mesh_dids=["990001001"])
    assert res["ok"] is True
    assert res["added_dids"] == []
    assert "990001001" in res["updated_key_dids"]
    assert mgr.ble_mesh_keys()["990001001"]["dev_key"] == "bb" * 16
async def test_cloud_refresh_incremental_preserves_bound_mesh_keys_when_query_dev_empty(monkeypatch) -> None:
    class _EmptyQueryDevApi(_FakeSyncApi):
        async def blemesh_query_dev(self, dids: list[str], *, parent_did: str = "") -> list[dict[str, Any]]:
            _ = dids, parent_did
            return []

    stores: dict[str, _MemStore] = {}
    mgr = CloudAccountManager(None, store_factory=lambda k: stores.setdefault(k, _MemStore(k)), client_id="c2")
    mgr._allow_session = True
    mgr.api = _EmptyQueryDevApi(rotated_dev_key="cc" * 16)
    bound_rec = {
        "net_key": {"id": "00", "key": "11" * 16},
        "app_key": {"id": "0000000000000000", "key": "22" * 16, "bind_id": "00"},
        "iv_index": 0,
        "dev_key": "aa" * 16,
        "unicast_addr": 168,
        "pdid": 12261,
        "mac": "AA:BB:CC:DD:EE:10",
    }
    mgr.data = {
        "user_id": "u1",
        "region": "cn",
        "devices": [
            {
                "did": "990001001",
                "mac": "AA:BB:CC:DD:EE:10",
                "model": "linju.switch.sw0a01",
                "name": "Test Strip",
                "pid": "17",
            }
        ],
        "ble_mesh_keys": {"990001001": dict(bound_rec)},
        "bindkeys": {},
    }

    async def _fake_run_sync(api, region, *, want_central_cert: bool = False):
        _ = api, region, want_central_cert
        return SimpleNamespace(
            user_id="u1",
            region="cn",
            devices=[SimpleNamespace(**d) for d in mgr.data["devices"]],
            homes=[],
            rooms={},
            bindkeys={},
            central_cert=None,
        )

    monkeypatch.setattr(mgr, "_run_sync", _fake_run_sync)

    res = await mgr.async_refresh_devices_incremental(refresh_mesh_dids=["990001001"])
    assert res["ok"] is True
    assert "990001001" not in res["updated_key_dids"]
    saved = mgr.ble_mesh_keys()["990001001"]
    assert saved["dev_key"] == "aa" * 16
    assert saved["unicast_addr"] == 168
    assert saved["pdid"] == 12261
def _build_self_heal_env(
    *,
    target_mac: str = "AA:BB:CC:DD:EE:20",
    target_did: str = "990002002",
    home: str = "HomeA",
    ble_adapter: BleAdapter | None = None,
    extra_devices: list[_DummyDev] = (),
    bmk: dict[str, dict[str, Any]] | None = None,
) -> tuple[Any, _DummyDev, Any, list[tuple[str, int, int, Any]], list[tuple[str, str, str]], dict[str, Any]]:
    dev_obj = _DummyDev(
        did=target_did,
        mac=target_mac,
        model="linju.switch.sw0a01",
        name="Kid Room Strip",
        room="Kid Room",
        home=home,
        online=False,
        raw={"pdid": 12261},
    )
    all_devs = [dev_obj, *extra_devices]
    spec_map = {
        "linju.switch.sw0a01": SimpleNamespace(
            urn=SimpleNamespace(name="switch"),
            services={
                2: SimpleNamespace(
                    siid=2,
                    name="switch",
                    properties={
                        1: SimpleNamespace(siid=2, piid=1, name="on", readable=True, access=["read", "write"]),
                        2: SimpleNamespace(
                            siid=2,
                            piid=2,
                            name="default-power-on-state",
                            description="默认上电状态",
                            writable=True,
                            is_bool=False,
                            format="uint8",
                            value_list=[],
                        ),
                    },
                ),
                3: SimpleNamespace(
                    siid=3,
                    name="flex-switch",
                    properties={
                        4: SimpleNamespace(
                            siid=3,
                            piid=4,
                            name="flex-switch",
                            description="灵动开关",
                            writable=True,
                            is_bool=False,
                            format="uint8",
                            value_list=[
                                SimpleNamespace(value=0, description="关闭"),
                                SimpleNamespace(value=1, description="开启"),
                            ],
                        )
                    },
                ),
            },
        )
    }
    mesh_keys = (
        bmk
        if bmk is not None
        else {
            target_did: {
                "net_key": {"id": "00", "key": "11" * 16},
                "app_key": {"id": "0000000000000000", "key": "22" * 16, "bind_id": "00"},
                "iv_index": 3,
                "dev_key": "aa" * 16,
                "pdid": 12261,
                "mac": target_mac,
            }
        }
    )

    state: dict[str, Any] = {"post_reset": False}

    class _FakeAcct:
        api = object()

        def __init__(self) -> None:
            self.inc_calls: list[tuple[str, ...]] = []

        def devices(self) -> list[_DummyDev]:
            return list(all_devs)

        def bindkeys(self) -> dict[str, str]:
            return {}

        def ble_mesh_keys(self) -> dict[str, dict[str, Any]]:
            return mesh_keys

        async def async_refresh_devices_incremental(self, *, refresh_mesh_dids=()) -> dict[str, Any]:
            self.inc_calls.append(tuple(refresh_mesh_dids))
            dev_obj.online = True
            return {"ok": True, "added_dids": [], "updated_key_dids": [target_did]}

    acct = _FakeAcct()
    writes: list[tuple[str, int, int, Any]] = []
    named: list[tuple[str, str, str]] = []

    class _FakePool:
        def __init__(self) -> None:
            self._clients = {
                "proxy_best": SimpleNamespace(connected=True, connections_free=2),
                "proxy_second": SimpleNamespace(connected=True, connections_free=2),
            }
            self._candidates = {}
            self.state = SimpleNamespace(net_key=b"\x11" * 16, app_key=b"\x22" * 16, tx_iv_index=3)

        def _resolve_device_rssi_map(self, *, target_did: str = "", target_mac: str = "") -> dict[str, Any]:
            _ = target_did, target_mac
            return {
                "proxy_best": SimpleNamespace(ema_rssi=-55.0),
                "proxy_second": SimpleNamespace(ema_rssi=-68.0),
            }

    mesh_pool = _FakePool()

    class _FakeMeshTr:
        kind = "esphome_mesh"

        def __init__(self) -> None:
            self.pool = mesh_pool

        async def get_props(self, keys: list[Any]) -> list[Any]:
            return [SimpleNamespace(did=k.did, code=0) for k in keys]

    class _FakeRt:
        def __init__(self) -> None:
            self._stopped = False
            self.account = acct
            self.mesh_pool = mesh_pool
            self.stack = SimpleNamespace(ble=ble_adapter, mesh_pool=mesh_pool, transports={"esphome_mesh": _FakeMeshTr()})
            self.hub = SimpleNamespace(
                devices={d.did: d for d in all_devs},
                spec_for=lambda did: spec_map.get("linju.switch.sw0a01"),
                get_props=lambda keys, max_age=None: _async_ok_props(keys),
            )
            self.specs = SimpleNamespace(get=lambda m: spec_map.get(m))
            self.excluded: set[str] = set()
            self.router_ble = SimpleNamespace(_known_hosts="")

        def option(self, key: str, default: Any = None) -> Any:
            if key == "ble_ssh_proxies":
                return [{"enabled": True, "name": "RouterProxy", "host": "198.51.100.1", "port": 22, "user": "root"}]
            return default

        def ble_discovered_candidates(self) -> list[dict[str, Any]]:
            return [{"mac": target_mac, "factory_reset": True, "product_id": 12261}]

        def find_switch_flex_prop(self, did: str) -> tuple[int, int, int]:
            _ = did
            return (3, 4, 1)

        def value(self, did: str, siid: int, piid: int) -> Any:
            _ = did
            if (siid, piid) == (3, 4):
                return 0 if state["post_reset"] else 1
            if (siid, piid) == (2, 2):
                return 0 if state["post_reset"] else 2
            return None

        def get_device(self, did: str) -> _DummyDev | None:
            return next((d for d in all_devs if d.did == did), None)

        async def async_add_device(self, did: str, *, force_retry: bool = False) -> None:
            _ = did, force_retry

        async def _async_apply_account(self, a: Any) -> None:
            _ = a

        async def async_read_prop(self, did: str, siid: int, piid: int) -> Any:
            _ = did
            if (siid, piid) == (3, 4):
                return 0 if state["post_reset"] else 1
            if (siid, piid) == (2, 2):
                return 0 if state["post_reset"] else 2
            return None

        async def async_set(self, did: str, values: dict[tuple[int, int], Any]) -> None:
            for (siid, piid), val in values.items():
                writes.append((did, siid, piid, val))

        async def _async_rename_device_local_only(self, did: str, *, name: str = "", room: str = "") -> bool:
            named.append((did, name, room))
            return True

        def push_devices_now(self) -> None:
            pass

    async def _async_ok_props(keys: list[Any]) -> list[Any]:
        return [SimpleNamespace(did=k.did, code=0) for k in keys]

    return _FakeRt(), dev_obj, acct, writes, named, state
async def test_self_heal_mesh_v1_fallback_restores_same_did_device(monkeypatch) -> None:
    target_mac = "AA:BB:CC:DD:EE:20"
    target_did = "990002002"
    rt, _dev, acct, writes, named, state = _build_self_heal_env(target_mac=target_mac, target_did=target_did)

    class _FakeRpc:
        async def __aenter__(self) -> _FakeRpc:
            return self

        async def __aexit__(self, *_: Any) -> None:
            pass

        async def call(self, method: str, params: dict[str, Any], *, timeout: float = 15.0) -> dict[str, Any]:
            _ = method, params, timeout
            return {}

    prov_calls: list[dict[str, Any]] = []

    async def _fake_prov(**kwargs: Any) -> ProvisionResult:
        prov_calls.append(kwargs)
        return ProvisionResult(
            ok=True,
            did=target_did,
            mac=target_mac,
            pdid=12261,
            pri_address=168,
            ele_num=1,
            proxy_key=kwargs["session"].proxy_key,
            device_confirmed=True,
            cloud_done_confirmed=True,
        )

    monkeypatch.setattr(self_heal_mod.RouterMiioCloudRpc, "from_router_config", classmethod(lambda cls, cfg: _FakeRpc()))
    monkeypatch.setattr(self_heal_mod, "async_provision_mesh_secure", _fake_prov)
    monkeypatch.setattr(self_heal_mod, "BleakClient", None)

    async def _empty_gw_rpc(*args: Any) -> dict[str, Any]:
        _ = args
        return {"result": []}

    healer = MeshResetSelfHealer(rt, store=_MemStore("mh"), rpc_fn=_empty_gw_rpc, poll_delays=(0.0,))
    healer.refresh_known_snapshots()
    # Initial pending record has no "old_did" key; snap.old_did must still be resolved.
    healer.note_reset_detected(target_mac)
    state["post_reset"] = True
    await healer.async_save()

    out = await healer.async_check_and_heal(target_mac=target_mac, force=True)
    assert out["ok"] is True
    assert out["healed_count"] == 1
    assert out["pending_manual"] == []
    assert len(prov_calls) == 1
    assert prov_calls[0]["pdid"] == 12261
    assert prov_calls[0]["iv_index"] == 3
    assert acct.inc_calls and target_did in acct.inc_calls[0]
    assert (target_did, 3, 4, 1) in writes
    assert (target_did, 2, 2, 2) in writes
    assert _dev.name == "Kid Room Strip"
    assert _dev.extra["room"] == "Kid Room"
    assert target_mac not in healer._pending_reset_macs
    assert _util.norm_mac_colon(target_mac) not in healer._pending_reset_macs
async def test_self_heal_stops_cross_proxy_retry_when_device_confirmed_cloud_pending(monkeypatch) -> None:
    target_mac = "AA:BB:CC:DD:EE:21"
    target_did = "990002003"
    rt, _dev, _acct, _writes, _named, _state = _build_self_heal_env(target_mac=target_mac, target_did=target_did)

    class _FakeRpc:
        async def __aenter__(self) -> _FakeRpc:
            return self

        async def __aexit__(self, *_: Any) -> None:
            pass

    attempts: list[str] = []

    async def _fake_prov(**kwargs: Any) -> ProvisionResult:
        attempts.append(kwargs["session"].proxy_key)
        return ProvisionResult(
            ok=True,
            did=target_did,
            mac=target_mac,
            pdid=12261,
            pri_address=168,
            ele_num=1,
            proxy_key=kwargs["session"].proxy_key,
            device_confirmed=True,
            cloud_done_confirmed=False,
            error="provision_done_pending: timeout",
        )

    monkeypatch.setattr(self_heal_mod.RouterMiioCloudRpc, "from_router_config", classmethod(lambda cls, cfg: _FakeRpc()))
    monkeypatch.setattr(self_heal_mod, "async_provision_mesh_secure", _fake_prov)
    monkeypatch.setattr(self_heal_mod, "BleakClient", None)

    async def _empty_gw_rpc(*args: Any) -> dict[str, Any]:
        _ = args
        return {"result": []}

    healer = MeshResetSelfHealer(rt, store=_MemStore("mh"), rpc_fn=_empty_gw_rpc, poll_delays=(0.0,))
    snap = healer.refresh_known_snapshots()[_util.norm_mac_colon(target_mac)]
    res, gw_label = await healer._try_mesh_v1_secure_provision(snap)
    assert res is not None and res.device_confirmed and not res.cloud_done_confirmed
    assert gw_label == "RouterProxy/proxy_best"
    assert attempts == ["proxy_best"]
async def test_self_heal_fresh_registered_blocks_manual_reprovision(monkeypatch) -> None:
    target_mac = "AA:BB:CC:DD:EE:22"
    target_did = "990002004"
    adp = BleAdapter(EventBus())
    adp._note_registered_seen(target_mac, time.monotonic())
    rt, _dev, _acct, _writes, _named, _state = _build_self_heal_env(
        target_mac=target_mac, target_did=target_did, ble_adapter=adp
    )

    called = False

    async def _never_prov(**kwargs: Any) -> ProvisionResult:
        nonlocal called
        called = True
        raise AssertionError("must not provision when fresh registered=1 evidence exists")

    monkeypatch.setattr(self_heal_mod, "async_provision_mesh_secure", _never_prov)

    async def _empty_gw_rpc(*args: Any) -> dict[str, Any]:
        _ = args
        return {"result": []}

    healer = MeshResetSelfHealer(rt, store=_MemStore("mh"), rpc_fn=_empty_gw_rpc, poll_delays=(0.0,))
    healer.refresh_known_snapshots()
    healer._pending_reset_macs[_util.norm_mac_colon(target_mac)] = {"ts": 1.0, "stage": "detected"}
    out = await healer.async_check_and_heal(target_mac=target_mac, force=True)
    assert out["ok"] is True
    assert called is False
async def test_self_heal_multihome_isolation_refuses_other_home_keys() -> None:
    other_dev = _DummyDev(
        did="990009999",
        mac="AA:BB:CC:DD:EE:99",
        model="linju.switch.sw0a01",
        name="Other Home Switch",
        home="HomeB",
        raw={"pdid": 12261},
    )
    rt, _dev, _acct, _writes, _named, _state = _build_self_heal_env(
        target_mac="AA:BB:CC:DD:EE:25",
        target_did="990002005",
        home="HomeA",
        extra_devices=[other_dev],
        bmk={
            "990009999": {
                "net_key": {"id": "00", "key": "11" * 16},
                "app_key": {"id": "00", "key": "22" * 16, "bind_id": "00"},
                "iv_index": 9,
                "pdid": 12261,
                "mac": "AA:BB:CC:DD:EE:99",
            }
        },
    )
    healer = MeshResetSelfHealer(rt, store=_MemStore("mh"), poll_delays=(0.0,))
    snap = healer.refresh_known_snapshots()[_util.norm_mac_colon("AA:BB:CC:DD:EE:25")]
    net_key, _nk_idx, _iv, app_key, _ak_idx, pdid = healer._resolve_mesh_v1_params(snap)
    assert net_key == b""
    assert app_key == b""
    assert pdid == 12261
