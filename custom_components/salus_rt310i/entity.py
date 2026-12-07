"""Base entity for the Salus RT310i integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTR_DESCRIPTION, ATTR_MCU_VERSION, ATTR_RADIO_VERSION, DOMAIN, MANUFACTURER, MODEL
from .coordinator import SalusCoordinator


class SalusEntity(CoordinatorEntity[SalusCoordinator]):
    """An entity that belongs to one thermostat."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SalusCoordinator, key: str) -> None:
        super().__init__(coordinator)
        device = coordinator.device
        state = coordinator.data
        self._attr_unique_id = f"{device.device_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.device_id)},
            manufacturer=MANUFACTURER,
            model=MODEL,
            name=state.value(ATTR_DESCRIPTION) or f"Salus {device.serial}",
            serial_number=device.serial,
            sw_version=state.value(ATTR_MCU_VERSION) or None,
            hw_version=state.value(ATTR_RADIO_VERSION) or None,
        )

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.online
