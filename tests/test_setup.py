"""Integration setup tests."""

from datetime import UTC, datetime, timedelta

import pytest
from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant_custom_component.common import MockConfigEntry

URL = "https://codex-reset.com/api/forecast"


async def test_setup_registers_forecast_sensors(
    hass, enable_custom_integrations, aioclient_mock
):
    aioclient_mock.get(
        URL,
        json={
            "probabilities": {"rounded_24h": 11, "rounded_48h": 21},
            "updated_at": datetime.now(UTC).isoformat(),
            "last_reset_at": "2026-01-01T00:00:00Z",
            "confidence": "medium",
        },
    )
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    a = hass.states.get("sensor.codex_reset_tracker_global_reset_chance_24h")
    b = hass.states.get("sensor.codex_reset_tracker_global_reset_chance_48h")
    assert a.state == "11"
    assert b.state == "21"
    assert a.attributes["unit_of_measurement"] == "%"
    assert a.attributes["attribution"] == "Data: codex-reset.com"
    assert a.attributes["confidence"] == "medium"
    assert aioclient_mock.mock_calls[0][3]["User-Agent"].startswith(
        "CodexResetTracker/"
    )


async def test_timestamp_sensors_and_source(
    hass, enable_custom_integrations, aioclient_mock
):
    updated = datetime.now(UTC).replace(microsecond=0)
    aioclient_mock.get(
        URL,
        json={
            "probabilities": {"rounded_24h": 11, "rounded_48h": 21},
            "updated_at": updated.isoformat(),
            "last_reset_at": "2026-01-01T00:00:00Z",
        },
    )
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    forecast = hass.states.get("sensor.codex_reset_tracker_forecast_updated")
    last = hass.states.get("sensor.codex_reset_tracker_last_reported_global_reset")
    assert datetime.fromisoformat(forecast.state) == updated
    assert last.attributes["device_class"] == "timestamp"
    assert last.attributes["source_url"] == URL


async def test_reset_newer_than_forecast_is_reported(
    hass, enable_custom_integrations, aioclient_mock
):
    now = datetime.now(UTC)
    reset = (now - timedelta(minutes=5)).replace(microsecond=0)
    aioclient_mock.get(
        URL,
        json={
            "probabilities": {"rounded_24h": 11, "rounded_48h": 21},
            "updated_at": (now - timedelta(minutes=10)).isoformat(),
            "last_reset_at": reset.isoformat(),
        },
    )
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get("sensor.codex_reset_tracker_last_reported_global_reset")
    assert datetime.fromisoformat(state.state) == reset


async def test_future_reset_is_not_reported_as_observed(
    hass, enable_custom_integrations, aioclient_mock
):
    now = datetime.now(UTC)
    aioclient_mock.get(
        URL,
        json={
            "probabilities": {"rounded_24h": 11, "rounded_48h": 21},
            "updated_at": now.isoformat(),
            "last_reset_at": (now + timedelta(days=1)).isoformat(),
        },
    )
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert (
        hass.states.get("sensor.codex_reset_tracker_last_reported_global_reset").state
        == "unknown"
    )
    assert (
        hass.states.get("sensor.codex_reset_tracker_global_reset_chance_24h").state
        == "11"
    )


async def test_stale_initial_data_retries(
    hass, enable_custom_integrations, aioclient_mock
):
    aioclient_mock.get(
        URL,
        json={
            "probabilities": {"rounded_24h": 11, "rounded_48h": 21},
            "updated_at": (datetime.now(UTC) - timedelta(hours=7)).isoformat(),
        },
    )
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state == ConfigEntryState.SETUP_RETRY


async def test_rapid_refresh_obeys_provider_cooldown(
    hass, enable_custom_integrations, aioclient_mock
):
    aioclient_mock.get(
        URL,
        json={
            "probabilities": {"rounded_24h": 11, "rounded_48h": 21},
            "updated_at": datetime.now(UTC).isoformat(),
        },
    )
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await entry.runtime_data.forecast.async_refresh()
    assert len(aioclient_mock.mock_calls) == 1
    assert (
        hass.states.get("sensor.codex_reset_tracker_global_reset_chance_24h").state
        == "11"
    )


