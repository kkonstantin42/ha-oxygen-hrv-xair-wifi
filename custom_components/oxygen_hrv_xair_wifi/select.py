"""Filter type selects."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import OxygenHrvCoordinator
from .entity import OxygenHrvFilterEntity
from .filters import SIDES, FilterSide, FilterType


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: OxygenHrvCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(FilterTypeSelect(coordinator, side) for side in SIDES)


class FilterTypeSelect(OxygenHrvFilterEntity, SelectEntity):
    """The filter type fitted: sets which replacement interval applies."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: OxygenHrvCoordinator, side: FilterSide) -> None:
        super().__init__(coordinator, side, "filter_type")
        self._attr_options = [str(ft) for ft in side.codes.values()]

    @property
    def current_option(self) -> str | None:
        filter_type = self.side.filter_type(self.coordinator.device.ga_data)
        return None if filter_type is None else str(filter_type)

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.device.set_filter_type(self.side, FilterType(option))
        await self.coordinator.async_request_refresh()
