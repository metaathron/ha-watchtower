"""Tests for the Watchtower API client."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.watchtower.api import (
    WatchtowerApiClient,
    WatchtowerApiError,
    WatchtowerAuthError,
    WatchtowerConnectionError,
)

from .conftest import URL, container


def _client(hass: HomeAssistant) -> WatchtowerApiClient:
    return WatchtowerApiClient(async_get_clientsession(hass), f"{URL}/", "secret")


async def test_containers(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The token is sent and the list is unwrapped."""
    aioclient_mock.get(
        f"{URL}/v1/containers/details", json={"containers": [container("grafana")]}
    )
    assert await _client(hass).async_get_containers_details() == [container("grafana")]
    assert aioclient_mock.mock_calls[0][3] == {"Authorization": "Bearer secret"}


async def test_update_accepts_plain_text(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """/v1/update answers with text instead of JSON."""
    aioclient_mock.post(f"{URL}/v1/update", text="Accepted")
    await _client(hass).async_update(container_pattern="^grafana$")
    assert dict(aioclient_mock.mock_calls[0][1].query) == {
        "async": "true",
        "container": "^grafana$",
    }


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        ({"status": 401}, WatchtowerAuthError),
        ({"status": 500, "text": "boom"}, WatchtowerApiError),
        ({"exc": aiohttp.ClientError("boom")}, WatchtowerConnectionError),
        ({"exc": TimeoutError()}, WatchtowerConnectionError),
    ],
)
async def test_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    response: dict,
    expected: type[Exception],
) -> None:
    """Failures are told apart, so the config flow can explain them."""
    aioclient_mock.get(f"{URL}/v1/config", **response)
    with pytest.raises(WatchtowerApiError) as err:
        await _client(hass).async_get_config()
    assert type(err.value) is expected


@pytest.mark.parametrize(
    ("response", "ready"),
    [
        ({"status": 200}, True),
        ({"status": 503}, False),
        ({"exc": TimeoutError()}, False),
    ],
)
async def test_ping(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    response: dict,
    ready: bool,
) -> None:
    """The readiness check never raises."""
    aioclient_mock.get(f"{URL}/readyz", **response)
    assert await _client(hass).async_ping() is ready


@pytest.mark.parametrize("text", ["<html>Log in</html>", "[]", "{}", ""])
@pytest.mark.parametrize(
    ("method", "path", "call"),
    [
        ("get", "/v1/containers/details", "async_get_containers_details"),
        ("get", "/v1/config", "async_get_config"),
        ("post", "/v1/check", "async_check"),
    ],
)
async def test_unexpected_answer(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    method: str,
    path: str,
    call: str,
    text: str,
) -> None:
    """The login page of a proxy is an error, not an empty list."""
    aioclient_mock.request(method, f"{URL}{path}", text=text)
    with pytest.raises(WatchtowerApiError):
        await getattr(_client(hass), call)()


async def test_nothing_to_report(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """No containers and no finished scan are valid answers."""
    aioclient_mock.get(f"{URL}/v1/containers/details", json={"containers": None})
    aioclient_mock.get(f"{URL}/v1/status", status=204)
    assert await _client(hass).async_get_containers_details() == []
    assert await _client(hass).async_get_status() == {}


@pytest.mark.parametrize(
    ("call", "minimum", "maximum"),
    [
        ("async_get_config", 1, 60),
        # The limits of Watchtower are 5 and 10 minutes.
        ("async_check", 300, 400),
        ("async_update", 600, 700),
    ],
)
async def test_timeouts(call: str, minimum: int, maximum: int) -> None:
    """Checks and updates get the time Watchtower allows them."""
    session = MagicMock()
    session.request.side_effect = TimeoutError
    with (
        patch(
            "custom_components.watchtower.api.asyncio.timeout", wraps=asyncio.timeout
        ) as timeout,
        pytest.raises(WatchtowerConnectionError),
    ):
        await getattr(WatchtowerApiClient(session, URL, "secret"), call)()
    assert minimum < timeout.call_args.args[0] < maximum
    assert minimum < session.request.call_args.kwargs["timeout"].total < maximum
