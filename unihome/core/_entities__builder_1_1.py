# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'entities' == '__init__' else _il.import_module('.entities', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class __BuilderSplitMixin1:
    __slots__ = ()

    # -- helpers

    def _is_skipped_service(self, svc: SpecService) -> bool:
        if svc.name == "virtual-service" and (
            getattr(self.spec.urn, "name", "") == "gateway"
            or self.model.startswith("xiaomi.gateway.")
            or _is_central_virtual_service(svc)
        ):
            return False
        return svc.name in _SKIP_SERVICES
    def excluded_service(self, svc: SpecService) -> bool:
        return self._is_skipped_service(svc) or f"s:{svc.siid}" in self.ov.exclude
    def ok_prop(self, p: SpecProperty) -> bool:
        return (p.siid, p.piid) not in self.used_props and f"p:{p.siid}:{p.piid}" not in self.ov.exclude
    def ok_action(self, a: SpecAction) -> bool:
        return (a.siid, a.aiid) not in self.used_actions and f"a:{a.siid}:{a.aiid}" not in self.ov.exclude
    def ok_event(self, e: SpecEvent) -> bool:
        return f"e:{e.siid}:{e.eiid}" not in self.ov.exclude
    def svc_label(self, svc: SpecService) -> str:
        label = svc.description or svc.name
        if self._name_count.get(svc.name, 0) > 1:
            label = f"{label} {svc.siid}"
        return label
    def _prefixed_item_label(self, svc: SpecService, raw_label: str) -> str:
        """Build a clean display label without redundant camera service or CJK overlap prefixes."""
        label = (raw_label or "").strip()
        if self._is_skipped_service(svc) or len(self.spec.services) <= 1:
            return label
        if (
            svc.name in _CAMERA_COMPACT_SERVICES
            and self._name_count.get(svc.name, 0) <= 1
            and len(label) >= 2
            and label.lower() not in ("on", "status", "mode", "开关", "状态", "模式")
        ):
            return label
        slabel = self.svc_label(svc)
        if not slabel or slabel.lower() in label.lower():
            return label
        for k in range(min(len(slabel), len(label)), 1, -1):
            if slabel.endswith(label[:k]) and any("\u4e00" <= ch <= "\u9fff" for ch in label[:k]):
                return f"{slabel}{label[k:]}".strip()
        return f"{slabel} {label}".strip()
    def take(self, svc: SpecService, ent: EntityDesc, role: str, *names: str) -> SpecProperty | None:
        for n in names:
            p = svc.prop(n)
            if p and self.ok_prop(p):
                ent.props[role] = PropRef(p.siid, p.piid)
                self.used_props.add((p.siid, p.piid))
                return p
        return None
    def take_action(self, svc: SpecService, ent: EntityDesc, role: str, *names: str) -> SpecAction | None:
        for n in names:
            a = svc.action(n)
            if a and self.ok_action(a):
                ent.actions[role] = ActionRef(a.siid, a.aiid)
                self.used_actions.add((a.siid, a.aiid))
                return a
        return None
    def take_sibling(
        self, ent: EntityDesc, role: str, service_names: Iterable[str], *names: str
    ) -> SpecProperty | None:
        for sname in service_names:
            for svc in self.spec.services_named(sname):
                if not self.excluded_service(svc):
                    p = self.take(svc, ent, role, *names)
                    if p is not None:
                        return p
        return None
    def add(self, ent: EntityDesc) -> None:
        ent.name = self.ov.names.get(ent.key, ent.name)
        if ent.key in self.ov.disabled:
            ent.disabled = True
        if ent.key in self.ov.options:
            ent.options.update(self.ov.options[ent.key])
        if ent.primary:
            self._has_primary = True
        self.entities.append(ent)
    # -- primary

    def primary_platform(self, svc: SpecService) -> Platform | None:
        for k in (str(svc.siid), svc.name):
            if k in self.ov.service_platform:
                return self.ov.service_platform[k]
        return _PRIMARY_SERVICES.get(svc.name)
    def build_primary(self, svc: SpecService, platform: Platform) -> None:
        fn = _PRIMARY_BUILDERS.get(platform)
        if fn is None:
            return
        ent = EntityDesc(
            platform=platform,
            key=f"{platform.value}_{svc.siid}",
            name=self.svc_label(svc),
            siid=svc.siid,
            primary=True,
        )
        if not fn(self, svc, ent):
            # roll back claimed elements
            for r in ent.props.values():
                self.used_props.discard((r.siid, r.piid))
            for r in ent.actions.values():
                self.used_actions.discard((r.siid, r.aiid))
            return
        self.add(ent)
    def _p_switch(self, svc: SpecService, ent: EntityDesc) -> bool:
        p = self.take(svc, ent, "on", "on", "switch-status", "physical-controls-locked")
        if p is None or not (p.writable or p.readable or p.notifiable):
            return False
        if svc.name in ("physical-controls-locked", "indicator-light") or p.name == "physical-controls-locked":
            ent.options.setdefault("entity_category", "config")
        elif svc.name == "outlet" or (
            svc.name == "switch" and self.spec.urn.name in ("outlet", "plug", "power-strip")
        ):
            ent.device_class = "outlet"
            ent.options["device_class"] = "outlet"
        return True
    def _p_light(self, svc: SpecService, ent: EntityDesc) -> bool:
        on = self.take(svc, ent, "on", "on")
        if on is None or not (on.writable or on.readable or on.notifiable):
            return False
        if svc.name == "indicator-light" or self.spec.urn.name in (
            "occupancy-sensor", "motion-sensor", "presence-sensor", "sensor"
        ):
            ent.options.setdefault("entity_category", "config")
            ent.options.setdefault("settings_group", "device")
        b = self.take(svc, ent, "brightness", "brightness")
        if b and b.value_range:
            ent.options["brightness_range"] = (b.value_range.min, b.value_range.max)
        ct = self.take(svc, ent, "color_temp", "color-temperature")
        if ct and ct.value_range:
            ent.options["color_temp_kelvin"] = (ct.value_range.min, ct.value_range.max)
        if ct and ct.unit:
            ent.options["color_temp_unit"] = ct.unit
        if self.take(svc, ent, "color", "color"):
            ent.options["color_mode_rgb"] = True
        m_prop = svc.prop("mode")
        if m_prop and self.ok_prop(m_prop) and m_prop.value_list:
            self.take(svc, ent, "mode", "mode")
            ent.options["effects"] = [i.description for i in m_prop.value_list]
        self.take(svc, ent, "transition", "gradual-duration", "transition-time", "transition", "fade-time")
        return True
    def _p_climate(self, svc: SpecService, ent: EntityDesc) -> bool:
        self.take(svc, ent, "on", "on")
        mode = self.take(svc, ent, "mode", "mode")
        tt = self.take(svc, ent, "target_temperature", "target-temperature")
        if not (tt or ("on" in ent.props and mode)):
            return False
        if tt and tt.value_range:
            ent.options["temp_range"] = (tt.value_range.min, tt.value_range.max, tt.value_range.step)
            ent.unit = ha_unit(tt.unit) or "°C"
        if mode and mode.value_list:
            ent.options["hvac_modes"] = [i.description for i in mode.value_list]
        self.take(svc, ent, "current_temperature", "temperature", "indoor-temperature")
        if "current_temperature" not in ent.props:
            self.take_sibling(ent, "current_temperature", ("environment", "temperature-humidity-sensor"),
                              "temperature", "indoor-temperature")
        self.take_sibling(ent, "current_humidity", ("environment",), "relative-humidity")
        th = self.take(svc, ent, "target_humidity", "target-humidity")
        if th and th.value_range:
            ent.options["humidity_range"] = (th.value_range.min, th.value_range.max)
        pr = self.take(svc, ent, "preset", "preset", "heat-level")
        if pr and pr.value_list:
            ent.options["preset_modes"] = [i.description for i in pr.value_list]
        fl = self.take(svc, ent, "fan_level", "fan-level") or self.take_sibling(
            ent, "fan_level", ("fan-control",), "fan-level"
        )
        if fl and fl.value_list:
            ent.options["fan_modes"] = [i.description for i in fl.value_list]
        elif fl is not None:
            if fl.value_range and fl.writable:
                ent.options["fan_range"] = (fl.value_range.min, fl.value_range.max, fl.value_range.step)
                r = ent.props.get("fan_level")
                if r is not None:
                    self.used_props.discard((r.siid, r.piid))
            else:
                # Release listless/non-writable fan-level so it exposes a generic entity
                r = ent.props.pop("fan_level", None)
                if r is not None:
                    self.used_props.discard((r.siid, r.piid))
        if not self.take(svc, ent, "swing", "vertical-swing", "horizontal-swing"):
            self.take_sibling(ent, "swing", ("fan-control",), "vertical-swing", "horizontal-swing")
        if "swing" in ent.props:
            sw_r = ent.props["swing"]
            sw_p = self.spec.prop(sw_r.siid, sw_r.piid)
            if (sw_p is None or sw_p.name != "horizontal-swing") and not self.take(
                svc, ent, "swing_horizontal", "horizontal-swing"
            ):
                self.take_sibling(ent, "swing_horizontal", ("fan-control",), "horizontal-swing")
        return True
    def _p_fan(self, svc: SpecService, ent: EntityDesc) -> bool:
        if not self.take(svc, ent, "on", "on"):
            return False
        sp = self.take(svc, ent, "speed", "speed-level", "stepless-fan-level")
        fl = self.take(svc, ent, "fan_level", "fan-level")
        if fl and fl.value_list:
            if sp is not None:
                ent.options["preset_modes"] = [i.description for i in fl.value_list]
            else:
                ent.options["fan_levels"] = [(i.value, i.description) for i in fl.value_list]
        elif fl and fl.value_range and sp is None and fl.writable:
            ent.props["speed"] = ent.props.pop("fan_level")
            sp = fl
        if sp and sp.value_range:
            ent.options["speed_range"] = (sp.value_range.min, sp.value_range.max)
        m = self.take(svc, ent, "mode", "mode")
        if m and m.value_list:
            ent.options["modes"] = [i.description for i in m.value_list]
            if "preset_modes" not in ent.options:
                ent.options["preset_modes"] = [i.description for i in m.value_list]
        self.take(svc, ent, "swing", "horizontal-swing", "oscillating")
        for n in ("fan-direction", "direction"):
            dp = svc.prop(n)
            if dp and dp.writable and self.ok_prop(dp):
                ent.props["direction"] = PropRef(dp.siid, dp.piid)
                self.used_props.add((dp.siid, dp.piid))
                break
        return True
    def _p_cover(self, svc: SpecService, ent: EntityDesc) -> bool:
        motor = self.take(svc, ent, "motor", "motor-control")
        pos = self.take(svc, ent, "target_position", "target-position")
        cur = self.take(svc, ent, "position", "current-position")
        tilt_pos = self.take(
            svc, ent, "tilt_position", "current-tilt-position", "tilt-position", "tilt-angle", "angle"
        )
        tilt_target = self.take(
            svc, ent, "target_tilt_position", "target-tilt-position", "target-tilt-angle", "target-angle"
        )
        cmds: dict[str, Any] = {}
        if motor and motor.value_list:
            norm_items = [(item.value, item.description.strip().lower()) for item in motor.value_list]
            for val, d in norm_items:
                for role, words in _COVER_EXACT:
                    if d in words:
                        cmds.setdefault(role, val)
            if len(cmds) < 3:
                for val, d in norm_items:
                    if "jog" in d:
                        continue
                    if any(w in d for w in _COVER_OPEN_WORDS):
                        cmds.setdefault("open", val)
                    elif any(w in d for w in _COVER_CLOSE_WORDS):
                        cmds.setdefault("close", val)
                    elif any(w in d for w in _COVER_STOP_WORDS):
                        cmds.setdefault("stop", val)
            ent.options["motor_values"] = cmds
        if svc.name in ("airer", "clothes-dryer"):
            if "open" not in cmds:
                self.take_action(svc, ent, "open", "up", "open", "rise")
            if "close" not in cmds:
                self.take_action(svc, ent, "close", "down", "close", "lower")
            if "stop" not in cmds:
                self.take_action(svc, ent, "stop", "stop", "pause")
        if not (motor or pos or tilt_target or ent.actions):
            return False
        if svc.name == "motor-controller" and not cmds and not pos and not tilt_target:
            return False
        if pos and pos.value_range:
            ent.options["position_range"] = (pos.value_range.min, pos.value_range.max)
        elif cur and cur.value_range:
            ent.options["position_range"] = (cur.value_range.min, cur.value_range.max)
        if tilt_target and tilt_target.value_range:
            ent.options["tilt_range"] = (tilt_target.value_range.min, tilt_target.value_range.max)
        elif tilt_pos and tilt_pos.value_range:
            ent.options["tilt_range"] = (tilt_pos.value_range.min, tilt_pos.value_range.max)
        self.take(svc, ent, "status", "status")
        ent.device_class = {
            "curtain": "curtain",
            "window-opener": "window",
            "airer": "shade",
            "clothes-dryer": "shade",
        }.get(svc.name)
        return True
    def _p_humidifier(self, svc: SpecService, ent: EntityDesc) -> bool:
        if not self.take(svc, ent, "on", "on"):
            return False
        th = self.take(svc, ent, "target_humidity", "target-humidity")
        if th and th.value_range:
            ent.options["humidity_range"] = (th.value_range.min, th.value_range.max)
        m = self.take(svc, ent, "mode", "mode", "fan-level")
        if m and m.value_list:
            ent.options["modes"] = [i.description for i in m.value_list]
        self.take(svc, ent, "current_humidity", "relative-humidity")
        if "current_humidity" not in ent.props:
            self.take_sibling(ent, "current_humidity", ("environment",), "relative-humidity")
        ent.device_class = svc.name
        return True
    def _p_vacuum(self, svc: SpecService, ent: EntityDesc) -> bool:
        st = self.take(svc, ent, "status", "status")
        start = self.take_action(
            svc, ent, "start",
            "start-sweep", "start-clean", "start-sweep-mop", "start-only-sweep", "start-mop",
        )
        if not start and not (st and st.writable):
            return False
        self.take_action(svc, ent, "stop", "stop-sweeping", "stop-clean", "stop-sweep", "stop-working")
        self.take_action(svc, ent, "pause", "pause-sweeping", "pause", "pause-clean")
        self.take_action(svc, ent, "dock", "start-charge", "stop-and-gocharge")
        if "dock" not in ent.actions:
            for b in self.spec.services_named("battery"):
                self.take_action(b, ent, "dock", "start-charge")
        p_fan = self._peek_prop(svc, "fan-level")
        p_suc = self._peek_prop(svc, "suction-level")
        fan_order = (
            ("suction-level", "fan-level")
            if (
                p_fan is not None
                and p_suc is not None
                and len(p_fan.value_list or ()) <= 2
                and len(p_suc.value_list or ()) > len(p_fan.value_list or ())
            )
            else ("fan-level", "suction-level")
        )
        fl = self.take(svc, ent, "fan_level", *fan_order) or self.take_sibling(
            ent, "fan_level", ("sweep",), "suction-level", "suction-state", "fan-level"
        )
        if not fl:
            m_prop = svc.prop("mode")
            if m_prop and self.ok_prop(m_prop) and m_prop.writable and m_prop.value_list:
                descs = " ".join(i.description.lower() for i in m_prop.value_list)
                if any(k in descs for k in ("silent", "slient", "quiet", "basic", "strong", "turbo", "full speed", "gentle")):
                    fl = self.take(svc, ent, "fan_level", "mode")
        if fl and fl.value_list:
            ent.options["fan_speeds"] = [i.description for i in fl.value_list]
        self.take_action(svc, ent, "locate", "locate", "identify", "find-me", "find-device")
        if "locate" not in ent.actions:
            for s in self.spec.services_named("identify"):
                if not self.excluded_service(s) and self.take_action(s, ent, "locate", "identify", "locate", "find-me"):
                    break
        for b in self.spec.services_named("battery"):
            if not self.excluded_service(b):
                bp = self._peek_prop(b, "battery-level")
                if bp is not None:
                    ent.props["battery"] = PropRef(bp.siid, bp.piid)
                    break
        return True
    def _p_lock(self, svc: SpecService, ent: EntityDesc) -> bool:
        self.take(svc, ent, "state", "lock-state", "status")
        self.take(svc, ent, "locked", "locked", "lock")
        self.take_action(svc, ent, "lock", "lock")
        self.take_action(svc, ent, "unlock", "unlock", "open")
        return bool(ent.props or ent.actions)
    def _p_media_player(self, svc: SpecService, ent: EntityDesc) -> bool:
        self.take(svc, ent, "volume", "volume")
        self.take(svc, ent, "mute", "mute")
        self.take(svc, ent, "playing_state", "playing-state")
        for role, names in _MEDIA_ACTION_ROLES:
            self.take_action(svc, ent, role, *names)
        if not (ent.props or ent.actions):
            return False
        for sname in ("speaker", "play-control"):
            for s in self.spec.services_named(sname):
                if s.siid != svc.siid and not self.excluded_service(s):
                    self.take(s, ent, "volume", "volume")
                    self.take(s, ent, "mute", "mute")
                    self.take(s, ent, "playing_state", "playing-state")
                    for role in _MEDIA_FALLBACK_ROLES:
                        self.take_action(s, ent, role, role)
        return True
    def _ref_prop(self, svc: SpecService, ent: EntityDesc, role: str, *names: str) -> SpecProperty | None:
        p = self._peek_prop(svc, *names)
        if p is not None:
            ent.props[role] = PropRef(p.siid, p.piid)
        return p
    def _ref_action(self, svc: SpecService, ent: EntityDesc, role: str, *names: str) -> SpecAction | None:
        for n in names:
            a = svc.action(n)
            if a is not None and self.ok_action(a):
                ent.actions[role] = ActionRef(a.siid, a.aiid)
                return a
        return None
    def _p_kettle(self, svc: SpecService, ent: EntityDesc) -> bool:
        tt = self._peek_prop(svc, "target-temperature")
        if tt is None:
            return False
        if not any(
            self._peek_prop(svc, name) is not None
            for name in ("auto-keep-warm", "keep-warm-temperature", "heat-mode", "boil-mode")
        ):
            return False
        # Reference properties/actions without claiming them so generic sensors,
        # numbers, switches, selects, and buttons remain available.
        ent.props["target_temperature"] = PropRef(tt.siid, tt.piid)
        for role, names in (
            ("current_temperature", ("temperature", "water-temperature")),
            ("status", ("status",)),
            ("auto_keep_warm", ("auto-keep-warm",)),
            ("keep_warm_temperature", ("keep-warm-temperature",)),
            ("keep_warm_time", ("keep-warm-time",)),
            ("target_mode", ("target-mode",)),
            ("heat_mode", ("heat-mode",)),
            ("boil_mode", ("boil-mode",)),
            ("stop_work", ("stop-work",)),
        ):
            self._ref_prop(svc, ent, role, *names)
        self._ref_action(svc, ent, "stop_work", "stop-work")
        if tt.value_range:
            ent.options["temp_range"] = (tt.value_range.min, tt.value_range.max, tt.value_range.step)
        ent.unit = ha_unit(tt.unit) or "°C"
        ent.options["kettle"] = True
        return True
    def _p_water_heater(self, svc: SpecService, ent: EntityDesc) -> bool:
        if svc.name == "kettle":
            return self._p_kettle(svc, ent)
        self.take(svc, ent, "on", "on")
        tt = self.take(svc, ent, "target_temperature", "target-temperature")
        if not (tt or "on" in ent.props):
            return False
        if tt and tt.value_range:
            ent.options["temp_range"] = (tt.value_range.min, tt.value_range.max, tt.value_range.step)
        ent.unit = ha_unit(tt.unit if tt else None) or "°C"
        self.take(svc, ent, "current_temperature", "temperature", "water-temperature")
        m = self.take(svc, ent, "mode", "mode")
        if m and m.value_list:
            ent.options["modes"] = [i.description for i in m.value_list]
        return True
    def _p_alarm_control_panel(self, svc: SpecService, ent: EntityDesc) -> bool:
        m = self.take(svc, ent, "mode", "arming-mode", "mode")
        if m is None or not m.value_list:
            if m is not None:
                self.used_props.discard((m.siid, m.piid))
                ent.props.pop("mode", None)
            return False
        states: dict[Any, str] = {}
        for item in m.value_list:
            d = f"{item.description} {item.value}".lower()
            if "home" in d or "stay" in d:
                states[item.value] = "armed_home"
            elif "away" in d:
                states[item.value] = "armed_away"
            elif "sleep" in d or "night" in d:
                states[item.value] = "armed_night"
            elif "basic" in d or "disarm" in d or "off" in d:
                states[item.value] = "disarmed"
        if "disarmed" not in states.values():
            return False
        ent.options["arm_states"] = states
        return True
    def _p_siren(self, svc: SpecService, ent: EntityDesc) -> bool:
        on = self.take(svc, ent, "on", "on", "alarm", "siren-on")
        vol_p = self.take(svc, ent, "volume", "volume", "alarm-volume")
        tone_p = self.take(svc, ent, "tone", "tone", "ringtone", "alarm-ringtone", "sound")
        dur_p = self.take(svc, ent, "duration", "duration", "alarm-time", "alarm-duration")
        self.take_action(svc, ent, "turn_on", "start-alarm", "turn-on", "ring")
        self.take_action(svc, ent, "turn_off", "stop-alarm", "turn-off", "mute")
        if on is None and "turn_on" not in ent.actions:
            return False
        if tone_p and tone_p.value_list:
            ent.options["available_tones"] = [i.description for i in tone_p.value_list]
        if vol_p and vol_p.value_range:
            ent.options["volume_range"] = (vol_p.value_range.min, vol_p.value_range.max)
        if dur_p and dur_p.value_range:
            ent.options["duration_range"] = (dur_p.value_range.min, dur_p.value_range.max)
        return True
    def _p_valve(self, svc: SpecService, ent: EntityDesc) -> bool:
        on = self.take(svc, ent, "on", "on", "switch-status", "valve-switch")
        motor = self.take(svc, ent, "motor", "motor-control")
        pos = self.take(svc, ent, "target_position", "target-position", "target-valve-position")
        cur = self.take(svc, ent, "position", "current-position", "valve-position")
        self.take_action(svc, ent, "open", "open", "open-valve")
        self.take_action(svc, ent, "close", "close", "close-valve")
        self.take_action(svc, ent, "stop", "stop", "pause")
        if not (on or motor or pos or cur or ent.actions):
            return False
        if motor and motor.value_list:
            cmds: dict[str, Any] = {}
            for item in motor.value_list:
                d = item.description.strip().lower()
                if any(w in d for w in _COVER_OPEN_WORDS):
                    cmds.setdefault("open", item.value)
                elif any(w in d for w in _COVER_CLOSE_WORDS):
                    cmds.setdefault("close", item.value)
                elif any(w in d for w in _COVER_STOP_WORDS):
                    cmds.setdefault("stop", item.value)
            if cmds:
                ent.options["motor_values"] = cmds
        if pos and pos.value_range:
            ent.options["position_range"] = (pos.value_range.min, pos.value_range.max)
        if cur and cur.value_range:
            ent.options["current_position_range"] = (cur.value_range.min, cur.value_range.max)
            ent.options.setdefault("position_range", (cur.value_range.min, cur.value_range.max))
        ent.options["reports_position"] = bool(pos or cur)
        self.take(svc, ent, "status", "status")
        hint = f"{svc.name} {getattr(self.spec.urn, 'name', '')}".lower()
        ent.device_class = "gas" if "gas" in hint else "water"
        return True
    def _p_update(self, svc: SpecService, ent: EntityDesc) -> bool:
        cur_v = self.take(svc, ent, "installed_version", "firmware-version", "current-version", "version")
        lat_v = self.take(svc, ent, "latest_version", "latest-firmware-version", "target-version", "new-version")
        prog = self.take(svc, ent, "progress", "upgrade-progress", "ota-progress", "progress")
        st = self.take(svc, ent, "in_progress", "ota-status", "upgrade-state", "status")
        self.take(svc, ent, "release_summary", "release-notes", "changelog", "firmware-description")
        act = self.take_action(svc, ent, "install", "start-upgrade", "upgrade", "ota-upgrade", "install")
        if not (lat_v or prog or act or (cur_v and st)):
            return False
        ent.primary = False
        ent.options.setdefault("entity_category", "config")
        return True
