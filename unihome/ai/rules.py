# ruff: noqa: E402, F401, F811, F821, F822
"""Rules written in plain words, compiled once by the model, then run locally.

The model turns the user's sentence into a structured rule::

    {"name": "...",
     "triggers": [{"type": "state", "device": "d2", "prop": "sensor.temperature",
                   "op": "gt", "value": 28},
                  {"type": "time", "at": "07:30", "days": [0, 1, 2, 3, 4]},
                  {"type": "interval", "minutes": 15}],
     "conditions": [{"type": "state", "device": "d1", "prop": "light.on", "op": "eq",
                     "value": false},
                    {"type": "time", "after": "18:00", "before": "23:30"}],
     "actions": [<plan actions>], "cooldown_s": 60, "max_per_hour": 6}

:func:`validate_rule` checks it with the same validator as commands (allowed devices only,
writable props, values in range, no raw commands) and refuses risky devices outright: a rule
runs with nobody watching, so it may never touch a lock, opener, valve, heater, cooking
appliance, alarm panel or camera. A compiled rule starts ``pending``; it only runs after the
user approves it in the panel. Then :class:`RuleEngine` runs it with no AI call per trigger.

Loop guards: per-rule cooldown and max runs per hour; a device change caused by a rule's own
write within a few seconds never triggers rules; two rules writing different values to one
prop within ``fight_s`` are stopped (the second run is skipped); and approving a rule that
would form a trigger cycle with enabled rules is refused.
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
import datetime as dt
import logging
import math
import re
import secrets
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .catalog import AiProp, Catalog, clean_text
from .executor import Executor
from .plan import StepError, check_step, check_value
_load_split_part('_rules_part_1', globals())
_load_split_part('_rules_part_2', globals())


STORED_KEYS = ("id", "text", "status", "error", "summary", "name", "triggers", "conditions",
               "actions", "cooldown_s", "max_per_hour")


def _referenced_devices(raw: Mapping[str, Any]) -> set[str]:
    dids: set[str] = set()
    for key in ("triggers", "conditions", "actions"):
        items = raw.get(key)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, Mapping):
                    dev = item.get("device")
                    if isinstance(dev, str) and dev:
                        dids.add(dev)
    return dids


class RuleBook:
    """The user's rules: add (pending), approve, disable, delete; feeds the engine."""

    __slots__ = ("_catalog", "_deferred", "_device_pending", "engine", "rules")

    def __init__(
        self,
        engine: RuleEngine,
        catalog: Callable[[], Catalog],
        *,
        device_pending: Callable[[str], bool] | None = None,
    ) -> None:
        self.engine = engine
        self._catalog = catalog
        self._device_pending = device_pending
        self.rules: list[dict[str, Any]] = []
        self._deferred: set[str] = set()

    def load(self, stored: Any) -> None:
        self._deferred.clear()
        raw_list = stored[:MAX_RULES] if isinstance(stored, list) else []
        if not raw_list:
            self.rules = []
            self.engine.set_rules([])
            return
        cat = self._catalog()
        out: list[dict[str, Any]] = []
        for raw in raw_list:
            try:
                clean = load_rule(raw, cat)
            except RuleError:
                continue
            if clean["error"] and isinstance(raw, Mapping) and raw.get("status") == "enabled":
                missing = [d for d in _referenced_devices(raw) if cat.resolve(d) is None]
                if missing and (
                    not cat.devices
                    or (self._device_pending is not None and all(self._device_pending(d) for d in missing))
                ):
                    clean["status"] = "enabled"
                    clean["error"] = ""
                    self._deferred.add(clean["id"])
            out.append(clean)
        self.rules = out
        self.engine.set_rules(self.rules)

    def reindex(self) -> None:
        """Re-check deferred rules once device specs arrive and rebuild the engine index."""
        if self._deferred:
            cat = self._catalog()
            if cat.devices:
                for i, r in enumerate(self.rules):
                    if r["id"] not in self._deferred:
                        continue
                    missing = [d for d in _referenced_devices(r) if cat.resolve(d) is None]
                    if (
                        missing
                        and self._device_pending is not None
                        and all(self._device_pending(d) for d in missing)
                    ):
                        continue
                    self._deferred.discard(r["id"])
                    self.rules[i] = load_rule(r, cat)
        self.engine.set_rules(self.rules)

    def to_store(self) -> list[dict[str, Any]]:
        return [{k: r.get(k) for k in STORED_KEYS if k in r} for r in self.rules]

    def get(self, rid: Any) -> dict[str, Any]:
        for r in self.rules:
            if r["id"] == rid:
                return r
        raise KeyError("unknown rule")

    def add(self, rule: dict[str, Any]) -> dict[str, Any]:
        if len(self.rules) >= MAX_RULES:
            raise RuleError(f"at most {MAX_RULES} rules")
        rule = {**rule, "status": "pending"}
        self.rules.append(rule)
        self.engine.set_rules(self.rules)
        return rule

    def approve(self, rid: Any) -> dict[str, Any]:
        r = self.get(rid)
        fresh = load_rule({**r, "status": "pending"}, self._catalog())
        if fresh["error"]:
            raise RuleError(fresh["error"])
        enabled = [x for x in self.rules if x.get("status") == "enabled" and x["id"] != r["id"]]
        cycle = find_cycle(enabled + [fresh])
        if cycle:
            raise RuleError("rules would trigger each other in a loop: " + " -> ".join(cycle))
        r.update(fresh)
        r["status"] = "enabled"
        r["error"] = ""
        self.engine.set_rules(self.rules)
        return r

    def disable(self, rid: Any) -> dict[str, Any]:
        r = self.get(rid)
        r["status"] = "disabled"
        self.engine.set_rules(self.rules)
        return r

    def delete(self, rid: Any) -> None:
        r = self.get(rid)
        self.rules.remove(r)
        self.engine.set_rules(self.rules)

    def rows(self) -> list[dict[str, Any]]:
        return [{**{k: r.get(k) for k in STORED_KEYS if k in r}, **self.engine.stats(r["id"])}
                for r in self.rules]


__all__ = [
    "MAX_RULES",
    "RULE_PROMPT",
    "RuleBook",
    "RuleEngine",
    "RuleError",
    "compile_rule",
    "find_cycle",
    "in_window",
    "load_rule",
    "new_rule",
    "validate_rule",
]
