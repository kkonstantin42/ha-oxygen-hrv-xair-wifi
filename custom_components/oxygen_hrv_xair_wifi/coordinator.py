"""Oxygen HRV coordinator."""

from asyncio import timeout
from datetime import timedelta
import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import (
    CONNECTION_NETWORK_MAC,
    DeviceInfo,
    format_mac,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_FILTER_INTERVALS,
    CONF_FIRMWARE,
    CONF_MAC,
    DEFAULT_ON_FLOW,
    DOMAIN,
    RESCAN_INTERVAL,
)
from .discovery import async_discover_devices, async_trigger_discovery
from .filters import IntervalSource
from .oxygen_client import CannotConnect, OxygenHrvDevice

_LOGGER = logging.getLogger(__name__)

MAX_TRANSIENT_FAILURES = 3


class OxygenHrvCoordinator(DataUpdateCoordinator):
    """My custom coordinator."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, device: OxygenHrvDevice
    ) -> None:
        """Initialize my coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            # Name of the data. For logging purposes.
            name="Oxygen HRV Coordinator",
            # Polling interval. Will only be polled if there are subscribers.
            update_interval=timedelta(seconds=15),
        )

        self.device = device
        self.device_info: DeviceInfo
        self.update_device_info()

        self._fail_count = 0
        self._last_rescan: float | None = None

    @callback
    def update_device_info(self) -> None:
        """Build the DeviceInfo from the device's registry key and the entry."""
        entry = self.config_entry
        # Built in one go: DeviceInfo is a TypedDict before HA 2027.1, a dataclass after.
        extra: dict[str, Any] = {}
        if mac := entry.data.get(CONF_MAC):
            extra["connections"] = {(CONNECTION_NETWORK_MAC, format_mac(mac))}
        if firmware := entry.data.get(CONF_FIRMWARE):
            extra["sw_version"] = firmware
        self.device_info = DeviceInfo(
            identifiers={(DOMAIN, self.device.mac_address)},
            name="Oxygen HRV X-Air",
            manufacturer="UAB Oxygen Group",
            **extra,
        )

    @callback
    def _async_schedule_rescan(self) -> None:
        """Look for the unit at a new IP address (rate limited).

        A unit found by discovery updates its entry's host and reloads it.
        """
        now = time.monotonic()
        if (
            self._last_rescan is not None
            and now - self._last_rescan < RESCAN_INTERVAL.total_seconds()
        ):
            return
        self._last_rescan = now

        async def _async_rescan() -> None:
            async_trigger_discovery(self.hass, await async_discover_devices(self.hass))

        self.config_entry.async_create_background_task(
            self.hass, _async_rescan(), f"{DOMAIN}-rescan"
        )

    @property
    def filter_intervals(self) -> IntervalSource:
        """The filter replacement intervals chosen in the entry's options."""
        return IntervalSource(
            self.config_entry.options.get(CONF_FILTER_INTERVALS, IntervalSource.STORE)
        )

    def is_on(self) -> bool:
        """Off if the power flag is 0 (sr0=0) or flow is 0 (vendor app's OFF)."""
        ga_data = self.device.ga_data
        return bool(ga_data.power_on()) and ga_data.flow() > 0

    async def async_turn_on(self, flow: int | None = None) -> None:
        """Power the device on, optionally at the given flow."""
        ga_data = self.device.ga_data
        if not ga_data.power_on():
            await self.device.turn_on()
        if flow is None and ga_data.flow() == 0:
            flow = DEFAULT_ON_FLOW
        if flow is not None:
            await self.device.set_target_flow(flow)
        await self.async_request_refresh()

    async def async_turn_off(self) -> None:
        """Power the device off; the controller stays reachable while off."""
        await self.device.turn_off()
        await self.async_request_refresh()

    async def _async_update_data(self):
        """Fetch data from API endpoint.

        Tolerate a few consecutive transient errors (keeping the last known
        state) before marking the device unavailable.
        """
        try:
            _LOGGER.debug("Updating oxygen state")
            async with timeout(10):
                await self.device.fetch_state()
            self._fail_count = 0
            return self.device
        except CannotConnect as err:
            self._fail_count += 1
            if self.data is not None and self._fail_count <= MAX_TRANSIENT_FAILURES:
                _LOGGER.warning(
                    "Oxygen HRV transient error %s/%s: %s",
                    self._fail_count,
                    MAX_TRANSIENT_FAILURES,
                    err,
                )
                return self.data
            self._async_schedule_rescan()
            raise UpdateFailed(
                f"Error communicating with Oxygen HRV API: {err}"
            ) from err
