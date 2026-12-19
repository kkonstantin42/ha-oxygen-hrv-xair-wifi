# Oxygen HRV X-Air Home Assistant Integration

Custom integration for Oxygen Heat Recovery Ventilation (HRV) (https://oxygen.lt/).
Integration can only be used with Oxygen X-Air models 
with [Smart WiFi Controller](https://oxygen.lt/en/produktas/ismanusis-wifi-valdiklis/).

**Note: not compatible with newer Oxygen Easy models**

Disclaimer: this is **not** an official integration and is not maintained by
Oxygen employees. As such compatibility with your HRV is not guaranteed.

## Setup

Integration can be installed using [HACS](https://hacs.xyz/).

* Add this repository as a "Custom repository" in HACS. More details [here](https://hacs.xyz/docs/faq/custom_repositories).
* Restart Home Assistant
* After the restart Home Assistant looks for Oxygen units on your network. A unit it finds shows up as
"Discovered" in Settings → Devices & services: click "Add" to set it up.
* Or add the "Oxygen HRV X-Air WiFi" integration yourself in Settings → Devices & services. You get a list of the
units found on your network, or you can enter the IP address of your Oxygen WiFi Controller manually. One way to
find the IP address is the list of connected devices in your router's web interface: look for a device named
similar to "ESP-858B8B".
* With a manually entered IP address, Home Assistant asks the unit for its MAC address. Only if the unit doesn't
reply (see [Discovery](#discovery) below) are you asked to enter the MAC address yourself. It's on the unit's
label, in the Oxygen app's device scan, or in your router's list of connected devices.
* A new device and a number of entities will be added to the Home Assistant.

If the unit's IP address changes, Home Assistant normally finds it again by itself. You can also change it in
Settings → Devices & services → Oxygen HRV X-Air WiFi → ⋮ → Reconfigure, which looks for the unit and suggests the
address it found.

### Discovery

Units are found with the same UDP broadcast the Oxygen app uses (port 9000). Discovery is supported on
Home Assistant OS and on Docker with `--network=host`. In other setups, add the unit by its IP address.

## Entities

Integration exposes the following entities:

* Climate (**climate.oxygen_hrv_xair_wifi**) - allows controlling target temperature and flow (aka fan speed) as well as
switching device on and off. Also provides information about the current indoors temperature.
* Fan (**fan.oxygen_hrv_xair_wifi)** - allows controlling flow and switching device on and off. While the same functionality
can also be achieved with the Climate entity, it's sometimes easier to control the Fan entity. E.g. when exposing entities to voice assistant
* Boost Flow (**number.oxygen_hrv_xair_wifi_boost_flow**) - allows setting desired boost flow. Changing this entity on its own does 
not activate the bust. Use switch.oxygen_hrv_xair_wifi_boost_enabled in order to activate boost.
* Boost Time (**number.oxygen_hrv_xair_wifi_boost_time**) - allows setting desired boost time in minutes.
* Boost Enabled (**switch.oxygen_hrv_xair_wifi_boost_enabled**) - allows enabling and disabling boost. Boost will run for the number of minutes
specified in number.oxygen_hrv_xair_wifi_boost_time.

### Filters

For both the supply and the exhaust filter:

* Filter used (**sensor.oxygen_hrv_x_air_supply_filter_used**, **..._exhaust_filter_used**) - how much of the filter's
replacement interval has passed, in %. It stops at 100 %, which means the filter is due.
* Filter hours used (**sensor.oxygen_hrv_x_air_supply_filter_hours_used**, ...) - hours counted since the filter was last
reset. The unit stops counting at 4464 hours.
* Filter hours remaining (**sensor.oxygen_hrv_x_air_supply_filter_hours_remaining**, ...) - hours left until replacement, never below 0.
* Filter replacement interval (**sensor.oxygen_hrv_x_air_supply_filter_replacement_interval**, ...) - hours between
replacements for the fitted filter type (diagnostic).
* Filter type (**select.oxygen_hrv_x_air_supply_filter_type**, ...) - the filter fitted, which sets the replacement interval.
Supply: F7 anti-allergic, Carbon or M5 standard. Exhaust: M5 standard (the only exhaust filter Oxygen sells; any other value
the unit reports shows as unknown).
* Reset filter (**button.oxygen_hrv_x_air_reset_supply_filter**, **button.oxygen_hrv_x_air_reset_exhaust_filter**) - tell the unit
the filter was replaced, which restarts its hour counter. Disabled by default, see [Resetting a filter](#resetting-a-filter).

By default, replacement intervals follow the [Oxygen store](https://oxygen.lt/en): M5 every 6 months (4464 hours),
F7 and Carbon every 4 months (2976 hours). The Oxygen app uses shorter intervals for the supply filter: F7 every
2 months (1488 hours), Carbon and M5 every 4 months (2976 hours). To get the same percentages as the app's Filter tab,
choose the Oxygen app intervals under Settings > Devices & services > Oxygen HRV X-Air WiFi > Configure. (The app's
"Replace filters please" reminder uses yet another supply mapping, so it may not appear at the same time.)

#### Resetting a filter

After fitting a new filter, press its reset button: the unit restarts that filter's hour counter, so the filter used
sensor goes back to 0 % and hours remaining to the full interval. Each button resets only its own filter.

A reset can't be undone (the old hour count is lost), and Home Assistant buttons don't ask for confirmation. To avoid
accidental presses, both reset buttons are **disabled by default**. To enable one: open the device page
(Settings > Devices & services > Oxygen HRV X-Air WiFi > device), click "+2 disabled entities" under Configuration, open
the reset button, then in its settings turn on "Enabled". It appears under Configuration on the device page after about
30 seconds.

According to the [Oxygen FAQ](https://oxygen.lt/en/duk), units with software version S001.44 or later can also mark the
filters as replaced on the control panel: press and hold the two lower middle buttons, "Calendar" and "A", together for
about 5 seconds. (S001.44 is the unit's own software version, not the Wi-Fi firmware Home Assistant shows on the
device page.)

For a reset with a confirmation question, add a button card to your dashboard:

```yaml
type: button
entity: button.oxygen_hrv_x_air_reset_supply_filter
name: Reset supply filter
tap_action:
  action: perform-action
  perform_action: button.press
  target:
    entity_id: button.oxygen_hrv_x_air_reset_supply_filter
  confirmation:
    text: Have you really changed the supply filter?
```

Use the same card with `button.oxygen_hrv_x_air_reset_exhaust_filter` for the exhaust filter.

The entity IDs above are examples. Copy your reset button's entity ID from its entity settings and put it in **both**
`entity` and `target.entity_id`: the action resets whatever `target.entity_id` names, whatever the card shows. With more
than one unit, also name the unit in the confirmation text (e.g. "Have you really changed the bedroom unit's supply
filter?").



**Work in progress**


