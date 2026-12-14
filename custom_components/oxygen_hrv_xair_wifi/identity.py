"""Device identity: link an entry to its real MAC without losing entities.

Entries created before discovery existed have no MAC and used LEGACY_MAC for the
device identifier and every entity unique_id. When the real MAC becomes known it is
written to the entry, and when it differs from the key in use, the existing
registry rows are re-keyed in place, so entity_id, history and customisations stay.
"""

from __future__ import annotations

from collections.abc import Callable
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import (
    device_registry as dr,
)
from homeassistant.helpers import (
    entity_registry as er,
)
from homeassistant.helpers import (
    issue_registry as ir,
)

from .const import CONF_MAC, DOMAIN, LEGACY_MAC

_LOGGER = logging.getLogger(__name__)

ISSUE_MAC_CONFLICT = "mac_conflict"


def entry_registry_key(entry: ConfigEntry) -> str:
    """Return the MAC used for this entry's device identifier and unique_ids."""
    return entry.data.get(CONF_MAC) or LEGACY_MAC


def _async_entry_device(
    dev_reg: dr.DeviceRegistry, entry: ConfigEntry, identifier: tuple[str, str]
) -> tuple[dr.DeviceEntry | None, bool]:
    """Return the entry's device with this identifier, and whether it is shared.

    HA 2026.11+ gives every config entry its own devices; older versions share one
    device between entries with the same identifier (DeviceEntry.config_entries).
    """
    if hasattr(dev_reg, "async_get_device_by_identifier"):
        return dev_reg.async_get_device_by_identifier(identifier, entry.entry_id), False
    device = dev_reg.async_get_device(identifiers={identifier})
    if device is None or entry.entry_id not in device.config_entries:
        return None, False
    return device, len(device.config_entries) > 1


def _issue_id(entry: ConfigEntry) -> str:
    return f"{ISSUE_MAC_CONFLICT}_{entry.entry_id}"


@callback
def _async_conflict(
    hass: HomeAssistant, entry: ConfigEntry, mac: str, why: str
) -> None:
    _LOGGER.warning(
        "Not linking Oxygen HRV entry '%s' to MAC %s: %s", entry.title, mac, why
    )
    ir.async_create_issue(
        hass,
        DOMAIN,
        _issue_id(entry),
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_MAC_CONFLICT,
        translation_placeholders={"title": entry.title, "mac": mac},
    )


@callback
def async_apply_mac(hass: HomeAssistant, entry: ConfigEntry, mac: str) -> bool:
    """Record the real MAC on the entry, re-keying registry rows if needed.

    Must run before the entry's platforms are set up. Returns True when the entry
    now carries the MAC. Either everything is re-keyed or nothing is: if a
    registry update fails halfway, the rows already changed are restored before
    the error is raised, so the entry keeps working on its old key.
    """
    mac = mac.upper()
    new_prefix = dr.format_mac(mac)

    other = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, new_prefix)
    if other is not None and other.entry_id != entry.entry_id:
        # Same unit configured twice. Setting the same unique_id on two entries makes
        # HA remove one of them on the next start, so leave this entry alone.
        _async_conflict(hass, entry, mac, f"entry '{other.title}' already uses it")
        return False

    old_key = entry_registry_key(entry)
    old_prefix = dr.format_mac(old_key)
    if old_prefix != new_prefix:
        ent_reg = er.async_get(hass)
        plan: dict[str, str] = {}
        for reg_entry in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
            if reg_entry.unique_id.startswith(f"{old_prefix}-"):
                plan[reg_entry.entity_id] = (
                    new_prefix + reg_entry.unique_id[len(old_prefix) :]
                )
        for entity_id, new_unique_id in plan.items():
            taken = ent_reg.async_get_entity_id(
                entity_id.split(".", 1)[0], DOMAIN, new_unique_id
            )
            if taken is not None and taken != entity_id:
                _async_conflict(
                    hass, entry, mac, f"unique_id {new_unique_id} is used by {taken}"
                )
                return False

        dev_reg = dr.async_get(hass)
        device, shared = _async_entry_device(dev_reg, entry, (DOMAIN, old_key.upper()))
        undo: list[Callable[[], object]] = []
        try:
            if device is not None and not shared:
                _async_rekey_device(dev_reg, device, mac, new_prefix)
                undo.append(
                    lambda: dev_reg.async_update_device(
                        device.id,
                        new_identifiers=device.identifiers,
                        new_connections=device.connections,
                    )
                )
            for entity_id, new_unique_id in plan.items():
                old_unique_id = ent_reg.async_get(entity_id).unique_id
                ent_reg.async_update_entity(entity_id, new_unique_id=new_unique_id)
                undo.append(
                    lambda entity_id=entity_id, old_unique_id=old_unique_id: (
                        ent_reg.async_update_entity(
                            entity_id, new_unique_id=old_unique_id
                        )
                    )
                )
            if device is not None and shared:
                # HA < 2026.11: legacy device shared by several entries (two units
                # configured with the hard-coded MAC): this entry gets its own device.
                dev_reg.async_update_device(
                    device.id, remove_config_entry_id=entry.entry_id
                )
        except Exception:
            for step in reversed(undo):
                try:
                    step()
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("Could not undo a partial Oxygen HRV re-key")
            raise
        _LOGGER.info(
            "Re-keyed Oxygen HRV entry '%s' from %s to %s (%d entities)",
            entry.title,
            old_key,
            mac,
            len(plan),
        )

    ir.async_delete_issue(hass, DOMAIN, _issue_id(entry))
    hass.config_entries.async_update_entry(
        entry, unique_id=new_prefix, data={**entry.data, CONF_MAC: mac}
    )
    return True


@callback
def _async_rekey_device(
    dev_reg: dr.DeviceRegistry, device: dr.DeviceEntry, mac: str, new_prefix: str
) -> None:
    """Give the entry's device the real MAC as identifier and, if free, connection.

    Another integration (e.g. a router's device tracker) may already have a device
    with this MAC as its connection; the identifier alone is enough then.
    """
    try:
        dev_reg.async_update_device(
            device.id,
            new_identifiers={(DOMAIN, mac)},
            new_connections=device.connections
            | {(dr.CONNECTION_NETWORK_MAC, new_prefix)},
        )
    except dr.DeviceConnectionCollisionError:
        _LOGGER.debug("MAC %s is already a connection of another device", mac)
        dev_reg.async_update_device(device.id, new_identifiers={(DOMAIN, mac)})
