"""Codex Reset Tracker integration."""

import json
import logging
import math
import time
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
_DEADLINE_KEY = "codex_reset_tracker_deadline"
_MIN_REQUEST_INTERVAL = 60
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


type ForecastConfigEntry = ConfigEntry[DataUpdateCoordinator[Forecast]]


def _parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.astimezone(UTC) if parsed.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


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
    if updated is None or not now - timedelta(hours=6) <= updated <= now + timedelta(
        minutes=5
    ):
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


async def async_setup_entry(hass: HomeAssistant, entry: ForecastConfigEntry) -> bool:
    """Set up the forecast coordinator and its sensors."""
    session = async_create_clientsession(hass, middlewares=(_stop_disconnect_retry,))

    async def update() -> Forecast:
        now_monotonic = time.monotonic()
        remaining = hass.data.get(_DEADLINE_KEY, 0) - now_monotonic
        if remaining > 0:
            if coordinator.last_update_success and coordinator.data is not None:
                return coordinator.data
            raise UpdateFailed(
                "Provider cooldown", retry_after=_check_again_after(remaining)
            )

        hass.data[_DEADLINE_KEY] = now_monotonic + _MIN_REQUEST_INTERVAL
        async with session.get(
            FORECAST_URL,
            headers={
                "User-Agent": "CodexResetTracker/0.1.0 (+https://github.com/HeedfulCrayon/codex-reset-tracker-HA)"
            },
            allow_redirects=False,
            timeout=aiohttp.ClientTimeout(total=20),
        ) as response:
            if response.status == 429:
                delay = _retry_after(response.headers.get("Retry-After", "").strip())
                hass.data[_DEADLINE_KEY] = time.monotonic() + delay
                raise UpdateFailed(
                    "Provider rate limited", retry_after=_check_again_after(delay)
                )
            if response.status != 200:
                raise UpdateFailed(f"Provider returned HTTP {response.status}")
            body = bytearray()
            async for chunk in response.content.iter_chunked(16 * 1024):
                body.extend(chunk)
                if len(body) > _MAX_BODY_BYTES:
                    raise UpdateFailed("Forecast response too large")
        return _parse_forecast(body)

    coordinator = entry.runtime_data = DataUpdateCoordinator(
        hass,
        _LOGGER,
        config_entry=entry,
        name="Codex Reset Tracker",
        update_method=update,
        update_interval=timedelta(minutes=15),
        always_update=False,
    )
    await coordinator.async_config_entry_first_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ForecastConfigEntry) -> bool:
    """Unload the sensor platform."""
    return await hass.config_entries.async_unload_platforms(entry, _PLATFORMS)
