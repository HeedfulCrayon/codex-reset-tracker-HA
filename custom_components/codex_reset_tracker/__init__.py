"""Codex Reset Tracker integration."""

import json
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

FORECAST_URL = "https://codex-reset.com/api/forecast"
TIMELINE_URL = "https://codex-reset.com/api/timeline"
_DEADLINE_KEY = "codex_reset_tracker_deadline"
_IN_FLIGHT_KEY = "codex_reset_tracker_request_in_flight"
_MIN_REQUEST_INTERVAL = 60
_POLL_INTERVAL = timedelta(minutes=5)
_MAX_BODY_BYTES = 256 * 1024
_PLATFORMS = [Platform.SENSOR]
_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Forecast:
    """Validated values from the provider's global-only forecast."""

    chance_24h: int | float
    chance_48h: int | float
    updated_at: datetime
    last_reset_at: datetime | None
    confidence: str | None


@dataclass(frozen=True)
class ConfirmedReset:
    """A reset announced on the public timeline."""

    timestamp: datetime
    event_id: str | None


@dataclass(frozen=True)
class TrackerData:
    """Independent availability for forecast and timeline."""

    forecast: DataUpdateCoordinator[Forecast]
    timeline: DataUpdateCoordinator[ConfirmedReset | None]


type TrackerConfigEntry = ConfigEntry[TrackerData]


def _parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.astimezone(UTC) if parsed.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def _forecast_timestamp_is_current(updated: datetime, now: datetime) -> bool:
    return now - timedelta(hours=6) <= updated <= now + timedelta(minutes=5)


def _parse_forecast(body: bytearray) -> Forecast:
    try:
        data = json.loads(body)
        probabilities = data["probabilities"]
        p24 = probabilities["rounded_24h"]
        p48 = probabilities["rounded_48h"]
        updated = _parse_timestamp(data["updated_at"])
    except (KeyError, TypeError, ValueError, RecursionError) as err:
        raise UpdateFailed("Invalid forecast JSON or missing forecast fields") from err

    if (
        type(p24) not in (int, float)
        or type(p48) not in (int, float)
        or not 0 <= p24 <= p48 <= 100
    ):
        raise UpdateFailed("Invalid forecast probabilities")

    now = datetime.now(UTC)
    if updated is None or not _forecast_timestamp_is_current(updated, now):
        raise UpdateFailed("Forecast timestamp invalid or stale")

    last_reset = _parse_timestamp(data.get("last_reset_at"))
    if last_reset is not None and last_reset > now:
        last_reset = None
    confidence = data.get("confidence")
    return Forecast(
        p24,
        p48,
        updated,
        last_reset,
        confidence if confidence in ("low", "medium", "high") else None,
    )


def _parse_event_id(value: object) -> str | None:
    if not isinstance(value, str) or not 0 < len(value) <= 128:
        return None
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return value


def _parse_timeline(body: bytearray) -> ConfirmedReset | None:
    try:
        events = json.loads(body)["events"]
    except (KeyError, TypeError, ValueError, RecursionError) as err:
        raise UpdateFailed("Invalid timeline JSON or missing events") from err
    if not isinstance(events, list):
        raise UpdateFailed("Invalid timeline events")

    now = datetime.now(UTC)
    latest = None
    for event in events:
        if (
            not isinstance(event, dict)
            or event.get("group") != "reset"
            or event.get("announcement_state") != "announced"
        ):
            continue
        timestamp = _parse_timestamp(event.get("announced_at"))
        if timestamp is None or timestamp > now:
            continue
        if latest is None or timestamp > latest.timestamp:
            latest = ConfirmedReset(timestamp, _parse_event_id(event.get("id")))
    return latest


def _retry_after(value: str) -> float:
    try:
        if value.isascii() and value.isdecimal():
            delay = float(value)
        else:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                date = date.replace(tzinfo=UTC)
            delay = (date - datetime.now(UTC)).total_seconds()
    except (ValueError, OverflowError):
        return _MIN_REQUEST_INTERVAL
    if not math.isfinite(delay):
        return _MIN_REQUEST_INTERVAL
    return max(_MIN_REQUEST_INTERVAL, delay)


def _check_again_after(remaining: float) -> float:
    # Coordinator timers round the loop clock down. Avoid a busy loop near
    # the deadline and avoid scheduling an unbounded timer for a bad header.
    # The stored deadline is not shortened: no request is made before it.
    return min(remaining + 1, 86400)


async def _stop_disconnect_retry(request, handler):
    """Prevent aiohttp from retrying a disconnected GET inside the cooldown."""
    try:
        return await handler(request)
    except (aiohttp.ServerDisconnectedError, aiohttp.ClientOSError) as err:
        raise UpdateFailed("Provider connection interrupted") from err


