"""Filter usage sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import OxygenHrvCoordinator
from .entity import OxygenHrvFilterEntity
from .filters import SIDES, FilterSide, IntervalSource
from .oxygen_ga_parser import GaData


@dataclass(frozen=True, kw_only=True)
class FilterSensorDescription(SensorEntityDescription):
    """A filter sensor; value reads it from GA for one side and interval source."""

    value: Callable[[FilterSide, GaData, IntervalSource], int | None]


SENSORS = (
    FilterSensorDescription(
        key="filter_used",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value=FilterSide.percent_used,
    ),
    FilterSensorDescription(
        key="filter_hours_used",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.HOURS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value=lambda side, ga, _source: side.hours_used(ga),
    ),
    FilterSensorDescription(
        key="filter_hours_remaining",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.HOURS,
        state_class=SensorStateClass.MEASUREMENT,
        value=FilterSide.hours_remaining,
    ),
    FilterSensorDescription(
        key="filter_interval",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.HOURS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=FilterSide.limit_hours,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: OxygenHrvCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        FilterSensor(coordinator, side, description)
        for side in SIDES
        for description in SENSORS
    )


class FilterSensor(OxygenHrvFilterEntity, SensorEntity):
    """Supply or exhaust filter usage."""

    entity_description: FilterSensorDescription

    def __init__(
        self,
        coordinator: OxygenHrvCoordinator,
        side: FilterSide,
        description: FilterSensorDescription,
    ) -> None:
        super().__init__(coordinator, side, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> int | None:
        return self.entity_description.value(
            self.side,
            self.coordinator.device.ga_data,
            self.coordinator.filter_intervals,
        )
