"""Sensors for Swegon CASA."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    CONCENTRATION_PARTS_PER_MILLION,
    PERCENTAGE,
    REVOLUTIONS_PER_MINUTE,
    EntityCategory,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval

from .const import (
    CONF_AFTERHEATER_WATTS,
    CONF_EXHAUST_MAX_RPM,
    CONF_SUPPLY_MAX_RPM,
    DOMAIN,
)
from .coordinator import SwegonCasaCoordinator, SwegonConfigEntry
from .energy import SwegonCasaEnergyTracker, energy_updated_event
from .entity import SwegonEntity, device_info
from .objects import estimate_exhaust_and_efficiency

TEMP = dict(
    device_class=SensorDeviceClass.TEMPERATURE,
    native_unit_of_measurement=UnitOfTemperature.CELSIUS,
    state_class=SensorStateClass.MEASUREMENT,
    suggested_display_precision=1,
)
PCT = dict(
    native_unit_of_measurement=PERCENTAGE,
    state_class=SensorStateClass.MEASUREMENT,
    suggested_display_precision=0,
)
DIAG = EntityCategory.DIAGNOSTIC

# Enumerations that read the same in every documented software version.
VENTILATION_STATE = {0: "stopped", 1: "away", 2: "home", 3: "boost", 4: "cooling"}
MODE = {0: "stopped", 1: "away", 2: "home", 3: "boost", 4: "travelling", 5: "home_plus"}
AUTOMATION_LEVEL = {0: "off", 1: "low", 2: "normal", 3: "high", 4: "full", 5: "advanced"}


@dataclass(frozen=True, kw_only=True)
class SwegonSensorDescription(SensorEntityDescription):
    """Sensor bound to a catalogue key."""

    legacy: str | None = None
    enum: dict[int, str] | None = None


SENSORS: tuple[SwegonSensorDescription, ...] = (
    SwegonSensorDescription(key="supply_temp", legacy="17", **TEMP),
    SwegonSensorDescription(key="room_temp", legacy="18", **TEMP),
    SwegonSensorDescription(key="outdoor_temp", legacy="19", **TEMP),
    SwegonSensorDescription(key="fresh_air_temp", **TEMP),
    SwegonSensorDescription(
        key="rh", legacy="22", device_class=SensorDeviceClass.HUMIDITY, **PCT
    ),
    SwegonSensorDescription(
        key="ah",
        legacy="23",
        native_unit_of_measurement="g/m³",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SwegonSensorDescription(
        key="ah_setpoint",
        native_unit_of_measurement="g/m³",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SwegonSensorDescription(
        key="co2",
        device_class=SensorDeviceClass.CO2,
        native_unit_of_measurement=CONCENTRATION_PARTS_PER_MILLION,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
    ),
    SwegonSensorDescription(
        key="voc",
        native_unit_of_measurement=CONCENTRATION_PARTS_PER_MILLION,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
    ),
    SwegonSensorDescription(key="supply_fan", legacy="28", **PCT),
    SwegonSensorDescription(key="exhaust_fan", legacy="29", **PCT),
    SwegonSensorDescription(key="reheater_output", legacy="38", **PCT),
    SwegonSensorDescription(
        key="boost_time_left",
        legacy="31",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SwegonSensorDescription(
        key="ventilation_state",
        legacy="27",
        device_class=SensorDeviceClass.ENUM,
        enum=VENTILATION_STATE,
        options=list(VENTILATION_STATE.values()),
    ),
    SwegonSensorDescription(
        key="mode",
        legacy="111",
        device_class=SensorDeviceClass.ENUM,
        enum=MODE,
        options=list(MODE.values()),
    ),
    SwegonSensorDescription(
        key="setpoint",
        legacy="163",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SwegonSensorDescription(
        key="travel_temp_drop",
        legacy="121",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=DIAG,
    ),
    SwegonSensorDescription(
        key="rh_control",
        device_class=SensorDeviceClass.ENUM,
        enum=AUTOMATION_LEVEL,
        options=list(AUTOMATION_LEVEL.values()),
        entity_category=DIAG,
    ),
    SwegonSensorDescription(
        key="aq_control",
        device_class=SensorDeviceClass.ENUM,
        enum=AUTOMATION_LEVEL,
        options=list(AUTOMATION_LEVEL.values()),
        entity_category=DIAG,
        entity_registry_enabled_default=False,
    ),
    SwegonSensorDescription(
        key="service_hours",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.HOURS,
        entity_category=DIAG,
    ),
    SwegonSensorDescription(key="unit_state", entity_category=DIAG),
    SwegonSensorDescription(key="boost_time", entity_category=DIAG),
    SwegonSensorDescription(key="summer_mode", entity_category=DIAG),
    SwegonSensorDescription(key="summer_boost_mode", entity_category=DIAG),
    SwegonSensorDescription(
        key="alarm_bits", entity_category=DIAG, entity_registry_enabled_default=False
    ),
    SwegonSensorDescription(
        key="service_interval",
        native_unit_of_measurement=UnitOfTime.MONTHS,
        entity_category=DIAG,
    ),
    SwegonSensorDescription(
        key="fireplace_runtime",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        entity_category=DIAG,
    ),
    SwegonSensorDescription(
        key="fireplace_overpressure", native_unit_of_measurement=PERCENTAGE,
        entity_category=DIAG,
    ),
    SwegonSensorDescription(
        key="travel_speed_drop", native_unit_of_measurement=PERCENTAGE,
        entity_category=DIAG,
    ),
    SwegonSensorDescription(
        key="away_temp_drop",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=DIAG,
    ),
    SwegonSensorDescription(
        key="rh_boost_limit", native_unit_of_measurement=PERCENTAGE,
        entity_category=DIAG,
    ),
    SwegonSensorDescription(
        key="rh_full_boost_limit", native_unit_of_measurement=PERCENTAGE,
        entity_category=DIAG,
    ),
    SwegonSensorDescription(
        key="summer_room_limit",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=DIAG,
    ),
    *(
        SwegonSensorDescription(
            key=key, entity_category=DIAG, entity_registry_enabled_default=False, **PCT
        )
        for key in (
            "a_plus_output",
            "rh_output",
            "aq_output",
            "temp_boost_output",
            "smart_output",
        )
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SwegonConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add sensors for the objects this unit exposes."""
    coordinator = entry.runtime_data.coordinator
    entities: list[SensorEntity] = [
        SwegonSensor(coordinator, description)
        for description in SENSORS
        if coordinator.has(description.key)
    ]
    entities += [
        SwegonEstimateSensor(coordinator, "exhaust_temp_estimated"),
        SwegonEstimateSensor(coordinator, "heat_recovery_efficiency"),
        SwegonScaledSensor(
            coordinator, "afterheater_watts", "reheater_output",
            entry.options.get(CONF_AFTERHEATER_WATTS, 0),
        ),
        SwegonScaledSensor(
            coordinator, "supply_rpm_estimated", "supply_fan",
            entry.options.get(CONF_SUPPLY_MAX_RPM, 0),
        ),
        SwegonScaledSensor(
            coordinator, "exhaust_rpm_estimated", "exhaust_fan",
            entry.options.get(CONF_EXHAUST_MAX_RPM, 0),
        ),
        SwegonEnergySensor(entry, entry.runtime_data.tracker, rolling=False),
        SwegonEnergySensor(entry, entry.runtime_data.tracker, rolling=True),
    ]
    async_add_entities(entities)


