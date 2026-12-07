"""Integration tests with a fake Salus cloud. Needs pytest-homeassistant-custom-component."""

from unittest.mock import patch

import pytest

from homeassistant import config_entries
from homeassistant.components.climate import HVACMode
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError

from custom_components.salus_rt310i.api import Attribute, Device, SalusAuthError
from custom_components.salus_rt310i.const import DOMAIN

DEVICE = Device(device_id="1000", serial="SRT00000001", type_id="386")
INITIAL = {
    "A84": "1936", "A85": "1800", "A86": "1", "A87": "0", "A88": "0", "A89": "0",
    "A90": "0", "A92": "0", "A93": "2500", "S03": "0", "S04": "2", "S09": "900",
    "S10": "0", "S13": "11.6", "S14": "0", "desc": "My Home", "online": "1",
    "rfrssi": "-56 -26", "F": "0",
    **{f"A0{i}": "4NA05bE07NB0@:E5CNF0E0@0" for i in range(5)},
    "A05": "6NE58ND0<0D0@ND0CNF0E0@0", "A06": "6NE58ND0<0D0@ND0CNF0E0@0",
}


class FakeApi:
    password_ok = True

    def __init__(self, session, username, password_hash):
        self.user_id = None
        self.values = dict(INITIAL)
        self.writes: list[dict] = []
        self.clock = 1_000
        FakeApi.last = self

    async def login(self):
        if not FakeApi.password_ok:
            raise SalusAuthError("bad", 101)
        self.user_id = "42"
        return "42"

    async def get_devices(self):
        return [DEVICE]

    async def get_attributes(self, device):
        self.clock += 1
        attrs = {k: Attribute(v, self.clock) for k, v in self.values.items()}
        return attrs, True

    async def set_attributes(self, device, values):
        self.writes.append({k: str(v) for k, v in values.items()})
        self.values.update({k: str(v) for k, v in values.items()})


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
def fake_api():
    FakeApi.password_ok = True
    with (
        patch("custom_components.salus_rt310i.SalusApi", FakeApi),
        patch("custom_components.salus_rt310i.config_flow.SalusApi", FakeApi),
        patch("custom_components.salus_rt310i.coordinator.CONFIRM_POLL_INTERVAL", 0),
    ):
        yield


async def _setup(hass: HomeAssistant) -> FakeApi:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"username": "user@example.com", "password": "secret"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "password" not in result["data"]
    assert result["data"]["user_id"] == "42"
    await hass.async_block_till_done()
    return FakeApi.last


async def test_setup_and_state(hass: HomeAssistant, fake_api) -> None:
    await _setup(hass)
    state = hass.states.get("climate.my_home")
    assert state.state == HVACMode.HEAT
    assert state.attributes["current_temperature"] in (19.4, 19.36)
    assert state.attributes["temperature"] == 18.0
    assert state.attributes["preset_mode"] == "schedule"
    assert state.attributes["schedule_type"] == "5_2"
    assert state.attributes["schedule"]["monday"][0] == {"time": "04:30", "temperature": 17.0}
    assert hass.states.get("sensor.my_home_room_temperature").state == "19.36"
    assert hass.states.get("binary_sensor.my_home_heating").state == "off"


async def test_bad_login(hass: HomeAssistant, fake_api) -> None:
    FakeApi.password_ok = False
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"username": "user@example.com", "password": "abc"}
    )
    assert result["errors"] == {"base": "invalid_auth"}


async def test_set_temperature_in_schedule_makes_override(hass: HomeAssistant, fake_api) -> None:
    api = await _setup(hass)
    await hass.services.async_call(
        "climate", "set_temperature", {"entity_id": "climate.my_home", "temperature": 21.5}, blocking=True
    )
    await hass.async_block_till_done()
    assert api.writes[0] == {"A85": "2150", "A88": "1"}
    assert {"F": "1"} in api.writes and api.writes[-1] == {"F": "0"}
    state = hass.states.get("climate.my_home")
    assert state.attributes["preset_mode"] == "temporary_override"
    assert state.attributes["temperature"] == 21.5


async def test_off_manual_and_back(hass: HomeAssistant, fake_api) -> None:
    api = await _setup(hass)
    await hass.services.async_call("climate", "turn_off", {"entity_id": "climate.my_home"}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get("climate.my_home").state == HVACMode.OFF
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "climate", "set_temperature", {"entity_id": "climate.my_home", "temperature": 20}, blocking=True
        )
    api.writes.clear()
    await hass.services.async_call(
        "climate", "set_preset_mode", {"entity_id": "climate.my_home", "preset_mode": "manual"}, blocking=True
    )
    await hass.async_block_till_done()
    assert api.writes[:2] == [{"A92": "1"}, {"A89": "0"}]
    assert hass.states.get("climate.my_home").attributes["preset_mode"] == "manual"
    api.writes.clear()
    await hass.services.async_call(DOMAIN, "resume_schedule", {"entity_id": "climate.my_home"}, blocking=True)
    await hass.async_block_till_done()
    assert api.writes[0] == {"A92": "0"}
    assert hass.states.get("climate.my_home").attributes["preset_mode"] == "schedule"


async def test_set_schedule(hass: HomeAssistant, fake_api) -> None:
    api = await _setup(hass)
    await hass.services.async_call(
        DOMAIN,
        "set_schedule",
        {
            "entity_id": "climate.my_home",
            "schedule_type": "all",
            "all_days": [{"time": "22:00", "temperature": 17}, {"time": "06:30", "temperature": 21}],
        },
        blocking=True,
    )
    await hass.async_block_till_done()
    write = api.writes[0]
    assert write["A86"] == "0"
    assert all(write[f"A0{i}"] == "0000" * 4 + "6NE0" + "F0A0" for i in range(7))
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "set_schedule",
            {"entity_id": "climate.my_home", "schedule_type": "all", "all_days": [{"time": "06:15", "temperature": 21}]},
            blocking=True,
        )


async def test_holiday(hass: HomeAssistant, fake_api) -> None:
    api = await _setup(hass)
    await hass.services.async_call(
        DOMAIN,
        "set_holiday",
        {"entity_id": "climate.my_home", "start": "2026-12-24 10:00:00", "end": "2027-01-02 18:00:00"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert api.writes[:2] == [{"S11": "202612241000", "S12": "202701021800"}, {"S10": "1"}]
    state = hass.states.get("climate.my_home")
    assert state.attributes["preset_mode"] == "away"
    assert state.attributes["temperature"] == 9.0
