"""Tests for setting up an entry and for its entities."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.watchtower.api import (
    WatchtowerApiError,
    WatchtowerConnectionError,
)
from custom_components.watchtower.const import (
    CONF_AUTO_CHECK_ENABLED,
    CONF_AUTO_CHECK_INTERVAL,
    DOMAIN,
)
from custom_components.watchtower.events import WatchtowerEvent

from .conftest import NEW_DIGEST, OLD_DIGEST, container, setup_entry

UPDATE = "update.grafana_update"
VERSION = "sensor.grafana_image_version"


def _entity_id(hass: HomeAssistant, domain: str, key: str) -> str:
    """Find an entity by its translation key."""
    return next(
        entity.entity_id
        for entity in er.async_get(hass).entities.values()
        if entity.domain == domain and entity.translation_key == key
    )


async def test_setup_and_unload(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """An entry can be set up and unloaded."""
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_unreachable_at_startup_retries_setup(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """Setup is retried when Watchtower does not answer properly."""
    client.async_get_containers_details.side_effect = WatchtowerConnectionError("down")
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_entities(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """The instance and its containers are exposed as entities."""
    await setup_entry(hass, entry)

    def state(domain: str, key: str) -> str:
        return hass.states.get(_entity_id(hass, domain, key)).state

    assert state("sensor", "configuration") == "all containers"
    assert state("sensor", "last_scan_scanned") == "8"
    assert state("sensor", "last_scan_updated") == "1"
    assert state("sensor", "events_debug") == "disabled_no_token"
    assert state("binary_sensor", "connectivity") == STATE_ON
    assert state("binary_sensor", "running") == STATE_ON
    # Nothing was checked yet, so no update may be reported.
    assert hass.states.get(UPDATE).state == STATE_OFF


async def test_check_reveals_update(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """A check of one container updates its update entity and survives a poll."""
    await setup_entry(hass, entry)
    await hass.services.async_call(
        "button",
        "press",
        {ATTR_ENTITY_ID: _entity_id(hass, "button", "check_container")},
        blocking=True,
    )
    client.async_check.assert_awaited_once_with(container="grafana")
    state = hass.states.get(UPDATE)
    assert state.state == STATE_ON
    assert state.attributes["installed_version"] == "aaaaaaaaaaaa"
    assert state.attributes["latest_version"] == "bbbbbbbbbbbb"

    await entry.runtime_data.async_refresh()
    assert hass.states.get(UPDATE).state == STATE_ON


async def test_update_targets_exactly_one_container(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """The name is escaped and anchored, because Watchtower takes a regex."""
    client.async_get_containers_details.return_value = [container("my.app")]
    await setup_entry(hass, entry)
    coordinator = entry.runtime_data

    await coordinator.async_trigger_update("my.app")
    client.async_update.assert_awaited_with(container_pattern=r"^my\.app$")
    await coordinator.async_trigger_update()
    client.async_update.assert_awaited_with(container_pattern=None)


async def _start_install(hass: HomeAssistant, client: AsyncMock) -> asyncio.Task:
    """Press Install and wait until Watchtower gets the request."""
    task = hass.async_create_task(
        hass.services.async_call(
            "update", "install", {ATTR_ENTITY_ID: UPDATE}, blocking=True
        )
    )
    while not client.async_update.await_count:
        await asyncio.sleep(0)
    assert hass.states.get(UPDATE).attributes["in_progress"] is True
    return task


@pytest.mark.parametrize("event", ["scan_completed", "scan_failed"])
async def test_install_is_in_progress_until_watchtower_finishes(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock, event: str
) -> None:
    """The progress is cleared by the event Watchtower sends."""
    await setup_entry(hass, entry)
    coordinator = entry.runtime_data
    await coordinator.async_run_check()

    task = await _start_install(hass, client)
    await coordinator.async_record_event(WatchtowerEvent("scan_started", "{}"))
    assert hass.states.get(UPDATE).attributes["in_progress"] is True
    await coordinator.async_record_event(WatchtowerEvent(event, "{}"))
    async with asyncio.timeout(1):
        await task
    assert hass.states.get(UPDATE).attributes["in_progress"] is False
    client.async_update.assert_awaited_once_with(container_pattern="^grafana$")


async def test_install_without_events_ends_with_the_new_image(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """The events token is optional."""
    await setup_entry(hass, entry)
    coordinator = entry.runtime_data
    await coordinator.async_run_check()

    task = await _start_install(hass, client)
    await coordinator.async_refresh()
    assert hass.states.get(UPDATE).attributes["in_progress"] is True

    client.async_get_containers_details.return_value = [
        {**container("grafana"), "image_id": "sha256:5678", "digest": NEW_DIGEST}
    ]
    await coordinator.async_refresh()
    async with asyncio.timeout(1):
        await task
    state = hass.states.get(UPDATE)
    assert state.attributes["in_progress"] is False
    assert state.state == STATE_OFF


async def test_updating_sensor(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """Updating follows an update that Home Assistant started."""
    await setup_entry(hass, entry)
    coordinator = entry.runtime_data
    entity_id = _entity_id(hass, "binary_sensor", "updating")

    # Without the events nothing would turn it off again.
    await coordinator.async_trigger_update("grafana")
    assert hass.states.get(entity_id).state == STATE_OFF

    await coordinator.async_record_event_status("connected")
    await coordinator.async_trigger_update("grafana")
    assert hass.states.get(entity_id).state == STATE_ON
    await coordinator.async_record_event(WatchtowerEvent("scan_completed", "{}"))
    assert hass.states.get(entity_id).state == STATE_OFF

    client.async_update.side_effect = WatchtowerConnectionError("down")
    with pytest.raises(WatchtowerConnectionError):
        await coordinator.async_trigger_update("grafana")
    assert hass.states.get(entity_id).state == STATE_OFF


async def test_events_drive_scanning_sensor(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """Scanning follows the event stream."""
    await setup_entry(hass, entry)
    coordinator = entry.runtime_data

    for event, sensor, expected in (
        ("scan_started", "scanning", STATE_ON),
        ("scan_completed", "scanning", STATE_OFF),
        ("scan_started", "scanning", STATE_ON),
        ("scan_failed", "scanning", STATE_OFF),
    ):
        await coordinator.async_record_event(WatchtowerEvent(event, "not json"))
        await hass.async_block_till_done()
        entity_id = _entity_id(hass, "binary_sensor", sensor)
        assert hass.states.get(entity_id).state == expected, event


async def test_containers_are_added_and_removed(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """Devices follow the containers Watchtower reports."""
    await setup_entry(hass, entry)
    client.async_get_containers_details.return_value = [container("server")]
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    # A container called "server" must not collide with Watchtower itself.
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    by_name = {device.name: device for device in devices}
    assert by_name.keys() == {"Watchtower", "server"}
    assert by_name["server"].via_device_id == by_name["Watchtower"].id
    assert hass.states.get(UPDATE) is None
    assert hass.states.get("update.server_update")


async def test_outage(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """Watchtower is reported as disconnected, without old container values."""
    await setup_entry(hass, entry)
    client.async_get_containers_details.side_effect = WatchtowerConnectionError("down")
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(UPDATE).state == STATE_UNAVAILABLE
    (connectivity,) = (
        state
        for state in hass.states.async_all("binary_sensor")
        if state.entity_id.endswith("_connectivity")
    )
    assert connectivity.state == STATE_OFF


@pytest.mark.parametrize("enabled", [True, False])
async def test_automatic_check(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock, enabled: bool
) -> None:
    """The registry is only checked on a schedule when the user asks for it."""
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        entry, options={CONF_AUTO_CHECK_ENABLED: enabled, CONF_AUTO_CHECK_INTERVAL: 5}
    )
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=5, seconds=1))
    await hass.async_block_till_done()
    assert client.async_check.await_count == int(enabled)


async def test_outage_is_not_hidden_by_the_event_stream(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """The attempts to reconnect the stream do not report a connection."""
    await setup_entry(hass, entry)
    coordinator = entry.runtime_data
    client.async_get_containers_details.side_effect = WatchtowerConnectionError("down")
    await coordinator.async_refresh()

    await coordinator.async_record_event_status("error", "refused")
    entity_id = _entity_id(hass, "binary_sensor", "connectivity")
    assert hass.states.get(entity_id).state == STATE_OFF
    assert hass.states.get(UPDATE).state == STATE_UNAVAILABLE


async def test_event_stream_does_not_postpone_polling(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock, freezer
) -> None:
    """Data is read on time, even if the stream keeps reconnecting."""
    await setup_entry(hass, entry)
    coordinator = entry.runtime_data
    polls = client.async_get_containers_details.await_count
    for _ in range(4):
        freezer.tick(50)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        await coordinator.async_record_event_status("connecting")
        await coordinator.async_record_event_status("error", "closed")
    assert client.async_get_containers_details.await_count > polls


async def test_failed_check_keeps_the_known_update(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    client: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A rate limit of the registry does not hide an update found before."""
    await setup_entry(hass, entry)
    coordinator = entry.runtime_data
    await coordinator.async_run_check()
    client.async_check.return_value = [
        {
            "name": "grafana",
            "update_available": False,
            "latest_digest": "",
            "error": "too many requests",
        }
    ]
    await coordinator.async_run_check()
    assert hass.states.get(UPDATE).state == STATE_ON
    assert "could not check grafana: too many requests" in caplog.text


