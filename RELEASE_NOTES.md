## v1.3.0

### New

- Update entities show the version of the image instead of its digest when the image has the OCI version label and a check has run.
- Every container has a sensor with the version of its image.
- Update entities link to the changelog when Watchtower knows it.
- The result of the last check is kept over a restart of Home Assistant.

### Fixes

- An available update can no longer be hidden because its digest looks like an older version.

## v1.2.1

### Fixes

- Home Assistant keeps track of the event listener and always stops it when the integration is unloaded or Home Assistant shuts down.

## v1.2.0

### Fixes

- Data is read on time and the **Connectivity** sensor reports an outage even while the event stream keeps reconnecting.
- An installation ends when Watchtower finishes it instead of always showing progress for 5 minutes. It works without the events token too.
- The **Updating** sensor works. It is on during updates started from Home Assistant; Watchtower does not tell its own updates apart from checks.
- The **Scanning** sensor turns off after a failed scan and when the event stream is lost.
- Devices of containers are no longer removed when something else than Watchtower answers, such as the login page of a proxy.
- A failed check, for example because of a rate limit of the registry, no longer hides an update found before.
- Updates of containers built from Git or locally are shown.
- An image with several digests is no longer reported as outdated when Watchtower says it is current.
- Checks and updates may take as long as Watchtower allows them, instead of 30 seconds.
- A dead connection to the event stream is noticed within a minute.
- After a change of the URL in **Reconfigure**, the entry is recognized by the new one.
- Changes of the settings reload the integration only once, without a warning in the log.

### Changed

- When an action fails, Home Assistant shows the reason.

## v1.1.0

### New

- When Watchtower refuses the API token, Home Assistant asks for a new one.
- Diagnostics can be downloaded from the page of the integration. Names of containers, addresses and tokens are hidden.

### Fixed

- The **Connectivity** sensor turns off during an outage instead of becoming unavailable.
- Icons have the sizes Home Assistant asks for, including a high resolution version.

### Changed

- The token fields hide the tokens; the eye icon shows them.
- Added the category shown in the Home Assistant Marketplace.
- **Requires Home Assistant 2026.8 or newer.** Container devices are now linked to the Watchtower device in the way Home Assistant requires from 2027.8 on.
- Releases now include `watchtower.zip`, which HACS installs.

### Development

- The installation steps in the README are hidden in the Home Assistant Marketplace.
- Tightened the permissions of the GitHub workflows, pinned the actions they use and added a security policy.
- Added tests, linting and Dependabot.

## v1.0.1

Config flow repair

## v1.0.0

Initial release
