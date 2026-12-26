"""Binary sensor entities: per-container flags and server connectivity."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import WatchtowerCoordinator
from .entity import WatchtowerContainerEntity, WatchtowerServerEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: WatchtowerCoordinator = hass.data[DOMAIN][entry.entry_id]
    known: set[str] = set()

    async_add_entities(
        [
            WatchtowerConnectivitySensor(coordinator, entry.entry_id),
            WatchtowerScanningSensor(coordinator, entry.entry_id),
            WatchtowerUpdatingSensor(coordinator, entry.entry_id),
        ]
    )

    def _sync_entities() -> None:
        current = set(coordinator.data.containers)
        known.intersection_update(current)
        new_entities: list[BinarySensorEntity] = []
        for name in current:
            if name in known:
                continue
            new_entities.extend(
                [
                    WatchtowerMonitoringEnabledSensor(
                        coordinator, entry.entry_id, name
                    ),
                    WatchtowerMonitorOnlySensor(coordinator, entry.entry_id, name),
                    WatchtowerNoPullSensor(coordinator, entry.entry_id, name),
                    WatchtowerRunningSensor(coordinator, entry.entry_id, name),
                ]
            )
            known.add(name)
        if new_entities:
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class _WatchtowerContainerFlagSensor(WatchtowerContainerEntity, BinarySensorEntity):
    """Base class for a single boolean flag reported for one container."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _flag_key = ""

    def __init__(
        self,
        coordinator: WatchtowerCoordinator,
        entry_id: str,
        container_name: str,
    ) -> None:
        super().__init__(coordinator, entry_id, container_name)
        self._attr_unique_id = f"{entry_id}_{container_name}_{self._flag_key}"

    @property
    def is_on(self) -> bool | None:
        return self._container.get(self._flag_key)


class WatchtowerMonitoringEnabledSensor(_WatchtowerContainerFlagSensor):
    """Whether Watchtower's `enable` label allows monitoring this container."""

    _attr_translation_key = "monitoring_enabled"
    _flag_key = "enabled"
    _attr_icon = "mdi:eye-check-outline"


class WatchtowerMonitorOnlySensor(_WatchtowerContainerFlagSensor):
    """Whether this container is check-only (never auto-updated)."""

    _attr_translation_key = "monitor_only"
    _flag_key = "monitor_only"
    _attr_icon = "mdi:eye-outline"


class WatchtowerNoPullSensor(_WatchtowerContainerFlagSensor):
    """Whether Watchtower is configured to skip pulling new images for this container."""

    _attr_translation_key = "no_pull"
    _flag_key = "no_pull"
    _attr_icon = "mdi:cloud-off-outline"


class WatchtowerRunningSensor(_WatchtowerContainerFlagSensor):
    """Whether the container is currently running."""

    _attr_translation_key = "running"
    _flag_key = "running"
    _attr_entity_registry_enabled_default = True
    _attr_icon = "mdi:play-circle-outline"


class WatchtowerConnectivitySensor(WatchtowerServerEntity, BinarySensorEntity):
    """Reflects whether the Watchtower HTTP API is currently reachable."""

    _attr_translation_key = "connectivity"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: WatchtowerCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id)
        self._attr_unique_id = f"{entry_id}_connectivity"

    @property
    def available(self) -> bool:
        """Stay available during an outage, to report it as disconnected."""
        return True

    @property
    def is_on(self) -> bool:
        return self.coordinator.last_update_success


class WatchtowerScanningSensor(WatchtowerServerEntity, BinarySensorEntity):
    """Whether Watchtower is currently looking for updates (SSE-driven).

    Reflects `scan_started`/`scan_completed` events - these fire for both
    /v1/check and the internal scheduled scan. Stays off if no events
    token is configured or the stream isn't connected.
    """

    _attr_translation_key = "scanning"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:magnify-scan"

    def __init__(self, coordinator: WatchtowerCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id)
        self._attr_unique_id = f"{entry_id}_scanning"

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data.events.get("scanning"))


class WatchtowerUpdatingSensor(WatchtowerServerEntity, BinarySensorEntity):
    """Whether Watchtower is currently applying an update (SSE-driven).

    Reflects `update_started`/`update_completed`/`update_failed` events.
    These are global, not scoped to a container - see update.py for how
    individual update entities use this to clear their own in_progress flag.
    """

    _attr_translation_key = "updating"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:cloud-sync-outline"

    def __init__(self, coordinator: WatchtowerCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id)
        self._attr_unique_id = f"{entry_id}_updating"

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data.events.get("updating"))
