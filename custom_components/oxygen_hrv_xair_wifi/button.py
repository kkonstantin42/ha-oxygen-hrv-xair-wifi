"""Filter reset buttons."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import OxygenHrvCoordinator
from .entity import OxygenHrvFilterEntity
from .filters import SIDES, FilterSide


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: OxygenHrvCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(ResetFilterButton(coordinator, side) for side in SIDES)


class ResetFilterButton(OxygenHrvFilterEntity, ButtonEntity):
    """Mark a filter as replaced. Disabled by default: a press can't be undone."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: OxygenHrvCoordinator, side: FilterSide) -> None:
        super().__init__(coordinator, side, "filter_reset")

    async def async_press(self) -> None:
        await self.coordinator.device.reset_filter(self.side)
        await self.coordinator.async_request_refresh()
