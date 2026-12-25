"""Shared fixtures for the Watchtower tests."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.watchtower.api import WatchtowerApiClient
from custom_components.watchtower.const import (
    CONF_API_TOKEN,
    CONF_EVENTS_TOKEN,
    CONF_URL,
    CONF_VERIFY_SSL,
    DOMAIN,
)

URL = "http://watchtower.local:8080"
ENTRY_DATA = {
    CONF_URL: URL,
    CONF_API_TOKEN: "secret",
    CONF_EVENTS_TOKEN: "",
    CONF_VERIFY_SSL: True,
}
OLD_DIGEST = "sha256:aaaaaaaaaaaaaaaa"
NEW_DIGEST = "sha256:bbbbbbbbbbbbbbbb"


def container(name: str) -> dict[str, Any]:
    """Return one container as Watchtower reports it."""
    return {
        "name": name,
        "image": f"example/{name}:latest",
        "image_id": "sha256:1234",
        "digest": OLD_DIGEST,
        "enabled": True,
        "monitor_only": False,
        "no_pull": False,
        "running": True,
    }


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Add the entry to Home Assistant and set it up."""
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


@pytest.fixture
def entry() -> MockConfigEntry:
    """A configured entry (not yet added to hass)."""
    return MockConfigEntry(domain=DOMAIN, title=URL, unique_id=URL, data=ENTRY_DATA)


@pytest.fixture
def client() -> Generator[AsyncMock]:
    """A Watchtower with one container called grafana."""
    mock = AsyncMock(spec=WatchtowerApiClient)
    mock.async_get_containers_details.return_value = [container("grafana")]
    mock.async_get_config.return_value = {"filter_desc": "all containers"}
    mock.async_get_status.return_value = {"scanned": 8, "updated": 1, "failed": 0}
    mock.async_check.return_value = [
        {"name": "grafana", "update_available": True, "latest_digest": NEW_DIGEST}
    ]
    with patch("custom_components.watchtower.WatchtowerApiClient", return_value=mock):
        yield mock


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Allow Home Assistant to load custom_components in every test."""
