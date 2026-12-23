# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'entities' == '__init__' else _il.import_module('.entities', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class __BuilderSplitMixin2:
    __slots__ = ()

    # -- generic

    def generic_prop(self, svc: SpecService, p: SpecProperty) -> None:
        forced = self.ov.prop_platform.get(f"{p.siid}:{p.piid}")
        platform = forced or self._generic_platform(p)
        if platform is None:
            return
        label = self._prefixed_item_label(svc, p.description or p.name)
        ent = EntityDesc(
            platform=platform,
            key=f"{platform.value}_{p.siid}_{p.piid}",
            name=label,
            siid=p.siid,
            props={"value": PropRef(p.siid, p.piid)},
            unit=ha_unit(p.unit),
        )
        p_norm = _norm_dash(p.name)
        default_cat = _default_entity_category(svc, p, p_norm=p_norm)
        if platform is Platform.SENSOR:
            if p.name in ("download-speed", "upload-speed") and not ent.unit:
                ent.unit = "B/s"
            elif p.name == "body-distance" and not ent.unit:
                ent.unit = "m"
            ent.device_class = sensor_class(p.name, ent.unit)
            if p.value_list:
                ent.device_class = "enum"
                ent.options["values"] = {i.value: i.description for i in p.value_list}
            elif p.is_numeric:
                if ent.unit is None and ent.device_class in _DEFAULT_CLASS_UNIT:
                    ent.unit = _DEFAULT_CLASS_UNIT[ent.device_class]
                if p.name in _TOTAL_INCREASING or ent.device_class in ("energy", "water", "gas"):
                    ent.options["state_class"] = "total_increasing"
                elif (
                    (
                        ent.device_class in _MEASUREMENT_DEVICE_CLASSES
                        and not (
                            default_cat == "diagnostic"
                            and ent.device_class not in ("voltage", "current", "battery", "temperature")
                        )
                        and not _INTERNAL_TEMP_RE.search(f"{p_norm} {p.description or ''}")
                    )
                    or p_norm in _MEASUREMENT_PROP_NAMES
                ):
                    ent.options["state_class"] = "measurement"
                step = p.value_range.step if p.value_range else None
                raw_step = p.name in _RAW_STEP_SENSORS and step is not None and step >= 1
                prec = None if raw_step else step_precision(step)
                if prec is not None:
                    ent.options["precision"] = prec
                if (
                    (p.name == "electric-power" or ent.device_class == "power")
                    and (p.unit or "").lower() in ("w", "watt", "")
                    and p.format != "float"
                    and p.transform is None
                    and "value_ratio" not in ent.options
                    and (
                        (
                            p.value_range is not None
                            and p.value_range.min >= 0
                            and p.value_range.max >= 100000
                            and (p.value_range.step is None or p.value_range.step >= 1)
                        )
                        or _has_centiwatt_desc(p.description)
                        or is_centiwatt_comment_prop(self.spec.urn.raw, p.siid, p.piid)
                    )
                ):
                    ent.options["value_ratio"] = 0.01
                    ent.options["precision"] = 2
        elif platform is Platform.BINARY_SENSOR:
            ent.device_class = _BINARY_CLASS.get(p.name)
        elif platform is Platform.TEXT:
            if p.value_range:
                ent.options["max_length"] = int(p.value_range.max)
        elif platform is Platform.TIME:
            ent.options["time_format"] = self._time_format(p) or ("minutes" if p.is_numeric else "hhmm")
        elif platform is Platform.SELECT:
            ent.options["values"] = {i.value: i.description for i in p.value_list}
        elif platform is Platform.NUMBER and p.value_range:
            r = p.value_range
            if (
                svc.name == "power-protect"
                and p.name == "power-value"
                and p.format != "float"
                and p.transform is None
                and r.min == 0
                and r.max == 163840000
                and (p.unit or "").lower() in ("", "none", "w", "watt")
            ):
                ent.unit = "W"
                ent.device_class = "power"
                ent.options.update(
                    min=r.min,
                    max=r.max,
                    step=65536,
                    value_ratio=1.0 / 65536.0,
                    precision=0,
                )
            else:
                ent.options.update(min=r.min, max=r.max, step=r.step or 1)
        if not self._has_primary and (
            (platform in (Platform.BINARY_SENSOR, Platform.SENSOR) and p_norm in _PRIMARY_SENSING_PROPS)
            or (
                platform is Platform.SWITCH
                and p_norm == "on"
                and default_cat is None
                and svc.name in _PRIMARY_ON_SERVICES
            )
        ):
            ent.primary = True
        if default_cat is not None:
            ent.options.setdefault("entity_category", default_cat)
        if self.hide_non_standard and not (is_standard(p.urn) and is_standard(svc.urn)):
            ent.disabled = True
        sg = classify_settings_group(
            svc.name,
            p.name,
            p.description or "",
            platform,
            writable=bool(p.writable),
            value_range=p.value_range,
            value_list=p.value_list,
            unit=ent.unit,
            disabled=bool(ent.disabled),
            entity_category=ent.options.get("entity_category"),
        )
        if sg is not None:
            ent.options.setdefault("settings_group", sg)
        self.used_props.add((p.siid, p.piid))
        self.add(ent)
    @staticmethod
    def _default_action_params(svc: SpecService, a: SpecAction) -> list[Any]:
        """Build default parameter values for auto-exposed actions that declare scalar inputs."""
        params: list[Any] = []
        for piid in a.in_:
            p = svc.properties.get(piid)
            if p is None:
                params.append(1)
            elif p.value_list:
                params.append(p.value_list[0].value)
            elif p.value_range:
                lo, hi = p.value_range.min, p.value_range.max
                val = 1 if lo <= 1 <= hi else lo
                params.append(round(val) if p.format in INT_FORMATS else val)
            elif p.is_bool:
                params.append(True)
            elif p.is_numeric:
                params.append(1)
            else:
                params.append("")
        return params
    def notify_inputs(self, svc: SpecService, a: SpecAction) -> list[int] | None:
        """piids of an action whose inputs are all strings (play-text, execute-text ...)."""
        out = []
        for piid in a.in_:
            p = svc.properties.get(piid)
            if p is None or p.format != "string" or p.value_list:
                return None
            out.append(piid)
        return out or None
    @staticmethod
    def _time_format(p: SpecProperty) -> str | None:
        """``hhmm`` for "HH:MM" strings, ``minutes`` for minute-of-day numbers."""
        if not p.name.endswith("-time") or p.value_list:
            return None
        p_norm = _norm_dash(p.name)
        if any(k in p_norm for k in _TIME_SKIP_TOKENS):
            return None
        if p.format == "string":
            return "hhmm"
        if p.is_numeric and p.unit == "minutes" and p.value_range and p.value_range.max < 1440:
            return "minutes"
        return None
    @classmethod
    def _generic_platform(cls, p: SpecProperty) -> Platform | None:
        if p.writable:
            if p.is_bool:
                return Platform.SWITCH
            if cls._time_format(p):
                return Platform.TIME
            if p.value_list:
                return Platform.SELECT
            if p.is_numeric and p.value_range:
                return Platform.NUMBER
            if p.format == "string":
                return Platform.TEXT
            if p.readable:
                return Platform.SENSOR
            return None  # write-only, no shape (e.g. action input)
        if p.readable or p.notifiable:
            if p.is_bool:
                return Platform.BINARY_SENSOR
            # Read-only uint8 occupancy/contact/submersion props with exactly 2 distinct labels
            # (e.g. linp.sensor_occupy.es2: 0=No One, 1..255=Has One) are binary sensors.
            if p.name in _BINARY_CLASS and p.value_list:
                labels = {item.description.strip().lower() for item in p.value_list if item.description}
                if len(labels) == 2:
                    return Platform.BINARY_SENSOR
            return Platform.SENSOR
        return None
    def tracker(self, svc: SpecService) -> None:
        """Build a device_tracker entity for any service exposing latitude and longitude."""
        lat, lon = svc.prop("latitude"), svc.prop("longitude")
        if lat is None or lon is None or not self.ok_prop(lat) or not self.ok_prop(lon):
            return
        ent = EntityDesc(platform=Platform.DEVICE_TRACKER, key=f"tracker_{svc.siid}",
                         name=self.svc_label(svc), siid=svc.siid)
        self.take(svc, ent, "latitude", "latitude")
        self.take(svc, ent, "longitude", "longitude")
        self.take(svc, ent, "accuracy", "location-accuracy", "accuracy", "radius")
        self.take(svc, ent, "address", "current-address", "address")
        self.add(ent)
    def _peek_prop(self, svc: SpecService, *names: str) -> SpecProperty | None:
        for n in names:
            p = svc.prop(n)
            if p is not None and self.ok_prop(p):
                return p
        return None
    def camera(self, svc: SpecService) -> None:
        """Build a non-exclusive camera entity for camera-control, video-doorbell, or p2p-stream services."""
        forced: Platform | None = None
        has_override = False
        for k in (str(svc.siid), svc.name):
            if k in self.ov.service_platform:
                forced = self.ov.service_platform[k]
                has_override = True
                break
        if has_override and forced is not Platform.CAMERA:
            return
        if not has_override:
            if svc.name == "p2p-stream":
                if self.spec.services_named("camera-control") or self.spec.services_named("video-doorbell"):
                    return
            elif svc.name not in ("camera-control", "video-doorbell"):
                return

        props: dict[str, PropRef] = {}
        for role, names in _CAMERA_ROLE_MAP:
            p = self._peek_prop(svc, *names)
            if p is not None:
                props[role] = PropRef(p.siid, p.piid)
        if "battery_level" not in props:
            for b in self.spec.services_named("battery"):
                if not self.excluded_service(b):
                    bp = self._peek_prop(b, "battery-level")
                    if bp is not None:
                        props["battery_level"] = PropRef(bp.siid, bp.piid)
                        break

        actions: dict[str, ActionRef] = {}
        for aname in ("snapshot", "start-p2p", "start-p2p-stream", "stop-stream"):
            act = svc.action(aname)
            if act is not None and self.ok_action(act):
                actions[aname.replace("-", "_")] = ActionRef(act.siid, act.aiid)
        if svc.name != "p2p-stream":
            for p2p_svc in self.spec.services_named("p2p-stream"):
                if self.excluded_service(p2p_svc):
                    continue
                for aname in ("start-p2p-stream", "stop-stream", "start-p2p"):
                    akey = aname.replace("-", "_")
                    if akey in actions:
                        continue
                    act = p2p_svc.action(aname)
                    if act is not None and self.ok_action(act):
                        actions[akey] = ActionRef(act.siid, act.aiid)

        has_camera_signal = (
            has_override
            or (svc.name in ("video-doorbell", "p2p-stream") and bool(props or actions))
            or any(r in props for r in _CAMERA_SIGNAL_ROLES)
            or bool(actions)
        )
        if not has_camera_signal:
            return

        self.add(
            EntityDesc(
                platform=Platform.CAMERA,
                key=f"camera_{svc.siid}",
                name=self.svc_label(svc),
                siid=svc.siid,
                props=props,
                actions=actions,
                primary=True,
            )
        )
    def build(self) -> list[EntityDesc]:
        is_router_dev = getattr(self.spec.urn, "name", "") == "router"
        services = [s for s in self.spec.services.values() if not self.excluded_service(s)]
        for svc in services:
            pf = self.primary_platform(svc)
            if pf is not None and pf is not Platform.CAMERA:
                self.build_primary(svc, pf)
        for svc in services:
            self.tracker(svc)
        for svc in services:
            self.camera(svc)
        # props only used as action input are not entities
        action_inputs = {
            (a.siid, piid)
            for s in services
            for a in s.actions.values()
            for piid in a.in_
        }
        dev_name = (self.spec.urn.name or "").lower()
        dev_is_feeder = "feeder" in dev_name or "pet" in dev_name
        for svc in services:
            if svc.name in _INTERNAL_CAMERA_SERVICES:
                continue
            if svc.name != "virtual-service":
                for p in svc.properties.values():
                    if not self.ok_prop(p):
                        continue
                    if (p.siid, p.piid) in action_inputs and not p.readable:
                        continue
                    if is_router_dev and p.name in ("connected-device-list", "connect-device-ids", "device-inactive-config"):
                        continue
                    self.generic_prop(svc, p)
            svc_low = svc.name.lower()
            is_feeder = dev_is_feeder or "feeder" in svc_low or "pet" in svc_low
            for a in svc.actions.values():
                if not self.ok_action(a):
                    continue
                name = self._prefixed_item_label(svc, a.description or a.name)
                hidden = self.hide_non_standard and not is_standard(a.urn)
                is_pet_feed = is_feeder and a.name in _PET_FEED_ACTIONS
                if a.in_:
                    inputs = self.notify_inputs(svc, a)
                    if inputs is not None:
                        self.used_actions.add((a.siid, a.aiid))
                        n_opts: dict[str, Any] = {"inputs": inputs}
                        n_sg = classify_settings_group(
                            svc.name, a.name, a.description or "", Platform.NOTIFY, disabled=hidden
                        )
                        if n_sg is not None:
                            n_opts["settings_group"] = n_sg
                        self.add(EntityDesc(
                            platform=Platform.NOTIFY,
                            key=f"notify_{a.siid}_{a.aiid}",
                            name=name,
                            siid=a.siid,
                            actions={"notify": ActionRef(a.siid, a.aiid)},
                            options=n_opts,
                            disabled=hidden,
                        ))
                        continue
                    if not is_pet_feed:
                        continue   # structured input: reachable through the call_action service
                self.used_actions.add((a.siid, a.aiid))
                opts = {"params": self._default_action_params(svc, a)} if (is_pet_feed and a.in_) else {}
                b_disabled = False if is_pet_feed else hidden
                a_desc = a.description or ""
                if _DEVICE_SETTING_BUTTON_RE.search(f"{svc.name} {a.name} {a_desc}"):
                    opts["entity_category"] = "config"
                    opts["settings_group"] = "device"
                else:
                    b_sg = classify_settings_group(
                        svc.name,
                        a.name,
                        a_desc,
                        Platform.BUTTON,
                        disabled=b_disabled,
                        entity_category=opts.get("entity_category"),
                        _check_button_re=("_" in svc.name or "_" in a.name),
                    )
                    if b_sg is not None:
                        opts["settings_group"] = b_sg
                self.add(EntityDesc(
                    platform=Platform.BUTTON,
                    key=f"button_{a.siid}_{a.aiid}",
                    name=name,
                    siid=a.siid,
                    actions={"press": ActionRef(a.siid, a.aiid)},
                    options=opts,
                    disabled=b_disabled,
                ))
            for e in svc.events.values():
                if not self.ok_event(e):
                    continue
                ev_opts: dict[str, Any] = {"event_type": e.name, "arguments": list(e.arguments)}
                if _norm_dash(e.name) in _DIAGNOSTIC_EVENTS:
                    ev_opts["entity_category"] = "diagnostic"
                self.add(EntityDesc(
                    platform=Platform.EVENT,
                    key=f"event_{e.siid}_{e.eiid}",
                    name=self._prefixed_item_label(svc, e.description or e.name),
                    siid=e.siid,
                    events={"event": EventRef(e.siid, e.eiid)},
                    options=ev_opts,
                    disabled=self.hide_non_standard and not is_standard(e.urn),
                ))
        return self.entities
