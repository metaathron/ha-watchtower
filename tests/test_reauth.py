"""Tests of replacing an API token that stopped working."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.common import MockConfigEntry

from custom_components.watchtower.api import WatchtowerAuthError
from custom_components.watchtower.const import CONF_API_TOKEN

from .conftest import ENTRY_DATA, setup_entry

VALIDATE = "custom_components.watchtower.config_flow._validate_connection"


async def test_reauth(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """A refused token is asked for again, without touching other settings."""
    await setup_entry(hass, entry)
    client.async_get_config.side_effect = WatchtowerAuthError("no")
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == SOURCE_REAUTH

    with patch(VALIDATE, new=AsyncMock(side_effect=WatchtowerAuthError("no"))):
        result = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {CONF_API_TOKEN: "wrong"}
        )
    assert result["errors"] == {"base": "invalid_auth"}

    client.async_get_config.side_effect = None
    with patch(VALIDATE, new=AsyncMock()):
        result = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {CONF_API_TOKEN: "new\n"}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data == {**ENTRY_DATA, CONF_API_TOKEN: "new"}
    assert entry.state is ConfigEntryState.LOADED
