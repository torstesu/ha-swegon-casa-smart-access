"""Data coordinator for one Swegon CASA unit."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    CannotConnect,
    CertificateMismatch,
    InvalidAuth,
    SwegonCasaApi,
    WriteRejected,
)
from .const import DOMAIN, SCAN_INTERVAL, WRITE_SETTLE_SECONDS
from .energy import SwegonCasaEnergyTracker
from .objects import (
    BOOST_TIME_KEY,
    BY_KEY,
    MODE_BOOST,
    MODE_KEY,
    PROP_PRESENT_VALUE,
    scale_value,
    validate_write,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class SwegonRuntimeData:
    """Objects shared by the platforms of one config entry."""

    api: SwegonCasaApi
    coordinator: SwegonCasaCoordinator
    tracker: SwegonCasaEnergyTracker
    object_map: dict[str, str]
    serial: str | None = None
    missing: list[str] = field(default_factory=list)


type SwegonConfigEntry = ConfigEntry[SwegonRuntimeData]


class SwegonCasaCoordinator(DataUpdateCoordinator[dict[str, float]]):
    """Polls all known objects in one or two requests every 30 seconds."""

    config_entry: SwegonConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: SwegonConfigEntry,
        api: SwegonCasaApi,
        object_map: dict[str, str],
        tracker: SwegonCasaEnergyTracker,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=SCAN_INTERVAL,
        )
        self.api = api
        self.object_map = object_map
        self.tracker = tracker
        self._poll_ids = {
            key: oid for key, oid in object_map.items() if BY_KEY[key].poll
        }
        self._id_to_key = {oid: key for key, oid in self._poll_ids.items()}
        # Rapid presses (e.g. + + +) send several writes to one setting; only
        # the newest is checked against the value read back.
        self._write_seq: dict[str, int] = {}

    def has(self, key: str) -> bool:
        """Return True if the unit exposes this object."""
        return key in self.object_map

    async def _async_update_data(self) -> dict[str, float]:
        try:
            raw = await self.api.async_read(list(self._poll_ids.values()))
        except (InvalidAuth, CertificateMismatch) as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except CannotConnect as err:
            raise UpdateFailed(str(err)) from err

        data: dict[str, float] = {}
        for oid, props in raw.items():
            key = self._id_to_key.get(oid)
            if key is None or PROP_PRESENT_VALUE not in props:
                continue
            value = scale_value(BY_KEY[key], props[PROP_PRESENT_VALUE])
            if value is not None:
                data[key] = value
        if not data:
            raise UpdateFailed("The module returned no values")
        self.tracker.process_reading(data)
        return data

    async def async_write(self, key: str, value: float) -> None:
        """Validate, write, and refresh so the entity shows the unit's answer."""
        if key not in self.object_map:
            raise HomeAssistantError(f"The unit does not expose {key}")
        try:
            to_send = validate_write(key, value, self.data or {})
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        seq = self._write_seq.get(key, 0) + 1
        self._write_seq[key] = seq

        try:
            if key == MODE_KEY and to_send == MODE_BOOST and self.has(BOOST_TIME_KEY):
                # Swegon: always write the boost time before selecting Boost.
                boost_time = (self.data or {}).get(BOOST_TIME_KEY)
                if boost_time is not None:
                    await self.api.async_write(
                        self.object_map[BOOST_TIME_KEY], int(boost_time)
                    )
            await self.api.async_write(self.object_map[key], to_send)
        except (InvalidAuth, CertificateMismatch) as err:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(str(err)) from err
        except (CannotConnect, WriteRejected) as err:
            raise HomeAssistantError(str(err)) from err

        if BY_KEY.get(key) is not None and BY_KEY[key].command:
            _LOGGER.info("Sent command %s to %s", key, self.config_entry.title)
            await asyncio.sleep(WRITE_SETTLE_SECONDS)
            await self.async_request_refresh()
            return

        await asyncio.sleep(WRITE_SETTLE_SECONDS)
        if self._write_seq.get(key) != seq:
            return  # A newer write to the same setting will be verified instead.
        await self.async_refresh()
        if self._write_seq.get(key) != seq:
            return
        current = (self.data or {}).get(key)
        if current is None or abs(float(current) - float(to_send)) > 0.05:
            _LOGGER.warning(
                "%s: wrote %s to %s, but the unit now reports %s",
                self.config_entry.title,
                to_send,
                key,
                current,
            )
            raise HomeAssistantError(
                f"The unit did not keep the new value for {key} "
                f"(sent {to_send}, now {current})"
            )
