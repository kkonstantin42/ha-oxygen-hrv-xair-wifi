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



**Work in progress**


