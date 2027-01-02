"""Sensor entities: Watchtower diagnostics and server-wide summaries."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import WatchtowerConfigEntry, WatchtowerCoordinator
from .entity import WatchtowerContainerEntity, WatchtowerServerEntity, version_label


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WatchtowerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    known: set[str] = set()

    async_add_entities(
        [
            WatchtowerConfigSensor(coordinator, entry.entry_id),
            WatchtowerScannedSensor(coordinator, entry.entry_id),
            WatchtowerUpdatedSensor(coordinator, entry.entry_id),
            WatchtowerFailedSensor(coordinator, entry.entry_id),
            WatchtowerRestartedSensor(coordinator, entry.entry_id),
            WatchtowerSkippedSensor(coordinator, entry.entry_id),
            WatchtowerEventsDebugSensor(coordinator, entry.entry_id),
        ]
    )

    def _sync_entities() -> None:
        current = set(coordinator.data.containers)
        known.intersection_update(current)
        new_entities = [
            sensor(coordinator, entry.entry_id, name)
            for name in current
            if name not in known
            for sensor in (WatchtowerVersionSensor, WatchtowerDigestSensor)
        ]
        if new_entities:
            known.update(e._container_name for e in new_entities)
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class WatchtowerVersionSensor(WatchtowerContainerEntity, SensorEntity):
    """Shows the version of the image a container runs, once a check has run."""

    _attr_translation_key = "version"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:tag-outline"

    def __init__(
        self,
        coordinator: WatchtowerCoordinator,
        entry_id: str,
        container_name: str,
    ) -> None:
        super().__init__(coordinator, entry_id, container_name)
        self._attr_unique_id = f"{entry_id}_{container_name}_version"

    @property
    def native_value(self) -> str | None:
        return version_label(self._container.get("image_version"))


class WatchtowerDigestSensor(WatchtowerContainerEntity, SensorEntity):
    """Shows the currently running image digest for a container."""

    _attr_translation_key = "digest"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_icon = "mdi:identifier"

    def __init__(
        self,
        coordinator: WatchtowerCoordinator,
        entry_id: str,
        container_name: str,
    ) -> None:
        super().__init__(coordinator, entry_id, container_name)
        self._attr_unique_id = f"{entry_id}_{container_name}_digest"

    @property
    def native_value(self) -> str | None:
        digest = self._container.get("digest")
        return digest.split(":", 1)[-1][:12] if digest else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "full_digest": self._container.get("digest"),
            "image_id": self._container.get("image_id"),
        }


class WatchtowerConfigSensor(WatchtowerServerEntity, SensorEntity):
    """Exposes Watchtower's active (redacted) configuration."""

    _attr_translation_key = "configuration"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:cog-outline"

    def __init__(self, coordinator: WatchtowerCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id)
        self._attr_unique_id = f"{entry_id}_configuration"

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.config.get("filter_desc")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(self.coordinator.data.config)


class _WatchtowerScanCountSensor(WatchtowerServerEntity, SensorEntity):
    """Base class for one counter from the most recent scan summary (/v1/status)."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "containers"
    _status_key = ""

    def __init__(self, coordinator: WatchtowerCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id)
        self._attr_unique_id = f"{entry_id}_last_scan_{self._status_key}"

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.status.get(self._status_key)


class WatchtowerScannedSensor(_WatchtowerScanCountSensor):
    """Number of containers scanned in the most recent Watchtower run."""

    _attr_translation_key = "last_scan_scanned"
    _status_key = "scanned"
    _attr_icon = "mdi:magnify"


class WatchtowerUpdatedSensor(_WatchtowerScanCountSensor):
    """Number of containers updated in the most recent Watchtower run."""

    _attr_translation_key = "last_scan_updated"
    _status_key = "updated"
    _attr_icon = "mdi:cloud-download-outline"


class WatchtowerFailedSensor(_WatchtowerScanCountSensor):
    """Number of containers that failed to update in the most recent run."""

    _attr_translation_key = "last_scan_failed"
    _status_key = "failed"
    _attr_icon = "mdi:alert-circle-outline"


class WatchtowerRestartedSensor(_WatchtowerScanCountSensor):
    """Number of containers restarted (linked dependencies) in the most recent run."""

    _attr_translation_key = "last_scan_restarted"
    _status_key = "restarted"
    _attr_icon = "mdi:restart"


class WatchtowerSkippedSensor(_WatchtowerScanCountSensor):
    """Number of containers skipped in the most recent Watchtower run."""

    _attr_translation_key = "last_scan_skipped"
    _status_key = "skipped"
    _attr_icon = "mdi:skip-next-outline"


class WatchtowerEventsDebugSensor(WatchtowerServerEntity, SensorEntity):
    """Debug-only sensor showing the raw /v1/events (SSE) stream state.

    Intended purely to help figure out what Watchtower actually sends on
    this endpoint (see events.py). Safe to disable/remove once that's
    confirmed and a "real" implementation replaces it.
    """

    _attr_translation_key = "events_debug"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:bug-outline"

    def __init__(self, coordinator: WatchtowerCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id)
        self._attr_unique_id = f"{entry_id}_events_debug"

    @property
    def native_value(self) -> str:
        events = self.coordinator.data.events
        status = events.get("status", "disabled")
        last_type = events.get("last_event_type")
        return f"{status} ({last_type})" if last_type else status

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(self.coordinator.data.events)
