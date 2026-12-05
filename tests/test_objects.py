"""Offline tests for the object catalogue against a real module scan.

The fixture is a scan of a CASA R5-H Smart with Smart Access (December 2026),
with the serial number anonymised.
"""

import json
from pathlib import Path

import pytest
from conftest import load

objects = load("objects")

SCAN = json.loads(
    (Path(__file__).parent / "fixtures" / "smart_access_r5h.json").read_text()
)
NAMES = {oid: item["name"] for oid, item in SCAN.items() if item["name"]}


def test_every_catalogue_object_is_found_by_name():
    object_map, missing = objects.build_object_map(NAMES)
    assert missing == []
    assert len(object_map) == len(objects.CATALOGUE)


@pytest.mark.parametrize(
    ("key", "object_id"),
    [
        # Ids the scan showed, including the three that version 1.x got wrong.
        ("supply_temp", "17"),
        ("room_temp", "18"),
        ("outdoor_temp", "19"),
        ("fresh_air_temp", "16"),
        ("ventilation_state", "27"),
        ("reheater_output", "38"),
        ("mode", "111"),
        ("travel_mode", "112"),
        ("cmd_fireplace_on", "153"),
        ("cmd_fireplace_off", "154"),
        ("cmd_shutdown", "155"),
        ("cmd_startup", "156"),
        ("rh_control", "159"),
        ("summer_mode", "162"),
        ("setpoint", "163"),
        ("away_exhaust", "399"),
        ("boost_exhaust", "401"),
        ("cmd_confirm_all", "150"),
    ],
)
def test_known_object_ids(key, object_id):
    object_map, _ = objects.build_object_map(NAMES)
    assert object_map[key] == object_id


def test_renumbered_objects_are_still_found():
    """A firmware update that shifts every object id must not break the map."""
    shifted = {str(int(oid) + 1000): name for oid, name in NAMES.items()}
    object_map, missing = objects.build_object_map(shifted)
    assert missing == []
    assert object_map["setpoint"] == "1163"


def test_missing_object_is_reported_not_guessed():
    names = {oid: n for oid, n in NAMES.items() if not n.endswith("_Shutdowncommand")}
    object_map, missing = objects.build_object_map(names)
    assert "cmd_shutdown" not in object_map
    assert missing == ["cmd_shutdown"]


def test_exact_suffix_match_only():
    # "ServiceReminder" must not match "ServiceReminderinterval" and vice versa.
    object_map, _ = objects.build_object_map(NAMES)
    assert object_map["service_reminder"] == "132"
    assert object_map["service_interval"] == "168"
    assert object_map["rh"] == "22"


def _values():
    object_map, _ = objects.build_object_map(NAMES)
    data = {}
    for key, oid in object_map.items():
        raw = SCAN[oid]["value"]
        if raw is not None:
            data[key] = objects.scale_value(objects.BY_KEY[key], raw)
    return data


def test_scaling_matches_the_physics():
    data = _values()
    assert data["room_temp"] == 19.7  # 19.700001 rounded
    assert data["ah"] == 7.5  # 75 * 0.1 g/m3, plausible for 44 % RH at 19.7 degC
    assert data["rh"] == 44
    assert data["mode"] == objects.MODE_HOME


def test_serial_decoding():
    assert objects.decode_serial({f"serial_{n}": 82 for n in range(3)}) == "RRR"
    real = "R05HL07S00H-B-26F0057"
    values = {f"serial_{n}": ord(c) for n, c in enumerate(real)}
    values.update({"serial_21": 0, "serial_22": 0})
    assert objects.decode_serial(values) == real
    assert objects.decode_serial({}) is None


def test_payloads_and_parsing():
    body = json.loads(objects.read_payload(["17", "18"], ("85",)))
    assert body["method"] == "read"
    assert body["params"]["objects"][0] == {
        "id": "17",
        "properties": {"85": {}},
        "device": 255,
    }
    write = json.loads(objects.write_payload("163", 20))
    assert write["params"]["objects"][0]["properties"] == {"85": {"value": 20}}

    answer = {
        "jsonrpc": "2.0",
        "result": {
            "objects": [
                {"id": "17", "properties": {"85": {"value": 18}}},
                {"id": "999", "properties": {"85": {"error": "unknown object"}}},
            ]
        },
    }
    assert objects.parse_objects(answer) == {"17": {"85": 18}, "999": {}}
    with pytest.raises(objects.ProtocolError):
        objects.parse_objects({"error": {"code": -32601}})
    with pytest.raises(objects.ProtocolError):
        objects.parse_objects("<html>login</html>")


def test_write_errors():
    ok = {"result": {"objects": [{"id": "163", "properties": {"85": {}}}]}}
    assert objects.write_errors(ok, "163") is None
    bad = {"result": {"objects": [{"id": "163", "properties": {"85": {"error": 9}}}]}}
    assert "property error" in objects.write_errors(bad, "163")
    assert objects.write_errors({"error": "denied"}, "163")
    # Seen on a real unit: a successful write answered without a result.
    assert objects.write_errors({"jsonrpc": "2.0", "id": 0}, "163") is None


def test_write_validation():
    data = _values()
    assert objects.validate_write("mode", 3, data) == 3
    for bad_mode in (0, 4, 5, 6, 2.5):
        with pytest.raises(ValueError):
            objects.validate_write("mode", bad_mode, data)
    assert objects.validate_write("setpoint", 20, data) == 20
    for bad in (15, 24):
        with pytest.raises(ValueError):
            objects.validate_write("setpoint", bad, data)
    with pytest.raises(ValueError):
        objects.validate_write("rh_control", 2, data)  # read-only until verified
    with pytest.raises(ValueError):
        objects.validate_write("cmd_shutdown", 0, data)
    assert objects.validate_write("cmd_shutdown", 1, data) == 1


def test_fan_speed_ordering():
    data = _values()  # away 48/50, home 77/79, boost 99/99
    assert objects.fan_speed_limits("away_supply", data) == (20.0, 77.0)
    assert objects.fan_speed_limits("home_supply", data) == (48.0, 99.0)
    assert objects.fan_speed_limits("boost_exhaust", data) == (79.0, 100.0)
    with pytest.raises(ValueError):
        objects.validate_write("away_supply", 80, data)  # above Home
    with pytest.raises(ValueError):
        objects.validate_write("home_exhaust", 45, data)  # below Away
    assert objects.validate_write("home_supply", 70, data) == 70


def test_exhaust_estimate():
    data = _values()  # fresh 6, supply 18, room 19.7, fans 77/79, re-heater 0
    exhaust, efficiency = objects.estimate_exhaust_and_efficiency(data)
    assert exhaust == pytest.approx(19.7 - 12 * 77 / 79, abs=0.05)
    assert efficiency == round(12 / 13.7 * 100)
    data["reheater_output"] = 20
    assert objects.estimate_exhaust_and_efficiency(data) == (None, None)