class SwegonSensor(SwegonEntity, SensorEntity):
    """A value read directly from the unit."""

    entity_description: SwegonSensorDescription

    def __init__(
        self, coordinator: SwegonCasaCoordinator, description: SwegonSensorDescription
    ) -> None:
        super().__init__(coordinator, description.key, description.legacy)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        value = self.value
        if value is None:
            return None
        if self.entity_description.enum is not None:
            return self.entity_description.enum.get(int(value))
        return value


class SwegonEstimateSensor(SwegonEntity, SensorEntity):
    """Exhaust temperature and heat recovery efficiency from a heat balance.

    Only available while the re-heater is off, since the module only exposes
    the supply temperature after the re-heater.
    """

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: SwegonCasaCoordinator, key: str) -> None:
        super().__init__(coordinator, key)
        if key == "exhaust_temp_estimated":
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
            self._attr_suggested_display_precision = 1
        else:
            self._attr_native_unit_of_measurement = PERCENTAGE
            self._attr_suggested_display_precision = 0

    @property
    def _estimate(self) -> float | None:
        exhaust, efficiency = estimate_exhaust_and_efficiency(
            self.coordinator.data or {}
        )
        return exhaust if self.key == "exhaust_temp_estimated" else efficiency

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success and self._estimate is not None

    @property
    def native_value(self) -> float | None:
        return self._estimate


