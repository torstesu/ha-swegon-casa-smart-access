"""Base entity for Swegon CASA."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER, legacy_uid
from .coordinator import SwegonCasaCoordinator, SwegonConfigEntry


def device_info(entry: SwegonConfigEntry) -> DeviceInfo:
    """One device per Smart Access module."""
    runtime = entry.runtime_data
    return DeviceInfo(
        identifiers={(DOMAIN, entry.unique_id or entry.entry_id)},
        manufacturer=MANUFACTURER,
        model="CASA Smart Access",
        name=entry.title,
        serial_number=runtime.serial,
        configuration_url=f"https://{runtime.api.host}",
    )


class SwegonEntity(CoordinatorEntity[SwegonCasaCoordinator]):
    """Entity bound to one catalogue key."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SwegonCasaCoordinator,
        key: str,
        uid_suffix: str | None = None,
    ) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self.key = key
        self._attr_translation_key = key
        self._attr_unique_id = legacy_uid(entry.entry_id, uid_suffix or key)
        self._attr_device_info = device_info(entry)

    @property
    def value(self) -> float | None:
        """Current engineering value, or None."""
        return (self.coordinator.data or {}).get(self.key)

    @property
    def available(self) -> bool:
        return super().available and self.value is not None
