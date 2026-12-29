"""Async client for the Watchtower HTTP API.

This wraps the endpoints exposed by a Watchtower instance running with
`--http-api-update`, `--http-api-metrics` (and friends) enabled:

  GET  /readyz
  GET  /v1/containers/details
  GET  /v1/config
  GET  /v1/status
  POST /v1/check
  POST /v1/update

Note: response bodies are JSON for every endpoint except `/v1/update`,
which returns a plain text body (e.g. "Accepted") when called with
`?async=true`. We handle both.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import aiohttp

from .const import CHECK_TIMEOUT, REQUEST_TIMEOUT, UPDATE_TIMEOUT

_LOGGER = logging.getLogger(__name__)


class WatchtowerApiError(Exception):
    """Generic error talking to the Watchtower HTTP API."""


class WatchtowerAuthError(WatchtowerApiError):
    """Raised when the API token is missing or invalid (HTTP 401)."""


class WatchtowerConnectionError(WatchtowerApiError):
    """Raised when the Watchtower instance cannot be reached at all."""


def _unwrap[T: (dict, list)](payload: Any, key: str, expected: type[T]) -> T:
    """Return one part of an answer.

    Something else than Watchtower may answer, e.g. the login page of a proxy.
    An empty result would then remove the devices of all containers.
    """
    if isinstance(payload, dict) and key in payload:
        value = payload[key]
        if value is None:
            return expected()
        if isinstance(value, expected):
            return value
    raise WatchtowerApiError(f"The answer does not look like Watchtower's ({key})")


class WatchtowerApiClient:
    """Thin async wrapper around the Watchtower HTTP API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        url: str,
        api_token: str,
    ) -> None:
        """Store connection details.

        `session` must already be configured with the desired verify_ssl
        behavior, e.g. via
        homeassistant.helpers.aiohttp_client.async_get_clientsession(hass, verify_ssl=...).
        """
        self._session = session
        self._url = url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {api_token}"}

    async def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        timeout: int = REQUEST_TIMEOUT,
    ) -> Any:
        """Perform a request and return the parsed JSON body (or raw text)."""
        url = f"{self._url}{path}"
        try:
            async with asyncio.timeout(timeout):
                async with self._session.request(
                    method,
                    url,
                    headers=self._headers,
                    params=params,
                    # The session has its own limit of 5 minutes.
                    timeout=aiohttp.ClientTimeout(total=timeout),
                ) as response:
                    if response.status == 401:
                        raise WatchtowerAuthError(
                            f"Watchtower rejected the API token ({path})"
                        )
                    text = await response.text()
                    if response.status >= 400:
                        raise WatchtowerApiError(
                            f"Watchtower returned HTTP {response.status} for "
                            f"{path}: {text}"
                        )
                    try:
                        return await response.json(content_type=None)
                    except (aiohttp.ContentTypeError, ValueError):
                        # e.g. POST /v1/update?async=true just returns "Accepted".
                        return text
        except TimeoutError as err:
            raise WatchtowerConnectionError(
                f"Timed out talking to Watchtower ({path})"
            ) from err
        except aiohttp.ClientError as err:
            raise WatchtowerConnectionError(
                f"Could not reach Watchtower ({path}): {err}"
            ) from err

    async def async_ping(self) -> bool:
        """Return whether the Watchtower HTTP server is ready to serve requests.

        Uses /readyz, which requires no authentication, so it is safe to call
        even before we know the API token is valid.
        """
        url = f"{self._url}/readyz"
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                async with self._session.get(url) as response:
                    return response.status == 200
        except (TimeoutError, aiohttp.ClientError):
            return False

    async def async_get_containers_details(self) -> list[dict[str, Any]]:
        """Return detailed status for every container watched by Watchtower."""
        payload = await self._request("GET", "/v1/containers/details")
        return _unwrap(payload, "containers", list)

    async def async_get_config(self) -> dict[str, Any]:
        """Return Watchtower's active (redacted) configuration."""
        payload = await self._request("GET", "/v1/config")
        return _unwrap(payload, "config", dict)

    async def async_get_status(self) -> dict[str, Any]:
        """Return the summary of the most recently completed scan."""
        payload = await self._request("GET", "/v1/status")
        # HTTP 204 without a body until the first scan completes.
        return _unwrap(payload, "summary", dict) if payload else {}

    async def async_check(
        self, container: str | None = None, image: str | None = None
    ) -> list[dict[str, Any]]:
        """Ask Watchtower to check the registry for available updates.

        Important: the `container` parameter of /v1/check is matched
        literally (exact container name), *unlike* /v1/update where it is a
        Go regular expression. Do not add regex anchors here.
        """
        params: dict[str, Any] = {}
        if container:
            params["container"] = container
        if image:
            params["image"] = image
        payload = await self._request(
            "POST", "/v1/check", params=params, timeout=CHECK_TIMEOUT
        )
        return _unwrap(payload, "containers", list)

    async def async_update(
        self,
        container_pattern: str | None = None,
        image: str | None = None,
    ) -> None:
        """Trigger an asynchronous update, optionally scoped to containers/images.

        `container_pattern` is matched as a Go regular expression by
        Watchtower. Callers that want to target exactly one container must
        pass an anchored pattern (e.g. f"^{re.escape(name)}$") to avoid
        accidentally matching other containers whose name contains the
        target name as a substring. See coordinator.async_trigger_update().
        """
        params: dict[str, Any] = {"async": "true"}
        if container_pattern:
            params["container"] = container_pattern
        if image:
            params["image"] = image
        await self._request("POST", "/v1/update", params=params, timeout=UPDATE_TIMEOUT)
