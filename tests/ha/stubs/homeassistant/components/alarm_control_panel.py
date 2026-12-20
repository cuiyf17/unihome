from __future__ import annotations

from homeassistant.components._base import Entity, IntFlag, StrEnum


class AlarmControlPanelState(StrEnum):
    DISARMED = "disarmed"
    ARMED_HOME = "armed_home"
    ARMED_AWAY = "armed_away"
    ARMED_NIGHT = "armed_night"
    TRIGGERED = "triggered"


class AlarmControlPanelEntityFeature(IntFlag):
    ARM_HOME = 1
    ARM_AWAY = 2
    ARM_NIGHT = 4
    TRIGGER = 8


class AlarmControlPanelEntity(Entity):
    _attr_alarm_state: AlarmControlPanelState | None = None
    _attr_code_arm_required: bool = True

    @property
    def alarm_state(self) -> AlarmControlPanelState | None:
        return self._attr_alarm_state

    @property
    def code_arm_required(self) -> bool:
        return self._attr_code_arm_required
