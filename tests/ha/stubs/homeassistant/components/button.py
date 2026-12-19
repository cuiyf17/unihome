from homeassistant.components._base import StrEnum
from homeassistant.helpers.entity import Entity


class ButtonDeviceClass(StrEnum):
    IDENTIFY = "identify"
    RESTART = "restart"
    UPDATE = "update"


class ButtonEntity(Entity):
    pass
