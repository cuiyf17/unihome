from __future__ import annotations


from collections.abc import Iterable

from homeassistant.components._base import Entity, IntFlag, StrEnum
from homeassistant.exceptions import HomeAssistantError

ATTR_BRIGHTNESS = "brightness"
ATTR_COLOR_TEMP_KELVIN = "color_temp_kelvin"
ATTR_RGB_COLOR = "rgb_color"
ATTR_EFFECT = "effect"
ATTR_TRANSITION = "transition"


class ColorMode(StrEnum):
    UNKNOWN = "unknown"
    ONOFF = "onoff"
    BRIGHTNESS = "brightness"
    COLOR_TEMP = "color_temp"
    RGB = "rgb"
    WHITE = "white"


def filter_supported_color_modes(color_modes: Iterable[ColorMode]) -> set[ColorMode]:
    modes = set(color_modes)
    if not modes or ColorMode.UNKNOWN in modes:
        raise HomeAssistantError
    if ColorMode.ONOFF in modes and len(modes) > 1:
        modes.remove(ColorMode.ONOFF)
    if ColorMode.BRIGHTNESS in modes and len(modes) > 1:
        modes.remove(ColorMode.BRIGHTNESS)
    return modes


class LightEntityFeature(IntFlag):
    EFFECT = 4
    FLASH = 8
    TRANSITION = 32


class LightEntity(Entity):
    _attr_is_on: bool | None = None
    _attr_brightness: int | None = None
    _attr_color_mode: ColorMode | str | None = None
    _attr_supported_color_modes: set[ColorMode | str] | None = None
    _attr_min_color_temp_kelvin: int = 2000
    _attr_max_color_temp_kelvin: int = 6535
    _attr_color_temp_kelvin: int | None = None
    _attr_rgb_color: tuple[int, int, int] | None = None
    _attr_rgbw_color: tuple[int, int, int, int] | None = None
    _attr_rgbww_color: tuple[int, int, int, int, int] | None = None
    _attr_hs_color: tuple[float, float] | None = None
    _attr_xy_color: tuple[float, float] | None = None
    _attr_effect_list: list[str] | None = None
    _attr_effect: str | None = None

    @property
    def is_on(self) -> bool | None:
        return self._attr_is_on

    @property
    def brightness(self) -> int | None:
        return self._attr_brightness

    @property
    def color_mode(self) -> ColorMode | str | None:
        return self._attr_color_mode

    @property
    def supported_color_modes(self) -> set[ColorMode | str] | None:
        return self._attr_supported_color_modes

    @property
    def min_color_temp_kelvin(self) -> int:
        return self._attr_min_color_temp_kelvin

    @property
    def max_color_temp_kelvin(self) -> int:
        return self._attr_max_color_temp_kelvin

    @property
    def color_temp_kelvin(self) -> int | None:
        return self._attr_color_temp_kelvin

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        return self._attr_rgb_color

    @property
    def rgbw_color(self) -> tuple[int, int, int, int] | None:
        return self._attr_rgbw_color

    @property
    def rgbww_color(self) -> tuple[int, int, int, int, int] | None:
        return self._attr_rgbww_color

    @property
    def hs_color(self) -> tuple[float, float] | None:
        return self._attr_hs_color

    @property
    def xy_color(self) -> tuple[float, float] | None:
        return self._attr_xy_color

    @property
    def effect_list(self) -> list[str] | None:
        return self._attr_effect_list

    @property
    def effect(self) -> str | None:
        return self._attr_effect
