"""Constants for the Watchtower integration."""

from __future__ import annotations

DOMAIN = "watchtower"

# Config entry `data` keys: connection settings, editable later via the
# "Reconfigure" flow (Settings > Devices & services > Configure).
CONF_URL = "url"
CONF_API_TOKEN = "api_token"
CONF_VERIFY_SSL = "verify_ssl"
# Optional, separate token for /v1/events (Server-Sent Events). Used to drive
# the Scanning/Updating sensors and to refresh data promptly on scan/update
# completion; safe to leave unset (those features just stay idle).
CONF_EVENTS_TOKEN = "events_token"

# Config entry `options` keys: behavior settings, editable anytime via the
# options flow without touching the connection settings above.
CONF_DATA_POLL_INTERVAL = "data_poll_interval"
CONF_AUTO_CHECK_ENABLED = "auto_check_enabled"
# Stored/displayed in *minutes* (data poll interval stays in seconds, since
# it's a much cheaper, more frequent operation).
CONF_AUTO_CHECK_INTERVAL = "auto_check_interval"

DEFAULT_VERIFY_SSL = True
DEFAULT_DATA_POLL_INTERVAL = 60  # seconds, cheap read-only polling
DEFAULT_AUTO_CHECK_ENABLED = False
DEFAULT_AUTO_CHECK_INTERVAL_MINUTES = 360  # 6 hours, registry checks are more expensive

# Lower bounds to avoid hammering Watchtower / upstream image registries.
MIN_DATA_POLL_INTERVAL = 15  # seconds
MIN_AUTO_CHECK_INTERVAL_MINUTES = 5

REQUEST_TIMEOUT = 30  # seconds, HTTP request timeout for regular API calls
# A check answers after all registries did; Watchtower itself allows 5 minutes.
CHECK_TIMEOUT = 310  # seconds
# An update of one container waits for a running update to finish before it is
# accepted; Watchtower itself allows 10 minutes.
UPDATE_TIMEOUT = 610  # seconds

# Identifier suffix for the synthetic device that represents the Watchtower
# instance itself, as opposed to one of the containers it monitors. Container
# device identifiers are prefixed differently (see entity.container_unique_id)
# precisely so a container named e.g. "server" can never collide with this.
SERVER_DEVICE_ID = "server"

MANUFACTURER = "Watchtower"

# How long an update entity waits for the end of its update before giving up
# and clearing its own `in_progress` flag anyway (e.g. the update failed and
# the event stream isn't configured).
UPDATE_FINISHED_TIMEOUT = 300  # seconds


def signal_scan_finished(entry_id: str) -> str:
    """Dispatcher signal fired when Watchtower finishes a check or an update.

    The scan_completed/scan_failed SSE events aren't scoped to a specific
    container, so this can't target one entity - every update entity currently
    showing `in_progress` listens for this same signal and clears its own flag
    when it fires. See update.py.
    """
    return f"{DOMAIN}_scan_finished_{entry_id}"
