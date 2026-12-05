"""Fireplace function switch for Swegon CASA."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SwegonCasaCoordinator, SwegonConfigEntry
from .entity import SwegonEntity

STATE_KEY = "fireplace_active"
ON_KEY = "cmd_fireplace_on"
OFF_KEY = "cmd_fireplace_off"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SwegonConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the fireplace switch if the unit has the function."""
    coordinator = entry.runtime_data.coordinator
    if all(coordinator.has(key) for key in (STATE_KEY, ON_KEY, OFF_KEY)):
        async_add_entities([SwegonFireplaceSwitch(coordinator)])


class SwegonFireplaceSwitch(SwegonEntity, SwitchEntity):
    """Timed fireplace function: on and off are separate commands (4x5002/5003)."""

    _attr_icon = "mdi:fireplace"

    def __init__(self, coordinator: SwegonCasaCoordinator) -> None:
        super().__init__(coordinator, STATE_KEY, "fireplace")
        self._attr_translation_key = "fireplace"

    @property
    def is_on(self) -> bool | None:
        value = self.value
        return None if value is None else value != 0

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_write(ON_KEY, 1)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_write(OFF_KEY, 1)
