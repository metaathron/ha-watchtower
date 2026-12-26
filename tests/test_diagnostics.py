"""Tests of the diagnostics."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock

from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.watchtower.diagnostics import async_get_config_entry_diagnostics

from .conftest import setup_entry

PRIVATE = ("secret", "watchtower.local", "grafana", "smtp")


async def test_diagnostics(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """Diagnostics are attached to public issues, so nothing private may leak."""
    client.async_get_config.return_value = {
        "notification_url": "smtp://me:pass@example.com",
        "cleanup": True,
    }
    await setup_entry(hass, entry)

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(diagnostics)
    for private in PRIVATE:
        assert private not in text
    assert diagnostics["config"]["cleanup"] is True
    assert diagnostics["containers"][0]["running"] is True
    assert diagnostics["status"]["scanned"] == 8
