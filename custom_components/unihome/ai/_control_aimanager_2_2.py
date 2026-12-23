from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'control' == '__init__' else _il.import_module('.control', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _AiManagerSplitMixin2:
    __slots__ = ()

    # ------------------------------------------------------------ actions

    async def command(
        self,
        text: str,
        *,
        lang: str | None,
        source: str,
        dry_run: bool = False,
        conversation_id: str | None = None,
        context_note: str = "",
    ) -> dict[str, Any]:
        if not self.enabled:
            zh = str(lang or "").lower().startswith("zh")
            return {
                "plan_id": None, "plan": None, "done": [], "skipped": [],
                "pending_confirm": [], "batch": None, "error": "ai_disabled", "fast": False,
                "answer": "AI 控制未开启。" if zh else "AI control is off.",
            }
        from .voice import SPEAK_SOURCES

        fast = self.service.try_fast(text, source=source)
        if fast is None:
            await self.ensure_ready()          # a simple command needs no endpoint lookup
        out = await self.service.command(
            text,
            lang=lang,
            source=source,
            dry_run=dry_run,
            conversation_id=conversation_id,
            context_note=context_note,
            fast=fast,
        )
        if not dry_run and out.get("plan_id") and out.get("pending_confirm"):
            await self._apply_ai_direct(out, lang=lang, source=source)
        if out.get("done"):
            self._cat_dirty = True
        if not dry_run and source in SPEAK_SOURCES:
            self.voice.spawn_answer(str(out.get("answer") or ""), lang)
        return out
    async def _apply_ai_direct(self, out: dict[str, Any], *, lang: str | None, source: str) -> None:
        if not self._features().get("ai_direct_label", False):
            return
        plan_id = out.get("plan_id")
        pending = self.service._pending.get(plan_id) if isinstance(plan_id, str) else None
        if pending is None or not pending.steps:
            return
        from unihome.ai.catalog import RISK_LOCK
        from unihome.ai.client import strip_emoji
        from unihome.ai.plan import _lock_safe
        from unihome.ai.service import compose_answer

        reg_lookups = getattr(self.rt, "_reg_lookups", None)
        dev_reg = reg_lookups()[0] if callable(reg_lookups) else None
        if dev_reg is None:
            return
        direct_steps = []
        remaining_steps = []
        for step in pending.steps:
            is_direct = self._device_has_ai_direct_label(step.did, _dev_reg=dev_reg)
            if is_direct and step.risk == RISK_LOCK and not _lock_safe(
                None, step.kind, step.target, step.shown, step.args  # type: ignore[arg-type]
            ):
                is_direct = False
            if is_direct:
                # Keep step.risk intact so audit logs and undo lock protections remain enforced.
                direct_steps.append(dataclasses.replace(step, needs_confirm=False))
            else:
                remaining_steps.append(step)
        if not direct_steps:
            return
        if remaining_steps:
            pending.steps = remaining_steps
            out["pending_confirm"] = [s.to_dict() for s in remaining_steps]
        else:
            self.service._pending.pop(plan_id, None)
            out["plan_id"] = None
            out["pending_confirm"] = []
        res = await self.executor.run(
            direct_steps,
            source=source,
            reason=pending.reason,
            cooldown=not out.get("fast"),
        )
        out["done"] = [*out.get("done", ()), *res.done]
        out["skipped"] = [*out.get("skipped", ()), *res.skipped]
        if out.get("batch") is None:
            out["batch"] = res.batch
        rejected = len((out.get("plan") or {}).get("rejected") or ())
        reply = str((out.get("plan") or {}).get("reply") or "")
        ans = compose_answer(
            lang,
            done=out["done"],
            pending=out["pending_confirm"],
            skipped=out["skipped"],
            reply=reply,
            rejected=rejected,
        )
        if self.service.strip_emoji and ans:
            ans = strip_emoji(ans)
        out["answer"] = ans
    async def compile_rule(self, text: str, lang: str | None) -> dict[str, Any]:
        from unihome.ai.rules import compile_rule

        await self.ensure_ready()
        rule = await compile_rule(self.service, text, lang)
        self.book.add(rule)
        self._save_rules()
        return rule
    def _ensure_book_loaded(self) -> RuleBook:
        if self._book is None:
            raw = (getattr(self.rt.entry, "options", None) or {}).get("ai_rules")
            stored = fast_copy(raw) if raw else list(DEFAULT_OPTIONS["ai_rules"])
            if stored:
                self.book.load(stored)
        return self.book
    def approve_rule(self, rid: str) -> dict[str, Any]:
        r = self._ensure_book_loaded().approve(rid)
        self._save_rules()
        return r
    def disable_rule(self, rid: str) -> dict[str, Any]:
        r = self._ensure_book_loaded().disable(rid)
        self._save_rules()
        return r
    def delete_rule(self, rid: str) -> None:
        self._ensure_book_loaded().delete(rid)
        self._save_rules()
    def _save_rules(self) -> None:
        rules_store = self.book.to_store()
        if isinstance(getattr(self.rt, "applied_options", None), dict):
            self.rt.applied_options["ai_rules"] = fast_copy(rules_store)
        update_entry_options(self.hass, self.rt.entry, ai_rules=rules_store)
        self._sync_subscriptions()
        self._schedule_tick()
    def set_allowed_many(self, dids: list[str], allowed: bool) -> list[str]:
        target = set(dids)
        if not target:
            return list(self._allowed)
        if allowed and target <= self._allowed_set:
            return list(self._allowed)
        if not allowed and target.isdisjoint(self._allowed_set):
            return list(self._allowed)
        cur = [d for d in self._allowed if d not in target]
        if allowed:
            seen = set(cur)
            for d in dids:
                if d not in seen:
                    cur.append(d)
                    seen.add(d)
        self._update_ai_options(allowed=cur)
        self._sync_allowed()
        self._cat = None
        self._cat_dirty = True
        if self._book is not None:
            self._book.reindex()
        self._sync_subscriptions()
        return cur
    def set_allowed(self, did: str, allowed: bool) -> list[str]:
        return self.set_allowed_many([did], allowed)
    def stop_all(self) -> None:
        """The one switch: AI actions off (rules and steward included), persisted."""
        if self.cfg.get("actions_enabled", True) is False and (
            self._executor is None or not self._executor.enabled
        ):
            return
        self._update_ai_options(actions_enabled=False)
        if self._executor is not None:
            self._executor.enabled = False
    def rule_rows(self) -> list[dict[str, Any]]:
        """Return rule summary rows without instantiating RuleBook when AI is off."""
        if self._book is not None:
            return self._book.rows()
        raw = (getattr(self.rt.entry, "options", None) or {}).get("ai_rules")
        return [dict(r) for r in raw if isinstance(r, Mapping)] if isinstance(raw, list) else []
    def pending_rows(self) -> list[dict[str, Any]]:
        """Return pending confirm plans without instantiating AiService."""
        return self._service.pending() if self._service is not None else []
    def audit_rows(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return audit log rows without instantiating Executor."""
        return self._executor.audit(limit) if self._executor is not None else []
    # ------------------------------------------------------------ payload

    def status(self) -> dict[str, Any]:
        base, model = self.endpoint()
        actions_on = self._executor.enabled if self._executor is not None else (
            self.enabled and bool(self.cfg.get("actions_enabled", True))
        )
        if self._steward is not None:
            steward_st = self._steward.status()
        else:
            from unihome.ai.steward import STEWARD_PROMPT

            steward_st = {
                "enabled": self.enabled and bool(self.cfg.get("steward")),
                "interval_s": max(300, int(self.cfg.get("steward_interval_s") or 900)),
                "last": None,
                "prompt": STEWARD_PROMPT,
            }
        from unihome.ai.presets import preset_payload, resolve_protocol

        proto = resolve_protocol(str(self.cfg.get("protocol") or "auto"), base)
        return {
            "enabled": self.enabled,
            "actions_enabled": actions_on,
            "endpoint": base, "model": model, "protocol": proto,
            "presets": preset_payload(),
            "detected": bool(self.detected) and not self.cfg.get("base_url"),
            "key_set": bool(self.cfg.get("api_key")),
            "allowed": self.allowed,
            "steward": steward_st,
            "rules": len(self.rule_rows()),
            "pending": len(self._service.pending()) if self._service is not None else 0,
            "privacy": dict(PRIVACY),
        }
    def devices(self) -> list[dict[str, Any]]:
        devs = self.hub.devices
        if not devs:
            return []
        from unihome.ai.catalog import _slug, risk_of

        allowed = self._allowed_set
        spec_for = self.hub.spec_for
        cache = self._risk_cache
        dev_reg, area_reg = self.rt._reg_lookups()
        name_and_room = self.rt._reg_name_and_room
        out = []
        for did, info in devs.items():
            reg_name, _room = name_and_room(did, info, _dev_reg=dev_reg, _area_reg=area_reg)
            display_name = reg_name or info.name or info.model or did
            spec = spec_for(did)
            risk = None
            if spec is not None:
                cached = cache.get(did)
                if cached is not None and cached[0] is spec and cached[1] == display_name:
                    risk = cached[2]
                else:
                    risk = risk_of(
                        _slug(spec.urn.name),
                        (svc.name for svc in spec.services.values()),
                        display_name,
                    )
                    cache[did] = (spec, display_name, risk)
            out.append({
                "did": did,
                "name": display_name,
                "allowed": did in allowed,
                "risk": risk,
                "has_spec": spec is not None,
            })
        return out
