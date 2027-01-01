# Codex Reset Tracker for Home Assistant

Put the community forecast and advance Watches for unscheduled global Codex quota resets on a Home Assistant dashboard or use them in automations. [Data: codex-reset.com](https://codex-reset.com/).

This integration does **not** read your OpenAI account, tell you how much quota you have left, or predict your regular 5-hour/weekly refill. It reports the provider's global-only forecast, not the website's separate combined forecast for global resets or new banked resets. These are estimates, not a reset schedule or a promise that your account will receive one.

## Install

**HACS:** After the integration is on the repository's default branch, add `HeedfulCrayon/codex-reset-tracker-HA` as a [custom repository](https://www.hacs.xyz/docs/faq/custom_repositories/) with category **Integration** and download it.

**Manual:** Copy `custom_components/codex_reset_tracker` from this repository into `<config>/custom_components/` on your Home Assistant host.

Restart Home Assistant, then open **Settings → Devices & services → Add integration → Codex Reset Tracker**. No OpenAI account or API key is required.

This MVP was tested with Home Assistant Core **2026.10.4**.

## Dashboard

Add these cards to a dashboard view. If Home Assistant assigned different entity IDs, select the matching entities in the dashboard editor.

```yaml
type: vertical-stack
cards:
  - type: markdown
    title: Codex Reset Tracker
    content: >-
      Community forecast for unscheduled global quota resets, not your
      account's regular refill. [Data: codex-reset.com](https://codex-reset.com/)
  - type: entities
    show_header_toggle: false
    entities:
      - entity: sensor.codex_reset_tracker_global_reset_chance_24h
        name: Chance in the next 24 hours
      - entity: sensor.codex_reset_tracker_global_reset_chance_48h
        name: Chance in the next 48 hours
      - entity: sensor.codex_reset_tracker_last_reported_global_reset
        name: Last reported global reset
      - entity: sensor.codex_reset_tracker_reset_watch
        name: Reset Watch
      - entity: sensor.codex_reset_tracker_forecast_updated
        name: Forecast updated
  - type: conditional
    conditions:
      - condition: state
        entity: sensor.codex_reset_tracker_reset_watch
        state: active_window
    card:
      type: markdown
      title: Announced reset window
      content: >-
        {% set watch = 'sensor.codex_reset_tracker_reset_watch' %}
        {% set start = as_datetime(state_attr(watch, 'window_start'), default=none) %}
        {% set end = as_datetime(state_attr(watch, 'window_end'), default=none) %}
        {% set target = as_datetime(state_attr(watch, 'target_at'), default=none) %}
        {% if start and end %}
        {{ as_local(start).strftime('%b %d, %H:%M %Z') }} –
        {{ as_local(end).strftime('%b %d, %H:%M %Z') }}.
        {% if target %} Announced target: {{ as_local(target).strftime('%b %d, %H:%M %Z') }}. {% endif %}
        This is a Watch, not a guaranteed reset time.
        {% endif %}
```

The chance sensors also have a `confidence` attribute from the provider (when available).

## Data and availability

The integration polls the [public forecast API](https://codex-reset.com/developers/) every **5 minutes** under normal conditions and honors `Retry-After`. The Reset Watch uses the same request; it doesn't require polling a second endpoint. Home Assistant does not send your account, quota, or entity data to the provider.

The displayed chances are the source's rounded 24- and 48-hour forecast. Sensors become unavailable if the forecast request fails or its timestamp is more than six hours old or five minutes ahead. **Last reported global reset** remains the forecast's `last_reset_at`: a reset that has already occurred, not the next one.

**Reset Watch** uses the provider's active Watch and the timing in its [latest alert](https://codex-reset.com/openapi.json). High forecast odds alone do not open a Watch. It has three states:

- `active_window` — an active Watch with `window_start` and `window_end` as UTC timestamps, plus `target_at` if the provider supplies a valid target within that window. The sensor clears the window when it ends, without an extra API request.
- `active_no_time` — an active Watch with no usable time window.
- `no_active_watch` — no current Watch, including when one expires, is superseded by a reset, or the provider says the reset is already done but hasn't verified it yet.

A Watch is advance notice, not a scheduled or guaranteed reset. For an alert that a reset actually happened, use **Last reported global reset** and check that it moved forward.

## Development

Use Python 3.14 in a virtual environment. The tests exercise Home Assistant Core with mocked forecast data and do not call the public API.

```sh
python -m pip install -r requirements_test.txt
ruff check custom_components tests
ruff format --check custom_components tests
python -m pytest tests -q --disable-socket --allow-unix-socket
```

This is an independent community integration, not affiliated with OpenAI, Home Assistant, or codex-reset.com.
