"""Swegon CASA Smart Access integration (local polling)."""

from __future__ import annotations

import logging

from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    CannotConnect,
    CertificateMismatch,
    InvalidAuth,
    SwegonCasaApi,
    async_fetch_fingerprint,
)
from .const import CONF_AFTERHEATER_WATTS, CONF_FINGERPRINT, DOMAIN, legacy_uid
from .coordinator import SwegonCasaCoordinator, SwegonConfigEntry, SwegonRuntimeData
from .energy import SwegonCasaEnergyTracker
from .objects import PROP_PRESENT_VALUE, SERIAL_KEYS, build_object_map, decode_serial

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

# Entities from version 1.x that were wrong and are replaced:
# 153/154 were command objects shown as states, the travel select wrote to the
# fireplace-off command, and objects 200/201 were not the functions named.
RETIRED = {
    "sensor": ("153", "154"),
    "select": (
        "fireplace_mode",
        "travel_mode",
        "auto_humidity_control_mode",
        "summer_night_cooling_mode",
    ),
    "climate": ("climate",),
}

# A unit without these cannot be used at all.
REQUIRED_KEYS = ("supply_temp", "room_temp", "mode")


async def async_setup_entry(hass: HomeAssistant, entry: SwegonConfigEntry) -> bool:
    """Set up one Smart Access module."""
    host = entry.options.get(CONF_HOST, entry.data[CONF_HOST])
    fingerprint = entry.data.get(CONF_FINGERPRINT)

    if not fingerprint:
        try:
            fingerprint = await async_fetch_fingerprint(host)
        except CannotConnect as err:
            raise ConfigEntryNotReady(str(err)) from err
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_FINGERPRINT: fingerprint}
        )
        _LOGGER.info(
            "Pinned the TLS certificate of %s (SHA-256 %s)", host, fingerprint
        )

    api = SwegonCasaApi(
        async_get_clientsession(hass),
        host,
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        fingerprint,
    )

    try:
        await api.async_login()
        names = await api.async_discover()
    except (InvalidAuth, CertificateMismatch) as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except CannotConnect as err:
        raise ConfigEntryNotReady(str(err)) from err

    object_map, missing = build_object_map(names)
    if any(key not in object_map for key in REQUIRED_KEYS):
        raise ConfigEntryNotReady(
            f"The module at {host} does not expose the expected objects"
        )

    serial = None
    serial_ids = [object_map[k] for k in SERIAL_KEYS if k in object_map]
    if serial_ids:
        try:
            raw = await api.async_read(serial_ids)
            by_key = {
                key: raw.get(object_map[key], {}).get(PROP_PRESENT_VALUE)
                for key in SERIAL_KEYS
                if key in object_map
            }
            serial = decode_serial(by_key)
        except CannotConnect:
            _LOGGER.debug("Could not read the serial number from %s", host)

    issue_id = f"missing_objects_{entry.entry_id}"
    relevant_missing = [k for k in missing if not k.startswith("serial_")]
    if relevant_missing:
        _LOGGER.warning(
            "%s does not expose %s; those entities are skipped",
            entry.title,
            ", ".join(relevant_missing),
        )
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="missing_objects",
            translation_placeholders={
                "title": entry.title,
                "objects": ", ".join(relevant_missing),
            },
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, issue_id)

    tracker = SwegonCasaEnergyTracker(
        hass, entry.entry_id, entry.options.get(CONF_AFTERHEATER_WATTS, 0)
    )
    await tracker.async_load()

    coordinator = SwegonCasaCoordinator(hass, entry, api, object_map, tracker)
    entry.runtime_data = SwegonRuntimeData(
        api=api,
        coordinator=coordinator,
        tracker=tracker,
        object_map=object_map,
        serial=serial,
        missing=relevant_missing,
    )
    await coordinator.async_config_entry_first_refresh()

    _remove_retired_entities(hass, entry)

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def _remove_retired_entities(hass: HomeAssistant, entry: SwegonConfigEntry) -> None:
    registry = er.async_get(hass)
    for domain, suffixes in RETIRED.items():
        for suffix in suffixes:
            entity_id = registry.async_get_entity_id(
                domain, DOMAIN, legacy_uid(entry.entry_id, suffix)
            )
            if entity_id:
                _LOGGER.info("Removing replaced entity %s", entity_id)
                registry.async_remove(entity_id)


async def _async_update_listener(hass: HomeAssistant, entry: SwegonConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SwegonConfigEntry) -> bool:
    """Unload and persist the energy counters."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.tracker.async_save()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: SwegonConfigEntry) -> None:
    """Clean up the repair issue when the unit is removed."""
    ir.async_delete_issue(hass, DOMAIN, f"missing_objects_{entry.entry_id}")
