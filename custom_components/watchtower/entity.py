"""Shared entity base classes for the Watchtower integration.

Two device "shapes" are used throughout this integration:

- One device per monitored container (including the Watchtower container
  itself), linked via `via_device_id` to...
- ...a single synthetic "Watchtower" server device representing the
  Watchtower instance/API as a whole (config, last scan summary, connectivity,
  check-all/update-all buttons).

Container device identifiers are prefixed with "_container_" (see
`container_unique_id`) specifically so a container that happens to be named
"server" can never collide with the server device's identifier.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
import re
from typing import Any

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import WatchtowerApiError
from .const import DOMAIN, MANUFACTURER, SERVER_DEVICE_ID
from .coordinator import WatchtowerCoordinator

CONTAINER_ID_INFIX = "_container_"


@contextmanager
def readable_errors() -> Generator[None]:
    """Show the user why Watchtower refused an action."""
    try:
        yield
    except WatchtowerApiError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="action_failed",
            translation_placeholders={"error": str(err)},
        ) from err


def server_unique_id(entry_id: str) -> str:
    """Return the stable identifier used for the Watchtower server device."""
    return f"{entry_id}_{SERVER_DEVICE_ID}"


def server_device_fields(entry_id: str) -> dict[str, Any]:
    """Describe the device of the Watchtower instance itself."""
    return {
        "identifiers": {(DOMAIN, server_unique_id(entry_id))},
        "name": "Watchtower",
        "manufacturer": MANUFACTURER,
    }


def container_unique_id(entry_id: str, container_name: str) -> str:
    """Return the stable identifier used for one container's device."""
    return f"{entry_id}{CONTAINER_ID_INFIX}{container_name}"


def version_label(version: str | None) -> str | None:
    """Return the version label of an image if it really is a version.

    Some images carry the name of a branch or a tag there, such as `main` or
    `latest`, which says less than the digest.
    """
    return version if version and re.search(r"\d", version) else None


class WatchtowerServerEntity(CoordinatorEntity[WatchtowerCoordinator]):
    """Base class for entities belonging to the Watchtower server device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: WatchtowerCoordinator, entry_id: str) -> None:
        super().__init__(coordinator)
        self._entry_id = entry_id
        self._attr_device_info = DeviceInfo(**server_device_fields(entry_id))


class WatchtowerContainerEntity(CoordinatorEntity[WatchtowerCoordinator]):
    """Base class for entities belonging to a single monitored container."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: WatchtowerCoordinator,
        entry_id: str,
        container_name: str,
    ) -> None:
        super().__init__(coordinator)
        self._entry_id = entry_id
        self._container_name = container_name
        container = coordinator.data.containers.get(container_name, {})
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, container_unique_id(entry_id, container_name))},
            name=container_name,
            manufacturer=MANUFACTURER,
            model=container.get("image"),
            via_device_id=coordinator.server_device_id,
        )

    @property
    def _container(self) -> dict[str, Any]:
        """Return the latest known data for this entity's container."""
        return self.coordinator.data.containers.get(self._container_name, {})

    @property
    def available(self) -> bool:
        """Entities become unavailable if Watchtower stops reporting this container."""
        return (
            super().available
            and self._container_name in self.coordinator.data.containers
        )
