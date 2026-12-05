"""Config flow for Swegon CASA Smart Access."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    CannotConnect,
    CertificateMismatch,
    InvalidAuth,
    SwegonCasaApi,
    async_fetch_fingerprint,
)
from .const import (
    CONF_AFTERHEATER_WATTS,
    CONF_EXHAUST_MAX_RPM,
    CONF_FINGERPRINT,
    CONF_SUPPLY_MAX_RPM,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_USERNAME, default="service"): str,
        vol.Required(CONF_PASSWORD): str,
    }
)
_NONNEGATIVE_INT = vol.All(vol.Coerce(int), vol.Range(min=0, max=20000))


async def _validate(
    hass: HomeAssistant, host: str, username: str, password: str
) -> str:
    """Pin the certificate, log in with it pinned, and return the fingerprint."""
    fingerprint = await async_fetch_fingerprint(host)
    api = SwegonCasaApi(
        async_get_clientsession(hass), host, username, password, fingerprint
    )
    await api.async_login()
    return fingerprint


def _errors_for(err: Exception) -> dict[str, str]:
    if isinstance(err, InvalidAuth):
        return {"base": "invalid_auth"}
    if isinstance(err, CertificateMismatch):
        return {"base": "certificate_changed"}
    if isinstance(err, CannotConnect):
        return {"base": "cannot_connect"}
    _LOGGER.exception("Unexpected error validating the Smart Access module")
    return {"base": "unknown"}


class SwegonCasaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a Smart Access module."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return SwegonCasaOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            await self.async_set_unique_id(host)
            self._abort_if_unique_id_configured()
            try:
                fingerprint = await _validate(
                    self.hass, host, user_input[CONF_USERNAME], user_input[CONF_PASSWORD]
                )
            except Exception as err:  # noqa: BLE001
                errors = _errors_for(err)
            else:
                return self.async_create_entry(
                    title=f"Swegon CASA ({host})",
                    data={
                        CONF_HOST: host,
                        CONF_USERNAME: user_input[CONF_USERNAME],
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                        CONF_FINGERPRINT: fingerprint,
                    },
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input or {}),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Credentials rejected or the certificate changed."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        host = entry.options.get(CONF_HOST, entry.data[CONF_HOST])
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                fingerprint = await _validate(
                    self.hass, host, user_input[CONF_USERNAME], user_input[CONF_PASSWORD]
                )
            except Exception as err:  # noqa: BLE001
                errors = _errors_for(err)
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={
                        CONF_USERNAME: user_input[CONF_USERNAME],
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                        CONF_FINGERPRINT: fingerprint,
                    },
                )
        schema = vol.Schema(
            {
                vol.Required(CONF_USERNAME, default=entry.data[CONF_USERNAME]): str,
                vol.Required(CONF_PASSWORD): str,
            }
        )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={"host": host},
        )


class SwegonCasaOptionsFlow(OptionsFlow):
    """Per-unit address and calculation settings."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self.config_entry
        options = entry.options
        current_host = options.get(CONF_HOST, entry.data[CONF_HOST])
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            if not host:
                errors["base"] = "invalid_host"
            elif any(
                other.entry_id != entry.entry_id
                and other.options.get(CONF_HOST, other.data.get(CONF_HOST)) == host
                for other in self.hass.config_entries.async_entries(DOMAIN)
            ):
                errors["base"] = "already_configured"
            else:
                try:
                    if host != current_host:
                        fingerprint = await _validate(
                            self.hass,
                            host,
                            entry.data[CONF_USERNAME],
                            entry.data[CONF_PASSWORD],
                        )
                        self.hass.config_entries.async_update_entry(
                            entry, data={**entry.data, CONF_FINGERPRINT: fingerprint}
                        )
                except Exception as err:  # noqa: BLE001
                    errors = _errors_for(err)
                else:
                    return self.async_create_entry(
                        data={
                            CONF_HOST: host,
                            CONF_AFTERHEATER_WATTS: user_input[CONF_AFTERHEATER_WATTS],
                            CONF_SUPPLY_MAX_RPM: user_input[CONF_SUPPLY_MAX_RPM],
                            CONF_EXHAUST_MAX_RPM: user_input[CONF_EXHAUST_MAX_RPM],
                        }
                    )

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=current_host): str,
                vol.Required(
                    CONF_AFTERHEATER_WATTS,
                    default=options.get(CONF_AFTERHEATER_WATTS, 0),
                ): _NONNEGATIVE_INT,
                vol.Required(
                    CONF_SUPPLY_MAX_RPM, default=options.get(CONF_SUPPLY_MAX_RPM, 0)
                ): _NONNEGATIVE_INT,
                vol.Required(
                    CONF_EXHAUST_MAX_RPM, default=options.get(CONF_EXHAUST_MAX_RPM, 0)
                ): _NONNEGATIVE_INT,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
