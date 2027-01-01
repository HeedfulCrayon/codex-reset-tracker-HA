"""Verify the announced-reset sensor through Home Assistant."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

FORECAST_URL = "https://codex-reset.com/api/forecast"
TIMELINE_URL = "https://codex-reset.com/api/timeline"
CONFIRMED = "sensor.codex_reset_tracker_last_confirmed_reset"
CHANCE = "sensor.codex_reset_tracker_global_reset_chance_24h"


def forecast(chance=11):
    return {
        "probabilities": {"rounded_24h": chance, "rounded_48h": 100},
        "updated_at": datetime.now(UTC).isoformat(),
        "last_reset_at": "2026-01-01T01:00:00Z",
    }


def event(timestamp, *, group="reset", state="announced", event_id="confirmed"):
    return {
        "id": event_id,
        "announced_at": timestamp,
        "group": group,
        "announcement_state": state,
    }


async def test_timeline_reports_latest_announced_reset(
    hass, enable_custom_integrations, aioclient_mock, monkeypatch
):
    from custom_components import codex_reset_tracker

    clock = SimpleNamespace(value=1000.0)
    monkeypatch.setattr(
        codex_reset_tracker, "time", SimpleNamespace(monotonic=lambda: clock.value)
    )
    aioclient_mock.get(FORECAST_URL, json=forecast())
    aioclient_mock.get(
        TIMELINE_URL,
        json={
            "events": [
                event("2026-01-01T10:00:00Z", group="release"),
                event("2026-01-01T09:00:00Z", state="unannounced"),
                event("2026-01-01T06:00:00-01:00"),
                event("not a timestamp"),
                event((datetime.now(UTC) + timedelta(days=1)).isoformat()),
                event("2026-01-01T14:00:00"),
                event("2026-01-01T06:30:00Z", event_id="older"),
            ]
        },
    )
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(CONFIRMED).state == "unknown"
    assert len(aioclient_mock.mock_calls) == 1

    clock.value += 70
    async_fire_time_changed(hass, datetime.now(UTC) + timedelta(seconds=70))
    await hass.async_block_till_done(wait_background_tasks=True)
    state = hass.states.get(CONFIRMED)
    assert state.state == "2026-01-01T07:00:00+00:00"
    assert state.attributes["device_class"] == "timestamp"
    assert state.attributes["attribution"] == "Data: codex-reset.com"
    assert state.attributes["source_url"] == TIMELINE_URL
    assert state.attributes["event_id"] == "confirmed"
    assert [str(call[1]) for call in aioclient_mock.mock_calls] == [
        FORECAST_URL,
        TIMELINE_URL,
    ]


@pytest.fixture
def advance_clock(hass, monkeypatch):
    """Advance both the HA scheduler and the provider cooldown clock."""
    from custom_components import codex_reset_tracker

    real_loop_time = hass.loop.time
    offset = 0
    monkeypatch.setattr(hass.loop, "time", lambda: real_loop_time() + offset)
    monkeypatch.setattr(
        codex_reset_tracker, "time", SimpleNamespace(monotonic=hass.loop.time)
    )

    class AdvancingDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(seconds=offset)

    monkeypatch.setattr(codex_reset_tracker, "datetime", AdvancingDatetime)

    async def advance(seconds):
        nonlocal offset
        offset += seconds
        for _ in range(2):
            await asyncio.sleep(0)
        await hass.async_block_till_done(wait_background_tasks=True)

    return advance


async def test_staggered_polls_distinguish_probability_from_announced_reset(
    hass, enable_custom_integrations, aioclient_mock, advance_clock
):
    aioclient_mock.get(FORECAST_URL, json=forecast())
    aioclient_mock.get(
        TIMELINE_URL,
        json={"events": [event("2026-01-01T09:00:00Z", state="unannounced")]},
    )
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    await advance_clock(59)
    assert len(aioclient_mock.mock_calls) == 1
    await advance_clock(7)
    assert len(aioclient_mock.mock_calls) == 2
    assert hass.states.get(CONFIRMED).state == "unknown"

    aioclient_mock.clear_requests()
    aioclient_mock.get(FORECAST_URL, json=forecast(chance=91))
    aioclient_mock.get(TIMELINE_URL, json={"events": [event("2026-01-01T09:00:00Z")]})
    await advance_clock(235)
    assert [str(call[1]) for call in aioclient_mock.mock_calls] == [FORECAST_URL]
    assert hass.states.get(CHANCE).state == "91"
    assert hass.states.get(CONFIRMED).state == "unknown"

    await advance_clock(66)
    assert [str(call[1]) for call in aioclient_mock.mock_calls] == [
        FORECAST_URL,
        TIMELINE_URL,
    ]
    assert hass.states.get(CONFIRMED).state == "2026-01-01T09:00:00+00:00"

    assert await hass.config_entries.async_unload(entry.entry_id)
    await advance_clock(600)
    assert len(aioclient_mock.mock_calls) == 2


@pytest.mark.parametrize("bad_response", [{"events": None}, {"no_events": []}])
async def test_invalid_timeline_leaves_forecast_available_and_recovers(
    hass, enable_custom_integrations, aioclient_mock, advance_clock, bad_response
):
    aioclient_mock.get(FORECAST_URL, json=forecast())
    aioclient_mock.get(TIMELINE_URL, json=bad_response)
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await advance_clock(66)
    assert hass.states.get(CHANCE).state == "11"
    assert hass.states.get(CONFIRMED).state == "unavailable"

    aioclient_mock.clear_requests()
    aioclient_mock.get(FORECAST_URL, json=forecast())
    aioclient_mock.get(TIMELINE_URL, json={"events": [event("2026-01-01T09:00:00Z")]})
    await advance_clock(235)
    await advance_clock(66)
    assert hass.states.get(CONFIRMED).state == "2026-01-01T09:00:00+00:00"


async def test_timeline_retry_after_blocks_requests_without_masking_stale_forecast(
    hass, enable_custom_integrations, aioclient_mock, advance_clock
):
    payload = forecast()
    payload["updated_at"] = (
        datetime.now(UTC) - timedelta(hours=5, minutes=54)
    ).isoformat()
    aioclient_mock.get(FORECAST_URL, json=payload)
    aioclient_mock.get(TIMELINE_URL, status=429, headers={"Retry-After": "900"})
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await advance_clock(66)
    assert hass.states.get(CONFIRMED).state == "unavailable"

    aioclient_mock.clear_requests()
    await advance_clock(235)
    assert hass.states.get(CHANCE).state == "11"
    await advance_clock(301)
    assert not aioclient_mock.mock_calls
    assert hass.states.get(CHANCE).state == "unavailable"


async def test_timeline_drops_unencodable_id_without_discarding_announcement(
    hass, enable_custom_integrations, aioclient_mock, advance_clock
):
    aioclient_mock.get(FORECAST_URL, json=forecast())
    aioclient_mock.get(
        TIMELINE_URL,
        text=json.dumps({"events": [event("2026-01-01T09:00:00Z", event_id="\ud800")]}),
    )
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await advance_clock(66)
    state = hass.states.get(CONFIRMED)
    assert state.state == "2026-01-01T09:00:00+00:00"
    assert "event_id" not in state.attributes
