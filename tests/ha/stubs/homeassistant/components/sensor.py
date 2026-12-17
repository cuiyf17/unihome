"""Stub for homeassistant.components.sensor matching HA 2026.12 validation."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, UTC
from decimal import Decimal, InvalidOperation as DecimalInvalidOperation
from math import isfinite
from typing import Any, final

from homeassistant.components._base import Entity, StrEnum
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity


class SensorDeviceClass(StrEnum):
    DATE = "date"
    ENUM = "enum"
    TIMESTAMP = "timestamp"
    UPTIME = "uptime"
    ABSOLUTE_HUMIDITY = "absolute_humidity"
    APPARENT_POWER = "apparent_power"
    AQI = "aqi"
    AREA = "area"
    ATMOSPHERIC_PRESSURE = "atmospheric_pressure"
    BATTERY = "battery"
    BLOOD_GLUCOSE_CONCENTRATION = "blood_glucose_concentration"
    CO = "carbon_monoxide"
    CO2 = "carbon_dioxide"
    CONDUCTIVITY = "conductivity"
    CURRENT = "current"
    DATA_RATE = "data_rate"
    DATA_SIZE = "data_size"
    DISTANCE = "distance"
    DURATION = "duration"
    ENERGY = "energy"
    ENERGY_DISTANCE = "energy_distance"
    ENERGY_STORAGE = "energy_storage"
    FREQUENCY = "frequency"
    GAS = "gas"
    HUMIDITY = "humidity"
    ILLUMINANCE = "illuminance"
    IRRADIANCE = "irradiance"
    MOISTURE = "moisture"
    MONETARY = "monetary"
    NITROGEN_DIOXIDE = "nitrogen_dioxide"
    NITROGEN_MONOXIDE = "nitrogen_monoxide"
    NITROUS_OXIDE = "nitrous_oxide"
    OZONE = "ozone"
    PH = "ph"
    PM1 = "pm1"
    PM10 = "pm10"
    PM25 = "pm25"
    PM4 = "pm4"
    POWER_FACTOR = "power_factor"
    POWER = "power"
    PRECIPITATION = "precipitation"
    PRECIPITATION_INTENSITY = "precipitation_intensity"
    PRESSURE = "pressure"
    RADON = "radon"
    REACTIVE_ENERGY = "reactive_energy"
    REACTIVE_POWER = "reactive_power"
    SIGNAL_STRENGTH = "signal_strength"
    SOUND_PRESSURE = "sound_pressure"
    SPEED = "speed"
    SULPHUR_DIOXIDE = "sulphur_dioxide"
    TEMPERATURE = "temperature"
    TEMPERATURE_DELTA = "temperature_delta"
    VOLATILE_ORGANIC_COMPOUNDS = "volatile_organic_compounds"
    VOLATILE_ORGANIC_COMPOUNDS_PARTS = "volatile_organic_compounds_parts"
    VOLTAGE = "voltage"
    VOLUME = "volume"
    VOLUME_STORAGE = "volume_storage"
    VOLUME_FLOW_RATE = "volume_flow_rate"
    WATER = "water"
    WEIGHT = "weight"
    WIND_DIRECTION = "wind_direction"
    WIND_SPEED = "wind_speed"


class SensorStateClass(StrEnum):
    MEASUREMENT = "measurement"
    MEASUREMENT_ANGLE = "measurement_angle"
    TOTAL = "total"
    TOTAL_INCREASING = "total_increasing"


NON_NUMERIC_DEVICE_CLASSES = {
    SensorDeviceClass.DATE,
    SensorDeviceClass.ENUM,
    SensorDeviceClass.TIMESTAMP,
    SensorDeviceClass.UPTIME,
}


@dataclass(frozen=True)
class SensorEntityDescription(EntityDescription):
    """Describe a Sensor entity matching HA 2026.12."""

    device_class: SensorDeviceClass | str | None = None
    last_reset: datetime | None = None
    native_unit_of_measurement: str | None = None
    options: list[str] | None = None
    state_class: SensorStateClass | str | None = None
    suggested_display_precision: int | None = None
    suggested_unit_of_measurement: str | None = None
    unit_of_measurement: None = None


def _try_parse_enum(enum_cls: type[StrEnum], val: Any) -> Any:
    if val is None or isinstance(val, enum_cls):
        return val
    try:
        return enum_cls(val)
    except ValueError:
        return None


def _numeric_state_expected(
    device_class: SensorDeviceClass | None,
    state_class: SensorStateClass | None,
    native_unit_of_measurement: str | None,
    suggested_display_precision: int | None,
) -> bool:
    if device_class in NON_NUMERIC_DEVICE_CLASSES:
        return False
    if (
        state_class is not None
        or native_unit_of_measurement is not None
        or suggested_display_precision is not None
    ):
        return True
    return device_class is not None


class SensorEntity(Entity):
    """Stub SensorEntity enforcing HA 2026.12 .state type validation."""

    @property
    def native_value(self) -> Any:
        return getattr(self, "_attr_native_value", None)

    @property
    def native_unit_of_measurement(self) -> str | None:
        if hasattr(self, "_attr_native_unit_of_measurement"):
            return self._attr_native_unit_of_measurement
        desc = getattr(self, "entity_description", None)
        if desc is not None and hasattr(desc, "native_unit_of_measurement"):
            return desc.native_unit_of_measurement
        return None

    @property
    def unit_of_measurement(self) -> str | None:
        return self.native_unit_of_measurement

    @property
    def state_class(self) -> SensorStateClass | str | None:
        if hasattr(self, "_attr_state_class"):
            return self._attr_state_class
        desc = getattr(self, "entity_description", None)
        if desc is not None and hasattr(desc, "state_class"):
            return desc.state_class
        return None

    @property
    def options(self) -> list[str] | None:
        if hasattr(self, "_attr_options"):
            return self._attr_options
        desc = getattr(self, "entity_description", None)
        if desc is not None and hasattr(desc, "options"):
            return desc.options
        return None

    @property
    def suggested_display_precision(self) -> int | None:
        if hasattr(self, "_attr_suggested_display_precision"):
            return self._attr_suggested_display_precision
        desc = getattr(self, "entity_description", None)
        if desc is not None and hasattr(desc, "suggested_display_precision"):
            return desc.suggested_display_precision
        return None

    @property
    def suggested_unit_of_measurement(self) -> str | None:
        if hasattr(self, "_attr_suggested_unit_of_measurement"):
            return self._attr_suggested_unit_of_measurement
        desc = getattr(self, "entity_description", None)
        if desc is not None and hasattr(desc, "suggested_unit_of_measurement"):
            return desc.suggested_unit_of_measurement
        return None

    @property
    def last_reset(self) -> datetime | None:
        if hasattr(self, "_attr_last_reset"):
            return self._attr_last_reset
        desc = getattr(self, "entity_description", None)
        if desc is not None and hasattr(desc, "last_reset"):
            return desc.last_reset
        return None

    @final
    @property
    def state(self) -> Any:
        native_unit = self.native_unit_of_measurement
        unit = self.unit_of_measurement
        value = self.native_value
        device_class = _try_parse_enum(SensorDeviceClass, self.device_class)
        state_class = self.state_class

        if device_class in NON_NUMERIC_DEVICE_CLASSES and unit:
            raise ValueError(
                f"Sensor {self.entity_id} has a unit of measurement and thus "
                "indicating it has a numeric value; however, it has the "
                f"non-numeric device class: {device_class}"
            )

        if value is None:
            return None

        if device_class in (SensorDeviceClass.TIMESTAMP, SensorDeviceClass.UPTIME):
            try:
                if getattr(value, "tzinfo", None) is None:
                    raise ValueError(
                        f"Invalid datetime: {self.entity_id} provides state '{value}', "
                        "which is missing timezone information"
                    )
                if value.tzinfo != UTC:
                    value = value.astimezone(UTC)
                return value.isoformat(timespec="seconds")
            except (AttributeError, OverflowError, TypeError) as err:
                raise ValueError(
                    f"Invalid datetime: {self.entity_id} has {device_class.value} "
                    f"device class but provides state {value}:{type(value)} resulting in '{err}'"
                ) from err

        if device_class is SensorDeviceClass.DATE:
            try:
                if isinstance(value, datetime):
                    return value.date().isoformat()
                return value.isoformat()
            except (AttributeError, TypeError) as err:
                raise ValueError(
                    f"Invalid date: {self.entity_id} has date device class "
                    f"but provides state {value}:{type(value)} resulting in '{err}'"
                ) from err

        if (options := self.options) is not None or device_class is SensorDeviceClass.ENUM:
            if device_class is not SensorDeviceClass.ENUM:
                raise ValueError(f"Sensor {self.entity_id} is providing enum options without enum device class")
            if options and value not in options:
                raise ValueError(
                    f"Sensor {self.entity_id} provides state value '{value}', "
                    "which is not in the list of options provided"
                )
            return value

        suggested_precision = self.suggested_display_precision
        if not _numeric_state_expected(device_class, state_class, native_unit, suggested_precision):
            return value

        if not isinstance(value, (int, float, Decimal)) or isinstance(value, bool):
            try:
                if isinstance(value, str) and "." not in value and "e" not in value:
                    try:
                        numerical_value: int | float | Decimal = int(value)
                    except ValueError:
                        numerical_value = float(value)
                else:
                    numerical_value = float(value)
            except (TypeError, ValueError) as err:
                raise ValueError(
                    f"Sensor {self.entity_id} has numeric device/state class or unit, "
                    f"but non-numeric value: '{value}' ({type(value)})"
                ) from err
        else:
            numerical_value = value

        if not isfinite(numerical_value):
            raise ValueError(
                f"Sensor {self.entity_id} has non-finite numeric value: '{numerical_value}'"
            )

        return value


@dataclass
class SensorExtraStoredData(ExtraStoredData):
    """Object to hold extra stored sensor data."""

    native_value: Any
    native_unit_of_measurement: str | None

    def as_dict(self) -> dict[str, Any]:
        native_value: Any = self.native_value
        if isinstance(native_value, (date, datetime)):
            native_value = {
                "__type": str(type(native_value)),
                "isoformat": native_value.isoformat(),
            }
        elif isinstance(native_value, Decimal):
            native_value = {
                "__type": str(type(native_value)),
                "decimal_str": str(native_value),
            }
        return {
            "native_value": native_value,
            "native_unit_of_measurement": self.native_unit_of_measurement,
        }

    @classmethod
    def from_dict(cls, restored: dict[str, Any]) -> SensorExtraStoredData | None:
        try:
            native_value = restored["native_value"]
            native_unit_of_measurement = restored["native_unit_of_measurement"]
        except KeyError:
            return None
        if isinstance(native_value, dict) and "__type" in native_value:
            type_ = native_value["__type"]
            try:
                if type_ == "<class 'datetime.datetime'>":
                    native_value = datetime.fromisoformat(native_value["isoformat"])
                elif type_ == "<class 'datetime.date'>":
                    native_value = date.fromisoformat(native_value["isoformat"])
                elif type_ == "<class 'decimal.Decimal'>":
                    native_value = Decimal(native_value["decimal_str"])
            except (KeyError, ValueError, DecimalInvalidOperation):
                return None
        return cls(native_value, native_unit_of_measurement)


class RestoreSensor(SensorEntity, RestoreEntity):
    """Mixin class for restoring previous sensor state."""

    @property
    def extra_restore_state_data(self) -> SensorExtraStoredData:
        return SensorExtraStoredData(self.native_value, self.native_unit_of_measurement)

    async def async_get_last_sensor_data(self) -> SensorExtraStoredData | None:
        restored = await self.async_get_last_extra_data()
        if restored is None:
            return None
        if isinstance(restored, SensorExtraStoredData):
            return restored
        return SensorExtraStoredData.from_dict(restored.as_dict())