@pytest.mark.parametrize(
    ("result", "latest"),
    [
        ({"git_commit": "abc123def4567890"}, "abc123def456"),
        ({"latest_image_id": "sha256:cccccccccccccccc"}, "cccccccccccc"),
        ({}, "newer"),
    ],
)
async def test_update_without_digest(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    client: AsyncMock,
    result: dict[str, str],
    latest: str,
) -> None:
    """Git sources and images built locally have no digest in the registry."""
    local = {**container("grafana"), "digest": "", "image_id": "sha256:1234"}
    client.async_get_containers_details.return_value = [local]
    client.async_check.return_value = [
        {
            "name": "grafana",
            "image_id": "sha256:1234",
            "update_available": True,
            "latest_digest": "",
            "latest_image_id": "",
            **result,
        }
    ]
    await setup_entry(hass, entry)
    coordinator = entry.runtime_data
    assert hass.states.get(UPDATE).state == STATE_OFF
    await coordinator.async_run_check()
    state = hass.states.get(UPDATE)
    assert state.state == STATE_ON
    assert state.attributes["installed_version"] == "1234"
    assert state.attributes["latest_version"] == latest

    # The result of the check no longer applies to the new image.
    local["image_id"] = "sha256:5678"
    await coordinator.async_refresh()
    assert hass.states.get(UPDATE).state == STATE_OFF


