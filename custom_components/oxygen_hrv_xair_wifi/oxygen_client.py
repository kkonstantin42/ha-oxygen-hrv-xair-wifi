"""Oxygen api."""

import logging

import httpx
from .oxygen_ga_parser import parse_ga
from .oxygen_ga_parser import GaData
from .const import LEGACY_MAC

from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


class OxygenHrvDevice:
    """Oxygen HRV API client."""

    device_connected: bool = False
    timeout_s: int = 3
    ga_data: GaData | None = None

    def __init__(
        self,
        host: str,
        client: httpx.AsyncClient,
        mac_address: str = LEGACY_MAC,
        firmware: str | None = None,
    ) -> None:
        self.host = "http://" + host.strip("/")
        self.client = client
        # Registry key: device identifier and entity unique_id prefix.
        self.mac_address = mac_address
        # Dongle firmware version from discovery; decides the cmd?GA layout.
        self.firmware = firmware
        self._mismatch_logged = False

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
            ga_data = parse_ga(response.text, self.firmware)
            ga_data.validate()
        except Exception as e:
            self.device_connected = False
            raise CannotConnect(
                "Failed to parse Oxygen HRV response from " + self.host
            ) from e
        if ga_data.firmware_mismatch and not self._mismatch_logged:
            self._mismatch_logged = True
            _LOGGER.warning(
                "Oxygen HRV at %s reports firmware %s but its status has %s fields;"
                " reading it as %s",
                self.host,
                self.firmware,
                len(ga_data.raw_list),
                ga_data.generation.name,
            )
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


class CannotConnect(HomeAssistantError):
    """Error to indicate we cannot connect."""
