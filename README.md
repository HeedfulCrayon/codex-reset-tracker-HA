# Codex Reset Tracker for Home Assistant

Put the community forecast for **unscheduled global Codex quota resets** on a Home Assistant dashboard or use it in an automation. [Data: codex-reset.com](https://codex-reset.com/).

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
      - entity: sensor.codex_reset_tracker_forecast_updated
        name: Forecast updated
```

The chance sensors also have a `confidence` attribute from the provider (when available).

## Data and availability

The integration polls the [documented public forecast API](https://codex-reset.com/developers/) every 15 minutes under normal conditions and respects rate limits. Home Assistant sends an anonymous request to `codex-reset.com`; it does not send your account, quota or Home Assistant entity data. The displayed chances come directly from the source's rounded 24-hour and 48-hour forecast, not from a model this integration runs. If a refresh fails, or the forecast timestamp is more than six hours old or more than five minutes ahead, forecast entities become unavailable rather than reporting `0%`. This check runs on each provider response.

A high forecast isn't proof a reset happened. If you want an alert when the source reports a reset, trigger on a change to **Last reported global reset** and ignore transitions to or from `unknown` and `unavailable`. That avoids alerts at startup or after an outage, but also means the automation won't alert on a reset first seen when recovering from an outage.

## Development

Use Python 3.14 in a virtual environment. The tests exercise Home Assistant Core with mocked forecast data and do not call the public API.

```sh
python -m pip install -r requirements_test.txt
ruff check custom_components tests
ruff format --check custom_components tests
python -m pytest tests -q --disable-socket --allow-unix-socket
```

This is an independent community integration, not affiliated with OpenAI, Home Assistant, or codex-reset.com.
