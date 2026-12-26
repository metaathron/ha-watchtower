"""Diagnostics support for Watchtower."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import REDACTED
from homeassistant.core import HomeAssistant

from .coordinator import WatchtowerConfigEntry

# People attach diagnostics to public issues. Every text is hidden, except for
# these keys, so that a new field of the server cannot leak anything.
SAFE_TEXTS = {
    "check_timestamp",
    "last_event_at",
    "last_event_type",
    "status",
    "timestamp",
}


def _hide_texts(value: Any, key: str | None = None) -> Any:
    """Replace the texts that are not known to be harmless."""
    if isinstance(value, dict):
        return {name: _hide_texts(item, name) for name, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_hide_texts(item, key) for item in value]
    if isinstance(value, str) and value and key not in SAFE_TEXTS:
        return REDACTED
    return value


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: WatchtowerConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return _hide_texts(
        {
            "entry": {"data": dict(entry.data), "options": dict(entry.options)},
            "last_update_success": coordinator.last_update_success,
            # A list, because the keys are the names of the containers.
            "containers": list(data.containers.values()),
            "config": data.config,
            "status": data.status,
            "events": data.events,
        }
    )
