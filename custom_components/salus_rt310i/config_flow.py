"""Config flow for the Salus RT310i integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_PASSWORD, CONF_SCAN_INTERVAL, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import SalusApi, SalusAuthError, SalusError, hash_password, legacy_password_hash
from .const import (
    CONF_AUTO_RESUME,
    CONF_AWAY_DAYS,
    CONF_PASSWORD_HASH,
    CONF_USER_ID,
    DEFAULT_AUTO_RESUME,
    DEFAULT_AWAY_DAYS,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): TextSelector(
            TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
        ),
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")
        ),
    }
)


class SalusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Sign in to the Salus cloud. All thermostats of the account are added."""

    VERSION = 1

    async def _async_try_login(self, username: str, password: str) -> tuple[dict[str, Any], dict[str, str]]:
        """Return (entry data, errors). Only the MD5 hash of the password is stored."""
        session = async_get_clientsession(self.hass)
        hashes = [hash_password(password)]
        if legacy := legacy_password_hash(password):
            hashes.append(legacy)
        for password_hash in hashes:
            api = SalusApi(session, username, password_hash)
            try:
                user_id = await api.login()
                devices = await api.get_devices()
            except SalusAuthError:
                continue
            except SalusError:
                _LOGGER.exception("Cannot connect to the Salus cloud")
                return {}, {"base": "cannot_connect"}
            if not devices:
                return {}, {"base": "no_devices"}
            return {
                CONF_USERNAME: username,
                CONF_PASSWORD_HASH: password_hash,
                CONF_USER_ID: user_id,
            }, {}
        return {}, {"base": "invalid_auth"}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            data, errors = await self._async_try_login(username, user_input[CONF_PASSWORD])
            if not errors:
                await self.async_set_unique_id(data[CONF_USER_ID])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=username, data=data)
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = await self._async_try_login(entry.data[CONF_USERNAME], user_input[CONF_PASSWORD])
            if not errors:
                await self.async_set_unique_id(data[CONF_USER_ID])
                self._abort_if_unique_id_mismatch(reason="wrong_account")
                return self.async_update_reload_and_abort(entry, data_updates=data)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")
                    )
                }
            ),
            description_placeholders={"username": entry.data[CONF_USERNAME]},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SalusOptionsFlow:
        return SalusOptionsFlow()


class SalusOptionsFlow(OptionsFlow):
    """Polling interval and behaviour options."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    CONF_AUTO_RESUME: user_input[CONF_AUTO_RESUME],
                    CONF_AWAY_DAYS: int(user_input[CONF_AWAY_DAYS]),
                }
            )
        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL, default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL, max=600, step=1, unit_of_measurement="s", mode=NumberSelectorMode.BOX
                    )
                ),
                vol.Required(
                    CONF_AUTO_RESUME, default=options.get(CONF_AUTO_RESUME, DEFAULT_AUTO_RESUME)
                ): bool,
                vol.Required(
                    CONF_AWAY_DAYS, default=options.get(CONF_AWAY_DAYS, DEFAULT_AWAY_DAYS)
                ): NumberSelector(
                    NumberSelectorConfig(min=1, max=365, step=1, unit_of_measurement="d", mode=NumberSelectorMode.BOX)
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