async def test_429_sets_retry_and_survives_reload(
    hass, enable_custom_integrations, aioclient_mock
):
    aioclient_mock.get(URL, status=429, headers={"Retry-After": "300"})
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state == ConfigEntryState.SETUP_RETRY
    assert (
        hass.data["codex_reset_tracker_deadline"] - __import__("time").monotonic() > 290
    )


async def test_retry_after_http_date(hass, enable_custom_integrations, aioclient_mock):
    import time
    from email.utils import format_datetime

    deadline = datetime.now(UTC) + timedelta(seconds=600)
    aioclient_mock.get(
        URL, status=429, headers={"Retry-After": format_datetime(deadline, usegmt=True)}
    )
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert 595 < hass.data["codex_reset_tracker_deadline"] - time.monotonic() <= 600


async def test_extreme_retry_after_falls_back_and_recovers(
    hass, enable_custom_integrations, aioclient_mock, monkeypatch
):
    from types import SimpleNamespace

    from custom_components import codex_reset_tracker

    clock = SimpleNamespace(value=1000.0)
    monkeypatch.setattr(
        codex_reset_tracker, "time", SimpleNamespace(monotonic=lambda: clock.value)
    )
    aioclient_mock.get(URL, status=429, headers={"Retry-After": "9" * 400})
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert hass.data["codex_reset_tracker_deadline"] == 1060.0
    aioclient_mock.clear_requests()
    aioclient_mock.get(
        URL,
        json={
            "probabilities": {"rounded_24h": 11, "rounded_48h": 21},
            "updated_at": datetime.now(UTC).isoformat(),
        },
    )
    clock.value = 1059.0
    assert not await hass.config_entries.async_reload(entry.entry_id)
    assert not aioclient_mock.mock_calls
    clock.value = 1061.0
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert len(aioclient_mock.mock_calls) == 1


async def test_long_retry_after_is_not_shortened(
    hass, enable_custom_integrations, aioclient_mock
):
    import time

    aioclient_mock.get(URL, status=429, headers={"Retry-After": "700000"})
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert hass.data["codex_reset_tracker_deadline"] - time.monotonic() > 699990


async def test_runtime_failure_recovers(
    hass, enable_custom_integrations, aioclient_mock
):
    payload = {
        "probabilities": {"rounded_24h": 11, "rounded_48h": 21},
        "updated_at": datetime.now(UTC).isoformat(),
    }
    aioclient_mock.get(URL, json=payload)
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entity_id = "sensor.codex_reset_tracker_global_reset_chance_24h"
    assert hass.states.get(entity_id).state == "11"
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL, status=500)
    hass.data["codex_reset_tracker_deadline"] = 0
    await entry.runtime_data.forecast.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "unavailable"
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL, json=payload)
    hass.data["codex_reset_tracker_deadline"] = 0
    await entry.runtime_data.forecast.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "11"


async def test_scheduled_refresh_recovers_after_retry_after(
    hass, enable_custom_integrations, aioclient_mock, monkeypatch
):
    from time import monotonic
    from types import SimpleNamespace

    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    from custom_components import codex_reset_tracker

    elapsed = 0
    monkeypatch.setattr(
        codex_reset_tracker,
        "time",
        SimpleNamespace(monotonic=lambda: monotonic() + elapsed),
    )

    def forecast(chance):
        return {
            "probabilities": {"rounded_24h": chance, "rounded_48h": 100},
            "updated_at": datetime.now(UTC).isoformat(),
        }

    async def advance(seconds):
        nonlocal elapsed
        elapsed += seconds
        async_fire_time_changed(hass, datetime.now(UTC) + timedelta(seconds=seconds))
        await hass.async_block_till_done(wait_background_tasks=True)

    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "sensor",
        "codex_reset_tracker",
        "last_confirmed_reset",
        config_entry=entry,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    aioclient_mock.get(URL, json=forecast(0))
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entity_id = "sensor.codex_reset_tracker_global_reset_chance_24h"
    assert hass.states.get(entity_id).state == "0"

    aioclient_mock.clear_requests()
    aioclient_mock.get(URL, status=429, headers={"Retry-After": "300"})
    await advance(301)
    assert len(aioclient_mock.mock_calls) == 1
    assert hass.states.get(entity_id).state == "unavailable"

    aioclient_mock.clear_requests()
    aioclient_mock.get(URL, json=forecast(19))
    # The actual scheduled timer has not reached its deadline yet.
    async_fire_time_changed(hass, datetime.now(UTC) + timedelta(seconds=240))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not aioclient_mock.mock_calls

    await advance(301)
    assert len(aioclient_mock.mock_calls) == 1
    assert hass.states.get(entity_id).state == "19"


