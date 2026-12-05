"""Diagnostics for Swegon CASA."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .const import CONF_FINGERPRINT
from .coordinator import SwegonConfigEntry

TO_REDACT = {CONF_PASSWORD, CONF_USERNAME, CONF_FINGERPRINT, "serial"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SwegonConfigEntry
) -> dict[str, Any]:
    """Return the object map and current values, without secrets."""
    runtime = entry.runtime_data
    return {
        "entry": async_redact_data(
            {"data": dict(entry.data), "options": dict(entry.options)}, TO_REDACT
        ),
        "object_map": runtime.object_map,
        "missing": runtime.missing,
        "serial": "**REDACTED**" if runtime.serial else None,
        "data": runtime.coordinator.data,
        "last_update_success": runtime.coordinator.last_update_success,
    }
