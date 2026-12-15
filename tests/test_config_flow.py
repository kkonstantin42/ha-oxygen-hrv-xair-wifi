"""Config flow tests."""

from __future__ import annotations

from homeassistant.config_entries import (
    SOURCE_DHCP,
    SOURCE_INTEGRATION_DISCOVERY,
    SOURCE_USER,
    ConfigEntryState,
)
from homeassistant.const import CONF_DEVICE, CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.oxygen_hrv_xair_wifi.const import CONF_FIRMWARE, CONF_MAC, DOMAIN
from custom_components.oxygen_hrv_xair_wifi.discovery import DATA_CACHE

from .conftest import (
    FIRMWARE,
    GA_GEN1,
    GA_GEN2,
    HOST,
    OTHER_MAC,
    REAL_MAC,
    FakeNetwork,
)

NEW_HOST = "192.168.1.66"


def configured_entry(
    hass: HomeAssistant, mac: str | None = REAL_MAC
) -> MockConfigEntry:
    data = {CONF_HOST: HOST}
    if mac:
        data[CONF_MAC] = mac
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=data,
        unique_id=format_mac(mac) if mac else None,
        version=1,
        minor_version=2,
    )
    entry.add_to_hass(hass)
    return entry


async def test_user_picks_discovered_unit(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    fake_net.add()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "pick_device"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE: format_mac(REAL_MAC)}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_HOST: HOST,
        CONF_MAC: REAL_MAC,
        CONF_FIRMWARE: FIRMWARE,
    }
    assert result["result"].unique_id == format_mac(REAL_MAC)


async def test_user_pick_manual_option(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    fake_net.add()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE: "manual"}
    )
    assert result["step_id"] == "manual"


async def test_manual_probe_finds_mac(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """Nothing broadcast-discovered, but the unicast probe answers."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["step_id"] == "manual"
    fake_net.add()  # only reachable from now on
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_MAC] == REAL_MAC


@pytest.mark.parametrize(
    ("ga", "firmware"),
    [pytest.param(GA_GEN1, "0.2", id="gen1"), pytest.param(GA_GEN2, "0.25", id="gen2")],
)
async def test_user_adds_old_firmware_unit(
    hass: HomeAssistant, fake_net: FakeNetwork, ga: str, firmware: str
) -> None:
    """The discovered firmware decides how the check reads cmd?GA."""
    fake_net.ga = ga
    fake_net.add(firmware=firmware)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE: "manual"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_FIRMWARE] == firmware


async def test_manual_old_firmware_without_reply(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """Without a discovery reply the gen3 layout is assumed: an old unit can't be checked."""
    fake_net.ga = GA_GEN2
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    assert result["step_id"] == "manual"
    assert result["errors"] == {"base": "cannot_connect"}


async def test_manual_asks_mac_without_reply(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """The unit answers cmd?GA but not oxy?: a second step asks for the MAC."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert list(result["data_schema"].schema) == [CONF_HOST]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    assert result["step_id"] == "manual_mac"
    assert result["description_placeholders"] == {"host": HOST}
    assert result["errors"] == {}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MAC: "nonsense"}
    )
    assert result["errors"] == {CONF_MAC: "invalid_mac"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MAC: "aa-bb-cc-00-00-01"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_HOST: HOST, CONF_MAC: OTHER_MAC}
    assert result["result"].unique_id == format_mac(OTHER_MAC)


async def test_manual_cannot_connect(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    fake_net.unreachable.add(HOST)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    assert result["step_id"] == "manual"
    assert result["errors"] == {"base": "cannot_connect"}


async def test_manual_legacy_entry_not_duplicated(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """Adding the unit of a pre-discovery entry again aborts."""
    configured_entry(hass, mac=None)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MAC: OTHER_MAC}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_discovery_new_unit(hass: HomeAssistant, fake_net: FakeNetwork) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_INTEGRATION_DISCOVERY},
        data={CONF_HOST: HOST, CONF_MAC: REAL_MAC, CONF_FIRMWARE: FIRMWARE},
    )
    assert result["step_id"] == "discovery_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == format_mac(REAL_MAC)


async def test_discovery_updates_host(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    entry = configured_entry(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_INTEGRATION_DISCOVERY},
        data={CONF_HOST: NEW_HOST, CONF_MAC: REAL_MAC, CONF_FIRMWARE: "0.404"},
    )
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == NEW_HOST
    assert entry.data[CONF_FIRMWARE] == "0.404"


async def test_discovery_of_legacy_entry_unit(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """A pre-discovery entry at the same host is not offered as a new unit."""
    entry = configured_entry(hass, mac=None)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_INTEGRATION_DISCOVERY},
        data={CONF_HOST: HOST, CONF_MAC: OTHER_MAC, CONF_FIRMWARE: FIRMWARE},
    )
    assert result["reason"] == "already_configured"
    assert entry.unique_id is None  # linked by setup, not by the flow
    assert OTHER_MAC in hass.data[DATA_CACHE]


async def test_discovery_of_legacy_entry_unit_at_new_ip(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """The legacy key matches the discovered MAC: follow the unit's new IP."""
    entry = configured_entry(hass, mac=None)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_INTEGRATION_DISCOVERY},
        data={CONF_HOST: NEW_HOST, CONF_MAC: REAL_MAC, CONF_FIRMWARE: FIRMWARE},
    )
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == NEW_HOST


