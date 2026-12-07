"""Binary sensors for the Salus RT310i thermostat."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SalusConfigEntry
from .const import ATTR_BATTERY, ATTR_FROST_ACTIVE, ATTR_HOLIDAY, ATTR_RELAY
from .coordinator import SalusState
from .entity import SalusEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class SalusBinarySensorDescription(BinarySensorEntityDescription):
    value_fn: Callable[[SalusState], bool | None]
    always_available: bool = False


def _battery_low(state: SalusState) -> bool | None:
    value = state.value(ATTR_BATTERY)
    return None if value == "" else value != "0"


BINARY_SENSORS: tuple[SalusBinarySensorDescription, ...] = (
    SalusBinarySensorDescription(
        key="relay",
        translation_key="relay",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda state: state.flag(ATTR_RELAY),
    ),
    SalusBinarySensorDescription(
        key="frost_protection",
        translation_key="frost_protection",
        value_fn=lambda state: state.value(ATTR_FROST_ACTIVE) not in ("", "0"),
    ),
    SalusBinarySensorDescription(
        key="holiday",
        translation_key="holiday",
        value_fn=lambda state: state.flag(ATTR_HOLIDAY),
    ),
    SalusBinarySensorDescription(
        key="battery",
        device_class=BinarySensorDeviceClass.BATTERY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_battery_low,
    ),
    SalusBinarySensorDescription(
        key="online",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda state: state.online,
        always_available=True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SalusConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities(
        SalusBinarySensor(coordinator, description)
        for coordinator in entry.runtime_data.coordinators
        for description in BINARY_SENSORS
    )


class SalusBinarySensor(SalusEntity, BinarySensorEntity):
    entity_description: SalusBinarySensorDescription

    def __init__(self, coordinator, description: SalusBinarySensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        if self.entity_description.always_available:
            return self.coordinator.last_update_success
        return super().available

    @property
    def is_on(self) -> bool | None:
        return self.entity_description.value_fn(self.coordinator.data)
