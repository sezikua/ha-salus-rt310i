"""Constants for the Salus RT310i integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "salus_rt310i"
MANUFACTURER: Final = "Salus Controls"
MODEL: Final = "RT310i"

API_HOST: Final = "https://sal-emea-p01-api.arrayent.com"
API_V1_URL: Final = f"{API_HOST}/zdk/services/zamapi/"
API_LOGIN_URL: Final = f"{API_HOST}/acc/applications/SalusService/sessions"

CONF_PASSWORD_HASH: Final = "password_hash"
CONF_USER_ID: Final = "user_id"
CONF_AUTO_RESUME: Final = "auto_resume_schedule"
CONF_AWAY_DAYS: Final = "away_duration_days"

DEFAULT_SCAN_INTERVAL: Final = 30
MIN_SCAN_INTERVAL: Final = 10
DEFAULT_AUTO_RESUME: Final = True
DEFAULT_AWAY_DAYS: Final = 30

READ_TIMEOUT: Final = 30
# Writes may take 30+ s: the cloud waits for the thermostat to accept them.
WRITE_TIMEOUT: Final = 90
CONFIRM_TIMEOUT: Final = 30
CONFIRM_POLL_INTERVAL: Final = 2

MIN_TEMP: Final = 5.0
MAX_TEMP: Final = 35.0
TEMP_STEP: Final = 0.5

# Device attributes (zone CH1 and system)
ATTR_ROOM_TEMP: Final = "A84"
ATTR_SETPOINT: Final = "A85"
ATTR_SCHEDULE_TYPE: Final = "A86"
ATTR_RELAY: Final = "A87"
ATTR_TEMP_HOLD: Final = "A88"
ATTR_OFF: Final = "A89"
ATTR_FROST_ACTIVE: Final = "A90"
ATTR_MANUAL: Final = "A92"
ATTR_MANUAL_SETPOINT: Final = "A93"
SCHEDULE_ATTRS: Final = tuple(f"A0{i}" for i in range(7))  # Monday .. Sunday

ATTR_BATTERY: Final = "S03"
ATTR_TIMEZONE: Final = "S04"
ATTR_SYSTEM_MODE: Final = "S05"
ATTR_FROST_TEMP: Final = "S09"
ATTR_HOLIDAY: Final = "S10"
ATTR_HOLIDAY_START: Final = "S11"
ATTR_HOLIDAY_END: Final = "S12"
ATTR_MCU_VERSION: Final = "S13"
ATTR_DST_DISABLED: Final = "S14"
ATTR_DESCRIPTION: Final = "desc"
ATTR_ONLINE: Final = "online"
ATTR_RSSI: Final = "rfrssi"
ATTR_RADIO_VERSION: Final = "version"
ATTR_REFRESH: Final = "F"

# Special values of A84
ROOM_TEMP_SENSOR_ERROR: Final = 5000
ROOM_TEMP_LOW: Final = 7000
ROOM_TEMP_HIGH: Final = 8000

SCHEDULE_TYPE_ALL: Final = "0"
SCHEDULE_TYPE_5_2: Final = "1"
SCHEDULE_TYPE_INDIVIDUAL: Final = "2"
SCHEDULE_TYPE_NAMES: Final = {
    SCHEDULE_TYPE_ALL: "all",
    SCHEDULE_TYPE_5_2: "5_2",
    SCHEDULE_TYPE_INDIVIDUAL: "individual",
}

PRESET_SCHEDULE: Final = "schedule"
PRESET_TEMPORARY: Final = "temporary_override"
PRESET_MANUAL: Final = "manual"
PRESET_AWAY: Final = "away"

WEEKDAYS: Final = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

SERVICE_SET_SCHEDULE: Final = "set_schedule"
SERVICE_SET_HOLIDAY: Final = "set_holiday"
SERVICE_CANCEL_HOLIDAY: Final = "cancel_holiday"
SERVICE_RESUME_SCHEDULE: Final = "resume_schedule"
