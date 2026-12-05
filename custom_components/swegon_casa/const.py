"""Constants for the Swegon CASA Smart Access integration."""

from datetime import timedelta

DOMAIN = "swegon_casa"
MANUFACTURER = "Swegon"

SCAN_INTERVAL = timedelta(seconds=30)
WRITE_SETTLE_SECONDS = 1.5

CONF_FINGERPRINT = "cert_sha256"

# Per-unit options
CONF_AFTERHEATER_WATTS = "afterheater_watts"
CONF_SUPPLY_MAX_RPM = "supply_max_rpm"
CONF_EXHAUST_MAX_RPM = "exhaust_max_rpm"


def legacy_uid(entry_id: str, suffix: str) -> str:
    """Unique ids used by version 1.x, kept so entity ids and history survive."""
    return f"{DOMAIN}_{entry_id}_{suffix}"
