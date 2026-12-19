"""Config flow for oxygen_hrv integration."""

from __future__ import annotations

import ipaddress
import logging
from typing import Any, Self

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_DEVICE, CONF_HOST
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.httpx_client import get_async_client
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from homeassistant.helpers.typing import DiscoveryInfoType
import voluptuous as vol

from .const import CONF_FILTER_INTERVALS, CONF_FIRMWARE, CONF_MAC, DOMAIN
from .discovery import (
    OxygenDiscovery,
    async_cache_discovery,
    async_discover_device,
    async_discover_devices,
    normalize_mac,
)
from .filters import IntervalSource
from .identity import entry_registry_key
from .oxygen_client import CannotConnect, OxygenHrvDevice

_LOGGER = logging.getLogger(__name__)

TITLE = "Oxygen HRV"
MANUAL = "manual"


def is_ip_address(host: str) -> bool:
    """Return True if host is a plain IP address (no name, port or path)."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


async def validate_input(hass: HomeAssistant, host: str) -> None:
    """Raise CannotConnect if the unit at host does not answer cmd?GA."""
    await OxygenHrvDevice(host, get_async_client(hass)).fetch_state()


class ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for oxygen_hrv."""

    VERSION = 1
    MINOR_VERSION = 2

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowHandler:
        return OptionsFlowHandler()

    host: str | None = None

    def __init__(self) -> None:
        """Initialize the flow."""
        self._discovered: dict[str, OxygenDiscovery] = {}
        self._discovery: OxygenDiscovery | None = None
        self._reconfigure_found_host: str | None = None
        self._probed_host: str | None = None

    def is_matching(self, other_flow: Self) -> bool:
        """Return True if other_flow is for the same unit."""
        return other_flow.host == self.host

    def _async_update_legacy_entry(
        self, mac: str, host: str, *, unit_moved: bool = False
    ) -> bool:
        """Return True if a pre-discovery entry (no MAC yet) already covers this unit.

        That entry still uses the legacy key; if it equals this MAC, the host
        matches, or it is the only such entry and can't reach its unit, adding the
        unit again would duplicate its entities. Point the old entry at the host and
        let its setup link the MAC instead.
        """
        unlinked = [
            entry
            for entry in self._async_current_entries(include_ignore=False)
            if CONF_MAC not in entry.data
        ]
        for entry in unlinked:
            if (
                entry.data.get(CONF_HOST) == host
                or entry_registry_key(entry) == mac
                # Background discovery only: releases before discovery gave every
                # unit the same key, so a setup had one unit. If that entry can't
                # reach its unit, the unit found elsewhere is it, at a new IP.
                or (
                    unit_moved
                    and len(unlinked) == 1
                    and is_ip_address(entry.data.get(CONF_HOST, ""))
                    and self._async_entry_unreachable(entry)
                )
            ):
                async_cache_discovery(
                    self.hass, OxygenDiscovery(host, mac, self._firmware_for(mac))
                )
                if entry.data.get(CONF_HOST) != host and is_ip_address(
                    entry.data.get(CONF_HOST, "")
                ):
                    self.hass.config_entries.async_update_entry(
                        entry, data={**entry.data, CONF_HOST: host}
                    )
                if entry.state in (
                    ConfigEntryState.LOADED,
                    ConfigEntryState.SETUP_RETRY,
                ):
                    self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return True
        return False

    @callback
    def _async_entry_unreachable(self, entry: ConfigEntry) -> bool:
        """Return True if the entry is set up but can't reach its unit."""
        if entry.state is ConfigEntryState.SETUP_RETRY:
            return True
        if entry.state is not ConfigEntryState.LOADED:
            return False  # e.g. disabled by the user
        coordinator = self.hass.data.get(DOMAIN, {}).get(entry.entry_id)
        return coordinator is not None and not coordinator.last_update_success

    @callback
    def _host_update(self, host: str) -> dict[str, Any]:
        """Return the update that follows the unit to host, if the entry allows it.

        Only an entry whose host is a plain IP address follows the unit. A host
        name, or an address with a port, is the user's choice and is kept.
        """
        entry = self.hass.config_entries.async_entry_for_domain_unique_id(
            DOMAIN, self.unique_id
        )
        if entry is not None and not is_ip_address(entry.data.get(CONF_HOST, "")):
            return {}
        return {CONF_HOST: host}

    def _firmware_for(self, mac: str) -> str:
        if self._discovery is not None and self._discovery.mac == mac:
            return self._discovery.firmware
        if (found := self._discovered.get(format_mac(mac))) is not None:
            return found.firmware
        return ""

    async def _async_finish(
        self, host: str, mac: str, firmware: str | None
    ) -> ConfigFlowResult:
        """Create the entry for a unit whose MAC is known."""
        await self.async_set_unique_id(format_mac(mac), raise_on_progress=False)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        if self._async_update_legacy_entry(mac, host):
            return self.async_abort(reason="already_configured")
        data = {CONF_HOST: host, CONF_MAC: mac}
        if firmware:
            data[CONF_FIRMWARE] = firmware
        return self.async_create_entry(title=TITLE, data=data)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Scan the network, then offer the units found or manual entry."""
        configured_ids = self._async_current_ids(include_ignore=False)
        configured_hosts = {
            entry.data.get(CONF_HOST)
            for entry in self._async_current_entries(include_ignore=False)
        }
        self._discovered = {
            format_mac(device.mac): device
            for device in await async_discover_devices(self.hass)
            if format_mac(device.mac) not in configured_ids
            and device.host not in configured_hosts
        }
        if not self._discovered:
            return await self.async_step_manual()
        return await self.async_step_pick_device()

    async def async_step_pick_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick a discovered unit, or go to manual entry."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if (choice := user_input[CONF_DEVICE]) == MANUAL:
                return await self.async_step_manual()
            device = self._discovered[choice]
            try:
                await validate_input(self.hass, device.host)
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except Exception:  # pylint: disable=broad-except
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"
            else:
                # The card may predate the old entry failing (its first setup
                # was still running): check again before adding a duplicate.
                if self._async_update_legacy_entry(
                    device.mac, device.host, unit_moved=True
                ):
                    return self.async_abort(reason="already_configured")
                return await self._async_finish(
                    device.host, device.mac, device.firmware
                )

        options = {
            mac: f"{device.host} (MAC {device.mac}, firmware {device.firmware})"
            for mac, device in self._discovered.items()
        }
        options[MANUAL] = "Enter IP address manually"
        return self.async_show_form(
            step_id="pick_device",
            data_schema=vol.Schema({vol.Required(CONF_DEVICE): vol.In(options)}),
            errors=errors,
        )

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Enter the IP address; the unit is asked for its MAC."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            if (error := await self._async_check_host(host)) is not None:
                errors["base"] = error
            elif (found := await async_discover_device(self.hass, host)) is not None:
                self._discovery = found
                return await self._async_finish(host, found.mac, found.firmware)
            else:
                self._probed_host = host
                return await self.async_step_manual_mac()

        schema = vol.Schema({vol.Required(CONF_HOST): str})
        return self.async_show_form(
            step_id="manual",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or {}),
            errors=errors,
        )

    async def async_step_manual_mac(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The unit answers but didn't report its MAC: ask for it."""
        host = self._probed_host
        assert host is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            if (mac := normalize_mac(user_input[CONF_MAC])) is None:
                errors[CONF_MAC] = "invalid_mac"
            else:
                return await self._async_finish(host, mac, None)

        schema = vol.Schema({vol.Required(CONF_MAC): str})
        return self.async_show_form(
            step_id="manual_mac",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or {}),
            description_placeholders={"host": host},
            errors=errors,
        )

    async def _async_check_host(self, host: str) -> str | None:
        """Return an error key if the unit at host doesn't answer cmd?GA."""
        try:
            await validate_input(self.hass, host)
        except CannotConnect:
            return "cannot_connect"
        except Exception:  # pylint: disable=broad-except
            _LOGGER.exception("Unexpected exception")
            return "unknown"
        return None

    async def async_step_integration_discovery(
        self, discovery_info: DiscoveryInfoType
    ) -> ConfigFlowResult:
        """Handle a unit found by the background scan."""
        device = OxygenDiscovery(
            host=discovery_info[CONF_HOST],
            mac=discovery_info[CONF_MAC],
            firmware=discovery_info.get(CONF_FIRMWARE, ""),
        )
        await self.async_set_unique_id(format_mac(device.mac))
        updates = self._host_update(device.host)
        if device.firmware:
            updates[CONF_FIRMWARE] = device.firmware
        self._abort_if_unique_id_configured(updates=updates)
        self._discovery = device
        if self._async_update_legacy_entry(device.mac, device.host, unit_moved=True):
            return self.async_abort(reason="already_configured")

        self.host = device.host
        if self.hass.config_entries.flow.async_has_matching_flow(self):
            return self.async_abort(reason="already_in_progress")
        self.context["title_placeholders"] = {"name": f"{TITLE} ({device.host})"}
        return await self.async_step_discovery_confirm()

    async def async_step_dhcp(
        self, discovery_info: DhcpServiceInfo
    ) -> ConfigFlowResult:
        """Follow a DHCP address change of an already registered unit."""
        mac = normalize_mac(discovery_info.macaddress)
        if mac is None:
            return self.async_abort(reason="unknown_device")
        await self.async_set_unique_id(format_mac(mac))
        self._abort_if_unique_id_configured(
            updates=self._host_update(discovery_info.ip)
        )
        # The matcher only covers registered devices, which have an entry.
        return self.async_abort(reason="unknown_device")

    async def async_step_discovery_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm adding a discovered unit."""
        device = self._discovery
        assert device is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await validate_input(self.hass, device.host)
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except Exception:  # pylint: disable=broad-except
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"
            else:
                # The card may predate the old entry failing (its first setup
                # was still running): check again before adding a duplicate.
                if self._async_update_legacy_entry(
                    device.mac, device.host, unit_moved=True
                ):
                    return self.async_abort(reason="already_configured")
                return await self._async_finish(
                    device.host, device.mac, device.firmware
                )

        return self.async_show_form(
            step_id="discovery_confirm",
            description_placeholders={
                "host": device.host,
                "mac": device.mac,
                "firmware": device.firmware,
            },
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the host (e.g. after an IP change); scans for the unit first."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()
        entry_mac: str | None = entry.data.get(CONF_MAC)

        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            if (error := await self._async_check_host(host)) is not None:
                errors["base"] = error
            else:
                found = await async_discover_device(self.hass, host)
                if found is None and not entry_mac:
                    # Not linked to a MAC yet and the unit didn't report it.
                    self._probed_host = host
                    return await self.async_step_reconfigure_mac()
                return await self._async_finish_reconfigure(entry, host, found, None)

        if user_input is None and entry_mac:
            # Scan once per flow; an error redisplay keeps the result.
            for device in await async_discover_devices(self.hass):
                if device.mac == entry_mac:
                    self._reconfigure_found_host = device.host
                    break
        suggested: dict[str, Any] = user_input or {
            CONF_HOST: self._reconfigure_found_host or entry.data[CONF_HOST]
        }
        discovered_host = self._reconfigure_found_host or "-"

        schema = vol.Schema({vol.Required(CONF_HOST): str})
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            description_placeholders={
                "mac": entry_mac or "not known yet",
                "current_host": entry.data[CONF_HOST],
                "discovered_host": discovered_host,
            },
            errors=errors,
        )

    async def async_step_reconfigure_mac(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Optionally link an entry without a MAC when the unit didn't report it."""
        host = self._probed_host
        assert host is not None
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            typed = (user_input.get(CONF_MAC) or "").strip()
            mac = normalize_mac(typed) if typed else None
            if typed and mac is None:
                errors[CONF_MAC] = "invalid_mac"
            else:
                return await self._async_finish_reconfigure(entry, host, None, mac)

        schema = vol.Schema({vol.Optional(CONF_MAC): str})
        return self.async_show_form(
            step_id="reconfigure_mac",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or {}),
            description_placeholders={"host": host},
            errors=errors,
        )

    async def _async_finish_reconfigure(
        self,
        entry: ConfigEntry,
        host: str,
        found: OxygenDiscovery | None,
        typed_mac: str | None,
    ) -> ConfigFlowResult:
        data_updates: dict[str, Any] = {CONF_HOST: host}
        if found is not None:
            if entry.unique_id is not None:
                await self.async_set_unique_id(format_mac(found.mac))
                self._abort_if_unique_id_mismatch(reason="wrong_device")
            if found.firmware:
                data_updates[CONF_FIRMWARE] = found.firmware
        mac = found.mac if found is not None else typed_mac
        if mac is not None and CONF_MAC not in entry.data:
            # The MAC is linked (and registries re-keyed) by setup after the
            # reload, before any entity is created.
            async_cache_discovery(
                self.hass,
                OxygenDiscovery(host, mac, found.firmware if found else ""),
            )
        return self.async_update_reload_and_abort(entry, data_updates=data_updates)


class OptionsFlowHandler(OptionsFlowWithReload):
    """Integration settings; saving reloads the entry."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_FILTER_INTERVALS,
                    default=self.config_entry.options.get(
                        CONF_FILTER_INTERVALS, IntervalSource.STORE
                    ),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=[str(source) for source in IntervalSource],
                        translation_key=CONF_FILTER_INTERVALS,
                        mode=SelectSelectorMode.LIST,
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
