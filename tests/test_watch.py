"""Reset Watch state and timing through Home Assistant."""

from datetime import UTC, datetime, timedelta

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

URL = "https://codex-reset.com/api/forecast"
WATCH = "sensor.codex_reset_tracker_reset_watch"
LAST_RESET = "sensor.codex_reset_tracker_last_reported_global_reset"
CHANCE = "sensor.codex_reset_tracker_global_reset_chance_24h"


def forecast(*, alert=None, signal=True, chance=99):
    return {
        "probabilities": {"rounded_24h": chance, "rounded_48h": 100},
        "updated_at": datetime.now(UTC).isoformat(),
        "last_reset_at": "2026-01-01T01:00:00Z",
        "official_signal": {} if signal else None,
        "latest_alert": alert,
    }


def watch(window=None, **fields):
    return {"kind": "watch", "state": "active", "window": window, **fields}


async def setup(hass, aioclient_mock, payload):
    aioclient_mock.get(URL, json=payload)
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(WATCH) is not None, "Reset Watch entity was not added"
    return entry


async def test_active_watch_exposes_the_announced_window(
    hass, enable_custom_integrations, aioclient_mock
):
    start = datetime.now(UTC) + timedelta(hours=1)
    end = start + timedelta(hours=2)
    target = start + timedelta(hours=1)
    await setup(
        hass,
        aioclient_mock,
        forecast(
            alert=watch(
                {
                    "start_at": start.isoformat(),
                    "end_at": end.isoformat(),
                    "target_at": target.isoformat(),
                }
            )
        ),
    )
    state = hass.states.get(WATCH)
    assert state.state == "active_window"
    assert state.attributes["window_start"] == start.isoformat()
    assert state.attributes["window_end"] == end.isoformat()
    assert state.attributes["target_at"] == target.isoformat()
    assert state.attributes["attribution"] == "Data: codex-reset.com"
    assert state.attributes["source_url"] == URL
    assert hass.states.get(LAST_RESET).state == "2026-01-01T01:00:00+00:00"
    assert hass.states.get(CHANCE).state == "99"
    assert len(aioclient_mock.mock_calls) == 1


@pytest.mark.parametrize(
    ("alert", "signal", "expected"),
    [
        (None, False, "no_active_watch"),
        ({"kind": "reset", "state": "confirmed"}, False, "no_active_watch"),
        ({"kind": "reset", "state": "confirmed"}, True, "no_active_watch"),
        ({"kind": "watch", "state": "expired"}, True, "no_active_watch"),
        (watch(), False, "no_active_watch"),
        (watch(), True, "active_no_time"),
        (watch(pending="on_its_way"), True, "active_no_time"),
        (watch(pending="done"), True, "no_active_watch"),
        (
            watch({"start_at": "invalid", "target_at": "not a date"}),
            True,
            "active_no_time",
        ),
    ],
)
async def test_watch_state_does_not_depend_on_forecast_probability(
    hass, enable_custom_integrations, aioclient_mock, alert, signal, expected
):
    await setup(hass, aioclient_mock, forecast(alert=alert, signal=signal))
    state = hass.states.get(WATCH)
    assert state.state == expected
    assert not {"window_start", "window_end", "target_at"}.intersection(
        state.attributes
    )
    assert hass.states.get(CHANCE).state == "99"


async def test_window_expires_without_an_extra_provider_call(
    hass, enable_custom_integrations, aioclient_mock, monkeypatch
):
    from custom_components.codex_reset_tracker import sensor

    end = datetime.now(UTC) + timedelta(minutes=2)
    await setup(
        hass,
        aioclient_mock,
        forecast(
            alert=watch(
                {
                    "start_at": (end - timedelta(minutes=1)).isoformat(),
                    "end_at": end.isoformat(),
                    "target_at": (end + timedelta(days=1)).isoformat(),
                }
            )
        ),
    )
    state = hass.states.get(WATCH)
    assert state.state == "active_window"
    assert "target_at" not in state.attributes

    # Fire the local expiry callback before reaching the five-minute poll.
    after_end = end + timedelta(seconds=1)
    monkeypatch.setattr(sensor, "utcnow", lambda: after_end, raising=False)
    async_fire_time_changed(hass, after_end)
    await hass.async_block_till_done()
    state = hass.states.get(WATCH)
    assert state.state == "no_active_watch"
    assert "window_end" not in state.attributes
    assert len(aioclient_mock.mock_calls) == 1


async def test_new_alert_replaces_old_window(
    hass, enable_custom_integrations, aioclient_mock
):
    start = datetime.now(UTC) + timedelta(hours=1)
    entry = await setup(
        hass,
        aioclient_mock,
        forecast(
            alert=watch(
                {
                    "start_at": start.isoformat(),
                    "end_at": (start + timedelta(hours=1)).isoformat(),
                }
            )
        ),
    )
    assert hass.states.get(WATCH).state == "active_window"
    aioclient_mock.clear_requests()
    aioclient_mock.get(
        URL, json=forecast(alert={"kind": "reset", "state": "confirmed"}, signal=False)
    )
    hass.data["codex_reset_tracker_deadline"] = 0
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(WATCH).state == "no_active_watch"
    assert "window_start" not in hass.states.get(WATCH).attributes
