"""Stub for homeassistant.components.sensor.const matching HA 2026.12."""
from __future__ import annotations

from homeassistant.components._base import StrEnum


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

DEVICE_CLASS_UNITS: dict[SensorDeviceClass, set[str | None]] = {
    SensorDeviceClass.ABSOLUTE_HUMIDITY: {"g/m³", "mg/m³"},
    SensorDeviceClass.APPARENT_POWER: {"VA", "kVA", "mVA"},
    SensorDeviceClass.AQI: {None},
    SensorDeviceClass.AREA: {"ac", "cm²", "ft²", "ha", "in²", "km²", "mi²", "mm²", "m²", "yd²"},
    SensorDeviceClass.ATMOSPHERIC_PRESSURE: {"Pa", "atm", "bar", "cbar", "hPa", "inHg", "inH₂O", "kPa", "mPa", "mbar", "mmHg", "psi"},
    SensorDeviceClass.BATTERY: {"%"},
    SensorDeviceClass.BLOOD_GLUCOSE_CONCENTRATION: {"mg/dL", "mmol/L"},
    SensorDeviceClass.CO: {"mg/m³", "ppb", "ppm", "μg/m³"},
    SensorDeviceClass.CO2: {"ppm"},
    SensorDeviceClass.CONDUCTIVITY: {"S/cm", "mS/cm", "μS/cm"},
    SensorDeviceClass.CURRENT: {"A", "mA", "μA"},
    SensorDeviceClass.DATA_RATE: {"B/s", "GB/s", "Gbit/s", "GiB/s", "KiB/s", "MB/s", "Mbit/s", "MiB/s", "bit/s", "kB/s", "kbit/s"},
    SensorDeviceClass.DATA_SIZE: {"B", "EB", "EiB", "GB", "Gbit", "GiB", "KiB", "MB", "Mbit", "MiB", "PB", "PiB", "TB", "TiB", "YB", "YiB", "ZB", "ZiB", "bit", "kB", "kbit"},
    SensorDeviceClass.DISTANCE: {"cm", "ft", "in", "km", "m", "mi", "mm", "nmi", "yd"},
    SensorDeviceClass.DURATION: {"d", "h", "min", "ms", "s", "μs"},
    SensorDeviceClass.ENERGY: {"GJ", "GWh", "Gcal", "J", "MJ", "MWh", "Mcal", "TWh", "Wh", "cal", "kJ", "kWh", "kcal", "mWh", "thm"},
    SensorDeviceClass.ENERGY_DISTANCE: {"Wh/km", "kWh/100km", "km/kWh", "mi/kWh"},
    SensorDeviceClass.ENERGY_STORAGE: {"GJ", "GWh", "Gcal", "J", "MJ", "MWh", "Mcal", "TWh", "Wh", "cal", "kJ", "kWh", "kcal", "mWh", "thm"},
    SensorDeviceClass.FREQUENCY: {"GHz", "Hz", "MHz", "kHz", "mHz"},
    SensorDeviceClass.GAS: {"CCF", "L", "MCF", "ft³", "m³"},
    SensorDeviceClass.HUMIDITY: {"%"},
    SensorDeviceClass.ILLUMINANCE: {"lx"},
    SensorDeviceClass.IRRADIANCE: {"BTU/(h⋅ft²)", "W/m²"},
    SensorDeviceClass.MOISTURE: {"%"},
    SensorDeviceClass.NITROGEN_DIOXIDE: {"ppb", "ppm", "μg/m³"},
    SensorDeviceClass.NITROGEN_MONOXIDE: {"ppb", "μg/m³"},
    SensorDeviceClass.NITROUS_OXIDE: {"μg/m³"},
    SensorDeviceClass.OZONE: {"ppb", "ppm", "μg/m³"},
    SensorDeviceClass.PH: {None},
    SensorDeviceClass.PM1: {"μg/m³"},
    SensorDeviceClass.PM10: {"μg/m³"},
    SensorDeviceClass.PM25: {"μg/m³"},
    SensorDeviceClass.PM4: {"μg/m³"},
    SensorDeviceClass.POWER_FACTOR: {"%", None},
    SensorDeviceClass.POWER: {"GW", "MW", "TW", "W", "kW", "mW"},
    SensorDeviceClass.PRECIPITATION: {"cm", "in", "mm"},
    SensorDeviceClass.PRECIPITATION_INTENSITY: {"in/d", "in/h", "mm/d", "mm/h"},
    SensorDeviceClass.PRESSURE: {"Pa", "atm", "bar", "cbar", "hPa", "inHg", "inH₂O", "kPa", "mPa", "mbar", "mmHg", "psi"},
    SensorDeviceClass.RADON: {"Bq/m³", "pCi/L"},
    SensorDeviceClass.REACTIVE_ENERGY: {"kvarh", "varh"},
    SensorDeviceClass.REACTIVE_POWER: {"kvar", "mvar", "var"},
    SensorDeviceClass.SIGNAL_STRENGTH: {"dB", "dBm"},
    SensorDeviceClass.SOUND_PRESSURE: {"dB", "dBA"},
    SensorDeviceClass.SPEED: {"Beaufort", "ft/s", "in/d", "in/h", "in/s", "km/h", "kn", "m/min", "m/s", "mm/d", "mm/h", "mm/s", "mph"},
    SensorDeviceClass.SULPHUR_DIOXIDE: {"ppb", "μg/m³"},
    SensorDeviceClass.TEMPERATURE: {"K", "°C", "°F"},
    SensorDeviceClass.TEMPERATURE_DELTA: {"K", "°C", "°F"},
    SensorDeviceClass.VOLATILE_ORGANIC_COMPOUNDS: {"mg/m³", "μg/m³"},
    SensorDeviceClass.VOLATILE_ORGANIC_COMPOUNDS_PARTS: {"ppb", "ppm"},
    SensorDeviceClass.VOLTAGE: {"MV", "V", "kV", "mV", "μV"},
    SensorDeviceClass.VOLUME: {"CCF", "L", "MCF", "fl. oz.", "ft³", "gal", "mL", "m³"},
    SensorDeviceClass.VOLUME_FLOW_RATE: {"L/h", "L/min", "L/s", "ft³/min", "gal/d", "gal/h", "gal/min", "mL/s", "m³/h", "m³/min", "m³/s"},
    SensorDeviceClass.VOLUME_STORAGE: {"CCF", "L", "MCF", "fl. oz.", "ft³", "gal", "mL", "m³"},
    SensorDeviceClass.WATER: {"CCF", "L", "MCF", "ft³", "gal", "m³"},
    SensorDeviceClass.WEIGHT: {"g", "kg", "lb", "mg", "oz", "st", "μg"},
    SensorDeviceClass.WIND_DIRECTION: {"°"},
    SensorDeviceClass.WIND_SPEED: {"Beaufort", "ft/s", "in/s", "km/h", "kn", "m/min", "m/s", "mm/s", "mph"},
}
