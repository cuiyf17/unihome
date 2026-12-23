# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'spec' == '__init__' else _il.import_module('.spec', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

_LOG = logging.getLogger(__name__)
INT_FORMATS = frozenset(
    {"uint8", "uint16", "uint32", "uint64", "int8", "int16", "int32", "int64"}
)
NUMERIC_FORMATS = INT_FORMATS | {"float"}
_SCALAR = (bool, int, float, str)      # what a value-list ``value`` may be
def _hint_miot_type(model: str | None) -> str | None:
    """Return explicit ``miot_type`` URN override from bundled customizes when present."""
    if not model:
        return None
    with contextlib.suppress(Exception):
        from unihome.core.customizes.hints import device_hints

        mt = getattr(device_hints(None, str(model)), "miot_type", None)
        if isinstance(mt, str) and mt.strip():
            return mt.strip()
    return None
async def _async_hint_miot_type(model: str | None) -> str | None:
    """Resolve ``miot_type`` override without blocking the event loop on uncached JSON reads."""
    if not model:
        return None
    try:
        from unihome.core.customizes import store as _store_mod
    except Exception:
        return None
    if _store_mod._shipped_cached.cache_info().currsize > 0 or _store_mod._use_rodata():
        return _hint_miot_type(model)
    return await asyncio.to_thread(_hint_miot_type, model)
def _user_hint_miot_type(model: str | None) -> str | None:
    """Return user-configured ``miot_type`` override (excluding shipped defaults)."""
    if not model:
        return None
    with contextlib.suppress(Exception):
        from unihome.core.customizes import store as _store_mod

        user = _store_mod.get_user_customizes()
        if not user:
            return None
        from unihome.core.customizes.hints import device_hints

        mt = getattr(device_hints(None, str(model), _store_mod.Customizes().with_user(user)), "miot_type", None)
        if isinstance(mt, str) and mt.strip():
            return mt.strip()
    return None
def _patches_equal(a: Any, b: Any) -> bool:
    if a is b:
        return True
    if a is None or b is None:
        return False
    if hasattr(a, "patches") and hasattr(b, "patches"):
        return (
            a.patches == b.patches
            and getattr(a, "_rodata_shipped", False) == getattr(b, "_rodata_shipped", False)
            and getattr(a, "errors", None) == getattr(b, "errors", None)
        )
    try:
        return bool(a == b)
    except Exception:
        return False
class SpecError(Exception):
    """Spec document is malformed or could not be loaded."""
# --------------------------------------------------------------------- urn


@dataclass(frozen=True, slots=True)
class Urn:
    """``urn:<namespace>:<kind>:<name>:<value>[:<vendor>[:<version>]]``."""

    raw: str
    namespace: str = ""
    kind: str = ""
    name: str = ""
    value: str = ""
    vendor: str = ""
    version: int | None = None

    @classmethod
    def _from_str(cls, raw: str, *, intern_raw: bool = False) -> Urn:
        parsed = _native_parse_urn(raw)
        if parsed is not None:
            ns, kind, name, val, vendor, ver = parsed
            return cls(
                raw=sys.intern(raw) if intern_raw else raw,
                namespace=sys.intern(ns),
                kind=sys.intern(kind),
                name=sys.intern(name),
                value=sys.intern(val) if val else "",
                vendor=sys.intern(vendor) if vendor else "",
                version=ver,
            )
        if raw.startswith("urn:") and raw.count(":") >= 3:
            parts = raw.split(":")
        else:
            return cls(raw=raw, name=raw)
        if len(parts) < 4 or parts[0] != "urn":
            return cls(raw=raw, name=raw)
        ver: int | None = None
        if len(parts) > 6 and parts[6].isdigit():
            ver = int(parts[6])
        return cls(
            raw=sys.intern(raw) if intern_raw else raw,
            namespace=sys.intern(parts[1]),
            kind=sys.intern(parts[2]),
            name=sys.intern(parts[3]),
            value=sys.intern(parts[4]) if len(parts) > 4 and parts[4] else "",
            vendor=sys.intern(parts[5]) if len(parts) > 5 and parts[5] else "",
            version=ver,
        )

    @classmethod
    def parse(cls, raw: str) -> Urn:
        if not raw:
            return _EMPTY_URN if cls is Urn else cls(raw="", name="")
        if cls is Urn and type(raw) is str:
            return _parse_urn_cached(raw)
        return cls._from_str(str(raw) if type(raw) is not str else raw)

    @property
    def model_hint(self) -> str:
        """For a device urn the vendor slot holds the model with '.' -> '-'.

        Only a hint: model names may contain '-' themselves.
        """
        return self.vendor