@pytest.mark.parametrize("latest_digest", [NEW_DIGEST, "sha256:0000000000000001"])
async def test_version_of_the_image(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    client: AsyncMock,
    latest_digest: str,
) -> None:
    """The version and the changelog are known once a check has run."""
    image = container("grafana")
    client.async_get_containers_details.return_value = [image]
    result = {
        "name": "grafana",
        "image_id": "sha256:1234",
        "update_available": False,
        "latest_digest": OLD_DIGEST,
        "current_image_version": "12.3.1",
        "changelog": "https://example.com/releases",
    }
    client.async_check.return_value = [result]
    await setup_entry(hass, entry)
    coordinator = entry.runtime_data
    state = hass.states.get(UPDATE)
    assert state.attributes["installed_version"] == "aaaaaaaaaaaa"
    assert state.attributes["release_url"] is None
    assert hass.states.get(VERSION).state == STATE_UNKNOWN

    await coordinator.async_run_check()
    state = hass.states.get(UPDATE)
    assert state.state == STATE_OFF
    assert state.attributes["installed_version"] == "12.3.1"
    assert state.attributes["latest_version"] == "12.3.1"
    assert state.attributes["release_url"] == "https://example.com/releases"
    assert hass.states.get(VERSION).state == "12.3.1"

    # The version of the newer image is not known, and its digest may look older.
    result |= {"update_available": True, "latest_digest": latest_digest}
    await coordinator.async_run_check()
    state = hass.states.get(UPDATE)
    assert state.state == STATE_ON
    assert state.attributes["installed_version"] == "12.3.1"
    assert state.attributes["latest_version"] == latest_digest[7:19]

    # After the update, the version of the old image no longer applies.
    image |= {"image_id": "sha256:5678", "digest": latest_digest}
    await coordinator.async_refresh()
    state = hass.states.get(UPDATE)
    assert state.state == STATE_OFF
    assert state.attributes["installed_version"] == latest_digest[7:19]


