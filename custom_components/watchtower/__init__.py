"""The Watchtower integration."""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval

from .api import WatchtowerApiClient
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
    DOMAIN,
)
from .coordinator import WatchtowerCoordinator
from .entity import CONTAINER_ID_INFIX, server_device_fields
from .events import WatchtowerEventListener

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.UPDATE,
    Platform.BUTTON,
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Watchtower from a config entry."""
    session = async_get_clientsession(hass, verify_ssl=entry.data[CONF_VERIFY_SSL])
    client = WatchtowerApiClient(
        session, entry.data[CONF_URL], entry.data[CONF_API_TOKEN]
    )

    poll_interval = entry.options.get(
        CONF_DATA_POLL_INTERVAL, DEFAULT_DATA_POLL_INTERVAL
    )
    coordinator = WatchtowerCoordinator(hass, client, entry.entry_id, poll_interval)
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    # Registered up front, so that the container devices can be linked to it.
    coordinator.server_device_id = (
        dr.async_get(hass)
        .async_get_or_create(
            config_entry_id=entry.entry_id, **server_device_fields(entry.entry_id)
        )
        .id
    )

    if entry.options.get(CONF_AUTO_CHECK_ENABLED, DEFAULT_AUTO_CHECK_ENABLED):
        auto_check_interval_minutes = entry.options.get(
            CONF_AUTO_CHECK_INTERVAL, DEFAULT_AUTO_CHECK_INTERVAL_MINUTES
        )

        async def _scheduled_check(_now: object) -> None:
            try:
                await coordinator.async_run_check()
            except Exception:  # noqa: BLE001 - keep the timer alive on transient errors
                _LOGGER.exception("Scheduled Watchtower check failed")

        entry.async_on_unload(
            async_track_time_interval(
                hass,
                _scheduled_check,
                timedelta(minutes=auto_check_interval_minutes),
            )
        )

    # Optional debug-only SSE listener for /v1/events. Only starts if an
    # events token was provided; otherwise the debug sensor just reports
    # "disabled_no_token". See events.py for why this is intentionally
    # permissive/best-effort.
    events_token = entry.data.get(CONF_EVENTS_TOKEN)
    if events_token:
        listener = WatchtowerEventListener(
            session,
            entry.data[CONF_URL],
            events_token,
            on_event=coordinator.async_record_event,
            on_status_change=coordinator.async_record_event_status,
        )
        listener.start()
        entry.async_on_unload(listener.stop)
    else:
        await coordinator.async_record_event_status("disabled_no_token")

    # Any change to the options (poll interval, auto-check on/off, its
    # interval) just reloads the entry, which is simpler and safer than
    # trying to reschedule timers in place.
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Remove devices (and, transitively, their entities) for containers that
    # Watchtower no longer reports - e.g. removed/renamed containers. Runs
    # after every data poll. New containers are handled separately, by each
    # platform's own coordinator listener (see update.py/button.py/etc.).
    entry.async_on_unload(
        coordinator.async_add_listener(
            lambda: hass.async_create_task(
                _async_prune_stale_container_devices(hass, entry, coordinator)
            )
        )
    )

    return True


async def _async_prune_stale_container_devices(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: WatchtowerCoordinator
) -> None:
    """Remove devices for containers Watchtower no longer reports."""
    device_reg = dr.async_get(hass)
    current_names = set(coordinator.data.containers)
    prefix = f"{entry.entry_id}{CONTAINER_ID_INFIX}"

    for device in list(dr.async_entries_for_config_entry(device_reg, entry.entry_id)):
        for domain, identifier in device.identifiers:
            if domain != DOMAIN or not identifier.startswith(prefix):
                continue
            name = identifier[len(prefix) :]
            if name not in current_names:
                _LOGGER.debug("Removing stale Watchtower device for %s", name)
                device_reg.async_remove_device(device.id)
            break


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry whenever its options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok
