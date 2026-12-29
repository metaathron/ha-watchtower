"""Tests for the config and options flow."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.watchtower.api import (
    WatchtowerApiError,
    WatchtowerAuthError,
    WatchtowerConnectionError,
)
from custom_components.watchtower.const import (
    CONF_API_TOKEN,
    CONF_AUTO_CHECK_ENABLED,
    CONF_AUTO_CHECK_INTERVAL,
    CONF_DATA_POLL_INTERVAL,
    CONF_URL,
    DOMAIN,
)

from .conftest import ENTRY_DATA, URL, setup_entry

VALIDATE = "custom_components.watchtower.config_flow._validate_connection"
SETUP = "custom_components.watchtower.async_setup_entry"

# Values pasted from a terminal often come with stray whitespace.
USER_INPUT = {**ENTRY_DATA, CONF_URL: f" {URL}/ ", CONF_API_TOKEN: "secret\n"}


async def _start_flow(hass: HomeAssistant) -> str:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return result["flow_id"]


async def test_user_flow_creates_entry(hass: HomeAssistant) -> None:
    """A reachable Watchtower creates an entry with cleaned up values."""
    flow_id = await _start_flow(hass)
    with patch(VALIDATE, new=AsyncMock()), patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(flow_id, USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == URL
    assert result["data"] == ENTRY_DATA


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (WatchtowerAuthError("no"), "invalid_auth"),
        (WatchtowerConnectionError("down"), "cannot_connect"),
        (WatchtowerApiError("boom"), "unknown"),
    ],
)
async def test_user_flow_errors_and_recovery(
    hass: HomeAssistant, error: Exception, expected: str
) -> None:
    """Problems are shown on the form and can be retried."""
    flow_id = await _start_flow(hass)
    with patch(VALIDATE, new=AsyncMock(side_effect=error)):
        result = await hass.config_entries.flow.async_configure(flow_id, USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected}

    with patch(VALIDATE, new=AsyncMock()), patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(flow_id, USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_rejects_duplicate(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """The same URL cannot be added twice."""
    entry.add_to_hass(hass)
    flow_id = await _start_flow(hass)
    with patch(VALIDATE, new=AsyncMock()):
        result = await hass.config_entries.flow.async_configure(flow_id, USER_INPUT)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """The connection can be changed without removing the entry."""
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"

    with patch(VALIDATE, new=AsyncMock()), patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {**ENTRY_DATA, CONF_API_TOKEN: "new"}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {**ENTRY_DATA, CONF_API_TOKEN: "new"}


async def test_options_flow(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Behavior settings are stored in the options."""
    entry.add_to_hass(hass)
    options = {
        CONF_DATA_POLL_INTERVAL: 30,
        CONF_AUTO_CHECK_ENABLED: True,
        CONF_AUTO_CHECK_INTERVAL: 60,
    }
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], options
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == options


async def test_every_change_reloads_once(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    client: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The dialogs reload the entry, without a second reload by a listener."""
    await setup_entry(hass, entry)

    async def reloads(result, flows, user_input) -> int:
        client.async_get_status.reset_mock()
        with patch(VALIDATE, new=AsyncMock()):
            await flows.async_configure(result["flow_id"], user_input)
            await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED
        return client.async_get_status.await_count

    flows = hass.config_entries.flow
    result = await entry.start_reconfigure_flow(hass)
    changed = {**ENTRY_DATA, CONF_API_TOKEN: "new"}
    assert await reloads(result, flows, changed) == 1
    result = await entry.start_reauth_flow(hass)
    assert await reloads(result, flows, {CONF_API_TOKEN: "newer"}) == 1

    options = hass.config_entries.options
    result = await options.async_init(entry.entry_id)
    assert await reloads(result, options, {CONF_DATA_POLL_INTERVAL: 30}) == 1
    assert entry.runtime_data.update_interval == timedelta(seconds=30)
    assert "update listener" not in caplog.text


async def test_reconfigure_moves_to_another_url(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """The entry is recognized by its new URL; the old one is free again."""
    entry.add_to_hass(hass)
    new = {**ENTRY_DATA, CONF_URL: "http://other.local:8080"}
    result = await entry.start_reconfigure_flow(hass)
    with patch(VALIDATE, new=AsyncMock()), patch(SETUP, return_value=True):
        await hass.config_entries.flow.async_configure(result["flow_id"], new)
        await hass.async_block_till_done()

        result = await hass.config_entries.flow.async_configure(
            await _start_flow(hass), new
        )
        assert result["reason"] == "already_configured"
        result = await hass.config_entries.flow.async_configure(
            await _start_flow(hass), USER_INPUT
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY

        # Two entries cannot share one Watchtower.
        result = await entry.start_reconfigure_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], USER_INPUT
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data == new
