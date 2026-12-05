"""Object catalogue and protocol helpers for the Swegon CASA Smart Access module.

The Smart Access module (an Ouman M-Link) exposes the unit's Modbus registers as
BACnet-style objects over a local JSON-RPC API. Object numbers are assigned by
the module's device template and may change after a firmware update, so every
object is located by its name (BACnet property 77) at start-up instead of by a
fixed number.

This module is deliberately free of Home Assistant and aiohttp imports so it can
be unit tested on its own.

Register references in comments point to Swegon's published register lists:
"Swegon CASA Smart ModBus Register" (SW 3.x) and "Swegon CASA Genius Modbus
Register" (SCB 4.2). Only values whose meaning is identical in both lists are
writable; everything else is read-only until verified on a real unit.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

# BACnet property identifiers used by the M-Link JSON-RPC API.
PROP_DESCRIPTION = "28"
PROP_OBJECT_NAME = "77"
PROP_PRESENT_VALUE = "85"
PROP_UNITS = "117"

DEVICE_ID = 255
NAME_MARKER = "SwegonCasa_"
DISCOVERY_MAX_ID = 600
CHUNK_SIZE = 100

# Operating modes (4x5001). 1-3 mean the same in every documented software
# version; 0, 4 and 5 differ between Smart and Genius software.
MODE_AWAY = 1
MODE_HOME = 2
MODE_BOOST = 3
WRITABLE_MODES = (MODE_AWAY, MODE_HOME, MODE_BOOST)


@dataclass(frozen=True)
class SwegonObject:
    """A value exposed by the Smart Access module."""

    key: str
    name: str  # Object name suffix after "SwegonCasa_"
    scale: float = 1.0
    decimals: int | None = None
    poll: bool = True
    writable: bool = False
    minimum: float | None = None
    maximum: float | None = None
    command: bool = False  # Write-only trigger that resets itself to 0


def _o(key: str, name: str, **kwargs: Any) -> SwegonObject:
    return SwegonObject(key=key, name=name, **kwargs)


CATALOGUE: tuple[SwegonObject, ...] = (
    # Temperatures (3x6201, 3x6203, 3x6204/6206, 3x6211)
    _o("fresh_air_temp", "Freshairtemperature", decimals=1),
    _o("supply_temp", "Supplyairtemperature", decimals=1),
    _o("room_temp", "Roomairtemperature", decimals=1),
    _o("outdoor_temp", "ExternalFreshairtemperature", decimals=1),
    # Air quality and humidity
    _o("co2", "CO2filtered", decimals=0),
    _o("voc", "VOC", decimals=0),
    _o("rh", "RH", decimals=0),
    _o("ah", "AHgm3", scale=0.1, decimals=2),
    _o("ah_setpoint", "AHSetPointgm3", scale=0.1, decimals=2),
    # State (3x6301, 3x6302) and fan control (3x6303, 3x6304)
    _o("unit_state", "Unitstate", decimals=0),
    _o("ventilation_state", "Ventilationspeedstate", decimals=0),
    _o("supply_fan", "SupplyFanControl", decimals=0),
    _o("exhaust_fan", "ExhaustFanControl", decimals=0),
    _o("reheater_output", "SupplyControlPoweroutput", decimals=0),
    _o("boost_time_left", "BoostFireplacetimeleft", decimals=0),
    _o("service_hours", "HourstonextService", decimals=0),
    # Smart function outputs
    _o("a_plus_output", "AControl", decimals=0),
    _o("rh_output", "AutoRHControlmeasure", decimals=0),
    _o("aq_output", "AutoAirQualityControlmeasure", decimals=0),
    _o("temp_boost_output", "AutoTemperatureBoostControl", decimals=0),
    _o("smart_output", "SmartControl", decimals=0),
    # Function status flags
    _o("travel_active", "TravellingFunctionActive"),
    _o("week_timer_active", "WeekTimerActive"),
    _o("fireplace_active", "FireplacefunctionActive"),
    _o("vacuum_active", "CentralVacuumCleanerfunctionactive"),
    _o("hood_active", "HoodCompensationActive"),
    _o("summer_cooling_active", "SummerCoolingActive"),
    # Alarms (3x6101-3x6133)
    _o("alarm_active", "ActiveAlarms"),
    _o("alarm_bits", "ActiveAlarmsBitwise", decimals=0),
    _o("alarm_unconfirmed", "UnconfirmedInfo"),
    _o("alarm_supply_fan", "SupplyFanFailure"),
    _o("alarm_exhaust_fan", "ExhaustFanFailure"),
    _o("alarm_afterheater", "Afterheaterfailure"),
    _o("alarm_preheater", "Preheaterfailure"),
    _o("alarm_freezing", "Freezingdanger"),
    _o("alarm_internal", "InternalError"),
    _o("alarm_emergency_stop", "EmergencyStop"),
    _o("alarm_external", "ExternalAlarm"),
    _o("alarm_service", "ServiceInfo"),
    _o("alarm_filter", "Filterguardinfo"),
    *(
        _o(f"alarm_sensor_t{n}", f"T{n}TemperatureSensorFailure")
        for n in range(1, 10)
    ),
    # Mode and settings
    _o("mode", "FanSpeedmode", decimals=0),
    _o("travel_mode", "Travellingmode"),
    _o("boost_time", "Boosttime", decimals=0),
    _o("fireplace_runtime", "Fireplacefunctionruntime", decimals=0),
    _o("fireplace_overpressure", "FireplacefunctionOverpressurevalue", decimals=0),
    _o("travel_speed_drop", "Travellingmodespeeddrop", decimals=0),
    _o("travel_temp_drop", "Travellingmodetemperaturedrop", decimals=1),
    _o("away_temp_drop", "AwayModeTemperatureDrop", decimals=1),
    _o("rh_control", "AutoRhCcontrolControl", decimals=0),
    _o("aq_control", "AutoAQControlControl", decimals=0),
    _o("rh_boost_limit", "AutoRHcontrolBoostLimit", decimals=0),
    _o("rh_full_boost_limit", "AutoRHcontrolFullBoostLimit", decimals=0),
    _o("summer_boost_mode", "SummerCoolingVentilationBoostMode", decimals=0),
    _o("summer_mode", "SummerCoolingFunctionMode", decimals=0),
    _o(
        "summer_room_limit",
        "SummerCoolingventilationboostRoomtemperaturelimit",
        decimals=1,
    ),
    _o("service_reminder", "ServiceReminder"),
    _o("service_interval", "ServiceReminderinterval", decimals=0),
    # Writable settings whose meaning is identical in both register lists.
    # Supply temperature setpoint, 4x5101: Smart 16-23 degC (narrowest range).
    _o(
        "setpoint",
        "SupplyRoomTemperatureSetpoint",
        decimals=1,
        writable=True,
        minimum=16,
        maximum=23,
    ),
    # Fan speed per mode, 4x5302-4x5307. Away 20..Home, Home Away..Boost,
    # Boost Home..100. Cross limits are enforced by fan_speed_limits().
    _o("away_supply", "AwaymodeSupplyfanspeed", decimals=0, writable=True,
       minimum=20, maximum=100),
    _o("home_supply", "HomemodeSupplyfanspeed", decimals=0, writable=True,
       minimum=20, maximum=100),
    _o("boost_supply", "BoostmodeSupplyfanspeed", decimals=0, writable=True,
       minimum=20, maximum=100),
    _o("away_exhaust", "AwayModeExhaustFanSpeed", decimals=0, writable=True,
       minimum=20, maximum=100),
    _o("home_exhaust", "HomeModeExhaustFanSpeed", decimals=0, writable=True,
       minimum=20, maximum=100),
    _o("boost_exhaust", "BoostModeExhaustFanSpeed", decimals=0, writable=True,
       minimum=20, maximum=100),
    # Commands (write 1, the unit resets them to 0).
    _o("cmd_fireplace_on", "FireplacefunctionONCommand", poll=False,
       command=True),  # 4x5002
    _o("cmd_fireplace_off", "FireplacefunctionOFFCommand", poll=False,
       command=True),  # 4x5003
    _o("cmd_shutdown", "Shutdowncommand", poll=False, command=True),  # 4x5007
    _o("cmd_startup", "Startupcommand", poll=False, command=True),  # 4x5008
    _o("cmd_confirm_all", "InternalErrorconfirm", poll=False,
       command=True),  # 4x5406, labelled "Confirm All" by the module
    # Serial number, 23 ASCII characters, read once for the device registry.
    *(
        _o(f"serial_{n}", f"SerialNumber{n}", poll=False)
        for n in range(23)
    ),
)

BY_KEY: dict[str, SwegonObject] = {obj.key: obj for obj in CATALOGUE}
BY_NAME: dict[str, SwegonObject] = {obj.name: obj for obj in CATALOGUE}

# The mode object is also writable, restricted to WRITABLE_MODES.
MODE_KEY = "mode"
BOOST_TIME_KEY = "boost_time"
SERIAL_KEYS = tuple(f"serial_{n}" for n in range(23))

# Fan speed ordering constraints: (away, home, boost) per direction.
FAN_GROUPS = (
    ("away_supply", "home_supply", "boost_supply"),
    ("away_exhaust", "home_exhaust", "boost_exhaust"),
)


class ProtocolError(Exception):
    """The module returned something that is not a valid JSON-RPC answer."""


def object_suffix(object_name: str) -> str | None:
    """Return the catalogue suffix of a module object name, if it has one."""
    if not isinstance(object_name, str) or NAME_MARKER not in object_name:
        return None
    return object_name.split(NAME_MARKER, 1)[1]


def build_object_map(names: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """Map catalogue keys to object ids from discovered {object_id: name}.

    Returns the map and the list of catalogue keys that were not found. If a
    name occurs more than once the lowest object id wins.
    """
    found: dict[str, str] = {}
    for object_id in sorted(names, key=_numeric_id):
        suffix = object_suffix(names[object_id])
        obj = BY_NAME.get(suffix) if suffix is not None else None
        if obj is not None and obj.key not in found:
            found[obj.key] = object_id
    missing = [obj.key for obj in CATALOGUE if obj.key not in found]
    return found, missing


def _numeric_id(object_id: str) -> int:
    try:
        return int(object_id)
    except (TypeError, ValueError):
        return 1 << 30


def chunks(items: list[str], size: int = CHUNK_SIZE) -> Iterable[list[str]]:
    """Split a list into request-sized chunks."""
    for start in range(0, len(items), size):
        yield items[start : start + size]


def read_payload(object_ids: Iterable[str], properties: Iterable[str]) -> str:
    """Build a JSON-RPC read request body."""
    props = {prop: {} for prop in properties}
    return json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "read",
            "params": {
                "objects": [
                    {"id": str(oid), "properties": props, "device": DEVICE_ID}
                    for oid in object_ids
                ]
            },
        }
    )


def write_payload(object_id: str, value: float | int) -> str:
    """Build a JSON-RPC write request body for the present value."""
    return json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "write",
            "params": {
                "objects": [
                    {
                        "id": str(object_id),
                        "properties": {PROP_PRESENT_VALUE: {"value": value}},
                        "device": DEVICE_ID,
                    }
                ]
            },
        }
    )


def parse_objects(response: Any) -> dict[str, dict[str, Any]]:
    """Return {object_id: {property: value}} from a JSON-RPC answer.

    Raises ProtocolError on a JSON-RPC error or an unexpected shape.
    Properties that carry an error instead of a value are left out.
    """
    if not isinstance(response, dict):
        raise ProtocolError("Response is not a JSON object")
    if response.get("error"):
        raise ProtocolError(f"JSON-RPC error: {response['error']}")
    result = response.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("objects"), list):
        raise ProtocolError("Response has no result.objects")
    parsed: dict[str, dict[str, Any]] = {}
    for item in result["objects"]:
        if not isinstance(item, dict) or "id" not in item:
            continue
        props = item.get("properties") or {}
        values = {
            prop: body["value"]
            for prop, body in props.items()
            if isinstance(body, dict) and "value" in body and "error" not in body
        }
        parsed[str(item["id"])] = values
    return parsed


def write_errors(response: Any, object_id: str) -> str | None:
    """Return an error description if a write was not accepted, else None."""
    if not isinstance(response, dict):
        return "response is not a JSON object"
    if response.get("error"):
        return f"JSON-RPC error: {response['error']}"
    # The module does not always echo the written objects back (a real change
    # has been seen answered without a result). Only an explicit error counts
    # as a rejection; the caller reads the value back to confirm the write.
    result = response.get("result")
    if not isinstance(result, dict):
        return None
    for item in result.get("objects") or []:
        if not isinstance(item, dict) or str(item.get("id")) != str(object_id):
            continue
        if item.get("error"):
            return f"object error: {item['error']}"
        for body in (item.get("properties") or {}).values():
            if isinstance(body, dict) and body.get("error"):
                return f"property error: {body['error']}"
    return None


def scale_value(obj: SwegonObject, raw: Any) -> float | None:
    """Convert a raw present value to its engineering value."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    value *= obj.scale
    if obj.decimals is not None:
        value = round(value, obj.decimals)
        if obj.decimals == 0:
            value = float(int(value))
    return value


