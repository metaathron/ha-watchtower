"""Tests for the listener of the event stream."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import aiohttp
from aiohttp import web
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.watchtower.const import CONF_EVENTS_TOKEN
from custom_components.watchtower.events import WatchtowerEvent, WatchtowerEventListener

from .conftest import setup_entry

EVENT = b"event: scan_started\ndata: {}\n\n"


async def test_dead_connection_is_noticed(
    hass: HomeAssistant, entry: MockConfigEntry, socket_enabled: None
) -> None:
    """The listener reconnects when even the keep-alive comments stop."""
    release = asyncio.Event()

    async def events(request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse()
        await response.prepare(request)
        await response.write(EVENT)
        await release.wait()
        return response

    app = web.Application()
    app.router.add_get("/v1/events", events)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    received: list[str] = []
    failed = asyncio.Event()

    async def on_status(status: str, error: str | None = None) -> None:
        if status == "error":
            failed.set()

    async with aiohttp.ClientSession() as session:
        listener = WatchtowerEventListener(
            session,
            f"http://127.0.0.1:{port}",
            "secret",
            on_event=lambda event: received.append(event.event_type),
            on_status_change=on_status,
        )
        with patch("custom_components.watchtower.events._SILENCE_TIMEOUT", 0.1):
            listener.start(hass, entry)
            try:
                async with asyncio.timeout(3):
                    await failed.wait()
            finally:
                await listener.stop()
                release.set()
                await runner.cleanup()
    assert received == ["scan_started"]


async def test_lost_stream_ends_the_activity(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """Scanning does not stay on when its end cannot arrive."""
    await setup_entry(hass, entry)
    coordinator = entry.runtime_data
    await coordinator.async_record_event_status("connected")
    await coordinator.async_record_event(WatchtowerEvent("scan_started", "{}"))
    assert hass.states.get("binary_sensor.watchtower_scanning").state == STATE_ON
    await coordinator.async_record_event_status("error", "closed")
    assert hass.states.get("binary_sensor.watchtower_scanning").state == STATE_OFF


async def test_listener_ends_with_the_entry(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """Home Assistant knows about the listener and stops it on unload."""

    def listeners() -> list[asyncio.Task]:
        return [
            task for task in asyncio.all_tasks() if "event listener" in task.get_name()
        ]

    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_EVENTS_TOKEN: "secret"}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert len(listeners()) == 1
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not listeners()
