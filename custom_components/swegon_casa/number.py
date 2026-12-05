"""Writable settings for Swegon CASA."""

from __future__ import annotations

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SwegonCasaCoordinator, SwegonConfigEntry
from .entity import SwegonEntity
from .objects import BY_KEY, FAN_GROUPS, fan_speed_limits


def _fan(key: str) -> NumberEntityDescription:
    return NumberEntityDescription(
        key=key,
        native_unit_of_measurement=PERCENTAGE,
        native_step=1,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
    )


NUMBERS: tuple[NumberEntityDescription, ...] = (
    NumberEntityDescription(
        key="setpoint",
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=BY_KEY["setpoint"].minimum,
        native_max_value=BY_KEY["setpoint"].maximum,
        native_step=1,
        mode=NumberMode.BOX,
    ),
    *(_fan(key) for group in FAN_GROUPS for key in group),
)

# Unique id used by version 1.x for the setpoint.
LEGACY = {"setpoint": "supply_temperature_setpoint"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SwegonConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add number entities."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        SwegonNumber(coordinator, description)
        for description in NUMBERS
        if coordinator.has(description.key)
    )


class SwegonNumber(SwegonEntity, NumberEntity):
    """A setting that is written to the unit and read back."""

    def __init__(
        self, coordinator: SwegonCasaCoordinator, description: NumberEntityDescription
    ) -> None:
        super().__init__(coordinator, description.key, LEGACY.get(description.key))
        self.entity_description = description
        self._is_fan = any(description.key in group for group in FAN_GROUPS)

    @property
    def native_value(self) -> float | None:
        return self.value

    @property
    def native_min_value(self) -> float:
        if self._is_fan:
            return fan_speed_limits(self.key, self.coordinator.data or {})[0]
        return self.entity_description.native_min_value

    @property
    def native_max_value(self) -> float:
        if self._is_fan:
            return fan_speed_limits(self.key, self.coordinator.data or {})[1]
        return self.entity_description.native_max_value

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_write(self.key, value)
