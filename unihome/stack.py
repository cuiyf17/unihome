# ruff: noqa: E402, F401, F811, F821, F822
"""One builder for the whole UniHome stack, shared by the HA integration and the daemon.

``build_stack(options, bus, providers)`` creates the transports whose source is available,
a :class:`~unihome.router.TransportRouter`, the core :class:`~unihome.core.hub.Hub` and the
BLE adapter, and returns a :class:`Stack` with ``start()`` / ``stop()``. It runs inside the
caller's event loop and starts no thread.

* ``options`` is a plain dict (HA config-entry options or the daemon's JSON). Every key is
  optional; see :data:`DEFAULT_OPTIONS` and docs/api.md.
* ``providers`` are injected objects (tokens, central-hub certificate, BLE bindkeys, a
  zeroconf browser, a TCP probe). The stack never fetches credentials itself.
* Transports turn on by themselves when their source is found; ``transports.<kind>.enabled``
  set to ``true`` / ``false`` overrides detection.
* Detection is read-only: loopback or configured TCP connect, zeroconf *browse* (never
  advertise), data held by providers. Nothing is sent to a device by the builder.
* Transport modules and collaborators are imported lazily; a missing or failing transport is reported in
  ``Stack.status`` and never prevents the others from starting.
"""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


import asyncio
import contextlib
import dataclasses
import importlib
import ipaddress
import logging
import sys
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar, runtime_checkable

from unihome.core.bus import EventBus
from unihome.core.types import DEFAULT_PRIORITY, DeviceInfo, TransportKind
from unihome.net.engine import (
    maybe_await as _maybe_await,
    tcp_probe as _engine_tcp_probe,
    unix_socket_present as _unix_socket_present,
)

def _preload_modules_sync(names: Iterable[str]) -> None:
    """Import modules off the event loop so HA never warns on loop-thread imports."""
    for name in names:
        with contextlib.suppress(ImportError):
            importlib.import_module(name)

_load_split_part('_stack_part_2', globals())


_load_split_part('_stack_stack_1_1', globals())
class Stack(_StackSplitMixin1):
    """Running (or startable) UniHome stack. Create with :func:`build_stack`."""
    def __init__(self, *, options: dict[str, Any], bus: EventBus, providers: Providers, parts: StackParts) -> None:
        self.options = options
        self.bus = bus
        self.providers = providers
        self.parts = parts
        self.transports: list[Any] = []
        self.status: dict[TransportKind, TransportStatus] = {}
        self.warnings: list[str] = []
        self.router: Any = None
        self.hub: Any = None
        self.ble: Any = None
        self.ble_source: Any = None
        self.mesh_pool: Any = None
        self.started = False
        self.instance_priority: dict[int, int] = {}   # id(transport) -> priority, per instance
        self.platforms: list[dict[str, Any]] = []      # transports built from options["platforms"]
        self._lock = asyncio.Lock()
        self._spec_unsub: Callable[[], None] | None = None
        self._built_keys: dict[TransportKind, set[str]] = {}
    async def _preload_modules(self, kinds: Iterable[TransportKind] = (), *, extra: Iterable[str] = ()) -> None:
        needed: list[str] = []
        seen: set[str] = set()
        for kind in kinds:
            if kind in self.parts.factories:
                continue
            if (self.options.get("transports") or {}).get(kind, {}).get("enabled") is False:
                continue
            mod = TRANSPORT_MODULES.get(kind)
            if mod and mod not in sys.modules and mod not in seen:
                seen.add(mod)
                needed.append(mod)
        for mod in extra:
            if mod and mod not in sys.modules and mod not in seen:
                seen.add(mod)
                needed.append(mod)
        if needed:
            await asyncio.to_thread(_preload_modules_sync, needed)
    async def _build_all(self, *, only_new: bool) -> list[Any]:
        kinds = [kind for kind in TransportKind if kind is not TransportKind.BLE]
        await self._preload_modules(kinds)
        batches = await asyncio.gather(*(self._build_transport(kind, only_new=only_new) for kind in kinds))
        return [tr for batch in batches for tr in batch]


# ---- default collaborators (lazy imports) -----------------------------------

def _router_default(transports: list[Any], bus: EventBus, router_options: dict[str, Any],
                    priorities: dict[TransportKind, int],
                    instance_priority: Mapping[int, int] | None = None) -> Any:
    mod = importlib.import_module("unihome.router")
    names = {f.name for f in dataclasses.fields(mod.RouterConfig)}
    kw = {k: v for k, v in router_options.items() if k in names and k != "priority"}
    cfg = mod.RouterConfig(**kw)
    cfg.priority = {**cfg.priority, **priorities}
    router = mod.TransportRouter([], bus, config=cfg)
    inst = instance_priority or {}
    for t in transports:
        router.add_transport(t, priority=inst.get(id(t)))
    return router


def _hub_default(bus: EventBus, router: Any, providers: Providers, hub_options: dict[str, Any]) -> Any:
    mod = importlib.import_module("unihome.core.hub")
    return mod.Hub(bus, router, spec_loader=providers.spec_loader, overrides=providers.overrides,
                   validate=bool(hub_options.get("validate", True)))


