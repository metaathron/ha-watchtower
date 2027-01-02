"""Data update coordinator for the Watchtower integration.

There are two distinct cadences at play here:

- "data poll": cheap, read-only calls (/v1/containers/details, /v1/config,
  /v1/status) that just refresh what Home Assistant displays. Driven by the
  coordinator's own `update_interval`.
- "check": a /v1/check call that makes Watchtower query the upstream image
  registry. This is more expensive/rate-limit-sensitive, so it only runs
  when explicitly requested (a button press) or, if the user opted in via
  the options flow, on its own separate schedule (see __init__.py).

Registry check results and SSE debug/event state are cached on the
coordinator instance and merged into a fresh WatchtowerData snapshot on
every data poll, since /v1/containers/details doesn't itself include
update-availability or event information. The check results are also stored on
disk, so that they are known right after a restart of Home Assistant.

SSE events (see events.py) are global, not scoped to a specific container.
Watchtower sends `scan_started`, then `scan_completed` or `scan_failed`, both
for a check and for an update; it has no event of its own for an update. The
end of a scan means that:

1. container state likely changed - trigger a prompt data refresh instead of
   waiting for the next scheduled poll.
2. an update started from Home Assistant likely finished - broadcast a
   dispatcher signal so any update entity currently showing `in_progress`
   can clear that flag. Every in-progress entity reacts to it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
import logging
import re
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import WatchtowerApiClient, WatchtowerApiError, WatchtowerAuthError
from .const import DOMAIN, signal_scan_finished

if TYPE_CHECKING:
    from .events import WatchtowerEvent

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1

type WatchtowerConfigEntry = ConfigEntry[WatchtowerCoordinator]

# SSE event types that end a check or an update, after which the data of the
# containers likely changed - see also signal_scan_finished() / update.py.
_SCAN_FINISHED_EVENTS = {"scan_completed", "scan_failed"}

_DEFAULT_EVENTS_STATE: dict[str, Any] = {
    "status": "disabled",
    "scanning": False,
    "updating": False,
}


def check_results_store(
    hass: HomeAssistant, entry_id: str
) -> Store[dict[str, dict[str, Any]]]:
    """Return the storage of the last check results of one Watchtower."""
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}")


@dataclass
class WatchtowerData:
    """Snapshot of everything the integration knows about the Watchtower instance."""

    containers: dict[str, dict[str, Any]] = field(default_factory=dict)
    config: dict[str, Any] = field(default_factory=dict)
    status: dict[str, Any] = field(default_factory=dict)
    # Debug/event state for the /v1/events (SSE) stream; see events.py.
    events: dict[str, Any] = field(default_factory=lambda: dict(_DEFAULT_EVENTS_STATE))


class WatchtowerCoordinator(DataUpdateCoordinator[WatchtowerData]):
    """Coordinates polling of Watchtower state and on-demand/scheduled checks."""

    # Registry ID of the server device, which the container devices are linked to.
    server_device_id: str

    def __init__(
        self,
        hass: HomeAssistant,
        client: WatchtowerApiClient,
        entry_id: str,
        data_poll_interval: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=data_poll_interval),
        )
        self.client = client
        self.entry_id = entry_id
        # Last known registry-check result per container name. Kept around
        # between data polls since /v1/containers/details doesn't report it.
        self._last_check_results: dict[str, dict[str, Any]] = {}
        self._store = check_results_store(hass, entry_id)
        # Last known SSE connection status / most recent event, see events.py.
        self._events_state: dict[str, Any] = dict(_DEFAULT_EVENTS_STATE)

    async def _async_setup(self) -> None:
        """Load the check results from before the restart.

        Those of containers updated in the meantime are dropped by the poll.
        """
        self._last_check_results = await self._store.async_load() or {}

    async def _async_update_data(self) -> WatchtowerData:
        """Fetch cheap, read-only data from Watchtower (no registry calls)."""
        try:
            containers = await self.client.async_get_containers_details()
            config = await self.client.async_get_config()
            status = await self.client.async_get_status()
        except WatchtowerAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except WatchtowerApiError as err:
            raise UpdateFailed(f"Error communicating with Watchtower: {err}") from err

        merged: dict[str, dict[str, Any]] = {}
        for container in containers:
            name = container.get("name")
            if not name:
                continue
            result = self._last_check_results.get(name, {})
            checked = result.get("checked_image_id")
            if checked and checked != container.get("image_id"):
                # Updated in the meantime, so the result is about an old image.
                del self._last_check_results[name]
                result = {}
            merged[name] = {**container, **result}

        return WatchtowerData(
            containers=merged,
            config=config,
            status=status,
            events=dict(self._events_state),
        )

    async def async_run_check(self, container: str | None = None) -> None:
        """Trigger a registry check (all containers, or one specific container).

        Merges the result into the cached data immediately, so entities don't
        have to wait for the next scheduled data poll to reflect it.
        """
        results = await self.client.async_check(container=container)
        for result in results:
            name = result.get("name")
            if not name:
                continue
            if error := result.get("error"):
                # E.g. a rate limit of the registry. What the previous check
                # found is still the best known state.
                _LOGGER.warning("Watchtower could not check %s: %s", name, error)
                continue
            self._last_check_results[name] = {
                "update_available": result.get("update_available"),
                "latest_image_id": result.get("latest_image_id"),
                "latest_digest": result.get("latest_digest"),
                "git_commit": result.get("git_commit"),
                "image_version": result.get("current_image_version"),
                "changelog": result.get("changelog"),
                "check_timestamp": result.get("timestamp"),
                "checked_image_id": result.get("image_id"),
            }

        # Without the image, it would not be known if a stored result still applies.
        await self._store.async_save(
            {
                name: result
                for name, result in self._last_check_results.items()
                if result["checked_image_id"]
                and (self.data is None or name in self.data.containers)
            }
        )

        if self.data is not None:
            for name, extra in self._last_check_results.items():
                if name in self.data.containers:
                    self.data.containers[name].update(extra)
            self.async_update_listeners()

    async def async_trigger_update(self, container_name: str | None = None) -> None:
        """Trigger a Watchtower update, optionally for exactly one container.

        `/v1/update` matches its `container` parameter as a Go regex, so a
        single container name is anchored here to avoid accidentally
        matching other containers with an overlapping name.
        """
        pattern = f"^{re.escape(container_name)}$" if container_name else None
        # Only the event stream tells when the update ends.
        if self._events_state["status"] == "connected":
            self._events_state["updating"] = True
            self._push_events_update()
        try:
            await self.client.async_update(container_pattern=pattern)
        except WatchtowerApiError:
            self._events_state["updating"] = False
            self._push_events_update()
            raise

    async def async_record_event_status(
        self, status: str, error: str | None = None
    ) -> None:
        """Record the current connection status of the /v1/events stream."""
        self._events_state["status"] = status
        self._events_state["last_error"] = error
        if status != "connected":
            # The end of a running scan would be missed.
            self._events_state["scanning"] = False
            self._events_state["updating"] = False
        self._push_events_update()

    async def async_record_event(self, event: WatchtowerEvent) -> None:
        """Record the most recently received /v1/events message and react to it."""
        self._events_state.update(
            {
                "last_event_type": event.event_type,
                "last_event_raw": event.raw_data,
                "last_event_data": event.data,
                "last_event_at": dt_util.utcnow().isoformat(),
            }
        )

        if event.event_type == "scan_started":
            self._events_state["scanning"] = True
        elif event.event_type in _SCAN_FINISHED_EVENTS:
            self._events_state["scanning"] = False
            self._events_state["updating"] = False

        self._push_events_update()

        if event.event_type in _SCAN_FINISHED_EVENTS:
            # Global, not per-container - see signal_scan_finished().
            async_dispatcher_send(self.hass, signal_scan_finished(self.entry_id))
            await self.async_request_refresh()

    def _push_events_update(self) -> None:
        if self.data is not None:
            self.data.events = dict(self._events_state)
            # Not async_set_updated_data(): it would postpone the next poll and
            # report a successful one, although no data was read.
            self.async_update_listeners()