async def test_discovery_of_only_unreachable_legacy_entry(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """The only old entry can't reach its unit: a unit found elsewhere is it."""
    fake_net.unreachable.add(HOST)
    entry = configured_entry(hass, mac=None)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    fake_net.add(host=NEW_HOST, mac=OTHER_MAC)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_INTEGRATION_DISCOVERY},
        data={CONF_HOST: NEW_HOST, CONF_MAC: OTHER_MAC, CONF_FIRMWARE: FIRMWARE},
    )
    await hass.async_block_till_done()

    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == NEW_HOST
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data[CONF_MAC] == OTHER_MAC
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_card_shown_during_setup_confirmed_after_failure(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """The rescan of the failing first setup shows a card; confirming links."""
    fake_net.unreachable.add(HOST)
    fake_net.add(host=NEW_HOST, mac=OTHER_MAC)
    entry = configured_entry(hass, mac=None)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    [flow] = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert flow["step_id"] == "discovery_confirm"

    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    await hass.async_block_till_done()

    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == NEW_HOST
    assert entry.data[CONF_MAC] == OTHER_MAC
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_discovery_with_loaded_legacy_entry_is_new_unit(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """The old entry still reaches its unit: a different unit is offered."""
    entry = configured_entry(hass, mac=None)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_INTEGRATION_DISCOVERY},
        data={CONF_HOST: NEW_HOST, CONF_MAC: OTHER_MAC, CONF_FIRMWARE: FIRMWARE},
    )

    assert result["step_id"] == "discovery_confirm"
    assert entry.data[CONF_HOST] == HOST


async def test_discovery_with_two_unreachable_legacy_entries(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """With two old entries it can't tell which one moved: offer the unit."""
    fake_net.unreachable.update({HOST, "192.168.1.7"})
    first = configured_entry(hass, mac=None)
    second = MockConfigEntry(
        domain=DOMAIN, data={CONF_HOST: "192.168.1.7"}, version=1, minor_version=2
    )
    second.add_to_hass(hass)
    await hass.config_entries.async_setup(first.entry_id)  # sets up both
    await hass.async_block_till_done()
    assert second.state is ConfigEntryState.SETUP_RETRY
    fake_net.add(host=NEW_HOST, mac=OTHER_MAC)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_INTEGRATION_DISCOVERY},
        data={CONF_HOST: NEW_HOST, CONF_MAC: OTHER_MAC, CONF_FIRMWARE: FIRMWARE},
    )

    assert result["step_id"] == "discovery_confirm"
    assert first.data[CONF_HOST] == HOST
    assert second.data[CONF_HOST] == "192.168.1.7"


async def test_dhcp_updates_host(hass: HomeAssistant, fake_net: FakeNetwork) -> None:
    entry = configured_entry(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_DHCP},
        data=DhcpServiceInfo(
            ip=NEW_HOST, hostname="esp-858b8b", macaddress="c8c9a3858b8b"
        ),
    )
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == NEW_HOST


