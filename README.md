# Codex Reset Tracker for Home Assistant

Put the community forecast and confirmed Codex reset announcements on a Home Assistant dashboard or use them in automations. [Data: codex-reset.com](https://codex-reset.com/).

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
      - entity: sensor.codex_reset_tracker_last_confirmed_reset
        name: Last confirmed reset (timeline)
      - entity: sensor.codex_reset_tracker_forecast_updated
        name: Forecast updated
```

The chance sensors also have a `confidence` attribute from the provider (when available).

## Data and availability

The integration polls the [public forecast and timeline APIs](https://codex-reset.com/developers/) every **5 minutes** each under normal conditions. Requests are staggered to allow at least one minute between calls to either endpoint and honor `Retry-After`. The timeline's first poll takes place about a minute after setup. Home Assistant does not send your account, quota, or entity data to the provider.

The displayed chances are the source's rounded 24- and 48-hour forecast. Forecast entities become unavailable rather than showing `0%` if the forecast request fails or its timestamp is more than six hours old or five minutes ahead. **Last reported global reset** remains the forecast's `last_reset_at` field.

**Last confirmed reset** is the newest valid `announced_at` timestamp in `/api/timeline` with `group: reset` and `announcement_state: announced`. This uses the same confirmation rule as the provider's ✅ Telegram alert. A rising probability or an unannounced event does not move this sensor. It is `unknown` until there is a matching event, and `unavailable` if a timeline refresh fails. The `event_id` attribute identifies the announcement when the provider supplies it.

For reset alerts, trigger on **Last confirmed reset** and compare the old and new timestamps. Alert only when both are valid and the new one is strictly later. This avoids startup alerts and alerts on older feed entries, but skips resets first detected after an `unknown` or `unavailable` period.

## Development

Use Python 3.14 in a virtual environment. The tests exercise Home Assistant Core with mocked forecast and timeline data and do not call the public API.

```sh
python -m pip install -r requirements_test.txt
ruff check custom_components tests
ruff format --check custom_components tests
python -m pytest tests -q --disable-socket --allow-unix-socket
```

This is an independent community integration, not affiliated with OpenAI, Home Assistant, or codex-reset.com.