def decode_serial(values: dict[str, Any]) -> str | None:
    """Decode the 23 ASCII serial number registers; stop at the first 0."""
    chars: list[str] = []
    for key in SERIAL_KEYS:
        try:
            code = int(values.get(key))
        except (TypeError, ValueError):
            break
        if code <= 0:
            break
        if 32 <= code < 127:
            chars.append(chr(code))
    serial = "".join(chars).strip()
    return serial or None


def fan_speed_limits(key: str, data: dict[str, Any]) -> tuple[float, float]:
    """Return the allowed (min, max) for a fan speed setting.

    Swegon: Away 20 % .. Home, Home Away .. Boost, Boost Home .. 100 %.
    """
    for away, home, boost in FAN_GROUPS:
        if key == away:
            return 20.0, float(data.get(home) or 100)
        if key == home:
            return float(data.get(away) or 20), float(data.get(boost) or 100)
        if key == boost:
            return float(data.get(home) or 20), 100.0
    obj = BY_KEY[key]
    return float(obj.minimum or 0), float(obj.maximum or 100)


def validate_write(key: str, value: float, data: dict[str, Any]) -> float:
    """Check that a value may be written; return the value to send."""
    if key == MODE_KEY:
        if int(value) not in WRITABLE_MODES or int(value) != value:
            raise ValueError(f"Mode {value} is not one of {WRITABLE_MODES}")
        return int(value)
    obj = BY_KEY.get(key)
    if obj is None:
        raise ValueError(f"Unknown object {key}")
    if obj.command:
        if value != 1:
            raise ValueError("Commands are triggered by writing 1")
        return 1
    if not obj.writable:
        raise ValueError(f"{key} is read-only")
    low, high = (
        fan_speed_limits(key, data)
        if any(key in group for group in FAN_GROUPS)
        else (obj.minimum, obj.maximum)
    )
    if low is not None and value < low:
        raise ValueError(f"{key}: {value} is below the minimum {low}")
    if high is not None and value > high:
        raise ValueError(f"{key}: {value} is above the maximum {high}")
    return int(value) if float(value).is_integer() else value


def estimate_exhaust_and_efficiency(
    data: dict[str, Any],
) -> tuple[float | None, float | None]:
    """Estimate exhaust air temperature and supply-side temperature efficiency.

    Only valid while the re-heater is off, because the supply temperature the
    module exposes is measured after the re-heater. Uses a sensible-heat
    balance over the heat exchanger with fan control percentages as a proxy
    for the airflow ratio.
    """
    try:
        if float(data["reheater_output"]) != 0:
            return None, None
        fresh = float(data["fresh_air_temp"])
        supply = float(data["supply_temp"])
        room = float(data["room_temp"])
        supply_fan = float(data["supply_fan"])
        exhaust_fan = float(data["exhaust_fan"])
    except (KeyError, TypeError, ValueError):
        return None, None
    if exhaust_fan <= 0 or supply_fan <= 0 or room - fresh < 3:
        return None, None
    ratio = supply_fan / exhaust_fan
    exhaust = room - (supply - fresh) * ratio
    efficiency = (supply - fresh) / (room - fresh) * 100
    if not 0 <= efficiency <= 100:
        return None, None
    return round(exhaust, 1), round(efficiency, 0)
