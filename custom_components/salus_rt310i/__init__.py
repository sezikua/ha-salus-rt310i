"""The Salus RT310i integration."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_SCAN_INTERVAL, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SalusApi, SalusAuthError, SalusError
from .const import CONF_PASSWORD_HASH, DEFAULT_SCAN_INTERVAL
from .coordinator import SalusCoordinator

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.CLIMATE, Platform.SENSOR]


@dataclass
class SalusRuntimeData:
    api: SalusApi
    coordinators: list[SalusCoordinator]


type SalusConfigEntry = ConfigEntry[SalusRuntimeData]


async def async_setup_entry(hass: HomeAssistant, entry: SalusConfigEntry) -> bool:
    api = SalusApi(async_get_clientsession(hass), entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD_HASH])
    try:
        await api.login()
        devices = await api.get_devices()
    except SalusAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except SalusError as err:
        raise ConfigEntryNotReady(str(err)) from err

    # One lock per account: the cloud rejects identical parallel requests.
    write_lock = asyncio.Lock()
    scan_interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    coordinators = [SalusCoordinator(hass, entry, api, device, write_lock, scan_interval) for device in devices]
    for coordinator in coordinators:
        await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = SalusRuntimeData(api, coordinators)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_reload(hass: HomeAssistant, entry: SalusConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SalusConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
