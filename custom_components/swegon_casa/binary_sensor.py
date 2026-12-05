"""Alarm and function status binary sensors for Swegon CASA."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SwegonCasaCoordinator, SwegonConfigEntry
from .entity import SwegonEntity

PROBLEM = BinarySensorDeviceClass.PROBLEM
DIAG = EntityCategory.DIAGNOSTIC


def _alarm(key: str, *, diagnostic: bool = False) -> BinarySensorEntityDescription:
    return BinarySensorEntityDescription(
        key=key,
        device_class=PROBLEM,
        entity_category=DIAG if diagnostic else None,
    )


BINARY_SENSORS: tuple[BinarySensorEntityDescription, ...] = (
    _alarm("alarm_active"),
    _alarm("alarm_unconfirmed"),
    _alarm("alarm_filter"),
    _alarm("alarm_service"),
    _alarm("alarm_supply_fan", diagnostic=True),
    _alarm("alarm_exhaust_fan", diagnostic=True),
    _alarm("alarm_afterheater", diagnostic=True),
    _alarm("alarm_preheater", diagnostic=True),
    _alarm("alarm_freezing", diagnostic=True),
    _alarm("alarm_internal", diagnostic=True),
    _alarm("alarm_emergency_stop", diagnostic=True),
    _alarm("alarm_external", diagnostic=True),
    *(_alarm(f"alarm_sensor_t{n}", diagnostic=True) for n in range(1, 10)),
    BinarySensorEntityDescription(
        key="fireplace_active", device_class=BinarySensorDeviceClass.RUNNING
    ),
    BinarySensorEntityDescription(
        key="travel_active", device_class=BinarySensorDeviceClass.RUNNING
    ),
    BinarySensorEntityDescription(
        key="summer_cooling_active", device_class=BinarySensorDeviceClass.RUNNING
    ),
    BinarySensorEntityDescription(
        key="week_timer_active", device_class=BinarySensorDeviceClass.RUNNING
    ),
    BinarySensorEntityDescription(
        key="hood_active",
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_registry_enabled_default=False,
    ),
    BinarySensorEntityDescription(
        key="vacuum_active",
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_registry_enabled_default=False,
    ),
    BinarySensorEntityDescription(
        key="travel_mode", entity_category=DIAG, entity_registry_enabled_default=False
    ),
    BinarySensorEntityDescription(key="service_reminder", entity_category=DIAG),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SwegonConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add binary sensors for the objects this unit exposes."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        SwegonBinarySensor(coordinator, description)
        for description in BINARY_SENSORS
        if coordinator.has(description.key)
    )


class SwegonBinarySensor(SwegonEntity, BinarySensorEntity):
    """A 0/1 flag from the unit."""

    def __init__(
        self,
        coordinator: SwegonCasaCoordinator,
        description: BinarySensorEntityDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        value = self.value
        return None if value is None else value != 0