def _ble_default(bus: EventBus, providers: Providers, ble_options: dict[str, Any]) -> Any:
    mod = importlib.import_module("unihome.ble")
    return mod.BleAdapter(bus, providers.bindkeys, mod.BleSettings.from_dict(ble_options))


def _ble_source_default(adapter: Any) -> Any:
    src_mod = importlib.import_module("unihome.ble.sources")
    if sys.platform == "darwin" and src_mod.has_native_macos_ble():
        return src_mod.NativeMacosBleSource(adapter)
    return src_mod.BleakSource(adapter) if src_mod.has_bleak() else None


def _link_gateway_peers(transports: Iterable[Any]) -> None:
    """Wire sibling ``gateway_root`` transports so dual gateways share BLE Mesh standby state."""
    gws = [t for t in transports if getattr(t, "kind", None) is TransportKind.GATEWAY_ROOT]
    for gw in gws:
        fn = getattr(gw, "set_peers", None)
        if callable(fn):
            fn(gws)


async def _build_platforms_async(stack: Stack) -> list[Any]:
    popts = stack.options.get("platforms") or {}
    if not popts:
        return []
    try:
        mod = importlib.import_module("unihome.platforms")
        registry = stack.parts.platform_registry or await asyncio.to_thread(mod.default_registry)
        want_names = [
            pname
            for pname, pcfg in popts.items()
            if isinstance(pcfg, Mapping) and pcfg.get("enabled") is not False and pname in registry
        ]
        if want_names:
            def _materialize_platforms() -> None:
                for pname in want_names:
                    with contextlib.suppress(Exception):
                        registry.get(pname)

            await asyncio.to_thread(_materialize_platforms)
        rep = mod.build_platform_transports(registry, popts, stack.bus, stack.providers)
    except ImportError as exc:
        stack.warnings.append(f"platforms not installed: {exc}")
        return []
    out = []
    for bt in rep.transports:
        stack.instance_priority[id(bt.transport)] = bt.priority
        stack.platforms.append({"platform": bt.platform, "transport": bt.spec.name,
                                "kind": bt.spec.kind.value, "priority": bt.priority,
                                "host": str(bt.options.get("host", ""))})
        out.append(bt.transport)
    stack.warnings.extend(f"platform {m}" for m in rep.errors)
    stack.warnings.extend(f"platform {m}" for m in rep.skipped if "disabled" not in m)
    return out


async def build_stack(options: Mapping[str, Any] | None, bus: EventBus,
                      providers: Providers | None = None, *,
                      parts: StackParts | None = None) -> Stack:
    """Build (but do not start) the stack. Safe to call with ``options=None``.

    Raises :class:`StackOptionsError` for malformed options. Missing transports, a missing BLE
    adapter or a failing detection never raise; they show up in ``Stack.status`` / ``Stack.warnings``.
    """
    opts, warnings = normalize_options(options)
    parts = parts or StackParts()
    providers = providers or Providers()
    stack = Stack(options=opts, bus=bus, providers=providers, parts=parts)
    stack.warnings.extend(warnings)
    preload_extra: list[str] = ["unihome.router", "unihome.core.hub", "unihome.account_providers"]
    if opts.get("ble", {}).get("enabled", True):
        preload_extra.append("unihome.ble")
    if opts.get("platforms"):
        preload_extra.append("unihome.platforms")
    await stack._preload_modules(extra=preload_extra)

    ble_opts = dict(opts["ble"])
    if ble_opts.get("enabled", True):
        try:
            stack.ble = (parts.ble_factory or _ble_default)(bus, providers, ble_opts)
            if ble_opts.get("local_radio"):
                stack.ble_source = (parts.ble_source_factory or _ble_source_default)(stack.ble)
                if stack.ble_source is None:
                    stack.warnings.append("local_radio requested but no BLE scanner backend is available")
        except ImportError as exc:
            stack.warnings.append(f"BLE module not installed: {exc}")

    stack.transports = await stack._build_all(only_new=False)
    stack.transports.extend(await _build_platforms_async(stack))
    _link_gateway_peers(stack.transports)
    priorities = {k: s.priority for k, s in stack.status.items()}

    try:
        if parts.router_factory is None:
            stack.router = _router_default(stack.transports, bus, opts["router"], priorities,
                                           stack.instance_priority)
        else:
            stack.router = parts.router_factory(stack.transports, bus, opts["router"], priorities)
        stack.hub = (parts.hub_factory or _hub_default)(bus, stack.router, providers, opts["hub"])
    except ImportError as exc:
        raise RuntimeError(f"core/router modules are not installed: {exc}") from None

    for t in stack.transports:
        if t.kind is TransportKind.ESPHOME_MESH and hasattr(t, "pool"):
            stack.mesh_pool = t.pool
            if stack.ble is not None and getattr(t, "adapter", None) is not stack.ble:
                if callable(getattr(t, "set_adapter", None)):
                    t.set_adapter(stack.ble)
                else:
                    t.adapter = stack.ble
                    t.pool.adapter = stack.ble
                    if hasattr(t, "_sync_mesh_to_adapter"):
                        t._sync_mesh_to_adapter()
    return stack
