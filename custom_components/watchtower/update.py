"""Update entities: one per container monitored by Watchtower."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import UPDATE_FINISHED_TIMEOUT, signal_scan_finished
from .coordinator import WatchtowerConfigEntry, WatchtowerCoordinator
from .entity import WatchtowerContainerEntity, readable_errors

_LOGGER = logging.getLogger(__name__)


def _short_digest(digest: str | None) -> str | None:
    """Shorten a `sha256:...` digest for display.

    Floating tags like `latest` carry no useful version information on
    their own, so the (shortened) image digest stands in for the version when
    the image does not tell it. Home Assistant's update entity determines
    whether an update is "available" by comparing installed_version to
    latest_version, so this only needs to be a stable, comparable string - not
    a real semantic version.
    """
    if not digest:
        return None
    return digest.split(":", 1)[-1][:12]


def _version_label(version: str | None) -> str | None:
    """Return the version label of an image if it really is a version.

    Some images carry the name of a branch or a tag there, such as `main` or
    `latest`, which says less than the digest.
    """
    return version if version and re.search(r"\d", version) else None


def _changelog_url(url: str | None) -> str | None:
    """Repair a changelog that Watchtower derived from a link to a commit.

    It appends `/releases` to the source of the image, also when that is
    `https://github.com/<owner>/<repo>/tree/<commit>`.
    """
    return re.sub(r"/(?:tree|commit)/[^/]+/releases$", "/releases", url or "") or None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WatchtowerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up update entities for each currently known container, and keep
    adding new ones as Watchtower reports containers we haven't seen yet.

    If a container disappears and later reappears, it is treated as new
    again (its previous device/entities were removed by the central
    cleanup routine in __init__.py).
    """
    coordinator = entry.runtime_data
    known: set[str] = set()

    def _sync_entities() -> None:
        current = set(coordinator.data.containers)
        known.intersection_update(current)
        new_entities = [
            WatchtowerUpdateEntity(coordinator, entry.entry_id, name)
            for name in current
            if name not in known
        ]
        if new_entities:
            known.update(e._container_name for e in new_entities)
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class WatchtowerUpdateEntity(WatchtowerContainerEntity, UpdateEntity):
    """Represents the update state of a single monitored container."""

    _attr_supported_features = UpdateEntityFeature.INSTALL
    _attr_translation_key = "container_update"
    _attr_icon = "mdi:docker"

    def __init__(
        self,
        coordinator: WatchtowerCoordinator,
        entry_id: str,
        container_name: str,
    ) -> None:
        super().__init__(coordinator, entry_id, container_name)
        self._attr_unique_id = f"{entry_id}_{container_name}_update"

    @property
    def title(self) -> str | None:
        return self._container.get("image")

    @property
    def installed_version(self) -> str | None:
        # The version comes from the OCI label of the image, which Watchtower
        # only reports in a check. Images built locally have no digest.
        container = self._container
        return _version_label(container.get("image_version")) or _short_digest(
            container.get("digest") or container.get("image_id")
        )

    @property
    def latest_version(self) -> str | None:
        # Fall back to the installed version until a check has actually run
        # (manually or on the configured auto-check schedule), so the
        # entity does not report an update before we actually know one
        # exists.
        container = self._container
        if not container.get("update_available"):
            return self.installed_version
        # Watchtower does not know the version of an image before pulling it.
        # Only registries report a digest, not Git or images built locally.
        return (
            _short_digest(
                container.get("latest_digest")
                or container.get("latest_image_id")
                or container.get("git_commit")
            )
            or "newer"
        )

    @property
    def release_url(self) -> str | None:
        return _changelog_url(self._container.get("changelog"))

    def version_is_newer(self, latest_version: str, installed_version: str) -> bool:
        """Trust Watchtower that another version is newer.

        A digest cannot be compared with a version: one made of digits only
        could look older than the installed version and hide the update.
        """
        return latest_version != installed_version

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        container = self._container
        return {
            "image": container.get("image"),
            "digest": container.get("digest"),
            "latest_digest": container.get("latest_digest"),
            "check_timestamp": container.get("check_timestamp"),
        }

    async def async_install(
        self, version: str | None, backup: bool, **kwargs: Any
    ) -> None:
        """Trigger a Watchtower update scoped to this container.

        Watchtower performs the actual pull/recreate asynchronously. We show
        `in_progress` until the container runs another image or until
        Watchtower reports the end of a scan over /v1/events (see
        coordinator.py) - that signal is global (not scoped to a container),
        so if several updates run at once every in-progress entity clears
        together. If neither happens within UPDATE_FINISHED_TIMEOUT, we give
        up waiting and clear it anyway so the entity doesn't get stuck.
        """
        self._attr_in_progress = True
        self.async_write_ha_state()

        finished = asyncio.Event()
        old_image_id = self._container.get("image_id")

        @callback
        def _on_finished(*_args: Any) -> None:
            finished.set()

        @callback
        def _on_data() -> None:
            # Missing while Watchtower recreates the container.
            image_id = self._container.get("image_id")
            if image_id and image_id != old_image_id:
                finished.set()

        unsub_data = self.coordinator.async_add_listener(_on_data)
        unsub = async_dispatcher_connect(
            self.hass, signal_scan_finished(self._entry_id), _on_finished
        )
        try:
            with readable_errors():
                await self.coordinator.async_trigger_update(self._container_name)
            try:
                await asyncio.wait_for(finished.wait(), timeout=UPDATE_FINISHED_TIMEOUT)
            except TimeoutError:
                _LOGGER.debug(
                    "Timed out waiting for the end of the update of %s; "
                    "clearing in_progress anyway",
                    self._container_name,
                )
        finally:
            unsub()
            unsub_data()
            self._attr_in_progress = False
            self.async_write_ha_state()
            await self.coordinator.async_request_refresh()