_EMPTY_URN = Urn(raw="", name="")
_NATIVE_URN_FN: Any = False
def _native_parse_urn(raw: str) -> Any:
    global _NATIVE_URN_FN
    if _NATIVE_URN_FN is False:
        try:
            from unihome.core.native import get_native_core

            _NATIVE_URN_FN = getattr(get_native_core(), "parse_miot_urn_py", None)
        except Exception:
            _NATIVE_URN_FN = None
        if not callable(_NATIVE_URN_FN):
            _NATIVE_URN_FN = None
    if _NATIVE_URN_FN is not None:
        return _NATIVE_URN_FN(raw)
    return None
@lru_cache(maxsize=4096)
def _parse_urn_cached(raw: str) -> Urn:
    return Urn._from_str(raw, intern_raw=True)
# --------------------------------------------------------------- elements


@dataclass(frozen=True, slots=True)
class ValueRange:
    min: float
    max: float
    step: float | None = None
@dataclass(frozen=True, slots=True)
class ValueListItem:
    value: Any
    description: str = ""
class _PropListCache:
    """Lazy value-list lookup indices stored outside dataclass fields."""

    __slots__ = ("_list_cache",)
@dataclass(slots=True)
class SpecProperty(_PropListCache):
    siid: int
    piid: int
    urn: Urn
    description: str = ""
    format: str = "string"
    access: tuple[str, ...] = ()
    unit: str | None = None
    value_range: ValueRange | None = None
    value_list: tuple[ValueListItem, ...] = ()
    service_name: str = ""
    transform: dict[str, Any] | None = None     # read-side value fix from a spec patch
    icon: str | None = None
    entity_category: str | None = None

    @property
    def name(self) -> str:
        return self.urn.name

    @property
    def readable(self) -> bool:
        return "read" in self.access

    @property
    def writable(self) -> bool:
        return "write" in self.access

    @property
    def notifiable(self) -> bool:
        return "notify" in self.access

    @property
    def is_bool(self) -> bool:
        return self.format == "bool"

    @property
    def is_numeric(self) -> bool:
        return self.format in NUMERIC_FORMATS

    def _get_list_cache(
        self,
    ) -> tuple[tuple[ValueListItem, ...], frozenset[Any], dict[str, Any], dict[Any, str]]:
        vl = self.value_list
        try:
            cached = self._list_cache
        except AttributeError:
            cached = None
        if cached is None or cached[0] is not vl:
            vals: list[Any] = []
            by_desc: dict[str, Any] = {}
            by_val: dict[Any, str] = {}
            for item in vl:
                vals.append(item.value)
                by_desc.setdefault(_norm(item.description), item.value)
                by_val.setdefault(item.value, item.description)
            cached = (vl, frozenset(vals), by_desc, by_val)
            self._list_cache = cached
        return cached

    def list_value(self, description: str) -> Any:
        """Map a value-list description (case/space-insensitive) to its value."""
        if not self.value_list:
            raise KeyError(description)
        _, _, by_desc, _ = self._get_list_cache()
        want = _norm(description)
        if want in by_desc:
            return by_desc[want]
        raise KeyError(description)

    def list_description(self, value: Any) -> str | None:
        if not self.value_list:
            return None
        _, _, _, by_val = self._get_list_cache()
        try:
            return by_val.get(value)
        except TypeError:
            for item in self.value_list:
                if item.value == value:
                    return item.description
            return None
@dataclass(slots=True)
class SpecAction:
    siid: int
    aiid: int
    urn: Urn
    description: str = ""
    in_: tuple[int, ...] = ()   # piids within the same service
    out: tuple[int, ...] = ()
    service_name: str = ""

    @property
    def name(self) -> str:
        return self.urn.name
@dataclass(slots=True)
class SpecEvent:
    siid: int
    eiid: int
    urn: Urn
    description: str = ""
    arguments: tuple[int, ...] = ()  # piids
    service_name: str = ""

    @property
    def name(self) -> str:
        return self.urn.name
class _ServiceNameCache:
    """Lazy name-lookup indices stored outside dataclass fields."""

    __slots__ = ("_action_by_name", "_event_by_name", "_prop_by_name")
