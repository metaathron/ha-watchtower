# Table of containers on a dashboard

[← Watchtower](../README.md) · [Česky](table.cs.md)

All containers in one table: what runs in which version, what waits for an
update, and buttons to check or update each of them.

![Table of containers](table.png)

It is made of a script, which collects the data, and of the
[flex-table-card](https://github.com/custom-cards/flex-table-card), which shows
them. It works with any names and languages of the entities.

## What it shows

| Column | Meaning |
| --- | --- |
| **Container** | Name and image. A tag other than `latest` is orange: Watchtower only looks for updates under the same tag, so a container with the tag of one exact version is never offered a newer one. |
| **Eye** | Monitored by Watchtower (green), or not (red). |
| **Bell** | Watchtower only reports updates and does not install them. |
| **Crossed-out arrow** | Watchtower does not pull new images. |
| **Status** | Up to date (green), or an update is available (orange). Click it for details. |
| **Version and digest** | The version links to the changelog if Watchtower knows it. A dash means that the image does not tell its version. |
| **Clouds** | Check for an update, and update. In a row for that container, in the header (blue) for all of them. All of them ask first. |

## How to set it up

1. Install **flex-table-card** from the Marketplace / HACS.
2. The eye, the bell and the crossed-out arrow use the diagnostic entities
   **Monitoring enabled**, **Monitor only** and **No pull** of each container.
   They are disabled by default; enable those you want to see. The others show a
   dash.
3. Create a new script in **Settings → Automations & scenes → Scripts**, switch it
   to **Edit in YAML**, paste the script below and save it with the entity ID
   `script.watchtower_table`.
4. Add a **Manual** card to a dashboard and paste the card below. If your script
   has another entity ID, change it in `action:`. Check also the two buttons in
   the header, `button.watchtower_check_all` and `button.watchtower_update_all`:
   yours may be named differently.
5. Press **Check all** once. The versions are only known after a check; then they
   are kept over a restart.

### Script

It only reads data and changes nothing.

```yaml
alias: Watchtower table
description: Returns the containers of Watchtower for the table on the dashboard. Changes nothing.
icon: mdi:docker
mode: parallel
max: 10
fields:
  watchtower:
    name: Watchtower
    description: Only the containers of this Watchtower. Empty = all.
    selector:
      device:
        filter:
          - integration: watchtower
sequence:
  - variables:
      rows: >-
        {% set ns = namespace(rows=[]) %}
        {% for e in integration_entities('watchtower') | select('match', 'update[.]') | sort %}
          {% set dev = device_id(e) %}
          {% if not watchtower | default('') or device_attr(dev, 'via_device_id') == watchtower %}
            {% set by = namespace(icon={}) %}
            {% for x in device_entities(dev) if state_attr(x, 'icon') %}
              {% set by.icon = dict(by.icon, **{state_attr(x, 'icon'): x}) %}
            {% endfor %}
            {% set digest = ((state_attr(e, 'digest') or '') | string).split(':') | last | truncate(12, true, '') %}
            {% set version = state_attr(e, 'installed_version') or '' %}
            {% set ns.rows = ns.rows + [{
              'name': device_attr(dev, 'name_by_user') or device_attr(dev, 'name'),
              'image': state_attr(e, 'image') or '',
              'status': states(e),
              'version': '' if version == digest else version,
              'digest': digest,
              'url': state_attr(e, 'release_url') or '',
              'monitored': states(by.icon.get('mdi:eye-check-outline', '')),
              'monitor_only': states(by.icon.get('mdi:eye-outline', '')),
              'no_pull': states(by.icon.get('mdi:cloud-off-outline', '')),
              'update': e,
              'check_button': by.icon.get('mdi:cloud-search-outline', ''),
              'update_button': by.icon.get('mdi:cloud-download-outline', '')
            }] %}
          {% endif %}
        {% endfor %}
        {{ ns.rows }}
  - variables:
      result:
        watchtower:
          rows: "{{ rows }}"
  - stop: Done
    response_variable: result
```

### Card

```yaml
type: custom:flex-table-card
title: Containers
grid_options:
  columns: full
action: script.watchtower_table
entities:
  include:
    - update.*
sort_by: Container+
css:
  table: "width: calc(100% - 32px); margin: 0 16px 16px; border-collapse: collapse;"
  th+: "cursor: pointer; padding: 8px; border: 1px solid var(--divider-color);"
  tr td+: "padding: 8px; border: 1px solid var(--divider-color);"
  a: "color: var(--primary-color); text-decoration: none;"
columns:
  # 0
  - name: Container
    data: rows
    modify: >-
      x.name + '<br><small style="color: var(--secondary-text-color)">' +
      x.image.split('/').pop().replace(/:(?!latest$)(.+)$/, ':<b style="color: var(--warning-color)">$1</b>') +
      '</small>'
  # 1
  - name: '<ha-icon icon="mdi:eye-outline" title="Monitored"></ha-icon>'
    data: rows
    align: center
    modify: >-
      x.monitored == 'on' ? '<ha-icon icon="mdi:check" style="color: var(--success-color)"></ha-icon>' :
      x.monitored == 'off' ? '<ha-icon icon="mdi:close" style="color: var(--error-color)"></ha-icon>' : '–'
  # 2
  - name: '<ha-icon icon="mdi:bell-outline" title="Only reports"></ha-icon>'
    data: rows
    align: center
    modify: >-
      x.monitor_only == 'on' ? '<ha-icon icon="mdi:check" style="color: var(--warning-color)"></ha-icon>' : '–'
  # 3
  - name: '<ha-icon icon="mdi:download-off-outline" title="Doesn''t pull"></ha-icon>'
    data: rows
    align: center
    modify: >-
      x.no_pull == 'on' ? '<ha-icon icon="mdi:check" style="color: var(--warning-color)"></ha-icon>' : '–'
  # 4
  - name: '<ha-icon icon="mdi:update" title="Status"></ha-icon>'
    data: rows
    align: center
    modify: >-
      x.status == 'on' ? '<ha-icon icon="mdi:arrow-up-bold-circle" title="Update available" style="color: var(--warning-color)"></ha-icon>' :
      x.status == 'off' ? '<ha-icon icon="mdi:check-circle" title="Up to date" style="color: var(--success-color)"></ha-icon>' : '–'
    tap_action:
      action: more-info
      entity: col[8]
  # 5
  - name: Version and digest
    data: rows
    modify: >-
      (x.url && x.version ? '<a href="' + x.url + '" target="_blank" rel="noreferrer">' + x.version + '</a>' :
      x.version || '–') + '<br><small style="color: var(--secondary-text-color)">' + x.digest + '</small>'
  # 6
  - name: >-
      <ha-icon icon="mdi:cloud-search-outline" title="Check all" style="color: var(--primary-color)"
      onclick="event.stopPropagation();
      const e = new Event('hass-action', {bubbles: true, composed: true});
      e.detail = {action: 'tap', config: {tap_action: {action: 'perform-action', perform_action: 'button.press',
      target: {entity_id: 'button.watchtower_check_all'}, confirmation: {text: 'Check all containers for updates?'}}}};
      this.dispatchEvent(e)"></ha-icon>
    data: rows
    align: center
    modify: '''<ha-icon icon="mdi:cloud-search-outline"></ha-icon>'''
    tap_action:
      action: perform-action
      perform_action: button.press
      data: {}
      target:
        entity_id: col[9]
      confirmation:
        text: Check col[11] for an update?
  # 7
  - name: >-
      <ha-icon icon="mdi:cloud-download-outline" title="Update all" style="color: var(--primary-color)"
      onclick="event.stopPropagation();
      const e = new Event('hass-action', {bubbles: true, composed: true});
      e.detail = {action: 'tap', config: {tap_action: {action: 'perform-action', perform_action: 'button.press',
      target: {entity_id: 'button.watchtower_update_all'}, confirmation: {text: 'Update all containers? Those with a newer image restart.'}}}};
      this.dispatchEvent(e)"></ha-icon>
    data: rows
    align: center
    modify: '''<ha-icon icon="mdi:cloud-download-outline"></ha-icon>'''
    tap_action:
      action: perform-action
      perform_action: button.press
      data: {}
      target:
        entity_id: col[10]
      confirmation:
        text: Update col[11]? If there is a newer image, the container restarts.
  # 8 to 11 are hidden, the actions above use them
  - name: update
    data: rows
    hidden: true
    modify: x.update
  - name: check_button
    data: rows
    hidden: true
    modify: x.check_button
  - name: update_button
    data: rows
    hidden: true
    modify: x.update_button
  - name: name
    data: rows
    hidden: true
    modify: x.name
```

## More Watchtowers

Without a setting, the table has the containers of all your Watchtowers. To give
each of them its own table, add the ID of its device to the card:

```yaml
action_data:
  watchtower: 0123456789abcdef0123456789abcdef
```

In the header of each table, use the **Check all** and **Update all** buttons of
that Watchtower. The ID is at the end of the address of the **Watchtower** device page
(`/config/devices/device/<ID>`). Use the device of the server, not of a container.

## Stopped containers

Watchtower only lists running containers unless it is set to include stopped ones
(`WATCHTOWER_INCLUDE_STOPPED`), so a stopped container disappears from the table.
