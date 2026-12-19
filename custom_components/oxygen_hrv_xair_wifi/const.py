"""Constants for the oxygen_hrv_smart_wifi integration."""

from datetime import timedelta

DOMAIN = "oxygen_hrv_xair_wifi"
ISSUE_TRACKER_URL = "https://github.com/kkonstantin42/ha-oxygen-hrv-xair-wifi/issues"

# Flow set on turn-on when the unit was switched off via flow 0 (vendor app's OFF).
DEFAULT_ON_FLOW = 50

CONF_MAC = "mac"
CONF_FIRMWARE = "firmware"
# Option: which filter replacement intervals to use (filters.IntervalSource).
CONF_FILTER_INTERVALS = "filter_intervals"

# Every entry created before UDP discovery existed used this hard-coded MAC as the
# device-registry identifier and entity unique_id prefix (GitHub issue #3).
LEGACY_MAC = "C8:C9:A3:85:8B:8B"

# Vendor app discovery protocol: broadcast/unicast "oxy?" to UDP 9000; each unit
# replies "<ip>,<MAC>,<firmware>\r\n" to the sender's IP, always on port 9000.
DISCOVERY_PORT = 9000
DISCOVERY_MESSAGE = b"oxy?"
SCAN_TIMEOUT = 3.0
# Minimum time between rescans triggered by a unit that stopped responding.
RESCAN_INTERVAL = timedelta(minutes=5)
