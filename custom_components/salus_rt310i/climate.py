"""Climate entity for the Salus RT310i thermostat."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import voluptuous as vol

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SalusConfigEntry
from .const import (
    ATTR_FROST_TEMP,
    ATTR_HOLIDAY,
    ATTR_HOLIDAY_END,
    ATTR_HOLIDAY_START,
    ATTR_MANUAL,
    ATTR_MANUAL_SETPOINT,
    ATTR_OFF,
    ATTR_RELAY,
    ATTR_ROOM_TEMP,
    ATTR_SCHEDULE_TYPE,
    ATTR_SETPOINT,
    ATTR_SYSTEM_MODE,
    ATTR_TEMP_HOLD,
    CONF_AWAY_DAYS,
    DEFAULT_AWAY_DAYS,
    DOMAIN,
    MAX_TEMP,
    MIN_TEMP,
    PRESET_AWAY,
    PRESET_MANUAL,
    PRESET_SCHEDULE,
    PRESET_TEMPORARY,
    ROOM_TEMP_HIGH,
    ROOM_TEMP_LOW,
    ROOM_TEMP_SENSOR_ERROR,
    SCHEDULE_ATTRS,
    SCHEDULE_TYPE_5_2,
    SCHEDULE_TYPE_ALL,
    SCHEDULE_TYPE_INDIVIDUAL,
    SCHEDULE_TYPE_NAMES,
    SERVICE_CANCEL_HOLIDAY,
    SERVICE_RESUME_SCHEDULE,
    SERVICE_SET_HOLIDAY,
    SERVICE_SET_SCHEDULE,
    TEMP_STEP,
    WEEKDAYS,
)
from .coordinator import SalusCoordinator, SalusState
from .entity import SalusEntity
from .schedule import Period, ScheduleError, encode_day, next_change, parse_period, period_at, validate_day

PARALLEL_UPDATES = 1

PERIOD_SCHEMA = vol.Schema(
    {
        vol.Required("time"): cv.string,
        vol.Required("temperature"): vol.Coerce(float),
    }
)
DAY_SCHEMA = vol.All(cv.ensure_list, [PERIOD_SCHEMA])

SET_SCHEDULE_SCHEMA = {
    vol.Optional("schedule_type"): vol.In(list(SCHEDULE_TYPE_NAMES.values())),
    vol.Optional("all_days"): DAY_SCHEMA,
    vol.Optional("weekdays"): DAY_SCHEMA,
    vol.Optional("weekend"): DAY_SCHEMA,
    **{vol.Optional(day): DAY_SCHEMA for day in WEEKDAYS},
}
SET_HOLIDAY_SCHEMA = {
    vol.Optional("start"): cv.datetime,
    vol.Required("end"): cv.datetime,
}

HOLIDAY_FORMAT = "%Y%m%d%H%M"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SalusConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities(SalusClimate(coordinator) for coordinator in entry.runtime_data.coordinators)

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(SERVICE_SET_SCHEDULE, SET_SCHEDULE_SCHEMA, "async_set_schedule")
    platform.async_register_entity_service(SERVICE_SET_HOLIDAY, SET_HOLIDAY_SCHEMA, "async_set_holiday")
    platform.async_register_entity_service(SERVICE_CANCEL_HOLIDAY, None, "async_cancel_holiday")
    platform.async_register_entity_service(SERVICE_RESUME_SCHEDULE, None, "async_resume_schedule")


def _celsius(raw: int | None) -> float | None:
    return None if raw is None else raw / 100


def _to_raw(temperature: float) -> int:
    return int(round(round(temperature / TEMP_STEP) * TEMP_STEP * 100))


class SalusClimate(SalusEntity, ClimateEntity):
    """The heating zone of the thermostat."""

    _attr_name = None
    _attr_translation_key = "thermostat"
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_min_temp = MIN_TEMP
    _attr_max_temp = MAX_TEMP
    _attr_target_temperature_step = TEMP_STEP
    _attr_preset_modes = [PRESET_SCHEDULE, PRESET_TEMPORARY, PRESET_MANUAL, PRESET_AWAY]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    def __init__(self, coordinator: SalusCoordinator) -> None:
        super().__init__(coordinator, "climate")

    @property
    def _state(self) -> SalusState:
        return self.coordinator.data

    @property
    def _cooling(self) -> bool:
        return self._state.flag(ATTR_SYSTEM_MODE)

    @property
    def hvac_modes(self) -> list[HVACMode]:
        return [HVACMode.COOL if self._cooling else HVACMode.HEAT, HVACMode.OFF]

    @property
    def hvac_mode(self) -> HVACMode:
        if self._state.flag(ATTR_OFF):
            return HVACMode.OFF
        return HVACMode.COOL if self._cooling else HVACMode.HEAT

    @property
    def hvac_action(self) -> HVACAction:
        if self._state.flag(ATTR_RELAY):
            return HVACAction.COOLING if self._cooling else HVACAction.HEATING
        if self._state.flag(ATTR_OFF):
            return HVACAction.OFF
        return HVACAction.IDLE

    @property
    def current_temperature(self) -> float | None:
        raw = self._state.number(ATTR_ROOM_TEMP)
        if raw in (None, ROOM_TEMP_SENSOR_ERROR, ROOM_TEMP_LOW, ROOM_TEMP_HIGH):
            return None
        return _celsius(raw)

    @property
    def target_temperature(self) -> float | None:
        if self._state.flag(ATTR_HOLIDAY) or self._state.flag(ATTR_OFF):
            return _celsius(self._state.number(ATTR_FROST_TEMP))
        return _celsius(self._state.number(ATTR_SETPOINT))

    @property
    def preset_mode(self) -> str | None:
        state = self._state
        if state.flag(ATTR_HOLIDAY):
            return PRESET_AWAY
        if state.flag(ATTR_OFF):
            return None
        if state.flag(ATTR_MANUAL):
            return PRESET_MANUAL
        if state.flag(ATTR_TEMP_HOLD):
            return PRESET_TEMPORARY
        return PRESET_SCHEDULE

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        state = self._state
        week = state.week
        now = state.thermostat_time
        attrs: dict[str, Any] = {
            "schedule_type": SCHEDULE_TYPE_NAMES.get(state.value(ATTR_SCHEDULE_TYPE)),
            "schedule": {day: [p.as_dict() for p in week[i]] for i, day in enumerate(WEEKDAYS)},
            "thermostat_time": now.isoformat(timespec="minutes"),
            "frost_protection_temperature": _celsius(state.number(ATTR_FROST_TEMP)),
            "manual_setpoint": _celsius(state.number(ATTR_MANUAL_SETPOINT)),
            "holiday": state.flag(ATTR_HOLIDAY),
        }
        raw_room = state.number(ATTR_ROOM_TEMP)
        attrs["room_sensor"] = {
            ROOM_TEMP_SENSOR_ERROR: "error",
            ROOM_TEMP_LOW: "low",
            ROOM_TEMP_HIGH: "high",
        }.get(raw_room, "ok")
        if (current := period_at(week, now)) is not None:
            attrs["schedule_temperature"] = current.temperature
        if (upcoming := next_change(week, now)) is not None:
            attrs["next_change"] = upcoming[0].isoformat(timespec="minutes")
            attrs["next_temperature"] = upcoming[1].temperature
        if state.flag(ATTR_HOLIDAY):
            attrs["holiday_start"] = _format_holiday(state.value(ATTR_HOLIDAY_START))
            attrs["holiday_end"] = _format_holiday(state.value(ATTR_HOLIDAY_END))
        return attrs

    # --- commands -------------------------------------------------------

    def _leave_holiday(self) -> list[dict[str, str | int]]:
        return [{ATTR_HOLIDAY: 0}] if self._state.flag(ATTR_HOLIDAY) else []

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (mode := kwargs.get(ATTR_HVAC_MODE)) is not None:
            await self.async_set_hvac_mode(mode)
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is None:
            return
        state = self._state
        if state.flag(ATTR_OFF):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="thermostat_off"
            )
        if state.flag(ATTR_HOLIDAY):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="holiday_active"
            )
        raw = _to_raw(min(max(float(temperature), MIN_TEMP), MAX_TEMP))
        if state.flag(ATTR_MANUAL):
            await self.coordinator.async_write({ATTR_SETPOINT: raw})
        else:
            await self.coordinator.async_write({ATTR_SETPOINT: raw, ATTR_TEMP_HOLD: 1})

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.OFF:
            if not self._state.flag(ATTR_OFF):
                await self.coordinator.async_write({ATTR_OFF: 1})
        elif hvac_mode in (HVACMode.HEAT, HVACMode.COOL):
            if self._state.flag(ATTR_OFF):
                await self.coordinator.async_write({ATTR_OFF: 0})
        else:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unsupported_hvac_mode",
                translation_placeholders={"mode": str(hvac_mode)},
            )

    async def async_turn_on(self) -> None:
        await self.async_set_hvac_mode(HVACMode.HEAT)

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        state = self._state
        if preset_mode == PRESET_AWAY:
            start = state.thermostat_time.replace(second=0, microsecond=0)
            days = self.coordinator.config_entry.options.get(CONF_AWAY_DAYS, DEFAULT_AWAY_DAYS)
            await self._write_holiday(start, start + timedelta(days=days))
            return

        steps = self._leave_holiday()
        if preset_mode == PRESET_SCHEDULE:
            # Same order as the official app: A88, A92, A89 as separate requests.
            if state.flag(ATTR_TEMP_HOLD) or state.flag(ATTR_OFF):
                steps.append({ATTR_TEMP_HOLD: 0})
            if state.flag(ATTR_MANUAL) or state.flag(ATTR_OFF):
                steps.append({ATTR_MANUAL: 0})
            if state.flag(ATTR_OFF):
                steps.append({ATTR_OFF: 0})
        elif preset_mode == PRESET_MANUAL:
            if not state.flag(ATTR_MANUAL):
                steps.append({ATTR_MANUAL: 1})
            if state.flag(ATTR_OFF):
                steps.append({ATTR_OFF: 0})
        elif preset_mode == PRESET_TEMPORARY:
            if state.flag(ATTR_OFF):
                steps.append({ATTR_OFF: 0})
            if state.flag(ATTR_MANUAL):
                steps.append({ATTR_MANUAL: 0})
            setpoint = state.number(ATTR_SETPOINT) or _to_raw(MIN_TEMP)
            steps.append({ATTR_SETPOINT: setpoint, ATTR_TEMP_HOLD: 1})
        else:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unsupported_preset",
                translation_placeholders={"preset": preset_mode},
            )
        if steps:
            await self.coordinator.async_write(*steps)

    # --- services -------------------------------------------------------

    async def async_resume_schedule(self) -> None:
        await self.async_set_preset_mode(PRESET_SCHEDULE)

    async def async_cancel_holiday(self) -> None:
        if self._state.flag(ATTR_HOLIDAY):
            await self.coordinator.async_write({ATTR_HOLIDAY: 0})

    async def async_set_holiday(self, end: datetime, start: datetime | None = None) -> None:
        start = (start or self._state.thermostat_time).replace(tzinfo=None, second=0, microsecond=0)
        end = end.replace(tzinfo=None, second=0, microsecond=0)
        if end <= start:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="holiday_end_before_start"
            )
        await self._write_holiday(start, end)

    async def _write_holiday(self, start: datetime, end: datetime) -> None:
        await self.coordinator.async_write(
            {ATTR_HOLIDAY_START: start.strftime(HOLIDAY_FORMAT), ATTR_HOLIDAY_END: end.strftime(HOLIDAY_FORMAT)},
            {ATTR_HOLIDAY: 1},
        )

    async def async_set_schedule(self, **data: Any) -> None:
        state = self._state
        current = state.week
        type_names = {name: code for code, name in SCHEDULE_TYPE_NAMES.items()}
        schedule_type = type_names.get(data.get("schedule_type", ""), state.value(ATTR_SCHEDULE_TYPE))
        if schedule_type not in SCHEDULE_TYPE_NAMES:
            schedule_type = SCHEDULE_TYPE_INDIVIDUAL

        def periods(key: str, fallback: list[Period]) -> list[Period]:
            if key in data:
                return [parse_period(item) for item in data[key]]
            return fallback

        try:
            if schedule_type == SCHEDULE_TYPE_ALL:
                self._reject_keys(data, ("weekdays", "weekend", *WEEKDAYS), "all")
                week = [periods("all_days", current[0])] * 7
            elif schedule_type == SCHEDULE_TYPE_5_2:
                self._reject_keys(data, ("all_days", *WEEKDAYS), "5_2")
                week = [periods("weekdays", current[0])] * 5 + [periods("weekend", current[5])] * 2
            else:
                self._reject_keys(data, ("all_days", "weekdays", "weekend"), "individual")
                week = [periods(day, current[i]) for i, day in enumerate(WEEKDAYS)]
            for day in week:
                validate_day(day)
            values: dict[str, str | int] = {ATTR_SCHEDULE_TYPE: schedule_type}
            values.update({name: encode_day(day) for name, day in zip(SCHEDULE_ATTRS, week, strict=True)})
        except (ScheduleError, ValueError, KeyError) as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_schedule",
                translation_placeholders={"error": str(err)},
            ) from err
        await self.coordinator.async_write(values)

    @staticmethod
    def _reject_keys(data: dict[str, Any], keys: tuple[str, ...], schedule_type: str) -> None:
        if extra := [key for key in keys if key in data]:
            raise ScheduleError(f"{', '.join(extra)} cannot be used with schedule_type {schedule_type}")


def _format_holiday(raw: str) -> str | None:
    try:
        return datetime.strptime(raw.strip(), HOLIDAY_FORMAT).isoformat(timespec="minutes")
    except ValueError:
        return None
