# Tabulka kontejnerů na dashboardu

[← Watchtower](../README.md) · [English](table.md)

Všechny kontejnery v jedné tabulce: která verze kde běží, co čeká na aktualizaci
a u každého tlačítka na kontrolu a aktualizaci.

![Tabulka kontejnerů](table.cs.png)

Skládá se ze skriptu, který data posbírá, a z karty
[flex-table-card](https://github.com/custom-cards/flex-table-card), která je
ukáže. Nezáleží na tom, jak se entity jmenují a v jakém jsou jazyce.

## Co ukazuje

| Sloupec | Význam |
| --- | --- |
| **Kontejner** | Název a image. Jiný tag než `latest` je oranžový: Watchtower hledá aktualizace jen pod stejným tagem, takže kontejneru s tagem jedné konkrétní verze novější nikdy nenabídne. |
| **Oko** | Watchtower kontejner hlídá (zelená), nebo nehlídá (červená). |
| **Zvonek** | Watchtower aktualizace jen hlásí a neinstaluje je. |
| **Přeškrtnutá šipka** | Watchtower nestahuje nové image. |
| **Stav** | Aktuální (zelená), nebo čeká aktualizace (oranžová). Klepnutím otevřeš detail. |
| **Verze a otisk** | Verze je odkaz na seznam změn, pokud ho Watchtower zná. Pomlčka znamená, že image svou verzi neuvádí. |
| **Mráčky** | Zkontrolovat aktualizaci a aktualizovat. V řádku pro daný kontejner, v záhlaví (modré) pro všechny. Všechny se nejdřív zeptají. |

## Jak ji nastavit

1. Nainstaluj **flex-table-card** z Marketplace / HACS.
2. Oko, zvonek a přeškrtnutá šipka používají diagnostické entity **Sledování
   povoleno**, **Jen sledovat (bez aktualizace)** a **Bez stahování image** každého
   kontejneru. Ve výchozím stavu jsou vypnuté, zapni ty, které chceš vidět. Ostatní
   ukážou pomlčku.
3. V **Nastavení → Automatizace a scény → Skripty** vytvoř nový skript, přepni ho na
   úpravu v YAML, vlož skript níže a ulož ho s ID entity
   `script.tabulka_watchtower`.
4. Na dashboard přidej kartu **Ruční** (Manual) a vlož kartu níže. Pokud má tvůj skript jiné ID
   entity, změň ho v `action:`. Zkontroluj i dvě tlačítka v záhlaví,
   `button.watchtower_zkontrolovat_vse` a `button.watchtower_aktualizovat_vse`,
   u tebe se můžou jmenovat jinak.
5. Jednou stiskni **Zkontrolovat vše**. Verze jsou známé až po kontrole, restart už
   pak přežijí.

### Skript

Jen čte data, nic nemění.

```yaml
alias: Tabulka Watchtower
description: Vrací kontejnery Watchtoweru pro tabulku na dashboardu. Nic nemění.
icon: mdi:docker
mode: parallel
max: 10
fields:
  watchtower:
    name: Watchtower
    description: Jen kontejnery tohoto Watchtoweru. Prázdné = všechny.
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

### Karta

```yaml
type: custom:flex-table-card
title: Kontejnery
grid_options:
  columns: full
action: script.tabulka_watchtower
entities:
  include:
    - update.*
sort_by: Kontejner+
css:
  table: "width: calc(100% - 32px); margin: 0 16px 16px; border-collapse: collapse;"
  th+: "cursor: pointer; padding: 8px; border: 1px solid var(--divider-color);"
  tr td+: "padding: 8px; border: 1px solid var(--divider-color);"
  a: "color: var(--primary-color); text-decoration: none;"
columns:
  # 0
  - name: Kontejner
    data: rows
    modify: >-
      x.name + '<br><small style="color: var(--secondary-text-color)">' +
      x.image.split('/').pop().replace(/:(?!latest$)(.+)$/, ':<b style="color: var(--warning-color)">$1</b>') +
      '</small>'
  # 1
  - name: '<ha-icon icon="mdi:eye-outline" title="Hlídá se"></ha-icon>'
    data: rows
    align: center
    modify: >-
      x.monitored == 'on' ? '<ha-icon icon="mdi:check" style="color: var(--success-color)"></ha-icon>' :
      x.monitored == 'off' ? '<ha-icon icon="mdi:close" style="color: var(--error-color)"></ha-icon>' : '–'
  # 2
  - name: '<ha-icon icon="mdi:bell-outline" title="Jen hlásí"></ha-icon>'
    data: rows
    align: center
    modify: >-
      x.monitor_only == 'on' ? '<ha-icon icon="mdi:check" style="color: var(--warning-color)"></ha-icon>' : '–'
  # 3
  - name: '<ha-icon icon="mdi:download-off-outline" title="Nestahuje"></ha-icon>'
    data: rows
    align: center
    modify: >-
      x.no_pull == 'on' ? '<ha-icon icon="mdi:check" style="color: var(--warning-color)"></ha-icon>' : '–'
  # 4
  - name: '<ha-icon icon="mdi:update" title="Stav"></ha-icon>'
    data: rows
    align: center
    modify: >-
      x.status == 'on' ? '<ha-icon icon="mdi:arrow-up-bold-circle" title="Čeká aktualizace" style="color: var(--warning-color)"></ha-icon>' :
      x.status == 'off' ? '<ha-icon icon="mdi:check-circle" title="Aktuální" style="color: var(--success-color)"></ha-icon>' : '–'
    tap_action:
      action: more-info
      entity: col[8]
  # 5
  - name: Verze a otisk
    data: rows
    modify: >-
      (x.url && x.version ? '<a href="' + x.url + '" target="_blank" rel="noreferrer">' + x.version + '</a>' :
      x.version || '–') + '<br><small style="color: var(--secondary-text-color)">' + x.digest + '</small>'
  # 6
  - name: >-
      <ha-icon icon="mdi:cloud-search-outline" title="Zkontrolovat vše" style="color: var(--primary-color)"
      onclick="event.stopPropagation();
      const e = new Event('hass-action', {bubbles: true, composed: true});
      e.detail = {action: 'tap', config: {tap_action: {action: 'perform-action', perform_action: 'button.press',
      target: {entity_id: 'button.watchtower_zkontrolovat_vse'}, confirmation: {text: 'Zkontrolovat aktualizace všech kontejnerů?'}}}};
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
        text: Zkontrolovat aktualizaci kontejneru col[11]?
  # 7
  - name: >-
      <ha-icon icon="mdi:cloud-download-outline" title="Aktualizovat vše" style="color: var(--primary-color)"
      onclick="event.stopPropagation();
      const e = new Event('hass-action', {bubbles: true, composed: true});
      e.detail = {action: 'tap', config: {tap_action: {action: 'perform-action', perform_action: 'button.press',
      target: {entity_id: 'button.watchtower_aktualizovat_vse'}, confirmation: {text: 'Aktualizovat všechny kontejnery? Ty, které mají nový image, se restartují.'}}}};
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
        text: Aktualizovat kontejner col[11]? Pokud je nový image, restartuje se.
  # 8 až 11 jsou skryté, používají je akce výše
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

## Víc Watchtowerů

Bez nastavení jsou v tabulce kontejnery všech tvých Watchtowerů. Když má mít každý
svou tabulku, přidej do karty ID jeho zařízení:

```yaml
action_data:
  watchtower: 0123456789abcdef0123456789abcdef
```

V záhlaví každé tabulky použij tlačítka **Zkontrolovat vše** a **Aktualizovat vše**
daného Watchtoweru. ID je na konci adresy stránky zařízení **Watchtower**
(`/config/devices/device/<ID>`). Použij zařízení serveru, ne kontejneru.

## Zastavené kontejnery

Watchtower posílá jen běžící kontejnery, pokud nemá nastavené zahrnout i zastavené
(`WATCHTOWER_INCLUDE_STOPPED`). Zastavený kontejner tedy z tabulky zmizí.
