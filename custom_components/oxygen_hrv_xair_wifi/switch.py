from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo, format_mac
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.components.switch import SwitchEntity
from .const import DOMAIN
from .coordinator import OxygenHrvCoordinator
from .entity import OxygenHrvEntity
from .oxygen_client import OxygenHrvDevice
import logging
from time import monotonic

_LOGGER = logging.getLogger(__name__)

# The device reports a boost start/stop in GA 2-10 s after the command.
BOOST_CONFIRM_TIMEOUT_S = 20

async def async_setup_entry(
		hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
	coordinator: OxygenHrvCoordinator = hass.data[DOMAIN][entry.entry_id]
	async_add_entities([BoostEnabledSwitch(coordinator)])


class BoostEnabledSwitch(CoordinatorEntity, SwitchEntity):

	device: OxygenHrvDevice
	_pending_is_on: bool | None = None
	_pending_until: float = 0.0

	def __init__(self, coordinator: OxygenHrvCoordinator) -> None:
		"""Init Oxygen HRV entity."""
		super(CoordinatorEntity, self).__init__(coordinator)
		self.device = coordinator.data

		self._attr_unique_id = format_mac(self.device.mac_address) + "-boostenabled"
		self._attr_has_entity_name = True
		self.entity_id = "switch." + DOMAIN + "_boost_enabled"
		self._attr_name = "Oxygen HRV Boost Enabled"
		self._attr_device_info = coordinator.device_info
		self.set_device_values()

	async def async_turn_on(self) -> None:
		await self.device.start_boost()
		self._set_pending(True)
		await self.coordinator.async_request_refresh()

	async def async_turn_off(self) -> None:
		await self.device.stop_boost()
		self._set_pending(False)
		await self.coordinator.async_request_refresh()

	def _set_pending(self, is_on: bool) -> None:
		"""Show the requested state until the device confirms it or the timeout passes."""
		self._pending_is_on = is_on
		self._pending_until = monotonic() + BOOST_CONFIRM_TIMEOUT_S
		self._attr_is_on = is_on
		self.async_write_ha_state()


	@callback
	def _handle_coordinator_update(self) -> None:
		"""Handle updated data from the coordinator."""
		self.device = self.coordinator.data
		self.set_device_values()
		self.async_write_ha_state()

	def set_device_values(self) -> None:
		"""Set entity state from device."""
		is_on = self.device.ga_data.boost_enabled()
		if self._pending_is_on is not None:
			if is_on != self._pending_is_on and monotonic() < self._pending_until:
				return
			self._pending_is_on = None
		self._attr_is_on = is_on