@pytest.mark.parametrize("version", ["main", "latest", ""])
async def test_label_without_a_version(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock, version: str
) -> None:
    """The name of a branch is no version, and a link to a commit no changelog."""
    client.async_check.return_value = [
        {
            "name": "grafana",
            "update_available": False,
            "current_image_version": version,
            "changelog": "https://github.com/a/b/tree/8da42b2348b0/releases",
        }
    ]
    await setup_entry(hass, entry)
    await entry.runtime_data.async_run_check()
    attributes = hass.states.get(UPDATE).attributes
    assert attributes["installed_version"] == "aaaaaaaaaaaa"
    assert hass.states.get(VERSION).state == STATE_UNKNOWN
    assert attributes["release_url"] == "https://github.com/a/b/releases"


async def test_result_of_the_check_survives_a_restart(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    client: AsyncMock,
    hass_storage: dict[str, Any],
) -> None:
    """What the last check found is known without another check."""
    image = container("grafana")
    client.async_get_containers_details.return_value = [image]
    client.async_check.return_value = [
        {
            "name": "grafana",
            "image_id": "sha256:1234",
            "update_available": True,
            "latest_digest": NEW_DIGEST,
            "current_image_version": "12.3.1",
        },
        {"name": "gone", "image_id": "sha256:9", "update_available": False},
    ]
    await setup_entry(hass, entry)
    await entry.runtime_data.async_run_check()
    key = f"{DOMAIN}.{entry.entry_id}"
    assert list(hass_storage[key]["data"]) == ["grafana"]

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(UPDATE)
    assert state.state == STATE_ON
    assert state.attributes["installed_version"] == "12.3.1"
    client.async_check.assert_awaited_once()

    # Updated while Home Assistant was not running.
    image["image_id"] = "sha256:5678"
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(UPDATE).state == STATE_OFF

    await hass.config_entries.async_remove(entry.entry_id)
    assert key not in hass_storage


async def test_current_image_with_another_digest(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """An image can have several digests; Watchtower knows if it is current."""
    client.async_check.return_value = [
        {"name": "grafana", "update_available": False, "latest_digest": NEW_DIGEST}
    ]
    await setup_entry(hass, entry)
    await entry.runtime_data.async_run_check()
    assert hass.states.get(UPDATE).state == STATE_OFF


@pytest.mark.parametrize(
    ("domain", "service", "key"),
    [
        ("button", "press", "check_container"),
        ("button", "press", "check_all"),
        ("button", "press", "update_container"),
        ("button", "press", "update_all"),
        ("update", "install", "container_update"),
    ],
)
async def test_failed_action_is_explained(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    client: AsyncMock,
    domain: str,
    service: str,
    key: str,
) -> None:
    """The user learns why the action failed, not just that it did."""
    await setup_entry(hass, entry)
    await entry.runtime_data.async_run_check()
    error = WatchtowerApiError("another update is already running")
    client.async_check.side_effect = client.async_update.side_effect = error
    with pytest.raises(HomeAssistantError, match="another update is already running"):
        await hass.services.async_call(
            domain,
            service,
            {ATTR_ENTITY_ID: _entity_id(hass, domain, key)},
            blocking=True,
        )
    if domain == "update":
        assert hass.states.get(UPDATE).attributes["in_progress"] is False