async def _async_fetch_body(
    hass: HomeAssistant, session: aiohttp.ClientSession, url: str, name: str
) -> bytearray:
    # Set the in-flight marker before yielding to aiohttp. Measuring cooldown
    # from completion (even on failure) also covers slow connection setup.
    hass.data[_IN_FLIGHT_KEY] = True
    delay = _MIN_REQUEST_INTERVAL
    try:
        async with session.get(
            url,
            headers={
                "User-Agent": "CodexResetTracker/0.1.0 (+https://github.com/HeedfulCrayon/codex-reset-tracker-HA)"
            },
            allow_redirects=False,
            timeout=aiohttp.ClientTimeout(total=20),
        ) as response:
            if response.status == 429:
                delay = _retry_after(response.headers.get("Retry-After", "").strip())
                raise UpdateFailed(
                    "Provider rate limited", retry_after=_check_again_after(delay)
                )
            if response.status != 200:
                raise UpdateFailed(f"Provider returned HTTP {response.status}")
            body = bytearray()
            async for chunk in response.content.iter_chunked(16 * 1024):
                body.extend(chunk)
                if len(body) > _MAX_BODY_BYTES:
                    raise UpdateFailed(f"{name} response too large")
        return body
    finally:
        hass.data[_DEADLINE_KEY] = time.monotonic() + delay
        hass.data.pop(_IN_FLIGHT_KEY, None)


def _make_coordinator[DataT](
    hass: HomeAssistant,
    entry: TrackerConfigEntry,
    session: aiohttp.ClientSession,
    *,
    name: str,
    url: str,
    parse: Callable[[bytearray], DataT],
    initial_interval: timedelta = _POLL_INTERVAL,
    cache_is_current: Callable[[DataT], bool] | None = None,
) -> DataUpdateCoordinator[DataT]:
    last_attempt: float | None = None

    async def update() -> DataT:
        nonlocal last_attempt
        now_monotonic = time.monotonic()
        remaining = (
            _MIN_REQUEST_INTERVAL
            if hass.data.get(_IN_FLIGHT_KEY)
            else hass.data.get(_DEADLINE_KEY, 0) - now_monotonic
        )
        if remaining > 0:
            if (
                coordinator.last_update_success
                and last_attempt is not None
                and (cache_is_current is None or cache_is_current(coordinator.data))
            ):
                # Keep valid data during the other feed's cooldown. If this poll
                # was due, try again when the gate opens; recheck cache freshness
                # at the normal cadence if a long Retry-After is still in force.
                interval = _POLL_INTERVAL.total_seconds()
                coordinator.update_interval = timedelta(
                    seconds=min(
                        interval,
                        max(
                            _check_again_after(remaining),
                            interval - (now_monotonic - last_attempt),
                        ),
                    )
                )
                return coordinator.data
            raise UpdateFailed(
                "Provider cooldown", retry_after=_check_again_after(remaining)
            )
        last_attempt = now_monotonic
        coordinator.update_interval = _POLL_INTERVAL
        return parse(await _async_fetch_body(hass, session, url, name))

    coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        config_entry=entry,
        name=name,
        update_method=update,
        update_interval=initial_interval,
        always_update=False,
    )
    return coordinator


async def async_setup_entry(hass: HomeAssistant, entry: TrackerConfigEntry) -> bool:
    """Set up the forecast and announced-reset sensors."""
    session = async_create_clientsession(hass, middlewares=(_stop_disconnect_retry,))
    forecast = _make_coordinator(
        hass,
        entry,
        session,
        name="Codex Reset Tracker forecast",
        url=FORECAST_URL,
        parse=_parse_forecast,
        cache_is_current=lambda forecast: _forecast_timestamp_is_current(
            forecast.updated_at, datetime.now(UTC)
        ),
    )
    await forecast.async_config_entry_first_refresh()
    # The timeline's first listener schedules its initial fetch. Stagger the
    # two feeds and allow for Home Assistant rounding the scheduler's clock.
    timeline = _make_coordinator(
        hass,
        entry,
        session,
        name="Codex Reset Tracker timeline",
        url=TIMELINE_URL,
        parse=_parse_timeline,
        initial_interval=timedelta(seconds=_MIN_REQUEST_INTERVAL + 5),
    )
    entry.runtime_data = TrackerData(forecast, timeline)
    await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TrackerConfigEntry) -> bool:
    """Unload the sensor platform."""
    return await hass.config_entries.async_unload_platforms(entry, _PLATFORMS)
