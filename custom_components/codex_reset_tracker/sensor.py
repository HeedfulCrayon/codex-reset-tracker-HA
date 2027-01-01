"""Forecast sensors."""

from collections.abc import Callable
from datetime import datetime
from typing import ClassVar

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
)
from homeassistant.util.dt import utcnow

from . import FORECAST_URL, Forecast, ResetWatch, TrackerConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TrackerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the global reset forecast and Watch sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            ChanceSensor(coordinator, 24, lambda forecast: forecast.chance_24h),
            ChanceSensor(coordinator, 48, lambda forecast: forecast.chance_48h),
            TimestampSensor(
                coordinator,
                "updated_at",
                "Forecast updated",
                lambda forecast: forecast.updated_at,
                category=EntityCategory.DIAGNOSTIC,
            ),
            TimestampSensor(
                coordinator,
                "last_reset_at",
                "Last reported global reset",
                lambda forecast: forecast.last_reset_at,
            ),
            ResetWatchSensor(coordinator),
        ]
    )


class ForecastSensor(CoordinatorEntity[DataUpdateCoordinator[Forecast]], SensorEntity):
    """Base class for attributed forecast data."""

    _attr_attribution = "Data: codex-reset.com"
    _attr_extra_state_attributes: ClassVar[dict[str, str]] = {
        "source_url": FORECAST_URL
    }


class ChanceSensor(ForecastSensor):
    """Probability of a global reset within a fixed horizon."""

    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(
        self,
        coordinator: DataUpdateCoordinator[Forecast],
        window: int,
        value: Callable[[Forecast], int | float],
    ) -> None:
        super().__init__(coordinator)
        self._value = value
        self._attr_name = f"Codex Reset Tracker Global reset chance {window}h"
        self._attr_unique_id = f"global_reset_chance_{window}h"

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        """Include the publisher's confidence, not an integration score."""
        return {
            **self._attr_extra_state_attributes,
            "confidence": self.coordinator.data.confidence,
        }

    @property
    def native_value(self) -> int | float:
        """Return the already validated forecast percentage."""
        return self._value(self.coordinator.data)


class TimestampSensor(ForecastSensor):
    """Forecast context from the source as timezone-aware timestamps."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(
        self,
        coordinator: DataUpdateCoordinator[Forecast],
        key: str,
        name: str,
        value: Callable[[Forecast], datetime | None],
        *,
        category: EntityCategory | None = None,
    ) -> None:
        super().__init__(coordinator)
        self._value = value
        self._attr_name = f"Codex Reset Tracker {name}"
        self._attr_unique_id = key
        self._attr_entity_category = category

    @property
    def native_value(self) -> datetime | None:
        """Return the reported date, if valid."""
        return self._value(self.coordinator.data)


class ResetWatchSensor(ForecastSensor):
    """An advance Watch, distinct from an observed reset or forecast odds."""

    _attr_name = "Codex Reset Tracker Reset Watch"
    _attr_unique_id = "reset_watch"
    _attr_translation_key = "reset_watch"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options: ClassVar[list[str]] = [
        "no_active_watch",
        "active_no_time",
        "active_window",
    ]
    _cancel_window_expiry: Callable[[], None] | None = None

    async def async_added_to_hass(self) -> None:
        """Expire a timed Watch locally without triggering another HTTP poll."""
        await super().async_added_to_hass()
        self.async_on_remove(self._cancel_expiry)
        self._schedule_expiry()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._schedule_expiry()
        super()._handle_coordinator_update()

    @callback
    def _cancel_expiry(self) -> None:
        if self._cancel_window_expiry is not None:
            self._cancel_window_expiry()
            self._cancel_window_expiry = None

    @callback
    def _schedule_expiry(self) -> None:
        self._cancel_expiry()
        watch = self._active_watch
        if watch is not None and watch.end_at is not None and self.available:
            self._cancel_window_expiry = async_track_point_in_utc_time(
                self.hass, self._expire_window, watch.end_at
            )

    @callback
    def _expire_window(self, _now: datetime) -> None:
        self._cancel_window_expiry = None
        self.async_write_ha_state()

    @property
    def _active_watch(self) -> ResetWatch | None:
        watch = self.coordinator.data.watch
        if watch is not None and watch.end_at is not None and watch.end_at <= utcnow():
            return None
        return watch

    @property
    def native_value(self) -> str:
        """Distinguish inactive, untimed, and timed Watches."""
        watch = self._active_watch
        if watch is None:
            return "no_active_watch"
        return "active_window" if watch.end_at is not None else "active_no_time"

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        """Expose the source's window and optional target in UTC."""
        attrs = dict(self._attr_extra_state_attributes)
        watch = self._active_watch
        if (
            self.available
            and watch is not None
            and watch.start_at is not None
            and watch.end_at is not None
        ):
            attrs["window_start"] = watch.start_at.isoformat()
            attrs["window_end"] = watch.end_at.isoformat()
            if watch.target_at is not None:
                attrs["target_at"] = watch.target_at.isoformat()
        return attrs