def entry_with_host(hass: HomeAssistant, host: str, mac: str | None = REAL_MAC):
    data = {CONF_HOST: host}
    if mac:
        data[CONF_MAC] = mac
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=data,
        unique_id=format_mac(mac) if mac else None,
        version=1,
        minor_version=2,
    )
    entry.add_to_hass(hass)
    return entry


@pytest.mark.parametrize("host", ["oxygen.lan", "192.168.1.6:8080"])
async def test_discovery_keeps_host_name(
    hass: HomeAssistant, fake_net: FakeNetwork, host: str
) -> None:
    """A host name or an address with a port is the user's choice: keep it."""
    entry = entry_with_host(hass, host)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_INTEGRATION_DISCOVERY},
        data={CONF_HOST: NEW_HOST, CONF_MAC: REAL_MAC, CONF_FIRMWARE: "0.404"},
    )
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == host
    assert entry.data[CONF_FIRMWARE] == "0.404"


async def test_dhcp_keeps_host_name(hass: HomeAssistant, fake_net: FakeNetwork) -> None:
    entry = entry_with_host(hass, "oxygen.lan")
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_DHCP},
        data=DhcpServiceInfo(
            ip=NEW_HOST, hostname="esp-858b8b", macaddress="c8c9a3858b8b"
        ),
    )
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "oxygen.lan"


async def test_legacy_entry_with_host_name_keeps_it(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """An old entry matched by the legacy key keeps its host name."""
    entry = entry_with_host(hass, "oxygen.lan", mac=None)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_INTEGRATION_DISCOVERY},
        data={CONF_HOST: NEW_HOST, CONF_MAC: REAL_MAC, CONF_FIRMWARE: FIRMWARE},
    )
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "oxygen.lan"


async def test_reconfigure_suggests_discovered_host(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    entry = configured_entry(hass)
    fake_net.add(host=NEW_HOST)
    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    assert result["description_placeholders"]["discovered_host"] == NEW_HOST
    schema_host = next(k for k in result["data_schema"].schema if k == CONF_HOST)
    assert schema_host.description["suggested_value"] == NEW_HOST

    # An error redisplay keeps the discovered address.
    fake_net.unreachable.add("192.168.1.250")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.168.1.250"}
    )
    assert result["errors"] == {"base": "cannot_connect"}
    assert result["description_placeholders"]["discovered_host"] == NEW_HOST

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: NEW_HOST}
    )
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == NEW_HOST


async def test_reconfigure_wrong_device(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    entry = configured_entry(hass)
    fake_net.add(host=NEW_HOST, mac=OTHER_MAC)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: NEW_HOST}
    )
    assert result["reason"] == "wrong_device"
    assert entry.data[CONF_HOST] == HOST


async def test_reconfigure_legacy_entry_with_typed_mac(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """No reply: a typed MAC is handed to setup through the discovery cache."""
    entry = configured_entry(hass, mac=None)
    result = await entry.start_reconfigure_flow(hass)
    assert list(result["data_schema"].schema) == [CONF_HOST]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: NEW_HOST}
    )
    assert result["step_id"] == "reconfigure_mac"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MAC: "bad"}
    )
    assert result["errors"] == {CONF_MAC: "invalid_mac"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MAC: OTHER_MAC}
    )
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == NEW_HOST
    await hass.async_block_till_done()
    assert entry.unique_id == format_mac(OTHER_MAC)


async def test_reconfigure_legacy_entry_mac_left_empty(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """Without a MAC the address still changes; the entry stays unlinked."""
    entry = configured_entry(hass, mac=None)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: NEW_HOST}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == NEW_HOST
    assert CONF_MAC not in entry.data


async def test_reconfigure_linked_entry_without_reply(
    hass: HomeAssistant, fake_net: FakeNetwork
) -> None:
    """An entry with a MAC never asks for it, even if the unit doesn't reply."""
    entry = configured_entry(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: NEW_HOST}
    )
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == NEW_HOST
