"""Button entities for manually triggered Watchtower actions."""

from __future__ import annotations

import logging

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import WatchtowerCoordinator
from .entity import WatchtowerContainerEntity, WatchtowerServerEntity

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the server-wide buttons plus Check/Update buttons per container."""
    coordinator: WatchtowerCoordinator = hass.data[DOMAIN][entry.entry_id]
    known: set[str] = set()

    async_add_entities(
        [
            WatchtowerCheckAllButton(coordinator, entry.entry_id),
            WatchtowerUpdateAllButton(coordinator, entry.entry_id),
        ]
    )

    def _sync_entities() -> None:
        current = set(coordinator.data.containers)
        known.intersection_update(current)
        new_entities: list[ButtonEntity] = []
        for name in current:
            if name in known:
                continue
            new_entities.extend(
                [
                    WatchtowerCheckContainerButton(coordinator, entry.entry_id, name),
                    WatchtowerUpdateContainerButton(coordinator, entry.entry_id, name),
                ]
            )
            known.add(name)
        if new_entities:
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class WatchtowerCheckContainerButton(WatchtowerContainerEntity, ButtonEntity):
    """Manually trigger a registry check for a single container."""

    _attr_translation_key = "check_container"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:cloud-search-outline"

    def __init__(
        self,
        coordinator: WatchtowerCoordinator,
        entry_id: str,
        container_name: str,
    ) -> None:
        super().__init__(coordinator, entry_id, container_name)
        self._attr_unique_id = f"{entry_id}_{container_name}_check"

    async def async_press(self) -> None:
        await self.coordinator.async_run_check(container=self._container_name)


class WatchtowerUpdateContainerButton(WatchtowerContainerEntity, ButtonEntity):
    """Manually trigger a Watchtower update for a single container.

    This is a plain button in addition to the container's `update` entity
    Install action (see update.py) - some dashboards/cards make a standalone
    button more convenient to place than the update entity's own action.
    """

    _attr_translation_key = "update_container"
    _attr_icon = "mdi:cloud-download-outline"

    def __init__(
        self,
        coordinator: WatchtowerCoordinator,
        entry_id: str,
        container_name: str,
    ) -> None:
        super().__init__(coordinator, entry_id, container_name)
        self._attr_unique_id = f"{entry_id}_{container_name}_update_button"
        # Explicit, so the entity_id is deterministic and clearly reflects
        # what it does (e.g. button.grafana_update), rather than whatever
        # HA would otherwise derive from the translated name at first
        # registration.
        self._attr_suggested_object_id = f"{container_name}_update"

    async def async_press(self) -> None:
        await self.coordinator.async_trigger_update(self._container_name)
        await self.coordinator.async_request_refresh()


class WatchtowerCheckAllButton(WatchtowerServerEntity, ButtonEntity):
    """Manually trigger a registry check for every monitored container."""

    _attr_translation_key = "check_all"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:cloud-search-outline"

    def __init__(self, coordinator: WatchtowerCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id)
        self._attr_unique_id = f"{entry_id}_check_all"

    async def async_press(self) -> None:
        await self.coordinator.async_run_check()


class WatchtowerUpdateAllButton(WatchtowerServerEntity, ButtonEntity):
    """Manually trigger an update for every container with an update available."""

    _attr_translation_key = "update_all"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:cloud-download-outline"

    def __init__(self, coordinator: WatchtowerCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id)
        self._attr_unique_id = f"{entry_id}_update_all"

    async def async_press(self) -> None:
        await self.coordinator.async_trigger_update()
        await self.coordinator.async_request_refresh()
