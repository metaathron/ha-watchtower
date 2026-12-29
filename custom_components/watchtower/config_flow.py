"""Config flow for the Watchtower integration.

Connection settings (URL, API token, events token, SSL verification) are
collected here and can be edited later without removing the integration,
via the "Reconfigure" entry point (Settings > Devices & services >
Watchtower > Configure > Reconfigure).

Behavior settings (poll intervals, whether automatic checks are enabled)
live in a separate options flow below, since they are unrelated to
connectivity and can be changed independently at any time.
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import voluptuous as vol

from .api import (
    WatchtowerApiClient,
    WatchtowerApiError,
    WatchtowerAuthError,
    WatchtowerConnectionError,
)
from .const import (
    CONF_API_TOKEN,
    CONF_AUTO_CHECK_ENABLED,
    CONF_AUTO_CHECK_INTERVAL,
    CONF_DATA_POLL_INTERVAL,
    CONF_EVENTS_TOKEN,
    CONF_URL,
    CONF_VERIFY_SSL,
    DEFAULT_AUTO_CHECK_ENABLED,
    DEFAULT_AUTO_CHECK_INTERVAL_MINUTES,
    DEFAULT_DATA_POLL_INTERVAL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
    MIN_AUTO_CHECK_INTERVAL_MINUTES,
    MIN_DATA_POLL_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

# Hidden while typing; the eye icon in the field shows the value.
SECRET = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


def _connection_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    # Deliberately plain `str` and selector fields only - anything else
    # (e.g. a custom function wrapped in vol.All) can't be serialized by
    # Home Assistant's voluptuous_serialize into a form description for the
    # frontend, and the whole step fails to load with a 500 error before the
    # user ever sees the form. Whitespace stripping happens in
    # `_normalize_connection_input` instead, *after* submission.
    defaults = defaults or {}
    return vol.Schema(
        {
            vol.Required(CONF_URL, default=defaults.get(CONF_URL, "")): str,
            vol.Required(
                CONF_API_TOKEN, default=defaults.get(CONF_API_TOKEN, "")
            ): SECRET,
            # Optional: enables the Scanning/Updating sensors, the Events
            # debug sensor, and prompt data refresh on scan/update
            # completion. Safe to leave blank - those features just stay
            # idle without it.
            vol.Optional(
                CONF_EVENTS_TOKEN, default=defaults.get(CONF_EVENTS_TOKEN, "")
            ): SECRET,
            vol.Required(
                CONF_VERIFY_SSL,
                default=defaults.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
            ): BooleanSelector(),
        }
    )


def _normalize_connection_input(user_input: dict[str, Any]) -> dict[str, Any]:
    """Strip whitespace from the free-text fields the user just submitted.

    Tokens pasted from a terminal, docker-compose file, etc. very easily
    pick up a trailing space or newline, which is otherwise a perfectly
    legal (if invisible) header character - it survives all the way to the
    HTTP request and makes Watchtower reject it with a plain 401, which
    looks identical to actually having the wrong token.
    """
    data = dict(user_input)
    data[CONF_URL] = data[CONF_URL].strip().rstrip("/")
    data[CONF_API_TOKEN] = data[CONF_API_TOKEN].strip()
    data[CONF_EVENTS_TOKEN] = data.get(CONF_EVENTS_TOKEN, "").strip()
    return data


async def _validate_connection(hass, data: dict[str, Any]) -> None:
    """Raise a Watchtower*Error on failure, otherwise return quietly."""
    session = async_get_clientsession(hass, verify_ssl=data[CONF_VERIFY_SSL])
    client = WatchtowerApiClient(session, data[CONF_URL], data[CONF_API_TOKEN])
    # /v1/config is cheap, requires auth, and confirms both connectivity and
    # that the API token is accepted. (The events token, if any, is not
    # validated here since it isn't used yet.)
    await client.async_get_config()


class WatchtowerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Watchtower."""

    VERSION = 1

    async def _async_try_connect(self, user_input: dict[str, Any]) -> dict[str, str]:
        errors: dict[str, str] = {}
        try:
            await _validate_connection(self.hass, user_input)
        except WatchtowerAuthError:
            errors["base"] = "invalid_auth"
        except WatchtowerConnectionError:
            errors["base"] = "cannot_connect"
        except WatchtowerApiError:
            _LOGGER.exception("Unexpected error validating Watchtower connection")
            errors["base"] = "unknown"
        return errors

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.FlowResult:
        """Handle the initial setup step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _normalize_connection_input(user_input)
            errors = await self._async_try_connect(user_input)
            if not errors:
                await self.async_set_unique_id(user_input[CONF_URL])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=user_input[CONF_URL], data=user_input
                )

        return self.async_show_form(
            step_id="user",
            data_schema=_connection_schema(user_input),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> config_entries.ConfigFlowResult:
        """Ask for new credentials after the server refused the stored ones."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Check and store the new credentials."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()

        if user_input is not None:
            data = {**entry.data, CONF_API_TOKEN: user_input[CONF_API_TOKEN].strip()}
            errors = await self._async_try_connect(data)
            if not errors:
                return self.async_update_reload_and_abort(entry, data=data)

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_API_TOKEN): SECRET}),
            description_placeholders={"name": entry.title},
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.FlowResult:
        """Allow editing connection settings of an already configured entry."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _normalize_connection_input(user_input)
            url = user_input[CONF_URL]
            if url != entry.unique_id:
                await self.async_set_unique_id(url)
                self._abort_if_unique_id_configured()
            errors = await self._async_try_connect(user_input)
            if not errors:
                self.hass.config_entries.async_update_entry(
                    entry, data=user_input, title=url, unique_id=url
                )
                await self.hass.config_entries.async_reload(entry.entry_id)
                return self.async_abort(reason="reconfigure_successful")

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_connection_schema(user_input or dict(entry.data)),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> WatchtowerOptionsFlow:
        """Get the options flow for this handler."""
        return WatchtowerOptionsFlow()


class WatchtowerOptionsFlow(config_entries.OptionsFlowWithReload):
    """Handle Watchtower behavior options.

    These are intentionally separate from the connection settings above so
    they can be changed anytime (Settings > Devices & services > Watchtower
    > Configure) without going through connection validation again. Any change
    reloads the entry, which is simpler and safer than rescheduling timers.
    """

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.FlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_DATA_POLL_INTERVAL,
                    default=options.get(
                        CONF_DATA_POLL_INTERVAL, DEFAULT_DATA_POLL_INTERVAL
                    ),
                ): vol.All(vol.Coerce(int), vol.Range(min=MIN_DATA_POLL_INTERVAL)),
                vol.Required(
                    CONF_AUTO_CHECK_ENABLED,
                    default=options.get(
                        CONF_AUTO_CHECK_ENABLED, DEFAULT_AUTO_CHECK_ENABLED
                    ),
                ): BooleanSelector(),
                # Minutes, unlike the data poll interval above which stays
                # in seconds (registry checks are heavier/rarer).
                vol.Required(
                    CONF_AUTO_CHECK_INTERVAL,
                    default=options.get(
                        CONF_AUTO_CHECK_INTERVAL, DEFAULT_AUTO_CHECK_INTERVAL_MINUTES
                    ),
                ): vol.All(
                    vol.Coerce(int), vol.Range(min=MIN_AUTO_CHECK_INTERVAL_MINUTES)
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