class SwegonScaledSensor(SwegonEntity, SensorEntity):
    """Percentage times a configured maximum (re-heater W or fan RPM)."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: SwegonCasaCoordinator,
        key: str,
        source: str,
        maximum: int,
    ) -> None:
        super().__init__(coordinator, key)
        self.source = source
        self.maximum = max(0, int(maximum))
        if key == "afterheater_watts":
            self._attr_device_class = SensorDeviceClass.POWER
            self._attr_native_unit_of_measurement = UnitOfPower.WATT
        else:
            self._attr_native_unit_of_measurement = REVOLUTIONS_PER_MINUTE
            self._attr_entity_registry_enabled_default = False

    @property
    def available(self) -> bool:
        return (
            self.coordinator.last_update_success
            and self.maximum > 0
            and (self.coordinator.data or {}).get(self.source) is not None
        )

    @property
    def native_value(self) -> int | None:
        percent = (self.coordinator.data or {}).get(self.source)
        if percent is None or self.maximum <= 0 or not 0 <= percent <= 100:
            return None
        calculated = percent * self.maximum / 100
        if self.key == "afterheater_watts":
            return round(calculated)
        return int((calculated + 50) // 100) * 100


class SwegonEnergySensor(SensorEntity):
    """Estimated re-heater energy, cumulative or rolling 30 days."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 2

    def __init__(
        self, entry: SwegonConfigEntry, tracker: SwegonCasaEnergyTracker, rolling: bool
    ) -> None:
        self.entry = entry
        self.tracker = tracker
        self.rolling = rolling
        self._attr_unique_id = (
            f"{DOMAIN}_{entry.entry_id}_energy_30_days"
            if rolling
            else f"{DOMAIN}_{entry.entry_id}_energy_total"
        )
        self._attr_translation_key = "energy_30_days" if rolling else "energy_total"
        self._attr_device_info = device_info(entry)
        if not rolling:
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING

    @property
    def available(self) -> bool:
        return self.tracker.heater_watts > 0

    @property
    def native_value(self) -> float:
        value = (
            self.tracker.last_30_days_kwh() if self.rolling else self.tracker.total_kwh
        )
        return round(value, 3)

    async def async_added_to_hass(self) -> None:
        coordinator = self.entry.runtime_data.coordinator
        self.async_on_remove(coordinator.async_add_listener(self._handle_update))
        self.async_on_remove(
            self.hass.bus.async_listen(
                energy_updated_event(self.entry.entry_id), self._handle_update
            )
        )
        if self.rolling:
            self.async_on_remove(
                async_track_time_interval(
                    self.hass, self._handle_update, timedelta(minutes=5)
                )
            )

    @callback
    def _handle_update(self, *_: Any) -> None:
        self.async_write_ha_state()
