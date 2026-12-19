"""Oxygen api."""

import httpx
from .oxygen_ga_parser import parse_ga
from .oxygen_ga_parser import GaData
from .const import LEGACY_MAC
from .filters import FilterSide, FilterType

from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN


class OxygenHrvDevice:
    """Oxygen HRV API client."""

    device_connected: bool = False
    timeout_s: int = 3
    ga_data: GaData | None = None

    def __init__(
        self, host: str, client: httpx.AsyncClient, mac_address: str = LEGACY_MAC
    ) -> None:
        self.host = "http://" + host.strip("/")
        self.client = client
        # Registry key: device identifier and entity unique_id prefix.
        self.mac_address = mac_address

    async def fetch_state(self) -> None:
        try:
            response = await self.client.get(
                self.host + "/cmd?GA", timeout=self.timeout_s
            )
            response.raise_for_status()
        except httpx.HTTPError as e:
            self.device_connected = False
            raise CannotConnect(
                "Failed to connect to Oxygen HRV at " + self.host
            ) from e
        try:
            ga_data = parse_ga(response.text)
            ga_data.validate()
        except Exception as e:
            self.device_connected = False
            raise CannotConnect(
                "Failed to parse Oxygen HRV response from " + self.host
            ) from e
        self.ga_data = ga_data
        self.device_connected = True

    async def _send(self, cmd: str) -> None:
        """Send a command, raising CannotConnect on network or HTTP errors."""
        try:
            response = await self.client.get(
                self.host + "/cmd?" + cmd, timeout=self.timeout_s
            )
            response.raise_for_status()
        except httpx.HTTPError as e:
            raise CannotConnect(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"host": self.host},
            ) from e

    async def set_target_temp(self, target_temp: str | float):
        await self._send("sr2=" + str(target_temp))

    async def set_target_flow(self, target_flow: str | float):
        await self._send("sr1=" + str(target_flow))

    async def turn_on(self):
        await self._send("sr0=1")

    async def turn_off(self):
        await self._send("sr0=0")

    async def start_boost(self):
        await self._send("sc73=1")

    async def stop_boost(self):
        await self._send("sc74=1")

    async def set_boost_flow(self, target_flow: str | float):
        await self._send("sr12=" + str(target_flow))

    async def set_boost_time(self, time_minutes: str | int):
        await self._send("sr13=" + str(time_minutes))

    async def set_filter_type(self, side: FilterSide, filter_type: FilterType):
        await self._send(f"{side.type_command}={side.code_for(filter_type)}")

    async def reset_filter(self, side: FilterSide):
        """Mark the filter as replaced: the unit restarts its hour counter."""
        await self._send(f"{side.reset_command}=1")


class CannotConnect(HomeAssistantError):
    """Error to indicate we cannot connect."""
