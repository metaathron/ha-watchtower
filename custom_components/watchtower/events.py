"""Minimal Server-Sent Events (SSE) listener for Watchtower's /v1/events.

Watchtower's documentation describes events shaped roughly like:

    event: scan_completed
    data: {"type":"scan_completed","timestamp":"2025-01-20T11:30:45Z","data":{"scanned":8,"updated":0}}

As of writing, this integration's author hasn't been able to observe real
traffic on this endpoint (it may need a specific Watchtower version/flag, or
an in-flight scan to actually emit anything) - only the documented example
above is confirmed. This listener is therefore intentionally permissive: it
captures whatever it receives (event name, raw data, best-effort JSON parse)
and hands it to a callback so a debug sensor can display it. Nothing else in
the integration currently depends on this data; treat it as diagnostic only.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import contextlib
import json
import logging
import time
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

# Backoff between reconnect attempts, in seconds.
_MIN_RECONNECT_DELAY = 5
_MAX_RECONNECT_DELAY = 60
# Watchtower sends a comment every 15 seconds, so a longer silence means that
# the connection is dead, e.g. because the server lost power.
_SILENCE_TIMEOUT = 60


class WatchtowerEvent:
    """A single parsed (or unparsed) SSE event."""

    def __init__(self, event_type: str, raw_data: str) -> None:
        self.event_type = event_type
        self.raw_data = raw_data
        self.data: Any = None
        try:
            self.data = json.loads(raw_data) if raw_data else None
        except ValueError:
            # Not JSON - keep raw_data around, data stays None.
            self.data = None


class WatchtowerEventListener:
    """Connects to /v1/events and forwards every event to a callback.

    Automatically reconnects (with backoff) if the connection drops, since
    long-lived SSE streams over a home network are expected to occasionally
    hiccup.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        url: str,
        events_token: str,
        on_event: Callable[[WatchtowerEvent], Awaitable[None] | None],
        on_status_change: (
            Callable[[str, str | None], Awaitable[None] | None] | None
        ) = None,
    ) -> None:
        self._session = session
        self._url = f"{url.rstrip('/')}/v1/events"
        self._headers = {"Authorization": f"Bearer {events_token}"}
        self._on_event = on_event
        self._on_status_change = on_status_change
        self._task: asyncio.Task | None = None
        self._stopped = False

    def start(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Start listening in the background, until the entry is unloaded."""
        self._stopped = False
        self._task = entry.async_create_background_task(
            hass, self._run(), "watchtower event listener"
        )

    async def stop(self) -> None:
        """Stop listening and wait for the background task to exit."""
        self._stopped = True
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _set_status(self, status: str, error: str | None = None) -> None:
        if self._on_status_change is None:
            return
        result = self._on_status_change(status, error)
        if asyncio.iscoroutine(result):
            await result

    async def _emit(self, event: WatchtowerEvent) -> None:
        result = self._on_event(event)
        if asyncio.iscoroutine(result):
            await result

    async def _run(self) -> None:
        delay = _MIN_RECONNECT_DELAY
        attempt = 0
        while not self._stopped:
            attempt += 1
            connected_at: float | None = None
            try:
                await self._set_status("connecting")
                timeout = aiohttp.ClientTimeout(
                    total=None, sock_connect=30, sock_read=_SILENCE_TIMEOUT
                )
                async with self._session.get(
                    self._url, headers=self._headers, timeout=timeout
                ) as response:
                    if response.status != 200:
                        text = await response.text()
                        await self._set_status(
                            "error", f"HTTP {response.status}: {text[:200]}"
                        )
                        raise aiohttp.ClientError(f"HTTP {response.status}")

                    connected_at = time.monotonic()
                    await self._set_status("connected")
                    delay = _MIN_RECONNECT_DELAY
                    event_type: str | None = None
                    data_lines: list[str] = []

                    async for raw_line in response.content:
                        if self._stopped:
                            break
                        line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                        if line == "":
                            # Blank line = end of one event.
                            if data_lines:
                                await self._emit(
                                    WatchtowerEvent(
                                        event_type or "message", "\n".join(data_lines)
                                    )
                                )
                            event_type = None
                            data_lines = []
                            continue
                        if line.startswith(":"):
                            continue  # comment / keep-alive
                        if line.startswith("event:"):
                            event_type = line[len("event:") :].strip()
                        elif line.startswith("data:"):
                            data_lines.append(line[len("data:") :].strip())

                    # Reaching here (no exception) means the server closed
                    # the stream (EOF) - aiohttp doesn't raise for a clean
                    # close, it just ends iteration. Report how long the
                    # connection actually lasted, since that's the key clue:
                    # near-instant closes usually mean the server isn't
                    # holding the response open as a real stream (e.g. no
                    # flush after each write, or a proxy buffering/closing
                    # it), while closes after tens of seconds look more like
                    # an idle timeout somewhere in between.
                    if not self._stopped:
                        duration = time.monotonic() - connected_at
                        await self._set_status(
                            "reconnecting",
                            f"Watchtower closed the stream after {duration:.1f}s "
                            f"(reconnect attempt {attempt})",
                        )
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001 - always try to reconnect
                detail = str(err) or err.__class__.__name__
                if connected_at is not None:
                    duration = time.monotonic() - connected_at
                    detail = f"{detail} (connected for {duration:.1f}s)"
                await self._set_status("error", f"{detail} (attempt {attempt})")
                _LOGGER.debug("Watchtower events stream error: %s", err)

            if self._stopped:
                break
            await asyncio.sleep(delay)
            delay = min(delay * 2, _MAX_RECONNECT_DELAY)
