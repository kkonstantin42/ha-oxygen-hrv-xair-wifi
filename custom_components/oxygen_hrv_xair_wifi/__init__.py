"""The oxygen_hrv integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import SOURCE_IGNORE, ConfigEntry
from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.httpx_client import get_async_client
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType

from .const import CONF_FIRMWARE, CONF_MAC, DOMAIN, ISSUE_TRACKER_URL
from .coordinator import OxygenHrvCoordinator
from .discovery import (
    OxygenDiscovery,
    async_discover_device,
    async_discover_devices,
    async_get_cached_discovery,
    async_trigger_discovery,
)
from .identity import async_apply_mac, entry_registry_key
from .oxygen_client import OxygenHrvDevice

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.CLIMATE,
    Platform.FAN,
    Platform.NUMBER,
    Platform.SWITCH,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Scan for units once Home Assistant has started.

    Finds additional units and units whose IP address changed; the coordinator
    rescans when a unit stops responding.
    """

    async def _async_scan() -> None:
        async_trigger_discovery(hass, await async_discover_devices(hass))

    @callback
    def _async_start_scan(hass: HomeAssistant) -> None:
        hass.async_create_background_task(_async_scan(), f"{DOMAIN}-discovery")

    async_at_started(hass, _async_start_scan)
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate old entries.

    1.1 -> 1.2: nothing to change offline. The real MAC needs the unit, so it is
    linked in async_setup_entry once the unit answers discovery.
    """
    if entry.version > 1:
        return False
    if entry.minor_version < 2:
        hass.config_entries.async_update_entry(entry, minor_version=2)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up oxygen_hrv from a config entry."""
    host = entry.data[CONF_HOST]
    hass.data.setdefault(DOMAIN, {})

    firmware = entry.data.get(CONF_FIRMWARE)
    found: OxygenDiscovery | None = None
    if CONF_MAC not in entry.data or not firmware:
        # Entry from before discovery, or the unit didn't answer it then: ask
        # before the first poll, since the firmware decides how cmd?GA is read.
        found = await _async_find_unit(hass, host)
        if found is not None and found.firmware:
            firmware = found.firmware

    device = OxygenHrvDevice(
        host, get_async_client(hass), entry_registry_key(entry), firmware
    )
    coordinator = OxygenHrvCoordinator(hass, entry, device)
    await coordinator.async_config_entry_first_refresh()

    if found is not None and CONF_MAC not in entry.data:
        # Linking is optional, so no failure here may stop setup: the entry then
        # keeps working on the legacy identifiers and retries on the next setup.
        try:
            await _async_link_mac(hass, entry, device, coordinator, found)
        except Exception:
            _LOGGER.exception(
                "Unexpected error while linking the Oxygen HRV at %s to its MAC"
                " address. The integration keeps working without it. Please report"
                " this at %s with this log message and your Home Assistant version",
                host,
                ISSUE_TRACKER_URL,
            )
    if firmware and firmware != entry.data.get(CONF_FIRMWARE):
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_FIRMWARE: firmware}
        )
        coordinator.update_device_info()

    hass.data[DOMAIN][entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def _async_find_unit(hass: HomeAssistant, host: str) -> OxygenDiscovery | None:
    """Ask the unit at host for its MAC and firmware; None if it doesn't answer.

    Never raises: the unit is still set up without them.
    """
    try:
        found = async_get_cached_discovery(hass, host) or await async_discover_device(
            hass, host
        )
    except OSError as err:
        _LOGGER.info(
            "Could not ask the Oxygen HRV at %s for its MAC address and firmware"
            " (%s); they stay unknown for now",
            host,
            err,
        )
        return None
    except Exception:
        _LOGGER.exception(
            "Unexpected error while asking the Oxygen HRV at %s for its MAC address"
            " and firmware. The integration keeps working without them. Please"
            " report this at %s with this log message and your Home Assistant"
            " version",
            host,
            ISSUE_TRACKER_URL,
        )
        return None
    if found is None:
        _LOGGER.info(
            "Oxygen HRV at %s did not answer discovery; its MAC address and"
            " firmware stay unknown for now",
            host,
        )
    return found


async def _async_link_mac(
    hass: HomeAssistant,
    entry: ConfigEntry,
    device: OxygenHrvDevice,
    coordinator: OxygenHrvCoordinator,
    found: OxygenDiscovery,
) -> None:
    """Link an entry without a MAC to the unit's real MAC."""
    ignored = hass.config_entries.async_entry_for_domain_unique_id(
        DOMAIN, format_mac(found.mac)
    )
    if ignored is not None and ignored.source == SOURCE_IGNORE:
        # The user once ignored this unit's discovery card; this entry is that unit.
        await hass.config_entries.async_remove(ignored.entry_id)
    if not async_apply_mac(hass, entry, found.mac):
        return
    device.mac_address = entry_registry_key(entry)
    coordinator.update_device_info()


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        hass.data[DOMAIN].pop(entry.entry_id)

    return unload_ok