@dataclass(slots=True)
class SpecService(_ServiceNameCache):
    siid: int
    urn: Urn
    description: str = ""
    properties: dict[int, SpecProperty] = field(default_factory=dict)
    actions: dict[int, SpecAction] = field(default_factory=dict)
    events: dict[int, SpecEvent] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.urn.name

    def prop(self, name: str) -> SpecProperty | None:
        props = self.properties
        if not props:
            return None
        try:
            cached = self._prop_by_name
        except AttributeError:
            cached = None
        if cached is None or cached[0] != len(props):
            by_name: dict[str, SpecProperty] = {}
            for p in props.values():
                by_name.setdefault(p.name, p)
            cached = (len(props), by_name)
            self._prop_by_name = cached
        return cached[1].get(name)

    def action(self, name: str) -> SpecAction | None:
        actions = self.actions
        if not actions:
            return None
        try:
            cached = self._action_by_name
        except AttributeError:
            cached = None
        if cached is None or cached[0] != len(actions):
            by_name: dict[str, SpecAction] = {}
            for a in actions.values():
                by_name.setdefault(a.name, a)
            cached = (len(actions), by_name)
            self._action_by_name = cached
        return cached[1].get(name)

    def event(self, name: str) -> SpecEvent | None:
        events = self.events
        if not events:
            return None
        try:
            cached = self._event_by_name
        except AttributeError:
            cached = None
        if cached is None or cached[0] != len(events):
            by_name: dict[str, SpecEvent] = {}
            for e in events.values():
                by_name.setdefault(e.name, e)
            cached = (len(events), by_name)
            self._event_by_name = cached
        return cached[1].get(name)
class _DeviceSpecCache:
    """Lazy service-name index stored outside dataclass fields."""

    __slots__ = ("_services_by_name",)
@dataclass(slots=True)
class DeviceSpec(_DeviceSpecCache):
    urn: Urn
    description: str = ""
    services: dict[int, SpecService] = field(default_factory=dict)

    @property
    def type(self) -> str:
        return self.urn.raw

    def _svc_map(self) -> dict[str, list[SpecService]]:
        svcs = self.services
        try:
            cached = self._services_by_name
        except AttributeError:
            cached = None
        if cached is None or cached[0] != len(svcs):
            by_name: dict[str, list[SpecService]] = {}
            for s in svcs.values():
                by_name.setdefault(s.name, []).append(s)
            cached = (len(svcs), by_name)
            self._services_by_name = cached
        return cached[1]

    def service(self, key: int | str) -> SpecService | None:
        if isinstance(key, int):
            return self.services.get(key)
        if not self.services:
            return None
        hit = self._svc_map().get(key)
        return hit[0] if hit else None

    def services_named(self, name: str) -> list[SpecService]:
        if not self.services:
            return []
        hit = self._svc_map().get(name)
        return list(hit) if hit else []

    def prop(self, siid: int, piid: int) -> SpecProperty | None:
        s = self.services.get(siid)
        return s.properties.get(piid) if s else None

    def action(self, siid: int, aiid: int) -> SpecAction | None:
        s = self.services.get(siid)
        return s.actions.get(aiid) if s else None

    def event(self, siid: int, eiid: int) -> SpecEvent | None:
        s = self.services.get(siid)
        return s.events.get(eiid) if s else None

    def find_prop(self, service: str, prop: str) -> SpecProperty | None:
        if not self.services:
            return None
        for s in self._svc_map().get(service, ()):
            p = s.prop(prop)
            if p:
                return p
        return None

    def iter_props(self) -> Iterable[SpecProperty]:
        for s in self.services.values():
            yield from s.properties.values()
# ----------------------------------------------------------------- parsing


_NORM_RE = re.compile(r"[\s_\-]+")
_ASCII_NORM_TRANS = str.maketrans("", "", " \t\r\n\v\f\x1c\x1d\x1e\x1f_-")
@lru_cache(maxsize=2048)
def _norm_str(text: str) -> str:
    if text.isascii():
        return text.translate(_ASCII_NORM_TRANS).lower()
    return _NORM_RE.sub("", text).lower()
def _norm(text: str) -> str:
    return _norm_str(text) if type(text) is str else _norm_str(str(text))
def _int(v: Any, what: str) -> int:
    try:
        return int(v)
    except (TypeError, ValueError, OverflowError):      # OverflowError: int(float("inf"))
        raise SpecError(f"bad {what}: {str(v)[:40]!r}") from None
def _obj(v: Any, what: str) -> dict[str, Any]:
    """``v`` as a JSON object; anything else is a malformed spec."""
    if not isinstance(v, dict):
        raise SpecError(f"bad {what}: not an object")
    return v
def _seq(v: Any, what: str) -> Sequence[Any]:
    """``v`` as a JSON array (``null`` or missing is empty); anything else is a malformed spec."""
    if v is None:
        return ()
    if not isinstance(v, (list, tuple)):
        raise SpecError(f"bad {what}: not an array")
    return v
