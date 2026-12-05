"""Buttons for Swegon CASA: alarm confirm, stop, start, energy reset."""

from __future__ import annotations

from homeassistant.components.button import (
    ButtonDeviceClass,
    ButtonEntity,
    ButtonEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import SwegonCasaCoordinator, SwegonConfigEntry
from .energy import SwegonCasaEnergyTracker
from .entity import SwegonEntity, device_info

COMMANDS: tuple[tuple[ButtonEntityDescription, str], ...] = (
    (
        ButtonEntityDescription(
            key="confirm_alarms", icon="mdi:bell-check", entity_category=EntityCategory.CONFIG
        ),
        "cmd_confirm_all",
    ),
    (
        ButtonEntityDescription(
            key="shutdown", icon="mdi:stop-circle", entity_category=EntityCategory.CONFIG
        ),
        "cmd_shutdown",
    ),
    (
        ButtonEntityDescription(
            key="startup",
            device_class=ButtonDeviceClass.RESTART,
            entity_category=EntityCategory.CONFIG,
        ),
        "cmd_startup",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SwegonConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add command buttons and the energy reset button."""
    coordinator = entry.runtime_data.coordinator
    entities: list[ButtonEntity] = [
        SwegonCommandButton(coordinator, description, command)
        for description, command in COMMANDS
        if coordinator.has(command)
    ]
    entities.append(SwegonResetEnergyButton(entry, entry.runtime_data.tracker))
    async_add_entities(entities)


class SwegonCommandButton(SwegonEntity, ButtonEntity):
    """Writes 1 to a command object; the unit resets it to 0."""

    def __init__(
        self,
        coordinator: SwegonCasaCoordinator,
        description: ButtonEntityDescription,
        command: str,
    ) -> None:
        super().__init__(coordinator, command, description.key)
        self.entity_description = description
        self._attr_translation_key = description.key
        self.command = command

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success

    async def async_press(self) -> None:
        await self.coordinator.async_write(self.command, 1)


class SwegonResetEnergyButton(ButtonEntity):
    """Clear both estimated energy totals for this unit."""

    _attr_has_entity_name = True
    _attr_translation_key = "reset_energy"
    _attr_icon = "mdi:counter"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: SwegonConfigEntry, tracker: SwegonCasaEnergyTracker) -> None:
        self.tracker = tracker
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}_reset_energy"
        self._attr_device_info = device_info(entry)

    async def async_press(self) -> None:
        await self.tracker.async_reset()
