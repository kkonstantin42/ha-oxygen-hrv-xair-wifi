from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import OxygenHrvCoordinator
from .oxygen_client import OxygenHrvDevice

FAN_MODE_VALUES = list(range(30, 105, 5))


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: OxygenHrvCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([OxygenHrvClimateEntity(coordinator)])


class OxygenHrvClimateEntity(CoordinatorEntity, ClimateEntity):
    """Climate entity representing Oxygen Heat Exchange."""

    device: OxygenHrvDevice

    _attr_supported_features = (
        ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
        | ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.FAN_MODE
    )
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    # HA before 2026.11 has no native_* climate temperature attributes
    _attr_temperature_unit = UnitOfTemperature.CELSIUS

    def __init__(self, coordinator: OxygenHrvCoordinator) -> None:
        """Init Oxygen HRV entity."""
        super(CoordinatorEntity, self).__init__(coordinator)

        self.device = coordinator.data

        self._attr_fan_modes = [str(fan_flow) + "%" for fan_flow in FAN_MODE_VALUES]
        self._attr_icon = "mdi:fan"
        self._attr_target_temperature_step = 1.0
        self._attr_hvac_modes = [HVACMode.AUTO, HVACMode.OFF]

        self._attr_unique_id = format_mac(self.device.mac_address) + "-climate"
        self._attr_has_entity_name = True
        self.entity_id = "climate." + DOMAIN
        self._attr_name = "Oxygen HRV Climate"
        self._attr_device_info = coordinator.device_info
        self.set_device_values()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self.device = self.coordinator.data
        self.set_device_values()
        self.async_write_ha_state()

    @property
    def native_current_temperature(self) -> float:
        """Return the current indoors temperature."""
        return self.device.ga_data.current_indoors_temperature()

    @property
    def native_target_temperature(self) -> float:
        """Return the target temperature."""
        return self.device.ga_data.target_temperature()

    # Names HA before 2026.11 reads; HA ignores them when the native ones exist
    current_temperature = native_current_temperature
    target_temperature = native_target_temperature

    async def async_turn_on(self) -> None:
        """Turn the entity on."""
        await self.coordinator.async_turn_on()

    async def async_turn_off(self) -> None:
        """Turn the entity off."""
        await self.coordinator.async_turn_off()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set HVAC mode (AUTO = on, OFF = off)."""
        if hvac_mode == HVACMode.OFF:
            await self.coordinator.async_turn_off()
        else:
            await self.coordinator.async_turn_on()

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set new target fan mode."""
        await self.device.set_target_flow(fan_mode.rstrip("%"))
        await self.coordinator.async_request_refresh()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target temperature."""
        temperature = kwargs[ATTR_TEMPERATURE]
        await self.device.set_target_temp(temperature)
        await self.coordinator.async_request_refresh()

    def set_device_values(self) -> None:
        """Set entity state from device."""
        self._attr_fan_mode = next(
            str(fan_flow) + "%"
            for fan_flow in FAN_MODE_VALUES
            if fan_flow >= self.device.ga_data.flow()
        )
        if self.coordinator.is_on():
            self._attr_hvac_mode = HVACMode.AUTO
        else:
            self._attr_hvac_mode = HVACMode.OFF
