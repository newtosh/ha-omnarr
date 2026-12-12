"""Config flow for Omnarr."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_PASSWORD, CONF_SCAN_INTERVAL, CONF_USERNAME, CONF_VERIFY_SSL
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from yarl import URL

from .api import (
    CannotConnect,
    InvalidAuth,
    OmnarrClient,
    OmnarrError,
    RateLimited,
    UnknownError,
    normalize_base_url,
)
from .const import (
    CONF_BASE_URL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


def _scan_interval(value: Any) -> int:
    try:
        seconds = int(value)
    except (TypeError, ValueError) as err:
        raise vol.Invalid("Scan interval must be a number of seconds") from err
    if seconds < MIN_SCAN_INTERVAL or seconds > MAX_SCAN_INTERVAL:
        raise vol.Invalid(f"Scan interval must be between {MIN_SCAN_INTERVAL} and {MAX_SCAN_INTERVAL} seconds")
    return seconds


def _user_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    defaults = defaults or {}
    return vol.Schema(
        {
            vol.Required(CONF_BASE_URL, default=defaults.get(CONF_BASE_URL, "")): TextSelector(
                TextSelectorConfig(type=TextSelectorType.URL)
            ),
            vol.Required(CONF_USERNAME): str,
            vol.Required(CONF_PASSWORD): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
            vol.Required(CONF_VERIFY_SSL, default=defaults.get(CONF_VERIFY_SSL, True)): bool,
            vol.Required(
                CONF_SCAN_INTERVAL,
                default=defaults.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_SCAN_INTERVAL,
                    max=MAX_SCAN_INTERVAL,
                    mode=NumberSelectorMode.BOX,
                    unit_of_measurement="s",
                )
            ),
        }
    )


def entry_title(base_url: str) -> str:
    """Human title from the host and optional subpath."""
    parsed = URL(base_url)
    host = parsed.host or base_url
    if parsed.port:
        host = f"{host}:{parsed.port}"
    path = parsed.path.rstrip("/")
    if path:
        return f"{host}{path}"
    return host


async def async_validate(data: dict[str, Any]) -> dict[str, Any]:
    """Check /api/health, then log in. The client is closed before returning."""
    client = OmnarrClient(
        data[CONF_BASE_URL],
        data[CONF_USERNAME],
        data[CONF_PASSWORD],
        verify_ssl=bool(data.get(CONF_VERIFY_SSL, True)),
    )
    try:
        try:
            health = await client.health()
        except RateLimited:
            raise
        except OmnarrError as err:
            raise CannotConnect(str(err) or "Cannot connect to Omnarr") from err
        await client.async_authenticate()
    finally:
        await client.async_close()
    return health


class OmnarrConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config entry for an Omnarr server."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the server URL and the dedicated ha-bridge account."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                base_url = normalize_base_url(user_input[CONF_BASE_URL])
            except ValueError:
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(base_url)
                self._abort_if_unique_id_configured()
                user_input = {**user_input, CONF_BASE_URL: base_url}
                errors = await self._async_errors(user_input)
                if not errors:
                    return self.async_create_entry(
                        title=entry_title(base_url),
                        data={
                            CONF_BASE_URL: base_url,
                            CONF_USERNAME: user_input[CONF_USERNAME],
                            CONF_PASSWORD: user_input[CONF_PASSWORD],
                            CONF_VERIFY_SSL: bool(user_input.get(CONF_VERIFY_SSL, True)),
                        },
                        options={
                            CONF_SCAN_INTERVAL: _scan_interval(
                                user_input.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
                            )
                        },
                    )
        return self.async_show_form(step_id="user", data_schema=_user_schema(user_input), errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Start reauthentication when the saved password stops working."""
        self._reauth_entry = self._get_reauth_entry()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the username and password again."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            data = {
                CONF_BASE_URL: entry.data[CONF_BASE_URL],
                CONF_USERNAME: user_input[CONF_USERNAME],
                CONF_PASSWORD: user_input[CONF_PASSWORD],
                CONF_VERIFY_SSL: entry.data.get(CONF_VERIFY_SSL, True),
            }
            errors = await self._async_errors(data)
            if not errors:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={
                        CONF_USERNAME: user_input[CONF_USERNAME],
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    },
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME, default=entry.data.get(CONF_USERNAME, "")): str,
                    vol.Required(CONF_PASSWORD): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                }
            ),
            errors=errors,
        )

    async def _async_errors(self, data: dict[str, Any]) -> dict[str, str]:
        try:
            await async_validate(data)
        except CannotConnect:
            return {"base": "cannot_connect"}
        except InvalidAuth:
            return {"base": "invalid_auth"}
        except RateLimited:
            return {"base": "rate_limited"}
        except UnknownError:
            _LOGGER.debug("Unexpected Omnarr response during setup", exc_info=True)
            return {"base": "unknown"}
        except Exception:
            _LOGGER.exception("Unexpected Omnarr setup error")
            return {"base": "unknown"}
        return {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OmnarrOptionsFlow:
        """Return the options flow."""
        return OmnarrOptionsFlow()


class OmnarrOptionsFlow(OptionsFlow):
    """Let the scan interval change without re-entering the password."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit the poll interval."""
        if user_input is not None:
            return self.async_create_entry(data={CONF_SCAN_INTERVAL: _scan_interval(user_input[CONF_SCAN_INTERVAL])})
        current = self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SCAN_INTERVAL, default=current): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_SCAN_INTERVAL,
                            max=MAX_SCAN_INTERVAL,
                            mode=NumberSelectorMode.BOX,
                            unit_of_measurement="s",
                        )
                    )
                }
            ),
        )