_EMPTY_DESCRIPTIONS = frozenset({"", "na", "n/a"})
_MAX_ACCESS_POOL = 32
_ACCESS_POOL: dict[tuple[str, ...], tuple[str, ...]] = {}
_MAX_VALUE_RANGE_POOL = 256
_VALUE_RANGE_POOL: dict[tuple[float, float, float | None], ValueRange] = {}
def _norm_desc(raw: Any, fallback: str = "") -> str:
    """Return ``raw`` text unless empty or an ``NA``/``N/A`` placeholder, else ``fallback``."""
    if type(raw) is str:
        text = raw
    elif not raw:
        return fallback
    else:
        text = str(raw)
    if not text:
        return fallback
    stripped = text.strip()
    if not stripped or (len(stripped) <= 3 and stripped.lower() in _EMPTY_DESCRIPTIONS):
        return fallback
    if len(text) <= 32 and text.isascii():
        return sys.intern(text)
    return text
def _extract_model(doc: dict[str, Any], model: str | None = None) -> str:
    raw_model = doc.get("model")
    m = raw_model.strip() if isinstance(raw_model, str) else ""
    if not m and isinstance(model, str):
        m = model.strip()
    return m
def _resolve_doc_urn(doc: dict[str, Any], *, urn: str | None = None, model: str | None = None) -> str:
    """Resolve a device URN from ``type``, ``spec_type``, an explicit ``urn``, or ``model``."""
    for key in ("type", "spec_type"):
        raw = doc.get(key)
        s = raw.strip() if isinstance(raw, str) else str(raw or "").strip()
        if s:
            return s
    if isinstance(urn, str) and urn.strip():
        return urn.strip()
    m = _extract_model(doc, model)
    if m:
        try:
            from unihome.core.customizes.catalog import bundled_model_urn
        except ImportError:
            return ""
        hit = bundled_model_urn(m) or bundled_model_urn(m.lower())
        if hit:
            return hit
    return ""
def normalize_spec_descriptions(spec: DeviceSpec) -> DeviceSpec:
    """Normalize empty and ``NA``/``N/A`` descriptions across a parsed or restored ``DeviceSpec``."""
    spec.description = _norm_desc(spec.description, spec.urn.name)
    for svc in spec.services.values():
        svc.description = _norm_desc(svc.description, svc.urn.name)
        for p in svc.properties.values():
            p.description = _norm_desc(p.description, p.urn.name)
            if p.value_list:
                vl = p.value_list
                new_items: list[ValueListItem] | None = None
                for idx, item in enumerate(vl):
                    fb = "" if item.value is None else str(item.value)
                    nd = _norm_desc(item.description, fb)
                    if nd != item.description:
                        if new_items is None:
                            new_items = list(vl[:idx])
                        new_items.append(ValueListItem(item.value, nd))
                    elif new_items is not None:
                        new_items.append(item)
                if new_items is not None:
                    p.value_list = tuple(new_items)
        for a in svc.actions.values():
            a.description = _norm_desc(a.description, a.urn.name)
        for e in svc.events.values():
            e.description = _norm_desc(e.description, e.urn.name)
    return spec
_MAX_CENTIWATT_HINTS = 2048
_CENTIWATT_COMMENT_TOKENS = ("0.01w", "0.01 w", "100倍", "0.01倍", "centiwatt")
_PROP_CENTIWATT_HINTS: dict[tuple[str, int, int], bool] = {}
_POOL_LOCK = threading.Lock()
def is_centiwatt_comment_prop(dev_urn: str, siid: int, piid: int) -> bool:
    """Return True if ``(dev_urn, siid, piid)`` had a centiwatt ``comment`` hint when parsed."""
    with _POOL_LOCK:
        if not _PROP_CENTIWATT_HINTS:
            return False
        return bool(_PROP_CENTIWATT_HINTS.get((dev_urn, siid, piid), False))
def _record_centiwatt_hint(dev_urn_raw: str, siid: int, piid: int, comment: Any) -> None:
    if not comment or not isinstance(comment, str):
        with _POOL_LOCK:
            if _PROP_CENTIWATT_HINTS:
                _PROP_CENTIWATT_HINTS.pop((dev_urn_raw, siid, piid), None)
        return
    low = comment.lower()
    is_cw = any(tok in low for tok in _CENTIWATT_COMMENT_TOKENS)
    with _POOL_LOCK:
        if is_cw:
            key = (dev_urn_raw, siid, piid)
            if key not in _PROP_CENTIWATT_HINTS and len(_PROP_CENTIWATT_HINTS) >= _MAX_CENTIWATT_HINTS:
                _PROP_CENTIWATT_HINTS.pop(next(iter(_PROP_CENTIWATT_HINTS)), None)
            _PROP_CENTIWATT_HINTS[key] = True
        elif _PROP_CENTIWATT_HINTS:
            _PROP_CENTIWATT_HINTS.pop((dev_urn_raw, siid, piid), None)
