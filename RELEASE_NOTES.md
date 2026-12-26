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
