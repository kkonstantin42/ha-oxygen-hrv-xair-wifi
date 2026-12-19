"""Migration of pre-discovery entries to the unit's real MAC."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.config_entries import SOURCE_IGNORE, ConfigEntryState
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
)
from homeassistant.helpers import (
    device_registry as dr,
)
from homeassistant.helpers import (
    entity_registry as er,
)
from homeassistant.helpers import (
    issue_registry as ir,
)
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.oxygen_hrv_xair_wifi.const import (
    CONF_MAC,
    DOMAIN,
    ISSUE_TRACKER_URL,
    LEGACY_MAC,
)
from custom_components.oxygen_hrv_xair_wifi.identity import async_apply_mac

from .conftest import FIRMWARE, HOST, OTHER_MAC, REAL_MAC, FakeNetwork

LEGACY_PREFIX = dr.format_mac(LEGACY_MAC)
# (domain, unique_id suffix, entity_id) exactly as created by releases <= 0.2.x
LEGACY_ENTITIES = [
    ("climate", "climate", "climate.oxygen_hrv_xair_wifi"),
    ("fan", "fan", "fan.oxygen_hrv_xair_wifi"),
    ("number", "boostflow", "number.oxygen_hrv_xair_wifi_boost_flow"),
    ("number", "boosttime", "number.oxygen_hrv_xair_wifi_boost_time_minutes"),
    ("switch", "boostenabled", "switch.oxygen_hrv_xair_wifi_boost_enabled"),
]


def legacy_entry(hass: HomeAssistant, host: str = HOST) -> MockConfigEntry:
    """Add a 1.1 entry plus the device and entities an old release registered."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Oxygen HRV",
        data={CONF_HOST: host},
        version=1,
        minor_version=1,
        unique_id=None,
    )
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, LEGACY_MAC)},
        name="Oxygen HRV X-Air",
        manufacturer="UAB Oxygen Group",
    )
    ent_reg = er.async_get(hass)
    for domain, suffix, entity_id in LEGACY_ENTITIES:
        if ent_reg.async_get(entity_id):
            continue
        ent_reg.async_get_or_create(
            domain,
            DOMAIN,
            f"{LEGACY_PREFIX}-{suffix}",
            config_entry=entry,
            device_id=device.id,
            suggested_object_id=entity_id.split(".", 1)[1],
        )
    return entry


def entry_devices(hass: HomeAssistant, entry: MockConfigEntry) -> list[dr.DeviceEntry]:
    return dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)


# unique_id suffixes of the entities added after releases <= 0.2.x
NEW_SUFFIXES = [
    f"{side}_{key}"
    for side in ("supply", "exhaust")
    for key in (
        "filter_used",
        "filter_hours_used",
        "filter_hours_remaining",
        "filter_interval",
        "filter_type",
        "filter_reset",
    )
]
LEGACY_SUFFIXES = {suffix for _, suffix, _ in LEGACY_ENTITIES}


def snapshot(
    hass: HomeAssistant, entry: MockConfigEntry, legacy_only: bool = True
) -> dict[str, tuple]:
    """entity_id -> (registry id, unique_id, device_id) of the entry's entities.

    By default only the entities old releases had, which the upgrade must keep.
    """
    return {
        e.entity_id: (e.id, e.unique_id, e.device_id)
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if not legacy_only or e.unique_id.rpartition("-")[2] in LEGACY_SUFFIXES
    }


async def setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


