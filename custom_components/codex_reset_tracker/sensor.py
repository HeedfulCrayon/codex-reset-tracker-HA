"""Forecast sensors."""

from collections.abc import Callable
from datetime import datetime
from typing import ClassVar

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
)

from . import FORECAST_URL, TIMELINE_URL, ConfirmedReset, Forecast, TrackerConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TrackerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the global reset forecast and timeline sensors."""
    coordinator = entry.runtime_data.forecast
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
            ConfirmedResetSensor(entry.runtime_data.timeline),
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


class ConfirmedResetSensor(
    CoordinatorEntity[DataUpdateCoordinator[ConfirmedReset | None]], SensorEntity
):
    """Timestamp of the latest officially announced reset on the timeline."""

    _attr_name = "Codex Reset Tracker Last confirmed reset"
    _attr_unique_id = "last_confirmed_reset"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_attribution = "Data: codex-reset.com"

    @property
    def native_value(self) -> datetime | None:
        """Return the announced reset timestamp, never a probability."""
        event = self.coordinator.data
        return event.timestamp if event is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        """Expose the source and its event identifier, if provided."""
        attrs = {"source_url": TIMELINE_URL}
        event = self.coordinator.data
        if event is not None and event.event_id is not None:
            attrs["event_id"] = event.event_id
        return attrs