async def test_unload_reload_respects_cooldown(
    hass, enable_custom_integrations, aioclient_mock
):
    payload = {
        "probabilities": {"rounded_24h": 11, "rounded_48h": 21},
        "updated_at": datetime.now(UTC).isoformat(),
    }
    aioclient_mock.get(URL, json=payload)
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state == ConfigEntryState.SETUP_RETRY
    assert len(aioclient_mock.mock_calls) == 1
    hass.data["codex_reset_tracker_deadline"] = 0
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert (
        hass.states.get("sensor.codex_reset_tracker_global_reset_chance_24h").state
        == "11"
    )


async def test_request_has_timeout_and_disallows_redirects(
    hass, enable_custom_integrations, aioclient_mock, monkeypatch
):
    import aiohttp

    seen = {}
    original = aiohttp.ClientSession.get

    def spy(self, url, **kwargs):
        seen.update(kwargs)
        return original(self, url, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "get", spy)
    aioclient_mock.get(
        URL,
        json={
            "probabilities": {"rounded_24h": 11, "rounded_48h": 21},
            "updated_at": datetime.now(UTC).isoformat(),
        },
    )
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert seen["allow_redirects"] is False
    assert 0 < seen["timeout"].total <= 30


async def test_network_failure_retries(
    hass, enable_custom_integrations, aioclient_mock
):
    import aiohttp

    aioclient_mock.get(URL, exc=aiohttp.ClientError("offline"))
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state == ConfigEntryState.SETUP_RETRY


async def test_oversized_body_retries(hass, enable_custom_integrations, aioclient_mock):
    aioclient_mock.get(
        URL,
        json={
            "probabilities": {"rounded_24h": 11, "rounded_48h": 21},
            "updated_at": datetime.now(UTC).isoformat(),
            "padding": "x" * 300000,
        },
    )
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state == ConfigEntryState.SETUP_RETRY


@pytest.mark.parametrize("status", [302, 500])
async def test_non_success_status_retries(
    hass, enable_custom_integrations, aioclient_mock, status
):
    aioclient_mock.get(
        URL,
        status=status,
        json={
            "probabilities": {"rounded_24h": 11, "rounded_48h": 21},
            "updated_at": datetime.now(UTC).isoformat(),
        },
    )
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state == ConfigEntryState.SETUP_RETRY


@pytest.mark.parametrize(
    "p",
    [
        {},
        {"rounded_24h": True, "rounded_48h": 21},
        {"rounded_24h": 22, "rounded_48h": 21},
        {"rounded_24h": -1, "rounded_48h": 101},
        {"rounded_24h": 10**400, "rounded_48h": 100},
    ],
)
async def test_invalid_probabilities_retry(
    hass, enable_custom_integrations, aioclient_mock, p, caplog
):
    import json

    aioclient_mock.get(
        URL,
        text=json.dumps(
            {"probabilities": p, "updated_at": datetime.now(UTC).isoformat()}
        ),
    )
    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global", data={})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state == ConfigEntryState.SETUP_RETRY
    assert "Unexpected error" not in caplog.text
