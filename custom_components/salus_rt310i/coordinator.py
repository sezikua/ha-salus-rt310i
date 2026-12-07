"""Polling coordinator for one Salus RT310i thermostat."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
import logging
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import Attribute, Device, SalusApi, SalusAuthError, SalusError
from .const import (
    ATTR_HOLIDAY,
    ATTR_MANUAL,
    ATTR_OFF,
    ATTR_REFRESH,
    ATTR_ROOM_TEMP,
    ATTR_TEMP_HOLD,
    ATTR_DST_DISABLED,
    ATTR_TIMEZONE,
    CONF_AUTO_RESUME,
    CONFIRM_POLL_INTERVAL,
    CONFIRM_TIMEOUT,
    DEFAULT_AUTO_RESUME,
    DOMAIN,
    SCHEDULE_ATTRS,
)
from .schedule import Period, decode_day, thermostat_now

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class SalusState:
    """Snapshot of the device shadow."""

    attributes: dict[str, Attribute] = field(default_factory=dict)
    online: bool = False

    def value(self, name: str) -> str:
        attr = self.attributes.get(name)
        return attr.value if attr else ""

    def flag(self, name: str) -> bool:
        return self.value(name) == "1"

    def number(self, name: str) -> int | None:
        try:
            return int(self.value(name))
        except ValueError:
            return None

    @property
    def week(self) -> list[list[Period]]:
        return [decode_day(self.value(name)) for name in SCHEDULE_ATTRS]

    @property
    def thermostat_time(self) -> datetime:
        return thermostat_now(self.value(ATTR_TIMEZONE), self.value(ATTR_DST_DISABLED))

    @property
    def override_active(self) -> bool:
        return (
            self.flag(ATTR_TEMP_HOLD)
            and not self.flag(ATTR_OFF)
            and not self.flag(ATTR_MANUAL)
            and not self.flag(ATTR_HOLIDAY)
        )


class SalusCoordinator(DataUpdateCoordinator[SalusState]):
    """Reads the device shadow and serialises writes to it."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api: SalusApi,
        device: Device,
        write_lock: asyncio.Lock,
        scan_interval: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {device.serial}",
            update_interval=timedelta(seconds=scan_interval),
        )
        self.api = api
        self.device = device
        self._write_lock = write_lock
        self._confirm_task: asyncio.Task | None = None
        self._last_override_check: datetime | None = None

    async def _async_update_data(self) -> SalusState:
        try:
            attributes, online = await self.api.get_attributes(self.device)
        except SalusAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except SalusError as err:
            raise UpdateFailed(str(err)) from err
        state = SalusState(attributes, online)
        self._check_override_expiry(state)
        return state

    def _check_override_expiry(self, state: SalusState) -> None:
        """Return to the schedule when a new period starts, like the official app.

        A temperature change in schedule mode sets A88=1 ("temp hold"). The app
        writes A88=0 when the next schedule period begins; without this the
        override would last until the user cancels it.
        """
        now = state.thermostat_time
        previous, self._last_override_check = self._last_override_check, now
        if not state.override_active or previous is None:
            return
        if not self.config_entry.options.get(CONF_AUTO_RESUME, DEFAULT_AUTO_RESUME):
            return
        if now - previous > timedelta(hours=1):
            return
        week = state.week
        day = previous.date()
        while day <= now.date():
            for period in week[day.weekday()]:
                start = datetime.combine(day, period.start)
                if previous < start <= now:
                    _LOGGER.debug("Schedule period %s started, ending temporary override", start)
                    self.config_entry.async_create_background_task(
                        self.hass, self.async_write({ATTR_TEMP_HOLD: 0}), f"{DOMAIN}_resume_schedule"
                    )
                    return
            day += timedelta(days=1)

    async def async_write(self, *steps: dict[str, str | int]) -> None:
        """Write attribute groups one request at a time, then confirm with the thermostat."""
        async with self._write_lock:
            for values in steps:
                try:
                    await self.api.set_attributes(self.device, values)
                except SalusAuthError as err:
                    self.config_entry.async_start_reauth(self.hass)
                    raise HomeAssistantError(f"Salus login failed: {err}") from err
                except SalusError as err:
                    raise HomeAssistantError(f"Could not update the thermostat: {err}") from err
                self._apply_locally(values)
        if self._confirm_task is None or self._confirm_task.done():
            self._confirm_task = self.config_entry.async_create_background_task(
                self.hass, self._async_confirm(), f"{DOMAIN}_confirm_{self.device.device_id}"
            )

    def _apply_locally(self, values: dict[str, str | int]) -> None:
        if self.data is None:
            return
        now_ms = int(time.time() * 1000)
        attributes = dict(self.data.attributes)
        for name, value in values.items():
            attributes[name] = Attribute(str(value), now_ms)
        self.async_set_updated_data(replace(self.data, attributes=attributes))

    async def _async_confirm(self) -> None:
        """Ask the thermostat for a fresh report so the new state is the real one.

        Writing F=1 switches the thermostat into fast-refresh mode. A room
        temperature report newer than the F write proves the device has synced.
        """
        try:
            async with self._write_lock:
                await self.api.set_attributes(self.device, {ATTR_REFRESH: 1})
            attributes, _ = await self.api.get_attributes(self.device)
            marker = attributes.get(ATTR_REFRESH, Attribute("", 0)).updated
            deadline = time.monotonic() + CONFIRM_TIMEOUT
            while time.monotonic() < deadline:
                await asyncio.sleep(CONFIRM_POLL_INTERVAL)
                attributes, _ = await self.api.get_attributes(self.device)
                if attributes.get(ATTR_ROOM_TEMP, Attribute("", 0)).updated > marker:
                    break
            else:
                _LOGGER.debug("Thermostat %s did not report within %ss", self.device.serial, CONFIRM_TIMEOUT)
            async with self._write_lock:
                await self.api.set_attributes(self.device, {ATTR_REFRESH: 0})
        except SalusError as err:
            _LOGGER.debug("Refresh after write failed: %s", err)
        await self.async_request_refresh()
