"""UDP discovery of Oxygen HRV units (the vendor app's "oxy?" protocol).

The unit answers to the sender's IP address but always on UDP port 9000, never to
the request's source port, so discovery has to bind port 9000 for the length of a
scan. Behind NAT (e.g. Docker with a published port) the reply's source address is
the gateway, so the unit's IP is always taken from the reply payload.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import ipaddress
import logging
import re
import socket

from homeassistant.components import network
from homeassistant.config_entries import SOURCE_INTEGRATION_DISCOVERY
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import discovery_flow

from .const import (
    CONF_FIRMWARE,
    CONF_MAC,
    DISCOVERY_MESSAGE,
    DISCOVERY_PORT,
    DOMAIN,
    SCAN_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)

DATA_LOCK = f"{DOMAIN}_discovery_lock"
DATA_CACHE = f"{DOMAIN}_discovery_cache"
DATA_BIND_WARNED = f"{DOMAIN}_discovery_bind_warned"

SEND_REPEATS = 3
SEND_INTERVAL = 1.0

_MAC_RE = re.compile(r"[0-9A-Fa-f]{2}([:-]?)[0-9A-Fa-f]{2}(\1[0-9A-Fa-f]{2}){4}")


@dataclass(frozen=True)
class OxygenDiscovery:
    """A unit that answered "oxy?"."""

    host: str
    mac: str  # upper case, colon separated
    firmware: str


def normalize_mac(value: str) -> str | None:
    """Return the MAC as AA:BB:CC:DD:EE:FF, or None if it is not a MAC."""
    value = value.strip()
    if not _MAC_RE.fullmatch(value):
        return None
    hex_digits = re.sub(r"[:-]", "", value).upper()
    return ":".join(hex_digits[i : i + 2] for i in range(0, 12, 2))


def parse_reply(data: bytes) -> OxygenDiscovery | None:
    """Parse "<ip>,<MAC>,<firmware>\\r\\n"; None for anything else.

    Our own "oxy?" broadcast loops back to the listener and is ignored here, as
    are units in access-point mode, which report "(IP unset)".
    """
    parts = data.decode("ascii", errors="replace").strip().split(",")
    if len(parts) != 3:
        return None
    host, mac, firmware = (part.strip() for part in parts)
    try:
        ipaddress.IPv4Address(host)
    except ValueError:
        return None
    if (mac := normalize_mac(mac)) is None:
        return None
    return OxygenDiscovery(host=host, mac=mac, firmware=firmware)


class _DiscoveryProtocol(asyncio.DatagramProtocol):
    def __init__(self, wanted_host: str | None) -> None:
        self.found: dict[str, OxygenDiscovery] = {}
        self.wanted_found = asyncio.Event()
        self._wanted_host = wanted_host

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if (device := parse_reply(data)) is None:
            return
        _LOGGER.debug("Discovery reply from %s: %s", addr, device)
        self.found[device.mac] = device
        if device.host == self._wanted_host:
            self.wanted_found.set()

    def error_received(self, exc: Exception) -> None:
        _LOGGER.debug("Discovery socket error: %s", exc)


def _create_socket() -> socket.socket:
    # No SO_REUSEPORT: Linux would spread the unicast replies over all listeners.
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.setblocking(False)
        sock.bind(("", DISCOVERY_PORT))
    except OSError:
        sock.close()
        raise
    return sock


async def _async_scan(
    hass: HomeAssistant,
    targets: list[str],
    scan_time: float,
    wanted_host: str | None = None,
) -> dict[str, OxygenDiscovery]:
    lock: asyncio.Lock = hass.data.setdefault(DATA_LOCK, asyncio.Lock())
    async with lock:
        loop = asyncio.get_running_loop()
        try:
            sock = _create_socket()
        except OSError as err:
            # Warn once per run: scans repeat, and the cause rarely goes away.
            log = _LOGGER.debug if hass.data.get(DATA_BIND_WARNED) else _LOGGER.warning
            hass.data[DATA_BIND_WARNED] = True
            log(
                "Cannot listen on UDP port %s, so Oxygen HRV units can't be"
                " discovered (%s). Another program may be using the port; units"
                " can still be added and updated by IP address",
                DISCOVERY_PORT,
                err,
            )
            return {}
        try:
            transport, protocol = await loop.create_datagram_endpoint(
                lambda: _DiscoveryProtocol(wanted_host), sock=sock
            )
        except OSError as err:
            sock.close()
            _LOGGER.debug("Cannot start discovery listener: %s", err)
            return {}
        try:
            # Re-send a few times (UDP may drop packets); a broadcast scan listens
            # for the whole timeout, a unicast probe stops at the wanted reply.
            deadline = loop.time() + scan_time
            for attempt in range(SEND_REPEATS):
                for target in targets:
                    try:
                        transport.sendto(DISCOVERY_MESSAGE, (target, DISCOVERY_PORT))
                    except OSError as err:
                        _LOGGER.debug("Cannot send discovery to %s: %s", target, err)
                wait = deadline - loop.time()
                if attempt < SEND_REPEATS - 1:
                    wait = min(SEND_INTERVAL, wait)
                if wait <= 0:
                    break
                if wanted_host is None:
                    await asyncio.sleep(wait)
                    continue
                try:
                    await asyncio.wait_for(protocol.wanted_found.wait(), wait)
                except TimeoutError:
                    continue
                break
        finally:
            transport.close()

    cache: dict[str, OxygenDiscovery] = hass.data.setdefault(DATA_CACHE, {})
    cache.update(protocol.found)
    if not protocol.found:
        _LOGGER.debug(
            "No Oxygen HRV replied to discovery on %s (if Home Assistant runs in a"
            " bridged container, UDP port %s must be published)",
            targets,
            DISCOVERY_PORT,
        )
    return protocol.found


async def async_discover_devices(
    hass: HomeAssistant, scan_time: float = SCAN_TIMEOUT
) -> list[OxygenDiscovery]:
    """Broadcast "oxy?" on every IPv4 network and return the units that replied.

    Besides HA's own broadcast addresses, also use the /24 broadcast of every
    configured unit (as the vendor app does): in a bridged container HA's addresses
    only reach the container network, a LAN broadcast reaches the units.
    """
    targets = {
        str(address)
        for address in await network.async_get_ipv4_broadcast_addresses(hass)
    }
    for entry in hass.config_entries.async_entries(DOMAIN):
        try:
            unit_net = ipaddress.ip_network(f"{entry.data['host']}/24", strict=False)
        except KeyError, ValueError:
            continue
        targets.add(str(unit_net.broadcast_address))
    return list((await _async_scan(hass, sorted(targets), scan_time)).values())


async def _async_resolve(hass: HomeAssistant, host: str) -> str | None:
    try:
        return str(ipaddress.IPv4Address(host))
    except ValueError:
        pass
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(
            host, None, family=socket.AF_INET, type=socket.SOCK_DGRAM
        )
    except OSError:
        return None
    return infos[0][4][0] if infos else None


async def async_discover_device(
    hass: HomeAssistant, host: str, scan_time: float = SCAN_TIMEOUT
) -> OxygenDiscovery | None:
    """Send "oxy?" straight to a known host and return its reply, if any."""
    if (address := await _async_resolve(hass, host)) is None:
        return None
    found = await _async_scan(hass, [address], scan_time, wanted_host=address)
    return next((dev for dev in found.values() if dev.host == address), None)


@callback
def async_get_cached_discovery(
    hass: HomeAssistant, host: str
) -> OxygenDiscovery | None:
    """Return the last discovery seen for this host."""
    cache: dict[str, OxygenDiscovery] = hass.data.get(DATA_CACHE, {})
    return next((dev for dev in cache.values() if dev.host == host), None)


@callback
def async_cache_discovery(hass: HomeAssistant, device: OxygenDiscovery) -> None:
    """Remember a discovery (also used for a MAC the user typed in)."""
    cache: dict[str, OxygenDiscovery] = hass.data.setdefault(DATA_CACHE, {})
    for mac, cached in list(cache.items()):
        if cached.host == device.host:
            del cache[mac]
    cache[device.mac] = device


@callback
def async_trigger_discovery(
    hass: HomeAssistant, devices: list[OxygenDiscovery]
) -> None:
    """Start an integration_discovery flow per unit found."""
    for device in devices:
        discovery_flow.async_create_flow(
            hass,
            DOMAIN,
            context={"source": SOURCE_INTEGRATION_DISCOVERY},
            data={
                "host": device.host,
                CONF_MAC: device.mac,
                CONF_FIRMWARE: device.firmware,
            },
            discovery_key=discovery_flow.DiscoveryKey(
                domain=DOMAIN, key=device.mac, version=1
            ),
        )