async def test_real_mac_equals_legacy_is_noop(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """The maintainer's unit: nothing is re-keyed, the entry just learns its MAC."""
    fake_net.add(mac=REAL_MAC)
    entry = legacy_entry(hass)
    before = snapshot(hass, entry)

    await setup(hass, entry)

    assert snapshot(hass, entry) == before
    assert entry.unique_id == dr.format_mac(REAL_MAC)
    assert entry.data[CONF_MAC] == REAL_MAC
    assert entry.minor_version == 2
    [device] = entry_devices(hass, entry)
    assert device.identifiers == {(DOMAIN, REAL_MAC)}
    assert (dr.CONNECTION_NETWORK_MAC, dr.format_mac(REAL_MAC)) in device.connections
    assert device.sw_version == FIRMWARE


async def test_rekey_keeps_entities_and_customisations(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """Real MAC differs: rows are re-keyed in place, nothing else changes."""
    fake_net.add(mac=OTHER_MAC)
    entry = legacy_entry(hass)
    ent_reg, dev_reg = er.async_get(hass), dr.async_get(hass)
    area = ar.async_get(hass).async_create("Attic")

    # User customisations made on the old release.
    ent_reg.async_update_entity(
        "climate.oxygen_hrv_xair_wifi", new_entity_id="climate.living_hrv"
    )
    ent_reg.async_update_entity(
        "fan.oxygen_hrv_xair_wifi", name="Ventilation", icon="mdi:air-filter"
    )
    ent_reg.async_update_entity(
        "number.oxygen_hrv_xair_wifi_boost_time_minutes",
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    ent_reg.async_update_entity(
        "switch.oxygen_hrv_xair_wifi_boost_enabled",
        hidden_by=er.RegistryEntryHider.USER,
    )
    [old_device] = entry_devices(hass, entry)
    dev_reg.async_update_device(old_device.id, name_by_user="HRV", area_id=area.id)
    before = snapshot(hass, entry)

    await setup(hass, entry)

    after = snapshot(hass, entry)
    assert after.keys() == before.keys()  # same entity_ids, no "_2" duplicates
    new_prefix = dr.format_mac(OTHER_MAC)
    for entity_id, (reg_id, unique_id, device_id) in before.items():
        assert after[entity_id] == (
            reg_id,
            unique_id.replace(LEGACY_PREFIX, new_prefix),
            device_id,
        )
    fan = ent_reg.async_get("fan.oxygen_hrv_xair_wifi")
    assert (fan.name, fan.icon) == ("Ventilation", "mdi:air-filter")
    assert (
        ent_reg.async_get("number.oxygen_hrv_xair_wifi_boost_time_minutes").disabled_by
        is er.RegistryEntryDisabler.USER
    )
    assert (
        ent_reg.async_get("switch.oxygen_hrv_xair_wifi_boost_enabled").hidden_by
        is er.RegistryEntryHider.USER
    )

    [device] = entry_devices(hass, entry)
    assert device.id == old_device.id
    assert device.identifiers == {(DOMAIN, OTHER_MAC)}
    assert (dr.CONNECTION_NETWORK_MAC, new_prefix) in device.connections
    assert (device.name_by_user, device.area_id) == ("HRV", area.id)
    assert entry.unique_id == new_prefix
    assert hass.states.get("climate.living_hrv") is not None

    # Restarting (reloading) changes nothing any more.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert snapshot(hass, entry) == after
    assert [d.id for d in entry_devices(hass, entry)] == [old_device.id]


async def test_unreachable_at_upgrade_then_linked_later(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """No discovery reply: keep the legacy key; link once the unit answers."""
    entry = legacy_entry(hass)
    before = snapshot(hass, entry)

    await setup(hass, entry)

    assert snapshot(hass, entry) == before
    assert entry.unique_id is None
    assert CONF_MAC not in entry.data
    assert entry.minor_version == 2
    assert hass.states.get("fan.oxygen_hrv_xair_wifi") is not None

    fake_net.add(mac=OTHER_MAC)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.unique_id == dr.format_mac(OTHER_MAC)
    assert {uid for _, uid, _ in snapshot(hass, entry).values()} == {
        f"{dr.format_mac(OTHER_MAC)}-{suffix}" for _, suffix, _ in LEGACY_ENTITIES
    }


async def test_linked_later_keeps_filter_entities_and_customisations(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """Upgraded while discovery is down, linked later: all 17 entities keep their IDs."""
    entry = legacy_entry(hass)
    await setup(hass, entry)
    ent_reg = er.async_get(hass)
    assert entry.unique_id is None
    ent_reg.async_update_entity(
        "sensor.oxygen_hrv_x_air_supply_filter_used", name="Supply wear"
    )
    ent_reg.async_update_entity(
        "button.oxygen_hrv_x_air_reset_supply_filter", disabled_by=None
    )
    before = snapshot(hass, entry, legacy_only=False)
    assert len(before) == len(LEGACY_ENTITIES) + len(NEW_SUFFIXES)

    fake_net.add(mac=OTHER_MAC)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    after = snapshot(hass, entry, legacy_only=False)
    assert after.keys() == before.keys()  # same entity_ids, no "_2" duplicates
    for entity_id, (reg_id, unique_id, device_id) in before.items():
        assert after[entity_id] == (
            reg_id,
            unique_id.replace(LEGACY_PREFIX, dr.format_mac(OTHER_MAC)),
            device_id,
        )
    assert (
        ent_reg.async_get("sensor.oxygen_hrv_x_air_supply_filter_used").name
        == "Supply wear"
    )
    button = ent_reg.async_get("button.oxygen_hrv_x_air_reset_supply_filter")
    assert button.disabled_by is None
    assert hass.states.get(button.entity_id) is not None
    assert (
        ent_reg.async_get("button.oxygen_hrv_x_air_reset_exhaust_filter").disabled_by
        is er.RegistryEntryDisabler.INTEGRATION
    )


async def test_link_error_keeps_entry_working(
    hass: HomeAssistant, fake_net: FakeNetwork, caplog: pytest.LogCaptureFixture
) -> None:
    """A bug while linking is logged with a request to report it; setup goes on."""
    fake_net.add(mac=OTHER_MAC)
    entry = legacy_entry(hass)
    before = snapshot(hass, entry)

    with patch(
        "custom_components.oxygen_hrv_xair_wifi.async_apply_mac",
        side_effect=RuntimeError("boom"),
    ):
        await setup(hass, entry)

    assert snapshot(hass, entry) == before
    assert CONF_MAC not in entry.data
    assert hass.states.get("fan.oxygen_hrv_xair_wifi") is not None
    assert "Please report this at" in caplog.text
    assert ISSUE_TRACKER_URL in caplog.text
    assert "RuntimeError: boom" in caplog.text


async def test_link_network_error_is_not_reported(
    hass: HomeAssistant, fake_net: FakeNetwork, caplog: pytest.LogCaptureFixture
) -> None:
    """A network error while probing is expected: no request to report it."""
    entry = legacy_entry(hass)
    before = snapshot(hass, entry)

    with patch(
        "custom_components.oxygen_hrv_xair_wifi.async_discover_device",
        side_effect=OSError("network unreachable"),
    ):
        await setup(hass, entry)

    assert snapshot(hass, entry) == before
    assert CONF_MAC not in entry.data
    assert "network unreachable" in caplog.text
    assert ISSUE_TRACKER_URL not in caplog.text


async def test_partial_rekey_is_rolled_back(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """A registry failure halfway leaves the entry fully on its old key."""
    fake_net.add(mac=OTHER_MAC)
    entry = legacy_entry(hass)
    before = snapshot(hass, entry)
    [device_before] = entry_devices(hass, entry)
    ent_reg = er.async_get(hass)
    real_update = ent_reg.async_update_entity
    calls = 0

    def flaky_update(entity_id, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise RuntimeError("registry broke")
        return real_update(entity_id, **kwargs)

    with patch.object(ent_reg, "async_update_entity", side_effect=flaky_update):
        await setup(hass, entry)

    assert snapshot(hass, entry) == before
    assert CONF_MAC not in entry.data
    [device] = entry_devices(hass, entry)
    assert device.id == device_before.id
    assert device.identifiers == {(DOMAIN, LEGACY_MAC)}
    # No duplicates: exactly the original entities exist.
    assert sorted(
        s.entity_id for s in hass.states.async_all() if s.entity_id in before
    ) == sorted(before)
    assert not [s for s in hass.states.async_all() if s.entity_id.endswith("_2")]

    # Linking succeeds on the next setup.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.data[CONF_MAC] == OTHER_MAC


async def test_mac_already_connection_of_other_device(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """A router device owning the MAC as connection doesn't stop the re-key."""
    fake_net.add(mac=OTHER_MAC)
    entry = legacy_entry(hass)
    before = snapshot(hass, entry)
    dev_reg = dr.async_get(hass)
    real_update = dev_reg.async_update_device

    def update(device_id, **kwargs):
        if "new_connections" in kwargs:
            raise dr.DeviceConnectionCollisionError(
                kwargs["new_connections"], device_id
            )
        return real_update(device_id, **kwargs)

    with patch.object(dev_reg, "async_update_device", side_effect=update):
        assert async_apply_mac(hass, entry, OTHER_MAC)

    [device] = entry_devices(hass, entry)
    assert device.identifiers == {(DOMAIN, OTHER_MAC)}
    assert {e: (i, d) for e, (i, _, d) in snapshot(hass, entry).items()} == {
        e: (i, d) for e, (i, _, d) in before.items()
    }


async def test_ignored_discovery_does_not_block_linking(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """An ignored discovery card of the same unit is removed, then linking runs."""
    fake_net.add(mac=OTHER_MAC)
    ignored = MockConfigEntry(
        domain=DOMAIN,
        source=SOURCE_IGNORE,
        unique_id=dr.format_mac(OTHER_MAC),
        data={},
    )
    ignored.add_to_hass(hass)
    entry = legacy_entry(hass)

    await setup(hass, entry)

    assert entry.data[CONF_MAC] == OTHER_MAC
    assert hass.config_entries.async_get_entry(ignored.entry_id) is None
    assert not ir.async_get(hass).issues


async def test_unit_offline_retries_setup(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """HTTP unreachable: setup retries and nothing is touched."""
    fake_net.unreachable.add(HOST)
    entry = legacy_entry(hass)
    before = snapshot(hass, entry)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert snapshot(hass, entry) == before


async def test_same_unit_twice_does_not_collide(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """Another entry already owns the MAC: no unique_id, issue raised."""
    fake_net.add(mac=OTHER_MAC)
    MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: "192.168.1.50", CONF_MAC: OTHER_MAC},
        unique_id=dr.format_mac(OTHER_MAC),
        version=1,
        minor_version=2,
    ).add_to_hass(hass)
    entry = legacy_entry(hass)
    before = snapshot(hass, entry)

    await setup(hass, entry)

    assert entry.unique_id is None
    assert snapshot(hass, entry) == before
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"mac_conflict_{entry.entry_id}")


async def test_two_legacy_entries(hass: HomeAssistant, fake_net: FakeNetwork) -> None:
    """Two units added on an old release shared one device and one entity set."""
    fake_net.add(host=HOST, mac=REAL_MAC)
    fake_net.add(host="192.168.1.7", mac=OTHER_MAC)
    first = legacy_entry(hass)
    second = legacy_entry(hass, host="192.168.1.7")
    first_before = snapshot(hass, first)

    await setup(hass, first)  # loads the integration: sets up both entries
    assert second.state is ConfigEntryState.LOADED

    assert snapshot(hass, first) == first_before  # REAL_MAC == legacy key
    assert first.unique_id == dr.format_mac(REAL_MAC)
    assert second.unique_id == dr.format_mac(OTHER_MAC)
    # HA >= 2026.11 owns one device per entry (re-keyed); older HA detaches the
    # second entry from the shared device and creates a new one. Either way:
    assert [d.identifiers for d in entry_devices(hass, first)] == [{(DOMAIN, REAL_MAC)}]
    assert [d.identifiers for d in entry_devices(hass, second)] == [
        {(DOMAIN, OTHER_MAC)}
    ]
    assert len(snapshot(hass, second)) == len(LEGACY_ENTITIES)


@pytest.mark.parametrize("reply", [True, False])
async def test_new_entry_is_not_rekeyed(
    hass: HomeAssistant, fake_net: FakeNetwork, reply: bool
) -> None:
    """A 1.2 entry with a MAC never probes or re-keys."""
    if reply:
        fake_net.add(mac=OTHER_MAC)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: HOST, CONF_MAC: OTHER_MAC},
        unique_id=dr.format_mac(OTHER_MAC),
        version=1,
        minor_version=2,
    )
    entry.add_to_hass(hass)

    await setup(hass, entry)

    unique_ids = [
        uid for _, uid, _ in snapshot(hass, entry, legacy_only=False).values()
    ]
    assert sorted(unique_ids) == sorted(
        f"{dr.format_mac(OTHER_MAC)}-{suffix}"
        for suffix in [*LEGACY_SUFFIXES, *NEW_SUFFIXES]
    )
