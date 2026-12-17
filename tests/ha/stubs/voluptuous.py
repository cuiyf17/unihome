"""Lightweight voluptuous stand-in with schema validation and default population."""
from __future__ import annotations

import copy
from typing import Any

UNDEFINED = object()
PREVENT_EXTRA = 0
ALLOW_EXTRA = 1
REMOVE_EXTRA = 2


class Invalid(Exception):
    pass


class MultipleInvalid(Invalid):
    def __init__(self, errors: list[Invalid] | None = None) -> None:
        self.errors = errors or []
        super().__init__(", ".join(str(e) for e in self.errors))


class Marker:
    def __init__(self, key: Any, default: Any = UNDEFINED, **kw: Any) -> None:
        self.key = key
        self.default = default
        self.description = kw.get("description")

    def __hash__(self) -> int:
        return hash(self.key)

    def __eq__(self, other: Any) -> bool:
        return getattr(other, "key", other) == self.key


class Required(Marker):
    pass


class Optional(Marker):
    pass


def _copy_default(default: Any) -> Any:
    if callable(default):
        return default()
    if isinstance(default, (dict, list, set)):
        return copy.deepcopy(default)
    return default


def _validate_value(validator: Any, value: Any, path: str) -> Any:
    if isinstance(validator, Schema):
        return validator(value)
    if isinstance(validator, dict):
        return Schema(validator)(value)
    if isinstance(validator, list):
        if not isinstance(value, list):
            raise Invalid(f"expected a list for {path}, got {type(value).__name__}")
        if len(validator) == 1:
            elem_v = validator[0]
            return [_validate_value(elem_v, item, f"{path}[{i}]") for i, item in enumerate(value)]
        return list(value)
    if isinstance(validator, tuple) and len(validator) == 2 and validator[0] == "In":
        container = validator[1]
        if value not in container:
            raise Invalid(f"value {value!r} not in {container!r} for {path}")
        return value
    if isinstance(validator, tuple) and len(validator) == 2 and validator[0] == "Any":
        last_err: Exception | None = None
        for sub in validator[1]:
            try:
                return _validate_value(sub, value, path)
            except (Invalid, ValueError, TypeError) as err:
                last_err = err
        raise Invalid(f"no valid value for {path}: {last_err}")
    if isinstance(validator, tuple) and len(validator) == 2 and validator[0] == "All":
        cur = value
        for sub in validator[1]:
            cur = _validate_value(sub, cur, path)
        return cur
    if validator is object:
        return value
    if validator is int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise Invalid(f"expected int for {path}, got {type(value).__name__}")
        return value
    if validator is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise Invalid(f"expected float for {path}, got {type(value).__name__}")
        return float(value)
    if validator is bool:
        if not isinstance(value, bool):
            raise Invalid(f"expected bool for {path}, got {type(value).__name__}")
        return value
    if validator is str:
        if not isinstance(value, str):
            raise Invalid(f"expected str for {path}, got {type(value).__name__}")
        return value
    if validator is dict:
        if not isinstance(value, dict):
            raise Invalid(f"expected dict for {path}, got {type(value).__name__}")
        return value
    if validator is list:
        if not isinstance(value, list):
            raise Invalid(f"expected list for {path}, got {type(value).__name__}")
        return value
    if isinstance(validator, type):
        if not isinstance(value, validator):
            raise Invalid(f"expected {validator.__name__} for {path}, got {type(value).__name__}")
        return value
    if callable(validator):
        try:
            return validator(value)
        except Invalid:
            raise
        except (ValueError, TypeError) as err:
            raise Invalid(str(err)) from err
    if value != validator:
        raise Invalid(f"expected {validator!r} for {path}, got {value!r}")
    return value


class Schema:
    def __init__(self, schema: Any, required: bool = False, extra: int = PREVENT_EXTRA, **kw: Any) -> None:
        self.schema = schema
        self.required = required
        self.extra = extra

    def __call__(self, data: Any) -> Any:
        if not isinstance(self.schema, dict):
            return _validate_value(self.schema, data, "data")
        if not isinstance(data, dict):
            raise Invalid(f"expected a dictionary, got {type(data).__name__}")

        out: dict[Any, Any] = {}
        matched_keys: set[Any] = set()
        errors: list[Invalid] = []

        for key_spec, val_spec in self.schema.items():
            key_name = getattr(key_spec, "key", key_spec)
            is_req = isinstance(key_spec, Required) or (
                self.required and not isinstance(key_spec, Optional)
            )
            default = getattr(key_spec, "default", UNDEFINED)

            if key_name in data:
                matched_keys.add(key_name)
                try:
                    out[key_name] = _validate_value(val_spec, data[key_name], str(key_name))
                except Invalid as err:
                    errors.append(err)
            elif default is not UNDEFINED:
                try:
                    out[key_name] = _validate_value(val_spec, _copy_default(default), str(key_name))
                except Invalid as err:
                    errors.append(err)
            elif is_req:
                errors.append(Invalid(f"required key not provided @ data[{key_name!r}]"))

        for k, v in data.items():
            if k in matched_keys:
                continue
            if self.extra == ALLOW_EXTRA:
                out[k] = v
            elif self.extra == REMOVE_EXTRA:
                continue
            else:
                errors.append(Invalid(f"extra keys not allowed @ data[{k!r}]"))

        if errors:
            if len(errors) == 1:
                raise errors[0]
            raise MultipleInvalid(errors)
        return out

    def extend(self, other: Any, **kw: Any) -> Schema:
        if isinstance(self.schema, dict) and isinstance(other, dict):
            return Schema({**self.schema, **other}, required=self.required, extra=kw.get("extra", self.extra))
        return Schema(other, **kw)


def In(container: Any) -> Any:  # noqa: N802 - voluptuous API name
    return ("In", tuple(container))


def Any(*validators: Any) -> Any:  # noqa: N802 - voluptuous API name
    return ("Any", validators)


def All(*validators: Any) -> Any:  # noqa: N802 - voluptuous API name
    return ("All", validators)


def Coerce(target_type: type[Any]) -> Any:  # noqa: N802 - voluptuous API name
    def _coerce(value: Any) -> Any:
        try:
            return target_type(value)
        except (ValueError, TypeError) as err:
            raise Invalid(f"expected {target_type.__name__}: {err}") from err
    return _coerce


def Range(*, min: Any = None, max: Any = None) -> Any:  # noqa: N802, A002 - voluptuous API name
    def _range(value: Any) -> Any:
        if min is not None and value < min:
            raise Invalid(f"value must be at least {min}")
        if max is not None and value > max:
            raise Invalid(f"value must be at most {max}")
        return value
    return _range
