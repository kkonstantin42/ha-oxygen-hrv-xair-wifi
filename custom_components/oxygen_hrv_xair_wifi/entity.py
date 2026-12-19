from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import OxygenHrvCoordinator
from .filters import FilterSide


class OxygenHrvEntity(CoordinatorEntity):
    """Generic Oxygen Hrv entity."""

    def __init__(self, coordinator: OxygenHrvCoordinator, idx: int):
        super(CoordinatorEntity, self).__init__(coordinator, context=idx)


class OxygenHrvFilterEntity(CoordinatorEntity[OxygenHrvCoordinator]):
    """An entity for the supply or exhaust filter."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: OxygenHrvCoordinator, side: FilterSide, key: str
    ) -> None:
        super().__init__(coordinator)
        self.side = side
        self._attr_translation_key = f"{side.key}_{key}"
        self._attr_unique_id = (
            f"{format_mac(coordinator.device.mac_address)}-{side.key}_{key}"
        )
        self._attr_device_info = coordinator.device_info
