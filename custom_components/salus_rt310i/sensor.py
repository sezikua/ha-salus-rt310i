"""Sensors for the Salus RT310i thermostat."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import SIGNAL_STRENGTH_DECIBELS_MILLIWATT, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SalusConfigEntry
from .const import (
    ATTR_FROST_TEMP,
    ATTR_ROOM_TEMP,
    ATTR_RSSI,
    ATTR_SETPOINT,
    ROOM_TEMP_HIGH,
    ROOM_TEMP_LOW,
    ROOM_TEMP_SENSOR_ERROR,
)
from .coordinator import SalusState
from .entity import SalusEntity

PARALLEL_UPDATES = 0


def _temperature(name: str) -> Callable[[SalusState], float | None]:
    def read(state: SalusState) -> float | None:
        raw = state.number(name)
        if raw is None or raw in (ROOM_TEMP_SENSOR_ERROR, ROOM_TEMP_LOW, ROOM_TEMP_HIGH):
            return None
        return raw / 100

    return read


def _rssi(state: SalusState) -> int | None:
    try:
        return int(state.value(ATTR_RSSI).split()[0])
    except (IndexError, ValueError):
        return None


@dataclass(frozen=True, kw_only=True)
class SalusSensorDescription(SensorEntityDescription):
    value_fn: Callable[[SalusState], float | int | None]


SENSORS: tuple[SalusSensorDescription, ...] = (
    SalusSensorDescription(
        key="room_temperature",
        translation_key="room_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=_temperature(ATTR_ROOM_TEMP),
    ),
    SalusSensorDescription(
        key="target_temperature",
        translation_key="target_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=_temperature(ATTR_SETPOINT),
    ),
    SalusSensorDescription(
        key="frost_protection_temperature",
        translation_key="frost_protection_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_temperature(ATTR_FROST_TEMP),
    ),
    SalusSensorDescription(
        key="signal_strength",
        translation_key="signal_strength",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=_rssi,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SalusConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities(
        SalusSensor(coordinator, description)
        for coordinator in entry.runtime_data.coordinators
        for description in SENSORS
    )


class SalusSensor(SalusEntity, SensorEntity):
    entity_description: SalusSensorDescription

    def __init__(self, coordinator, description: SalusSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | int | None:
        return self.entity_description.value_fn(self.coordinator.data)
