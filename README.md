# Swegon CASA Smart Access for Home Assistant

Local integration for Swegon CASA ventilation units with the **Smart Access**
module (an Ouman M-Link). Home Assistant talks directly to the module on your
network over HTTPS; no cloud account is used.

Version 2 is a rewrite of the polling, write and security layers of
[fredrik800/ha-swegon-casa-smart-access](https://github.com/fredrik800/ha-swegon-casa-smart-access)
(itself based on TMschar's original). Entity unique ids from 1.x are kept, so
existing entities, history and dashboards carry over.

## What it provides

* **Sensors**: supply, extract, outdoor and fresh-air temperatures, humidity
  (RH and absolute), fan control %, re-heater %, operating mode, ventilation
  state, boost time left, hours to service, humidity automation level and the
  unit's own settings (read-only).
* **Estimates** (while the re-heater is off): exhaust air temperature and heat
  recovery efficiency from a heat balance. The module does not expose the
  exhaust sensor (T5); a SEM Modbus module does.
* **Alarms**: overall alarm, filter, service, fan, heater, freezing, emergency
  stop and each temperature sensor, as problem binary sensors.
* **Controls**: Away/Home/Boost, supply temperature setpoint (16–23 °C), fan
  speed per mode (supply and exhaust, Swegon's ordering rules enforced),
  fireplace function, confirm alarms, stop and start the unit.
* Optional estimated re-heater power and energy from the heater's rated power.

Values whose meaning differs between Swegon's Smart (SW 3.x) and Genius (SW 4.x)
register lists are read-only until verified on a unit.

## How it works

* Objects are located **by name** at start-up, not by number, so a firmware
  update that renumbers objects does not silently map values to the wrong
  entity. Missing objects are reported as a Repairs issue.
* One session is reused; the integration logs in again only when the module
  asks for it.
* The module's self-signed TLS certificate is **pinned** (SHA-256, trust on
  first use). A changed certificate stops the integration and asks you to sign
  in again.
* Every write is checked against the JSON-RPC answer and read back; Home
  Assistant shows an error if the unit did not keep the value.
* All objects are polled in one or two requests every 30 seconds through a
  DataUpdateCoordinator; entities become unavailable when the module is down.

## Installation

Add this repository as a custom integration repository in Home Assistant's
Marketplace (or HACS), install **Swegon CASA Smart Access**, restart, then add
the integration. Use the module's local account `service` with the password
printed on the module's sticker.

## Register references

* Swegon CASA Smart ModBus Register (SW 3.x)
* Swegon CASA Genius Modbus Register (SCB 4.2)

## Development

`tests/` runs without Home Assistant installed:

    cd tests && python -m pytest -o addopts=""

The catalogue test uses an anonymised scan of a CASA R5-H Smart.
