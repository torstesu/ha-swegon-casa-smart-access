"""Operating mode select for Swegon CASA."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SwegonCasaCoordinator, SwegonConfigEntry
from .entity import SwegonEntity
from .objects import MODE_AWAY, MODE_BOOST, MODE_HOME, MODE_KEY

# Only the modes whose value is the same in every documented software version.
OPTIONS = {"away": MODE_AWAY, "home": MODE_HOME, "boost": MODE_BOOST}
BY_VALUE = {value: option for option, value in OPTIONS.items()}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SwegonConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the mode select."""
    coordinator = entry.runtime_data.coordinator
    if coordinator.has(MODE_KEY):
        async_add_entities([SwegonModeSelect(coordinator)])


class SwegonModeSelect(SwegonEntity, SelectEntity):
    """Away, Home or Boost. Other states (stopped, travelling) show as unknown."""

    _attr_options = list(OPTIONS)

    def __init__(self, coordinator: SwegonCasaCoordinator) -> None:
        # Version 1.x unique id, so the existing entity and dashboards keep working.
        super().__init__(coordinator, MODE_KEY, "climate_mode")
        self._attr_translation_key = "mode_select"

    @property
    def current_option(self) -> str | None:
        value = self.value
        return None if value is None else BY_VALUE.get(int(value))

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_write(MODE_KEY, OPTIONS[option])
